"""Remote OK public API (https://remoteok.com/api).

Terms: link back to the Remote OK URL (followed link) and mention Remote OK as the
source. The first element of the response is the legal notice, not a job.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import ClassVar

import httpx

from jobintel.sources.base import Posting
from jobintel.sources.http import get

URL = "https://remoteok.com/api"


def parse(payload: list) -> list[Posting]:
    postings = []
    for job in payload:
        if not isinstance(job, dict) or "legal" in job or not job.get("id") or not job.get("position"):
            continue
        low = job.get("salary_min") or None
        high = job.get("salary_max") or None
        epoch = job.get("epoch")
        url = job.get("url") or job.get("apply_url")
        postings.append(
            Posting(
                source="remoteok",
                external_id=str(job["id"]),
                url=url,
                apply_url=job.get("apply_url") or url,
                title=job["position"].strip(),
                company_name=(job.get("company") or "").strip() or "Unknown",
                location_text=job.get("location") or None,
                tags=list(job.get("tags") or []),
                pay_min=float(low) if low else None,
                pay_max=float(high) if high else None,
                pay_currency="USD" if (low or high) else None,
                pay_period="year" if (low or high) else None,
                posted_at=datetime.fromtimestamp(epoch, tz=UTC) if epoch else None,
                description_html=job.get("description") or "",
                raw={"slug": job.get("slug"), "verified": job.get("verified")},
            )
        )
    return postings


class RemoteOKConnector:
    name: ClassVar[str] = "remoteok"
    attribution: ClassVar[str] = "Jobs from Remote OK (remoteok.com)"
    min_interval_hours: ClassVar[float] = 6.0

    def fetch(self, client: httpx.Client) -> Iterable[Posting]:
        response = get(client, URL)
        response.raise_for_status()
        yield from parse(response.json())
