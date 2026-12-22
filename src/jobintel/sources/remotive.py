"""Remotive public API (https://github.com/remotive-com/remote-jobs-api).

Terms: link back to the Remotive URL and name Remotive as the source; don't submit
jobs to third-party sites; jobs are delayed 24 h; at most about 4 calls a day.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import ClassVar

import httpx

from jobintel.sources.base import Posting
from jobintel.sources.http import get
from jobintel.text import parse_salary

URL = "https://remotive.com/api/remote-jobs"


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse(payload: dict) -> list[Posting]:
    postings = []
    for job in payload.get("jobs", []):
        if not job.get("id") or not job.get("title"):
            continue
        low, high, currency, period = parse_salary(job.get("salary"))
        postings.append(
            Posting(
                source="remotive",
                external_id=str(job["id"]),
                url=job["url"],
                apply_url=job["url"],
                title=job["title"].strip(),
                company_name=(job.get("company_name") or "").strip() or "Unknown",
                location_text=job.get("candidate_required_location"),
                employment_type=job.get("job_type") or None,
                tags=list(job.get("tags") or []),
                pay_min=low,
                pay_max=high,
                pay_currency=currency,
                pay_period=period,
                posted_at=_date(job.get("publication_date")),
                description_html=job.get("description") or "",
                raw={"category": job.get("category"), "salary": job.get("salary")},
            )
        )
    return postings


class RemotiveConnector:
    name: ClassVar[str] = "remotive"
    attribution: ClassVar[str] = "Jobs from Remotive (remotive.com)"
    min_interval_hours: ClassVar[float] = 8.0  # they ask for at most ~4 calls a day

    def __init__(self, category: str = "software-dev") -> None:
        self.category = category

    def fetch(self, client: httpx.Client) -> Iterable[Posting]:
        response = get(client, URL, params={"category": self.category})
        response.raise_for_status()
        yield from parse(response.json())
