#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/aucc/venv"
BIN_DIR="$HOME/.local/bin"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

echo "==> Instalando Avell Unofficial Control Center (AUCC)"
echo "    Repositório : $REPO_DIR"
echo "    Virtualenv  : $VENV_DIR"

mkdir -p "$(dirname "$VENV_DIR")" "$BIN_DIR" "$APP_DIR" "$ICON_DIR" "$AUTOSTART_DIR" "$SYSTEMD_USER_DIR"

if [ ! -d "$VENV_DIR" ]; then
    echo "==> Criando ambiente Python com acesso ao GTK4/Libadwaita do sistema..."
    python3 -m venv --system-site-packages "$VENV_DIR"
fi

echo "==> Instalando pacote AUCC e dependência pyusb..."
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet --no-build-isolation --editable "$REPO_DIR"

ln -sf "$VENV_DIR/bin/aucc" "$BIN_DIR/aucc"
ln -sf "$VENV_DIR/bin/aucc-gui" "$BIN_DIR/aucc-gui"

echo "==> Instalando ícone e entradas de aplicativo / autostart..."
cp "$REPO_DIR/packaging/icons/io.github.aucc.ControlCenter.svg" "$ICON_DIR/io.github.aucc.ControlCenter.svg"

sed "s|^Exec=aucc-gui|Exec=$BIN_DIR/aucc-gui|" \
    "$REPO_DIR/packaging/desktop/io.github.aucc.ControlCenter.desktop" \
    > "$APP_DIR/io.github.aucc.ControlCenter.desktop"

sed "s|^Exec=aucc-gui|Exec=$BIN_DIR/aucc-gui --minimized|" \
    "$REPO_DIR/packaging/desktop/io.github.aucc.ControlCenter.desktop" \
    > "$AUTOSTART_DIR/io.github.aucc.ControlCenter.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "==> Instalando serviço systemd --user para restauração no login..."
sed "s|%h/.local/bin/aucc|$BIN_DIR/aucc|" \
    "$REPO_DIR/packaging/systemd/aucc-restore.service" \
    > "$SYSTEMD_USER_DIR/aucc-restore.service"

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
    systemctl --user enable aucc-restore.service || true
fi

echo "==> Verificando permissão USB (048d:ce00) sem sudo..."
PERM_STATUS="$("$VENV_DIR/bin/python" -c '
from aucc.core.udev import has_usb_write_permission
p = has_usb_write_permission()
print("ok" if p is True else ("denied" if p is False else "missing"))
')"

if [ "$PERM_STATUS" = "ok" ]; then
    echo "    OK: seu usuário já possui acesso de leitura/escrita ao teclado RGB (nenhum sudo necessário)."
elif [ "$PERM_STATUS" = "denied" ]; then
    echo "    AVISO: seu usuário ainda não tem permissão no dispositivo USB 048d:ce00."
    echo "    Execute uma única vez: $BIN_DIR/aucc --install-udev"
else
    echo "    NOTA: dispositivo 048d:ce00 não detectado agora. Se precisar de permissão depois, execute: $BIN_DIR/aucc --install-udev"
fi

echo ""
echo "Instalação concluída!"
echo "  - CLI  : $BIN_DIR/aucc --status"
echo "  - GUI  : $BIN_DIR/aucc-gui"
echo "  - Tray : iniciará automaticamente minimizado no próximo login."
