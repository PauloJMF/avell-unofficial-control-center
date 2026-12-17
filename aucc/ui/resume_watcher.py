"""System D-Bus watcher that restores keyboard RGB settings after suspend/hibernate."""

from __future__ import annotations

import logging
from typing import Callable, Optional

from gi.repository import Gio, GLib

logger = logging.getLogger(__name__)


class ResumeWatcher:
    """Listens to org.freedesktop.login1.Manager.PrepareForSleep on the system bus."""

    def __init__(self, on_resume: Callable[[], None], delay_ms: int = 1500):
        self._on_resume = on_resume
        self._delay_ms = delay_ms
        self._connection: Optional[Gio.DBusConnection] = None
        self._subscription_id: int = 0
        self._pending_timeout_id: int = 0

    def start(self) -> bool:
        if self._subscription_id:
            return True
        try:
            self._connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._subscription_id = self._connection.signal_subscribe(
                "org.freedesktop.login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
                "/org/freedesktop/login1",
                None,
                Gio.DBusSignalFlags.NONE,
                self._handle_signal,
                None,
            )
            return True
        except Exception as exc:
            logger.warning("Não foi possível registrar listener PrepareForSleep: %s", exc)
            return False

    def stop(self) -> None:
        if self._pending_timeout_id:
            GLib.source_remove(self._pending_timeout_id)
            self._pending_timeout_id = 0
        if self._connection and self._subscription_id:
            try:
                self._connection.signal_unsubscribe(self._subscription_id)
            except Exception:
                pass
            self._subscription_id = 0

    def _handle_signal(
        self,
        connection,
        sender_name,
        object_path,
        interface_name,
        signal_name,
        parameters,
        user_data,
    ) -> None:
        try:
            (going_to_sleep,) = parameters.unpack()
        except Exception:
            return

        if going_to_sleep:
            return

        if self._pending_timeout_id:
            GLib.source_remove(self._pending_timeout_id)
        self._pending_timeout_id = GLib.timeout_add(self._delay_ms, self._fire_resume)

    def _fire_resume(self) -> bool:
        self._pending_timeout_id = 0
        try:
            self._on_resume()
        except Exception as exc:
            logger.warning("Erro ao restaurar teclado após suspensão: %s", exc)
        return False
