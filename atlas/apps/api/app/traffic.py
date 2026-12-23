"""Counts requests: to refuse a flood from one address, and for monitoring. In memory, which suits the single API process."""

from __future__ import annotations

import threading
import time
from collections import Counter, defaultdict

QUIET_PATHS = ("/api/v1/health", "/api/v1/ready", "/api/v1/metrics")  # asked by machines, all the time: left out of the numbers

_lock = threading.Lock()
_minute = 0
_seen: Counter[str] = Counter()
_answers: Counter[str] = Counter()
_seconds: defaultdict[str, float] = defaultdict(float)
_started = time.time()


def too_many(address: str, limit: int) -> bool:
    """Count one request. The counts start again every minute, so memory never grows for long."""
    global _minute
    minute = int(time.monotonic() // 60)
    with _lock:
        if minute != _minute:
            _minute = minute
            _seen.clear()
        _seen[address] += 1
        return 0 < limit < _seen[address]


def record(status: int, seconds: float) -> None:
    group = f"{status // 100}xx"
    with _lock:
        _answers[group] += 1
        _seconds[group] += seconds


def report(jobs: dict[str, int]) -> str:
    """The text format of Prometheus. Numbers of the whole server only: no workspace, person or address."""
    with _lock:
        answers, seconds = dict(_answers), dict(_seconds)
    lines = ["# TYPE atlas_start_time_seconds gauge", f"atlas_start_time_seconds {_started:.0f}",
             "# TYPE atlas_requests_total counter", *(f'atlas_requests_total{{status="{k}"}} {v}' for k, v in sorted(answers.items())),
             "# TYPE atlas_request_seconds_total counter",
             *(f'atlas_request_seconds_total{{status="{k}"}} {v:.3f}' for k, v in sorted(seconds.items())),
             "# TYPE atlas_jobs gauge", *(f'atlas_jobs{{status="{k}"}} {v}' for k, v in sorted(jobs.items()))]
    return "\n".join(lines) + "\n"
