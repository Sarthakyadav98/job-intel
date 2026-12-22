"""The daily run: fetch -> store -> score -> verify the best -> rescore -> shortlist.

Every source runs in isolation: one failing source is recorded and reported,
and the others carry on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
import sqlalchemy as sa

from jobintel.config import Settings
from jobintel.db.engine import get_engine, upgrade_to_head
from jobintel.db.schema import company, contact, event, opportunity, raw_posting, source_run
from jobintel.pipeline.score import JobView, score_job
from jobintel.pipeline.store import StoreStats, as_utc, store_posting
from jobintel.pipeline.verify import check_ats, check_source, decide, find_ats
from jobintel.profile.models import Preferences
from jobintel.sources import Connector, build_connectors
from jobintel.sources.http import make_client


@dataclass
class SourceResult:
    name: str
    items: int = 0
    skipped: str | None = None
    error: str | None = None


@dataclass
class RunSummary:
    sources: list[SourceResult] = field(default_factory=list)
    stats: StoreStats = field(default_factory=StoreStats)
    scored: int = 0
    checked: int = 0
    confirmed: int = 0
    passed: int = 0
    discovered: object = None
    drafts: object = None


def _last_success(conn: sa.Connection, tenant: str, name: str) -> datetime | None:
    row = conn.execute(
        sa.select(sa.func.max(source_run.c.finished_at)).where(
            source_run.c.tenant_id == tenant,
            source_run.c.source == name,
            source_run.c.errors.is_(None),
            source_run.c["items"] > 0,
        )
    ).scalar()
    return as_utc(row)


def fetch_sources(
    engine: sa.Engine,
    connectors: Sequence[Connector],
    client: httpx.Client,
    *,
    tenant: str,
    now: datetime,
    force: bool,
    summary: RunSummary,
) -> None:
    for connector in connectors:
        result = SourceResult(connector.name)
        summary.sources.append(result)
        with engine.begin() as conn:
            last = _last_success(conn, tenant, connector.name)
        if not force and last and now - last < timedelta(hours=connector.min_interval_hours):
            result.skipped = f"fetched {int((now - last).total_seconds() // 3600)} h ago"
            continue
        with engine.begin() as conn:
            run_id = conn.execute(
                sa.insert(source_run).values(tenant_id=tenant, source=connector.name, started_at=now)
            ).inserted_primary_key[0]
        try:
            postings = list(connector.fetch(client))
        except (httpx.HTTPError, ValueError) as exc:
            result.error = f"{type(exc).__name__}: {exc}"[:500]
            with engine.begin() as conn:
                conn.execute(
                    sa.update(source_run)
                    .where(source_run.c.id == run_id)
                    .values(finished_at=datetime.now(UTC), errors={"error": result.error})
                )
            continue
        with engine.begin() as conn:
            for posting in postings:
                store_posting(conn, posting, tenant=tenant, source_run_id=run_id, now=now, stats=summary.stats)
            conn.execute(
                sa.update(source_run)
                .where(source_run.c.id == run_id)
                .values(finished_at=datetime.now(UTC), items=len(postings))
            )
        result.items = len(postings)


def _view(row) -> JobView:
    label = {"yes": "open to India", "no": "not open to India", "unknown": "India eligibility unclear"}
    why = label[row.india_eligibility] + (f" ({row.location_text[:60]})" if row.location_text else "")
    return JobView(
        title=row.title,
        role_family=row.role_family,
        seniority=row.seniority or "unknown",
        min_years=row.min_years,
        india_eligibility=row.india_eligibility,
        india_reason=why,
        pay_min=float(row.pay_min) if row.pay_min is not None else None,
        pay_max=float(row.pay_max) if row.pay_max is not None else None,
        pay_currency=row.pay_currency,
        pay_period=row.pay_period,
        posted_at=as_utc(row.posted_at),
        verify_status=row.verify_status,
        description=row.description or "",
        employment_type=row.employment_type,
        location_text=row.location_text,
        company=row.company_name,
    )


def rescore(
    conn: sa.Connection, prefs: Preferences, *, tenant: str, now: datetime, ids: list[int] | None = None
) -> int:
    query = (
        sa.select(opportunity, company.c.name.label("company_name"))
        .join(company, company.c.id == opportunity.c.company_id)
        .where(opportunity.c.tenant_id == tenant, opportunity.c.status == "new")
    )
    if ids is not None:
        query = query.where(opportunity.c.id.in_(ids))
    count = 0
    for row in conn.execute(query).all():
        result = score_job(_view(row), prefs, now, tier=row.tier or "A")
        conn.execute(
            sa.update(opportunity)
            .where(opportunity.c.id == row.id)
            .values(gates_passed=result.passed, score=result.score, score_reasons=result.to_json())
        )
        count += 1
    return count


def verify_top(
    conn: sa.Connection,
    client: httpx.Client,
    prefs: Preferences,
    *,
    tenant: str,
    now: datetime,
    limit: int,
) -> list[int]:
    recheck_before = now - timedelta(hours=20)
    rows = conn.execute(
        sa.select(opportunity)
        .where(
            opportunity.c.tenant_id == tenant,
            opportunity.c.status == "new",
            opportunity.c.gates_passed.is_(True),
            sa.or_(opportunity.c.verified_at.is_(None), opportunity.c.verified_at < recheck_before),
        )
        .order_by(opportunity.c.score.desc())
        .limit(limit)
    ).all()
    checked = []
    for row in rows:
        sources = conn.execute(
            sa.select(raw_posting.c.source, raw_posting.c.url).where(raw_posting.c.opportunity_id == row.id)
        ).all()
        reposts = max([sum(1 for s in sources if s.source == name) for name in {s.source for s in sources}] or [0])
        ats = find_ats(row.ats_url, row.apply_url)
        ats_live = check_ats(client, ats) if ats else None
        source_live = None
        for s in sources:
            source_live = check_source(client, s.source, s.url)
            if source_live is not None:
                break
        posted = as_utc(row.posted_at)
        age = (now - posted).total_seconds() / 86400 if posted else None
        status, detail = decide(ats_live, source_live, age, reposts, prefs.stale_after_days, row.board_listed)
        conn.execute(
            sa.update(opportunity)
            .where(opportunity.c.id == row.id)
            .values(verify_status=status, verify_detail=detail, verified_at=now)
        )
        checked.append(row.id)
    return checked


def run_pipeline(
    settings: Settings,
    prefs: Preferences,
    *,
    sources: list[str] | None = None,
    force: bool = False,
    verify_limit: int = 40,
    client: httpx.Client | None = None,
    profile=None,
    drafter=None,
    discover_limit: int = 12,
    now: datetime | None = None,
) -> RunSummary:
    now = now or datetime.now(UTC)
    tenant = settings.tenant_id
    if settings.auto_migrate:
        upgrade_to_head(settings)
    engine = get_engine(settings)
    summary = RunSummary()
    own_client = client is None
    client = client or make_client()
    try:
        connectors = build_connectors(prefs, sources)
        fetch_sources(engine, connectors, client, tenant=tenant, now=now, force=force, summary=summary)
        with engine.begin() as conn:
            summary.scored = rescore(conn, prefs, tenant=tenant, now=now)
        if discover_limit:
            from jobintel.pipeline.outreach_stage import discover_top

            with engine.begin() as conn:
                summary.discovered = discover_top(conn, client, tenant=tenant, now=now, limit=discover_limit)
        with engine.begin() as conn:
            checked = verify_top(conn, client, prefs, tenant=tenant, now=now, limit=verify_limit)
            summary.checked = len(checked)
            rescore(conn, prefs, tenant=tenant, now=now, ids=checked)
            if checked:
                summary.confirmed = conn.execute(
                    sa.select(sa.func.count()).where(
                        opportunity.c.id.in_(checked), opportunity.c.verify_status == "verified"
                    )
                ).scalar_one()
            summary.passed = conn.execute(
                sa.select(sa.func.count()).where(
                    opportunity.c.tenant_id == tenant,
                    opportunity.c.status == "new",
                    opportunity.c.gates_passed.is_(True),
                )
            ).scalar_one()
            conn.execute(
                sa.insert(event).values(
                    tenant_id=tenant,
                    actor="app",
                    action="pipeline.run",
                    payload={
                        "sources": [vars(s) for s in summary.sources],
                        "stats": vars(summary.stats),
                        "checked": summary.checked,
                        "passed": summary.passed,
                    },
                )
            )
        if drafter is not None and profile is not None:
            from jobintel.lint import load_ruleset
            from jobintel.pipeline.outreach_stage import draft_top

            with engine.begin() as conn:
                summary.drafts = draft_top(
                    conn,
                    profile,
                    load_ruleset(profile.directory),
                    drafter,
                    tenant=tenant,
                    candidate=profile.facts.candidate,
                )
    finally:
        if own_client:
            client.close()
    return summary


@dataclass(frozen=True)
class ShortlistItem:
    id: int
    company: str
    title: str
    score: int
    verify_status: str
    verify_detail: str | None
    location: str | None
    url: str
    apply_url: str | None
    reasons: list[str]
    failed: list[str]
    published_contacts: list[str]
    sources: list[str]


def shortlist(settings: Settings, *, tier: str = "A", limit: int = 5, near_misses: bool = False) -> list[ShortlistItem]:
    engine = get_engine(settings)
    tenant = settings.tenant_id
    with engine.connect() as conn:
        query = (
            sa.select(opportunity, company.c.name.label("company_name"))
            .join(company, company.c.id == opportunity.c.company_id)
            .where(
                opportunity.c.tenant_id == tenant,
                opportunity.c.status == "new",
                opportunity.c.tier == tier,
                opportunity.c.gates_passed.is_(not near_misses),
                opportunity.c.verify_status != "dead",
            )
            .order_by(opportunity.c.score.desc(), opportunity.c.posted_at.desc())
            .limit(limit * 4)  # headroom for the one-job-per-company rule below
        )
        items = []
        companies_seen: set[int] = set()
        for row in conn.execute(query).all():
            # One active thread per company: show only its best job.
            if row.company_id in companies_seen or len(items) >= limit:
                continue
            companies_seen.add(row.company_id)
            emails = conn.execute(
                sa.select(contact.c.email).where(
                    contact.c.company_id == row.company_id, contact.c.email_source == "published"
                )
            ).scalars()
            srcs = conn.execute(
                sa.select(raw_posting.c.source).where(raw_posting.c.opportunity_id == row.id).distinct()
            ).scalars()
            reasons = row.score_reasons or {}
            items.append(
                ShortlistItem(
                    id=row.id,
                    company=row.company_name,
                    title=row.title,
                    score=row.score or 0,
                    verify_status=row.verify_status,
                    verify_detail=row.verify_detail,
                    location=row.location_text,
                    url=row.url,
                    apply_url=row.apply_url,
                    reasons=reasons.get("reasons", []),
                    failed=reasons.get("failed", []),
                    published_contacts=[e for e in emails if e],
                    sources=list(srcs),
                )
            )
        return items
