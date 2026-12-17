"""Helpers to inspect USB access permissions and install udev rules for ITE 8291."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from aucc.core.controller import DEFAULT_PRODUCT_ID, DEFAULT_VENDOR_ID

UDEV_RULE_DEST = Path("/etc/udev/rules.d/99-aucc-ite8291.rules")

UDEV_RULE_CONTENT = (
    "# Integrated Technology Express ITE Device(8291) RGB Keyboard Controller\n"
    'SUBSYSTEMS=="usb|hidraw", ATTRS{idVendor}=="048d", ATTRS{idProduct}=="ce00", TAG+="uaccess"\n'
)


def find_usb_devnode(
    vendor_id: int = DEFAULT_VENDOR_ID,
    product_id: int = DEFAULT_PRODUCT_ID,
) -> Optional[Path]:
    """Locate /dev/bus/usb/BBB/DDD for the given USB vendor/product ID via sysfs."""
    vendor_hex = f"{vendor_id:04x}"
    product_hex = f"{product_id:04x}"
    sys_usb = Path("/sys/bus/usb/devices")
    if not sys_usb.exists():
        return None

    for dev_dir in sys_usb.iterdir():
        vid_file = dev_dir / "idVendor"
        pid_file = dev_dir / "idProduct"
        if not (vid_file.exists() and pid_file.exists()):
            continue
        try:
            vid = vid_file.read_text(encoding="utf-8").strip().lower()
            pid = pid_file.read_text(encoding="utf-8").strip().lower()
            if vid == vendor_hex and pid == product_hex:
                busnum = int((dev_dir / "busnum").read_text(encoding="utf-8").strip())
                devnum = int((dev_dir / "devnum").read_text(encoding="utf-8").strip())
                return Path(f"/dev/bus/usb/{busnum:03d}/{devnum:03d}")
        except (OSError, ValueError):
            continue
    return None


def has_usb_write_permission(
    vendor_id: int = DEFAULT_VENDOR_ID,
    product_id: int = DEFAULT_PRODUCT_ID,
) -> Optional[bool]:
    """Check whether current user has read+write access to the USB device node.

    Returns True/False if device is present, or None if device was not found in sysfs.
    """
    devnode = find_usb_devnode(vendor_id, product_id)
    if devnode is None or not devnode.exists():
        return None
    return os.access(devnode, os.R_OK | os.W_OK)


def install_udev_rule(prefer_gui: bool = False) -> tuple[bool, str]:
    """Install /etc/udev/rules.d/99-aucc-ite8291.rules using pkexec or sudo (one-time)."""
    if os.geteuid() == 0:
        elevator: list[str] = []
    elif prefer_gui and shutil.which("pkexec"):
        elevator = ["pkexec"]
    elif shutil.which("sudo") and not prefer_gui:
        elevator = ["sudo"]
    elif shutil.which("pkexec"):
        elevator = ["pkexec"]
    elif shutil.which("sudo"):
        elevator = ["sudo"]
    else:
        return (
            False,
            "Nem 'pkexec' nem 'sudo' estão disponíveis. Copie manualmente "
            "packaging/udev/99-aucc-ite8291.rules para /etc/udev/rules.d/.",
        )

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".rules", delete=False
    ) as tmp:
        tmp.write(UDEV_RULE_CONTENT)
        tmp_path = tmp.name

    try:
        shell_cmd = (
            f"install -D -m 0644 {tmp_path} {UDEV_RULE_DEST} && "
            "udevadm control --reload-rules && "
            "udevadm trigger --subsystem-match=usb --attr-match=idVendor=048d --attr-match=idProduct=ce00 && "
            "udevadm trigger --subsystem-match=hidraw"
        )
        cmd = [*elevator, "sh", "-c", shell_cmd]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return False, f"Falha ao instalar regra udev: {err or f'código {result.returncode}'}"
        return True, f"Regra udev instalada em {UDEV_RULE_DEST} e recarregada com sucesso."
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
