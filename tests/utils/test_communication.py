import logging
from unittest.mock import MagicMock

import pytest

# Patch attributes on the module object itself, so the patches always apply to
# the module that list_serial_ports() belongs to.
from kvm_serial.utils import communication


class FakeSerialException(Exception):
    """Stand-in for serial.SerialException, which conftest.py mocks as plain Exception.

    With plain Exception, the first `except` in list_serial_ports() would catch everything.
    """


# list_serial_ports() recognises termios.error by its name and module, so a stand-in
# lets the test run on Windows, where termios doesn't exist.
FakeTermiosError = type("error", (Exception,), {"__module__": "termios"})


@pytest.fixture
def fake_ports(monkeypatch):
    """Return a function that sets the enumerated ports.

    It takes a dict of port name to the exception raised on opening it (None if it
    opens), and returns the mock that replaces Serial.
    """
    monkeypatch.setattr(communication, "SerialException", FakeSerialException)
    monkeypatch.setattr(communication, "termios", MagicMock())
    monkeypatch.setattr(communication.sys, "platform", "linux")

    def _fake_ports(ports):
        def open_port(port):
            if ports[port] is not None:
                raise ports[port]
            return MagicMock()

        infos = [MagicMock(device=port) for port in ports]
        serial = MagicMock(side_effect=open_port)
        monkeypatch.setattr(communication.list_ports, "comports", lambda: infos)
        monkeypatch.setattr(communication, "Serial", serial)
        return serial

    return _fake_ports


class TestListSerialPorts:
    """Test suite for the cross-platform list_serial_ports() helper."""

    def test_no_ports(self, fake_ports):
        fake_ports({})
        assert communication.list_serial_ports() == []

    def test_returns_ports_that_open(self, fake_ports):
        """Ports that open are returned in the order pyserial lists them."""
        ports = ["/dev/ttyUSB0", "/dev/ttyACM0", "/dev/ttyS0"]
        serial = fake_ports(dict.fromkeys(ports))

        assert communication.list_serial_ports() == ports
        assert [call.args for call in serial.call_args_list] == [(port,) for port in ports]

    def test_closes_ports_after_checking_them(self, fake_ports, monkeypatch):
        fake_ports({"/dev/ttyUSB0": None})
        opened = MagicMock()
        monkeypatch.setattr(communication, "Serial", MagicMock(return_value=opened))

        communication.list_serial_ports()

        opened.close.assert_called_once_with()

    @pytest.mark.parametrize(
        "error",
        [FakeSerialException("in use"), OSError("no such device")],
        ids=["SerialException", "OSError"],
    )
    def test_drops_ports_that_do_not_open(self, fake_ports, caplog, error):
        fake_ports({"COM1": None, "COM2": error, "COM3": None})

        with caplog.at_level(logging.ERROR):
            assert communication.list_serial_ports() == ["COM1", "COM3"]

        assert f"COM2 could not be opened: {error}" in caplog.text

    def test_termios_error_keeps_port(self, fake_ports, caplog):
        """The port exists but rejects the default baud rate, so another may work."""
        fake_ports({"/dev/ttyUSB0": FakeTermiosError("Invalid argument")})

        with caplog.at_level(logging.WARNING):
            assert communication.list_serial_ports() == ["/dev/ttyUSB0"]

        assert "/dev/ttyUSB0 didn't open at 9600 baud" in caplog.text

    def test_other_exceptions_are_raised(self, fake_ports):
        fake_ports({"/dev/ttyUSB0": RuntimeError("Simulated critical error")})

        with pytest.raises(RuntimeError, match="Simulated critical error"):
            communication.list_serial_ports()

    @pytest.mark.parametrize(
        "platform, expected",
        [
            # The GUI selects the last port by default, so the adapter goes last.
            ("darwin", ["/dev/cu.Bluetooth-123", "/dev/cu.usbserial-1234"]),
            ("linux", ["/dev/cu.usbserial-1234", "/dev/cu.Bluetooth-123"]),
        ],
    )
    def test_usbserial_ports_come_last_on_macos(self, fake_ports, monkeypatch, platform, expected):
        fake_ports({"/dev/cu.usbserial-1234": None, "/dev/cu.Bluetooth-123": None})
        monkeypatch.setattr(communication.sys, "platform", platform)

        assert communication.list_serial_ports() == expected
