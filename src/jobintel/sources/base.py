"""Connector contract.

A connector turns one source's API response into `Posting` objects. Parsing is a
pure function (`parse`) so it is tested against recorded payloads; only `fetch`
touches the network, through the shared polite HTTP client.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any, ClassVar, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field


class Posting(BaseModel):
    """One job as a source describes it, before any judgement."""

    model_config = ConfigDict(extra="forbid")

    source: str
    external_id: str
    url: str  # listing page on the source (used for attribution and links)
    apply_url: str | None = None
    title: str
    company_name: str
    company_domain: str | None = None
    location_text: str | None = None  # free text, e.g. "Worldwide", "USA only"
    location_restrictions: list[str] | None = None  # structured list; [] means worldwide
    timezone_offsets: list[float] | None = None  # accepted UTC offsets; [] or None = any
    employment_type: str | None = None
    seniority_hints: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    pay_min: float | None = None
    pay_max: float | None = None
    pay_currency: str | None = None
    pay_period: str | None = None  # hour, week, fortnight, month, year
    posted_at: datetime | None = None
    description_html: str = ""
    published_emails: list[str] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class Connector(Protocol):
    name: ClassVar[str]
    attribution: ClassVar[str]
    min_interval_hours: ClassVar[float]

    def fetch(self, client: httpx.Client) -> Iterable[Posting]: ...
