"""End-to-end run against fixtures through a mock transport: no network."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import sqlalchemy as sa

from jobintel.db.engine import get_engine
from jobintel.db.schema import company, contact, opportunity, raw_posting
from jobintel.pipeline.run import run_pipeline, shortlist
from jobintel.profile import load_profile
from jobintel.schedule import next_run_at

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)


def _fixture(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _transport(closed_greenhouse: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        host = request.url.host
        if host == "himalayas.app" and "/jobs/api/search" in url:
            page = request.url.params.get("page")
            return httpx.Response(200, json=_fixture("himalayas_search.json") if page == "1" else {"jobs": []})
        if host == "himalayas.app" and "/jobs/api/companies/" in url:
            return httpx.Response(200, json={"job": {}})
        if host == "remotive.com":
            return httpx.Response(200, json=_fixture("remotive.json"))
        if host == "remoteok.com":
            return httpx.Response(200, json=_fixture("remoteok.json"))
        if host == "hn.algolia.com" and "search_by_date" in url:
            return httpx.Response(200, json=_fixture("hn_search.json"))
        if host == "hn.algolia.com" and "/items/" in url:
            return httpx.Response(200, json=_fixture("hn_item.json"))
        if host == "boards-api.greenhouse.io":
            return httpx.Response(404 if closed_greenhouse else 200, json={"id": 4012345})
        if host == "api.ashbyhq.com":
            return httpx.Response(
                200,
                json={"jobs": [{"jobUrl": "https://jobs.ashbyhq.com/orbit/8f14e45f-ceea-467a-9a36-dedd4bea2543"}]},
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _run(tmp_settings, **kw):
    prefs = load_profile(tmp_settings.profile_dir).preferences
    with httpx.Client(transport=kw.pop("transport", _transport())) as client:
        return run_pipeline(tmp_settings, prefs, client=client, now=kw.pop("now", NOW), **kw)


def test_full_run_dedupes_verifies_and_shortlists(tmp_settings):
    summary = _run(tmp_settings)
    assert {s.name: s.items for s in summary.sources} == {
        "himalayas": 3,
        "remotive": 2,
        "remoteok": 2,
        "hn": 1,
    }
    assert not any(s.error for s in summary.sources)

    engine = get_engine(tmp_settings)
    with engine.connect() as conn:
        keys = conn.execute(sa.select(company.c.key)).scalars().all()
        assert keys.count("orbit-payments") == 1  # "Orbit Payments" and "Orbit Payments Inc." merged
        emails = conn.execute(sa.select(contact.c.email)).scalars().all()
        assert emails == ["jobs@quillstack.dev"]
        statuses = dict(conn.execute(sa.select(opportunity.c.title, opportunity.c.verify_status)).all())
    assert statuses["Junior Backend Developer"] == "verified"  # live on Greenhouse
    assert statuses["Backend Engineer (Node.js)"] == "verified"  # live on Ashby

    top = shortlist(tmp_settings, limit=10)
    titles = [i.title for i in top]
    assert "Senior Staff Engineer" not in titles  # senior gate
    assert "Full Stack Developer" not in titles  # US only
    assert "Sales Manager" not in titles
    assert top == sorted(top, key=lambda i: -i.score)

    misses = shortlist(tmp_settings, limit=10, near_misses=True)
    assert any("senior" in "; ".join(m.failed) for m in misses)


def test_second_run_respects_min_interval_and_force(tmp_settings):
    _run(tmp_settings)
    again = _run(tmp_settings)
    assert all(s.skipped for s in again.sources)
    forced = _run(tmp_settings, force=True)
    assert not any(s.skipped for s in forced.sources)
    with get_engine(tmp_settings).connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(raw_posting)).scalar_one() == 8


def test_closed_on_company_board_is_dead_and_dropped(tmp_settings):
    _run(tmp_settings, transport=_transport(closed_greenhouse=True))
    titles = [i.title for i in shortlist(tmp_settings, limit=10)]
    assert "Junior Backend Developer" not in titles


def test_failing_source_does_not_stop_the_others(tmp_settings):
    base = _transport()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "remoteok.com":
            return httpx.Response(500)
        return base.handle_request(request)

    summary = _run(tmp_settings, transport=httpx.MockTransport(handler))
    by_name = {s.name: s for s in summary.sources}
    assert by_name["remoteok"].error
    assert by_name["himalayas"].items == 3


def test_next_run_at_is_in_local_time():
    nxt = next_run_at(datetime(2026, 12, 9, 3, 0, tzinfo=UTC), "07:40", "Asia/Kolkata")  # 08:30 IST now
    assert (nxt.day, nxt.hour, nxt.minute) == (10, 7, 40)
    earlier = next_run_at(datetime(2026, 12, 9, 1, 0, tzinfo=UTC), "07:40", "Asia/Kolkata")  # 06:30 IST
    assert (earlier.day, earlier.hour) == (9, 7)
