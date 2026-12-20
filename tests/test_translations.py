"""Every text key used in the code must exist in both languages."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import custom_components.junkers_ems as integration
from custom_components.junkers_ems.binary_sensor import BINARY_SENSORS
from custom_components.junkers_ems.const import MODE_OPTIONS
from custom_components.junkers_ems.sensor import (
    BURNER_SENSORS,
    METER_SENSORS,
    SENSORS,
)

SOURCE_DIR = Path(integration.__file__).parent
ROOT = SOURCE_DIR / "translations"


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


def test_every_error_of_the_code_has_a_text() -> None:
    """Translated errors raised anywhere in the code exist in both languages."""
    used: set[str] = set()
    for source in SOURCE_DIR.glob("*.py"):
        code = source.read_text(encoding="utf-8")
        used |= set(re.findall(r"translation_key=\"(\w+)\"", code))
        used |= set(re.findall(r"self\._error\(\s*\"(\w+)\"", code))
    # Keys chosen by an expression
    used |= {"min_runtime_active", "min_lock_time_active"}
    entity_keys = {key for group in _load("en")["entity"].values() for key in group}
    used -= entity_keys
    assert used
    for language in ("de", "en"):
        assert used <= set(_load(language)["exceptions"]), language
        assert set(_load(language)["exceptions"]) <= used, language


def test_config_flow_errors_have_a_text() -> None:
    code = (SOURCE_DIR / "config_flow.py").read_text(encoding="utf-8")
    used = set(re.findall(r"errors\[[^\]]+\] = \"(\w+)\"", code))
    used |= set(re.findall(r"return None, \"(\w+)\"", code))
    assert "token_required" in used
    for language in ("de", "en"):
        data = _load(language)
        known = set(data["config"]["error"]) | set(data["options"]["error"])
        assert used <= known, language


def test_service_is_described() -> None:
    services = (SOURCE_DIR / "services.yaml").read_text(encoding="utf-8")
    assert services.startswith("legionella_boost:")
    icons = json.loads((SOURCE_DIR / "icons.json").read_text(encoding="utf-8"))
    assert "legionella_boost" in icons["services"]
    for language in ("de", "en"):
        service = _load(language)["services"]["legionella_boost"]
        assert service["name"]
        assert service["description"]
        assert service["fields"]["duration"]["name"]
        assert service["fields"]["duration"]["description"]


def test_controls_have_names_and_icons() -> None:
    icons = json.loads((SOURCE_DIR / "icons.json").read_text(encoding="utf-8"))[
        "entity"
    ]
    wanted = {
        "switch": "gas_release",
        "number": "flow_temperature_limit",
        "select": "operating_mode",
        "sensor": "gas_release_changeable_from",
        "binary_sensor": "gas_lock_ineffective",
    }
    for language in ("de", "en"):
        entities = _load(language)["entity"]
        for platform, key in wanted.items():
            assert entities[platform][key]["name"], (language, platform)
            assert key in icons[platform]
        assert set(entities["select"]["operating_mode"]["state"]) == set(MODE_OPTIONS)


def test_german_texts_use_the_formal_address() -> None:
    text = json.dumps(_load("de"), ensure_ascii=False)
    for word in (" du ", " dein", " dir ", "Bitte "):
        assert word not in text
