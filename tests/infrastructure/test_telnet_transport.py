from __future__ import annotations

import socket
import time
from collections.abc import Iterator

import pytest

from termdeck.application.ports import Transport
from termdeck.domain.errors import TransportClosed, TransportError
from termdeck.infrastructure.transports.telnet import TelnetTransport
from termdeck.infrastructure.transports.telnet_parser import (
    DO,
    IAC,
    NAWS,
    WILL,
    TelnetParser,
)

HOST = "127.0.0.1"
DO_NAWS = bytes((IAC, DO, NAWS))
WILL_NAWS = bytes((IAC, WILL, NAWS))


def naws(cols: int, rows: int) -> bytes:
    return TelnetParser().naws(cols, rows)


@pytest.fixture
def pair() -> Iterator[tuple[TelnetTransport, socket.socket]]:
    """An opened (80x24) transport and the server side of its connection."""
    with socket.create_server((HOST, 0)) as listener:
        listener.settimeout(5)
        transport = TelnetTransport(HOST, listener.getsockname()[1], connect_timeout=5)
        transport.open(80, 24)
        server, _ = listener.accept()
    server.settimeout(5)
    try:
        yield transport, server
    finally:
        transport.close()
        server.close()


def receive(server: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = server.recv(size - len(data))
        if not chunk:
            break
        data += chunk
    return data


def read_until(transport: TelnetTransport, expected: bytes) -> bytes:
    data = b""
    deadline = time.monotonic() + 5
    while len(data) < len(expected) and time.monotonic() < deadline:
        data += transport.read(0.1)
    return data


def test_implements_port() -> None:
    assert isinstance(TelnetTransport(HOST, 23), Transport)


def test_negotiation_and_data(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, server = pair
    server.sendall(DO_NAWS + b"login: ")
    assert read_until(transport, b"login: ") == b"login: "
    expected = WILL_NAWS + naws(80, 24)
    assert receive(server, len(expected)) == expected


def test_read_without_data_returns_empty(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, _ = pair
    start = time.monotonic()
    assert transport.read(0.05) == b""
    assert time.monotonic() - start < 2


def test_write_is_escaped(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, server = pair
    transport.write(b"a\xff\r")
    assert receive(server, 5) == b"a\xff\xff\r\0"


def test_resize_after_negotiation(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, server = pair
    server.sendall(DO_NAWS + b"x")
    assert read_until(transport, b"x") == b"x"
    transport.resize(100, 40)
    expected = WILL_NAWS + naws(80, 24) + naws(100, 40)
    assert receive(server, len(expected)) == expected


def test_resize_before_negotiation(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, server = pair
    transport.resize(100, 40)  # must send nothing yet, but remember the size
    transport.write(b"x")
    assert receive(server, 1) == b"x"
    server.sendall(DO_NAWS + b"y")
    assert read_until(transport, b"y") == b"y"
    expected = WILL_NAWS + naws(100, 40)
    assert receive(server, len(expected)) == expected


def test_server_close(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, server = pair
    server.sendall(b"bye")
    server.close()
    assert read_until(transport, b"bye") == b"bye"
    with pytest.raises(TransportClosed):
        transport.read(5)


def test_close_is_idempotent(pair: tuple[TelnetTransport, socket.socket]) -> None:
    transport, server = pair
    transport.close()
    transport.close()
    assert server.recv(1) == b""
    with pytest.raises(TransportClosed):
        transport.read(0.01)
    with pytest.raises(TransportClosed):
        transport.write(b"x")
    transport.resize(100, 40)  # ignored


def test_not_opened() -> None:
    transport = TelnetTransport(HOST, 23)
    with pytest.raises(TransportClosed):
        transport.read(0.01)
    with pytest.raises(TransportClosed):
        transport.write(b"x")
    transport.close()


def test_refused() -> None:
    with socket.create_server((HOST, 0)) as listener:
        port = listener.getsockname()[1]
    with pytest.raises(TransportError) as info:
        TelnetTransport(HOST, port, connect_timeout=5).open(80, 24)
    assert str(info.value) == f"Bağlantı reddedildi: {HOST}:{port}"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (socket.gaierror(-2, "unknown"), "Sunucu bulunamadı: sw1"),
        (UnicodeError("label too long"), "Sunucu bulunamadı: sw1"),
        (ConnectionRefusedError(), "Bağlantı reddedildi: sw1:2323"),
        (TimeoutError(), "Bağlantı zaman aşımına uğradı: sw1:2323"),
        (OSError("no route"), "Bağlantı hatası: no route"),
    ],
)
def test_open_errors(monkeypatch: pytest.MonkeyPatch, error: Exception, message: str) -> None:
    calls: list[tuple[object, object]] = []

    def fail(address: object, timeout: object = None) -> socket.socket:
        calls.append((address, timeout))
        raise error

    monkeypatch.setattr(socket, "create_connection", fail)
    with pytest.raises(TransportError) as info:
        TelnetTransport("sw1", 2323).open(80, 24)
    assert str(info.value) == message
    assert not isinstance(info.value, TransportClosed)
    assert calls == [(("sw1", 2323), 10.0)]
