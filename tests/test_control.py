"""Tests for the protection rules (minimum run and lock times)."""

from __future__ import annotations

from custom_components.junkers_ems.control import ReleaseGuard

RUNTIME = 7200.0
LOCK_TIME = 1800.0
T0 = 1_000_000.0


def _guard() -> ReleaseGuard:
    return ReleaseGuard(RUNTIME, LOCK_TIME)


def test_unknown_history_blocks_nothing() -> None:
    guard = _guard()
    assert guard.locked is None
    assert guard.blocked_until(T0, lock=True) is None
    assert guard.in_state_for(T0) is None

    # The first reading is taken over, the time of the change is not known.
    assert guard.observe(T0, False) is True
    assert guard.locked is False
    assert guard.changed_at is None
    assert guard.blocked_until(T0, lock=True) is None
    assert guard.in_state_for(T0 + 60) == 60


def test_missing_reading_changes_nothing() -> None:
    guard = _guard()
    guard.observe(T0, True)
    assert guard.observe(T0 + 10, None) is False
    assert guard.locked is True


def test_minimum_runtime_after_release() -> None:
    guard = _guard()
    guard.observe(T0, True)
    assert guard.observe(T0 + 100, False) is True
    assert guard.changed_at == T0 + 100
    # Locking is blocked for the minimum runtime, releasing never is.
    assert guard.blocked_until(T0 + 200, lock=True) == T0 + 100 + RUNTIME
    assert guard.blocked_until(T0 + 100 + RUNTIME, lock=True) is None
    assert guard.observe(T0 + 150, False) is False


def test_minimum_lock_time_after_lock() -> None:
    guard = _guard()
    guard.observe(T0, False)
    guard.observe(T0 + 100, True)
    assert guard.blocked_until(T0 + 200, lock=False) == T0 + 100 + LOCK_TIME
    assert guard.blocked_until(T0 + 100 + LOCK_TIME, lock=False) is None


def test_restart_with_unchanged_state_keeps_the_time() -> None:
    guard = _guard()
    guard.observe(T0, False)
    guard.observe(T0 + 100, True)
    stored = guard.as_dict()
    assert stored == {"locked": True, "changed_at": T0 + 100}

    restarted = _guard()
    restarted.restore(stored)
    # Before the first reading the stored data is kept as it is.
    assert restarted.as_dict() == stored
    assert restarted.locked is None
    restarted.observe(T0 + 400, True)
    assert restarted.changed_at == T0 + 100
    assert restarted.blocked_until(T0 + 400, lock=False) == T0 + 100 + LOCK_TIME
    # "Seen for" only counts the current run.
    assert restarted.in_state_for(T0 + 460) == 60


def test_restart_with_changed_state_counts_from_the_first_reading() -> None:
    guard = _guard()
    guard.restore({"locked": True, "changed_at": T0})
    guard.observe(T0 + 5000, False)
    assert guard.changed_at == T0 + 5000
    assert guard.blocked_until(T0 + 5001, lock=True) == T0 + 5000 + RUNTIME


def test_stored_time_in_the_future_is_not_trusted() -> None:
    guard = _guard()
    guard.restore({"locked": True, "changed_at": T0 + 10_000})
    guard.observe(T0, True)
    assert guard.changed_at == T0


def test_invalid_stored_data_is_ignored() -> None:
    for data in (None, "x", {}, {"locked": "on"}, {"locked": 1, "changed_at": 5}):
        guard = _guard()
        guard.restore(data)
        guard.observe(T0, True)
        assert guard.changed_at is None

    guard = _guard()
    guard.restore({"locked": True, "changed_at": "yesterday"})
    guard.observe(T0, True)
    assert guard.changed_at is None
    guard = _guard()
    guard.restore({"locked": True, "changed_at": True})
    guard.observe(T0, False)
    assert guard.changed_at == T0


def test_negative_times_count_as_zero() -> None:
    guard = ReleaseGuard(-5, -5)
    guard.observe(T0, True)
    guard.observe(T0 + 1, False)
    assert guard.blocked_until(T0 + 1, lock=True) is None
