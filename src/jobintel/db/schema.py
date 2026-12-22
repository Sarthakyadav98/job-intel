"""Database schema (SQLAlchemy Core).

Core, not the ORM: the pipeline moves rows between stages, and plain tables plus
explicit queries keep that visible and easy to port from SQLite to PostgreSQL.
Every table carries tenant_id so a hosted, multi-user version needs no rewrite.
Change this file, then run `jobintel db revision -m "..."` to create a migration.
"""

from __future__ import annotations

import sqlalchemy as sa

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = sa.MetaData(naming_convention=NAMING)

DEFAULT_TENANT = "local"

VERIFY_STATUSES = ("unverified", "verified", "suspect", "dead")
INDIA_ELIGIBILITY = ("yes", "no", "unknown")


def _common() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default=DEFAULT_TENANT, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    ]


source_run = sa.Table(
    "source_run",
    metadata,
    *_common(),
    sa.Column("source", sa.String(64), nullable=False, index=True),
    sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("finished_at", sa.DateTime(timezone=True)),
    sa.Column("items", sa.Integer, nullable=False, server_default="0"),
    sa.Column("errors", sa.JSON),
)

company = sa.Table(
    "company",
    metadata,
    *_common(),
    sa.Column("key", sa.String(255), nullable=False),  # slug of the name; the dedupe key
    sa.Column("name", sa.String(255), nullable=False),
    sa.Column("domain", sa.String(255)),
    sa.Column("size_band", sa.String(32)),  # e.g. "1-10", "11-50"
    sa.Column("funding_stage", sa.String(64)),
    sa.Column("last_funding_on", sa.Date),
    sa.Column("country", sa.String(64)),
    sa.Column("notes", sa.Text),
    sa.Column("site_checked_at", sa.DateTime(timezone=True)),
    sa.UniqueConstraint("tenant_id", "key", name="uq_company_tenant_key"),
)

opportunity = sa.Table(
    "opportunity",
    metadata,
    *_common(),
    sa.Column("company_id", sa.ForeignKey("company.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("title", sa.String(255), nullable=False),
    sa.Column("title_key", sa.String(255), nullable=False),  # normalised title; the dedupe key
    sa.Column("role_family", sa.String(32), nullable=False),  # backend, ai, fullstack, ...
    sa.Column("seniority", sa.String(32)),  # junior, mid, senior, unknown
    sa.Column("min_years", sa.Integer),
    sa.Column("employment_type", sa.String(32)),
    sa.Column("url", sa.Text),  # listing page on the source
    sa.Column("apply_url", sa.Text),
    sa.Column("ats_url", sa.Text),  # the company's own board, when found
    sa.Column("location_text", sa.Text),
    sa.Column("india_eligibility", sa.String(8), nullable=False, server_default="unknown"),
    sa.Column("pay_min", sa.Numeric(14, 2)),
    sa.Column("pay_max", sa.Numeric(14, 2)),
    sa.Column("pay_currency", sa.String(3)),
    sa.Column("pay_period", sa.String(16)),  # hour, week, month, year
    sa.Column("description", sa.Text),
    sa.Column("posted_at", sa.DateTime(timezone=True)),
    sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("tier", sa.String(1)),  # A, B, C once routed
    sa.Column("verify_status", sa.String(16), nullable=False, server_default="unverified"),
    sa.Column("verify_detail", sa.Text),
    sa.Column("verified_at", sa.DateTime(timezone=True)),
    sa.Column("board_listed", sa.Boolean),  # None = no board found; False = board read, job absent
    sa.Column("gates_passed", sa.Boolean),
    sa.Column("score", sa.Integer),
    sa.Column("score_reasons", sa.JSON),
    sa.Column("status", sa.String(32), nullable=False, server_default="new"),
    sa.UniqueConstraint("tenant_id", "company_id", "title_key", name="uq_opportunity_identity"),
    sa.CheckConstraint("tier IN ('A','B','C')", name="tier_valid"),
    sa.CheckConstraint("verify_status IN ('unverified','verified','suspect','dead')", name="verify_status_valid"),
    sa.CheckConstraint("india_eligibility IN ('yes','no','unknown')", name="india_eligibility_valid"),
)

raw_posting = sa.Table(
    "raw_posting",
    metadata,
    *_common(),
    sa.Column("source", sa.String(64), nullable=False),
    sa.Column("external_id", sa.String(255), nullable=False),
    sa.Column("url", sa.Text, nullable=False),
    sa.Column("payload", sa.JSON, nullable=False),
    sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("source_run_id", sa.ForeignKey("source_run.id", ondelete="SET NULL")),
    sa.Column("opportunity_id", sa.ForeignKey("opportunity.id", ondelete="SET NULL"), index=True),
    sa.UniqueConstraint("tenant_id", "source", "external_id", name="uq_raw_posting_source_external"),
)

contact = sa.Table(
    "contact",
    metadata,
    *_common(),
    sa.Column("company_id", sa.ForeignKey("company.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("name", sa.String(255), nullable=False),
    sa.Column("role", sa.String(255)),
    sa.Column("email", sa.String(320)),
    sa.Column("email_source", sa.String(16)),  # published, site, pattern
    sa.Column("source_url", sa.Text),  # where a published address was found
    sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("approved_by_user", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("do_not_contact", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.CheckConstraint("email_source IN ('published','site','pattern')", name="email_source_valid"),
)

resume_variant = sa.Table(
    "resume_variant",
    metadata,
    *_common(),
    sa.Column("master", sa.String(32), nullable=False),
    sa.Column("fact_keys", sa.JSON, nullable=False),
    sa.Column("file_path", sa.Text),
    sa.Column("profile_version", sa.String(32), nullable=False),
    sa.Column("lint_ok", sa.Boolean),
)

draft = sa.Table(
    "draft",
    metadata,
    *_common(),
    sa.Column("opportunity_id", sa.ForeignKey("opportunity.id", ondelete="CASCADE"), nullable=False),
    sa.Column("contact_id", sa.ForeignKey("contact.id", ondelete="SET NULL")),
    sa.Column("resume_variant_id", sa.ForeignKey("resume_variant.id", ondelete="SET NULL")),
    sa.Column("kind", sa.String(16), nullable=False, server_default="email"),  # email, dm, form
    sa.Column("audience", sa.String(16), nullable=False),
    sa.Column("subject", sa.Text),
    sa.Column("body", sa.Text, nullable=False),
    sa.Column("fact_keys", sa.JSON),
    sa.Column("profile_version", sa.String(32)),
    sa.Column("lint_findings", sa.JSON),
    sa.Column("lint_ok", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("gmail_draft_id", sa.String(128)),
    sa.Column("gmail_thread_id", sa.String(128)),
    sa.Column("engine", sa.String(32)),
    sa.Column("attachment_path", sa.Text),
    sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
    sa.CheckConstraint("status IN ('pending','approved','pushed','discarded')", name="status_valid"),
)

thread = sa.Table(
    "thread",
    metadata,
    *_common(),
    sa.Column("draft_id", sa.ForeignKey("draft.id", ondelete="CASCADE"), nullable=False),
    sa.Column("gmail_thread_id", sa.String(128)),
    sa.Column("sent_at", sa.DateTime(timezone=True)),
    sa.Column("follow_up_due", sa.Date),
    sa.Column("followed_up_at", sa.DateTime(timezone=True)),
    sa.Column("replied_at", sa.DateTime(timezone=True)),
    sa.Column("outcome", sa.String(32)),  # reply, interview, rejection, no_reply, offer
)

event = sa.Table(
    "event",
    metadata,
    *_common(),
    sa.Column("actor", sa.String(16), nullable=False),  # user, app, agent
    sa.Column("action", sa.String(64), nullable=False),
    sa.Column("target_table", sa.String(64)),
    sa.Column("target_id", sa.Integer),
    sa.Column("payload", sa.JSON),
)
