from __future__ import annotations

import json
from pathlib import Path

import httpx

from jobintel.sources import himalayas, hn, remoteok, remotive
from jobintel.sources.http import get, make_client

FIX = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_himalayas_parse():
    postings = himalayas.parse(load("himalayas_search.json"))
    assert [p.company_name for p in postings] == ["Orbit Payments", "Bigco", "Hometown Health"]
    first = postings[0]
    assert first.location_restrictions == []  # worldwide
    assert (first.pay_min, first.pay_max, first.pay_currency, first.pay_period) == (30, 45, "USD", "hour")
    assert first.apply_url.endswith("utm_source=api")  # their terms: pass applicationLink through
    assert first.posted_at is not None and first.posted_at.tzinfo is not None


def test_himalayas_status_path():
    url = "https://himalayas.app/companies/orbit-payments/jobs/backend-engineer-node-js"
    assert himalayas.status_path(url) == (
        "https://himalayas.app/jobs/api/companies/orbit-payments/jobs/backend-engineer-node-js"
    )
    assert himalayas.status_path("https://example.com/x") is None


def test_remotive_parse_salary_and_location():
    postings = remotive.parse(load("remotive.json"))
    junior = postings[0]
    assert junior.location_text == "Worldwide"
    assert (junior.pay_min, junior.pay_max, junior.pay_currency, junior.pay_period) == (
        40000,
        50000,
        "USD",
        "year",
    )
    assert postings[1].pay_min is None


def test_remoteok_skips_legal_notice_and_zero_salary():
    postings = remoteok.parse(load("remoteok.json"))
    assert [p.external_id for p in postings] == ["3001", "3002"]
    assert postings[0].pay_min is None and postings[0].pay_currency is None
    assert postings[1].pay_max == 150000


def test_hn_finds_thread_and_keeps_only_remote_role_posts():
    assert hn.latest_thread_id(load("hn_search.json")) == 46100000
    postings = hn.parse_thread(load("hn_item.json"))
    assert len(postings) == 1
    post = postings[0]
    assert post.company_name == "Quillstack"
    assert post.title == "Founding Engineer"
    assert post.published_emails == ["jobs@quillstack.dev"]
    assert (post.pay_min, post.pay_max, post.pay_period) == (90000, 120000, "year")
    assert post.apply_url == "https://quillstack.dev/careers"


def test_http_get_retries_on_429_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"ok": True})

    waits: list[float] = []
    with make_client(transport=httpx.MockTransport(handler)) as client:
        response = get(client, "https://example.test/x", sleep=waits.append)
    assert response.status_code == 200
    assert waits == [1.0]


def test_user_agent_has_no_contact_unless_configured(monkeypatch):
    from jobintel.sources.http import user_agent

    monkeypatch.delenv("JOBINTEL_CONTACT", raising=False)
    assert "@" not in user_agent()
