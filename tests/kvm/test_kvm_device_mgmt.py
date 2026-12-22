#!/usr/bin/env python
"""
Test suite for KVM device management functionality.
Uses KVMTestBase for common mocking infrastructure.
"""

import unittest
from unittest.mock import patch, MagicMock
from serial import SerialException

# Import the base test class
from test_kvm_base import KVMTestBase, KVMTestMixins


class TestKVMDeviceManagement(
    KVMTestBase, KVMTestMixins.SerialTestMixin, KVMTestMixins.VideoTestMixin
):
    """Test class for KVM device management functionality."""

    def test_populate_serial_ports_success(self):
        """Test successful serial port discovery and population."""
        test_ports = self.create_mock_serial_ports()

        app = self.create_kvm_app()

        with (
            patch("kvm_serial.kvm.list_serial_ports", return_value=test_ports),
            self.patch_kvm_method(app, "_populate_serial_port_menu"),
        ):
            app._populate_serial_ports()

            self.assertEqual(app.serial_ports, test_ports)
            self.assertEqual(app.serial_port_var, test_ports[-1])

    def test_populate_serial_ports_sets_var_before_menu_build(self):
        """Regression: _populate_serial_port_menu reads serial_port_var to mark
        the active entry's checkmark. serial_port_var must be set BEFORE the
        menu is built — same class of bug as the video device checkmark.
        """
        test_ports = self.create_mock_serial_ports()
        app = self.create_kvm_app()
        observed = []

        def record():
            observed.append(app.serial_port_var)

        with (
            patch("kvm_serial.kvm.list_serial_ports", return_value=test_ports),
            patch.object(app, "_populate_serial_port_menu", side_effect=record),
        ):
            app._populate_serial_ports()

        self.assertEqual(observed, [test_ports[-1]])

    def test_populate_serial_ports_empty_list(self):
        """Test handling when no serial ports are found."""
        app = self.create_kvm_app()

        with (
            patch("kvm_serial.kvm.list_serial_ports", return_value=[]),
            self.patch_kvm_method(app, "_populate_serial_port_menu"),
            patch("kvm_serial.kvm.QMessageBox.warning") as mock_warning,
        ):
            app._populate_serial_ports()

            self.assert_error_handling(mock_warning)
            self.assertEqual(app.serial_ports, [])
            self.assertEqual(app.serial_port_var, "None found")

    def test_populate_serial_ports_exception_handling(self):
        """Test handling of exceptions during serial port discovery."""
        app = self.create_kvm_app()

        with (
            patch(
                "kvm_serial.kvm.list_serial_ports", side_effect=Exception("Port discovery failed")
            ),
            self.patch_kvm_method(app, "_populate_serial_port_menu"),
            patch("kvm_serial.kvm.QMessageBox.critical") as mock_critical,
        ):
            app._populate_serial_ports()

            self.assert_error_handling(mock_critical)
            self.assertEqual(app.serial_ports, [])
            self.assertEqual(app.serial_port_var, "Error")

    def test_serial_port_selection(self):
        """Test serial port selection logic."""
        app = self.create_kvm_app()
        test_ports = self.create_mock_serial_ports()
        app.serial_ports = test_ports

        # Mock the menu
        mock_action = MagicMock()
        mock_action.text.return_value = test_ports[1]
        mock_menu = MagicMock()
        mock_menu.actions.return_value = [mock_action]
        app.serial_port_menu = mock_menu

        with self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial:
            app._on_serial_port_selected(test_ports[1])

            self.assertEqual(app.serial_port_var, test_ports[1])
            mock_init_serial.assert_called_once()

    def test_baud_rate_selection(self):
        """Test baud rate selection logic."""
        app = self.create_kvm_app()
        baud_rates = self.get_default_baud_rates()
        test_rate = baud_rates[-1]  # 115200

        # Mock the baud rate menu
        mock_action = MagicMock()
        mock_action.text.return_value = str(test_rate)
        mock_menu = MagicMock()
        mock_menu.actions.return_value = [mock_action]
        app.baud_rate_menu = mock_menu

        with self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial:
            app._on_baud_rate_selected(test_rate)

            self.assertEqual(app.baud_rate_var, test_rate)
            mock_init_serial.assert_called_once()

    def test_populate_video_devices_success(self):
        """Test successful video device discovery and population."""
        test_cameras = self.create_mock_cameras(2)
        app = self.create_kvm_app()

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=test_cameras),
            self.patch_kvm_method(app, "_populate_video_device_menu"),
            self.patch_kvm_method(app, "_set_camera"),
            self.patch_kvm_method(app, "_populate_resolution_menu"),
        ):
            app._populate_video_devices()

            self.assertEqual(app.video_devices, test_cameras)
            self.assertEqual(app.video_device_var, str(test_cameras[0]))
            self.assertEqual(app.video_var, 0)

    def test_populate_video_devices_sets_video_var_before_menu_build(self):
        """Regression: _populate_video_device_menu reads video_var to mark the
        active entry's checkmark. video_var must be set BEFORE the menu is built,
        otherwise no checkmark appears on first launch when no settings file
        carries an explicit video_device entry to re-apply later. Surfaced this
        Windows-only checkmark bug during the QtMultimedia migration.
        """
        test_cameras = self.create_mock_cameras(2)
        app = self.create_kvm_app()
        observed_video_var = []

        def record_video_var():
            observed_video_var.append(app.video_var)

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=test_cameras),
            patch.object(app, "_populate_video_device_menu", side_effect=record_video_var),
            self.patch_kvm_method(app, "_set_camera"),
            self.patch_kvm_method(app, "_populate_resolution_menu"),
        ):
            app._populate_video_devices()

        self.assertEqual(observed_video_var, [0])

    def test_populate_video_devices_empty_list(self):
        """Test handling when no video devices are found."""
        app = self.create_kvm_app()

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=[]),
            self.patch_kvm_method(app, "_populate_video_device_menu"),
            patch("kvm_serial.kvm.QMessageBox.warning") as mock_warning,
        ):
            app._populate_video_devices()

            self.assert_error_handling(mock_warning)
            self.assertEqual(app.video_devices, [])
            self.assertEqual(app.video_device_var, "None found")

    def test_populate_video_devices_exception_handling(self):
        """Test handling of exceptions during video device discovery."""
        app = self.create_kvm_app()

        with (
            patch(
                "kvm_serial.kvm.enumerate_cameras",
                side_effect=Exception("Camera discovery failed"),
            ),
            self.patch_kvm_method(app, "_populate_video_device_menu"),
            patch("kvm_serial.kvm.QMessageBox.critical") as mock_critical,
        ):
            app._populate_video_devices()

            self.assert_error_handling(mock_critical)
            self.assertEqual(app.video_devices, [])
            self.assertEqual(app.video_device_var, "Error")

    def test_video_device_selection(self):
        """Test video device selection logic."""
        app = self.create_kvm_app()
        test_cameras = self.create_mock_cameras(2)
        app.video_devices = test_cameras

        # Mock the menu
        mock_action = MagicMock()
        mock_action.text.return_value = str(test_cameras[1])
        mock_menu = MagicMock()
        mock_menu.actions.return_value = [mock_action]
        app.video_device_menu = mock_menu

        with (
            self.patch_kvm_method(app, "_set_camera") as mock_set_camera,
            self.patch_kvm_method(app, "_populate_resolution_menu"),
        ):
            app._on_video_device_selected(1, str(test_cameras[1]))

        self.assert_video_device_selection(app, 1, str(test_cameras[1]))
        mock_set_camera.assert_called_once_with(test_cameras[1])

    def test_serial_initialization_success(self):
        """Test successful serial port initialization."""
        app = self.create_kvm_app()
        app.serial_port_var = "/dev/ttyUSB0"
        app.baud_rate_var = 9600

        mock_serial_instance = self.create_mock_serial_instance()
        mock_qtop_instance = MagicMock()
        mock_mouseop_instance = MagicMock()

        with (
            patch("kvm_serial.kvm.Serial", return_value=mock_serial_instance) as mock_serial_class,
            patch("kvm_serial.kvm.QtOp", return_value=mock_qtop_instance) as mock_qtop,
            patch("kvm_serial.kvm.MouseOp", return_value=mock_mouseop_instance) as mock_mouseop,
        ):
            app._KVMQtGui__init_serial()

            # A write timeout stops a write nothing reads from freezing the GUI thread.
            mock_serial_class.assert_called_once_with(
                "/dev/ttyUSB0", 9600, write_timeout=self.kvm_module.WRITE_TIMEOUT_S
            )
            self.assertEqual(app.serial_port, mock_serial_instance)
            mock_qtop.assert_called_once_with(mock_serial_instance, layout="en_GB")
            mock_mouseop.assert_called_once_with(mock_serial_instance)
            self.assertEqual(app.keyboard_op, mock_qtop_instance)
            self.assertEqual(app.mouse_op, mock_mouseop_instance)

    def test_serial_initialization_failure(self):
        """Test handling of serial port initialization failure."""
        app = self.create_kvm_app()
        app.serial_port_var = "/dev/ttyUSB0"
        app.baud_rate_var = 9600

        with (
            patch("kvm_serial.kvm.Serial", side_effect=SerialException("Port not available")),
            patch("kvm_serial.kvm.QMessageBox.critical") as mock_critical,
        ):
            app._KVMQtGui__init_serial()

            self.assert_error_handling(mock_critical)
            self.assertIsNone(app.serial_port)
            self.assertIsNone(app.keyboard_op)
            self.assertIsNone(app.mouse_op)

    def test_serial_port_closing(self):
        """Test proper serial port closing."""
        app = self.create_kvm_app()
        mock_serial_port = self.create_mock_serial_instance()
        app.serial_port = mock_serial_port

        app._close_serial_port()

        mock_serial_port.close.assert_called_once()
        self.assertIsNone(app.serial_port)

    def test_serial_port_closing_with_exception(self):
        """Test handling exceptions during serial port closing."""
        app = self.create_kvm_app()
        mock_serial_port = self.create_mock_serial_instance()
        mock_serial_port.close.side_effect = Exception("Close failed")
        app.serial_port = mock_serial_port

        app._close_serial_port()

        mock_serial_port.close.assert_called_once()
        self.assertIsNone(app.serial_port)

    def test_invalid_port_handling(self):
        """Test handling of invalid serial port configurations."""
        app = self.create_kvm_app()

        invalid_ports = ["Loading serial...", "None found", "Error", None, ""]

        for invalid_port in invalid_ports:
            with self.subTest(port=invalid_port):
                app.serial_port_var = invalid_port
                app.baud_rate_var = 9600

                app._KVMQtGui__init_serial()

                self.assertIsNone(app.serial_port)
                self.assertIsNone(app.keyboard_op)
                self.assertIsNone(app.mouse_op)

    def test_invalid_baud_rate_handling(self):
        """Test handling of invalid baud rate configurations."""
        app = self.create_kvm_app()
        app.serial_port_var = "/dev/ttyUSB0"

        invalid_rates = [-1, 0, 999999, None]

        for invalid_rate in invalid_rates:
            with self.subTest(rate=invalid_rate):
                app.baud_rate_var = invalid_rate

                app._KVMQtGui__init_serial()

                self.assertIsNone(app.serial_port)
                self.assertIsNone(app.keyboard_op)
                self.assertIsNone(app.mouse_op)

    def test_populate_keyboard_layouts_success(self):
        """Test successful population of keyboard layout menu."""
        app = self.create_kvm_app()

        with patch("kvm_serial.utils.get_available_layouts", return_value=["en_GB", "en_US"]):
            app.keyboard_layout_menu = MagicMock()
            app._populate_keyboard_layouts()

            # Verify menu was cleared
            app.keyboard_layout_menu.clear.assert_called_once()

            # Verify actions were added for each layout
            self.assertEqual(app.keyboard_layout_menu.addAction.call_count, 2)

    def test_populate_keyboard_layouts_menu_not_initialized(self):
        """Test error handling when keyboard_layout_menu is not initialized."""
        app = self.create_kvm_app()
        app.keyboard_layout_menu = None

        with self.assertRaises(TypeError) as context:
            app._populate_keyboard_layouts()

        self.assertIn("keyboard_layout_menu", str(context.exception))

    def test_keyboard_layout_selection(self):
        """Test keyboard layout selection logic."""
        app = self.create_kvm_app()

        # Mock the keyboard layout menu
        mock_action_gb = MagicMock()
        mock_action_gb.text.return_value = "en_GB"
        mock_action_us = MagicMock()
        mock_action_us.text.return_value = "en_US"
        mock_menu = MagicMock()
        mock_menu.actions.return_value = [mock_action_gb, mock_action_us]
        app.keyboard_layout_menu = mock_menu

        with self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial:
            app._on_keyboard_layout_selected("en_US")

            self.assertEqual(app.keyboard_layout_var, "en_US")
            mock_init_serial.assert_called_once()
            # Verify only selected layout action is checked
            mock_action_gb.setChecked.assert_called_with(False)
            mock_action_us.setChecked.assert_called_with(True)

    def test_keyboard_layout_selection_menu_not_initialized(self):
        """Test error handling when keyboard_layout_menu is not initialized in selection."""
        app = self.create_kvm_app()
        app.keyboard_layout_menu = None

        with self.assertRaises(TypeError) as context:
            app._on_keyboard_layout_selected("en_US")

        self.assertIn("keyboard_layout_menu", str(context.exception))


class _FakeQAction:
    """Minimal QAction stand-in that stores label, checkable, and checked state."""

    def __init__(self, label, parent=None):
        self._text = label
        self._checkable = False
        self._checked = False
        self.triggered = MagicMock()
        self.triggered.connect = MagicMock()

    def text(self):
        return self._text

    def setCheckable(self, v):
        self._checkable = v

    def isChecked(self):
        return self._checked

    def setChecked(self, v):
        self._checked = v

    def isSeparator(self):
        return False


class _FakeSeparator:
    def text(self):
        return ""

    def isSeparator(self):
        return True

    def setChecked(self, v):
        pass

    def isChecked(self):
        return False


class TestKVMResolutionMenu(KVMTestBase, KVMTestMixins.VideoTestMixin):
    """Tests for the Resolution submenu and related handlers."""

    def _make_tracking_menu(self):
        """Return a mock menu that tracks added actions via addAction/addSeparator."""
        actions = []

        menu = MagicMock()
        menu.addAction.side_effect = lambda a: actions.append(a)
        menu.addSeparator.side_effect = lambda: actions.append(_FakeSeparator())
        menu.actions.side_effect = lambda: list(actions)
        menu.clear.side_effect = actions.clear
        return menu

    def _populate(self, app, resolution_var="", resolutions=None):
        """Wire a tracking menu + fake QAction onto app and populate the resolution menu."""
        app.resolution_var = resolution_var
        app.video_var = 0
        cameras = self.create_mock_cameras(1)
        cameras[0].resolutions = resolutions or []
        app.video_devices = cameras
        app.resolution_menu = self._make_tracking_menu()
        with patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction):
            app._populate_resolution_menu(0)

    def test_unsupported_resolution_falls_back_to_default(self):
        """Regression: switching from a 1080p camera with resolution_var='1920x1080'
        to a 720p-max camera must NOT pass 1920x1080 to _set_camera (QCamera would
        reject with 'Failed to configure preview format'). Instead, drop the
        unsupported resolution and let the camera use its default.
        """
        app = self.create_kvm_app()
        # Simulate state after the user picked 1920x1080 on a previous camera.
        app.resolution_var = "1920x1080"
        app.video_var = 0
        # New camera only supports 720p.
        cameras = self.create_mock_cameras(1)
        cameras[0].resolutions = [(1280, 720), (640, 480)]
        app.video_devices = cameras
        app.resolution_menu = self._make_tracking_menu()

        with (
            patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._populate_resolution_menu(0)

        # _set_camera should NOT have been invoked with the unsupported resolution.
        for call in mock_set_camera.call_args_list:
            assert (
                call.kwargs.get("width") != 1920
            ), f"_set_camera called with unsupported width=1920: {call}"
        # resolution_var must be cleared and "Use Default" re-checked.
        self.assertEqual(app.resolution_var, "")
        use_default = next(a for a in app.resolution_menu.actions() if a.text() == "Use Default")
        self.assertTrue(use_default.isChecked())

    def test_supported_resolution_carries_over_between_devices(self):
        """Inverse: when the new camera DOES support the requested resolution,
        keep it and apply it via _set_camera (e.g. switching between two 1080p
        capture cards should preserve the user's selection)."""
        app = self.create_kvm_app()
        app.resolution_var = "1920x1080"
        app.video_var = 0
        cameras = self.create_mock_cameras(1)
        cameras[0].resolutions = [(1920, 1080), (1280, 720)]
        app.video_devices = cameras
        app.resolution_menu = self._make_tracking_menu()

        with (
            patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction),
            patch.object(app, "_set_camera") as mock_set_camera,
        ):
            app._populate_resolution_menu(0)

        mock_set_camera.assert_called_with(cameras[0], width=1920, height=1080)
        self.assertEqual(app.resolution_var, "1920x1080")

    def test_populate_resolution_menu_contains_use_default(self):
        app = self.create_kvm_app()
        self._populate(app)
        labels = [a.text() for a in app.resolution_menu.actions()]
        self.assertIn("Use Default", labels)

    def test_populate_resolution_menu_has_one_separator(self):
        app = self.create_kvm_app()
        self._populate(app, resolutions=[(1280, 720)])
        separators = [a for a in app.resolution_menu.actions() if a.isSeparator()]
        self.assertEqual(len(separators), 1)

    def test_populate_resolution_menu_no_separator_when_resolutions_empty(self):
        """When a camera reports no resolutions, the menu must not contain a separator —
        only 'Use Default' is shown, with no dangling separator beneath it.
        """
        app = self.create_kvm_app()
        self._populate(app, resolutions=[])
        separators = [a for a in app.resolution_menu.actions() if a.isSeparator()]
        self.assertEqual(len(separators), 0)
        labels = [a.text() for a in app.resolution_menu.actions() if not a.isSeparator()]
        self.assertEqual(labels, ["Use Default"])

    def test_use_default_checked_when_resolution_var_empty(self):
        app = self.create_kvm_app()
        self._populate(app, resolution_var="")
        use_default = next(a for a in app.resolution_menu.actions() if a.text() == "Use Default")
        self.assertTrue(use_default.isChecked())

    def test_use_default_unchecked_when_resolution_var_set(self):
        app = self.create_kvm_app()
        self._populate(app, resolution_var="1920x1080", resolutions=[(1920, 1080)])
        use_default = next(a for a in app.resolution_menu.actions() if a.text() == "Use Default")
        self.assertFalse(use_default.isChecked())

    def test_on_resolution_selected_updates_var_and_unchecks_use_default(self):
        app = self.create_kvm_app()
        self._populate(app, resolution_var="", resolutions=[(1920, 1080)])

        with patch.object(app, "_set_camera"):
            app._on_resolution_selected(1920, 1080)

        self.assertEqual(app.resolution_var, "1920x1080")
        use_default = next(a for a in app.resolution_menu.actions() if a.text() == "Use Default")
        self.assertFalse(use_default.isChecked())

    def test_on_use_default_selected_clears_resolution_var(self):
        app = self.create_kvm_app()
        self._populate(app, resolution_var="1920x1080")

        with patch.object(app, "_set_camera"):
            app._on_use_default_selected()

        self.assertEqual(app.resolution_var, "")

    def test_on_use_default_selected_checks_use_default_action(self):
        app = self.create_kvm_app()
        self._populate(app, resolution_var="1920x1080", resolutions=[(1920, 1080)])

        with patch.object(app, "_set_camera"):
            app._on_use_default_selected()

        use_default = next(a for a in app.resolution_menu.actions() if a.text() == "Use Default")
        self.assertTrue(use_default.isChecked())

    def test_on_use_default_selected_restores_camera_dims(self):
        app = self.create_kvm_app()
        self._populate(app)
        # _populate replaced video_devices with fresh mocks; read what's now wired up.
        camera = app.video_devices[0]
        camera.default_resolution = (1280, 720)

        with patch.object(app, "_set_camera") as mock_set_camera:
            app._on_use_default_selected()

        mock_set_camera.assert_called_with(camera)

    def test_on_use_default_selected_menu_none_raises(self):
        app = self.create_kvm_app()
        app.resolution_menu = None
        with self.assertRaises(TypeError):
            app._on_use_default_selected()

    def test_on_use_default_no_camera_skips_set_camera(self):
        """With no selected camera, _on_use_default_selected should clear the var without calling _set_camera."""
        app = self.create_kvm_app()
        self._populate(app)
        app.video_devices = []
        app.video_var = 99
        with patch.object(app, "_set_camera") as mock_set_camera:
            app._on_use_default_selected()
        mock_set_camera.assert_not_called()

    def test_on_resolution_selected_menu_none_raises(self):
        app = self.create_kvm_app()
        app.resolution_menu = None
        with self.assertRaises(TypeError):
            app._on_resolution_selected(1920, 1080)

    def test_resize_window_to_resolution(self):
        app = self.create_kvm_app()
        app._camera_resolution = MagicMock(return_value=(1920, 1080))
        app.video_view = MagicMock()
        app.video_view.viewport.return_value = MagicMock(width=MagicMock(return_value=800))
        app.video_view.viewport.return_value.height.return_value = 600

        with (
            patch.object(app, "width", return_value=840),
            patch.object(app, "height", return_value=640),
            patch.object(app, "resize") as mock_resize,
        ):
            app._on_resize_window_to_resolution()

        mock_resize.assert_called_once_with(1960, 1120)  # 1920+40, 1080+40

    def test_resize_window_to_resolution_respects_scale_factor(self):
        app = self.create_kvm_app()
        app.scale_mode_var = "0.5"
        app._camera_resolution = MagicMock(return_value=(1920, 1080))
        app.video_view = MagicMock()
        app.video_view.viewport.return_value = MagicMock(width=MagicMock(return_value=800))
        app.video_view.viewport.return_value.height.return_value = 600

        with (
            patch.object(app, "width", return_value=840),
            patch.object(app, "height", return_value=640),
            patch.object(app, "resize") as mock_resize,
        ):
            app._on_resize_window_to_resolution()

        # 1920*0.5=960 + chrome 40, 1080*0.5=540 + chrome 40
        mock_resize.assert_called_once_with(1000, 580)

    def test_resize_window_to_resolution_restores_normal_from_maximized(self):
        app = self.create_kvm_app()

        with (
            patch.object(app, "isFullScreen", return_value=False),
            patch.object(app, "isMaximized", return_value=True),
            patch.object(app, "showNormal") as mock_show_normal,
            patch("kvm_serial.kvm.QTimer.singleShot") as mock_single_shot,
        ):
            app._on_resize_window_to_resolution()

        mock_show_normal.assert_called_once_with()
        mock_single_shot.assert_called_once_with(0, app._resize_window_to_scaled_video)

    def test_resize_window_to_resolution_restores_normal_from_fullscreen(self):
        app = self.create_kvm_app()

        with (
            patch.object(app, "isFullScreen", return_value=True),
            patch.object(app, "isMaximized", return_value=False),
            patch.object(app, "showNormal") as mock_show_normal,
            patch("kvm_serial.kvm.QTimer.singleShot") as mock_single_shot,
        ):
            app._on_resize_window_to_resolution()

        mock_show_normal.assert_called_once_with()
        mock_single_shot.assert_called_once_with(0, app._resize_window_to_scaled_video)


class TestKVMDeviceRefresh(
    KVMTestBase, KVMTestMixins.SerialTestMixin, KVMTestMixins.VideoTestMixin
):
    """Tests for the Refresh Devices entries in the Serial Port and Video Device menus."""

    def _make_tracking_menu(self):
        """Return a mock menu that tracks added actions via addAction/addSeparator."""
        actions = []

        menu = MagicMock()
        menu.addAction.side_effect = lambda a: actions.append(a)
        menu.addSeparator.side_effect = lambda: actions.append(_FakeSeparator())
        menu.actions.side_effect = lambda: list(actions)
        menu.clear.side_effect = actions.clear
        return menu

    def _make_cameras(self, ids):
        """Create mock cameras with the given unique_ids."""
        cameras = self.create_mock_cameras(len(ids))
        for camera, uid in zip(cameras, ids):
            camera.unique_id = uid
            camera.__str__ = MagicMock(return_value=f"Camera {uid}")
        return cameras

    # Menu structure

    def test_serial_port_menu_ends_with_refresh_action(self):
        app = self.create_kvm_app()
        app.serial_ports = self.create_mock_serial_ports()
        app.serial_port_var = app.serial_ports[0]
        app.serial_port_menu = self._make_tracking_menu()

        with patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction):
            app._populate_serial_port_menu()

        actions = app.serial_port_menu.actions()
        self.assertEqual([a.text() for a in actions[:-2]], app.serial_ports)
        self.assertTrue(actions[-2].isSeparator())
        self.assertEqual(actions[-1].text(), "Refresh Devices")
        self.assertFalse(actions[-1]._checkable)
        actions[-1].triggered.connect.assert_called_once_with(app._refresh_serial_ports)

    def test_serial_port_menu_refresh_action_present_when_no_ports(self):
        app = self.create_kvm_app()
        app.serial_ports = []
        app.serial_port_menu = self._make_tracking_menu()

        with patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction):
            app._populate_serial_port_menu()

        self.assertEqual(app.serial_port_menu.actions()[-1].text(), "Refresh Devices")

    def test_video_device_menu_ends_with_refresh_action(self):
        app = self.create_kvm_app()
        app.video_devices = self._make_cameras(["a", "b"])
        app.video_var = 1
        app.video_device_menu = self._make_tracking_menu()

        with patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction):
            app._populate_video_device_menu()

        actions = app.video_device_menu.actions()
        self.assertEqual([a.text() for a in actions[:-2]], ["Camera a", "Camera b"])
        self.assertTrue(actions[1].isChecked())
        self.assertTrue(actions[-2].isSeparator())
        self.assertEqual(actions[-1].text(), "Refresh Devices")
        self.assertFalse(actions[-1]._checkable)
        actions[-1].triggered.connect.assert_called_once_with(app._refresh_video_devices)

    def test_video_device_menu_numbers_duplicate_names(self):
        app = self.create_kvm_app()
        app.video_devices = self._make_cameras(["a", "b", "c"])
        for camera in app.video_devices[:2]:
            camera.__str__ = MagicMock(return_value="USB Video")
        app.video_var = 1
        app.video_device_menu = self._make_tracking_menu()

        with patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction):
            app._populate_video_device_menu()

        actions = app.video_device_menu.actions()
        self.assertEqual(
            [a.text() for a in actions[:3]], ["USB Video (1)", "USB Video (2)", "Camera c"]
        )

    def test_selecting_one_of_duplicate_names_checks_only_it(self):
        """Two devices named "USB Video": choosing the second checks only that entry."""
        app = self.create_kvm_app()
        app.video_devices = self._make_cameras(["a", "b"])
        for camera in app.video_devices:
            camera.__str__ = MagicMock(return_value="USB Video")
        app.video_var = 0
        app.video_device_menu = self._make_tracking_menu()

        with (
            patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction),
            self.patch_kvm_method(app, "_set_camera") as mock_set_camera,
            self.patch_kvm_method(app, "_populate_resolution_menu"),
        ):
            app._populate_video_device_menu()
            actions = app.video_device_menu.actions()
            # Click the second entry through the slot the menu connected to it.
            slot = actions[1].triggered.connect.call_args.args[0]
            slot(False)

        self.assertEqual([a.isChecked() for a in actions], [False, True, False, False])
        self.assert_video_device_selection(app, 1, "USB Video (2)")
        mock_set_camera.assert_called_once_with(app.video_devices[1])

    def test_video_device_menu_refresh_action_present_when_no_cameras(self):
        app = self.create_kvm_app()
        app.video_devices = []
        app.video_device_menu = self._make_tracking_menu()

        with patch("kvm_serial.kvm.QAction", side_effect=_FakeQAction):
            app._populate_video_device_menu()

        self.assertEqual(app.video_device_menu.actions()[-1].text(), "Refresh Devices")

    # Serial refresh

    def test_refresh_serial_keeps_active_port_open(self):
        app = self.create_kvm_app()
        app.serial_ports = ["/dev/ttyUSB0"]
        app.serial_port_var = "/dev/ttyUSB0"

        with (
            patch(
                "kvm_serial.kvm.list_serial_ports", return_value=["/dev/ttyUSB0", "/dev/ttyUSB1"]
            ),
            self.patch_kvm_method(app, "_populate_serial_port_menu") as mock_menu,
            self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial,
        ):
            app._refresh_serial_ports()

        self.assertEqual(app.serial_ports, ["/dev/ttyUSB0", "/dev/ttyUSB1"])
        self.assertEqual(app.serial_port_var, "/dev/ttyUSB0")
        mock_menu.assert_called_once()
        mock_init_serial.assert_not_called()

    def test_refresh_serial_switches_when_active_port_removed(self):
        app = self.create_kvm_app()
        app.serial_ports = ["/dev/ttyUSB0"]
        app.serial_port_var = "/dev/ttyUSB0"
        observed = []

        with (
            patch(
                "kvm_serial.kvm.list_serial_ports", return_value=["/dev/ttyACM0", "/dev/ttyACM1"]
            ),
            patch.object(
                app,
                "_populate_serial_port_menu",
                side_effect=lambda: observed.append(app.serial_port_var),
            ),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial,
        ):
            app._refresh_serial_ports()

        self.assertEqual(app.serial_port_var, "/dev/ttyACM1")
        self.assertEqual(observed, ["/dev/ttyACM1"])  # var set before menu build
        mock_init_serial.assert_called_once()

    def test_refresh_serial_picks_up_port_after_none_found(self):
        app = self.create_kvm_app()
        app.serial_ports = []
        app.serial_port_var = "None found"

        with (
            patch("kvm_serial.kvm.list_serial_ports", return_value=["/dev/ttyUSB0"]),
            self.patch_kvm_method(app, "_populate_serial_port_menu"),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial,
        ):
            app._refresh_serial_ports()

        self.assertEqual(app.serial_port_var, "/dev/ttyUSB0")
        mock_init_serial.assert_called_once()

    def test_refresh_serial_all_ports_removed(self):
        app = self.create_kvm_app()
        app.serial_ports = ["/dev/ttyUSB0"]
        app.serial_port_var = "/dev/ttyUSB0"

        with (
            patch("kvm_serial.kvm.list_serial_ports", return_value=[]),
            self.patch_kvm_method(app, "_populate_serial_port_menu"),
            self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial,
            patch("kvm_serial.kvm.QMessageBox.warning") as mock_warning,
        ):
            app._refresh_serial_ports()

        self.assertEqual(app.serial_ports, [])
        self.assertEqual(app.serial_port_var, "None found")
        # __init_serial closes the stale port and skips reopening for "None found"
        mock_init_serial.assert_called_once()
        mock_warning.assert_not_called()

    def test_refresh_serial_exception_keeps_state(self):
        app = self.create_kvm_app()
        app.serial_ports = ["/dev/ttyUSB0"]
        app.serial_port_var = "/dev/ttyUSB0"

        with (
            patch("kvm_serial.kvm.list_serial_ports", side_effect=Exception("boom")),
            self.patch_kvm_method(app, "_populate_serial_port_menu") as mock_menu,
            self.patch_kvm_method(app, "_KVMQtGui__init_serial") as mock_init_serial,
            patch("kvm_serial.kvm.QMessageBox.critical") as mock_critical,
        ):
            app._refresh_serial_ports()

        mock_critical.assert_called_once()
        self.assertEqual(app.serial_ports, ["/dev/ttyUSB0"])
        self.assertEqual(app.serial_port_var, "/dev/ttyUSB0")
        mock_menu.assert_not_called()
        mock_init_serial.assert_not_called()

    # Video refresh

    def test_refresh_video_keeps_active_camera_and_tracks_new_index(self):
        app = self.create_kvm_app()
        app.video_devices = self._make_cameras(["a", "b"])
        app.video_var = 1  # streaming "b"
        refreshed = self._make_cameras(["c", "a", "b"])  # "b" moved to index 2

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=refreshed),
            self.patch_kvm_method(app, "_populate_video_device_menu") as mock_menu,
            self.patch_kvm_method(app, "_populate_resolution_menu") as mock_res_menu,
            self.patch_kvm_method(app, "_set_camera") as mock_set_camera,
        ):
            app._refresh_video_devices()

        self.assertEqual(app.video_devices, refreshed)
        self.assertEqual(app.video_var, 2)
        self.assertEqual(app.video_device_var, "Camera b")
        mock_menu.assert_called_once()
        mock_res_menu.assert_not_called()
        mock_set_camera.assert_not_called()

    def test_refresh_video_switches_when_active_camera_removed(self):
        app = self.create_kvm_app()
        app.video_devices = self._make_cameras(["a", "b"])
        app.video_var = 1
        app.resolution_var = ""
        refreshed = self._make_cameras(["a", "c"])
        observed = []

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=refreshed),
            patch.object(
                app,
                "_populate_video_device_menu",
                side_effect=lambda: observed.append(app.video_var),
            ),
            self.patch_kvm_method(app, "_populate_resolution_menu") as mock_res_menu,
            self.patch_kvm_method(app, "_set_camera") as mock_set_camera,
        ):
            app._refresh_video_devices()

        self.assertEqual(app.video_var, 0)
        self.assertEqual(observed, [0])  # var set before menu build
        self.assertEqual(app.video_device_var, "Camera a")
        mock_res_menu.assert_called_once_with(0)
        mock_set_camera.assert_called_once_with(refreshed[0])

    def test_refresh_video_switch_with_supported_resolution_opens_once(self):
        """_populate_resolution_menu opens the camera itself when resolution_var is
        supported, so the refresh must not open it a second time."""
        app = self.create_kvm_app()
        app.video_devices = []
        app.video_var = -1
        app.video_device_var = "None found"
        app.resolution_var = "1280x720"
        refreshed = self._make_cameras(["a"])

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=refreshed),
            self.patch_kvm_method(app, "_populate_video_device_menu"),
            self.patch_kvm_method(app, "_populate_resolution_menu") as mock_res_menu,
            self.patch_kvm_method(app, "_set_camera") as mock_set_camera,
        ):
            app._refresh_video_devices()

        self.assertEqual(app.video_var, 0)
        self.assertEqual(app.video_device_var, "Camera a")
        mock_res_menu.assert_called_once_with(0)
        mock_set_camera.assert_not_called()

    def test_refresh_video_all_cameras_removed_stops_camera(self):
        app = self.create_kvm_app()
        app.video_devices = self._make_cameras(["a"])
        app.video_var = 0
        mock_qcamera = MagicMock()
        app.qcamera = mock_qcamera

        with (
            patch("kvm_serial.kvm.enumerate_cameras", return_value=[]),
            self.patch_kvm_method(app, "_populate_video_device_menu") as mock_menu,
            self.patch_kvm_method(app, "_populate_resolution_menu") as mock_res_menu,
            patch("kvm_serial.kvm.QMessageBox.warning") as mock_warning,
        ):
            app._refresh_video_devices()

        mock_qcamera.stop.assert_called_once()
        mock_qcamera.unload.assert_called_once()
        self.assertIsNone(app.qcamera)
        self.assertEqual(app.video_devices, [])
        self.assertEqual(app.video_var, -1)
        self.assertEqual(app.video_device_var, "None found")
        mock_menu.assert_called_once()
        mock_res_menu.assert_called_once_with(-1)
        mock_warning.assert_not_called()

    def test_refresh_video_exception_keeps_state(self):
        app = self.create_kvm_app()
        cameras = self._make_cameras(["a"])
        app.video_devices = cameras
        app.video_var = 0

        with (
            patch("kvm_serial.kvm.enumerate_cameras", side_effect=Exception("boom")),
            self.patch_kvm_method(app, "_populate_video_device_menu") as mock_menu,
            self.patch_kvm_method(app, "_set_camera") as mock_set_camera,
            patch("kvm_serial.kvm.QMessageBox.critical") as mock_critical,
        ):
            app._refresh_video_devices()

        mock_critical.assert_called_once()
        self.assertEqual(app.video_devices, cameras)
        self.assertEqual(app.video_var, 0)
        mock_menu.assert_not_called()
        mock_set_camera.assert_not_called()

    def test_stop_camera_tolerates_errors(self):
        app = self.create_kvm_app()
        mock_qcamera = MagicMock()
        mock_qcamera.stop.side_effect = RuntimeError("already gone")
        app.qcamera = mock_qcamera

        app._stop_camera()

        self.assertIsNone(app.qcamera)

    def test_stop_camera_noop_without_camera(self):
        app = self.create_kvm_app()
        app.qcamera = None
        app._stop_camera()
        self.assertIsNone(app.qcamera)


if __name__ == "__main__":
    unittest.main(verbosity=2)
