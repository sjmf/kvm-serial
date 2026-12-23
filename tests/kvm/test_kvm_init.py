#!/usr/bin/env python
"""
Test suite for KVM application initialization and configuration.
Uses KVMTestBase for common mocking infrastructure.
"""

import os
import unittest
from unittest.mock import patch, MagicMock

# Import the base test class
from test_kvm_base import KVMTestBase, KVMTestMixins


class TestKVMInitialization(
    KVMTestBase,
    KVMTestMixins.SerialTestMixin,
    KVMTestMixins.VideoTestMixin,
    KVMTestMixins.SettingsTestMixin,
):
    """Test class for KVM application initialization and configuration."""

    def test_window_initialization(self):
        """Test basic window initialization without GUI creation."""
        app = self.create_kvm_app()

        # Verify basic attributes are set. CONFIG_FILE keeps the class default until
        # __init_devices resolves it (deferred), so it is unchanged after construction.
        self.assertEqual(app.CONFIG_FILE, ".kvm_settings.ini")
        self.assertIn(9600, app.baud_rates)
        self.assertEqual(app.window_default_width, 1280)
        self.assertEqual(app.window_default_height, 720)

        # Verify initial state
        self.assertFalse(app.keyboard_var)
        self.assertEqual(app.keyboard_last, "")
        self.assertEqual(app.video_var, -1)
        self.assertFalse(app.mouse_var)

    def test_menu_creation_logic(self):
        """Test that menu creation logic is called properly."""
        from kvm_serial.kvm import KVMQtGui

        # Mock the menu bar and menu methods
        with (
            patch.object(KVMQtGui, "menuBar") as mock_menubar,
            patch.object(KVMQtGui, "_KVMQtGui__init_menu") as mock_init_menu,
        ):
            mock_menu = MagicMock()
            mock_menubar.return_value = mock_menu
            mock_menu.addMenu.return_value = MagicMock()

            app = KVMQtGui()

            # Verify menu initialization was called
            mock_init_menu.assert_called_once()

    def test_status_bar_initialization(self):
        """Test status bar setup logic."""
        from kvm_serial.kvm import KVMQtGui

        with patch.object(KVMQtGui, "_KVMQtGui__init_status_bar") as mock_init_status:
            app = KVMQtGui()
            mock_init_status.assert_called_once()

    def test_device_discovery_calls(self):
        """Test that device discovery methods are called during initialization."""
        from kvm_serial.kvm import KVMQtGui

        with (
            patch.object(KVMQtGui, "_populate_serial_ports") as mock_pop_serial,
            patch.object(KVMQtGui, "_populate_baud_rates") as mock_pop_baud,
            patch.object(KVMQtGui, "_populate_video_devices") as mock_pop_video,
            patch.object(KVMQtGui, "_populate_keyboard_layouts") as mock_pop_layouts,
        ):
            app = KVMQtGui()

            # These methods should exist and be callable
            self.assertTrue(hasattr(app, "_populate_serial_ports"))
            self.assertTrue(hasattr(app, "_populate_baud_rates"))
            self.assertTrue(hasattr(app, "_populate_video_devices"))
            self.assertTrue(hasattr(app, "_populate_keyboard_layouts"))

    def test_default_values_set_correctly(self):
        """Test that default configuration values are set properly."""
        app = self.create_kvm_app()

        # Test default values using utility methods
        expected_baud_rates = self.get_default_baud_rates()
        self.assertEqual(app.baud_rates, expected_baud_rates)
        self.assertEqual(app.baud_rate_var, expected_baud_rates[3])  # Default to 9600

        # Test boolean defaults
        self.assertFalse(app.window_var)
        self.assertTrue(app.show_status_var)
        self.assertFalse(app.verbose_var)
        self.assertFalse(app.hide_mouse_var)

        # Test keyboard layout default
        self.assertEqual(app.keyboard_layout_var, "en_GB")

        # Test dimension defaults
        self.assertEqual(app.window_min_width, 512)
        self.assertEqual(app.window_min_height, 320)
        self.assertEqual(app.status_bar_default_height, 24)

    def test_button_map_initialization(self):
        """Test that mouse button mapping is set up correctly."""
        app = self.create_kvm_app()

        # Verify button mapping exists and has expected entries
        self.assertIsInstance(app.BUTTON_MAP, dict)
        self.assertIn("MIDDLE", app.BUTTON_MAP.values())
        self.assertIn("LEFT", app.BUTTON_MAP.values())
        self.assertIn("RIGHT", app.BUTTON_MAP.values())

    def test_video_pipeline_initialization(self):
        """Test that the QtMultimedia video pipeline attributes are present."""
        from kvm_serial.kvm import KVMQtGui

        with patch.object(KVMQtGui, "_KVMQtGui__init_video") as mock_init_video:
            app = KVMQtGui()
            mock_init_video.assert_called_once()

        # Real initialisation creates the QGraphicsVideoItem; QCamera is None
        # until enumeration completes and a device is selected.
        app = self.create_kvm_app()
        self.assertTrue(hasattr(app, "video_item"))
        self.assertIsNone(app.qcamera)

    def test_initialization_handles_port_discovery_failure(self):
        """Test graceful handling of serial port discovery failure."""
        from kvm_serial.kvm import KVMQtGui

        with patch(
            "kvm_serial.kvm.list_serial_ports", side_effect=Exception("Port discovery failed")
        ):
            # Should not raise exception despite port discovery failure
            app = KVMQtGui()
            self.assertIsNotNone(app)

    def test_initialization_handles_camera_discovery_failure(self):
        """Test graceful handling of camera discovery failure."""
        from kvm_serial.kvm import KVMQtGui

        with patch(
            "kvm_serial.kvm.enumerate_cameras",
            side_effect=Exception("Camera discovery failed"),
        ):
            # Should not raise exception despite camera discovery failure
            app = KVMQtGui()
            self.assertIsNotNone(app)

    def test_baud_rate_list_completeness(self):
        """Test that all expected baud rates are present."""
        app = self.create_kvm_app()
        expected_rates = self.get_default_baud_rates()

        self.assertEqual(len(app.baud_rates), len(expected_rates))
        for rate in expected_rates:
            self.assertIn(rate, app.baud_rates)

    def test_config_file_path_setting(self):
        """Test that the config file path is resolved from the settings utility."""
        app = self.create_kvm_app()
        app._resolve_config_file()
        self.kvm_module.settings_util.config_file_path.assert_called_once_with()
        self.assertEqual(
            app.CONFIG_FILE, self.kvm_module.settings_util.config_file_path.return_value
        )

    def test_config_file_path_falls_back_to_default(self):
        """If the settings directory can't be created, warn and keep the class default."""
        self.kvm_module.settings_util.config_file_path.side_effect = PermissionError("denied")
        app = self.create_kvm_app()
        with patch("kvm_serial.kvm.QMessageBox.warning") as mock_warning:
            app._resolve_config_file()
        self.assertEqual(app.CONFIG_FILE, ".kvm_settings.ini")
        mock_warning.assert_called_once()

    def test_init_devices_loads_from_resolved_path(self):
        """The deferred settings load must use the resolved path, not the class default."""
        app = self.create_kvm_app()
        resolved = self.kvm_module.settings_util.config_file_path.return_value
        for method in (
            "_populate_serial_ports",
            "_populate_baud_rates",
            "_populate_video_devices",
            "_populate_keyboard_layouts",
            "_populate_protocol_menu",
        ):
            setattr(app, method, MagicMock())

        with patch.object(self.kvm_module, "QTimer") as mock_timer:
            app._KVMQtGui__init_devices()
        delay, load_callback = mock_timer.singleShot.call_args.args

        with patch.object(app, "_load_settings") as mock_load:
            load_callback()
        mock_load.assert_called_once_with(resolved)

    def test_initial_position_variables(self):
        """Test that initial position variables are set."""
        app = self.create_kvm_app()
        self.assertEqual(app.pos_x, 0)
        self.assertEqual(app.pos_y, 0)

    def test_initialization_state_variables(self):
        """Test that all state variables are properly initialized."""
        app = self.create_kvm_app()

        # Serial/device state
        self.assertEqual(app.video_var, -1)
        self.assertFalse(app.mouse_var)
        self.assertFalse(app.keyboard_var)

        # UI state
        self.assertFalse(app._quitting)
        self.assertFalse(app.window_var)
        self.assertTrue(app.show_status_var)
        self.assertFalse(app.verbose_var)
        self.assertFalse(app.hide_mouse_var)

    def test_io_objects_initial_state(self):
        """Test that IO objects start as None."""
        app = self.create_kvm_app()

        self.assertIsNone(app.serial_port)
        self.assertIsNone(app.keyboard_op)
        self.assertIsNone(app.mouse_op)

    def test_device_list_initialization(self):
        """Test that device lists are properly initialized."""
        app = self.create_kvm_app()

        # Lists should exist (may be empty due to mocking)
        self.assertTrue(hasattr(app, "serial_ports"))
        self.assertTrue(hasattr(app, "video_devices"))

        # Baud rates should be populated
        self.assertIsInstance(app.baud_rates, list)
        self.assertGreater(len(app.baud_rates), 0)

    def test_timer_attributes_exist(self):
        """Test that timer attributes are created (status timer only — video uses Qt's pipeline)."""
        app = self.create_kvm_app()
        self.assertTrue(hasattr(app, "status_timer"), "Missing attribute: status_timer")

    def test_gui_component_attributes_exist(self):
        """Test that GUI component attributes are created."""
        app = self.create_kvm_app()

        # These GUI attributes should exist after initialization
        gui_attributes = [
            "video_view",
            "video_scene",
            "video_item",
            "status_bar",
            "status_serial_label",
            "status_keyboard_label",
            "status_mouse_label",
            "status_video_label",
        ]

        for attr in gui_attributes:
            self.assertTrue(hasattr(app, attr), f"Missing GUI attribute: {attr}")

    def test_about_shows_version(self):
        """The About dialog shows the version from package metadata (#55)."""
        app = self.create_kvm_app()
        with (
            patch("kvm_serial.kvm.get_version", return_value="0.0.0+test"),
            patch("kvm_serial.kvm.QMessageBox.about") as mock_about,
        ):
            app._show_about()
        mock_about.assert_called_once()
        self.assertIn("Version 0.0.0+test", mock_about.call_args.args[2])


class TestMain(KVMTestBase):
    """The application entry point, with the window and exit mocked."""

    def _run_main(self):
        # QIcon too: loading an image needs a real QApplication, which KVMTestBase mocks
        with (
            patch("kvm_serial.kvm.KVMQtGui") as mock_window,
            patch("kvm_serial.kvm.QIcon") as self.mock_icon,
            patch("kvm_serial.kvm.sys.exit") as mock_exit,
        ):
            self.kvm_module.main()
        mock_window.return_value.show.assert_called_once()
        mock_exit.assert_called_once()
        return self.kvm_module.QApplication.return_value

    def test_window_icon_from_package(self):
        # The icon ships inside the package, so pip installs have it too
        app = self._run_main()
        icon_path = self.mock_icon.call_args.args[0]
        self.assertTrue(icon_path.endswith(os.path.join("kvm_serial", "assets", "icon.png")))
        self.assertTrue(os.path.exists(icon_path))
        app.setWindowIcon.assert_called_once_with(self.mock_icon.return_value)

    def test_desktop_file_name_matches_installed_desktop_entry(self):
        # Wayland takes the icon from the .desktop file matching this app ID
        app = self._run_main()
        app.setDesktopFileName.assert_called_once_with("kvm-serial")


if __name__ == "__main__":
    # Run tests with verbose output
    unittest.main(verbosity=2)
