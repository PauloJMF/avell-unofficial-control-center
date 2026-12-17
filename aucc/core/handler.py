"""
Copyright (c) 2019, Rodrigo Gomes.
Distributed under the terms of the MIT License.
The full license is in the file LICENSE, distributed with this software.
Created on May 27, 2019
@author: @rodgomesc
"""

from __future__ import annotations

import errno
import sys
from typing import Optional, Sequence

import usb.core
import usb.util


class AUCCError(Exception):
    """Base exception for AUCC hardware and control errors."""


class DeviceNotFoundError(AUCCError):
    """Raised when the ITE 8291 RGB keyboard controller is not found."""


class DevicePermissionError(AUCCError):
    """Raised when the user lacks USB permissions to access the controller."""


def _wrap_usb_error(exc: usb.core.USBError, vendor_id: int, product_id: int) -> AUCCError:
    if getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM):
        return DevicePermissionError(
            f"Sem permissão para acessar o teclado RGB USB ({vendor_id:04x}:{product_id:04x}). "
            "Instale a regra udev executando 'aucc --install-udev' (uma única vez) para usar sem sudo."
        )
    return AUCCError(f"Erro USB ao comunicar com o teclado ({vendor_id:04x}:{product_id:04x}): {exc}")


class Device:
    """Low-level pyusb wrapper for ITE 8291 RGB controller with clean resource lifecycle."""

    def __init__(self, vendor_id: int, product_id: int, interface: Optional[int] = None):
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.interface_id = self._get_interface() if interface is None else interface
        self._detached_kernel_driver = False
        self._claimed = False
        self._closed = False

        self._device = self._get_device(vendor_id, product_id)
        try:
            cfg = self._device.get_active_configuration()
            intf = cfg[(self.interface_id, 0)]
            if not sys.platform.startswith("win"):
                usb.util.claim_interface(self._device, self.interface_id)
                self._claimed = True
            self.in_ep = self._get_endpoint(intf, usb.util.ENDPOINT_IN)
            self.out_ep = self._get_endpoint(intf, usb.util.ENDPOINT_OUT)
        except usb.core.USBError as exc:
            self.close()
            raise _wrap_usb_error(exc, vendor_id, product_id) from exc

    def _get_device(self, vendor: int, product: int):
        try:
            device = usb.core.find(idVendor=vendor, idProduct=product)
        except usb.core.USBError as exc:
            raise _wrap_usb_error(exc, vendor, product) from exc

        if device is None:
            raise DeviceNotFoundError(
                f"Controlador RGB ITE 8291 ({vendor:04x}:{product:04x}) não encontrado."
            )

        # On Linux interface is 1; on Windows interface is 0
        if not sys.platform.startswith("win"):
            try:
                if device.is_kernel_driver_active(self.interface_id):
                    device.detach_kernel_driver(self.interface_id)
                    self._detached_kernel_driver = True
            except NotImplementedError:
                pass
            except usb.core.USBError as exc:
                raise _wrap_usb_error(exc, vendor, product) from exc

        return device

    def _get_interface(self) -> int:
        return 0 if sys.platform.startswith("win") else 1

    def _get_endpoint(self, intf, ep_type):
        return usb.util.find_descriptor(
            intf,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == ep_type,
        )

    def close(self) -> None:
        """Release USB interface, dispose resources, and reattach kernel driver if detached."""
        if self._closed or self._device is None:
            return
        self._closed = True
        try:
            if self._claimed:
                try:
                    usb.util.release_interface(self._device, self.interface_id)
                except usb.core.USBError:
                    pass
                self._claimed = False
            try:
                usb.util.dispose_resources(self._device)
            except usb.core.USBError:
                pass
            if self._detached_kernel_driver and not sys.platform.startswith("win"):
                try:
                    self._device.attach_kernel_driver(self.interface_id)
                except (usb.core.USBError, NotImplementedError):
                    pass
                self._detached_kernel_driver = False
        finally:
            self._device = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False


class DeviceHandler(Device):
    """HID control/bulk transport handler for ITE 8291."""

    def __init__(self, vendor_id: int, product_id: int, interface: Optional[int] = None):
        super().__init__(vendor_id, product_id, interface=interface)
        self.bmRequestType = 0x21
        self.bRequest = 0x09
        self.wValue = 0x300
        self.wIndex = self.interface_id

    def ctrl_write(self, *payload: int) -> None:
        try:
            self._device.ctrl_transfer(
                self.bmRequestType, self.bRequest, self.wValue, self.wIndex, payload
            )
        except usb.core.USBError as exc:
            raise _wrap_usb_error(exc, self.vendor_id, self.product_id) from exc

    def bulk_write(self, times: int = 1, payload: Optional[Sequence[int]] = None) -> None:
        try:
            for _ in range(times):
                self._device.write(self.out_ep, payload)
        except usb.core.USBError as exc:
            raise _wrap_usb_error(exc, self.vendor_id, self.product_id) from exc
