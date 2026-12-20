"""Every text key used in the code must exist in both languages."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import custom_components.junkers_ems as integration
from custom_components.junkers_ems.binary_sensor import BINARY_SENSORS
from custom_components.junkers_ems.sensor import (
    BURNER_SENSORS,
    METER_SENSORS,
    SENSORS,
)

ROOT = Path(integration.__file__).parent / "translations"


def _load(language: str) -> dict[str, Any]:
    return json.loads((ROOT / f"{language}.json").read_text(encoding="utf-8"))


def _keys(data: Any, prefix: str = "") -> set[str]:
    if not isinstance(data, dict):
        return {prefix}
    found: set[str] = set()
    for key, value in data.items():
        found |= _keys(value, f"{prefix}.{key}" if prefix else key)
    return found


def test_both_languages_have_the_same_keys() -> None:
    assert _keys(_load("de")) == _keys(_load("en"))


def test_no_empty_texts() -> None:
    for language in ("de", "en"):

        def _check(data: Any, path: str) -> None:
            if isinstance(data, dict):
                for key, value in data.items():
                    _check(value, f"{path}.{key}")
            else:
                assert isinstance(data, str), path
                assert data.strip(), path

        _check(_load(language), language)


def test_every_entity_has_a_name() -> None:
    for language in ("de", "en"):
        entities = _load(language)["entity"]
        for description in (*SENSORS, *BURNER_SENSORS, *METER_SENSORS):
            assert description.translation_key in entities["sensor"], (
                language,
                description.key,
            )
        for description in BINARY_SENSORS:
            assert description.translation_key in entities["binary_sensor"], (
                language,
                description.key,
            )


def test_every_form_field_has_a_help_text() -> None:
    """Each input field explains itself (label and description)."""
    for language in ("de", "en"):
        data = _load(language)
        steps = {**data["config"]["step"], **data["options"]["step"]}
        for name, step in steps.items():
            assert set(step.get("data", {})) == set(step.get("data_description", {})), (
                language,
                name,
            )


def test_enum_states_are_translated() -> None:
    for language in ("de", "en"):
        sensors = _load(language)["entity"]["sensor"]
        for description in SENSORS:
            if not description.options:
                continue
            states = sensors[description.translation_key].get("state", {})
            assert set(description.options) == set(states), (
                language,
                description.key,
            )
