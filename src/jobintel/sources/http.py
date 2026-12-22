"""One polite HTTP client for every connector and checker.

Identifies itself, times out, honours Retry-After on 429/503 and backs off on
network errors. Retries are few on purpose: a source that keeps failing is
reported in the run summary, not hammered.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

import httpx

from jobintel import __version__

RETRY_STATUSES = {429, 502, 503, 504}


def user_agent() -> str:
    contact = os.environ.get("JOBINTEL_CONTACT")  # optional: set it yourself if a source asks
    suffix = f"; {contact}" if contact else ""
    return f"jobintel/{__version__} (personal job search{suffix})"


def make_client(transport: httpx.BaseTransport | None = None, timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": user_agent(), "Accept": "application/json"},
        timeout=timeout,
        follow_redirects=True,
        transport=transport,
    )


def get(
    client: httpx.Client,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    retries: int = 2,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """GET with limited retries. Returns the last response; raises only on network failure."""
    attempt = 0
    while True:
        try:
            response = client.get(url, params=params, headers=headers)
        except httpx.TransportError:
            if attempt >= retries:
                raise
            sleep(2.0 * (attempt + 1))
            attempt += 1
            continue
        if response.status_code in RETRY_STATUSES and attempt < retries:
            retry_after = response.headers.get("Retry-After", "")
            wait = float(retry_after) if retry_after.isdigit() else 5.0 * (attempt + 1)
            sleep(min(wait, 120.0))
            attempt += 1
            continue
        return response
