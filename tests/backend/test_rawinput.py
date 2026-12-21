from unittest.mock import MagicMock, patch

import pytest

from kvm_serial.backend.implementations.mouseop import MouseOp
from kvm_serial.backend.rawinput import (
    MOUSE_MOVE_ABSOLUTE,
    MOUSE_VIRTUAL_DESKTOP,
    RI_MOUSE_WHEEL,
    RawMouseReader,
    RawMouseTranslator,
)

RELATIVE, ABSOLUTE = 1, 2  # device handles
LEFT_DOWN, LEFT_UP = 0x0001, 0x0002


@pytest.fixture
def translator(_datacomm_manager):
    op = MouseOp(MagicMock())
    return RawMouseTranslator(op, screen=(1920, 1080), virtual_screen=(3840, 1080))


def move(translator, x, y, device=RELATIVE, flags=0):
    translator.handle(device, flags, x, y, 0, 0)


class TestRawMouseTranslator:
    def test_relative_device_motion_sent_as_is(self, translator, _datacomm_manager):
        """A relative device's counts are sent unchanged: Windows hasn't
        accelerated them, so only the target does."""
        for _ in range(10):
            move(translator, 5, 3)

        assert _datacomm_manager.comm.send_mouse_relative.call_args_list == [((0, 5, 3, 0),)] * 10

    def test_absolute_device_sends_change_in_position(self, translator):
        """
        An absolute device reports where its pointer is (0..65535 across the
        screen), so the first report sets the start and later ones send the
        change in pixels.
        """
        translator.op = MagicMock()
        for x in (0, 32768, 65535, 32768):
            move(translator, x, 32768, device=ABSOLUTE, flags=MOUSE_MOVE_ABSOLUTE)

        assert translator.op.on_move_relative.call_args_list == [
            ((960, 0),),
            ((960, 0),),
            ((-960, 0),),
        ]

    def test_absolute_position_tracked_per_device(self, translator):
        """Relative motion from another mouse doesn't disturb an absolute
        device's last position."""
        translator.op = MagicMock()
        move(translator, 32768, 32768, device=ABSOLUTE, flags=MOUSE_MOVE_ABSOLUTE)
        move(translator, 50, 0)
        move(translator, 32768 + 341, 32768, device=ABSOLUTE, flags=MOUSE_MOVE_ABSOLUTE)

        assert translator.op.on_move_relative.call_args_list == [((50, 0),), ((10, 0),)]

    def test_absolute_virtual_desktop_scales_to_virtual_screen(self, translator):
        translator.op = MagicMock()
        flags = MOUSE_MOVE_ABSOLUTE | MOUSE_VIRTUAL_DESKTOP
        move(translator, 0, 0, device=ABSOLUTE, flags=flags)
        move(translator, 65535, 65535, device=ABSOLUTE, flags=flags)

        translator.op.on_move_relative.assert_called_once_with(3840, 1080)

    def test_drag_keeps_button_held(self, translator, _datacomm_manager):
        translator.handle(RELATIVE, 0, 0, 0, LEFT_DOWN, 0)
        move(translator, 10, 0)
        translator.handle(RELATIVE, 0, 0, 0, LEFT_UP, 0)

        assert _datacomm_manager.comm.send_mouse_relative.call_args_list == [
            ((0x01, 0, 0, 0),),
            ((0x01, 10, 0, 0),),
            ((0x00, 0, 0, 0),),
        ]

    def test_motion_sent_before_buttons_in_same_report(self, translator):
        translator.op = MagicMock()
        translator.handle(RELATIVE, 0, 4, 0, LEFT_DOWN, 0)

        assert [c[0] for c in translator.op.method_calls] == ["on_move_relative", "on_click"]

    def test_logs_each_device_once_with_its_kind(self, translator, caplog):
        translator.op = MagicMock()
        with caplog.at_level("DEBUG"):
            move(translator, 1, 0)
            move(translator, 2, 0)
            move(translator, 0, 0, device=ABSOLUTE, flags=MOUSE_MOVE_ABSOLUTE)

        assert [r.getMessage() for r in caplog.records] == [
            f"Mouse input from relative device {RELATIVE}",
            f"Mouse input from absolute device {ABSOLUTE}",
        ]

    def test_wheel_sends_whole_notches(self, translator, _datacomm_manager):
        """usButtonData is signed, 120 per notch; smaller steps add up."""
        for data in (120, 0xFF88, 60, 60):  # +1 notch, -1 notch, two half notches
            translator.handle(RELATIVE, 0, 0, 0, RI_MOUSE_WHEEL, data)

        assert _datacomm_manager.comm.send_mouse_relative.call_args_list == [
            ((0, 0, 0, 1),),
            ((0, 0, 0, -1),),
            ((0, 0, 0, 1),),
        ]


class TestRawMouseReader:
    def test_refused_outside_windows(self):
        with patch("sys.platform", "darwin"):
            with pytest.raises(RuntimeError):
                RawMouseReader(MagicMock())

    def test_failure_calls_on_error(self):
        """If reading or sending fails, on_error lets the caller unblock the
        local mouse."""
        on_error = MagicMock()
        with patch("sys.platform", "win32"):
            reader = RawMouseReader(MagicMock(), on_error=on_error)

        failure = OSError("write timeout")
        with patch.object(reader, "_run", side_effect=failure):
            reader.run()

        on_error.assert_called_once_with()
        assert reader.error is failure
        assert reader._ready.is_set()

    def test_start_raises_if_reader_fails_to_start(self):
        """start() raises when the reader never starts receiving input, so the
        caller doesn't block the local mouse with nothing reading it."""
        with patch("sys.platform", "win32"):
            reader = RawMouseReader(MagicMock())

        with patch.object(reader, "_run", side_effect=OSError("registration failed")):
            with pytest.raises(RuntimeError, match="registration failed"):
                reader.start()

        assert not reader.is_alive()

    def test_stop_after_thread_ends_posts_nothing(self):
        """
        Once the thread has ended, stop() doesn't post WM_QUIT to its old
        thread id, which Windows may have given to another thread. control
        stops every listener twice on exit, through the manager's stop() and
        then its reset().
        """
        with patch("sys.platform", "win32"):
            reader = RawMouseReader(MagicMock())

        def run_then_quit():
            reader._thread_id = 42  # as the message loop sets it

        with patch.object(reader, "_run", side_effect=run_then_quit):
            reader.run()

        with patch("ctypes.WinDLL", create=True) as windll:
            reader.stop()

        assert reader._thread_id is None
        windll.assert_not_called()

    def test_stop_without_start_does_nothing(self):
        with patch("sys.platform", "win32"):
            reader = RawMouseReader(MagicMock())

        reader.stop()  # no thread id to post WM_QUIT to, and nothing to join

        assert reader._thread_id is None
        assert not reader.is_alive()


@pytest.mark.windows
class TestRawMouseReaderOnWindows:
    """The reader against real Raw Input."""

    def test_injected_motion_reaches_op(self):
        """
        A mouse move injected with SendInput arrives as Raw Input and is sent
        as relative motion. It moves the local cursor by a few pixels.
        """
        import ctypes
        import threading
        from ctypes import wintypes as wt

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-mouseinput
        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wt.LONG),
                ("dy", wt.LONG),
                ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD),
                ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_void_p),
            ]

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-input
        # MOUSEINPUT is the largest member of the union, so it alone sets the size.
        class INPUT(ctypes.Structure):
            _fields_ = [("type", wt.DWORD), ("mi", MOUSEINPUT)]

        INPUT_MOUSE, MOUSEEVENTF_MOVE = 0, 0x0001
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        user32.SendInput.restype = wt.UINT

        moved = threading.Event()
        op = MagicMock()
        op.on_move_relative.side_effect = lambda dx, dy: moved.set()
        reader = RawMouseReader(op)
        reader.start()
        try:
            event = INPUT(INPUT_MOUSE, MOUSEINPUT(5, 0, 0, MOUSEEVENTF_MOVE, 0, None))
            sent = user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))
            assert sent == 1, ctypes.WinError(ctypes.get_last_error())
            assert moved.wait(timeout=2.0)
        finally:
            reader.stop()

        assert reader.error is None
        assert not reader.is_alive()
        assert ((5, 0),) in op.on_move_relative.call_args_list


class TestRawMouseReaderStartTimeout:
    def test_thread_set_up_after_timeout_does_not_read(self):
        """
        If setup takes longer than start() waits, start() raises, and the
        thread then stops instead of reading input nobody will stop.
        """
        import time

        with patch("sys.platform", "win32"):
            reader = RawMouseReader(MagicMock())
        reader.START_TIMEOUT = 0.05
        published = []

        def slow_setup():
            # Finish setting up only once start() has given up, while it waits
            # for the thread to end.
            while not reader._cancelled:
                time.sleep(0.001)
            published.append(reader._publish_thread_id(42))

        with patch.object(reader, "_run", side_effect=slow_setup):
            with pytest.raises(RuntimeError, match="timed out"):
                reader.start()

        assert published == [False]
        assert reader._thread_id is None
        assert not reader.is_alive()

    def test_thread_id_published_before_timeout(self):
        with patch("sys.platform", "win32"):
            reader = RawMouseReader(MagicMock())

        assert reader._publish_thread_id(42) is True
        assert reader._thread_id == 42


@pytest.mark.windows
class TestRawMouseReaderStartTimeoutOnWindows:
    def test_slow_setup_unregisters_after_timeout(self):
        """With real Raw Input: setup slower than start() waits ends with the
        thread stopping by itself, rather than reading."""
        import time

        reader = RawMouseReader(MagicMock())
        reader.START_TIMEOUT = 0.1
        real_init = RawMouseTranslator.__init__

        def slow_init(self, *args, **kwargs):
            time.sleep(0.5)  # longer than start() waits
            real_init(self, *args, **kwargs)

        with patch.object(RawMouseTranslator, "__init__", slow_init):
            with pytest.raises(RuntimeError, match="timed out"):
                reader.start()
            reader.join(timeout=2.0)

        assert not reader.is_alive()
        assert reader.error is None
        assert reader._thread_id is None
