"""Tolerant parsing of values reported by EMS-ESP.

EMS-ESP can be configured to report booleans in six formats and enums either
as text or as index. These helpers accept all of them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
from typing import Any

_TRUE = {"on", "true", "1", "yes"}
_FALSE = {"off", "false", "0", "no"}


def get_path(data: Mapping[str, Any] | None, path: str) -> Any:
    """Return the value at a dotted path such as ``dhw.curtemp``, or None."""
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current


def parse_bool(value: Any) -> bool | None:
    """Convert a boolean in any EMS-ESP format, None if it is not a boolean."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
    return None


def parse_number(value: Any) -> float | int | None:
    """Convert a numeric value, None if it is not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    return None


def parse_text(value: Any) -> str | None:
    """Convert a text value, None if it is empty or not a scalar."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (str, int, float)):
        text = str(value).strip()
        return text or None
    return None


def parse_enum(value: Any, options: Sequence[str]) -> str | None:
    """Convert an enum reported as text or as index into one of ``options``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in options:
            return text
        if text.isdigit():
            value = int(text)
        else:
            return None
    if isinstance(value, int) and 0 <= value < len(options):
        return options[value]
    return None
