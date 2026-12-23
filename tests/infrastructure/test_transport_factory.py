from __future__ import annotations

import socket

import pytest

from hosttabs.application.ports import TransportFactory
from hosttabs.domain.errors import TransportError
from hosttabs.domain.models import Connection, HostKey, Protocol, Secrets, SerialSettings
from hosttabs.infrastructure.transports.factory import DefaultTransportFactory
from hosttabs.infrastructure.transports.serial_port import SerialTransport
from hosttabs.infrastructure.transports.ssh import SshTransport
from hosttabs.infrastructure.transports.telnet import TelnetTransport
from tests.fakes import FakeHostKeyStore
from tests.ssh_server import HOST, PASSWORD, USER, SshTestServer, ed25519_pem, load_ed25519

PW = Secrets(password=PASSWORD)


def accept(host: str, port: int, key: HostKey) -> bool:
    return True


def make(protocol: Protocol, **fields: object) -> Connection:
    return Connection(id="c", name="SW1", protocol=protocol, **fields)  # type: ignore[arg-type]


@pytest.fixture
def addresses(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, object]]:
    """Records (address, timeout) of every connection attempt and refuses it."""
    calls: list[tuple[object, object]] = []

    def refuse(address: object, timeout: object = None) -> socket.socket:
        calls.append((address, timeout))
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", refuse)
    return calls


def test_implements_port() -> None:
    assert isinstance(DefaultTransportFactory(FakeHostKeyStore()), TransportFactory)


@pytest.mark.parametrize(
    ("protocol", "cls", "port", "expected_port"),
    [
        (Protocol.TELNET, TelnetTransport, None, 23),
        (Protocol.TELNET, TelnetTransport, 2323, 2323),
        (Protocol.SSH, SshTransport, None, 22),
        (Protocol.SSH, SshTransport, 2222, 2222),
    ],
)
def test_network_transports(
    addresses: list[tuple[object, object]],
    protocol: Protocol,
    cls: type,
    port: int | None,
    expected_port: int,
) -> None:
    factory = DefaultTransportFactory(FakeHostKeyStore(), connect_timeout=3.5)
    connection = make(protocol, host="sw1", port=port, username=USER)
    transport = factory.create(connection, PW, accept)
    assert type(transport) is cls
    assert addresses == []  # create() must not connect
    with pytest.raises(TransportError):
        transport.open(80, 24)
    assert addresses == [(("sw1", expected_port), 3.5)]


def test_default_timeout(addresses: list[tuple[object, object]]) -> None:
    transport = DefaultTransportFactory(FakeHostKeyStore()).create(
        make(Protocol.TELNET, host="sw1"), None, accept
    )
    with pytest.raises(TransportError):
        transport.open(80, 24)
    assert addresses == [(("sw1", 23), 10.0)]


def test_ssh_gets_secrets_store_and_callback() -> None:
    store = FakeHostKeyStore()
    asked: list[tuple[str, int]] = []

    def ask(host: str, port: int, key: HostKey) -> bool:
        asked.append((host, port))
        return True

    with SshTestServer([load_ed25519(ed25519_pem())]) as server:
        connection = make(Protocol.SSH, host=HOST, port=server.port, username=USER)
        transport = DefaultTransportFactory(store, connect_timeout=5).create(connection, PW, ask)
        transport.open(80, 24)
        transport.close()
        assert asked == [(HOST, server.port)]
        assert store.lookup(HOST, server.port) is not None


def test_serial() -> None:
    connection = make(Protocol.SERIAL, serial=SerialSettings(device="loop://"))
    transport = DefaultTransportFactory(FakeHostKeyStore()).create(connection, None, accept)
    assert type(transport) is SerialTransport
    transport.open(80, 24)
    assert transport.read(1) == b"\r"
    transport.close()


@pytest.mark.parametrize(
    "connection",
    [make(Protocol.TELNET), make(Protocol.SSH, username=USER), make(Protocol.SERIAL)],
    ids=["telnet", "ssh", "serial"],
)
def test_incomplete_connection(connection: Connection) -> None:
    # Session only handles TransportError; anything else would kill its thread silently.
    with pytest.raises(TransportError) as info:
        DefaultTransportFactory(FakeHostKeyStore()).create(connection, PW, accept)
    assert str(info.value) == "Bağlantı ayarları eksik"
