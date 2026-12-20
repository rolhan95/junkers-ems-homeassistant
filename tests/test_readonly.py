"""Guard: version 0.1.x never writes to the gateway."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

import custom_components.junkers_ems as integration

SOURCES = sorted(Path(integration.__file__).parent.glob("*.py"))
WRITE_CALL = re.compile(r"\.(post|put|patch|delete|request)\s*\(", re.IGNORECASE)


@pytest.mark.parametrize("source", SOURCES, ids=lambda path: path.name)
def test_no_writing_http_call_in_source(source: Path) -> None:
    code = source.read_text(encoding="utf-8")
    assert not WRITE_CALL.search(code), f"{source.name} contains a writing HTTP call"


def test_only_reading_platforms() -> None:
    assert sorted(integration.PLATFORMS) == ["binary_sensor", "sensor"]
