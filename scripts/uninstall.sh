#!/usr/bin/env bash
set -euo pipefail

VENV_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/aucc"
BIN_DIR="$HOME/.local/bin"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

echo "==> Removendo Avell Unofficial Control Center (AUCC)..."

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now aucc-restore.service >/dev/null 2>&1 || true
fi

rm -f \
    "$SYSTEMD_USER_DIR/aucc-restore.service" \
    "$APP_DIR/io.github.aucc.ControlCenter.desktop" \
    "$AUTOSTART_DIR/io.github.aucc.ControlCenter.desktop" \
    "$ICON_DIR/io.github.aucc.ControlCenter.svg" \
    "$BIN_DIR/aucc" \
    "$BIN_DIR/aucc-gui"

rm -rf "$VENV_DIR"

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
fi

echo "Desinstalação concluída. (Suas configurações em ~/.config/aucc foram mantidas.)"
