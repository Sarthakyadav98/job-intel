"""Hacker News "Ask HN: Who is hiring?" via the Algolia HN API.

The monthly thread is posted by the `whoishiring` account. Each top-level comment
is one company; by convention its first line is "Company | Role | Location | ...".
Many posts include a contact address, which we keep as a *published* contact.
Only posts that mention remote work in the first line are kept.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import ClassVar

import httpx

from jobintel.sources.base import Posting
from jobintel.sources.http import get
from jobintel.text import find_emails, html_to_text, parse_salary

API = "https://hn.algolia.com/api/v1"
ITEM_URL = "https://news.ycombinator.com/item?id={id}"

_ROLE = re.compile(
    r"engineer|developer|programmer|sde|swe|full[- ]?stack|backend|back-end|founding|intern", re.IGNORECASE
)
_URL = re.compile(r"https?://[^\s|)]+")


def latest_thread_id(search_payload: dict) -> int | None:
    for hit in search_payload.get("hits", []):
        if (hit.get("title") or "").lower().startswith("ask hn: who is hiring"):
            return int(hit["objectID"])
    return None


def _first_line(text: str) -> str:
    return text.split("\n", 1)[0].strip()


def parse_comment(comment: dict) -> Posting | None:
    raw_html = comment.get("text") or ""
    if not raw_html or comment.get("type", "comment") != "comment":
        return None
    text = html_to_text(raw_html)
    header = _first_line(text)
    if "remote" not in header.lower():
        return None
    parts = [p.strip() for p in header.split("|") if p.strip()]
    if len(parts) < 2:
        return None
    company = re.sub(r"\s*\(.*?\)\s*$", "", parts[0]).strip() or parts[0]
    role = next((p for p in parts[1:] if _ROLE.search(p)), None)
    if role is None:
        return None
    location = next((p for p in parts[1:] if "remote" in p.lower()), None)
    created = comment.get("created_at_i")
    low, high, currency, period = parse_salary(header)
    links = _URL.findall(text)
    return Posting(
        source="hn",
        external_id=str(comment["id"]),
        url=ITEM_URL.format(id=comment["id"]),
        apply_url=links[0] if links else ITEM_URL.format(id=comment["id"]),
        title=role[:200],
        company_name=company[:200],
        location_text=location,
        pay_min=low,
        pay_max=high,
        pay_currency=currency,
        pay_period=period,
        posted_at=datetime.fromtimestamp(created, tz=UTC) if created else None,
        description_html=raw_html,
        published_emails=find_emails(text),
        raw={"author": comment.get("author"), "header": header, "links": links[:5]},
    )


def parse_thread(item_payload: dict) -> list[Posting]:
    postings = []
    for child in item_payload.get("children", []):
        posting = parse_comment(child)
        if posting is not None:
            postings.append(posting)
    return postings


class HNWhoIsHiringConnector:
    name: ClassVar[str] = "hn"
    attribution: ClassVar[str] = "Ask HN: Who is hiring? (news.ycombinator.com)"
    min_interval_hours: ClassVar[float] = 12.0

    def fetch(self, client: httpx.Client) -> Iterable[Posting]:
        search = get(client, f"{API}/search_by_date", params={"tags": "story,author_whoishiring", "hitsPerPage": 10})
        search.raise_for_status()
        thread_id = latest_thread_id(search.json())
        if thread_id is None:
            return
        item = get(client, f"{API}/items/{thread_id}")
        item.raise_for_status()
        yield from parse_thread(item.json())
