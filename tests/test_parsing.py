"""Tests for the tolerant value parsing."""

from __future__ import annotations

import pytest

from custom_components.junkers_ems.parsing import (
    get_path,
    parse_bool,
    parse_enum,
    parse_number,
    parse_text,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("on", True),
        ("off", False),
        ("ON", True),
        ("OFF", False),
        ("true", True),
        ("false", False),
        (True, True),
        (False, False),
        ("1", True),
        ("0", False),
        (1, True),
        (0, False),
        ("maybe", None),
        (7, None),
        (None, None),
        ({}, None),
    ],
)
def test_parse_bool_accepts_all_gateway_formats(value, expected) -> None:
    assert parse_bool(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (52.3, 52.3),
        (55, 55),
        ("48.5", 48.5),
        ("12", 12),
        ("", None),
        (True, None),
        ("x", None),
        (None, None),
    ],
)
def test_parse_number(value, expected) -> None:
    assert parse_number(value) == expected


def test_parse_text() -> None:
    assert parse_text(" -H ") == "-H"
    assert parse_text("") is None
    assert parse_text(None) is None
    assert parse_text(200) == "200"
    assert parse_text(True) is None
    assert parse_text({"a": 1}) is None


def test_parse_enum_text_and_index() -> None:
    options = ["nofrost", "eco", "heat", "auto"]
    assert parse_enum("auto", options) == "auto"
    assert parse_enum("Heat", options) == "heat"
    assert parse_enum(1, options) == "eco"
    assert parse_enum("3", options) == "auto"
    assert parse_enum(9, options) is None
    assert parse_enum("holiday", options) is None
    assert parse_enum(True, options) is None


def test_get_path() -> None:
    data = {"dhw": {"curtemp": 48.9}, "flat": 1}
    assert get_path(data, "dhw.curtemp") == 48.9
    assert get_path(data, "flat") == 1
    assert get_path(data, "dhw.missing") is None
    assert get_path(data, "flat.deeper") is None
    assert get_path(None, "x") is None


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", float("nan"), float("inf")])
def test_parse_number_rejects_values_that_are_not_finite(value) -> None:
    assert parse_number(value) is None
