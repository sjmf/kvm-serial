import sys
from unittest.mock import MagicMock

import pytest
from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QKeyEvent

from kvm_serial.backend.implementations.qtop import MODIFIER_TO_VALUE, QtOp


@pytest.fixture
def op():
    op = QtOp(MagicMock(), layout="en_GB")
    op.hid_serial_out = MagicMock()
    return op


def press(key, text="", modifiers=Qt.NoModifier):
    return QKeyEvent(QEvent.KeyPress, key, modifiers, text)


def release(key, text="", modifiers=Qt.NoModifier):
    return QKeyEvent(QEvent.KeyRelease, key, modifiers, text)


def last_scancode(op):
    return op.hid_serial_out.send_scancode.call_args.args[0]


def test_control_maps_to_left_ctrl_bit():
    if sys.platform == "darwin":
        pytest.skip("macOS intentionally swaps Control and Meta")
    assert MODIFIER_TO_VALUE[Qt.Key.Key_Control] == 0x01


def test_ctrl_c_sends_letter_with_ctrl_modifier(op):
    ctrl_bit = MODIFIER_TO_VALUE[Qt.Key.Key_Control]
    op.parse_key(press(Qt.Key.Key_Control, ""))
    op.hid_serial_out.send_scancode.reset_mock()

    assert op.parse_key(press(Qt.Key.Key_C, "\x03", Qt.ControlModifier)) is True
    assert last_scancode(op) == bytes([ctrl_bit, 0, 0x06, 0, 0, 0, 0, 0])

    op.parse_key(release(Qt.Key.Key_C, "\x03", Qt.ControlModifier))
    assert last_scancode(op) == bytes([ctrl_bit, 0, 0, 0, 0, 0, 0, 0])

    op.parse_key(release(Qt.Key.Key_Control, ""))
    assert last_scancode(op) == bytes(8)


@pytest.mark.parametrize(
    ("key", "text", "usage"),
    [
        (Qt.Key.Key_A, "\x01", 0x04),
        (Qt.Key.Key_Z, "\x1a", 0x1D),
        (Qt.Key.Key_C, "\x03", 0x06),
        (Qt.Key.Key_1, "1", 0x1E),
        (Qt.Key.Key_1, "", 0x1E),
        (Qt.Key.Key_0, "", 0x27),
    ],
)
def test_ctrl_alphanumeric_uses_key_code_fallback(op, key, text, usage):
    ctrl_bit = MODIFIER_TO_VALUE[Qt.Key.Key_Control]
    op.parse_key(press(Qt.Key.Key_Control, ""))
    op.hid_serial_out.send_scancode.reset_mock()

    op.parse_key(press(key, text, Qt.ControlModifier))

    assert last_scancode(op) == bytes([ctrl_bit, 0, usage, 0, 0, 0, 0, 0])


def test_ctrl_shift_c_keeps_both_modifiers(op):
    ctrl_bit = MODIFIER_TO_VALUE[Qt.Key.Key_Control]
    op.parse_key(press(Qt.Key.Key_Shift, ""))
    op.parse_key(press(Qt.Key.Key_Control, ""))
    op.hid_serial_out.send_scancode.reset_mock()

    op.parse_key(press(Qt.Key.Key_C, "\x03", Qt.ControlModifier | Qt.ShiftModifier))

    assert last_scancode(op) == bytes([ctrl_bit | 0x02, 0, 0x06, 0, 0, 0, 0, 0])


def test_printable_text_still_uses_layout_mapping(op):
    op.parse_key(press(Qt.Key.Key_3, "£", Qt.ShiftModifier))

    assert last_scancode(op) == bytes([0x02, 0, 0x20, 0, 0, 0, 0, 0])


def test_plain_letter_uses_text_without_extra_shift(op):
    op.parse_key(press(Qt.Key.Key_A, "a"))

    assert last_scancode(op) == bytes([0x00, 0, 0x04, 0, 0, 0, 0, 0])


def test_hash_en_gb_does_not_add_shift(op):
    # Regression: Shift+0x32 is '~' on UK ISO, so '#' must stay unshifted.
    op.parse_key(press(Qt.Key.Key_NumberSign, "#"))

    assert last_scancode(op) == bytes([0x00, 0, 0x32, 0, 0, 0, 0, 0])


def test_unmapped_key_is_ignored(op):
    op.parse_key(press(Qt.Key.Key_Control, ""))
    op.hid_serial_out.send_scancode.reset_mock()

    assert op.parse_key(press(Qt.Key.Key_F13, "", Qt.ControlModifier)) is True
    op.hid_serial_out.send_scancode.assert_not_called()
