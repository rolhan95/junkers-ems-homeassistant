"""Tests for burner cycling figures and daily meters."""

from __future__ import annotations

from datetime import date

from custom_components.junkers_ems.tracking import (
    DAY,
    HOUR,
    LOW_READINGS_TO_ACCEPT,
    MAX_GAP,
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
    broken.restore(
        {
            "samples": [
                ["x", 1, 2, 3],
                [T0, 5, None, T0],
                [T0 - 5, 6, 1, T0 - 5],
                [T0 + 1, 6, 1],
                "bad",
            ],
            "last_seen": "yesterday",
        }
    )
    assert broken.as_dict() == {"samples": [[T0, 5, None, T0]], "last_seen": T0}
    broken.restore({"samples": "nonsense"})
    assert broken.as_dict() == {"samples": [], "last_seen": None}
    broken.restore("nonsense")
    assert broken.as_dict() == {"samples": [], "last_seen": None}


def test_starts_during_a_gap_are_not_put_into_the_last_hour() -> None:
    """Starts that happened while nobody was watching have no known time."""
    stats = BurnerStatistics()
    stats.update(T0, 100, 1000)
    stats.update(T0 + 60, 100, 1000)

    # Twelve hours without observation, 25 starts in between.
    back = T0 + 60 + 12 * HOUR
    stats.update(back, 125, 1400)
    assert stats.starts_since(back - HOUR) is None
    assert stats.mean_runtime_since(back - HOUR) is None
    # A window that starts before the gap is complete.
    assert stats.starts_since(T0) == 25
    assert stats.mean_runtime_since(T0) == 16.0

    # One hour after coming back the window no longer touches the gap.
    stats.update(back + HOUR, 125, 1400)
    stats.update(back + HOUR + 1, 126, 1410)
    assert stats.starts_since(back + 1) == 1


def test_short_pause_is_not_a_gap() -> None:
    stats = BurnerStatistics()
    stats.update(T0, 100, 1000)
    stats.update(T0 + MAX_GAP, 101, 1005)
    assert stats.starts_since(T0 + 10) == 1


def test_gap_is_known_after_restart() -> None:
    stats = BurnerStatistics()
    stats.update(T0, 100, 1000)
    stats.update(T0 + 300, 100, 1000)  # last observation before the restart

    restored = BurnerStatistics()
    restored.restore(stats.as_dict())
    back = T0 + 300 + 3 * HOUR
    restored.update(back, 104, 1040)
    assert restored.starts_since(back - HOUR) is None
    assert restored.starts_since(T0 + 300) == 4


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

    # Source unavailable: no value, what was counted is kept.
    assert meter.update(tuesday, None) is False
    assert meter.consumed is None
    meter.update(tuesday, 1004.0)
    assert meter.consumed == 1.5

    # Several days without data: start from the current reading.
    meter.update(friday, 1050.0)
    assert meter.consumed == 0.0
    meter.update(friday, 1051.0)
    assert meter.consumed == 1.0


def test_single_low_reading_does_not_distort_the_day() -> None:
    """A source that restarts and reports 0 once must not add its total."""
    meter = DailyMeter()
    day = date(2026, 12, 14)
    meter.update(day, 12345.0)
    meter.update(day, 12346.0)

    meter.update(day, 0.0)
    assert meter.consumed == 1.0
    meter.update(day, 12346.5)
    assert meter.consumed == 1.5


def test_replaced_meter_keeps_the_days_consumption() -> None:
    meter = DailyMeter()
    day = date(2026, 12, 14)
    meter.update(day, 5000.0)
    meter.update(day, 5004.0)

    for _ in range(LOW_READINGS_TO_ACCEPT):
        meter.update(day, 3.0)
        assert meter.consumed == 4.0
    meter.update(day, 5.5)
    assert meter.consumed == 6.5


def test_daily_meter_restore() -> None:
    meter = DailyMeter("sensor.gas|m3")
    meter.update(date(2026, 12, 14), 10.0)
    meter.update(date(2026, 12, 14), 12.0)

    restored = DailyMeter("sensor.gas|m3")
    restored.restore(meter.as_dict())
    assert restored.consumed is None  # no reading since the restart
    restored.update(date(2026, 12, 14), 13.0)
    assert restored.consumed == 3.0

    empty = {"source": None, "day": None, "consumed": 0.0, "last": None}
    broken = DailyMeter()
    broken.restore({"source": None, "day": "not a date", "consumed": 1})
    broken.restore({"source": None, "day": "2026-12-14", "consumed": "x"})
    broken.restore({"source": None, "day": "2026-12-14", "consumed": -5})
    broken.restore({"source": None, "day": None, "consumed": 5})
    broken.restore(None)
    assert broken.as_dict() == empty


def test_state_of_another_meter_is_not_taken_over() -> None:
    """Changing the sensor or its unit starts from scratch."""
    meter = DailyMeter("sensor.gas|m3")
    meter.update(date(2026, 12, 14), 1200.0)
    meter.update(date(2026, 12, 14), 1203.0)

    other = DailyMeter("sensor.gas_energy|kwh")
    other.restore(meter.as_dict())
    other.update(date(2026, 12, 14), 13000.0)
    assert other.consumed == 0.0
