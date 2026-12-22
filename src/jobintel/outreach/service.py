"""Draft, store, review: the outreach workflow on top of the database.

Statuses
- opportunity: new -> drafted -> contacted (you sent it) | applied | skipped
- draft: pending (needs your review) -> pushed (in Gmail drafts) | discarded
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from jobintel.db.schema import company, contact, draft, event, opportunity
from jobintel.lint import RuleSet
from jobintel.outreach.drafter import Drafter, DraftOut
from jobintel.outreach.guard import GuardReport, check_draft
from jobintel.outreach.prompt import (
    DraftRequest,
    allowed_facts,
    application_for,
    audience_for_tier,
    build_messages,
    extract_sections,
    links_from,
)
from jobintel.profile.loader import Profile

CONTACT_ORDER = {"published": 0, "site": 1, "pattern": 2}


class OutreachError(Exception):
    pass


def best_contact(conn: sa.Connection, tenant: str, company_id: int, allow_pattern: bool):
    rows = conn.execute(
        sa.select(contact).where(
            contact.c.tenant_id == tenant,
            contact.c.company_id == company_id,
            contact.c.do_not_contact.is_(False),
            contact.c.email.is_not(None),
        )
    ).all()
    usable = [r for r in rows if r.email_source != "pattern" or (allow_pattern and r.verified and r.approved_by_user)]
    if not usable:
        return None
    from jobintel.discovery import email_rank

    return min(usable, key=lambda r: (CONTACT_ORDER.get(r.email_source, 9), email_rank(r.email) or 0, r.id))


def _pay_text(row) -> str | None:
    if row.pay_min is None and row.pay_max is None:
        return None
    lo, hi = row.pay_min or row.pay_max, row.pay_max or row.pay_min
    span = f"{float(lo):,.0f}" if lo == hi else f"{float(lo):,.0f}–{float(hi):,.0f}"
    return f"{row.pay_currency or ''} {span} per {row.pay_period or 'year'}".strip()


def build_request(conn: sa.Connection, profile: Profile, tenant: str, opportunity_id: int) -> DraftRequest:
    row = conn.execute(
        sa.select(opportunity, company.c.name.label("company_name"))
        .join(company, company.c.id == opportunity.c.company_id)
        .where(opportunity.c.tenant_id == tenant, opportunity.c.id == opportunity_id)
    ).first()
    if row is None:
        raise OutreachError(f"no job with id {opportunity_id}")
    prefs = profile.preferences
    tier = row.tier or "A"
    allow_pattern = tier in prefs.pattern_emails_allowed_tiers
    who = best_contact(conn, tenant, row.company_id, allow_pattern)
    if who is None:
        raise OutreachError(
            f"no usable contact for {row.company_name} yet; run `jobintel contacts find {opportunity_id}` "
            "or add one with `jobintel contacts add`"
        )
    audience = audience_for_tier(tier)
    return DraftRequest(
        opportunity_id=row.id,
        tier=tier,
        audience=audience,
        application=application_for(row.employment_type, row.title),
        company=row.company_name,
        title=row.title,
        location=row.location_text,
        employment_type=row.employment_type,
        pay_text=_pay_text(row),
        india_eligibility=row.india_eligibility,
        job_text=row.description or "",
        contact_name=who.name if who.name and " " in who.name.strip() else None,
        contact_email=who.email,
        contact_source=who.email_source,
        facts=allowed_facts(profile.facts.facts, audience),
        writing_guide=extract_sections(profile.source_text, prefs.outreach.writing_sections),
        links=links_from(prefs),
    )


def signature_text(profile: Profile) -> str:
    return profile.preferences.outreach.signature.strip()


@dataclass
class DraftResult:
    draft_id: int
    report: GuardReport
    attempts: int


def store_draft(
    conn: sa.Connection,
    profile: Profile,
    rules: RuleSet,
    req: DraftRequest,
    out: DraftOut,
    *,
    tenant: str,
    engine: str,
) -> tuple[int, GuardReport]:
    sig = signature_text(profile)
    report = check_draft(req, out.subject, out.body, out.fact_keys, rules, extra_text=sig)
    contact_id = conn.execute(
        sa.select(contact.c.id).where(contact.c.tenant_id == tenant, contact.c.email == req.contact_email)
    ).scalar()
    draft_id = conn.execute(
        sa.insert(draft).values(
            tenant_id=tenant,
            opportunity_id=req.opportunity_id,
            contact_id=contact_id,
            kind="email",
            audience=req.audience,
            subject=out.subject,
            body=out.body,
            fact_keys=out.fact_keys,
            profile_version=profile.facts.profile_version,
            lint_findings={"problems": list(report.problems), "lint": list(report.lint_findings)},
            lint_ok=report.ok,
            engine=engine,
            status="pending",
        )
    ).inserted_primary_key[0]
    conn.execute(sa.update(opportunity).where(opportunity.c.id == req.opportunity_id).values(status="drafted"))
    conn.execute(
        sa.insert(event).values(
            tenant_id=tenant,
            actor="agent" if engine != "manual" else "user",
            action="draft.created",
            target_table="draft",
            target_id=draft_id,
            payload={"ok": report.ok, "problems": list(report.problems)},
        )
    )
    return draft_id, report


def draft_with(
    conn: sa.Connection,
    profile: Profile,
    rules: RuleSet,
    drafter: Drafter,
    opportunity_id: int,
    *,
    tenant: str,
    candidate: str,
) -> DraftResult:
    """Write a draft; if the guards object, retry once with their findings."""
    req = build_request(conn, profile, tenant, opportunity_id)
    system, user = build_messages(req, candidate)
    out = drafter.write(system, user)
    report = check_draft(req, out.subject, out.body, out.fact_keys, rules, extra_text=signature_text(profile))
    attempts = 1
    if not report.ok:
        feedback = "\n".join(f"- {p}" for p in report.problems)
        out = drafter.write(
            system,
            user + f"\n\nYOUR PREVIOUS DRAFT WAS REJECTED. Fix every problem and keep everything else:\n{feedback}"
            f"\n\nPrevious subject: {out.subject}\nPrevious body:\n{out.body}",
        )
        attempts = 2
    draft_id, report = store_draft(conn, profile, rules, req, out, tenant=tenant, engine=drafter.name)
    return DraftResult(draft_id=draft_id, report=report, attempts=attempts)


def drafts_today(conn: sa.Connection, tenant: str, status: str, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return conn.execute(
        sa.select(sa.func.count()).where(
            draft.c.tenant_id == tenant, draft.c.status == status, draft.c.updated_at >= start
        )
    ).scalar_one()
