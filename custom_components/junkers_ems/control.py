"""Protection rules for releasing and locking the boiler.

Plain Python without Home Assistant dependencies, so the rules can be tested
in isolation and persisted as JSON.
"""

from __future__ import annotations

from typing import Any


class ReleaseGuard:
    """Follows the gas lock and enforces the minimum run and lock times.

    The guard never decides anything by itself. It only takes over the state
    read from the gateway and answers whether a change is allowed yet:

    * after a release the boiler must stay released for ``min_runtime``
    * after a lock it must stay locked for ``min_lock_time``

    The time of the last change survives a restart. If the state changed while
    nobody was watching, the change counts from the moment it is noticed.
    """

    def __init__(self, min_runtime: float, min_lock_time: float) -> None:
        """Initialize with both minimum times in seconds."""
        self._min_runtime = max(min_runtime, 0.0)
        self._min_lock_time = max(min_lock_time, 0.0)
        self._locked: bool | None = None
        self._changed_at: float | None = None
        self._observed_since: float | None = None
        self._stored: tuple[bool, float | None] | None = None

    @property
    def min_lock_time(self) -> float:
        """Return the minimum lock time in seconds."""
        return self._min_lock_time

    @property
    def locked(self) -> bool | None:
        """Return the last state read from the gateway."""
        return self._locked

    @property
    def changed_at(self) -> float | None:
        """Return when the state last changed, None if that is not known."""
        return self._changed_at

    def observe(self, ts: float, locked: bool | None) -> bool:
        """Take over the state read from the gateway. True if it changed."""
        if locked is None:
            return False
        if self._locked is None:
            # First reading after a start.
            if self._stored is None:
                self._changed_at = None
            elif self._stored[0] == locked:
                stored_at = self._stored[1]
                self._changed_at = None if stored_at is None else min(stored_at, ts)
            else:
                self._changed_at = ts
            self._stored = None
            self._locked = locked
            self._observed_since = ts
            return True
        if locked != self._locked:
            self._locked = locked
            self._changed_at = ts
            self._observed_since = ts
            return True
        return False

    def blocked_until(self, ts: float, lock: bool) -> float | None:
        """Return until when locking (or releasing) is not allowed yet."""
        if self._changed_at is None:
            return None
        minimum = self._min_runtime if lock else self._min_lock_time
        until = self._changed_at + minimum
        return until if until > ts else None

    def in_state_for(self, ts: float) -> float | None:
        """Return for how long the current state has been seen in this run."""
        if self._observed_since is None:
            return None
        return max(ts - self._observed_since, 0.0)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        if self._locked is None and self._stored is not None:
            return {"locked": self._stored[0], "changed_at": self._stored[1]}
        return {"locked": self._locked, "changed_at": self._changed_at}

    def restore(self, data: Any) -> None:
        """Restore from :meth:`as_dict`. Invalid data is ignored."""
        if not isinstance(data, dict) or not isinstance(data.get("locked"), bool):
            return
        changed_at = data.get("changed_at")
        if isinstance(changed_at, bool) or not isinstance(changed_at, (int, float)):
            changed_at = None
        self._stored = (
            data["locked"],
            None if changed_at is None else float(changed_at),
        )
