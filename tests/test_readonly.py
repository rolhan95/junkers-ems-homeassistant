"""Guard: writing is confined to one place and needs the permission."""

from __future__ import annotations

from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.junkers_ems as integration

from .conftest import MockGateway, setup_entry

SOURCES = sorted(Path(integration.__file__).parent.glob("*.py"))
WRITE_CALL = re.compile(r"\.(post|put|patch|delete|request)\s*\(", re.IGNORECASE)
CLIENT_WRITE = re.compile(r"\.async_write\s*\(")


@pytest.mark.parametrize("source", SOURCES, ids=lambda path: path.name)
def test_writing_http_call_only_in_the_client(source: Path) -> None:
    """The only writing HTTP call is the one POST of the API client."""
    found = WRITE_CALL.findall(source.read_text(encoding="utf-8"))
    expected = ["post"] if source.name == "api.py" else []
    assert found == expected, f"{source.name} contains a writing HTTP call"


@pytest.mark.parametrize("source", SOURCES, ids=lambda path: path.name)
def test_client_write_is_only_called_by_the_coordinator(source: Path) -> None:
    """Entities never talk to the gateway directly."""
    found = CLIENT_WRITE.findall(source.read_text(encoding="utf-8"))
    assert len(found) == (1 if source.name == "coordinator.py" else 0)


def test_flow_setpoint_is_never_written() -> None:
    """``selflowtemp`` belongs to the controller: it is only ever read."""
    for source in SOURCES:
        if source.name != "sensor.py":
            assert "selflowtemp" not in source.read_text(encoding="utf-8")


def test_platforms_depend_on_the_permission() -> None:
    assert sorted(integration.platforms(False)) == ["binary_sensor", "sensor"]
    assert sorted(integration.platforms(True)) == [
        "binary_sensor",
        "number",
        "select",
        "sensor",
        "switch",
    ]


async def test_no_writing_entities_without_permission(
    hass: HomeAssistant, gateway: MockGateway, mock_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_entry)
    entries = er.async_entries_for_config_entry(er.async_get(hass), mock_entry.entry_id)
    assert entries
    assert {entry.domain for entry in entries} == {"sensor", "binary_sensor"}
    unique_ids = {entry.unique_id for entry in entries}
    assert not any("gas_release" in uid or "ineffective" in uid for uid in unique_ids)
    assert gateway.writes == []
