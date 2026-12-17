"""Single-instance GTK4/Libadwaita desktop application with System Tray & sleep restore."""

from __future__ import annotations

import logging
import sys
from typing import Optional, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib

from aucc.core.config import AUCCService, KeyboardState
from aucc.core.handler import AUCCError, DevicePermissionError
from aucc.core.udev import install_udev_rule
from aucc.ui.resume_watcher import ResumeWatcher
from aucc.ui.tray import StatusNotifierTray
from aucc.ui.window import AUCCWindow

APP_ID = "io.github.aucc.ControlCenter"
logger = logging.getLogger(__name__)


class AUCCApplication(Adw.Application):
    """Coordinates GTK4 window, StatusNotifierItem tray icon, and resume restoration."""

    def __init__(self, service: Optional[AUCCService] = None):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self._service = service or AUCCService()
        self._window: Optional[AUCCWindow] = None
        self._tray: Optional[StatusNotifierTray] = None
        self._resume_watcher: Optional[ResumeWatcher] = None
        self._held = False

        self.add_main_option(
            "minimized",
            ord("m"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Inicia minimizado na bandeja do sistema",
            None,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)

        # Keep application alive even when the window is closed/hidden to tray
        self.hold()
        self._held = True

        config = self._service.load_config()

        self._tray = StatusNotifierTray(
            on_toggle_window=self.toggle_window,
            on_toggle_power=self.handle_toggle_power,
            on_set_brightness=self.handle_set_brightness,
            on_step_brightness=self.handle_step_brightness,
            on_set_color=self.handle_set_color,
            on_set_style=self.handle_set_style,
            on_apply_profile=self.handle_apply_profile,
            on_quit=self.quit_app,
        )
        self._tray.start(config)

        self._resume_watcher = ResumeWatcher(on_resume=self._handle_system_resume)
        self._resume_watcher.start()

        # Reapply saved state on startup if config exists
        if self._service.config_manager.exists():
            try:
                self._service.restore_state()
            except AUCCError as exc:
                logger.warning("Aviso ao restaurar estado inicial: %s", exc)

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        options = command_line.get_options_dict()
        minimized = options.contains("minimized")
        if not minimized:
            self.present_window()
        return 0

    def do_activate(self) -> None:
        self.present_window()

    def do_shutdown(self) -> None:
        if self._resume_watcher:
            self._resume_watcher.stop()
        if self._tray:
            self._tray.stop()
        Adw.Application.do_shutdown(self)

    def _ensure_window(self) -> AUCCWindow:
        if self._window is None:
            self._window = AUCCWindow(
                application=self,
                config=self._service.load_config(),
                on_apply_state=self.handle_apply_state,
                on_save_profile=self.handle_save_profile,
                on_delete_profile=self.handle_delete_profile,
                on_apply_profile=self.handle_apply_profile,
                on_toggle_resume=self.handle_toggle_resume,
                on_reapply=self.handle_reapply,
                on_install_udev=self.handle_install_udev,
                on_quit=self.quit_app,
            )
        return self._window

    def present_window(self) -> None:
        win = self._ensure_window()
        win.sync_from_config(self._service.load_config())
        win.set_visible(True)
        win.present()

    def toggle_window(self) -> None:
        if self._window is not None and self._window.get_visible():
            self._window.set_visible(False)
        else:
            self.present_window()

    def quit_app(self) -> None:
        if self._window is not None:
            self._window.destroy()
            self._window = None
        if self._held:
            self.release()
            self._held = False
        self.quit()

    def _sync_views(self) -> None:
        cfg = self._service.load_config()
        if self._tray:
            self._tray.update(cfg)
        if self._window:
            self._window.sync_from_config(cfg)

    def _report_error(self, exc: Exception) -> None:
        logger.error("Erro AUCC: %s", exc)
        if self._window:
            self._window.show_error(
                str(exc), show_udev_action=isinstance(exc, DevicePermissionError)
            )

    def _clear_error(self) -> None:
        if self._window:
            self._window.clear_error()

    # --- Handlers ---

    def handle_apply_state(self, state: KeyboardState) -> None:
        try:
            self._service.apply_state(state, persist=True)
            self._clear_error()
        except AUCCError as exc:
            self._report_error(exc)
        self._sync_views()

    def handle_toggle_power(self) -> None:
        try:
            self._service.toggle_power()
            self._clear_error()
        except AUCCError as exc:
            self._report_error(exc)
        self._sync_views()

    def handle_set_brightness(self, level: int) -> None:
        try:
            self._service.set_brightness(level)
            self._clear_error()
        except AUCCError as exc:
            self._report_error(exc)
        self._sync_views()

    def handle_step_brightness(self, delta: int) -> None:
        try:
            self._service.step_brightness(delta)
            self._clear_error()
        except AUCCError as exc:
            self._report_error(exc)
        self._sync_views()

    def handle_set_color(self, hex_color: str) -> None:
        current = self._service.get_state()
        self.handle_apply_state(current.copy(mode="mono", color=hex_color))

    def handle_set_style(self, style_id: str) -> None:
        current = self._service.get_state()
        self.handle_apply_state(current.copy(mode="style", style=style_id, style_color=None))

    def handle_save_profile(self, name: str, state: KeyboardState) -> None:
        try:
            self._service.save_profile(name, state)
            self._sync_views()
            if self._window:
                self._window.show_toast(f"Perfil '{name}' salvo.")
        except ValueError as exc:
            self._report_error(exc)

    def handle_delete_profile(self, name: str) -> None:
        self._service.delete_profile(name)
        self._sync_views()
        if self._window:
            self._window.show_toast(f"Perfil '{name}' removido.")

    def handle_apply_profile(self, name: str) -> None:
        try:
            self._service.apply_profile(name, persist=True)
            self._clear_error()
            self._sync_views()
            if self._window:
                self._window.show_toast(f"Perfil '{name}' aplicado.")
        except (AUCCError, KeyError) as exc:
            self._report_error(exc)

    def handle_toggle_resume(self, enabled: bool) -> None:
        self._service.set_restore_on_resume(enabled)
        if self._window:
            msg = (
                "Restauração após suspensão ativada."
                if enabled
                else "Restauração após suspensão desativada."
            )
            self._window.show_toast(msg)

    def handle_reapply(self) -> None:
        try:
            self._service.apply_state(self._service.get_state(), persist=False)
            self._clear_error()
            if self._window:
                self._window.show_toast("Iluminação reaplicada.")
        except AUCCError as exc:
            self._report_error(exc)

    def handle_install_udev(self) -> None:
        ok, message = install_udev_rule(prefer_gui=True)
        if ok:
            self._clear_error()
            if self._window:
                self._window.show_toast("Regra udev instalada com sucesso!")
            self.handle_reapply()
        elif self._window:
            self._window.show_error(message, show_udev_action=False)

    def _handle_system_resume(self) -> None:
        cfg = self._service.load_config()
        if not cfg.restore_on_resume:
            return
        try:
            self._service.restore_state()
            self._clear_error()
            logger.info("Estado RGB restaurado após retorno da suspensão.")
        except AUCCError as exc:
            logger.warning("Falha ao restaurar RGB após suspensão: %s", exc)


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="[aucc-gui] %(levelname)s: %(message)s")
    app = AUCCApplication()
    args = [sys.argv[0], *(argv if argv is not None else sys.argv[1:])]
    return int(app.run(args))


if __name__ == "__main__":
    sys.exit(main())
