from __future__ import annotations

import httpx

from jobintel.discovery import (
    BoardJob,
    BoardRef,
    domains_from_text,
    email_rank,
    explore_site,
    find_boards,
    guessed_domains,
    list_board,
    match_title,
    registrable_domain,
    site_matches,
)
from jobintel.pipeline.verify import decide
from jobintel.sources.http import make_client

HOME = """<html><head><title>Quillstack - developer tools</title></head><body>
<a href="/careers">Careers</a> <a href="/about">About</a> <a href="https://twitter.com/quill">X</a>
<a href="mailto:hello@quillstack.dev">Say hi</a></body></html>"""
CAREERS = """<html><head><title>Careers | Quillstack</title></head><body>
Write to jobs@quillstack.dev or our founder priya@quillstack.dev. Not: noreply@quillstack.dev, privacy@quillstack.dev,
someone@othermail.example. Open roles: <a href="https://jobs.ashbyhq.com/quillstack">see all</a></body></html>"""


def _site(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == "https://quillstack.dev/":
        return httpx.Response(200, text=HOME, headers={"content-type": "text/html"})
    if url == "https://quillstack.dev/careers":
        return httpx.Response(200, text=CAREERS, headers={"content-type": "text/html"})
    if url == "https://quillstack.com/":  # a different company squatting the name
        return httpx.Response(200, text="<title>Totally Unrelated Shop</title>", headers={"content-type": "text/html"})
    if request.url.host == "api.ashbyhq.com":
        return httpx.Response(
            200,
            json={"jobs": [{"title": "Founding Engineer", "jobUrl": "https://jobs.ashbyhq.com/quillstack/abc"}]},
        )
    return httpx.Response(404)


def test_domain_helpers():
    assert registrable_domain("www.careers.acme.co.in") == "acme.co.in"
    assert domains_from_text("apply https://himalayas.app/x or https://acme.ai/jobs and https://www.acme.ai") == [
        "acme.ai"
    ]
    assert guessed_domains("Quillstack Inc.")[:2] == ["quillstack.com", "quillstack.ai"]
    assert site_matches("<title>Careers | Quillstack</title>", "Quillstack")
    assert not site_matches("<title>Totally Unrelated Shop</title>", "Quillstack")


def test_email_ranking_prefers_people_and_hiring_inboxes():
    assert email_rank("priya@acme.dev") == 0
    assert email_rank("founders@acme.dev") == 1
    assert email_rank("jobs@acme.dev") == 2
    assert email_rank("hello@acme.dev") == 3
    assert email_rank("noreply@acme.dev") is None
    assert email_rank("privacy@acme.dev") is None


def test_explore_site_from_a_guessed_domain_rejects_wrong_sites():
    with make_client(transport=httpx.MockTransport(_site)) as client:
        found = explore_site(client, "Quillstack", [])
    assert found.domain == "quillstack.dev"  # .com was a different company; .dev matched
    emails = [e for e, _, _ in found.emails]
    assert emails[0] == "priya@quillstack.dev"
    assert set(emails) == {"priya@quillstack.dev", "jobs@quillstack.dev", "hello@quillstack.dev"}
    assert BoardRef("ashby", "quillstack") in found.boards


def test_board_lookup_and_title_match():
    with make_client(transport=httpx.MockTransport(_site)) as client:
        jobs = list_board(client, BoardRef("ashby", "quillstack"))
    assert match_title("Founding Engineer (Remote)", jobs).url.endswith("/abc")
    assert match_title("Head of Sales", jobs) is None
    assert match_title("Backend Engineer", [BoardJob("Senior Backend Engineer, Payments", "u")]) is None


def test_find_boards_variants():
    text = "https://boards.greenhouse.io/acme/jobs/1 https://jobs.lever.co/acme-labs https://jobs.ashbyhq.com/acme"
    assert {(b.kind, b.org) for b in find_boards(text)} == {
        ("greenhouse", "acme"),
        ("lever", "acme-labs"),
        ("ashby", "acme"),
    }


def test_board_result_drives_verification():
    assert decide(None, None, 3, 0, 30, board_listed=True)[0] == "verified"
    assert decide(None, True, 3, 0, 30, board_listed=False) == ("suspect", "not listed on the company's job board")
    assert decide(None, True, 3, 0, 30, board_listed=None)[0] == "unverified"
