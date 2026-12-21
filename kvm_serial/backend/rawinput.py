# Windows Raw Input mouse reader, used by MouseListener's relative mode.
#
# Raw Input overview:
#   https://learn.microsoft.com/en-us/windows/win32/inputdev/about-raw-input
import logging
import sys
import threading

from kvm_serial.backend.implementations.mouseop import MouseButton

logger = logging.getLogger(__name__)

# RAWMOUSE.usFlags
# https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-rawmouse
MOUSE_MOVE_ABSOLUTE = 0x01
MOUSE_VIRTUAL_DESKTOP = 0x02

# RAWMOUSE.usButtonFlags: each button's press and release has its own bit.
BUTTON_FLAGS = {
    0x0001: (MouseButton.LEFT, True),  # RI_MOUSE_LEFT_BUTTON_DOWN
    0x0002: (MouseButton.LEFT, False),  # RI_MOUSE_LEFT_BUTTON_UP
    0x0004: (MouseButton.RIGHT, True),  # RI_MOUSE_RIGHT_BUTTON_DOWN
    0x0008: (MouseButton.RIGHT, False),  # RI_MOUSE_RIGHT_BUTTON_UP
    0x0010: (MouseButton.MIDDLE, True),  # RI_MOUSE_MIDDLE_BUTTON_DOWN
    0x0020: (MouseButton.MIDDLE, False),  # RI_MOUSE_MIDDLE_BUTTON_UP
}
RI_MOUSE_WHEEL = 0x0400
WHEEL_DELTA = 120  # usButtonData per wheel notch

# Absolute raw positions are normalised to 0..65535 across the screen.
ABSOLUTE_RANGE = 65535


class RawMouseTranslator:
    """
    Turn raw mouse reports into MouseOp calls. Makes no Windows calls, so it
    can be tested on any platform.

    A relative device reports its own motion, before Windows applies pointer
    acceleration, so it is sent as it is and the target accelerates it once.
    An absolute device (a tablet, a KVM, a CH9329 in absolute mode) reports
    where its pointer is, so its motion is the change from its last report.
    """

    def __init__(self, op, screen, virtual_screen):
        self.op = op
        self._screen = screen
        self._virtual_screen = virtual_screen
        self._seen = set()  # devices that have reported at least once
        self._last_absolute = {}  # device -> last position in pixels
        self._wheel = 0  # wheel motion short of a whole notch

    def handle(self, device, flags, last_x, last_y, button_flags, button_data):
        """Send one raw report's motion, then its buttons, then its wheel."""
        absolute = bool(flags & MOUSE_MOVE_ABSOLUTE)
        if device not in self._seen:
            self._seen.add(device)
            kind = "absolute" if absolute else "relative"
            logging.debug(f"Mouse input from {kind} device {device}")

        if absolute:
            width, height = self._virtual_screen if flags & MOUSE_VIRTUAL_DESKTOP else self._screen
            x = last_x * width // ABSOLUTE_RANGE
            y = last_y * height // ABSOLUTE_RANGE
            previous = self._last_absolute.get(device)
            self._last_absolute[device] = (x, y)
            # A device's first report only sets where its pointer starts.
            dx, dy = (x - previous[0], y - previous[1]) if previous else (0, 0)
        else:
            dx, dy = last_x, last_y

        if dx or dy:
            self.op.on_move_relative(dx, dy)

        for flag, (button, down) in BUTTON_FLAGS.items():
            if button_flags & flag:
                self.op.on_click(None, None, button, down)

        if button_flags & RI_MOUSE_WHEEL:
            # usButtonData is a signed 16-bit count, 120 per notch. Some mice
            # send smaller steps, so keep the remainder for the next report.
            self._wheel += button_data - 0x10000 if button_data & 0x8000 else button_data
            notches = int(self._wheel / WHEEL_DELTA)
            if notches:
                self._wheel -= notches * WHEEL_DELTA
                self.op.on_scroll(None, None, 0, notches)


class RawMouseReader(threading.Thread):
    """
    Read every mouse's Raw Input on Windows and pass it to a
    RawMouseTranslator. Raw Input still arrives while a low-level hook
    swallows the events, so the local cursor can stay blocked.

    on_error is called if handling a report fails (e.g. a serial write times
    out), so the caller can stop blocking the local mouse.
    """

    def __init__(self, op, on_error=None):
        super().__init__(daemon=True)
        if sys.platform != "win32":
            raise RuntimeError("Raw Input is only available on Windows")
        self.op = op
        self.on_error = on_error
        self.error = None  # why the thread stopped, if it failed
        self._thread_id = None  # set once the thread is receiving input
        self._ready = threading.Event()
        # Set if start() gives up waiting. The thread checks it, under the
        # lock, before it starts receiving input, so it can't start reading
        # after start() has reported failure.
        self._cancelled = False
        self._lock = threading.Lock()

    START_TIMEOUT = 2.0  # seconds start() waits for the thread to receive input

    def start(self):
        """Start the thread and wait until it is receiving input. Raises if it
        isn't, so the caller doesn't block the local mouse with no reader."""
        super().start()
        self._ready.wait(timeout=self.START_TIMEOUT)
        with self._lock:
            started = self._thread_id is not None
            if not started:
                self._cancelled = True
        if not started:
            reason = self.error or "timed out"
            self.stop()
            raise RuntimeError(f"Couldn't read mouse input with Raw Input: {reason}")

    def _publish_thread_id(self, thread_id):
        """Record the thread's id so stop() can reach it, unless start() has
        already given up. Returns whether the thread should go on reading."""
        with self._lock:
            if self._cancelled:
                return False
            self._thread_id = thread_id
            return True

    def stop(self):
        """End the thread's message loop and wait for it to clean up."""
        if self._thread_id is not None:
            import ctypes
            from ctypes import wintypes as wt

            # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-postthreadmessagew
            user32 = ctypes.WinDLL("user32")
            user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
            WM_QUIT = 0x0012
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self.is_alive():
            self.join(timeout=2.0)

    def run(self):
        """Thread body: read input until stopped, reporting any failure."""
        try:
            self._run()
        except Exception as e:
            self.error = e
            logging.error(f"Mouse input stopped: {e}")
            if self.on_error:
                self.on_error()
        finally:
            # The thread is gone, so a later stop() mustn't post WM_QUIT to
            # its id: Windows reuses thread ids.
            self._thread_id = None
            self._ready.set()

    def _run(self):
        """Register for Raw Input on a hidden window and handle its messages."""
        import ctypes
        from ctypes import wintypes as wt

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-rawinputdevice
        class RAWINPUTDEVICE(ctypes.Structure):
            _fields_ = [
                ("usUsagePage", wt.USHORT),
                ("usUsage", wt.USHORT),
                ("dwFlags", wt.DWORD),
                ("hwndTarget", wt.HWND),
            ]

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-rawinputheader
        class RAWINPUTHEADER(ctypes.Structure):
            _fields_ = [
                ("dwType", wt.DWORD),
                ("dwSize", wt.DWORD),
                ("hDevice", wt.HANDLE),
                ("wParam", wt.WPARAM),
            ]

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-rawmouse
        class RAWMOUSE(ctypes.Structure):
            _fields_ = [
                ("usFlags", wt.USHORT),
                # The button fields are in a union with a ULONG, so they start
                # 4-byte aligned.
                ("_pad", wt.USHORT),
                ("usButtonFlags", wt.USHORT),
                ("usButtonData", wt.USHORT),
                ("ulRawButtons", wt.ULONG),
                ("lLastX", wt.LONG),
                ("lLastY", wt.LONG),
                ("ulExtraInformation", wt.ULONG),
            ]

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-rawinput
        # Only the mouse member of its union is declared: keyboards and other
        # HID devices aren't registered, so their reports never arrive.
        class RAWINPUT(ctypes.Structure):
            _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]

        # Private handles to the DLLs, so the signatures declared below don't
        # change ctypes.windll.user32, which pynput shares. use_last_error
        # keeps each call's error code for ctypes.get_last_error().
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32")

        # Declare every signature, so handles and pointers aren't truncated to
        # 32 bits on 64-bit Python.
        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createwindowexw
        user32.CreateWindowExW.restype = wt.HWND
        user32.CreateWindowExW.argtypes = [
            wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
        ]  # fmt: skip

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-destroywindow
        user32.DestroyWindow.argtypes = [wt.HWND]

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerrawinputdevices
        user32.RegisterRawInputDevices.restype = wt.BOOL
        user32.RegisterRawInputDevices.argtypes = [
            ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT,
        ]  # fmt: skip

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getrawinputdata
        # Returns (UINT)-1 on failure.
        user32.GetRawInputData.restype = wt.UINT
        user32.GetRawInputData.argtypes = [
            wt.HANDLE, wt.UINT, wt.LPVOID, ctypes.POINTER(wt.UINT), wt.UINT,
        ]  # fmt: skip

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getrawinputdeviceinfow
        user32.GetRawInputDeviceInfoW.argtypes = [
            wt.HANDLE, wt.UINT, wt.LPVOID, ctypes.POINTER(wt.UINT),
        ]  # fmt: skip

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getmessagew
        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-dispatchmessagew
        user32.GetMessageW.restype = wt.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        user32.DispatchMessageW.restype = wt.LPARAM
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]

        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getsystemmetrics
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]

        # https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features#message-only-windows
        HWND_MESSAGE = wt.HWND(-3)
        # https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerrawinputdevices
        RIDEV_INPUTSINK = 0x00000100  # receive input without focus
        RIDEV_REMOVE = 0x00000001
        RID_INPUT = 0x10000003
        RIDI_DEVICENAME = 0x20000007
        RIM_TYPEMOUSE = 0
        # https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-input
        WM_INPUT = 0x00FF
        SM_CXSCREEN, SM_CYSCREEN = 0, 1
        SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79

        # These are physical pixels only if the process is DPI aware, which
        # screeninfo.get_monitors() sets up in MouseListener.__init__. In a
        # DPI-unaware process with display scaling, absolute devices' motion
        # would be scaled down by the scale factor.
        screen = (user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN))
        virtual_screen = (
            user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
        )
        translator = RawMouseTranslator(self.op, screen=screen, virtual_screen=virtual_screen)

        names = {}  # device handle -> device name, looked up once per device

        def device_name(handle):
            """The device's interface path (with its VID and PID), or its handle."""
            if handle not in names:
                size = wt.UINT(0)
                user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, None, ctypes.byref(size))
                buf = ctypes.create_unicode_buffer(size.value + 1)
                user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, buf, ctypes.byref(size))
                names[handle] = buf.value or f"<{handle}>"
            return names[handle]

        # A message-only window to receive WM_INPUT; it is never shown.
        hwnd = user32.CreateWindowExW(
            0, "STATIC", "kvm-serial raw mouse", 0, 0, 0, 0, 0, HWND_MESSAGE, None, None, None
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        device = RAWINPUTDEVICE(0x01, 0x02, RIDEV_INPUTSINK, hwnd)  # generic desktop mouse
        if not user32.RegisterRawInputDevices(ctypes.byref(device), 1, ctypes.sizeof(device)):
            # Read the error before DestroyWindow replaces it.
            error = ctypes.WinError(ctypes.get_last_error())
            user32.DestroyWindow(hwnd)
            raise error

        msg = wt.MSG()
        raw = RAWINPUT()
        try:
            # Inside the try, so the finally unregisters if start() gave up.
            if not self._publish_thread_id(kernel32.GetCurrentThreadId()):
                logging.debug("Raw Input set up after start() gave up waiting; not reading")
                return
            logging.debug(
                f"Reading mouse input with Raw Input (screen {screen[0]}x{screen[1]}, "
                f"virtual screen {virtual_screen[0]}x{virtual_screen[1]})"
            )
            self._ready.set()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message != WM_INPUT:
                    user32.DispatchMessageW(ctypes.byref(msg))
                    continue
                size = wt.UINT(ctypes.sizeof(raw))
                copied = user32.GetRawInputData(
                    msg.lParam,
                    RID_INPUT,
                    ctypes.byref(raw),
                    ctypes.byref(size),
                    ctypes.sizeof(RAWINPUTHEADER),
                )
                # On failure raw still holds the previous report: skip it
                # rather than send it again.
                if copied in (0, 0xFFFFFFFF):
                    logging.debug(f"Skipped a Raw Input report: {ctypes.get_last_error()}")
                elif raw.header.dwType == RIM_TYPEMOUSE:
                    m = raw.mouse
                    translator.handle(
                        device_name(raw.header.hDevice),
                        m.usFlags,
                        m.lLastX,
                        m.lLastY,
                        m.usButtonFlags,
                        m.usButtonData,
                    )
                # WM_INPUT must still reach DefWindowProc so Windows frees it.
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            device.dwFlags, device.hwndTarget = RIDEV_REMOVE, None
            user32.RegisterRawInputDevices(ctypes.byref(device), 1, ctypes.sizeof(device))
            user32.DestroyWindow(hwnd)
            logging.debug("Stopped reading mouse input with Raw Input")
