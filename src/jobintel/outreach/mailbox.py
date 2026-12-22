"""Push approved drafts into Gmail, then follow what happens to them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa

from jobintel import gmail
from jobintel.db.schema import contact, draft, event, opportunity, resume_variant, thread
from jobintel.outreach.service import OutreachError, drafts_today, signature_text
from jobintel.profile.loader import Profile


def attachment_for(conn: sa.Connection, profile: Profile, row) -> Path | None:
    if row.resume_variant_id:
        path = conn.execute(
            sa.select(resume_variant.c.file_path).where(resume_variant.c.id == row.resume_variant_id)
        ).scalar()
        if path and Path(path).exists():
            return Path(path)
    if row.attachment_path and Path(row.attachment_path).exists():
        return Path(row.attachment_path)
    default = profile.preferences.outreach.default_resume
    if default and (profile.directory / default).exists():
        return profile.directory / default
    return None


def push(conn: sa.Connection, svc, profile: Profile, draft_id: int, *, tenant: str, now: datetime | None = None) -> str:
    """Create the Gmail draft for an approved draft. Refuses anything that failed the guards."""
    now = now or datetime.now(UTC)
    row = conn.execute(sa.select(draft).where(draft.c.tenant_id == tenant, draft.c.id == draft_id)).first()
    if row is None:
        raise OutreachError(f"no draft {draft_id}")
    if row.status != "pending":
        raise OutreachError(f"draft {draft_id} is {row.status}, not pending")
    if not row.lint_ok:
        raise OutreachError(f"draft {draft_id} failed the checks; fix it with `jobintel draft add` first")
    cap = profile.preferences.max_emails_per_day
    if drafts_today(conn, tenant, "pushed", now) >= cap:
        raise OutreachError(f"daily cap of {cap} drafts reached; try again tomorrow")
    to = conn.execute(sa.select(contact.c.email).where(contact.c.id == row.contact_id)).scalar()
    if not to:
        raise OutreachError(f"draft {draft_id} has no recipient")
    attachment = attachment_for(conn, profile, row)
    msg = gmail.build_message(
        to=to,
        subject=row.subject,
        body_md=row.body,
        signature_md=signature_text(profile),
        attachment=attachment,
        attachment_name=profile.preferences.outreach.attachment_name,
    )
    gmail_draft_id, thread_id = gmail.create_draft(svc, msg)
    conn.execute(
        sa.update(draft)
        .where(draft.c.id == draft_id)
        .values(
            status="pushed",
            gmail_draft_id=gmail_draft_id,
            gmail_thread_id=thread_id,
            attachment_path=str(attachment) if attachment else None,
        )
    )
    conn.execute(
        sa.insert(event).values(
            tenant_id=tenant, actor="user", action="draft.pushed", target_table="draft", target_id=draft_id
        )
    )
    return gmail_draft_id


@dataclass
class SyncStats:
    sent: int = 0
    replied: int = 0
    deleted: int = 0


def sync(conn: sa.Connection, svc, profile: Profile, *, tenant: str) -> SyncStats:
    stats = SyncStats()
    first_gap = profile.preferences.follow_up_after_working_days[0]
    rows = conn.execute(
        sa.select(draft, thread.c.id.label("thread_row"), thread.c.replied_at.label("t_replied"))
        .outerjoin(thread, thread.c.draft_id == draft.c.id)
        .where(draft.c.tenant_id == tenant, draft.c.status == "pushed", draft.c.gmail_draft_id.is_not(None))
    ).all()
    for row in rows:
        if row.t_replied is not None:
            continue
        state = gmail.thread_state(svc, row.gmail_draft_id, row.gmail_thread_id)
        if state.draft_exists:
            continue
        if state.sent_at is None:
            conn.execute(sa.update(draft).where(draft.c.id == row.id).values(status="discarded"))
            stats.deleted += 1
            continue
        values = {
            "gmail_thread_id": row.gmail_thread_id,
            "sent_at": state.sent_at,
            "follow_up_due": gmail.add_working_days(state.sent_at.date(), first_gap),
            "replied_at": state.replied_at,
            "outcome": "reply" if state.replied_at else None,
        }
        if row.thread_row is None:
            conn.execute(sa.insert(thread).values(tenant_id=tenant, draft_id=row.id, **values))
            stats.sent += 1
            conn.execute(
                sa.update(opportunity).where(opportunity.c.id == row.opportunity_id).values(status="contacted")
            )
        else:
            conn.execute(sa.update(thread).where(thread.c.id == row.thread_row).values(**values))
        if state.replied_at:
            stats.replied += 1
    return stats


def followups_due(conn: sa.Connection, *, tenant: str, today) -> list:
    return conn.execute(
        sa.select(thread, draft.c.subject, contact.c.email)
        .join(draft, draft.c.id == thread.c.draft_id)
        .join(contact, contact.c.id == draft.c.contact_id, isouter=True)
        .where(
            thread.c.tenant_id == tenant,
            thread.c.replied_at.is_(None),
            thread.c.followed_up_at.is_(None),
            thread.c.follow_up_due <= today,
        )
        .order_by(thread.c.follow_up_due)
    ).all()
