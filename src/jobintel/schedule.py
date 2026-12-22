"""A tiny in-process daily scheduler for the `scheduler` container.

Why not cron: one less moving part in the image, the schedule lives in the same
code as everything else, and it is unit-testable (`next_run_at` is pure).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def parse_hhmm(value: str) -> tuple[int, int]:
    hours, minutes = value.split(":", 1)
    h, m = int(hours), int(minutes)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"not a time of day: {value}")
    return h, m


def next_run_at(now: datetime, at: str, tz: str) -> datetime:
    """The next occurrence of `at` (HH:MM) in timezone `tz`, strictly after `now`."""
    zone = ZoneInfo(tz)
    local_now = now.astimezone(zone)
    h, m = parse_hhmm(at)
    candidate = local_now.replace(hour=h, minute=m, second=0, microsecond=0)
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return candidate


def run_forever(
    job: Callable[[], None],
    *,
    at: str,
    tz: str,
    log: Callable[[str], None] = print,
    now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    sleep: Callable[[float], None] = time.sleep,
    max_runs: int | None = None,
) -> None:
    runs = 0
    while max_runs is None or runs < max_runs:
        target = next_run_at(now(), at, tz)
        log(f"next run at {target.isoformat()}")
        while (remaining := (target - now()).total_seconds()) > 0:
            sleep(min(remaining, 300.0))  # wake every 5 min so clock changes don't drift us
        try:
            job()
        except Exception as exc:  # a failed run must not kill the scheduler
            log(f"run failed: {type(exc).__name__}: {exc}")
        runs += 1
