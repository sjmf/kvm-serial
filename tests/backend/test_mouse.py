import pytest
from unittest.mock import patch, MagicMock, PropertyMock
from collections import namedtuple
from tests._utilities import MockSerial, mock_serial


@pytest.fixture
def sys_modules_patch():
    # Define a simple Monitor namedtuple for mocking get_monitors
    Monitor = namedtuple("Monitor", ["x", "y", "width", "height", "is_primary"])
    primary_monitor = Monitor(x=0, y=0, width=1920, height=1080, is_primary=True)

    # Mock modules which include Pynput imports before importing
    # These DO NOT WORK headless, i.e. in Github Actions runner
    return {
        "serial": MagicMock(),
        "screeninfo": MagicMock(),
        "screeninfo.getmonitors": MagicMock(return_value=[primary_monitor]),
        "pynput": MagicMock(),
        "pynput.mouse": MagicMock(),
        "pynput.mouse.Button": MagicMock(),
        "pynput.mouse.Listener": MagicMock(),
    }


# Some modules must be patched before importing (see test_control.py)
@patch("serial.Serial", MockSerial)
class TestMouse:

    def test_mouse_listener(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """MouseListener constructs a MouseOp that fetches the shared
        comm from the active DataCommManager."""

        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = MouseListener(mock_serial)
            assert listener.op.hid_serial_out is _datacomm_manager.comm

    def test_thread_calls(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """
        Test that MouseListener.run(), start(), and stop() call correct Listener thread methods.
        Mocks:
            - pynput.mouse.Listener: To track start, join, and stop calls
        Asserts:
            - thread.start(), thread.join(), and thread.stop() are called as expected
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend import mouse as mouse_mod
            from kvm_serial.backend.mouse import MouseListener

            mock_thread = MagicMock()
            listener = MouseListener(mock_serial)
            listener.thread = mock_thread

            listener.run()
            mock_thread.start.assert_called_once()
            mock_thread.join.assert_called_once()
            mock_thread.reset_mock()

            listener.start()
            mock_thread.start.assert_called_once()
            mock_thread.join.assert_not_called()
            mock_thread.reset_mock()

            listener.stop()
            mock_thread.stop.assert_called_once()
            mock_thread.join.assert_called_once()
            mock_thread.reset_mock()

    def test_on_move(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """
        Test MouseListener.on_move forwards positional events to
        send_mouse_absolute with the listener's screen dimensions and returns
        True. Wire-level scaling and negative-coordinate wrapping live in
        CH9329Comm — verified in tests/utils/test_ch9329.py.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            mock_comm = _datacomm_manager.comm
            listener = MouseListener(mock_serial, relative=False)
            listener._width = 1920
            listener._height = 1080

            result = listener.on_move(960, 540)
            mock_comm.send_mouse_absolute.assert_called_once_with(0, 960, 540, 1920, 1080)
            assert result is True

    def test_on_click(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """
        Test MouseListener.on_click forwards press/release events to
        send_mouse_relative with the right button mask and zero motion.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener
            from kvm_serial.backend.implementations.mouseop import MouseButton

            mock_comm = _datacomm_manager.comm
            listener = MouseListener(mock_serial)
            listener._width = 1920
            listener._height = 1080

            left_button = MagicMock()
            right_button = MagicMock()
            listener.pynput_button_mapping = {  # type: ignore
                left_button: MouseButton.LEFT,
                right_button: MouseButton.RIGHT,
            }

            # (button, down, expected_button_byte)
            cases = [
                (left_button, True, 0x01),
                (left_button, False, 0x00),
                (right_button, True, 0x02),
                (right_button, False, 0x00),
            ]
            for button, down, expected_byte in cases:
                result = listener.on_click(100, 200, button, down)
                mock_comm.send_mouse_relative.assert_called_once_with(expected_byte, 0, 0, 0)
                assert result is True
                mock_comm.send_mouse_relative.reset_mock()

    def test_drag_preserves_held_button(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """
        Regression: a drag is mouse-down → on_move(s) while held → mouse-up.
        Previously on_move always sent buttons=0, so the very first move event
        during a drag released the held button on the target. on_click must
        update MouseOp._buttons and on_move must pass it through.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener
            from kvm_serial.backend.implementations.mouseop import MouseButton

            mock_comm = _datacomm_manager.comm
            listener = MouseListener(mock_serial, relative=False)
            listener._width = 1920
            listener._height = 1080

            left_button = MagicMock()
            listener.pynput_button_mapping = {left_button: MouseButton.LEFT}  # type: ignore

            # Press LEFT.
            listener.on_click(100, 200, left_button, True)
            mock_comm.send_mouse_relative.assert_called_once_with(0x01, 0, 0, 0)
            mock_comm.reset_mock()

            # Move while held: button must still be set in the abs frame.
            listener.on_move(150, 250)
            mock_comm.send_mouse_absolute.assert_called_once_with(0x01, 150, 250, 1920, 1080)
            mock_comm.reset_mock()

            # Another move while held.
            listener.on_move(200, 300)
            mock_comm.send_mouse_absolute.assert_called_once_with(0x01, 200, 300, 1920, 1080)
            mock_comm.reset_mock()

            # Release LEFT: button bit clears.
            listener.on_click(200, 300, left_button, False)
            mock_comm.send_mouse_relative.assert_called_once_with(0x00, 0, 0, 0)
            mock_comm.reset_mock()

            # Subsequent move with no buttons held: buttons=0.
            listener.on_move(250, 350)
            mock_comm.send_mouse_absolute.assert_called_once_with(0x00, 250, 350, 1920, 1080)

    def test_multi_button_held_independently(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """
        Holding LEFT and pressing RIGHT (e.g. while LEFT is still down)
        produces a combined bitmask 0x03; releasing one clears only that bit.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener
            from kvm_serial.backend.implementations.mouseop import MouseButton

            mock_comm = _datacomm_manager.comm
            listener = MouseListener(mock_serial)
            listener._width = 1920
            listener._height = 1080
            left = MagicMock()
            right = MagicMock()
            listener.pynput_button_mapping = {  # type: ignore
                left: MouseButton.LEFT,
                right: MouseButton.RIGHT,
            }

            listener.on_click(0, 0, left, True)  # 0x01
            mock_comm.send_mouse_relative.assert_called_with(0x01, 0, 0, 0)

            listener.on_click(0, 0, right, True)  # 0x01 | 0x02 = 0x03
            mock_comm.send_mouse_relative.assert_called_with(0x03, 0, 0, 0)

            listener.on_click(0, 0, left, False)  # 0x03 & ~0x01 = 0x02
            mock_comm.send_mouse_relative.assert_called_with(0x02, 0, 0, 0)

            listener.on_click(0, 0, right, False)  # 0x02 & ~0x02 = 0x00
            mock_comm.send_mouse_relative.assert_called_with(0x00, 0, 0, 0)

    def test_on_scroll(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """
        Test MouseListener.on_scroll forwards vertical scroll deltas as the
        wheel argument to send_mouse_relative; horizontal dx is dropped
        (CH9329's relative-mouse frame has no horizontal wheel axis).
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            mock_comm = _datacomm_manager.comm
            listener = MouseListener(mock_serial)
            listener._width = 1920
            listener._height = 1080

            # (dx, dy, expected_wheel) — dx is intentionally discarded.
            cases = [
                (0, 1, 1),
                (0, -1, -1),
                (1, 0, 0),
                (-1, 0, 0),
            ]
            for dx, dy, expected_wheel in cases:
                result = listener.on_scroll(100, 200, dx, dy)
                mock_comm.send_mouse_relative.assert_called_once_with(0, 0, 0, expected_wheel)
                assert result is True
                mock_comm.send_mouse_relative.reset_mock()


def _stuck_cursor_listener(MouseListener, mock_serial, relative, cursor=(960, 540)):
    """
    Build a listener whose local cursor never moves, as on Windows when the
    low-level hook suppresses every event. pynput then reports each
    event at the stuck cursor position plus that event's motion.
    Relative mode reads Raw Input, which only exists on Windows.
    """
    with patch("sys.platform", "win32"):
        listener = MouseListener(mock_serial, relative=relative)
    listener._x, listener._y = 0, 0
    listener._width, listener._height = 1920, 1080
    listener._cursor = MagicMock()
    listener._cursor.position = cursor
    return listener


class TestMouseSuppressed:
    """Headless mouse capture with the local cursor held still."""

    # Ten events moving right and down by (5, 3) each.
    MOTION = [(5, 3)] * 10

    def test_absolute_reports_jitter_when_cursor_held(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """
        Documents the bug: absolute reports built from a suppressed hook's
        coordinates never get further than one event from the stuck cursor,
        however far the mouse moves.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            mock_comm = _datacomm_manager.comm
            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=False)

            for dx, dy in self.MOTION:
                listener.on_move(960 + dx, 540 + dy)

            positions = {c.args[1:3] for c in mock_comm.send_mouse_absolute.call_args_list}
            assert positions == {(965, 543)}

    def test_relative_hook_only_swallows_events(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """In relative mode Raw Input sends everything; the hook sends nothing."""
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            mock_comm = _datacomm_manager.comm
            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            left = MagicMock()

            listener.on_move(965, 543)
            listener.on_click(965, 543, left, True)
            listener.on_scroll(965, 543, 0, 1)

            assert mock_comm.method_calls == []

    def test_relative_mode_runs_raw_input_reader(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """
        The Raw Input reader starts before the hook and stops after it. If the
        reader fails it stops the hook, so the local mouse isn't left blocked.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend import rawinput
            from kvm_serial.backend.mouse import MouseListener

            with patch.object(rawinput, "RawMouseReader") as reader_cls:
                listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            reader_cls.assert_called_once_with(listener.op, on_error=listener.thread.stop)

            calls = MagicMock()
            listener._raw = calls.raw
            listener._raw.error = None
            listener.thread = calls.hook
            listener.start()
            listener.stop()
            lifecycle = ("start", "stop", "join")
            assert [c[0] for c in calls.method_calls if c[0].endswith(lifecycle)] == [
                "raw.start",
                "hook.start",
                "hook.stop",
                "hook.join",
                "raw.stop",
            ]

    def test_hook_not_started_if_raw_input_fails(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """
        If the Raw Input reader can't start, start() raises before the hook
        starts, so the local mouse isn't blocked with nothing reading it. stop()
        then doesn't try to join the hook that never started.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            listener._raw = MagicMock()
            listener._raw.start.side_effect = RuntimeError("no Raw Input")
            listener.thread = MagicMock(ident=None)

            with pytest.raises(RuntimeError):
                listener.start()
            listener.stop()

            listener.thread.start.assert_not_called()
            listener.thread.join.assert_not_called()
            listener._raw.stop.assert_called_once_with()

    def test_hook_stopped_if_reader_died_before_it_ran(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """
        If the reader fails before the hook's thread is running, its on_error
        stop() is ignored by pynput. start() waits for the hook to run, then
        stops it and raises, so the local mouse isn't left blocked.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            listener._raw = MagicMock()
            listener._raw.is_alive.return_value = False
            listener._raw.error = OSError("write failed")
            listener.thread = MagicMock()
            listener.thread.is_alive.return_value = True
            # The hook's thread has started but isn't running on the first check.
            running = PropertyMock(side_effect=[False, True])
            type(listener.thread).running = running

            with pytest.raises(RuntimeError, match="write failed"):
                listener.start()

            assert running.call_count == 2
            listener.thread.stop.assert_called_once_with()

    def test_run_starts_reader_before_hook(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """run() goes through start(), so relative mode doesn't block the local
        mouse without the Raw Input reader."""
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            calls = MagicMock()
            listener._raw = calls.raw
            listener._raw.error = None
            listener.thread = calls.hook

            listener.run()

            lifecycle = ("start", "join")
            assert [c[0] for c in calls.method_calls if c[0].endswith(lifecycle)] == [
                "raw.start",
                "hook.start",
                "hook.join",
            ]

    def test_hook_kept_while_reader_runs(self, mock_serial, sys_modules_patch, _datacomm_manager):
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            listener._raw = MagicMock(error=None)
            listener._raw.is_alive.return_value = True
            listener.thread = MagicMock()

            listener.start()

            listener.thread.stop.assert_not_called()

    def test_hook_stopped_if_reader_failing_but_still_alive(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """
        The reader calls on_error before its thread ends. If that happened
        before the hook was running, the reader can still be alive when
        start() checks it, so start() goes by its error.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = _stuck_cursor_listener(MouseListener, mock_serial, relative=True)
            listener._raw = MagicMock(error=OSError("write failed"))
            listener._raw.is_alive.return_value = True
            listener.thread = MagicMock()

            with pytest.raises(RuntimeError, match="write failed"):
                listener.start()

            listener.thread.stop.assert_called_once_with()

    @pytest.mark.windows
    def test_relative_mode_starts_and_stops_raw_input(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """On Windows, relative mode really registers for Raw Input when it
        starts, and stop() ends the reader's thread."""
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            listener = MouseListener(mock_serial, relative=True)
            listener.start()
            try:
                assert listener._raw.error is None
                assert listener._raw._thread_id is not None
                assert listener._raw.is_alive()
                listener.thread.start.assert_called_once_with()
            finally:
                listener.stop()

            assert not listener._raw.is_alive()
            assert listener._raw.error is None

    def test_default_mode_by_platform(self, mock_serial, sys_modules_patch, _datacomm_manager):
        """Relative mode is the default only when blocking on Windows."""
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            # (platform, block, expected relative)
            cases = [
                ("win32", True, True),
                ("win32", False, False),
                ("darwin", True, False),
                ("linux", True, False),
            ]
            for platform, block, expected in cases:
                with patch("sys.platform", platform):
                    listener = MouseListener(mock_serial, block=block)
                assert listener.relative is expected, (platform, block)

    def test_start_centres_cursor_in_relative_mode(
        self, mock_serial, sys_modules_patch, _datacomm_manager
    ):
        """Relative mode parks the cursor at the screen centre on start;
        absolute mode leaves it where it is."""
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend.mouse import MouseListener

            for relative, expected in [(True, (960, 540)), (False, (5, 5))]:
                listener = _stuck_cursor_listener(
                    MouseListener, mock_serial, relative=relative, cursor=(5, 5)
                )
                listener.thread = MagicMock()
                listener._raw = MagicMock(error=None) if relative else None
                listener.start()
                assert listener._cursor.position == expected, relative


class TestMouseOpRelative:
    def test_on_move_relative_splits_large_motion(self, _datacomm_manager):
        """Relative reports carry signed 8-bit deltas, so big moves are split."""
        from kvm_serial.backend.implementations.mouseop import MouseOp

        mock_comm = _datacomm_manager.comm
        op = MouseOp(MagicMock())

        assert op.on_move_relative(300, -10) is True

        assert mock_comm.send_mouse_relative.call_args_list == [
            ((0, 127, -10, 0),),
            ((0, 127, 0, 0),),
            ((0, 46, 0, 0),),
        ]

    def test_on_move_relative_sends_nothing_without_motion(self, _datacomm_manager):
        from kvm_serial.backend.implementations.mouseop import MouseOp

        mock_comm = _datacomm_manager.comm
        op = MouseOp(MagicMock())

        assert op.on_move_relative(0, 0) is True

        mock_comm.send_mouse_relative.assert_not_called()


# ---
# Test for mouse_main
@patch("serial.Serial", MockSerial)
class TestMouseMain:
    @pytest.fixture
    def mock_args(self):
        args = MagicMock()
        args.port = "/dev/ttyUSB0"
        args.baud = 115200
        args.block = True
        args.verbose = False
        return args

    @patch("argparse.ArgumentParser.parse_args")
    def test_mouse_main_basic(self, mock_parse_args, mock_args, mock_serial, sys_modules_patch):
        """
        Test mouse_main: mocks Serial and MouseListener, simulates thread loop and KeyboardInterrupt.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend import mouse as mouse_mod

            with (
                patch.object(mouse_mod, "Serial") as mock_serial_cls,
                patch.object(mouse_mod, "MouseListener") as mock_listener_cls,
            ):
                mock_listener_instance = MagicMock()
                mock_thread = MagicMock()
                # Simulate thread.is_alive() True once, then False
                mock_thread.is_alive.side_effect = [True, False]
                mock_listener_instance.thread = mock_thread
                mock_listener_cls.return_value = mock_listener_instance

                mock_parse_args.return_value = mock_args

                serial_instance = mock_serial_cls.return_value

                # MouseOp needs the manager's comm, so the manager must exist
                # before the listener is built.
                from kvm_serial.backend.manager import DataCommManager
                from kvm_serial.utils.ch9329 import CH9329Comm

                managers = []
                mock_listener_cls.side_effect = lambda *a, **k: (
                    managers.append(DataCommManager.get()) or mock_listener_instance
                )

                mouse_mod.mouse_main()

                assert isinstance(managers[0].comm, CH9329Comm)
                assert managers[0].serial_port is serial_instance
                # ...and it is reset afterwards.
                assert DataCommManager._instance is None

                # Check Serial and MouseListener were called with correct args
                mock_serial_cls.assert_called_once_with("/dev/ttyUSB0", 115200)
                mock_listener_cls.assert_called_once_with(serial_instance, block=True)
                # MouseListener.start() should be called
                mock_listener_instance.start.assert_called_once()
                # MouseListener.thread.join should be called at least once
                assert mock_thread.join.call_count >= 1

    @patch("argparse.ArgumentParser.parse_args")
    def test_mouse_main_keyboardinterrupt_on_start(
        self, mock_parse_args, mock_args, sys_modules_patch
    ):
        """
        Test mouse_main: MouseListener.start raises KeyboardInterrupt, should exit gracefully.
        """
        with patch.dict("sys.modules", sys_modules_patch):
            from kvm_serial.backend import mouse as mouse_mod

            with (
                patch.object(mouse_mod, "Serial") as mock_serial_cls,
                patch.object(mouse_mod, "MouseListener") as mock_mouse_listener_cls,
            ):
                mock_parse_args.return_value = mock_args

                # Prepare mock Serial and MouseListener
                mock_serial = MagicMock()
                mock_serial_cls.return_value = mock_serial
                mock_listener = MagicMock()
                # Patch start to raise KeyboardInterrupt
                mock_listener.start.side_effect = KeyboardInterrupt
                mock_mouse_listener_cls.return_value = mock_listener

                # Should not raise, should handle KeyboardInterrupt
                mouse_mod.mouse_main()

                # Serial and MouseListener should be called as before
                mock_serial_cls.assert_called_once_with("/dev/ttyUSB0", 115200)
                mock_mouse_listener_cls.assert_called_once_with(mock_serial, block=True)
                mock_listener.start.assert_called_once()
                mock_listener.stop.assert_called_once()
                # No join calls expected since start raises
                assert mock_listener.thread.join.call_count == 0
