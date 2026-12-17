"""Color definitions and RGB/hex conversion helpers for AUCC."""

from __future__ import annotations

import re
from typing import Iterable, Tuple, Union

ColorSpec = Union[str, Tuple[int, int, int], Iterable[int]]

_colors_available: dict[str, list[int]] = {
    "red": [0x00, 0xFF, 0x00, 0x00],
    "green": [0x00, 0x00, 0xFF, 0x00],
    "blue": [0x00, 0x00, 0x00, 0xFF],
    "teal": [0x00, 0x00, 0xFF, 0xFF],
    "purple": [0x00, 0xFF, 0x00, 0xFF],
    "pink": [0x00, 0xFF, 0x00, 0x77],
    "yellow": [0x00, 0xFF, 0x77, 0x00],
    "white": [0x00, 0xFF, 0xFF, 0xFF],
    "orange": [0x00, 0xFF, 0x1C, 0x00],
    "olive": [0x00, 0x80, 0x80, 0x00],
    "maroon": [0x00, 0x80, 0x00, 0x00],
    "brown": [0x00, 0xA5, 0x2A, 0x2A],
    "gray": [0x00, 0x80, 0x80, 0x80],
    "skyblue": [0x00, 0x87, 0xCE, 0xEB],
    "navy": [0x00, 0x00, 0x00, 0x80],
    "crimson": [0x00, 0xDC, 0x14, 0x3C],
    "darkgreen": [0x00, 0x00, 0x64, 0x00],
    "lightgreen": [0x00, 0x90, 0xEE, 0x90],
    "gold": [0x00, 0xFF, 0xD7, 0x00],
    "violet": [0x00, 0xEE, 0x82, 0xEE],
}

_HEX_6_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_HEX_3_RE = re.compile(r"^#?([0-9a-fA-F]{3})$")


def parse_color(color_spec: ColorSpec) -> list[int]:
    """Parse a named color, hex string (#RRGGBB / #RGB), or RGB tuple into [0x00, R, G, B]."""
    if isinstance(color_spec, str):
        raw = color_spec.strip().lower()
        if raw in _colors_available:
            return list(_colors_available[raw])

        match6 = _HEX_6_RE.match(raw)
        if match6:
            hex_val = match6.group(1)
            return [
                0x00,
                int(hex_val[0:2], 16),
                int(hex_val[2:4], 16),
                int(hex_val[4:6], 16),
            ]

        match3 = _HEX_3_RE.match(raw)
        if match3:
            hex_val = match3.group(1)
            return [
                0x00,
                int(hex_val[0] * 2, 16),
                int(hex_val[1] * 2, 16),
                int(hex_val[2] * 2, 16),
            ]

        raise ValueError(
            f"Cor inválida: {color_spec!r}. Use um nome válido ({', '.join(_colors_available)}) "
            "ou código hexadecimal (#RRGGBB)."
        )

    if isinstance(color_spec, (tuple, list)):
        values = list(color_spec)
        if len(values) == 3:
            r, g, b = values
        elif len(values) == 4 and values[0] == 0:
            _, r, g, b = values
        else:
            raise ValueError(f"Tupla RGB inválida: {color_spec!r}")
        for channel in (r, g, b):
            if not isinstance(channel, int) or not (0 <= channel <= 255):
                raise ValueError(f"Canal RGB fora do intervalo 0-255: {color_spec!r}")
        return [0x00, r, g, b]

    raise ValueError(f"Formato de cor não suportado: {color_spec!r}")


def color_to_rgb(color_spec: ColorSpec) -> tuple[int, int, int]:
    """Return an (R, G, B) tuple (0..255) for any supported color specification."""
    _, r, g, b = parse_color(color_spec)
    return (r, g, b)


def normalize_color_hex(color_spec: ColorSpec) -> str:
    """Return a canonical '#rrggbb' hex string for any supported color specification."""
    r, g, b = color_to_rgb(color_spec)
    return f"#{r:02x}{g:02x}{b:02x}"


def list_named_colors() -> dict[str, str]:
    """Return a mapping of preset color names to '#rrggbb' hex strings."""
    return {name: normalize_color_hex(name) for name in _colors_available}


def get_mono_color_vector(color_name: ColorSpec) -> bytearray:
    """Build the 64-byte payload vector for single-color keyboard mode."""
    return bytearray(16 * parse_color(color_name))


def get_h_alt_color_vector(color_name_a: ColorSpec, color_name_b: ColorSpec) -> bytearray:
    """Build the 64-byte payload vector for horizontal alternating row colors."""
    color_a = parse_color(color_name_a)
    color_b = parse_color(color_name_b)
    return bytearray(8 * (color_a + color_b))


def get_v_alt_color_vector(color_name_a: ColorSpec, color_name_b: ColorSpec) -> bytearray:
    """Build the 64-byte payload vector for vertical alternating column colors."""
    color_a = parse_color(color_name_a)
    color_b = parse_color(color_name_b)
    return bytearray(8 * color_a + 8 * color_b)
