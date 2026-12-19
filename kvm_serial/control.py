#!/usr/bin/env python
# Serial KVM controller for USB HID Serial Bridges (CH9329, CH9350L)
import signal
import sys
import argparse
import logging
import platform

# Allow running as a script directly (python kvm_serial/control.py) by ensuring
# the project root is first on sys.path so local `kvm_serial.*` imports resolve.
if __name__ == "__main__" and (__package__ is None or __package__ == ""):
    import os

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

from serial import Serial

logger = logging.getLogger(__name__)

# Seconds a serial write may block before it fails. macOS disables an event
# tap whose callback takes about a second, so fail before that.
WRITE_TIMEOUT_S = 0.5

# The single DataCommManager for this run; stop_threads() joins it.
mgr = None


# Provide different options for handling SIGINT so Ctrl+C can be passed to controller
#  (not that it matters under pyusb, which captures all keyboard output!)
def signal_handler_exit(sig, frame):
    logging.warning("Exiting...")
    stop_threads()
    sys.exit(0)


def signal_handler_ignore(sig, frame):
    logging.debug("Ignoring Ctrl+C")


def _build_comm_cls(args):
    """
    Resolve --ch9350 / --ch9350-state into a DataComm-producing callable.
    Defaults to CH9329Comm (the class itself, which is callable).
    """
    if args.ch9350:
        from kvm_serial.utils.ch9350 import CH9350Comm

        state = args.ch9350_state
        # States 3 and 4 have no relative mouse frame: CH9350Comm resends the
        # last absolute position and drops the motion, so the cursor would
        # never move. Refuse to start rather than run without a mouse.
        if args.mouse and state in (3, 4) and _mouse_is_relative(args):
            logging.error(
                f"--ch9350-state {state} has no relative mouse path, but --mouse "
                "would send relative motion. Use --mouse-mode absolute."
            )
            sys.exit(2)
        return lambda port: CH9350Comm(port, state=state)
    from kvm_serial.utils.ch9329 import CH9329Comm

    return CH9329Comm


# --mouse-mode -> MouseListener(relative=...). None lets the listener choose:
# relative when suppressing input on Windows, absolute elsewhere.
MOUSE_MODES = {"auto": None, "absolute": False, "relative": True}


def _mouse_is_relative(args):
    """Whether --mouse will send relative motion. Mirrors MouseListener's
    default for auto, since the headless listener always suppresses input."""
    relative = MOUSE_MODES[args.mouse_mode]
    return platform.system() == "Windows" if relative is None else relative


def start_threads(args, serial_port):
    """Construct the DataCommManager, attach listeners per CLI flags, and
    start everything.

    Args:
        args: Parsed command line arguments.
        serial_port: Serial port object for communication.
    """
    global mgr
    from kvm_serial.backend.manager import DataCommManager

    mgr = DataCommManager(serial_port, comm_cls=_build_comm_cls(args))

    # Start mouse listener on --mouse (-e)
    if args.mouse:
        from kvm_serial.backend.mouse import MouseListener

        mgr.attach(MouseListener(serial_port, relative=MOUSE_MODES[args.mouse_mode]))

    # Do not capture keyboard with --no-keyboard (-n)
    if not args.no_keyboard:
        from kvm_serial.backend.keyboard import KeyboardListener

        mgr.attach(KeyboardListener(serial_port, mode=args.mode, layout=args.keyboard_layout))

    mgr.start()


def join_threads():
    if mgr is not None:
        mgr.join()


def stop_threads():
    global mgr
    if mgr is not None:
        mgr.stop()
        # Drop the singleton so a subsequent run (e.g. from tests) can
        # build a fresh manager without tripping the "already initialised"
        # guard.
        from kvm_serial.backend.manager import DataCommManager

        DataCommManager.reset()
        mgr = None


def parse_args():
    # Parse arguments using argparse module. Example call:
    # python control.py /dev/cu.usbserial --verbose --mode usb
    parser = argparse.ArgumentParser(
        prog="Serial KVM Control Script",
        description="Use a serial terminal as a USB keyboard and mouse!",
        epilog="(c) 2023-25 Samantha Finnigan and contributors. MIT License",
    )

    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("port", action="store")
    parser.add_argument(
        "--baud",
        "-b",
        help="Set baud rate for serial device",
        default=9600,
        type=int,
    )
    parser.add_argument(
        "--sigint",
        "-s",
        help="Capture SIGINT (Ctrl+C) instead of handling in shell",
        action="store",
        default="nohandle",
        type=str,
        choices=["exit", "ignore", "nohandle"],
    )
    parser.add_argument(
        "--mode",
        "-m",
        help="Set keyboard capture mode",
        default="curses" if platform.system() != "Windows" else "pynput",
        type=str,
        choices=["usb", "pynput", "tty", "curses", "none"],
    )
    parser.add_argument(
        "--keyboard-layout",
        "-l",
        help="Set keyboard layout",
        default="en_GB",
        type=str,
        choices=["en_US", "en_GB"],
    )
    parser.add_argument(
        "--no-keyboard",
        "-n",
        help="Do not capture keyboard",
        action="store_true",
    )
    parser.add_argument(
        "--mouse",
        "-e",
        help="Capture mouse input",
        action="store_true",
    )
    parser.add_argument(
        "--mouse-mode",
        help="How mouse motion is sent with --mouse (default auto: relative on Windows, "
        "where absolute positions jitter while local input is blocked; absolute "
        "elsewhere). Relative mode is only supported on Windows.",
        default="auto",
        type=str,
        choices=list(MOUSE_MODES),
    )
    proto_group = parser.add_mutually_exclusive_group()
    proto_group.add_argument(
        "--ch9329",
        help="Use the CH9329 protocol (default; flag for imperative declaration)",
        action="store_true",
    )
    proto_group.add_argument(
        "--ch9350",
        help="Use the CH9350L extender protocol",
        action="store_true",
    )
    parser.add_argument(
        "--ch9350-state",
        help="CH9350L working state to drive (default 2: legacy BIOS / UEFI CSM "
        "compatible). 0 = paired-mode descriptor handshake; 3 = absolute mouse; "
        "4 = HID Digitizers. See docs/CH9350L_PROTO.md.",
        type=int,
        default=2,
        choices=[0, 2, 3, 4],
    )
    vids_group = parser.add_argument_group(
        "Video Options (removed)",
        description="Headless video display has been removed. Switches accepted "
        "for backwards compatibility but error out if used. Use `kvm-gui` instead.",
    )
    vids_group.add_argument("--video", "-x", action="store_true", help=argparse.SUPPRESS)
    vids_group.add_argument("--windowed", "-w", action="store_true", help=argparse.SUPPRESS)
    vids_group.add_argument("--camindex", "-c", action="store", type=int, help=argparse.SUPPRESS)

    args = parser.parse_args()

    # Relative motion is measured against the local cursor, which only works
    # with Windows' low-level hook. On macOS, pynput's cursor position stops
    # updating while events are suppressed, so every delta is the distance
    # moved since the start, and the oversized reports flood the serial link.
    if args.mouse_mode == "relative" and platform.system() != "Windows":
        parser.error("--mouse-mode relative is only supported on Windows")

    # On Windows, --mouse blocks the local mouse and Ctrl+C doesn't reach the
    # console (seen over Remote Desktop), so the keyboard listener's exit keys
    # are the only way out. Without it the run can't be stopped.
    if args.mouse and args.no_keyboard and platform.system() == "Windows":
        parser.error(
            "--mouse with --no-keyboard (-n) can't be exited on Windows: the "
            "mouse is blocked and no exit keys are captured. Drop -n."
        )

    return args


def log_warnings(args):
    # Log warnings for various options:
    if args.no_keyboard:
        logging.warning("Keyboard input will NOT be passed (--no-keyboard / -n)")
    if args.mode == "pynput" and args.sigint != "ignore":
        logging.warning("Consider using --mode='pynput' with --sigint=ignore")
    if args.mode != "pynput" and args.mouse:
        logging.warning("Consider using --mode='pynput' with --mouse (-e)")
    if args.mouse_mode != "auto" and not args.mouse:
        logging.warning("--mouse-mode has no effect without --mouse (-e)")
    if args.mouse and _mouse_is_relative(args) and _in_remote_desktop_session():
        logging.warning(
            "Running over Remote Desktop: relative mouse motion doesn't work here. "
            "Use --mouse-mode absolute, which does."
        )


def _in_remote_desktop_session():
    """Whether this is a Windows Remote Desktop session. Over RDP the hook's
    coordinates follow the client's pointer rather than the parked cursor, so
    relative deltas are wrong, while absolute positions are still correct."""
    if platform.system() != "Windows":
        return False
    import ctypes

    SM_REMOTESESSION = 0x1000
    return bool(ctypes.windll.user32.GetSystemMetrics(SM_REMOTESESSION))


def set_signalhandlers(args):
    # Handle SIGINT / Ctrl + C, which user might want to pass through
    if "exit" in args.sigint:
        signal.signal(signal.SIGINT, signal_handler_exit)
    elif "ignore" in args.sigint:
        signal.signal(signal.SIGINT, signal_handler_ignore)


def main():
    args = parse_args()

    # Set log level
    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=log_level, format="%(message)s")

    if args.video or args.windowed or args.camindex is not None:
        logging.error(
            "The --video / --windowed / --camindex switches have been removed.\n"
            "Headless OpenCV-window video display is no longer supported.\n"
            "See https://github.com/sjmf/kvm-serial/issues/32 for more detail.\n"
            "Use the GUI (`kvm-gui`) for live video, or install the last working "
            "version with: pip install 'kvm-serial==1.5.4'"
        )
        sys.exit(2)

    set_signalhandlers(args)
    log_warnings(args)

    # Make serial connection. Input callbacks write to the port directly, so a
    # write that never completes (a saturated or stalled link) would block the
    # listener: macOS then drops its event tap and input silently stops. With
    # a timeout the write raises and the run ends with an error instead.
    serial_port = Serial(args.port, args.baud, write_timeout=WRITE_TIMEOUT_S)

    try:
        start_threads(args, serial_port)
        join_threads()
    except KeyboardInterrupt:
        logging.warning("^C caught. Cleaning up!")
    except Exception as e:
        logging.error("An error occurred.")
        logging.error(e)
    finally:
        stop_threads()  # Stop remaining threads (if running)
        logging.info("Exiting. Bye!")
        logging.shutdown()  # Flush and close all handlers before exit


if __name__ == "__main__":
    main()
