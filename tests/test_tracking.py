"""Tests for burner cycling figures and daily meters."""

from __future__ import annotations

from datetime import date

from custom_components.junkers_ems.tracking import (
    DAY,
    HOUR,
    BurnerStatistics,
    DailyMeter,
)

T0 = 1_800_000_000.0


def test_burner_starts_in_window() -> None:
    stats = BurnerStatistics()
    assert stats.starts_since(T0) is None

    stats.update(T0, 100, 1000)
    assert stats.starts_since(T0 - HOUR) == 0

    stats.update(T0 + 600, 101, 1005)
    stats.update(T0 + 1800, 103, 1020)
    assert stats.starts_since(T0 + 1800 - HOUR) == 3

    # 70 minutes after the first sample: the baseline is the newest sample
    # that is at least one hour old (T0+600 with 101 starts).
    now = T0 + 4200
    stats.update(now, 104, 1030)
    assert stats.starts_since(now - HOUR) == 3

    # Two hours of silence: nothing started in the last hour.
    now = T0 + 4200 + 2 * HOUR
    stats.update(now, 104, 1030)
    assert stats.starts_since(now - HOUR) == 0


def test_mean_runtime_per_start() -> None:
    stats = BurnerStatistics()
    stats.update(T0, 100, 1000)
    assert stats.mean_runtime_since(T0 - DAY) is None  # no start yet

    stats.update(T0 + HOUR, 104, 1060)
    assert stats.mean_runtime_since(T0 + HOUR - DAY) == 15.0


def test_missing_runtime_gives_no_mean() -> None:
    stats = BurnerStatistics()
    stats.update(T0, 100, None)
    stats.update(T0 + 60, 102, None)
    assert stats.starts_since(T0) == 2
    assert stats.mean_runtime_since(T0) is None
    assert stats.update(T0 + 120, None, None) is False


def test_counter_reset_starts_over() -> None:
    stats = BurnerStatistics()
    stats.update(T0, 100, 1000)
    stats.update(T0 + 60, 105, 1010)
    stats.update(T0 + 120, 2, 3)
    assert stats.starts_since(T0) == 0
    stats.update(T0 + 180, 3, 9)
    assert stats.starts_since(T0) == 1


def test_old_samples_are_pruned_but_baseline_stays() -> None:
    stats = BurnerStatistics()
    for index in range(100):
        stats.update(T0 + index * HOUR, 100 + index, 1000 + index * 10)
    samples = stats.as_dict()["samples"]
    assert len(samples) <= 27
    now = T0 + 99 * HOUR
    assert stats.starts_since(now - DAY) == 24
    assert stats.mean_runtime_since(now - DAY) == 10.0


def test_history_survives_restart() -> None:
    stats = BurnerStatistics()
    stats.update(T0, 100, 1000)
    stats.update(T0 + 600, 102, 1012)

    restored = BurnerStatistics()
    restored.restore(stats.as_dict())
    restored.update(T0 + 1200, 103, 1020)
    assert restored.starts_since(T0 + 1200 - HOUR) == 3

    broken = BurnerStatistics()
    broken.restore({"samples": [["x", 1, 2], [T0, 5, None], [T0 - 5, 6, 1], "bad"]})
    assert broken.as_dict()["samples"] == [[T0, 5, None]]
    broken.restore("nonsense")
    assert broken.as_dict()["samples"] == []


def test_daily_meter() -> None:
    meter = DailyMeter()
    monday, tuesday, friday = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 18)
    assert meter.consumed is None

    meter.update(monday, 1000.0)
    assert meter.consumed == 0.0
    meter.update(monday, 1002.5)
    assert meter.consumed == 2.5

    # Next day continues from the last reading of the day before.
    meter.update(tuesday, 1003.0)
    assert meter.consumed == 0.5

    # Source unavailable: no value, baseline is kept.
    assert meter.update(tuesday, None) is False
    assert meter.consumed is None
    meter.update(tuesday, 1004.0)
    assert meter.consumed == 1.5

    # Meter replaced.
    meter.update(tuesday, 3.0)
    assert meter.consumed == 0.0

    # Several days without data: start from the current reading.
    meter.update(friday, 50.0)
    assert meter.consumed == 0.0


def test_daily_meter_restore() -> None:
    meter = DailyMeter()
    meter.update(date(2026, 12, 14), 10.0)
    meter.update(date(2026, 12, 14), 12.0)

    restored = DailyMeter()
    restored.restore(meter.as_dict())
    assert restored.consumed is None  # no reading since the restart
    restored.update(date(2026, 12, 14), 13.0)
    assert restored.consumed == 3.0

    broken = DailyMeter()
    broken.restore({"day": "not a date", "start": 1})
    broken.restore(None)
    assert broken.as_dict() == {"day": None, "start": None, "last": None}
