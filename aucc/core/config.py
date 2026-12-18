"""XDG persistent configuration, profiles, and high-level AUCC service facade."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from aucc.core.colors import normalize_color_hex
from aucc.core.controller import (
    STYLE_COLOR_OPTIONS,
    STYLE_METADATA,
    ControlCenter,
    colours,
    programs,
)

VALID_MODES = ("off", "mono", "h_alt", "v_alt", "style")
ACTIVE_MODES = ("mono", "h_alt", "v_alt", "style")


def default_config_path() -> Path:
    """Return the XDG-compliant path for AUCC configuration."""
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else Path.home() / ".config"
    return base / "aucc" / "config.json"


@dataclass
class KeyboardState:
    """Complete serializable state of the keyboard backlight."""

    mode: str = "mono"
    color: str = "#ffffff"
    color_b: str = "#00ffff"
    style: str = "rainbow"
    style_color: Optional[str] = None
    brightness: int = 4
    speed: int = 5
    last_active_mode: str = "mono"

    def __post_init__(self) -> None:
        if self.mode not in VALID_MODES:
            self.mode = "mono"
        if self.last_active_mode not in ACTIVE_MODES:
            self.last_active_mode = "mono"
        if self.mode != "off":
            self.last_active_mode = self.mode

        try:
            self.color = normalize_color_hex(self.color)
        except ValueError:
            self.color = "#ffffff"

        try:
            self.color_b = normalize_color_hex(self.color_b)
        except ValueError:
            self.color_b = "#00ffff"

        if self.style not in programs:
            self.style = "rainbow"

        if self.style_color is not None and self.style_color not in colours:
            self.style_color = None
        if not STYLE_METADATA.get(self.style, {}).get("supports_color", True):
            self.style_color = None

        self.brightness = max(1, min(4, int(self.brightness)))
        self.speed = max(1, min(10, int(self.speed)))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "KeyboardState":
        if not isinstance(data, dict):
            return cls()
        return cls(
            mode=data.get("mode", "mono"),
            color=data.get("color", "#ffffff"),
            color_b=data.get("color_b", "#00ffff"),
            style=data.get("style", "rainbow"),
            style_color=data.get("style_color"),
            brightness=data.get("brightness", 4),
            speed=data.get("speed", 5),
            last_active_mode=data.get("last_active_mode", "mono"),
        )

    def copy(self, **updates: Any) -> "KeyboardState":
        payload = self.to_dict()
        payload.update(updates)
        return KeyboardState.from_dict(payload)


@dataclass
class Profile:
    """Named user preset storing a KeyboardState."""

    name: str
    state: KeyboardState

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "state": self.state.to_dict()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Profile":
        return cls(
            name=str(data.get("name", "Perfil")).strip() or "Perfil",
            state=KeyboardState.from_dict(data.get("state")),
        )


@dataclass
class AppConfig:
    """Top-level persistent AUCC configuration."""

    current_state: KeyboardState = field(default_factory=KeyboardState)
    profiles: list[Profile] = field(default_factory=list)
    restore_on_resume: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "current_state": self.current_state.to_dict(),
            "profiles": [p.to_dict() for p in self.profiles],
            "restore_on_resume": bool(self.restore_on_resume),
        }

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "AppConfig":
        if not isinstance(data, dict):
            return cls()
        profiles_raw = data.get("profiles", [])
        profiles = [
            Profile.from_dict(item)
            for item in profiles_raw
            if isinstance(item, dict) and item.get("name")
        ]
        return cls(
            current_state=KeyboardState.from_dict(data.get("current_state")),
            profiles=profiles,
            restore_on_resume=bool(data.get("restore_on_resume", True)),
        )


class ConfigManager:
    """Reads and atomically writes AUCC JSON configuration."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path is not None else default_config_path()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> AppConfig:
        if not self.path.exists():
            return AppConfig()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return AppConfig.from_dict(raw)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return AppConfig()

    def save(self, config: AppConfig) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(config.to_dict(), indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=".config-", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(serialized)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def describe_state(state: KeyboardState) -> str:
    """Return a concise Portuguese human-readable description of a KeyboardState."""
    if state.mode == "off":
        return "Desligado"

    if state.mode == "mono":
        return f"Cor Única ({state.color.upper()}) • Brilho {state.brightness}/4"

    if state.mode == "h_alt":
        return (
            f"Alternada Horizontal ({state.color.upper()} / {state.color_b.upper()}) "
            f"• Brilho {state.brightness}/4"
        )

    if state.mode == "v_alt":
        return (
            f"Alternada Vertical ({state.color.upper()} / {state.color_b.upper()}) "
            f"• Brilho {state.brightness}/4"
        )

    if state.mode == "style":
        style_label = STYLE_METADATA.get(state.style, {}).get("label", state.style)
        color_suffix = ""
        if state.style_color:
            color_map = {code: label for code, label, _ in STYLE_COLOR_OPTIONS}
            color_name = color_map.get(state.style_color, state.style_color)
            color_suffix = f" ({color_name})"
        return (
            f"Efeito {style_label}{color_suffix} • Brilho {state.brightness}/4 "
            f"• Vel. {state.speed}/10"
        )

    return f"Modo {state.mode}"


class AUCCService:
    """Thread-safe service coordinating hardware writes with persistent config and profiles."""

    def __init__(
        self,
        config_manager: Optional[ConfigManager] = None,
        controller_factory: Callable[[], ControlCenter] = ControlCenter,
    ):
        self.config_manager = config_manager or ConfigManager()
        self._controller_factory = controller_factory
        self._lock = threading.Lock()

    def load_config(self) -> AppConfig:
        return self.config_manager.load()

    def get_state(self) -> KeyboardState:
        return self.load_config().current_state

    def apply_state(
        self,
        state: KeyboardState,
        persist: bool = True,
        save_to_chip: bool = False,
    ) -> KeyboardState:
        with self._lock:
            with self._controller_factory() as ctrl:
                ctrl.apply_state(state, save_changes=save_to_chip)
            if persist:
                cfg = self.config_manager.load()
                cfg.current_state = state
                self.config_manager.save(cfg)
        return state

    def restore_state(self) -> Optional[KeyboardState]:
        """Reapply persisted state if a config file exists (or apply default)."""
        cfg = self.config_manager.load()
        if not self.config_manager.exists():
            return None
        return self.apply_state(cfg.current_state, persist=False, save_to_chip=False)

    def toggle_power(self) -> KeyboardState:
        current = self.get_state()
        if current.mode == "off":
            next_state = current.copy(mode=current.last_active_mode)
        else:
            next_state = current.copy(mode="off", last_active_mode=current.mode)
        return self.apply_state(next_state, persist=True)

    def set_brightness(self, brightness: int) -> KeyboardState:
        current = self.get_state()
        clamped = max(1, min(4, int(brightness)))
        if current.mode == "off":
            next_state = current.copy(mode=current.last_active_mode, brightness=clamped)
        else:
            next_state = current.copy(brightness=clamped)
        return self.apply_state(next_state, persist=True)

    def step_brightness(self, delta: int) -> KeyboardState:
        current = self.get_state()
        if current.mode == "off":
            if delta > 0:
                return self.set_brightness(1)
            return current
        next_level = max(1, min(4, current.brightness + delta))
        if next_level == current.brightness:
            return current
        return self.set_brightness(next_level)

    def save_profile(self, name: str, state: KeyboardState) -> AppConfig:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("O nome do perfil não pode ser vazio.")
        with self._lock:
            cfg = self.config_manager.load()
            updated = False
            for idx, existing in enumerate(cfg.profiles):
                if existing.name.lower() == clean_name.lower():
                    cfg.profiles[idx] = Profile(name=clean_name, state=state.copy())
                    updated = True
                    break
            if not updated:
                cfg.profiles.append(Profile(name=clean_name, state=state.copy()))
            self.config_manager.save(cfg)
            return cfg

    def delete_profile(self, name: str) -> AppConfig:
        with self._lock:
            cfg = self.config_manager.load()
            cfg.profiles = [p for p in cfg.profiles if p.name.lower() != name.strip().lower()]
            self.config_manager.save(cfg)
            return cfg

    def apply_profile(
        self,
        name: str,
        persist: bool = True,
        save_to_chip: bool = False,
    ) -> KeyboardState:
        cfg = self.config_manager.load()
        target = next((p for p in cfg.profiles if p.name.lower() == name.strip().lower()), None)
        if target is None:
            raise KeyError(f"Perfil não encontrado: {name!r}")
        return self.apply_state(
            target.state.copy(), persist=persist, save_to_chip=save_to_chip
        )

    def set_restore_on_resume(self, enabled: bool) -> AppConfig:
        with self._lock:
            cfg = self.config_manager.load()
            cfg.restore_on_resume = bool(enabled)
            self.config_manager.save(cfg)
            return cfg
