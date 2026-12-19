import pytest
from unittest.mock import patch, MagicMock
import signal
import sys

# Pynput does not work headless (e.g. in Github Actions runner); stub it before import.
SYS_MODULES_PATCH = {
    "pynput.mouse": MagicMock(),
    "pynput.keyboard": MagicMock(),
    "pynput.mouse.Button": MagicMock(),
    "pynput.mouse.Listener": MagicMock(),
    "pynput.keyboard.Key": MagicMock(),
    "pynput.keyboard.KeyCode": MagicMock(),
    "pynput.keyboard.Listener": MagicMock(),
}

# Not kvm_serial.backend.keyboard: conftest.py imports it before collection
# so it stays in sys.modules, and removing it here would break later tests.
TESTED_MODULES = [
    "kvm_serial.control",
    "kvm_serial.backend.mouse",
]


def _forget_modules():
    """Remove the tested modules from sys.modules and detach them from their
    parent packages. See docs/TESTING.md, Module Cleanup.

    tests/backend/test_mouse.py imports kvm_serial.backend.mouse inside
    patch.dict, which drops it from sys.modules on exit but leaves the
    `mouse` attribute on kvm_serial.backend. Then `from kvm_serial.backend
    import mouse` returns that stale module, while start_threads() imports
    a fresh one, so patches never reach the code under test.

    conftest.py avoids this for keyboard by importing it before collection.
    That doesn't work for mouse: it imports pynput at module level, which
    fails on a headless runner before any mocks exist, and mocking pynput
    session-wide would bypass the backend tests' per-test mocks."""
    for module in TESTED_MODULES:
        if module in sys.modules:
            del sys.modules[module]
        parent_name, _, child = module.rpartition(".")
        parent = sys.modules.get(parent_name)
        if parent is not None and child in vars(parent):
            delattr(parent, child)


class TestControl:

    @pytest.fixture(autouse=True)
    def setup_backend_mocks(self):
        """Stub pynput, then replace KeyboardListener and MouseListener with
        mocks, exposed as self.keyboard_listener_cls and self.mouse_listener_cls.

        The listeners are patched with patch.object on the imported modules
        rather than with string targets: before Python 3.12, patch("pkg.mod.X")
        finds pkg.mod through the parent package's attribute, which can be a
        stale module (see _forget_modules). CI runs on 3.10.

        _forget_modules() runs before the imports as well as after the test,
        because the stale attribute comes from other test files, not from an
        earlier TestControl test. Clearing it first makes the imports below
        build the same module objects that start_threads() will import."""
        _forget_modules()
        with patch.dict(sys.modules, SYS_MODULES_PATCH):
            from kvm_serial.backend import keyboard as kb_mod
            from kvm_serial.backend import mouse as mouse_mod

            with (
                patch.object(kb_mod, "KeyboardListener") as keyboard_listener_cls,
                patch.object(mouse_mod, "MouseListener") as mouse_listener_cls,
            ):
                self.keyboard_listener_cls = keyboard_listener_cls
                self.mouse_listener_cls = mouse_listener_cls
                yield
        _forget_modules()

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0"])
    def test_parse_args_default_values(self):
        from kvm_serial.control import parse_args

        """Test parse_args with default values"""
        args = parse_args()
        assert args.port == "/dev/ttyUSB0"
        assert args.baud == 9600
        assert args.mode == "curses"
        assert not args.verbose
        assert not args.mouse
        assert not args.video
        # CH9329 is the default; --ch9350 is opt-in.
        assert not args.ch9350
        assert args.ch9350_state == 2
        assert args.mouse_mode == "auto"

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0"])
    def test_build_comm_cls_defaults_to_ch9329(self):
        """Without --ch9350, the comm class defaults to CH9329Comm."""
        from kvm_serial.control import _build_comm_cls, parse_args
        from kvm_serial.utils.ch9329 import CH9329Comm

        assert _build_comm_cls(parse_args()) is CH9329Comm

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0", "--ch9329"])
    def test_explicit_ch9329_flag_yields_ch9329(self):
        """--ch9329 declares the default explicitly; same class, same behaviour."""
        from kvm_serial.control import _build_comm_cls, parse_args
        from kvm_serial.utils.ch9329 import CH9329Comm

        args = parse_args()
        assert args.ch9329
        assert not args.ch9350
        assert _build_comm_cls(args) is CH9329Comm

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0", "--ch9329", "--ch9350"])
    def test_protocol_flags_are_mutually_exclusive(self):
        """--ch9329 and --ch9350 cannot both be passed."""
        from kvm_serial.control import parse_args

        with pytest.raises(SystemExit):
            parse_args()

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0", "--ch9350", "--ch9350-state", "3"])
    def test_build_comm_cls_ch9350(self):
        """With --ch9350, the factory yields a CH9350Comm in the requested state."""
        from kvm_serial.control import _build_comm_cls, parse_args
        from kvm_serial.utils.ch9350 import CH9350Comm
        from tests._utilities import MockSerial

        factory = _build_comm_cls(parse_args())
        assert factory is not None
        comm = factory(MockSerial())
        assert isinstance(comm, CH9350Comm)
        assert comm.state == 3

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0", "--mouse-mode", "sideways"])
    def test_mouse_mode_rejects_unknown_value(self):
        from kvm_serial.control import parse_args

        with pytest.raises(SystemExit):
            parse_args()

    def test_mouse_mode_passed_to_mouse_listener(self):
        """--mouse-mode picks MouseListener's relative= argument; auto leaves it to the listener."""
        from kvm_serial.control import parse_args, start_threads, stop_threads
        from tests._utilities import MockSerial

        # (mouse_mode, expected relative=)
        cases = [("auto", None), ("absolute", False), ("relative", True)]
        for mouse_mode, expected in cases:
            argv = ["control.py", "/dev/ttyUSB0", "--mouse", "--mouse-mode", mouse_mode]
            with patch("sys.argv", argv), patch("platform.system", return_value="Windows"):
                args = parse_args()
            self.mouse_listener_cls.reset_mock()
            try:
                start_threads(args, MockSerial())
                _, kwargs = self.mouse_listener_cls.call_args
                assert kwargs["relative"] is expected, mouse_mode
            finally:
                stop_threads()

    def test_ch9350_absolute_states_refuse_relative_mouse(self):
        """CH9350 states 3/4 can't send relative motion: refuse to start when
        --mouse would be relative, allow it when the mouse is absolute."""
        from kvm_serial.control import _build_comm_cls, parse_args

        # (extra argv, platform.system(), refuses)
        cases = [
            (["--mouse", "--ch9350-state", "3"], "Windows", True),
            (["--mouse", "--ch9350-state", "4", "--mouse-mode", "relative"], "Windows", True),
            (["--mouse", "--ch9350-state", "3", "--mouse-mode", "absolute"], "Windows", False),
            (["--mouse", "--ch9350-state", "3"], "Darwin", False),
            (["--mouse", "--ch9350-state", "2"], "Windows", False),
            (["--ch9350-state", "3", "--mouse-mode", "relative"], "Windows", False),
        ]
        for extra, system, refuses in cases:
            argv = ["control.py", "/dev/ttyUSB0", "--ch9350", *extra]
            with patch("sys.argv", argv), patch("platform.system", return_value=system):
                args = parse_args()
                if refuses:
                    with pytest.raises(SystemExit):
                        _build_comm_cls(args)
                else:
                    assert _build_comm_cls(args) is not None, (extra, system)

    def test_relative_mouse_mode_only_on_windows(self):
        """--mouse-mode relative is refused at parse time outside Windows."""
        from kvm_serial.control import parse_args

        argv = ["control.py", "/dev/ttyUSB0", "--mouse", "--mouse-mode", "relative"]
        for system in ["Darwin", "Linux"]:
            with patch("sys.argv", argv), patch("platform.system", return_value=system):
                with pytest.raises(SystemExit):
                    parse_args()
        with patch("sys.argv", argv), patch("platform.system", return_value="Windows"):
            assert parse_args().mouse_mode == "relative"

    def test_mouse_without_keyboard_refused_on_windows(self):
        """--mouse -n leaves no way to exit on Windows; refuse it there only."""
        from kvm_serial.control import parse_args

        # (extra argv, platform.system(), refuses)
        cases = [
            (["--mouse", "-n"], "Windows", True),
            (["--mouse", "-n"], "Darwin", False),
            (["--mouse", "-n"], "Linux", False),
            (["--mouse"], "Windows", False),
            (["-n"], "Windows", False),
        ]
        for extra, system, refuses in cases:
            argv = ["control.py", "COM3", *extra]
            with patch("sys.argv", argv), patch("platform.system", return_value=system):
                if refuses:
                    with pytest.raises(SystemExit):
                        parse_args()
                else:
                    parse_args()

    @patch("sys.argv", ["control.py", "/dev/ttyUSB0", "-n"])
    def test_main_opens_port_with_write_timeout(self):
        """A stalled serial write must raise rather than block the listener."""
        from kvm_serial import control

        with (
            patch.object(control, "Serial") as serial_cls,
            patch.object(control, "start_threads"),
            patch.object(control, "join_threads"),
            patch.object(control, "stop_threads"),
        ):
            control.main()

        serial_cls.assert_called_once_with(
            "/dev/ttyUSB0", 9600, write_timeout=control.WRITE_TIMEOUT_S
        )
        assert 0 < control.WRITE_TIMEOUT_S < 1

    def test_mouse_mode_warnings(self, caplog):
        from kvm_serial import control
        from kvm_serial.control import log_warnings, parse_args

        # (extra argv, platform.system(), expected warning or None)
        cases = [
            (["--mouse-mode", "relative"], "Windows", "no effect without --mouse"),
            (["--mouse", "--mouse-mode", "relative"], "Windows", None),
            (["--mouse"], "Linux", None),
        ]
        for extra, system, expected in cases:
            argv = ["control.py", "/dev/ttyUSB0", *extra]
            with patch("sys.argv", argv), patch("platform.system", return_value=system):
                args = parse_args()
            caplog.clear()
            with (
                patch("platform.system", return_value=system),
                patch.object(control, "_in_remote_desktop_session", return_value=False),
                caplog.at_level("WARNING"),
            ):
                log_warnings(args)
            mouse_mode_warnings = [r.message for r in caplog.records if "--mouse-mode" in r.message]
            if expected is None:
                assert mouse_mode_warnings == [], (extra, system)
            else:
                assert any(expected in m for m in mouse_mode_warnings), (extra, system)

    def test_remote_desktop_warning(self, caplog):
        """Over RDP, warn that relative mode fails and absolute mode works."""
        from kvm_serial import control

        # (extra argv, remote session, expect warning)
        cases = [
            (["--mouse"], True, True),
            (["--mouse", "--mouse-mode", "relative"], True, True),
            (["--mouse", "--mouse-mode", "absolute"], True, False),
            (["--mouse"], False, False),
            ([], True, False),
        ]
        for extra, remote, expected in cases:
            argv = ["control.py", "COM3", *extra]
            with (
                patch("sys.argv", argv),
                patch("platform.system", return_value="Windows"),
                patch.object(control, "_in_remote_desktop_session", return_value=remote),
            ):
                args = control.parse_args()
                caplog.clear()
                with caplog.at_level("WARNING"):
                    control.log_warnings(args)
            warned = any("Remote Desktop" in r.message for r in caplog.records)
            assert warned is expected, (extra, remote)

    def test_in_remote_desktop_session(self):
        """Reads SM_REMOTESESSION on Windows; always False elsewhere."""
        import ctypes
        from kvm_serial.control import _in_remote_desktop_session

        windll = MagicMock()
        with patch.object(ctypes, "windll", windll, create=True):
            for metric, expected in [(1, True), (0, False)]:
                windll.user32.GetSystemMetrics.return_value = metric
                with patch("platform.system", return_value="Windows"):
                    assert _in_remote_desktop_session() is expected
            windll.user32.GetSystemMetrics.assert_called_with(0x1000)

            windll.reset_mock()
            with patch("platform.system", return_value="Darwin"):
                assert _in_remote_desktop_session() is False
            windll.user32.GetSystemMetrics.assert_not_called()

    def test_stop_threads(self):
        """Test stop_threads function with mock objects"""
        pass  # TODO: Implement test with mock MouseListener, CaptureDevice, and KeyboardListener

    @patch("sys.exit")
    def test_signal_handler_exit(self, mock_exit):
        from kvm_serial.control import signal_handler_exit

        """Test signal_handler_exit function"""
        signal_handler_exit(signal.SIGINT, None)
        mock_exit.assert_called_once_with(0)

    def test_signal_handler_ignore(self, caplog):
        from kvm_serial.control import signal_handler_ignore

        """Test signal_handler_ignore function"""
        with caplog.at_level("DEBUG"):
            signal_handler_ignore(signal.SIGINT, None)
            assert "Ignoring Ctrl+C" in caplog.text

    def test_main(self):
        """Test main function basic execution"""
        pass  # TODO: Implement test with mocked dependencies

    # TODO: Implement further tests
