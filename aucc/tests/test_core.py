"""Comprehensive unit tests for AUCC colors, handler, controller, config, CLI, and tray."""

from __future__ import annotations

import errno
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import usb.core

from aucc.core.colors import (
    color_to_rgb,
    get_h_alt_color_vector,
    get_mono_color_vector,
    get_v_alt_color_vector,
    normalize_color_hex,
    parse_color,
)
from aucc.core.config import AUCCService, ConfigManager, KeyboardState, describe_state
from aucc.core.controller import ControlCenter, build_style_string, parse_style_string
from aucc.core.handler import DeviceHandler, DeviceNotFoundError, DevicePermissionError
from aucc.main import main as cli_main


class FakeController:
    """In-memory mock controller for testing AUCCService & CLI without hardware."""

    def __init__(self):
        self.applied: list[tuple[KeyboardState, bool]] = []
        self.closed = False

    def apply_state(self, state: KeyboardState, save_changes: bool = False) -> None:
        self.applied.append((state.copy(), save_changes))

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False


class TestColors(unittest.TestCase):
    def test_named_and_hex_colors(self):
        self.assertEqual(parse_color("red"), [0x00, 0xFF, 0x00, 0x00])
        self.assertEqual(parse_color("GREEN"), [0x00, 0x00, 0xFF, 0x00])
        self.assertEqual(parse_color("#12ab34"), [0x00, 0x12, 0xAB, 0x34])
        self.assertEqual(parse_color("ff0088"), [0x00, 0xFF, 0x00, 0x88])
        self.assertEqual(parse_color("#0f8"), [0x00, 0x00, 0xFF, 0x88])
        self.assertEqual(parse_color((10, 20, 30)), [0x00, 10, 20, 30])
        self.assertEqual(color_to_rgb("#00ff88"), (0, 255, 136))
        self.assertEqual(normalize_color_hex("teal"), "#00ffff")

    def test_invalid_colors_raise(self):
        with self.assertRaises(ValueError):
            parse_color("notacolor")
        with self.assertRaises(ValueError):
            parse_color("#gggggg")
        with self.assertRaises(ValueError):
            parse_color((300, 0, 0))

    def test_vectors_length_and_content(self):
        mono = get_mono_color_vector("#112233")
        self.assertEqual(len(mono), 64)
        self.assertEqual(list(mono[:4]), [0x00, 0x11, 0x22, 0x33])

        h_alt = get_h_alt_color_vector("red", "#0000ff")
        self.assertEqual(len(h_alt), 64)
        self.assertEqual(list(h_alt[:8]), [0x00, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0xFF])

        v_alt = get_v_alt_color_vector("red", "blue")
        self.assertEqual(len(v_alt), 64)
        self.assertEqual(list(v_alt[:4]), [0x00, 0xFF, 0x00, 0x00])
        self.assertEqual(list(v_alt[32:36]), [0x00, 0x00, 0x00, 0xFF])


class TestDeviceHandler(unittest.TestCase):
    @patch("aucc.core.handler.usb.core.find", return_value=None)
    def test_missing_device_raises_device_not_found(self, _mock_find):
        with self.assertRaises(DeviceNotFoundError):
            DeviceHandler(0x048D, 0xCE00)

    @patch("aucc.core.handler.usb.core.find")
    def test_eacces_translates_to_permission_error(self, mock_find):
        fake_dev = MagicMock()
        fake_dev.is_kernel_driver_active.side_effect = usb.core.USBError(
            "Access denied", errno=errno.EACCES
        )
        mock_find.return_value = fake_dev

        with self.assertRaises(DevicePermissionError):
            DeviceHandler(0x048D, 0xCE00)

    @patch("aucc.core.handler.usb.util.dispose_resources")
    @patch("aucc.core.handler.usb.util.release_interface")
    @patch("aucc.core.handler.usb.util.claim_interface")
    @patch("aucc.core.handler.usb.util.find_descriptor")
    @patch("aucc.core.handler.usb.core.find")
    def test_context_manager_detaches_and_reattaches_driver(
        self, mock_find, mock_desc, mock_claim, mock_release, mock_dispose
    ):
        fake_dev = MagicMock()
        fake_dev.is_kernel_driver_active.return_value = True
        mock_find.return_value = fake_dev
        mock_desc.return_value = MagicMock()

        with ControlCenter(0x048D, 0xCE00) as ctrl:
            ctrl.apply_state(KeyboardState(mode="mono", color="#00ff88", brightness=3))

        fake_dev.detach_kernel_driver.assert_called_once_with(1)
        mock_claim.assert_called_once_with(fake_dev, 1)
        mock_release.assert_called_once_with(fake_dev, 1)
        mock_dispose.assert_called_once_with(fake_dev)
        fake_dev.attach_kernel_driver.assert_called_once_with(1)

        # Verify ctrl_transfer defaults to volatile/RAM writes (save_changes=0x00) to avoid chip flash wear
        ctrl_calls = [call.args[4] for call in fake_dev.ctrl_transfer.call_args_list]
        self.assertIn((0x08, 0x02, 0x33, 0x00, 0x24, 0x00, 0x00, 0x00), ctrl_calls)
        self.assertIn((0x12, 0x00, 0x00, 0x08, 0x00, 0x00, 0x00, 0x00), ctrl_calls)
        self.assertEqual(fake_dev.write.call_count, 8)

    @patch("aucc.core.handler.usb.util.dispose_resources")
    @patch("aucc.core.handler.usb.util.release_interface")
    @patch("aucc.core.handler.usb.util.claim_interface")
    @patch("aucc.core.handler.usb.util.find_descriptor")
    @patch("aucc.core.handler.usb.core.find")
    def test_explicit_save_changes_writes_chip_flag(
        self, mock_find, mock_desc, _mock_claim, _mock_release, _mock_dispose
    ):
        fake_dev = MagicMock()
        fake_dev.is_kernel_driver_active.return_value = False
        mock_find.return_value = fake_dev
        mock_desc.return_value = MagicMock()

        with ControlCenter(0x048D, 0xCE00) as ctrl:
            ctrl.apply_state(
                KeyboardState(mode="mono", color="#00ff88", brightness=3),
                save_changes=True,
            )

        ctrl_calls = [call.args[4] for call in fake_dev.ctrl_transfer.call_args_list]
        self.assertIn((0x08, 0x02, 0x33, 0x00, 0x24, 0x00, 0x00, 0x01), ctrl_calls)
        self.assertIn((0x12, 0x00, 0x00, 0x08, 0x01, 0x00, 0x00, 0x00), ctrl_calls)


class TestConfigAndCLI(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg_path = Path(self._tmp.name) / "aucc" / "config.json"
        self.created_controllers: list[FakeController] = []

        def factory():
            c = FakeController()
            self.created_controllers.append(c)
            return c

        self.service = AUCCService(
            config_manager=ConfigManager(self.cfg_path),
            controller_factory=factory,
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_persistence_profiles_and_power_toggle(self):
        state = KeyboardState(mode="mono", color="#00ff88", brightness=3)
        self.service.apply_state(state, persist=True)
        self.assertTrue(self.cfg_path.exists())

        loaded = self.service.get_state()
        self.assertEqual(loaded.mode, "mono")
        self.assertEqual(loaded.color, "#00ff88")
        self.assertEqual(loaded.brightness, 3)

        # Save profile
        self.service.save_profile("Coding", loaded)
        cfg = self.service.load_config()
        self.assertEqual(len(cfg.profiles), 1)
        self.assertEqual(cfg.profiles[0].name, "Coding")

        # Toggle off & back on remembers last_active_mode
        off_state = self.service.toggle_power()
        self.assertEqual(off_state.mode, "off")
        self.assertEqual(off_state.last_active_mode, "mono")

        on_state = self.service.toggle_power()
        self.assertEqual(on_state.mode, "mono")
        self.assertEqual(on_state.color, "#00ff88")

        # Apply profile and delete it
        self.service.apply_profile("Coding")
        self.service.delete_profile("Coding")
        self.assertEqual(self.service.load_config().profiles, [])

    def test_cli_commands_and_restore(self):
        rc = cli_main(["-c", "#112233", "-b", "2", "--save-profile", "Noite"], service=self.service)
        self.assertEqual(rc, 0)
        self.assertEqual(self.service.get_state().color, "#112233")
        self.assertEqual(self.service.get_state().brightness, 2)
        self.assertFalse(self.created_controllers[-1].applied[-1][1])

        rc = cli_main(["-s", "breathingb", "--speed", "4", "-b", "3"], service=self.service)
        self.assertEqual(rc, 0)
        st = self.service.get_state()
        self.assertEqual(st.mode, "style")
        self.assertEqual(st.style, "breathing")
        self.assertEqual(st.style_color, "b")
        self.assertEqual(st.speed, 4)
        self.assertFalse(self.created_controllers[-1].applied[-1][1])

        rc = cli_main(["--profile", "Noite", "--save-to-chip"], service=self.service)
        self.assertEqual(rc, 0)
        self.assertEqual(self.service.get_state().color, "#112233")
        self.assertTrue(self.created_controllers[-1].applied[-1][1])

        before_count = len(self.created_controllers)
        rc = cli_main(["--restore"], service=self.service)
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.created_controllers), before_count + 1)
        self.assertTrue(self.created_controllers[-1].closed)
        self.assertFalse(self.created_controllers[-1].applied[-1][1])

    def test_style_parsing_and_descriptions(self):
        self.assertEqual(parse_style_string("rippler"), ("ripple", "r"))
        self.assertEqual(parse_style_string("rainbow"), ("rainbow", None))
        self.assertEqual(build_style_string("breathing", "b"), "breathingb")
        self.assertEqual(build_style_string("rainbow", "r"), "rainbow")
        self.assertIn("Desligado", describe_state(KeyboardState(mode="off")))
        self.assertIn("#00FF88", describe_state(KeyboardState(mode="mono", color="#00ff88")))


if __name__ == "__main__":
    unittest.main()
