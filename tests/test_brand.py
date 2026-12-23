"""The brand images Home Assistant shows for the integration."""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
import struct

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.typing import ClientSessionGenerator

BRAND = Path(__file__).parent.parent / "custom_components" / "junkers_ems" / "brand"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
COLOUR_TYPE_RGBA = 6


def _header(name: str) -> tuple[int, int, int]:
    """Return width, height and colour type of a PNG file."""
    data = (BRAND / name).read_bytes()
    assert data[:8] == PNG_SIGNATURE
    width, height = struct.unpack(">II", data[16:24])
    return width, height, data[25]


@pytest.mark.parametrize(("name", "size"), [("icon.png", 256), ("icon@2x.png", 512)])
def test_icon_is_square_and_transparent(name: str, size: int) -> None:
    assert _header(name) == (size, size, COLOUR_TYPE_RGBA)


@pytest.mark.parametrize(
    ("name", "height"),
    [
        ("logo.png", 256),
        ("logo@2x.png", 512),
        ("dark_logo.png", 256),
        ("dark_logo@2x.png", 512),
    ],
)
def test_logo_is_landscape_and_transparent(name: str, height: int) -> None:
    width, found_height, colour_type = _header(name)

    assert found_height == height
    assert width > height
    assert colour_type == COLOUR_TYPE_RGBA


def test_dark_logo_has_the_size_of_the_light_logo() -> None:
    assert _header("dark_logo.png")[:2] == _header("logo.png")[:2]
    assert _header("dark_logo@2x.png")[:2] == _header("logo@2x.png")[:2]


@pytest.mark.parametrize(
    "name",
    [
        "icon.png",
        "icon@2x.png",
        "logo.png",
        "logo@2x.png",
        "dark_logo.png",
        "dark_logo@2x.png",
    ],
)
async def test_home_assistant_serves_the_image_of_the_integration(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, name: str
) -> None:
    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()

    response = await client.get(f"/api/brands/integration/junkers_ems/{name}")

    assert response.status == HTTPStatus.OK
    assert await response.read() == (BRAND / name).read_bytes()
