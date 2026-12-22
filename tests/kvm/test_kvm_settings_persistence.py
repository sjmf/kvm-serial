#!/usr/bin/env python
"""
Test suite for KVM settings persistence functionality.
Uses KVMTestBase for common mocking infrastructure.
"""

import os
import unittest
from unittest.mock import patch, MagicMock, call

# Import the base test class
from test_kvm_base import KVMTestBase, KVMTestMixins


class TestKVMSettingsPersistence(
    KVMTestBase,
    KVMTestMixins.SerialTestMixin,
    KVMTestMixins.VideoTestMixin,
    KVMTestMixins.SettingsTestMixin,
):
    """Test class for KVM settings persistence functionality."""

    def test_load_settings_partial_config(self):
        """Test loading with only some settings present."""
        app = self.create_kvm_app()
        partial_settings = {
            "serial_port": "/dev/ttyUSB0",
            "verbose": "True",
            # Missing other settings - should use defaults
        }

        app.serial_ports = ["/dev/ttyUSB0", "/dev/ttyUSB1"]
        app.video_devices = self.create_mock_cameras(2)
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=partial_settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            self.patch_kvm_method(app, "_apply_log_level"),
        ):
            app._load_settings("test_config.ini")

            # Verify only provided settings were applied
            self.assertEqual(app.serial_port_var, "/dev/ttyUSB0")
            self.assertTrue(app.verbose_var)
            # Other settings should remain at defaults
            self.assertFalse(app.window_var)  # Default
            self.assertTrue(app.show_status_var)  # Default

    def test_load_settings_invalid_serial_port(self):
        """Test handling of invalid serial port in settings."""
        app = self.create_kvm_app()
        invalid_settings = self.create_test_settings(
            {"serial_port": "/dev/invalid_port"}  # Not in available ports
        )

        app.serial_ports = ["/dev/ttyUSB0", "/dev/ttyUSB1"]
        app.video_devices = self.create_mock_cameras(2)
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=invalid_settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            # Store original value
            original_port = app.serial_port_var

            app._load_settings("test_config.ini")

            # Invalid port should be ignored, original value retained
            self.assertEqual(app.serial_port_var, original_port)

    def test_load_settings_invalid_baud_rate(self):
        """Test handling of invalid baud rate in settings."""
        app = self.create_kvm_app()
        invalid_settings = self.create_test_settings({"baud_rate": "999999"})  # Invalid baud rate

        app.serial_ports = ["/dev/ttyUSB0"]
        app.video_devices = self.create_mock_cameras(1)
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=invalid_settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            original_baud = app.baud_rate_var

            app._load_settings("test_config.ini")

            # Invalid baud rate should be ignored
            self.assertEqual(app.baud_rate_var, original_baud)

    def test_load_settings_invalid_video_device(self):
        """Test handling of invalid video device index."""
        app = self.create_kvm_app()

        # Test various invalid video device values
        invalid_values = ["10", "-1", "invalid", ""]

        for invalid_value in invalid_values:
            with self.subTest(video_device=invalid_value):
                invalid_settings = self.create_test_settings({"video_device": invalid_value})

                app.video_devices = self.create_mock_cameras(2)  # Only 0, 1 valid
                self._setup_mock_menus(app)

                with (
                    patch(
                        "kvm_serial.kvm.settings_util.load_settings", return_value=invalid_settings
                    ),
                    self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
                ):
                    original_video_var = app.video_var

                    app._load_settings("test_config.ini")

                    # Invalid video device should not change current setting
                    # (or should be handled gracefully)
                    if invalid_value in ["10", "-1"]:
                        # Out of range indices should be ignored
                        self.assertEqual(app.video_var, original_video_var)

    def test_load_settings_video_device_boundary_cases(self):
        """Test video device loading with boundary cases."""
        app = self.create_kvm_app()
        cameras = self.create_mock_cameras(3)  # Indices 0, 1, 2
        app.video_devices = cameras
        self._setup_mock_menus(app)

        # Test valid boundary cases
        boundary_cases = [
            ("0", 0),  # First device
            ("2", 2),  # Last device
        ]

        for setting_value, expected_index in boundary_cases:
            with self.subTest(video_device=setting_value):
                settings = self.create_test_settings({"video_device": setting_value})

                with (
                    patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
                    self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
                    patch.object(app, "_set_camera") as mock_set_camera,
                ):
                    app._load_settings("test_config.ini")

                    self.assertEqual(app.video_var, expected_index)
                    mock_set_camera.assert_called_with(cameras[expected_index])

    def _make_named_cameras(self, ids, name="USB Video"):
        """Create mock cameras that share one name but have distinct unique_ids."""
        cameras = self.create_mock_cameras(len(ids))
        for camera, uid in zip(cameras, ids):
            camera.unique_id = uid
            camera.__str__ = MagicMock(return_value=name)
        return cameras

    def test_load_settings_matches_video_device_by_id(self):
        """The saved unique_id wins over the saved position, which can go stale."""
        app = self.create_kvm_app()
        cameras = self._make_named_cameras(["id-a", "id-b"])
        app.video_devices = cameras
        self._setup_mock_menus(app)
        actions = [MagicMock(), MagicMock()]
        app.video_device_menu.actions.return_value = actions

        # Saved while id-b was at position 1; it has since moved to position 0.
        cameras.reverse()
        settings = self.create_test_settings({"video_device": "1", "video_device_id": "id-b"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._load_settings("test_config.ini")

        self.assertEqual(app.video_var, 0)
        self.assertEqual(app.video_device_var, "USB Video (1)")
        mock_set_camera.assert_called_with(cameras[0])
        actions[0].setChecked.assert_called_with(True)
        actions[1].setChecked.assert_called_with(False)

    def test_load_settings_falls_back_to_index_when_id_missing(self):
        """An unknown or absent unique_id falls back to the saved position."""
        app = self.create_kvm_app()
        cameras = self._make_named_cameras(["id-a", "id-b"])
        app.video_devices = cameras
        self._setup_mock_menus(app)

        for saved_id in ("id-gone", None):
            with self.subTest(video_device_id=saved_id):
                settings = self.create_test_settings({"video_device": "1"})
                if saved_id is not None:
                    settings["video_device_id"] = saved_id

                with (
                    patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
                    self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
                    patch.object(app, "_set_camera") as mock_set_camera,
                ):
                    app._load_settings("test_config.ini")

                self.assertEqual(app.video_var, 1)
                mock_set_camera.assert_called_with(cameras[1])

    def test_save_settings_writes_video_device_id(self):
        """The active camera's unique_id is saved alongside its position."""
        app = self.create_kvm_app()
        app.video_devices = self._make_named_cameras(["id-a", "id-b"])
        app.video_var = 1

        with (
            patch("kvm_serial.kvm.settings_util.save_settings") as mock_save,
            patch("kvm_serial.kvm.QMessageBox.information"),
        ):
            app._save_settings()

        saved = mock_save.call_args.args[2]
        self.assertEqual(saved["video_device"], "1")
        self.assertEqual(saved["video_device_id"], "id-b")

    def test_save_settings_success(self):
        """Test successful settings saving."""
        app = self.create_kvm_app()
        app.serial_port_var = "/dev/ttyUSB1"
        app.baud_rate_var = 115200
        app.video_var = 2
        app.window_var = True
        app.show_status_var = False
        app.verbose_var = True
        app.hide_mouse_var = True

        expected_settings = {
            "serial_port": "/dev/ttyUSB1",
            "video_device": "2",
            "video_device_id": "",
            "baud_rate": "115200",
            "resolution": "",
            "windowed": "True",
            "statusbar": "False",
            "verbose": "True",
            "hide_mouse": "True",
            "keyboard_layout": "en_GB",
            "protocol": "ch9329",
            "ch9350_state": "2",
        }

        with (
            patch("kvm_serial.kvm.settings_util.save_settings") as mock_save,
            patch("kvm_serial.kvm.QMessageBox.information") as mock_info,
        ):
            app._save_settings()

            mock_save.assert_called_once_with(app.CONFIG_FILE, "KVM", expected_settings)
            mock_info.assert_called_once()

    def test_save_settings_write_error_warns(self):
        """A failed write shows a warning instead of raising out of the Qt slot."""
        app = self.create_kvm_app()

        with (
            patch(
                "kvm_serial.kvm.settings_util.save_settings",
                side_effect=PermissionError("read-only"),
            ),
            patch("kvm_serial.kvm.QMessageBox.information") as mock_info,
            patch("kvm_serial.kvm.QMessageBox.warning") as mock_warning,
        ):
            app._save_settings()

            mock_warning.assert_called_once()
            mock_info.assert_not_called()

    def test_boolean_settings_conversion(self):
        """Test proper conversion of boolean settings to/from strings."""
        app = self.create_kvm_app()
        self._setup_mock_menus(app)

        # Test all boolean combinations
        boolean_test_cases = [
            ("True", True),
            ("true", False),  # Case sensitive - should be False
            ("False", False),
            ("false", False),  # Case sensitive
            ("", False),  # Empty string
            ("1", False),  # Non-boolean string
        ]

        for str_value, expected_bool in boolean_test_cases:
            with self.subTest(value=str_value):
                settings = self.create_test_settings(
                    {
                        "verbose": str_value,
                        "windowed": str_value,
                        "statusbar": str_value,
                        "hide_mouse": str_value,
                    }
                )

                with (
                    patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
                    self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
                    self.patch_kvm_method(app, "_apply_log_level"),
                ):
                    app._load_settings("test_config.ini")

                    self.assertEqual(
                        app.verbose_var, expected_bool, f"verbose_var failed for '{str_value}'"
                    )
                    self.assertEqual(
                        app.window_var, expected_bool, f"window_var failed for '{str_value}'"
                    )
                    self.assertEqual(
                        app.show_status_var,
                        expected_bool,
                        f"show_status_var failed for '{str_value}'",
                    )
                    self.assertEqual(
                        app.hide_mouse_var,
                        expected_bool,
                        f"hide_mouse_var failed for '{str_value}'",
                    )

    def test_menu_selection_updates_on_load(self):
        """Test that menu selections are updated when settings are loaded."""
        app = self.create_kvm_app()
        app.serial_ports = ["/dev/ttyUSB0", "/dev/ttyUSB1"]
        app.video_devices = self.create_mock_cameras(2)
        app.baud_rates = self.get_default_baud_rates()

        # Set up mock menus with action tracking
        mock_serial_actions = [MagicMock(), MagicMock()]
        mock_serial_actions[0].text.return_value = "/dev/ttyUSB0"
        mock_serial_actions[1].text.return_value = "/dev/ttyUSB1"

        mock_baud_actions = [MagicMock(), MagicMock()]
        mock_baud_actions[0].text.return_value = "9600"
        mock_baud_actions[1].text.return_value = "115200"

        mock_video_actions = [MagicMock(), MagicMock()]
        mock_video_actions[0].text.return_value = "Camera 0"
        mock_video_actions[1].text.return_value = "Camera 1"

        mock_layout_actions = [MagicMock(), MagicMock()]
        mock_layout_actions[0].text.return_value = "en_GB"
        mock_layout_actions[1].text.return_value = "en_US"

        app.serial_port_menu = MagicMock()
        app.serial_port_menu.actions.return_value = mock_serial_actions
        app.baud_rate_menu = MagicMock()
        app.baud_rate_menu.actions.return_value = mock_baud_actions
        app.video_device_menu = MagicMock()
        app.video_device_menu.actions.return_value = mock_video_actions
        app.keyboard_layout_menu = MagicMock()
        app.keyboard_layout_menu.actions.return_value = mock_layout_actions

        settings = self.create_test_settings(
            {
                "serial_port": "/dev/ttyUSB1",
                "baud_rate": "115200",
                "video_device": "1",
                "keyboard_layout": "en_US",
            }
        )

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            # Verify correct menu items were checked
            mock_serial_actions[1].setChecked.assert_called_with(True)
            mock_baud_actions[1].setChecked.assert_called_with(True)
            mock_video_actions[1].setChecked.assert_called_with(True)
            mock_layout_actions[1].setChecked.assert_called_with(True)

    def test_ui_state_updates_on_load(self):
        """Test that UI components are updated when settings are loaded."""
        app = self.create_kvm_app()

        # Mock UI components that should be updated
        app.video_view = MagicMock()
        app.mouse_action = MagicMock()
        app.verbose_action = MagicMock()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"hide_mouse": "True", "verbose": "True"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            patch("kvm_serial.kvm.Qt.CursorShape.BlankCursor", "BLANK"),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            self.patch_kvm_method(app, "_apply_log_level") as mock_apply_log,
        ):
            app._load_settings("test_config.ini")

            # Verify UI updates
            app.video_view.setCursor.assert_called_with("BLANK")
            app.mouse_action.setChecked.assert_called_with(True)
            app.verbose_action.setChecked.assert_called_with(True)
            mock_apply_log.assert_called_once()

    def test_settings_loading_with_missing_menus(self):
        """Test error handling when menus are not initialized."""
        app = self.create_kvm_app()

        # Don't set up menus - should raise TypeError
        app.video_device_menu = None
        app.baud_rate_menu = None
        app.serial_port_menu = None

        settings = self.create_test_settings()

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.assertRaises(TypeError),
        ):
            app._load_settings("test_config.ini")

    def test_load_settings_calls_init_serial(self):
        """Test that settings loading triggers serial initialization."""
        app = self.create_kvm_app()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"serial_port": "/dev/ttyUSB0", "baud_rate": "9600"})

        app.serial_ports = ["/dev/ttyUSB0"]
        app.baud_rates = self.get_default_baud_rates()

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial,
        ):
            app._load_settings("test_config.ini")

            # Serial initialization should be called after loading settings
            mock_init_serial.assert_called_once()

    def test_empty_settings_file_handling(self):
        """Test handling when settings file is empty or returns empty dict."""
        app = self.create_kvm_app()
        self._setup_mock_menus(app)

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value={}),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            # Should not raise exception with empty settings
            app._load_settings("test_config.ini")

            # Default values should be retained
            self.assertIn(app.baud_rate_var, self.get_default_baud_rates())
            self.assertFalse(app.window_var)
            self.assertTrue(app.show_status_var)

    def test_settings_file_path_usage(self):
        """Test that correct file path is used for settings operations."""
        app = self.create_kvm_app()

        # Test save operation
        with patch("kvm_serial.kvm.settings_util.save_settings") as mock_save:
            app._save_settings()

            # Should use the CONFIG_FILE constant
            mock_save.assert_called_once()
            args = mock_save.call_args[0]
            self.assertEqual(args[0], app.CONFIG_FILE)
            self.assertEqual(args[1], "KVM")

    def test_verbose_logging_application(self):
        """Test that verbose logging setting is properly applied."""
        app = self.create_kvm_app()
        app.verbose_action = MagicMock()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"verbose": "True"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            self.patch_kvm_method(app, "_apply_log_level") as mock_apply_log,
        ):
            app._load_settings("test_config.ini")

            # Verbose setting should be loaded and applied
            self.assertTrue(app.verbose_var)
            mock_apply_log.assert_called_once()

    def test_default_video_device_fallback(self):
        """Test fallback to first video device when setting is None."""
        app = self.create_kvm_app()
        cameras = self.create_mock_cameras(2)
        app.video_devices = cameras
        self._setup_mock_menus(app)

        # Settings with video_device as None (not present)
        settings = self.create_test_settings()
        del settings["video_device"]  # Remove video_device entirely

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._load_settings("test_config.ini")

            # Should default to first device
            mock_set_camera.assert_called_with(cameras[0])

    # Helper method to set up mock menus
    def test_load_settings_schedules_startup_update_check(self):
        """The startup update check runs after settings and devices are loaded (#55)."""
        app = self.create_kvm_app()
        self._setup_mock_menus(app)
        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value={}),
            patch.object(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")
        self.kvm_module.QTimer.singleShot.assert_any_call(0, app._startup_update_check)

    def _setup_mock_menus(self, app):
        """Set up mock menu objects for testing."""
        app.serial_port_menu = MagicMock()
        app.baud_rate_menu = MagicMock()
        app.video_device_menu = MagicMock()
        app.keyboard_layout_menu = MagicMock()
        app.protocol_menu = MagicMock()

        # Default empty actions
        app.serial_port_menu.actions.return_value = []
        app.baud_rate_menu.actions.return_value = []
        app.video_device_menu.actions.return_value = []
        app.keyboard_layout_menu.actions.return_value = []
        app.protocol_menu.actions.return_value = []

    def test_build_comm_cls_default_is_ch9329(self):
        """_build_comm_cls returns CH9329Comm when protocol_var is 'ch9329'."""
        from kvm_serial.utils.ch9329 import CH9329Comm

        app = self.create_kvm_app()
        app.protocol_var = "ch9329"
        assert app._build_comm_cls() is CH9329Comm

    def test_build_comm_cls_ch9350_binds_state(self):
        """_build_comm_cls returns a callable that constructs CH9350Comm
        with the chosen state."""
        from kvm_serial.utils.ch9350 import CH9350Comm
        from tests._utilities import MockSerial

        app = self.create_kvm_app()
        app.protocol_var = "ch9350"
        app.ch9350_state_var = 3

        cls = app._build_comm_cls()
        comm = cls(MockSerial())
        assert isinstance(comm, CH9350Comm)
        assert comm.state == 3

    def test_load_protocol_default_is_ch9329(self):
        """Settings without a protocol entry default to CH9329."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            self.assertEqual(app.protocol_var, "ch9329")

    def test_load_protocol_ch9350_state(self):
        """Saved CH9350 protocol with state restores both fields."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"protocol": "ch9350", "ch9350_state": "3"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            self.assertEqual(app.protocol_var, "ch9350")
            self.assertEqual(app.ch9350_state_var, 3)

    def test_load_protocol_invalid_state_falls_back(self):
        """An out-of-range ch9350_state falls back to CH9329 with a warning."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"protocol": "ch9350", "ch9350_state": "99"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            self.assertEqual(app.protocol_var, "ch9329")

    def test_load_keyboard_layout_from_settings(self):
        """Test loading keyboard layout from saved settings."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"keyboard_layout": "en_US"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            self.assertEqual(app.keyboard_layout_var, "en_US")

    def test_load_keyboard_layout_with_default(self):
        """Test keyboard layout defaults to en_GB when not in settings."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        # Settings without keyboard_layout
        settings = self.create_test_settings({})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            patch.object(
                app, "_detect_system_keyboard_layout", return_value="en_GB"
            ) as mock_detect,
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            # Verify auto-detection was called and returned en_GB
            mock_detect.assert_called_once()
            self.assertEqual(app.keyboard_layout_var, "en_GB")

    def test_auto_detect_system_keyboard_layout_en_us(self):
        """Test auto-detection of en_US keyboard layout without real Qt imports."""
        app = self.create_kvm_app()

        with patch("kvm_serial.kvm.QLocale") as mock_qlocale_class:
            # 1. Define arbitrary values for the constants
            mock_qlocale_class.English = 31
            mock_qlocale_class.UnitedStates = 225

            # 2. Setup the instance mock
            mock_locale = MagicMock()
            mock_locale.language.return_value = 31  # Matches English
            mock_locale.country.return_value = 225  # Matches UnitedStates

            # 3. Wire them together
            mock_qlocale_class.system.return_value = mock_locale

            result = app._detect_system_keyboard_layout()
            self.assertEqual(result, "en_US")

    def test_auto_detect_system_keyboard_layout_other_english(self):
        """Test en_GB fallback for other English variants (e.g., NZ)."""
        app = self.create_kvm_app()

        with patch("kvm_serial.kvm.QLocale") as mock_qlocale_class:
            mock_qlocale_class.English = 31
            mock_qlocale_class.UnitedStates = 225
            # Use a different number for a different country
            mock_qlocale_class.NewZealand = 3

            mock_locale = MagicMock()
            mock_locale.language.return_value = 31  # English
            mock_locale.country.return_value = 3  # NOT UnitedStates

            mock_qlocale_class.system.return_value = mock_locale

            result = app._detect_system_keyboard_layout()
            self.assertEqual(result, "en_GB")

    def test_auto_detect_system_keyboard_layout_non_english(self):
        """Test auto-detection defaults to en_GB for non-English locales."""
        app = self.create_kvm_app()

        mock_locale = MagicMock()
        mock_locale.language.return_value = MagicMock()  # Something other than English
        mock_locale.name.return_value = "de_DE"

        with (
            patch.dict(os.environ, {"LANG": "de_DE.UTF-8"}, clear=False),
            patch("kvm_serial.kvm.QLocale") as mock_qlocale_class,
            patch("kvm_serial.kvm.logging") as mock_logging,
        ):
            mock_qlocale_class.system.return_value = mock_locale
            mock_qlocale_class.English = MagicMock()  # Different value

            result = app._detect_system_keyboard_layout()

            self.assertEqual(result, "en_GB")
            mock_logging.debug.assert_called()

    def test_auto_detect_system_keyboard_layout_exception(self):
        """Test auto-detection gracefully defaults to en_GB when env vars are empty and QLocale is non-English."""
        app = self.create_kvm_app()

        mock_locale = MagicMock()
        mock_locale.language.return_value = MagicMock()  # Not English
        mock_locale.name.return_value = "de_DE"

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("kvm_serial.kvm.QLocale") as mock_qlocale_class,
        ):
            mock_qlocale_class.system.return_value = mock_locale
            mock_qlocale_class.English = MagicMock()  # Different value

            result = app._detect_system_keyboard_layout()

            # Falls back to QLocale which returns non-English, so defaults to en_GB
            self.assertEqual(result, "en_GB")

    def test_auto_detect_on_first_load(self):
        """Test auto-detection is triggered when keyboard_layout not in settings."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        # Settings without keyboard_layout
        settings = self.create_test_settings({})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            patch.object(
                app, "_detect_system_keyboard_layout", return_value="en_US"
            ) as mock_detect,
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            # Verify auto-detection was called
            mock_detect.assert_called_once()
            self.assertEqual(app.keyboard_layout_var, "en_US")

    def test_no_auto_detect_when_already_configured(self):
        """Test auto-detection is NOT triggered when keyboard_layout already in settings."""
        app = self.create_kvm_app()
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        # Settings WITH keyboard_layout
        settings = self.create_test_settings({"keyboard_layout": "en_US"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            patch.object(app, "_detect_system_keyboard_layout") as mock_detect,
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

            # Verify auto-detection was NOT called
            mock_detect.assert_not_called()
            self.assertEqual(app.keyboard_layout_var, "en_US")

    def test_resolution_applied_when_supported_by_device(self):
        """Saved resolution is applied via _set_camera when the device supports it."""
        app = self.create_kvm_app()
        cameras = self.create_mock_cameras(1)
        cameras[0].resolutions = [(1920, 1080), (1280, 720)]
        app.video_devices = cameras
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"resolution": "1920x1080"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._load_settings("test_config.ini")

        self.assertEqual(app.resolution_var, "1920x1080")
        mock_set_camera.assert_called_once_with(cameras[0], width=1920, height=1080)

    def test_resolution_cleared_when_unsupported_by_device(self):
        """Saved resolution that the device does not support is cleared; camera opens at default."""
        app = self.create_kvm_app()
        cameras = self.create_mock_cameras(1)
        # cameras[0].resolutions = [(1280, 720)] by default — does not support 1920x1080
        app.video_devices = cameras
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"resolution": "1920x1080"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._load_settings("test_config.ini")

        self.assertEqual(app.resolution_var, "")
        mock_set_camera.assert_called_once_with(cameras[0])

    def test_resolution_menu_rebuilt_for_non_default_device(self):
        """Resolution menu is repopulated for the saved device, not always device 0.

        Regression test: when a non-zero video_device is loaded from settings alongside
        a saved resolution, _load_settings must check the resolution against the selected
        device's capabilities — not device 0's — and open the camera exactly once.
        """
        app = self.create_kvm_app()
        cameras = self.create_mock_cameras(2)
        cameras[0].resolutions = [(1280, 720)]  # does NOT support 1920x1080
        cameras[1].resolutions = [(1920, 1080), (1280, 720)]
        app.video_devices = cameras
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)

        settings = self.create_test_settings({"video_device": "1", "resolution": "1920x1080"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._load_settings("test_config.ini")

        self.assertEqual(app.video_var, 1)
        self.assertEqual(app.resolution_var, "1920x1080")
        mock_set_camera.assert_called_once_with(cameras[1], width=1920, height=1080)

    def test_invalid_resolution_format_in_settings_is_ignored(self):
        """Malformed resolution string logs a warning and does not update resolution_var."""
        app = self.create_kvm_app()
        app.video_devices = self.create_mock_cameras(1)
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)
        app.resolution_menu = MagicMock()
        app.resolution_menu.actions.return_value = []

        settings = self.create_test_settings({"resolution": "notaresolution"})

        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
        ):
            app._load_settings("test_config.ini")

        self.assertEqual(app.resolution_var, "")  # unchanged from default

    def test_zero_resolution_in_settings_is_ignored(self):
        """Zero dimensions (e.g. '0x0') must not be stored in resolution_var."""
        app = self.create_kvm_app()
        app.video_devices = self.create_mock_cameras(1)
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)
        app.resolution_menu = MagicMock()
        app.resolution_menu.actions.return_value = []

        for bad in ("0x0", "0x1080", "1920x0"):
            with self.subTest(resolution=bad):
                app.resolution_var = ""
                settings = self.create_test_settings({"resolution": bad})
                with (
                    patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
                    self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
                ):
                    app._load_settings("test_config.ini")
                self.assertEqual(app.resolution_var, "")

    def test_whitespace_resolution_in_settings_is_normalised(self):
        """'1920x 1080' must be normalised to '1920x1080' so it matches menu labels."""
        app = self.create_kvm_app()
        cameras = self.create_mock_cameras(1)
        cameras[0].resolutions = [(1920, 1080)]
        app.video_devices = cameras
        app.baud_rates = self.get_default_baud_rates()
        self._setup_mock_menus(app)
        app.resolution_menu = MagicMock()
        app.resolution_menu.actions.return_value = []

        settings = self.create_test_settings({"resolution": "1920x 1080"})
        with (
            patch("kvm_serial.kvm.settings_util.load_settings", return_value=settings),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial"),
            patch.object(app, "_set_camera"),
        ):
            app._load_settings("test_config.ini")

        self.assertEqual(app.resolution_var, "1920x1080")

    def test_populate_resolution_menu_applies_stored_resolution(self):
        """After menu is populated, stored resolution_var is applied via _set_camera.

        This is the normal path: _load_settings stores resolution_var, then
        _populate_resolution_menu is called once cameras are found.
        """
        app = self.create_kvm_app()
        app.video_var = 0
        app.resolution_var = "1920x1080"

        actions = []
        menu = MagicMock()
        menu.addAction.side_effect = lambda a: actions.append(a)
        menu.addSeparator.side_effect = lambda: None
        menu.actions.side_effect = lambda: list(actions)
        menu.clear.side_effect = actions.clear
        app.resolution_menu = menu

        class _FakeQAction:
            def __init__(self, label, parent=None):
                self._text = label
                self._checked = False
                self.triggered = MagicMock()

            def text(self):
                return self._text

            def setCheckable(self, v):
                pass

            def setChecked(self, v):
                self._checked = v

        cameras = self.create_mock_cameras(1)
        cameras[0].resolutions = [(1920, 1080)]
        app.video_devices = cameras

        with (
            patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._populate_resolution_menu(0)

        mock_set_camera.assert_called_with(cameras[0], width=1920, height=1080)


if __name__ == "__main__":
    unittest.main(verbosity=2)
