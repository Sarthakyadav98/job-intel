"""Himalayas remote jobs API (https://himalayas.app/docs/remote-jobs-api).

Free, no key needed. Terms: use `applicationLink` for every Apply action, credit
Himalayas visibly, don't pass jobs to third parties, remove expired jobs. A free key
(HIMALAYAS_API_KEY) raises limits to 60 requests a minute.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import ClassVar

import httpx

from jobintel.sources.base import Posting
from jobintel.sources.http import get

BASE = "https://himalayas.app/jobs/api"

_PERIOD = {
    "hourly": "hour",
    "weekly": "week",
    "fortnightly": "fortnight",
    "monthly": "month",
    "annual": "year",
}


def parse(payload: dict) -> list[Posting]:
    postings = []
    for job in payload.get("jobs", []):
        guid = job.get("guid") or job.get("applicationLink")
        if not guid or not job.get("title") or not job.get("companyName"):
            continue
        pub = job.get("pubDate")
        postings.append(
            Posting(
                source="himalayas",
                external_id=guid,
                url=guid,
                apply_url=job.get("applicationLink") or guid,
                title=job["title"].strip(),
                company_name=job["companyName"].strip(),
                location_restrictions=list(job.get("locationRestrictions") or []),
                timezone_offsets=[float(x) for x in job.get("timezoneRestrictions") or []],
                employment_type=job.get("employmentType"),
                seniority_hints=list(job.get("seniority") or []),
                tags=list(job.get("categories") or []),
                pay_min=job.get("minSalary"),
                pay_max=job.get("maxSalary"),
                pay_currency=job.get("currency"),
                pay_period=_PERIOD.get(job.get("salaryPeriod") or "annual", "year"),
                posted_at=datetime.fromtimestamp(pub, tz=UTC) if pub else None,
                description_html=job.get("description") or job.get("excerpt") or "",
                raw={k: job.get(k) for k in ("companySlug", "expiryDate", "parentCategories")},
            )
        )
    return postings


def status_path(job_url: str) -> str | None:
    """'https://himalayas.app/companies/acme/jobs/backend-dev' -> the single-job API URL."""
    marker = "himalayas.app/companies/"
    if marker not in job_url:
        return None
    tail = job_url.split(marker, 1)[1].split("?", 1)[0].strip("/")
    parts = tail.split("/")
    if len(parts) != 3 or parts[1] != "jobs":
        return None
    return f"{BASE}/companies/{parts[0]}/jobs/{parts[2]}"


class HimalayasConnector:
    name: ClassVar[str] = "himalayas"
    attribution: ClassVar[str] = "Jobs from Himalayas (himalayas.app)"
    min_interval_hours: ClassVar[float] = 6.0

    def __init__(self, queries: Sequence[str], country: str = "India", pages: int = 2) -> None:
        self.queries = list(queries)
        self.country = country
        self.pages = pages

    def fetch(self, client: httpx.Client) -> Iterable[Posting]:
        key = os.environ.get("HIMALAYAS_API_KEY")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        seen: set[str] = set()
        for query in self.queries:
            for page in range(1, self.pages + 1):
                params = {"q": query, "country": self.country, "sort": "recent", "page": page, "ai_training": "hide"}
                response = get(client, f"{BASE}/search", params=params, headers=headers)
                response.raise_for_status()
                batch = parse(response.json())
                if not batch:
                    break
                for posting in batch:
                    if posting.external_id not in seen:
                        seen.add(posting.external_id)
                        yield posting
