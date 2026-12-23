"""The brand images Home Assistant shows for the integration."""

from __future__ import annotations

from pathlib import Path
import struct

import pytest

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
