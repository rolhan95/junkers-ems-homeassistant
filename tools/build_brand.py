"""Draw the brand images of the integration: icon and logo, light and dark.

Version 1.0.0 (2026-12-23): first version. The icon is drawn as before, the
logo (icon with the name next to it) is new.

Needs Pillow and the font Poppins SemiBold as a file (TTF, OTF or WOFF).
Run: python tools/build_brand.py path/to/Poppins-SemiBold.ttf

Writes into custom_components/junkers_ems/brand:
  icon.png, icon@2x.png                 256 px and 512 px
  logo.png, logo@2x.png                 256 px and 512 px high, dark text
  dark_logo.png, dark_logo@2x.png       the same with light text
"""

from __future__ import annotations

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

TARGET = Path(__file__).parent.parent / "custom_components" / "junkers_ems" / "brand"

NAVY = (0x0A, 0x1A, 0x2E)
BLUE = (0x14, 0x60, 0xC8)
TURQUOISE = (0x14, 0xC8, 0xC0)
MIST = (0xF4, 0xF8, 0xFB)

NAME = "Junkers"
SUFFIX = "EMS"

SCALE = 4  # supersampling
HEIGHT = 512  # of the large images

Point = tuple[float, float]
Colour = tuple[int, int, int]

FLAME: list[tuple[Point, Point, Point, Point]] = [
    ((52, 13), (54, 30), (78, 40), (78, 60)),
    ((78, 60), (78, 77), (66, 88), (50, 88)),
    ((50, 88), (34, 88), (22, 77), (22, 61)),
    ((22, 61), (22, 50), (28, 42), (34, 35)),
    ((34, 35), (36, 44), (40, 47), (44, 47)),
    ((44, 47), (40, 34), (44, 22), (52, 13)),
]
CORE: list[tuple[Point, Point, Point, Point]] = [
    ((51, 52), (53, 60), (63, 64), (63, 74)),
    ((63, 74), (63, 82), (57, 88), (50, 88)),
    ((50, 88), (43, 88), (37, 82), (37, 74)),
    ((37, 74), (37, 64), (48, 61), (51, 52)),
]


def outline(curves: list[tuple[Point, Point, Point, Point]], size: int) -> list[Point]:
    """Return the points of a closed shape made of cubic curves."""
    points: list[Point] = []
    for p0, p1, p2, p3 in curves:
        for step in range(61):
            t = step / 60
            a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3
            points.append(
                (
                    (a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0]) * size / 100,
                    (a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]) * size / 100,
                )
            )
    return points


def draw_icon() -> Image.Image:
    """Return the icon, supersampled: a flame on a dark rounded square."""
    size = HEIGHT * SCALE
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=int(size * 0.22), fill=NAVY
    )

    gradient = Image.new("RGBA", (size, size))
    gradient_draw = ImageDraw.Draw(gradient)
    top, bottom = int(size * 0.13), int(size * 0.88)
    for y in range(size):
        t = min(max((y - top) / (bottom - top), 0), 1)
        colour = tuple(
            int(a + (b - a) * t) for a, b in zip(BLUE, TURQUOISE, strict=True)
        )
        gradient_draw.line([(0, y), (size, y)], fill=(*colour, 255))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).polygon(outline(FLAME, size), fill=255)
    image.paste(gradient, (0, 0), mask)
    draw.polygon(outline(CORE, size), fill=NAVY)
    return image


def draw_logo(
    icon: Image.Image, font_file: str, name: Colour, suffix: Colour
) -> Image.Image:
    """Return the logo, supersampled: the icon with the name to its right."""
    size = icon.height
    font = ImageFont.truetype(font_file, int(size * 0.46))
    gap = int(size * 0.24)
    word_gap = int(size * 0.13)

    # The capitals decide the vertical position: their middle is the icon's.
    cap_top, cap_bottom = font.getbbox("JE")[1], font.getbbox("JE")[3]
    baseline_shift = (size - (cap_bottom - cap_top)) // 2 - cap_top
    name_width = int(font.getlength(NAME))
    suffix_width = int(font.getlength(SUFFIX))

    width = size + gap + name_width + word_gap + suffix_width
    image = Image.new("RGBA", (width, size), (0, 0, 0, 0))
    image.paste(icon, (0, 0), icon)
    draw = ImageDraw.Draw(image)
    left = size + gap
    draw.text((left, baseline_shift), NAME, font=font, fill=(*name, 255))
    draw.text(
        (left + name_width + word_gap, baseline_shift),
        SUFFIX,
        font=font,
        fill=(*suffix, 255),
    )
    box = image.getbbox()
    return image.crop((0, 0, box[2], size)) if box else image


def save(image: Image.Image, name: str) -> None:
    """Write the image in both sizes."""
    for height, file_name in ((HEIGHT // 2, f"{name}.png"), (HEIGHT, f"{name}@2x.png")):
        width = round(image.width * height / image.height)
        image.resize((width, height), Image.Resampling.LANCZOS).save(
            TARGET / file_name, optimize=True
        )


def main() -> int:
    """Build all brand images."""
    if len(sys.argv) != 2:
        sys.stderr.write(__doc__ or "")
        return 2
    font_file = sys.argv[1]
    icon = draw_icon()
    save(icon, "icon")
    save(draw_logo(icon, font_file, NAVY, BLUE), "logo")
    save(draw_logo(icon, font_file, MIST, TURQUOISE), "dark_logo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
