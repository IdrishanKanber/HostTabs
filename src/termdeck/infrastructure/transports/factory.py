from __future__ import annotations

from termdeck.application.ports import HostKeyCallback, HostKeyStore, Transport
from termdeck.domain.errors import TransportError
from termdeck.domain.models import Connection, Protocol, Secrets
from termdeck.domain.validation import effective_port
from termdeck.infrastructure.transports.serial_port import SerialTransport
from termdeck.infrastructure.transports.ssh import SshTransport
from termdeck.infrastructure.transports.telnet import TelnetTransport


class DefaultTransportFactory:
    def __init__(self, store: HostKeyStore, connect_timeout: float = 10.0) -> None:
        self._store = store
        self._timeout = connect_timeout

    def create(
        self, connection: Connection, secrets: Secrets | None, host_key_check: HostKeyCallback
    ) -> Transport:
        if connection.protocol is Protocol.SERIAL:
            if connection.serial is not None:
                return SerialTransport(connection.serial)
        elif connection.host:
            if connection.protocol is Protocol.SSH:
                return SshTransport(connection, secrets, self._store, host_key_check, self._timeout)
            port = effective_port(connection)
            if connection.protocol is Protocol.TELNET and port is not None:
                return TelnetTransport(connection.host, port, self._timeout)
        raise TransportError("Bağlantı ayarları eksik")
