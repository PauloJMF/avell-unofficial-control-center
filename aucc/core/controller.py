"""ITE 8291 Rev 0.03 keyboard RGB protocol and ControlCenter implementation."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Optional

from aucc.core.colors import (
    ColorSpec,
    get_h_alt_color_vector,
    get_mono_color_vector,
    get_v_alt_color_vector,
)
from aucc.core.handler import DeviceHandler

if TYPE_CHECKING:
    from aucc.core.config import KeyboardState

DEFAULT_VENDOR_ID = 0x048D
DEFAULT_PRODUCT_ID = 0xCE00

# Keyboard brightness has 4 variations: 0x08, 0x16, 0x24, 0x32
brightness_map: dict[int, int] = {
    1: 0x08,
    2: 0x16,
    3: 0x24,
    4: 0x32,
}

programs: dict[str, int] = {
    "breathing": 0x02,
    "wave": 0x03,
    "random": 0x04,
    "reactive": 0x04,
    "rainbow": 0x05,
    "ripple": 0x06,
    "reactiveripple": 0x07,
    "marquee": 0x09,
    "fireworks": 0x11,
    "raindrop": 0x0A,
    "aurora": 0x0E,
    "reactiveaurora": 0x0E,
}

colours: dict[str, int] = {
    "r": 0x01,  # red
    "o": 0x02,  # orange
    "y": 0x03,  # yellow
    "g": 0x04,  # green
    "b": 0x05,  # blue
    "t": 0x06,  # teal
    "p": 0x07,  # purple
}

STYLE_METADATA: dict[str, dict[str, Any]] = {
    "rainbow": {"label": "Arco-íris (Rainbow)", "supports_color": False},
    "wave": {"label": "Onda (Wave)", "supports_color": False},
    "marquee": {"label": "Letreiro (Marquee)", "supports_color": False},
    "breathing": {"label": "Respiração (Breathing)", "supports_color": True},
    "ripple": {"label": "Ondulação (Ripple)", "supports_color": True},
    "reactiveripple": {"label": "Ondulação Reativa", "supports_color": True},
    "reactive": {"label": "Tecla Reativa", "supports_color": True},
    "aurora": {"label": "Aurora", "supports_color": True},
    "reactiveaurora": {"label": "Aurora Reativa", "supports_color": True},
    "raindrop": {"label": "Gotas de Chuva (Raindrop)", "supports_color": True},
    "fireworks": {"label": "Fogos de Artifício (Fireworks)", "supports_color": True},
    "random": {"label": "Aleatório (Random)", "supports_color": True},
}

STYLE_COLOR_OPTIONS: list[tuple[Optional[str], str, Optional[str]]] = [
    (None, "Arco-íris", None),
    ("r", "Vermelho", "#ff2222"),
    ("o", "Laranja", "#ff7700"),
    ("y", "Amarelo", "#ffcc00"),
    ("g", "Verde", "#00cc44"),
    ("b", "Azul", "#1a75ff"),
    ("t", "Ciano", "#00cccc"),
    ("p", "Roxo", "#aa33ff"),
]

light_style_pattern = "^({})({})?$".format(
    "|".join(programs.keys()),
    "|".join(colours.keys()),
)


def parse_style_string(style: str) -> tuple[str, Optional[str]]:
    """Split a style string (e.g. 'rippler', 'rainbow') into (program, colour_key)."""
    match = re.match(light_style_pattern, style.strip().lower())
    if not match:
        raise ValueError(f"Estilo desconhecido: {style!r}")
    program, colour_key = match.groups()
    if not STYLE_METADATA.get(program, {}).get("supports_color", True):
        colour_key = None
    return program, colour_key


def build_style_string(program: str, colour_key: Optional[str] = None) -> str:
    """Combine a base style name and optional single-letter color suffix."""
    if program not in programs:
        raise ValueError(f"Estilo desconhecido: {program!r}")
    if colour_key and STYLE_METADATA.get(program, {}).get("supports_color", True):
        if colour_key not in colours:
            raise ValueError(f"Cor de efeito inválida: {colour_key!r}")
        return f"{program}{colour_key}"
    return program


def get_code(
    program: int,
    speed: int = 0x05,
    brightness: int = 0x24,
    colour: int = 0x08,
    program2: int = 0x00,
    save_changes: int = 0x00,
) -> tuple[int, int, int, int, int, int, int, int]:
    """Build the 8-byte HID feature report for ITE 8291 effect commands.

    Byte 0: 0x08 command prefix
    Byte 1: 0x02 issue command (0x01 turns lights off)
    Byte 2: Program (effect id)
    Byte 3: Speed (1 fastest .. 10 slowest)
    Byte 4: Brightness (0x08, 0x16, 0x24, 0x32)
    Byte 5: Colour (1..7 single colors, 8 rainbow, 0 for rainbow/wave)
    Byte 6: Program variant flag
    Byte 7: Save changes to controller flash (0x00 no, 0x01 yes)
    """
    return (0x08, 0x02, program, speed, brightness, colour, program2, save_changes)


def get_light_style_code(
    style: str,
    brightness: int = 3,
    speed: int = 0x05,
    save_changes: int = 0x00,
) -> tuple[int, int, int, int, int, int, int, int]:
    """Return the 8-byte HID feature report for a named style string."""
    match = re.match(light_style_pattern, style)
    if not match:
        raise ValueError(f"Error: Style {style} not found")

    if brightness not in brightness_map:
        raise ValueError(f"Brilho inválido: {brightness}. Use um valor entre 1 e 4.")
    if not (1 <= speed <= 10):
        raise ValueError(f"Velocidade inválida: {speed}. Use um valor entre 1 e 10.")

    program, colour_key = match.groups()
    program_code = programs[program]
    colour_code = colours[colour_key] if colour_key else 0x08  # Default rainbow colour
    brightness_code = brightness_map[brightness]
    program2 = 0x00

    if program == "rainbow":
        colour_code = 0x00
    elif program == "marquee":
        colour_code = 0x08
    elif program == "wave":
        colour_code = 0x00
        program2 = 0x01
    elif program in ("reactive", "reactiveaurora", "fireworks"):
        program2 = 0x01

    return get_code(
        program_code,
        speed=speed,
        colour=colour_code,
        brightness=brightness_code,
        program2=program2,
        save_changes=save_changes,
    )


class ControlCenter(DeviceHandler):
    """High-level controller for the ITE 8291 RGB keyboard backlight."""

    def __init__(
        self,
        vendor_id: int = DEFAULT_VENDOR_ID,
        product_id: int = DEFAULT_PRODUCT_ID,
    ):
        super().__init__(vendor_id, product_id)
        self.brightness: Optional[int] = None

    def disable_keyboard(self) -> None:
        self.ctrl_write(0x08, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)

    def keyboard_style(
        self,
        style: str,
        brightness: int = 3,
        speed: int = 5,
        save_changes: bool = False,
    ) -> None:
        save_flag = 0x01 if save_changes else 0x00
        self.ctrl_write(*get_light_style_code(style, brightness, speed=speed, save_changes=save_flag))

    def adjust_brightness(
        self,
        brightness: Optional[int] = None,
        save_changes: bool = False,
    ) -> None:
        if brightness is not None:
            if brightness not in brightness_map:
                raise ValueError(f"Brilho inválido: {brightness}. Use um valor entre 1 e 4.")
            self.brightness = brightness
            save_flag = 0x01 if save_changes else 0x00
            self.ctrl_write(
                0x08, 0x02, 0x33, 0x00, brightness_map[self.brightness], 0x00, 0x00, save_flag
            )
        else:
            self.adjust_brightness(4, save_changes=save_changes)

    def color_scheme_setup(self, save_changes: int = 0x00) -> None:
        """Prepare controller to receive custom RGB color matrix.

        save_changes: 0x00 for RAM/volatile (default, avoids flash wear),
        0x01 to write changes on chip flash across reboot.
        """
        self.ctrl_write(0x12, 0x00, 0x00, 0x08, save_changes, 0x00, 0x00, 0x00)

    def mono_color_setup(self, color_scheme: ColorSpec, save_changes: bool = False) -> None:
        if self.brightness is None:
            self.adjust_brightness(4, save_changes=save_changes)
        self.color_scheme_setup(save_changes=0x01 if save_changes else 0x00)
        color_vector = get_mono_color_vector(color_scheme)
        self.bulk_write(times=8, payload=color_vector)

    def h_alt_color_setup(
        self,
        color_scheme_a: ColorSpec,
        color_scheme_b: ColorSpec,
        save_changes: bool = False,
    ) -> None:
        if self.brightness is None:
            self.adjust_brightness(4, save_changes=save_changes)
        self.color_scheme_setup(save_changes=0x01 if save_changes else 0x00)
        color_vector = get_h_alt_color_vector(color_scheme_a, color_scheme_b)
        self.bulk_write(times=8, payload=color_vector)

    def v_alt_color_setup(
        self,
        color_scheme_a: ColorSpec,
        color_scheme_b: ColorSpec,
        save_changes: bool = False,
    ) -> None:
        if self.brightness is None:
            self.adjust_brightness(4, save_changes=save_changes)
        self.color_scheme_setup(save_changes=0x01 if save_changes else 0x00)
        color_vector = get_v_alt_color_vector(color_scheme_a, color_scheme_b)
        self.bulk_write(times=8, payload=color_vector)

    def apply_state(self, state: "KeyboardState", save_changes: bool = False) -> None:
        """Apply a complete KeyboardState object to the keyboard controller."""
        if state.mode == "off":
            self.disable_keyboard()
            return

        if state.mode == "style":
            style_str = build_style_string(state.style, state.style_color)
            self.keyboard_style(
                style_str,
                brightness=state.brightness,
                speed=state.speed,
                save_changes=save_changes,
            )
            return

        self.adjust_brightness(state.brightness, save_changes=save_changes)
        if state.mode == "mono":
            self.mono_color_setup(state.color, save_changes=save_changes)
        elif state.mode == "h_alt":
            self.h_alt_color_setup(state.color, state.color_b, save_changes=save_changes)
        elif state.mode == "v_alt":
            self.v_alt_color_setup(state.color, state.color_b, save_changes=save_changes)
        else:
            raise ValueError(f"Modo desconhecido: {state.mode!r}")
