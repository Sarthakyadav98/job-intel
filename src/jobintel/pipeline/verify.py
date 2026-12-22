"""Ghost-job defence: is the role still live on the company's own board?

Checks, strongest first:
1. The company's ATS (Greenhouse, Lever, Ashby) still lists the job id.
2. The source itself still lists it (Himalayas has a status endpoint).
3. Age and reposting, when nothing can be checked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import httpx

from jobintel.sources.himalayas import status_path
from jobintel.sources.http import get

AtsKind = Literal["greenhouse", "lever", "ashby"]

_ATS_PATTERNS: list[tuple[AtsKind, re.Pattern[str]]] = [
    (
        "greenhouse",
        re.compile(r"https?://(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?P<org>[\w-]+)/jobs/(?P<id>\d+)", re.I),
    ),
    (
        "lever",
        re.compile(r"https?://jobs(?:\.eu)?\.lever\.co/(?P<org>[\w.-]+)/(?P<id>[0-9a-f-]{36})", re.I),
    ),
    (
        "ashby",
        re.compile(r"https?://jobs\.ashbyhq\.com/(?P<org>[\w.%-]+)/(?P<id>[0-9a-f-]{36})", re.I),
    ),
]


@dataclass(frozen=True)
class AtsRef:
    kind: AtsKind
    org: str
    job_id: str
    url: str


def find_ats(*texts: str | None) -> AtsRef | None:
    for text in texts:
        if not text:
            continue
        for kind, pattern in _ATS_PATTERNS:
            m = pattern.search(text)
            if m:
                return AtsRef(kind=kind, org=m["org"], job_id=m["id"].lower(), url=m.group(0))
    return None


def check_ats(client: httpx.Client, ref: AtsRef) -> bool | None:
    """True = still listed, False = gone, None = couldn't tell."""
    try:
        if ref.kind == "greenhouse":
            r = get(client, f"https://boards-api.greenhouse.io/v1/boards/{ref.org}/jobs/{ref.job_id}")
            return {200: True, 404: False}.get(r.status_code)
        if ref.kind == "lever":
            r = get(client, f"https://api.lever.co/v0/postings/{ref.org}/{ref.job_id}")
            return {200: True, 404: False}.get(r.status_code)
        if ref.kind == "ashby":
            r = get(client, f"https://api.ashbyhq.com/posting-api/job-board/{ref.org}")
            if r.status_code != 200:
                return None
            jobs = r.json().get("jobs", [])
            blob = " ".join(f"{j.get('id', '')} {j.get('jobUrl', '')} {j.get('applyUrl', '')}" for j in jobs)
            return ref.job_id in blob.lower()
    except (httpx.HTTPError, ValueError):
        return None
    return None


def check_source(client: httpx.Client, source: str, url: str | None) -> bool | None:
    if source != "himalayas" or not url:
        return None
    path = status_path(url)
    if path is None:
        return None
    try:
        r = get(client, path)
    except httpx.HTTPError:
        return None
    return {200: True, 410: False}.get(r.status_code)


def decide(
    ats_live: bool | None,
    source_live: bool | None,
    age_days: float | None,
    repost_count: int,
    stale_after_days: int,
    board_listed: bool | None = None,
) -> tuple[str, str]:
    """(verify_status, human-readable detail)."""
    if ats_live is False:
        return "dead", "no longer on the company's job board"
    if source_live is False:
        return "dead", "closed on the source"
    if ats_live is True or (ats_live is None and board_listed is True):
        return "verified", "live on the company's job board"
    if board_listed is False:
        return "suspect", "not listed on the company's job board"
    if age_days is not None and age_days > stale_after_days:
        return "suspect", f"posted {int(age_days)} days ago"
    if repost_count >= 2:
        return "suspect", f"reposted {repost_count} times"
    if source_live is True:
        return "unverified", "open on the source; company board not found"
    return "unverified", "couldn't check the company board"
