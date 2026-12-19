#!/usr/bin/env python
import logging
import sys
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
        # event, so the local cursor never moves. The coordinates the hook
        # reports are where the cursor *would* go: the stuck position plus one
        # event's motion. Absolute reports built from them jitter around that
        # point. Send relative motion there instead, measured against
        # the cursor's current position. Relative mode only works on Windows:
        # on macOS, pynput's Controller.position stops updating while events
        # are suppressed, so deltas measured against it keep growing.
        if relative is None:
            relative = block and sys.platform == "win32"
        self.relative = relative
        self._cursor = Controller()

        self.thread = Listener(
            on_move=self.on_move,
            on_click=self.on_click,
            on_scroll=self.op.on_scroll,
            suppress=block,  # Suppress mouse events reaching the OS
        )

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
        self.thread.start()
        self.thread.join()

    def start(self):
        if self.relative:
            self._centre_cursor()
        self.thread.start()

    def stop(self):
        self.thread.stop()
        self.thread.join()

    def on_move(self, x, y):
        if self.relative:
            # Before the hook lets an event through, the cursor is still where
            # it was, so this is the motion of this event alone. Reading the
            # position on every event (not once at start) means an event that
            # does reach the OS can't leave a lasting offset on the target.
            cursor_x, cursor_y = self._cursor.position
            return self.op.on_move_relative(x - cursor_x, y - cursor_y)
        return self.op.on_move(x, y, self._width, self._height)

    def on_click(self, x, y, button: Button, down):
        return self.op.on_click(x, y, self.pynput_button_mapping[button], down)

    def on_scroll(self, x, y, dx, dy):
        return self.op.on_scroll(x, y, dx, dy)

    def _centre_cursor(self):
        """
        Park the local cursor in the middle of the screen before the hook
        starts swallowing events, so it stays somewhere predictable while
        input is blocked. Motion doesn't depend on where it is parked: the
        hook's coordinates aren't clamped to the screen, and each delta is
        measured against the cursor's current position.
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
    args = parser.parse_args()

    try:
        se = Serial(args.port, args.baud)
        ml = MouseListener(se, block=args.block)
        ml.start()
        while ml.thread.is_alive():
            ml.thread.join(timeout=0.1)
    except KeyboardInterrupt:
        logging.info("Stopping mouse listener...")
        ml.stop()


if __name__ == "__main__":
    mouse_main()
