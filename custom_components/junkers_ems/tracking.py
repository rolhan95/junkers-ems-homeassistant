"""Derived figures: burner cycling and daily meter consumption.

Everything here is plain Python without Home Assistant dependencies, so it can
be tested in isolation and persisted as JSON.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

HOUR = 3600.0
DAY = 24 * HOUR
# Samples are kept a little longer than the largest window.
RETENTION = 25 * HOUR


@dataclass(slots=True)
class BurnerSample:
    """Counter readings of the boiler at a point in time."""

    ts: float
    starts: int
    work_min: int | None


class BurnerStatistics:
    """Burner starts and runtime per start from the boiler's own counters.

    The boiler counts burner starts and burner minutes itself. A sample is
    stored whenever one of the counters changes, so the figures stay correct
    across restarts of Home Assistant.
    """

    def __init__(self) -> None:
        """Initialize without history."""
        self._samples: deque[BurnerSample] = deque()

    def update(self, ts: float, starts: float | None, work_min: float | None) -> bool:
        """Feed the current counters. Returns True if the history changed."""
        if starts is None:
            return False
        starts_i = int(starts)
        work_i = None if work_min is None else int(work_min)

        changed = False
        if self._samples:
            last = self._samples[-1]
            counter_reset = starts_i < last.starts or (
                work_i is not None
                and last.work_min is not None
                and work_i < last.work_min
            )
            if counter_reset or ts < last.ts:
                # Counter was reset or the clock jumped back: start over.
                self._samples.clear()
                changed = True

        if not self._samples or (
            self._samples[-1].starts != starts_i or self._samples[-1].work_min != work_i
        ):
            self._samples.append(BurnerSample(ts, starts_i, work_i))
            changed = True

        return self._prune(ts) or changed

    def _prune(self, ts: float) -> bool:
        """Drop old samples but keep one as baseline for the largest window."""
        cutoff = ts - RETENTION
        removed = False
        while len(self._samples) > 1 and self._samples[1].ts <= cutoff:
            self._samples.popleft()
            removed = True
        return removed

    def _baseline(self, boundary: float) -> BurnerSample | None:
        """Return the counters as they were at ``boundary``.

        This is the newest sample at or before the boundary. If the history
        does not reach back that far, the oldest sample is used.
        """
        if not self._samples:
            return None
        baseline = self._samples[0]
        for sample in self._samples:
            if sample.ts > boundary:
                break
            baseline = sample
        return baseline

    def starts_since(self, boundary: float) -> int | None:
        """Return the number of burner starts since ``boundary``."""
        baseline = self._baseline(boundary)
        if baseline is None:
            return None
        return max(self._samples[-1].starts - baseline.starts, 0)

    def mean_runtime_since(self, boundary: float) -> float | None:
        """Return the mean burner runtime per start in minutes since ``boundary``."""
        baseline = self._baseline(boundary)
        if baseline is None:
            return None
        last = self._samples[-1]
        if last.work_min is None or baseline.work_min is None:
            return None
        starts = last.starts - baseline.starts
        if starts <= 0:
            return None
        return (last.work_min - baseline.work_min) / starts

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return {"samples": [[s.ts, s.starts, s.work_min] for s in self._samples]}

    def restore(self, data: Any) -> None:
        """Restore from :meth:`as_dict`. Invalid data is ignored."""
        self._samples.clear()
        if not isinstance(data, dict):
            return
        for item in data.get("samples", []):
            try:
                ts, starts, work_min = item
                sample = BurnerSample(
                    float(ts), int(starts), None if work_min is None else int(work_min)
                )
            except TypeError, ValueError:
                continue
            if self._samples and sample.ts < self._samples[-1].ts:
                continue
            self._samples.append(sample)


class DailyMeter:
    """Consumption of a continuously counting meter since local midnight."""

    def __init__(self) -> None:
        """Initialize without readings."""
        self._day: date | None = None
        self._start: float | None = None
        self._last: float | None = None
        self._current: float | None = None

    def update(self, today: date, reading: float | None) -> bool:
        """Feed the current meter reading. Returns True if the state changed."""
        if reading is None:
            # Source not available: no value, but keep the day's baseline.
            self._current = None
            return False

        before = (self._day, self._start, self._last)
        if self._day != today or self._start is None:
            if (
                self._day is not None
                and self._last is not None
                and today - self._day == timedelta(days=1)
                and reading >= self._last
            ):
                # Continue from the last reading of the previous day.
                self._start = self._last
            else:
                self._start = reading
            self._day = today
        elif reading < self._start:
            # Meter was replaced or reset.
            self._start = reading

        self._last = reading
        self._current = reading
        return before != (self._day, self._start, self._last)

    @property
    def consumed(self) -> float | None:
        """Return the consumption since midnight, None without a reading."""
        if self._current is None or self._start is None:
            return None
        return max(self._current - self._start, 0.0)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return {
            "day": self._day.isoformat() if self._day else None,
            "start": self._start,
            "last": self._last,
        }

    def restore(self, data: Any) -> None:
        """Restore from :meth:`as_dict`. Invalid data is ignored."""
        if not isinstance(data, dict):
            return
        try:
            day = date.fromisoformat(data["day"]) if data.get("day") else None
            start = None if data.get("start") is None else float(data["start"])
            last = None if data.get("last") is None else float(data["last"])
        except KeyError, TypeError, ValueError:
            return
        self._day, self._start, self._last = day, start, last
        self._current = None
