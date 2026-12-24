from __future__ import annotations

import socket
import threading
import time
from contextlib import suppress

import paramiko
from paramiko.ssh_exception import IncompatiblePeer

from hosttabs.application.ports import HostKeyCallback, HostKeyStore
from hosttabs.domain.errors import (
    AuthenticationFailed,
    StorageError,
    TransportClosed,
    TransportError,
)
from hosttabs.domain.models import Connection, Secrets
from hosttabs.domain.validation import effective_port
from hosttabs.infrastructure.transports.ssh_hostkey import to_host_key, verify_host_key

_DISABLED = {
    "kex": [
        "diffie-hellman-group-exchange-sha1",
        "diffie-hellman-group14-sha1",
        "diffie-hellman-group1-sha1",
    ],
    "keys": ["ssh-rsa"],
    "pubkeys": ["ssh-rsa"],
}
_CLOSED = "Bağlantı kapandı"
_AUTH_FAILED = "Kimlik doğrulama başarısız"


def _load_key(path: str, passphrase: str | None) -> paramiko.PKey:
    try:
        return paramiko.PKey.from_path(path, passphrase.encode("utf-8") if passphrase else None)
    except Exception:
        raise TransportError(f"Anahtar dosyası okunamadı: {path}") from None


def _authenticate(
    transport: paramiko.Transport, username: str, key: paramiko.PKey | None, password: str | None
) -> None:
    if key is not None:
        try:
            transport.auth_publickey(username, key)
        except paramiko.AuthenticationException:
            if password is None:
                raise
    if password is not None and not transport.is_authenticated():
        try:
            transport.auth_password(username, password, fallback=False)
        except paramiko.BadAuthenticationType as error:
            if "keyboard-interactive" not in error.allowed_types:
                raise
            transport.auth_interactive(
                username, lambda title, instructions, prompts: [password] * len(prompts)
            )
    if not transport.is_authenticated():
        raise AuthenticationFailed(_AUTH_FAILED)


class SshTransport:
    def __init__(
        self,
        connection: Connection,
        secrets: Secrets | None,
        store: HostKeyStore,
        ask: HostKeyCallback,
        connect_timeout: float = 10.0,
    ) -> None:
        self._connection = connection
        self._secrets = secrets or Secrets()
        self._store = store
        self._ask = ask
        self._timeout = connect_timeout
        self._lock = threading.Lock()
        self._transport: paramiko.Transport | None = None
        self._channel: paramiko.Channel | None = None

    def _connect(self, host: str, port: int) -> socket.socket:
        try:
            return socket.create_connection((host, port), timeout=self._timeout)
        except (socket.gaierror, UnicodeError) as error:
            raise TransportError(f"Sunucu bulunamadı: {host}") from error
        except ConnectionRefusedError as error:
            raise TransportError(f"Bağlantı reddedildi: {host}:{port}") from error
        except TimeoutError as error:
            raise TransportError(f"Bağlantı zaman aşımına uğradı: {host}:{port}") from error
        except OSError as error:
            raise TransportError(f"Bağlantı hatası: {error}") from error

    def _handshake(self, transport: paramiko.Transport, host: str, port: int) -> None:
        known = self._store.lookup(host, port)
        if known is not None:
            preferred = {known.key_type}
            if known.key_type == "ssh-rsa":
                preferred.update(("rsa-sha2-512", "rsa-sha2-256"))
            options = transport.get_security_options()
            options.key_types = tuple(
                sorted(options.key_types, key=lambda name: name not in preferred)
            )
        transport.start_client(timeout=self._timeout)
        if not transport.initial_kex_done:
            raise TransportError(f"Bağlantı zaman aşımına uğradı: {host}:{port}")
        key = to_host_key(transport.get_remote_server_key())
        verify_host_key(self._store, host, port, key, self._ask)

    def open(self, cols: int, rows: int) -> None:
        self.close()
        conn = self._connection
        if not conn.username:
            raise TransportError("Kullanıcı adı tanımlı değil")
        key = None
        if conn.ssh_key_path:
            key = _load_key(conn.ssh_key_path, self._secrets.key_passphrase)
        if key is None and self._secrets.password is None:
            raise TransportError("Şifre tanımlı değil")
        host, port = conn.host or "", effective_port(conn)
        if not host or port is None:
            raise TransportError(f"Sunucu bulunamadı: {host}")
        sock = self._connect(host, port)
        transport = None
        try:
            disabled = None if conn.legacy_ssh else _DISABLED
            transport = paramiko.Transport(sock, disabled_algorithms=disabled)
            self._handshake(transport, host, port)
            _authenticate(transport, conn.username, key, self._secrets.password)
            channel = transport.open_session(timeout=self._timeout)
            channel.get_pty("xterm-256color", cols, rows)
            channel.invoke_shell()
            self._transport = transport
            self._channel = channel
        except StorageError as error:
            raise TransportError(str(error)) from None
        except IncompatiblePeer:
            raise TransportError("Cihazla ortak SSH algoritması bulunamadı") from None
        except paramiko.AuthenticationException:
            raise AuthenticationFailed(_AUTH_FAILED) from None
        except (paramiko.SSHException, OSError, EOFError):
            raise TransportError("SSH oturumu kurulamadı") from None
        finally:
            if self._channel is None:
                with suppress(OSError, EOFError, paramiko.SSHException):
                    if transport is not None:
                        transport.close()
                with suppress(OSError):
                    sock.close()

    def read(self, timeout: float) -> bytes:
        channel = self._channel
        if channel is None:
            raise TransportClosed(_CLOSED)
        try:
            channel.settimeout(timeout)
            data = channel.recv(65536)
        except TimeoutError:
            return b""
        except (OSError, EOFError, paramiko.SSHException):
            raise TransportClosed(_CLOSED) from None
        if not data:
            raise TransportClosed(_CLOSED)
        return data

    def write(self, data: bytes) -> None:
        with self._lock:
            channel = self._channel
            if channel is None or channel.closed:
                raise TransportClosed(_CLOSED)
            deadline = time.monotonic() + self._timeout
            offset = 0
            while offset < len(data):
                if channel.closed:
                    raise TransportClosed(_CLOSED)
                try:
                    sent = channel.send(data[offset:])
                except TimeoutError:
                    if time.monotonic() >= deadline:
                        raise TransportError("Bağlantı zaman aşımına uğradı") from None
                    continue
                except (OSError, EOFError, paramiko.SSHException):
                    raise TransportClosed(_CLOSED) from None
                if not sent:
                    raise TransportClosed(_CLOSED)
                offset += sent

    def resize(self, cols: int, rows: int) -> None:
        channel = self._channel
        if channel is not None and not channel.closed:
            with suppress(OSError, EOFError, paramiko.SSHException):
                channel.resize_pty(cols, rows)

    def close(self) -> None:
        transport = self._transport
        self._channel = None
        self._transport = None
        if transport is not None:
            with suppress(OSError, EOFError, paramiko.SSHException):
                transport.close()
