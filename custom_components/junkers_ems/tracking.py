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
# A counter change that was noticed after a longer time without observation
# cannot be placed in time: windows that start inside such a gap are unknown.
MAX_GAP = 900.0
# A meter reading below the previous one is only taken as a new meter (or a
# reset) after it was seen this many times in a row. A single low reading is
# usually a source that just restarted.
LOW_READINGS_TO_ACCEPT = 3


@dataclass(slots=True)
class BurnerSample:
    """Counter readings of the boiler at a point in time.

    ``known_since`` is the time of the observation before this one: between
    ``known_since`` and ``ts`` the counters changed at an unknown moment.
    """

    ts: float
    starts: int
    work_min: int | None
    known_since: float


class BurnerStatistics:
    """Burner starts and runtime per start from the boiler's own counters.

    The boiler counts burner starts and burner minutes itself. A sample is
    stored whenever one of the counters changes, so the figures stay correct
    across restarts of Home Assistant.
    """

    def __init__(self) -> None:
        """Initialize without history."""
        self._samples: deque[BurnerSample] = deque()
        self._last_seen: float | None = None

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
                self._last_seen = None
                changed = True

        if not self._samples or (
            self._samples[-1].starts != starts_i or self._samples[-1].work_min != work_i
        ):
            known_since = ts if self._last_seen is None else min(self._last_seen, ts)
            self._samples.append(BurnerSample(ts, starts_i, work_i, known_since))
            changed = True

        self._last_seen = ts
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
        does not reach back that far, the oldest sample is used. None means
        the counters at the boundary are not known: there is no history, or
        the boundary lies in a longer time without observation.
        """
        if not self._samples:
            return None
        baseline = self._samples[0]
        following: BurnerSample | None = None
        for sample in self._samples:
            if sample.ts > boundary:
                following = sample
                break
            baseline = sample
        if (
            following is not None
            and baseline.ts <= boundary
            and boundary > following.known_since
            and following.ts - following.known_since > MAX_GAP
        ):
            return None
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
        return {
            "samples": [
                [s.ts, s.starts, s.work_min, s.known_since] for s in self._samples
            ],
            "last_seen": self._last_seen,
        }

    def restore(self, data: Any) -> None:
        """Restore from :meth:`as_dict`. Invalid data is ignored."""
        self._samples.clear()
        self._last_seen = None
        if not isinstance(data, dict):
            return
        samples = data.get("samples")
        for item in samples if isinstance(samples, list) else []:
            try:
                ts, starts, work_min, known_since = item
                sample = BurnerSample(
                    float(ts),
                    int(starts),
                    None if work_min is None else int(work_min),
                    float(known_since),
                )
            except TypeError, ValueError:
                continue
            if self._samples and sample.ts < self._samples[-1].ts:
                continue
            self._samples.append(sample)
        if not self._samples:
            return
        last_seen = data.get("last_seen")
        newest = self._samples[-1].ts
        if isinstance(last_seen, (int, float)) and not isinstance(last_seen, bool):
            self._last_seen = max(float(last_seen), newest)
        else:
            self._last_seen = newest


class DailyMeter:
    """Consumption of a continuously counting meter since local midnight.

    The consumption is summed up from the differences between readings, so a
    meter that is replaced or reset during the day does not lose what was
    counted before. ``source`` names what is being counted (entity and unit):
    stored state of another source is not taken over.
    """

    def __init__(self, source: str | None = None) -> None:
        """Initialize without readings."""
        self._source = source
        self._day: date | None = None
        self._consumed = 0.0
        self._last: float | None = None
        self._low = 0
        self._valid = False

    def update(self, today: date, reading: float | None) -> bool:
        """Feed the current meter reading. Returns True if the state changed."""
        if reading is None:
            # Source not available: no value, but keep what was counted.
            self._valid = False
            return False

        before = (self._day, self._consumed, self._last, self._low)
        if self._day != today:
            # A new day starts at zero. Directly after the previous day it
            # continues from that day's last reading, otherwise from now.
            if self._day is None or today - self._day != timedelta(days=1):
                self._last = None
                self._low = 0
            self._consumed = 0.0
            self._day = today

        if self._last is None:
            self._last = reading
            self._low = 0
        elif reading >= self._last:
            self._consumed += reading - self._last
            self._last = reading
            self._low = 0
        else:
            self._low += 1
            if self._low >= LOW_READINGS_TO_ACCEPT:
                # Meter was replaced or reset: go on counting from here.
                self._last = reading
                self._low = 0

        self._valid = True
        return before != (self._day, self._consumed, self._last, self._low)

    @property
    def consumed(self) -> float | None:
        """Return the consumption since midnight, None without a reading."""
        if not self._valid:
            return None
        return self._consumed

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return {
            "source": self._source,
            "day": self._day.isoformat() if self._day else None,
            "consumed": self._consumed,
            "last": self._last,
        }

    def restore(self, data: Any) -> None:
        """Restore from :meth:`as_dict`. Invalid or foreign data is ignored."""
        if not isinstance(data, dict) or data.get("source") != self._source:
            return
        try:
            day = date.fromisoformat(data["day"]) if data.get("day") else None
            consumed = float(data.get("consumed") or 0.0)
            last = None if data.get("last") is None else float(data["last"])
        except KeyError, TypeError, ValueError:
            return
        if day is None or consumed < 0:
            return
        self._day, self._consumed, self._last = day, consumed, last
        self._low = 0
        self._valid = False
