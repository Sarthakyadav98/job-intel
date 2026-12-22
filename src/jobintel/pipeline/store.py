"""Write postings into the database: raw payload, company, opportunity, published contacts.

Dedupe rules:
- raw_posting: one row per (source, external_id).
- company: one row per normalised name key ("Acme Labs, Inc." == "acme").
- opportunity: one row per company + normalised title, however many sources list it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from jobintel.db.schema import company, contact, opportunity, raw_posting
from jobintel.pipeline.classify import india_eligibility, min_years_required, role_family, seniority
from jobintel.pipeline.verify import find_ats
from jobintel.sources.base import Posting
from jobintel.text import company_key, html_to_text, title_key


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; everything we store is UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@dataclass
class StoreStats:
    raw_new: int = 0
    opportunities_new: int = 0
    opportunities_seen: int = 0
    contacts_new: int = 0


def _company_id(conn: sa.Connection, tenant: str, name: str) -> int:
    key = company_key(name)
    row = conn.execute(sa.select(company.c.id).where(company.c.tenant_id == tenant, company.c.key == key)).first()
    if row:
        return row.id
    return conn.execute(sa.insert(company).values(tenant_id=tenant, key=key, name=name)).inserted_primary_key[0]


def _add_published_contacts(
    conn: sa.Connection, tenant: str, company_id: int, posting: Posting, stats: StoreStats
) -> None:
    for email in posting.published_emails:
        exists = conn.execute(
            sa.select(contact.c.id).where(
                contact.c.tenant_id == tenant, contact.c.company_id == company_id, contact.c.email == email
            )
        ).first()
        if exists:
            continue
        conn.execute(
            sa.insert(contact).values(
                tenant_id=tenant,
                company_id=company_id,
                name=email.split("@", 1)[0],
                email=email,
                email_source="published",
                source_url=posting.url,
            )
        )
        stats.contacts_new += 1


def route_tier(posting: Posting) -> str:
    """B for India-only roles or roles paid in INR (judged against Indian pay floors);
    A for global remote roles. Tier C (big tech via ATS boards) arrives in Phase 4."""
    if (posting.pay_currency or "").upper() == "INR":
        return "B"
    restrictions = [r.strip().lower() for r in posting.location_restrictions or []]
    if restrictions == ["india"]:
        return "B"
    text = (posting.location_text or "").strip().lower()
    if text in {"india", "india only", "remote (india)", "remote, india", "india (remote)"}:
        return "B"
    return "A"


def location_label(posting: Posting) -> str | None:
    """Readable location. Long country lists become '187 countries incl. India'."""
    if posting.location_text:
        return posting.location_text
    restrictions = posting.location_restrictions
    if restrictions is None:
        return None
    if not restrictions:
        return "Worldwide"
    if len(restrictions) <= 6:
        return ", ".join(restrictions)
    india = " incl. India" if any(r.lower() == "india" for r in restrictions) else ""
    return f"{len(restrictions)} countries{india}"


def store_posting(
    conn: sa.Connection,
    posting: Posting,
    *,
    tenant: str,
    source_run_id: int | None,
    now: datetime,
    stats: StoreStats,
) -> int:
    """Upsert one posting; returns the opportunity id."""
    posting = posting.model_copy(update={"title": " ".join(posting.title.split())})
    description = html_to_text(posting.description_html)
    cid = _company_id(conn, tenant, posting.company_name)
    tkey = title_key(posting.title)

    existing = conn.execute(
        sa.select(opportunity).where(
            opportunity.c.tenant_id == tenant,
            opportunity.c.company_id == cid,
            opportunity.c.title_key == tkey,
        )
    ).first()

    eligibility, _why = india_eligibility(
        posting.location_text, posting.location_restrictions, posting.timezone_offsets
    )
    ats = find_ats(posting.apply_url, posting.description_html)
    fields = {
        "role_family": role_family(posting.title),
        "seniority": seniority(posting.title, posting.seniority_hints),
        "min_years": min_years_required(description),
        "employment_type": posting.employment_type,
        "url": posting.url,
        "apply_url": posting.apply_url,
        "ats_url": ats.url if ats else None,
        "location_text": location_label(posting),
        "india_eligibility": eligibility,
        "pay_min": posting.pay_min,
        "pay_max": posting.pay_max,
        "pay_currency": posting.pay_currency,
        "pay_period": posting.pay_period,
        "description": description,
        "posted_at": posting.posted_at,
        "tier": route_tier(posting),
    }

    if existing is None:
        opp_id = conn.execute(
            sa.insert(opportunity).values(
                tenant_id=tenant,
                company_id=cid,
                title=posting.title,
                title_key=tkey,
                first_seen_at=now,
                last_seen_at=now,
                **fields,
            )
        ).inserted_primary_key[0]
        stats.opportunities_new += 1
    else:
        opp_id = existing.id
        # Keep what we already know; fill gaps and refresh what changes.
        update = {k: v for k, v in fields.items() if v is not None and getattr(existing, k) in (None, "")}
        if eligibility != "unknown":
            update["india_eligibility"] = eligibility
        if ats and not existing.ats_url:
            update["ats_url"] = ats.url
        if posting.posted_at and (existing.posted_at is None or as_utc(posting.posted_at) > as_utc(existing.posted_at)):
            update["posted_at"] = posting.posted_at
        # Classification is derived, so refresh it: rule improvements apply to old rows too.
        for key in ("role_family", "seniority", "min_years", "location_text", "tier"):
            if fields[key] is not None:
                update[key] = fields[key]
        update["title"] = posting.title
        update["last_seen_at"] = now
        conn.execute(sa.update(opportunity).where(opportunity.c.id == opp_id).values(**update))
        stats.opportunities_seen += 1

    raw_row = conn.execute(
        sa.select(raw_posting.c.id).where(
            raw_posting.c.tenant_id == tenant,
            raw_posting.c.source == posting.source,
            raw_posting.c.external_id == posting.external_id,
        )
    ).first()
    payload = posting.model_dump(mode="json", exclude={"description_html"})
    if raw_row is None:
        conn.execute(
            sa.insert(raw_posting).values(
                tenant_id=tenant,
                source=posting.source,
                external_id=posting.external_id,
                url=posting.url,
                payload=payload,
                fetched_at=now,
                source_run_id=source_run_id,
                opportunity_id=opp_id,
            )
        )
        stats.raw_new += 1
    else:
        conn.execute(
            sa.update(raw_posting)
            .where(raw_posting.c.id == raw_row.id)
            .values(payload=payload, fetched_at=now, opportunity_id=opp_id)
        )

    _add_published_contacts(conn, tenant, cid, posting, stats)
    return opp_id
