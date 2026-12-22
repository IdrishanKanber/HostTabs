from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
import serial
from serial.tools import list_ports

from termdeck.application.ports import Transport
from termdeck.domain.errors import TransportClosed, TransportError
from termdeck.domain.models import SerialSettings
from termdeck.infrastructure.transports.serial_port import SerialTransport, list_serial_ports

LOOP = SerialSettings(device="loop://")


class FakePort:
    def __init__(self) -> None:
        self.incoming = b""
        self.writes: list[bytes] = []
        self.closed = False
        self.error: Exception | None = None

    def _check(self) -> None:
        if self.error is not None:
            raise self.error

    @property
    def in_waiting(self) -> int:
        self._check()
        return len(self.incoming)

    def read(self, size: int = 1) -> bytes:
        self._check()
        data, self.incoming = self.incoming[:size], self.incoming[size:]
        return data

    def write(self, data: bytes) -> int:
        self._check()
        self.writes.append(bytes(data))
        return len(data)

    def close(self) -> None:
        self.closed = True


class FakeOpener:
    def __init__(self, error: Exception | None = None) -> None:
        self.port = FakePort()
        self.error = error
        self.device: str | None = None
        self.options: dict[str, object] = {}

    def __call__(self, device: str, **options: object) -> FakePort:
        self.device = device
        self.options = options
        if self.error is not None:
            raise self.error
        return self.port


@pytest.fixture
def loop() -> Iterator[SerialTransport]:
    """An opened loop:// transport; the initial carriage return is already read."""
    transport = SerialTransport(LOOP)
    transport.open(80, 24)
    assert transport.read(1) == b"\r"
    yield transport
    transport.close()


def read_until(transport: SerialTransport, expected: bytes) -> bytes:
    data = b""
    deadline = time.monotonic() + 5
    while len(data) < len(expected) and time.monotonic() < deadline:
        data += transport.read(0.1)
    return data


def test_implements_port() -> None:
    assert isinstance(SerialTransport(LOOP), Transport)


# --- open ---


def test_open_sends_carriage_return() -> None:
    transport = SerialTransport(LOOP)
    transport.open(80, 24)
    assert transport.read(1) == b"\r"
    transport.close()


def test_default_settings() -> None:
    opener = FakeOpener()
    SerialTransport(SerialSettings(device="COM3"), opener).open(80, 24)
    assert opener.device == "COM3"
    assert opener.options == {
        "baudrate": 9600,
        "bytesize": 8,
        "parity": "N",
        "stopbits": 1,
        "rtscts": False,
        "xonxoff": False,
        "timeout": 0,
        "write_timeout": 10,
        "exclusive": True,
    }
    assert opener.port.writes == [b"\r"]


@pytest.mark.parametrize(
    ("flow_control", "rtscts", "xonxoff"),
    [("none", False, False), ("rtscts", True, False), ("xonxoff", False, True)],
)
def test_settings_mapping(flow_control: str, rtscts: bool, xonxoff: bool) -> None:
    opener = FakeOpener()
    settings = SerialSettings("/dev/ttyUSB0", 115200, 7, "E", 1.5, flow_control)
    SerialTransport(settings, opener).open(80, 24)
    options = opener.options
    assert (options["baudrate"], options["bytesize"]) == (115200, 7)
    assert (options["parity"], options["stopbits"]) == ("E", 1.5)
    assert (options["rtscts"], options["xonxoff"]) == (rtscts, xonxoff)


@pytest.mark.parametrize(
    "error",
    [
        serial.SerialException("busy"),
        PermissionError("busy"),
        ValueError("busy"),
        RuntimeError("busy"),  # termios.error is not an OSError either
    ],
)
def test_open_errors(error: Exception) -> None:
    transport = SerialTransport(SerialSettings(device="COM3"), FakeOpener(error))
    with pytest.raises(TransportError) as info:
        transport.open(80, 24)
    assert str(info.value) == "Seri port açılamadı: COM3 (busy)"
    assert not isinstance(info.value, TransportClosed)
    with pytest.raises(TransportClosed):
        transport.read(0.01)


def test_missing_device() -> None:
    device = "/dev/termdeck-no-such-port"
    with pytest.raises(TransportError) as info:
        SerialTransport(SerialSettings(device=device)).open(80, 24)
    assert str(info.value).startswith(f"Seri port açılamadı: {device} (")


def test_port_is_closed_when_first_write_fails() -> None:
    opener = FakeOpener()
    opener.port.error = serial.SerialException("gone")
    transport = SerialTransport(SerialSettings(device="COM3"), opener)
    with pytest.raises(TransportError) as info:
        transport.open(80, 24)
    assert str(info.value) == "Seri port açılamadı: COM3 (gone)"
    assert opener.port.closed
    with pytest.raises(TransportClosed):
        transport.write(b"x")


# --- read and write ---


def test_echo(loop: SerialTransport) -> None:
    data = "şhow ver\r\xff\0".encode()
    loop.write(data)
    assert read_until(loop, data) == data


def test_read_without_data_waits_and_returns_empty(loop: SerialTransport) -> None:
    start = time.monotonic()
    assert loop.read(0.1) == b""
    assert 0.05 < time.monotonic() - start < 2


def test_read_returns_as_soon_as_data_arrives(loop: SerialTransport) -> None:
    timer = threading.Timer(0.1, loop.write, args=(b"x",))
    timer.start()
    start = time.monotonic()
    assert loop.read(10) == b"x"
    assert time.monotonic() - start < 5
    timer.join()


def test_long_write_is_sent_in_small_pieces() -> None:
    # The write timeout is per piece: a long paste at 9600 baud must not time out.
    opener = FakeOpener()
    transport = SerialTransport(SerialSettings(device="COM3"), opener)
    transport.open(80, 24)
    opener.port.writes.clear()
    data = bytes(range(256)) * 10
    transport.write(data)
    assert b"".join(opener.port.writes) == data
    assert max(map(len, opener.port.writes)) <= 256


def test_device_unplugged() -> None:
    opener = FakeOpener()
    transport = SerialTransport(SerialSettings(device="COM3"), opener)
    transport.open(80, 24)
    opener.port.error = OSError(5, "I/O error")
    for action in (lambda: transport.read(0.01), lambda: transport.write(b"x")):
        with pytest.raises(TransportError) as info:
            action()
        assert str(info.value).startswith("Seri port hatası: COM3 (")
        assert not isinstance(info.value, TransportClosed)


def test_write_timeout() -> None:
    opener = FakeOpener()
    transport = SerialTransport(SerialSettings(device="COM3"), opener)
    transport.open(80, 24)
    opener.port.error = serial.SerialTimeoutException("Write timeout")
    with pytest.raises(TransportError) as info:
        transport.write(b"x")
    assert str(info.value) == "Seri porta yazılamadı: COM3 zaman aşımına uğradı"


def test_resize_does_nothing(loop: SerialTransport) -> None:
    loop.resize(100, 40)
    assert loop.read(0.05) == b""


# --- close ---


def test_close_is_idempotent() -> None:
    opener = FakeOpener()
    transport = SerialTransport(SerialSettings(device="COM3"), opener)
    transport.open(80, 24)
    transport.close()
    transport.close()
    assert opener.port.closed
    with pytest.raises(TransportClosed):
        transport.read(0.01)
    with pytest.raises(TransportClosed):
        transport.write(b"x")
    transport.resize(100, 40)


def test_not_opened() -> None:
    transport = SerialTransport(LOOP)
    with pytest.raises(TransportClosed):
        transport.read(0.01)
    with pytest.raises(TransportClosed):
        transport.write(b"x")
    transport.resize(100, 40)
    transport.close()


def test_close_ends_a_waiting_read(loop: SerialTransport) -> None:
    results: list[object] = []

    def read() -> None:
        try:
            results.append(loop.read(10))
        except TransportError as error:
            results.append(type(error))

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    time.sleep(0.1)
    loop.close()
    thread.join(5)
    assert results == [TransportClosed]


# --- a real (pseudo) terminal ---


@pytest.mark.skipif(sys.platform != "linux", reason="needs a Linux pseudo terminal")
def test_pseudo_terminal() -> None:
    master, slave = os.openpty()
    settings = SerialSettings(device=os.ttyname(slave))
    transport = SerialTransport(settings)
    try:
        transport.open(80, 24)
        assert os.read(master, 10) == b"\r"
        os.write(master, b"SW1>")
        assert read_until(transport, b"SW1>") == b"SW1>"
        with pytest.raises(TransportError) as info:  # already in use
            SerialTransport(settings).open(80, 24)
        assert str(info.value).startswith(f"Seri port açılamadı: {settings.device} (")
    finally:
        os.close(slave)
        os.close(master)
    with pytest.raises(TransportError):  # unplugged
        for _ in range(20):
            transport.read(0.05)
    transport.close()


# --- port list ---


def test_list_serial_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    ports = [SimpleNamespace(device="COM4"), SimpleNamespace(device="COM3")]
    monkeypatch.setattr(list_ports, "comports", lambda: ports)
    assert list_serial_ports() == ["COM3", "COM4"]
    monkeypatch.setattr(list_ports, "comports", lambda: [])
    assert list_serial_ports() == []
