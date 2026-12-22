"""Drafting, guards and the Gmail push, with a fake model and a fake Gmail. No network."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa

from jobintel import gmail
from jobintel.db.engine import get_engine, upgrade_to_head
from jobintel.db.schema import company, contact, draft, opportunity, thread
from jobintel.lint import load_ruleset
from jobintel.outreach.drafter import DraftOut
from jobintel.outreach.mailbox import followups_due, push, sync
from jobintel.outreach.prompt import build_messages, contact_first_name, extract_sections
from jobintel.outreach.service import OutreachError, build_request, draft_with, store_draft
from jobintel.profile import load_profile

NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)

GOOD_BODY = """Hi Quillstack team,

I saw you're hiring a backend engineer for your developer tools.

- Cut a nightly report job from 40 minutes to 6 minutes by replacing per-row queries with a single batched query.

Would love 10 minutes if this resonates. My [portfolio](https://example.dev) has more."""


class FakeDrafter:
    name = "fake"

    def __init__(self, *outs: DraftOut) -> None:
        self.outs = list(outs)
        self.calls: list[tuple[str, str]] = []

    def write(self, system: str, user: str) -> DraftOut:
        self.calls.append((system, user))
        return self.outs.pop(0)


@pytest.fixture
def world(tmp_settings):
    upgrade_to_head(tmp_settings)
    engine = get_engine(tmp_settings)
    with engine.begin() as conn:
        cid = conn.execute(sa.insert(company).values(key="quillstack", name="Quillstack")).inserted_primary_key[0]
        oid = conn.execute(
            sa.insert(opportunity).values(
                company_id=cid, title="Backend Engineer", title_key="backend-engineer", role_family="backend",
                tier="A", india_eligibility="yes", location_text="Worldwide", description="TypeScript and Postgres.",
                first_seen_at=NOW, last_seen_at=NOW, gates_passed=True, verify_status="unverified", score=80,
            )
        ).inserted_primary_key[0]  # fmt: skip
    profile = load_profile(tmp_settings.profile_dir)
    return tmp_settings, engine, profile, load_ruleset(tmp_settings.profile_dir), cid, oid


def _add_contact(engine, cid, email="jobs@quillstack.dev", source="published"):
    with engine.begin() as conn:
        conn.execute(sa.insert(contact).values(company_id=cid, name="jobs", email=email, email_source=source))


def test_no_contact_means_no_draft(world):
    _s, engine, profile, rules, _cid, oid = world
    with engine.begin() as conn, pytest.raises(OutreachError, match="no usable contact"):
        draft_with(conn, profile, rules, FakeDrafter(), oid, tenant="local", candidate="Asha Rao")


def test_prompt_contains_only_allowed_facts(world):
    _s, engine, profile, _rules, cid, oid = world
    _add_contact(engine, cid)
    with engine.connect() as conn:
        req = build_request(conn, profile, "local", oid)
    keys = {f.key for f in req.facts}
    assert "metric.example-labs-users" in keys  # CHECK facts are fine for startups
    system, user = build_messages(req, "Asha Rao")
    assert "ONLY the facts" in system and "jobs@quillstack.dev" in user


def test_good_draft_passes_and_is_stored(world):
    _s, engine, profile, rules, cid, oid = world
    _add_contact(engine, cid)
    out = DraftOut("Backend Engineer: batched queries", GOOD_BODY, ["example-labs.report-job"])
    with engine.begin() as conn:
        result = draft_with(conn, profile, rules, FakeDrafter(out), oid, tenant="local", candidate="Asha Rao")
        row = conn.execute(sa.select(draft)).one()
        status = conn.execute(sa.select(opportunity.c.status)).scalar_one()
    assert result.report.ok and result.attempts == 1
    assert row.lint_ok and row.status == "pending" and status == "drafted"


def test_invented_number_triggers_one_retry_with_feedback(world):
    _s, engine, profile, rules, cid, oid = world
    _add_contact(engine, cid)
    bad = DraftOut("Hi", GOOD_BODY.replace("40 minutes", "90 minutes"), ["example-labs.report-job"])
    good = DraftOut("Backend Engineer: batched queries", GOOD_BODY, ["example-labs.report-job"])
    fake = FakeDrafter(bad, good)
    with engine.begin() as conn:
        result = draft_with(conn, profile, rules, fake, oid, tenant="local", candidate="Asha Rao")
    assert result.attempts == 2 and result.report.ok
    assert "number '90'" in fake.calls[1][1]


def test_banned_claim_and_unknown_fact_are_caught(world):
    _s, engine, profile, rules, cid, oid = world
    _add_contact(engine, cid)
    with engine.begin() as conn:
        req = build_request(conn, profile, "local", oid)
        _id, report = store_draft(
            conn, profile, rules, req,
            DraftOut("Hi", "Hi team, I am a 10x engineer. <Name>", ["made.up.key"]),
            tenant="local", engine="manual",
        )  # fmt: skip
    joined = " ".join(report.problems)
    assert not report.ok
    assert "ten-x-engineer" in joined and "made.up.key" in joined and "unfilled-placeholder" in joined


def test_first_name_only_from_trusted_sources():
    assert contact_first_name("Priya Sharma", "x@y.z") == "Priya"
    assert contact_first_name(None, "priya.sharma@acme.dev") == "Priya"
    assert contact_first_name(None, "jsmith@acme.dev") is None
    assert contact_first_name(None, "jobs@acme.dev") is None


def test_extract_sections():
    md = "# T\n## 1. A\na\n## 2. B\nb\n## 10. C\nc\n"
    assert extract_sections(md, ("2", "10")) == "## 2. B\nb\n## 10. C\nc"


# ---------------------------------------------------------------- Gmail (fake service)


class _Exec:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeGmail:
    """Just enough of the Gmail API surface for drafts.create / drafts.get / threads.get."""

    def __init__(self):
        self.created: list[dict] = []
        self.sent = False
        self.replied = False

    def users(self):
        return self

    def drafts(self):
        return self

    def threads(self):
        return self

    def create(self, userId, body):
        self.created.append(body)
        return _Exec(lambda: {"id": "d1", "message": {"id": "m1", "threadId": "t1"}})

    def get(self, userId, id, format=None):
        if id == "d1":
            if self.sent:
                from googleapiclient.errors import HttpError

                class _Resp(dict):
                    status = 404
                    reason = "Not Found"

                def boom():
                    raise HttpError(_Resp(), b"not found")

                return _Exec(boom)
            return _Exec(lambda: {"id": "d1"})
        messages = [{"labelIds": ["SENT"], "internalDate": str(int(NOW.timestamp() * 1000))}]
        if self.replied:
            messages.append({"labelIds": ["INBOX"], "internalDate": str(int(NOW.timestamp() * 1000) + 3_600_000)})
        return _Exec(lambda: {"messages": messages})


def test_push_sync_and_followups(world):
    _s, engine, profile, rules, cid, oid = world
    _add_contact(engine, cid)
    out = DraftOut("Backend Engineer: batched queries", GOOD_BODY, ["example-labs.report-job"])
    fake = FakeGmail()
    with engine.begin() as conn:
        did = draft_with(conn, profile, rules, FakeDrafter(out), oid, tenant="local", candidate="Asha Rao").draft_id
        assert push(conn, fake, profile, did, tenant="local", now=NOW) == "d1"
        with pytest.raises(OutreachError, match="pushed"):
            push(conn, fake, profile, did, tenant="local", now=NOW)
    raw = fake.created[0]["message"]["raw"]
    import base64
    import email
    from email import policy

    msg = email.message_from_bytes(base64.urlsafe_b64decode(raw), policy=policy.default)
    html = msg.get_body(preferencelist=("html",)).get_content()
    assert msg["To"] == "jobs@quillstack.dev" and 'href="https://example.dev"' in html

    with engine.begin() as conn:  # still a draft in Gmail: nothing changes
        assert sync(conn, fake, profile, tenant="local").sent == 0
    fake.sent = True
    with engine.begin() as conn:
        assert sync(conn, fake, profile, tenant="local").sent == 1
        assert conn.execute(sa.select(opportunity.c.status)).scalar_one() == "contacted"
        due = conn.execute(sa.select(thread.c.follow_up_due)).scalar_one()
    assert due == gmail.add_working_days(NOW.date(), 5)
    with engine.connect() as conn:
        assert followups_due(conn, tenant="local", today=date(2027, 1, 1))
    fake.replied = True
    with engine.begin() as conn:
        assert sync(conn, fake, profile, tenant="local").replied == 1
    with engine.connect() as conn:
        assert not followups_due(conn, tenant="local", today=date(2027, 1, 1))


def test_failing_draft_is_never_pushed(world):
    _s, engine, profile, rules, cid, oid = world
    _add_contact(engine, cid)
    with engine.begin() as conn:
        req = build_request(conn, profile, "local", oid)
        did, _ = store_draft(
            conn, profile, rules, req, DraftOut("Hi", "I am a 10x engineer", []), tenant="local", engine="manual"
        )
        with pytest.raises(OutreachError, match="failed the checks"):
            push(conn, FakeGmail(), profile, did, tenant="local", now=NOW)


def test_markdown_rendering():
    html = gmail.markdown_to_html("Hi **A**,\n\n- one [x](https://x.dev)\n- two")
    assert '<a href="https://x.dev">x</a>' in html and "<li>" in html and "<b>A</b>" in html
    assert gmail.markdown_to_text("see [x](https://x.dev)") == "see x (https://x.dev)"
    assert gmail.add_working_days(date(2026, 12, 11), 1) == date(2026, 12, 14)  # Friday -> Monday
