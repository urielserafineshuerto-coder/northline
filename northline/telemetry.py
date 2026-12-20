"""Observability: counters and latency tracking (stdlib only)."""

from __future__ import annotations

import time
from collections import Counter, deque
from math import ceil
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Telemetry:
    counters: Counter[str] = field(default_factory=Counter)
    _latencies: deque[float] = field(default_factory=lambda: deque(maxlen=1000))

    def incr(self, name: str, n: int = 1) -> None:
        self.counters[name] += n

    def observe_latency(self, seconds: float) -> None:
        self._latencies.append(seconds)

    def latency_p99_ms(self) -> float:
        if not self._latencies:
            return 0.0
        ordered = sorted(self._latencies)
        idx = max(0, ceil(len(ordered) * 0.99) - 1)
        return ordered[idx] * 1000.0

    def snapshot(self) -> dict[str, Any]:
        return {
            "counters": dict(self.counters),
            "latency_p99_ms": self.latency_p99_ms(),
            "samples": len(self._latencies),
        }


class Timer:
    """Context manager recording elapsed time into a Telemetry."""

    def __init__(self, telemetry: Telemetry) -> None:
        self._t = telemetry
        self._start = 0.0

    def __enter__(self) -> "Timer":
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc: object) -> None:
        self._t.observe_latency(time.perf_counter() - self._start)
