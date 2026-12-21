#!/usr/bin/env python
import logging
import sys
import time
from pynput.mouse import Button, Controller, Listener
from serial import Serial
from screeninfo import get_monitors

from kvm_serial.backend.implementations.mouseop import MouseOp, MouseButton
from .inputhandler import InputHandler

logger = logging.getLogger(__name__)


class MouseListener(InputHandler):
    def __init__(self, serial, block=True, relative=None):
        self.op = MouseOp(serial)

        # On Windows, block=True makes pynput's low-level hook swallow every
        # event, so the local cursor never moves. For a relative mouse, the
        # coordinates the hook reports are where the cursor *would* go: the
        # stuck position plus one event's motion. Absolute reports built from
        # them jitter around that point. For an absolute device they are its
        # pointer's position instead, and the hook can't tell the two apart.
        # Relative mode reads Raw Input, which says which kind each device is,
        # and the hook only swallows events. Relative mode only works on
        # Windows: Raw Input is Windows-only, and on macOS pynput's
        # Controller.position stops updating while events are suppressed, so
        # motion can't be measured against the cursor there either.
        if relative is None:
            relative = block and sys.platform == "win32"
        self.relative = relative
        self._cursor = Controller()

        self.thread = Listener(
            on_move=self.on_move,
            on_click=self.on_click,
            on_scroll=self.on_scroll,
            suppress=block,  # Suppress mouse events reaching the OS
        )

        # Motion, clicks and scrolling all come from Raw Input in relative
        # mode, so every mouse report is sent from one thread. If it fails,
        # stop the hook so the local mouse isn't left blocked.
        self._raw = None
        if self.relative:
            from .rawinput import RawMouseReader

            self._raw = RawMouseReader(self.op, on_error=self.thread.stop)

        self.pynput_button_mapping = {
            Button.unknown: MouseButton.RELEASE,
            Button.left: MouseButton.LEFT,
            Button.right: MouseButton.RIGHT,
            Button.middle: MouseButton.MIDDLE,
        }

        # Get screen dimensions
        monitor = get_monitors()[0]
        self._x = monitor.x
        self._y = monitor.y
        self._width = monitor.width
        self._height = monitor.height

        @property
        def width(self):
            return self._width

        @width.setter
        def width(self, value):
            self._width = value

        @property
        def height(self):
            return self._height

        @height.setter
        def height(self, value):
            self._height = value

    def run(self):
        # Through start(), so relative mode starts the Raw Input reader before
        # the hook blocks the local mouse.
        self.start()
        self.thread.join()

    def start(self):
        if self.relative:
            self._centre_cursor()
            self._raw.start()
        self.thread.start()
        if self._raw is not None:
            self._stop_hook_if_reader_died()

    def _stop_hook_if_reader_died(self):
        """
        If the reader failed before the hook was running, its on_error call to
        the hook's stop() did nothing: pynput ignores stop() until the hook's
        thread sets `running`. Wait for that, then check the reader, so the
        local mouse isn't left blocked with nothing reading it. A reader
        failure after this point reaches the running hook through on_error.
        The reader sets `error` before it calls on_error, and is still alive
        while it does, so `error` is checked as well as is_alive().
        """
        while self.thread.is_alive() and not self.thread.running:
            time.sleep(0.001)
        if self._raw.error is not None or not self._raw.is_alive():
            self.thread.stop()
            raise RuntimeError(f"Mouse input stopped: {self._raw.error}")

    def stop(self):
        self.thread.stop()
        # The hook isn't started if the Raw Input reader failed to start, and
        # a thread that never started can't be joined.
        if self.thread.ident is not None:
            self.thread.join()
        if self._raw is not None:
            self._raw.stop()

    def on_move(self, x, y):
        if self.relative:
            return  # Raw Input sends the motion
        return self.op.on_move(x, y, self._width, self._height)

    def on_click(self, x, y, button: Button, down):
        if self.relative:
            return  # Raw Input sends the click
        return self.op.on_click(x, y, self.pynput_button_mapping[button], down)

    def on_scroll(self, x, y, dx, dy):
        if self.relative:
            return  # Raw Input sends the scroll
        return self.op.on_scroll(x, y, dx, dy)

    def _centre_cursor(self):
        """
        Park the local cursor in the middle of the screen before the hook
        starts swallowing events, so it stays somewhere predictable while
        input is blocked. Motion doesn't depend on where it is parked: it
        comes from Raw Input, not the cursor's position.
        """
        self._cursor.position = (self._x + self._width // 2, self._y + self._height // 2)


def mouse_main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("port", action="store")
    parser.add_argument(
        "-b",
        "--baud",
        help="Set baud rate for serial device",
        default=9600,
        type=int,
    )
    parser.add_argument(
        "-x",
        "--block",
        help="Block mouse input from host OS",
        action="store_true",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")

    from kvm_serial.backend.manager import DataCommManager
    from kvm_serial.utils.ch9329 import CH9329Comm

    try:
        se = Serial(args.port, args.baud)
        # MouseOp sends through the manager's comm, so one must exist first.
        DataCommManager(se, comm_cls=CH9329Comm)
        ml = MouseListener(se, block=args.block)
        ml.start()
        while ml.thread.is_alive():
            ml.thread.join(timeout=0.1)
    except KeyboardInterrupt:
        logging.info("Stopping mouse listener...")
        ml.stop()
    finally:
        DataCommManager.reset()


if __name__ == "__main__":
    mouse_main()
