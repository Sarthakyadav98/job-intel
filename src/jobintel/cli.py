"""Command line interface.

Exit codes: 0 = fine, 1 = the check found problems, 2 = bad input or setup.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, get_args

import typer

from jobintel import __version__
from jobintel.config import Settings
from jobintel.lint import LintContext, lint, load_ruleset
from jobintel.lint.rules import Application, Audience, Kind
from jobintel.profile import ProfileError, check_drift, load_profile

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Job Intel: verified leads, honest drafts.")
db_app = typer.Typer(no_args_is_help=True, help="Database migrations.")
profile_app = typer.Typer(no_args_is_help=True, help="Candidate profile and fact bank.")
app.add_typer(db_app, name="db")
app.add_typer(profile_app, name="profile")


def _settings() -> Settings:
    return Settings.from_env()


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def doctor() -> None:
    """Check settings, database and profile. Safe to run any time."""
    from jobintel.db.engine import current_revision, upgrade_to_head

    s = _settings()
    problems = 0
    typer.echo(f"jobintel {__version__}")
    typer.echo(f"data dir     {s.data_dir}")
    typer.echo(f"profile dir  {s.profile_dir}")
    typer.echo(f"database     {s.database_url.split('@')[-1]}")
    typer.echo(f"tenant       {s.tenant_id}")

    try:
        if s.auto_migrate:
            upgrade_to_head(s)
        rev = current_revision(s)
        typer.echo(f"schema       {rev or 'not migrated (run: jobintel db upgrade)'}")
        problems += rev is None
    except Exception as exc:
        problems += 1
        typer.secho(f"database     ERROR {exc}", fg="red")

    try:
        profile = load_profile(s.profile_dir)
        drift = check_drift(profile)
        rules = load_ruleset(s.profile_dir)
        typer.echo(
            f"profile      {profile.facts.candidate}, v{profile.source_version}, "
            f"{len(profile.facts.facts)} facts, {len(rules.rules)} lint rules"
        )
        for p in drift:
            typer.secho(f"drift        {p}", fg="yellow")
        problems += len(drift)
    except (ProfileError, ValueError, OSError) as exc:
        problems += 1
        typer.secho(f"profile      ERROR {exc}", fg="red")

    if problems:
        typer.secho(f"{problems} problem(s) found", fg="red")
        raise typer.Exit(1)
    typer.secho("all good", fg="green")


@db_app.command("upgrade")
def db_upgrade() -> None:
    """Apply all migrations."""
    from jobintel.db.engine import current_revision, upgrade_to_head

    s = _settings()
    upgrade_to_head(s)
    typer.echo(f"database at revision {current_revision(s)}")


@db_app.command("revision")
def db_revision(message: Annotated[str, typer.Option("-m", "--message")]) -> None:
    """Autogenerate a migration from changes in db/schema.py (development only)."""
    from alembic import command

    from jobintel.db.engine import alembic_config, upgrade_to_head

    s = _settings()
    upgrade_to_head(s)
    command.revision(alembic_config(s), message=message, autogenerate=True)


@profile_app.command("check")
def profile_check() -> None:
    """Validate facts.yaml, rules.yaml and preferences.yaml, and check drift against source.md."""
    s = _settings()
    try:
        profile = load_profile(s.profile_dir)
        rules = load_ruleset(s.profile_dir)
    except (ProfileError, ValueError) as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    drift = check_drift(profile)
    # Every usable fact must also pass the lint in the audiences it is allowed for.
    self_conflicts = []
    for fact in profile.facts.facts:
        for audience in fact.audiences:
            if not fact.usable_for(audience):
                continue
            report = lint(fact.text, LintContext(kind="resume", audience=audience), rules)
            self_conflicts += [f"{fact.key} [{audience}] trips {f.rule_id}" for f in report.errors]
    for line in drift + self_conflicts:
        typer.secho(line, fg="red")
    if drift or self_conflicts:
        raise typer.Exit(1)
    typer.secho(
        f"ok: {len(profile.facts.facts)} facts match source.md v{profile.source_version}; "
        f"{len(rules.rules)} lint rules",
        fg="green",
    )


@app.command("lint")
def lint_cmd(
    path: Annotated[str, typer.Argument(help="File to check, or - for stdin.")],
    kind: Annotated[str, typer.Option(help="email | resume | form | dm | cover_letter")] = "email",
    audience: Annotated[str, typer.Option(help="startup | bigtech | hr | gig")] = "startup",
    application: Annotated[str, typer.Option(help="intern | fulltime")] = "intern",
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    """Run the truth lint on a draft. Exits 1 if any error is found."""
    for value, allowed, name in (
        (kind, get_args(Kind), "kind"),
        (audience, get_args(Audience), "audience"),
        (application, get_args(Application), "application"),
    ):
        if value not in allowed:
            typer.secho(f"--{name} must be one of {', '.join(allowed)}", fg="red", err=True)
            raise typer.Exit(2)
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    s = _settings()
    report = lint(text, LintContext(kind=kind, audience=audience, application=application), load_ruleset(s.profile_dir))
    if as_json:
        typer.echo(json.dumps({"ok": report.ok, "findings": [f.to_dict() for f in report.findings]}, indent=2))
    else:
        for f in report.findings:
            colour = "red" if f.severity == "error" else "yellow"
            hint = f"  -> {f.suggestion}" if f.suggestion else ""
            typer.secho(f"{f.line}:{f.column} {f.severity} [{f.rule_id}] '{f.match}': {f.message}{hint}", fg=colour)
        typer.echo(f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)")
    if not report.ok:
        raise typer.Exit(1)


# ---------------------------------------------------------------- Phase 1: leads


def _load_prefs():
    s = _settings()
    try:
        return s, load_profile(s.profile_dir).preferences
    except (ProfileError, ValueError) as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc


def short_location(location: str | None) -> str:
    if not location:
        return "location not stated"
    parts = [p.strip() for p in location.split(",") if p.strip()]
    if len(parts) <= 6:
        return location
    india = " incl. India" if any(p.lower() == "india" for p in parts) else ""
    return f"{len(parts)} countries{india}"


def _print_shortlist(items, *, near_misses: bool) -> None:
    if not items:
        typer.echo("nothing yet" if not near_misses else "no near-misses")
        return
    for i, item in enumerate(items, 1):
        badge = {"verified": "✓ verified", "unverified": "· unverified", "suspect": "! suspect"}.get(
            item.verify_status, item.verify_status
        )
        typer.secho(f"{i}. [{item.score}] {item.title} — {item.company}  (id {item.id})", bold=True)
        typer.echo(f"   {badge}: {item.verify_detail or 'not checked yet'} | via {', '.join(item.sources)}")
        typer.echo(f"   {short_location(item.location)}")
        if near_misses and item.failed:
            typer.secho(f"   failed: {'; '.join(item.failed)}", fg="yellow")
        if item.reasons:
            typer.echo(f"   why: {'; '.join(item.reasons[:5])}")
        if item.published_contacts:
            typer.echo(f"   published contact: {', '.join(item.published_contacts[:3])}")
        typer.echo(f"   {item.url}")


@app.command("run")
def run_cmd(
    source: Annotated[list[str] | None, typer.Option("--source", "-s", help="Only these sources.")] = None,
    force: Annotated[bool, typer.Option(help="Ignore each source's minimum interval.")] = False,
    verify_limit: Annotated[int, typer.Option(help="How many top jobs to verify.")] = 40,
    draft: Annotated[bool, typer.Option(help="Draft emails for the best jobs (needs the Claude API).")] = True,
) -> None:
    """Fetch, find contacts, verify and score; draft emails; print today's shortlists."""
    from jobintel.pipeline.run import run_pipeline, shortlist

    s, prefs = _load_prefs()
    try:
        profile = load_profile(s.profile_dir)
        drafter = _drafter(profile) if draft else None
        summary = run_pipeline(
            s, prefs, sources=source, force=force, verify_limit=verify_limit, profile=profile, drafter=drafter
        )
    except ValueError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    for r in summary.sources:
        if r.error:
            typer.secho(f"{r.name:10} ERROR {r.error}", fg="red")
        elif r.skipped:
            typer.echo(f"{r.name:10} skipped ({r.skipped})")
        else:
            typer.echo(f"{r.name:10} {r.items} postings")
    st = summary.stats
    typer.echo(
        f"new jobs {st.opportunities_new}, seen again {st.opportunities_seen}, "
        f"published contacts {st.contacts_new}, checked {summary.checked} "
        f"(live on company board: {summary.confirmed}), passing gates {summary.passed}"
    )
    if summary.discovered is not None:
        d = summary.discovered
        typer.echo(
            f"company sites explored {d.companies} (found {d.sites}), new contacts {d.contacts}, "
            f"job boards read {d.boards}, jobs listed there {d.listed}"
        )
    if summary.drafts is not None:
        dr = summary.drafts
        typer.echo(
            f"drafts written {dr.drafted} (passed checks {dr.passed_checks}), "
            f"skipped for no contact {dr.skipped_no_contact}; review with: jobintel drafts"
        )
        for err in dr.errors[:3]:
            typer.secho(f"  draft error: {err}", fg="yellow")
    elif draft:
        typer.echo("drafting off (set outreach.engine: anthropic and ANTHROPIC_API_KEY to turn it on)")
    typer.echo("")
    for tier in ("A", "B"):
        typer.secho(f"== Tier {tier}: {prefs.tiers[tier].name}", bold=True)
        _print_shortlist(shortlist(s, tier=tier, limit=prefs.tiers[tier].daily_quota), near_misses=False)
        typer.echo("")
    if any(r.error for r in summary.sources):
        raise typer.Exit(1)


@app.command("shortlist")
def shortlist_cmd(
    tier: Annotated[str, typer.Option(help="A, B or C")] = "A",
    limit: Annotated[int | None, typer.Option(help="Defaults to the tier's daily quota.")] = None,
    near_misses: Annotated[bool, typer.Option(help="Show the best jobs that failed a gate, and why.")] = False,
) -> None:
    """Print the current shortlist without fetching anything."""
    from jobintel.pipeline.run import shortlist

    s, prefs = _load_prefs()
    if tier not in prefs.tiers:
        typer.secho("tier must be A, B or C", fg="red", err=True)
        raise typer.Exit(2)
    _print_shortlist(
        shortlist(s, tier=tier, limit=limit or prefs.tiers[tier].daily_quota, near_misses=near_misses),
        near_misses=near_misses,
    )


@app.command("schedule")
def schedule_cmd(
    at: Annotated[str, typer.Option(help="Local time of day, HH:MM.")] = "07:40",
    tz: Annotated[str, typer.Option(help="IANA timezone.")] = "Asia/Kolkata",
) -> None:
    """Run the pipeline every day at a fixed time (used by the scheduler container)."""
    from jobintel.pipeline.run import run_pipeline
    from jobintel.schedule import run_forever

    s, prefs = _load_prefs()

    def job() -> None:
        summary = run_pipeline(s, prefs)
        typer.echo(
            f"run done: {summary.stats.opportunities_new} new, {summary.passed} passing, "
            f"errors: {[r.name for r in summary.sources if r.error] or 'none'}"
        )

    run_forever(job, at=at, tz=tz, log=typer.echo)


# ---------------------------------------------------------------- Phase 2: contacts, drafts, Gmail

contacts_app = typer.Typer(no_args_is_help=True, help="People and inboxes to email.")
draft_app = typer.Typer(no_args_is_help=True, help="Write one draft.")
drafts_app = typer.Typer(no_args_is_help=False, invoke_without_command=True, help="Review drafts.")
auth_app = typer.Typer(no_args_is_help=True, help="Connect accounts.")
app.add_typer(contacts_app, name="contacts")
app.add_typer(draft_app, name="draft")
app.add_typer(drafts_app, name="drafts")
app.add_typer(auth_app, name="auth")


def _ctx():
    """Settings, profile, rules and an engine, after migrating the database."""
    from jobintel.db.engine import get_engine, upgrade_to_head

    s = _settings()
    try:
        profile = load_profile(s.profile_dir)
    except (ProfileError, ValueError) as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    if s.auto_migrate:
        upgrade_to_head(s)
    return s, profile, load_ruleset(s.profile_dir), get_engine(s)


def _drafter(profile, required: bool = False):
    from jobintel.outreach.drafter import AnthropicDrafter, DrafterError

    out = profile.preferences.outreach
    if out.engine != "anthropic":
        if required:
            typer.secho("outreach.engine is 'manual'; use `jobintel draft prompt` and `draft add`", fg="red", err=True)
            raise typer.Exit(2)
        return None
    try:
        return AnthropicDrafter(model=out.model)
    except DrafterError as exc:
        if required:
            typer.secho(str(exc), fg="red", err=True)
            raise typer.Exit(2) from exc
        return None


@auth_app.command("gmail")
def auth_gmail() -> None:
    """One-time Gmail login (drafts + read-only). Run with `docker compose run --rm --service-ports`."""
    from jobintel import gmail

    try:
        token = gmail.authorize(_settings().data_dir)
    except gmail.GmailError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    typer.secho(f"Gmail connected. Token saved to {token}", fg="green")


@contacts_app.command("find")
def contacts_find(opportunity_id: int) -> None:
    """Look for the company's site, published inboxes and job board."""
    import sqlalchemy as sa

    from jobintel.db.schema import opportunity
    from jobintel.pipeline.outreach_stage import DiscoverStats, discover_company
    from jobintel.sources.http import make_client

    s, _profile, _rules, engine = _ctx()
    from datetime import UTC, datetime

    with engine.begin() as conn, make_client() as client:
        cid = conn.execute(sa.select(opportunity.c.company_id).where(opportunity.c.id == opportunity_id)).scalar()
        if cid is None:
            typer.secho(f"no job {opportunity_id}", fg="red", err=True)
            raise typer.Exit(2)
        stats = DiscoverStats()
        discover_company(conn, client, tenant=s.tenant_id, company_id=cid, now=datetime.now(UTC), stats=stats)
    typer.echo(
        f"site found: {bool(stats.sites)}, new contacts: {stats.contacts}, "
        f"job board read: {bool(stats.boards)}, job listed there: {bool(stats.listed)}"
    )
    contacts_list(opportunity_id)


@contacts_app.command("list")
def contacts_list(opportunity_id: int) -> None:
    """Show known contacts for a job's company, best first."""
    import sqlalchemy as sa

    from jobintel.db.schema import contact, opportunity

    _s, _profile, _rules, engine = _ctx()
    with engine.connect() as conn:
        cid = conn.execute(sa.select(opportunity.c.company_id).where(opportunity.c.id == opportunity_id)).scalar()
        rows = conn.execute(sa.select(contact).where(contact.c.company_id == cid)).all()
    if not rows:
        typer.echo("no contacts yet")
    for r in rows:
        flags = " (do not contact)" if r.do_not_contact else ""
        typer.echo(f"  {r.email}  [{r.email_source}]  {r.source_url or ''}{flags}")


@contacts_app.command("add")
def contacts_add(
    opportunity_id: int,
    email: Annotated[str, typer.Option(help="Address you found yourself (e.g. on their site or LinkedIn).")],
    name: Annotated[str, typer.Option(help="Full name, if a person.")] = "",
    source: Annotated[str, typer.Option(help="Where you found it.")] = "added by you",
) -> None:
    """Add a published contact by hand."""
    import sqlalchemy as sa

    from jobintel.db.schema import contact, opportunity

    s, _profile, _rules, engine = _ctx()
    with engine.begin() as conn:
        cid = conn.execute(sa.select(opportunity.c.company_id).where(opportunity.c.id == opportunity_id)).scalar()
        if cid is None:
            typer.secho(f"no job {opportunity_id}", fg="red", err=True)
            raise typer.Exit(2)
        conn.execute(
            sa.insert(contact).values(
                tenant_id=s.tenant_id,
                company_id=cid,
                name=name or email.split("@", 1)[0],
                email=email.strip().lower(),
                email_source="published",
                source_url=source,
            )
        )
    typer.echo("added")


def _report_draft(draft_id: int, ok: bool, problems) -> None:
    if ok:
        typer.secho(f"draft {draft_id} passed every check. Review: jobintel drafts show {draft_id}", fg="green")
    else:
        typer.secho(f"draft {draft_id} needs fixes before it can go to Gmail:", fg="red")
        for p in problems:
            typer.echo(f"  - {p}")


@draft_app.command("make")
def draft_make(opportunity_id: int) -> None:
    """Write a draft with the configured engine (Claude API)."""
    from jobintel.outreach.service import OutreachError, draft_with

    s, profile, rules, engine = _ctx()
    drafter = _drafter(profile, required=True)
    try:
        with engine.begin() as conn:
            result = draft_with(
                conn, profile, rules, drafter, opportunity_id, tenant=s.tenant_id, candidate=profile.facts.candidate
            )
    except OutreachError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    _report_draft(result.draft_id, result.report.ok, result.report.problems)


@draft_app.command("prompt")
def draft_prompt(opportunity_id: int) -> None:
    """Print the full drafting prompt, for Claude Code or a Claude chat."""
    from jobintel.outreach.prompt import build_messages
    from jobintel.outreach.service import OutreachError, build_request

    s, profile, _rules, engine = _ctx()
    try:
        with engine.connect() as conn:
            req = build_request(conn, profile, s.tenant_id, opportunity_id)
    except OutreachError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    system, user = build_messages(req, profile.facts.candidate)
    typer.echo(f"=== SYSTEM ===\n{system}\n\n=== USER ===\n{user}")
    typer.echo(
        f"\nWhen done, save the body to a file and run:\n"
        f'  jobintel draft add {opportunity_id} --subject "..." --file body.md --facts key1,key2'
    )


@draft_app.command("add")
def draft_add(
    opportunity_id: int,
    subject: Annotated[str, typer.Option()],
    file: Annotated[Path, typer.Option(help="Markdown body: greeting and body, no signature.")],
    facts: Annotated[str, typer.Option(help="Comma-separated fact keys used.")] = "",
) -> None:
    """Store a draft written elsewhere; it goes through the same checks."""
    from jobintel.outreach.drafter import DraftOut
    from jobintel.outreach.service import OutreachError, build_request, store_draft

    s, profile, rules, engine = _ctx()
    out = DraftOut(subject=subject, body=file.read_text(encoding="utf-8"), fact_keys=[k for k in facts.split(",") if k])
    try:
        with engine.begin() as conn:
            req = build_request(conn, profile, s.tenant_id, opportunity_id)
            draft_id, report = store_draft(conn, profile, rules, req, out, tenant=s.tenant_id, engine="manual")
    except OutreachError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    _report_draft(draft_id, report.ok, report.problems)


@drafts_app.callback()
def drafts_list(ctx: typer.Context) -> None:
    """List drafts waiting for review."""
    if ctx.invoked_subcommand:
        return
    import sqlalchemy as sa

    from jobintel.db.schema import company, contact, draft, opportunity

    s, _profile, _rules, engine = _ctx()
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(draft.c.id, draft.c.subject, draft.c.lint_ok, company.c.name, contact.c.email)
            .join(opportunity, opportunity.c.id == draft.c.opportunity_id)
            .join(company, company.c.id == opportunity.c.company_id)
            .outerjoin(contact, contact.c.id == draft.c.contact_id)
            .where(draft.c.tenant_id == s.tenant_id, draft.c.status == "pending")
            .order_by(draft.c.id)
        ).all()
    if not rows:
        typer.echo("no drafts waiting")
    for r in rows:
        mark = typer.style("ok ", fg="green") if r.lint_ok else typer.style("fix", fg="red")
        typer.echo(f"{r.id:4}  {mark}  {r.name} -> {r.email}: {r.subject}")


@drafts_app.command("show")
def drafts_show(draft_id: int) -> None:
    """Show a draft exactly as it will appear, with its check results."""
    import sqlalchemy as sa

    from jobintel.db.schema import contact, draft
    from jobintel.gmail import markdown_to_text
    from jobintel.outreach.service import signature_text

    s, profile, _rules, engine = _ctx()
    with engine.connect() as conn:
        r = conn.execute(
            sa.select(draft, contact.c.email)
            .outerjoin(contact, contact.c.id == draft.c.contact_id)
            .where(draft.c.id == draft_id, draft.c.tenant_id == s.tenant_id)
        ).first()
    if r is None:
        typer.secho(f"no draft {draft_id}", fg="red", err=True)
        raise typer.Exit(2)
    typer.echo(f"To: {r.email}\nSubject: {r.subject}\nStatus: {r.status}  Facts: {', '.join(r.fact_keys or [])}\n")
    typer.echo(markdown_to_text(f"{r.body}\n\n{signature_text(profile)}"))
    problems = (r.lint_findings or {}).get("problems", [])
    typer.echo("")
    if problems:
        typer.secho("Needs fixing:", fg="red")
        for p in problems:
            typer.echo(f"  - {p}")
    else:
        typer.secho("Passed every check.", fg="green")


@drafts_app.command("approve")
def drafts_approve(draft_id: int) -> None:
    """Put an approved draft into Gmail drafts (with the resume attached). You send it from Gmail."""
    from jobintel import gmail
    from jobintel.outreach.mailbox import push
    from jobintel.outreach.service import OutreachError

    s, profile, _rules, engine = _ctx()
    try:
        svc = gmail.service(s.data_dir)
        with engine.begin() as conn:
            gid = push(conn, svc, profile, draft_id, tenant=s.tenant_id)
    except (OutreachError, gmail.GmailError) as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    typer.secho(f"In your Gmail drafts now (draft {gid}). Read it once more, then send it from Gmail.", fg="green")


@drafts_app.command("discard")
def drafts_discard(draft_id: int) -> None:
    """Throw a draft away; the job goes back to the shortlist."""
    import sqlalchemy as sa

    from jobintel.db.schema import draft, opportunity

    _s, _profile, _rules, engine = _ctx()
    with engine.begin() as conn:
        opp = conn.execute(sa.select(draft.c.opportunity_id).where(draft.c.id == draft_id)).scalar()
        conn.execute(sa.update(draft).where(draft.c.id == draft_id).values(status="discarded"))
        if opp:
            conn.execute(sa.update(opportunity).where(opportunity.c.id == opp).values(status="new"))
    typer.echo("discarded")


@app.command("sync")
def sync_cmd() -> None:
    """Check Gmail: which drafts you sent, and who replied. Sets follow-up dates."""
    from jobintel import gmail
    from jobintel.outreach.mailbox import sync

    s, profile, _rules, engine = _ctx()
    try:
        svc = gmail.service(s.data_dir)
    except gmail.GmailError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    with engine.begin() as conn:
        st = sync(conn, svc, profile, tenant=s.tenant_id)
    typer.echo(f"sent {st.sent}, replies {st.replied}, deleted in Gmail {st.deleted}")


@app.command("followups")
def followups_cmd() -> None:
    """Emails sent 5+ working days ago with no reply yet: one short follow-up each."""
    from datetime import date

    from jobintel.outreach.mailbox import followups_due

    s, _profile, _rules, engine = _ctx()
    with engine.connect() as conn:
        rows = followups_due(conn, tenant=s.tenant_id, today=date.today())
    if not rows:
        typer.echo("no follow-ups due")
    for r in rows:
        typer.echo(f"  draft {r.draft_id}: {r.email} - '{r.subject}' (due {r.follow_up_due})")


@app.command("mark")
def mark_cmd(
    opportunity_id: int,
    status: Annotated[str, typer.Argument(help="applied | skipped | new")],
) -> None:
    """Record what you did with a job outside the app (e.g. applied through their form)."""
    import sqlalchemy as sa

    from jobintel.db.schema import event, opportunity

    if status not in {"applied", "skipped", "new"}:
        typer.secho("status must be applied, skipped or new", fg="red", err=True)
        raise typer.Exit(2)
    s, _profile, _rules, engine = _ctx()
    with engine.begin() as conn:
        n = conn.execute(
            sa.update(opportunity)
            .where(opportunity.c.id == opportunity_id, opportunity.c.tenant_id == s.tenant_id)
            .values(status=status)
        ).rowcount
        conn.execute(
            sa.insert(event).values(
                tenant_id=s.tenant_id, actor="user", action=f"opportunity.{status}",
                target_table="opportunity", target_id=opportunity_id,
            )
        )  # fmt: skip
    typer.echo("updated" if n else f"no job {opportunity_id}")


@app.command("find")
def find_cmd(text: str) -> None:
    """Find job ids by company or title text."""
    import sqlalchemy as sa

    from jobintel.db.schema import company, opportunity

    _s, _profile, _rules, engine = _ctx()
    like = f"%{text}%"
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(opportunity.c.id, opportunity.c.title, opportunity.c.status, company.c.name)
            .join(company, company.c.id == opportunity.c.company_id)
            .where(sa.or_(company.c.name.ilike(like), opportunity.c.title.ilike(like)))
            .limit(20)
        ).all()
    for r in rows:
        typer.echo(f"{r.id:5}  [{r.status}]  {r.name}: {r.title}")


if __name__ == "__main__":  # pragma: no cover
    app()
