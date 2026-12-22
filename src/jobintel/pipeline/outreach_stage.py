"""Run stages added in Phase 2: find contacts and boards for the best jobs, then draft."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
import sqlalchemy as sa

from jobintel.db.schema import company, contact, draft, opportunity
from jobintel.discovery import domains_from_text, explore_site, list_board, match_title
from jobintel.lint import RuleSet
from jobintel.outreach.drafter import Drafter
from jobintel.outreach.service import OutreachError, best_contact, draft_with
from jobintel.profile.loader import Profile
from jobintel.profile.models import Preferences


@dataclass
class DiscoverStats:
    companies: int = 0
    sites: int = 0
    contacts: int = 0
    boards: int = 0
    listed: int = 0


def discover_company(conn: sa.Connection, client: httpx.Client, *, tenant: str, company_id: int, now: datetime,
                     stats: DiscoverStats) -> None:  # fmt: skip
    comp = conn.execute(sa.select(company).where(company.c.id == company_id)).first()
    opps = conn.execute(
        sa.select(opportunity).where(opportunity.c.company_id == company_id, opportunity.c.status == "new")
    ).all()
    texts = [o.description or "" for o in opps] + [o.apply_url or "" for o in opps]
    candidates = ([comp.domain] if comp.domain else []) + [d for d in domains_from_text(*texts) if d != comp.domain]
    findings = explore_site(client, comp.name, candidates)
    stats.companies += 1
    conn.execute(
        sa.update(company)
        .where(company.c.id == company_id)
        .values(domain=findings.domain or comp.domain, site_checked_at=now)
    )
    if findings.domain:
        stats.sites += 1
    existing = set(conn.execute(sa.select(contact.c.email).where(contact.c.company_id == company_id)).scalars().all())
    for email, _rank, page in findings.emails[:3]:
        if email in existing:
            continue
        conn.execute(
            sa.insert(contact).values(
                tenant_id=tenant,
                company_id=company_id,
                name=email.split("@", 1)[0],
                email=email,
                email_source="site",
                source_url=page,
            )
        )
        stats.contacts += 1
    for ref in findings.boards:
        jobs = list_board(client, ref)
        if jobs is None:
            continue
        stats.boards += 1
        for opp in opps:
            hit = match_title(opp.title, jobs)
            values = {"board_listed": hit is not None}
            if hit is not None:
                values["ats_url"] = hit.url
                stats.listed += 1
            conn.execute(sa.update(opportunity).where(opportunity.c.id == opp.id).values(**values))
        break


def discover_top(
    conn: sa.Connection, client: httpx.Client, *, tenant: str, now: datetime, limit: int = 12
) -> DiscoverStats:
    """Explore the sites of the companies behind the best passing jobs (each at most weekly)."""
    stats = DiscoverStats()
    stale = now - timedelta(days=7)
    rows = conn.execute(
        sa.select(opportunity.c.company_id)
        .join(company, company.c.id == opportunity.c.company_id)
        .where(
            opportunity.c.tenant_id == tenant,
            opportunity.c.status == "new",
            opportunity.c.gates_passed.is_(True),
            opportunity.c.tier.in_(("A", "B")),
            sa.or_(company.c.site_checked_at.is_(None), company.c.site_checked_at < stale),
        )
        .order_by(opportunity.c.score.desc())
        .limit(limit * 4)
    ).all()
    seen: list[int] = []
    for (company_id,) in rows:
        if company_id in seen:
            continue
        seen.append(company_id)
        discover_company(conn, client, tenant=tenant, company_id=company_id, now=now, stats=stats)
        if len(seen) >= limit:
            break
    return stats


@dataclass
class DraftStats:
    drafted: int = 0
    passed_checks: int = 0
    skipped_no_contact: int = 0
    errors: list[str] = field(default_factory=list)


def draft_top(
    conn: sa.Connection,
    profile: Profile,
    rules: RuleSet,
    drafter: Drafter,
    *,
    tenant: str,
    candidate: str,
) -> DraftStats:
    """Draft for the best jobs with a usable contact, without piling up unreviewed drafts."""
    prefs: Preferences = profile.preferences
    stats = DraftStats()
    pending = conn.execute(
        sa.select(sa.func.count()).where(draft.c.tenant_id == tenant, draft.c.status == "pending")
    ).scalar_one()
    budget = min(prefs.outreach.drafts_per_run, max(0, prefs.max_emails_per_day - pending))
    for tier in ("A", "B"):
        if budget <= 0:
            break
        rows = conn.execute(
            sa.select(opportunity)
            .where(
                opportunity.c.tenant_id == tenant,
                opportunity.c.status == "new",
                opportunity.c.tier == tier,
                opportunity.c.gates_passed.is_(True),
                opportunity.c.verify_status.in_(("verified", "unverified")),
            )
            .order_by(opportunity.c.score.desc())
            .limit(prefs.tiers[tier].daily_quota * 3)
        ).all()
        done_for_tier, companies = 0, set()
        for row in rows:
            if budget <= 0 or done_for_tier >= prefs.tiers[tier].daily_quota:
                break
            if row.company_id in companies:
                continue
            allow_pattern = tier in prefs.pattern_emails_allowed_tiers
            if best_contact(conn, tenant, row.company_id, allow_pattern) is None:
                stats.skipped_no_contact += 1
                continue
            try:
                result = draft_with(conn, profile, rules, drafter, row.id, tenant=tenant, candidate=candidate)
            except OutreachError as exc:
                stats.errors.append(str(exc))
                continue
            except Exception as exc:  # the API can fail; the run must not
                stats.errors.append(f"{type(exc).__name__}: {exc}"[:300])
                break
            companies.add(row.company_id)
            stats.drafted += 1
            stats.passed_checks += int(result.report.ok)
            done_for_tier += 1
            budget -= 1
    return stats
