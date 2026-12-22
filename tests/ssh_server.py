"""Local SSH server for the SSH transport tests. Do not edit."""

from __future__ import annotations

import io
import socket
import threading
from collections.abc import Iterable, Mapping
from types import TracebackType

import paramiko
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    NoEncryption,
    PrivateFormat,
)

HOST = "127.0.0.1"
USER = "admin"
PASSWORD = "pw-ğüşİ-7Kq"


def ed25519_pem(passphrase: str | None = None) -> str:
    """A new private key in OpenSSH format, optionally encrypted."""
    encryption = BestAvailableEncryption(passphrase.encode()) if passphrase else NoEncryption()
    key = Ed25519PrivateKey.generate()
    return key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, encryption).decode()


def load_ed25519(pem: str, passphrase: str | None = None) -> paramiko.PKey:
    return paramiko.Ed25519Key.from_private_key(io.StringIO(pem), password=passphrase)


class _ServerTransport(paramiko.Transport):
    agreed_kex = ""

    def _set_K_H(self, k: int, h: bytes) -> None:  # noqa: N802
        # paramiko forgets the engine afterwards, and not every engine knows its name
        engine = type(self.kex_engine)
        self.agreed_kex = next(n for n, cls in self._kex_info.items() if cls is engine)
        super()._set_K_H(k, h)


class SshTestServer(paramiko.ServerInterface):
    """Accepts one client, echoes what it receives and records what happened.

    `methods` are the accepted authentication methods: "password", "publickey",
    "keyboard-interactive". `algorithms` limits what the server supports; the keys
    are the attributes of paramiko's SecurityOptions (kex, key_types, ciphers, digests).
    """

    def __init__(
        self,
        host_keys: Iterable[paramiko.PKey],
        methods: Iterable[str] = ("password",),
        client_key: paramiko.PKey | None = None,
        algorithms: Mapping[str, tuple[str, ...]] | None = None,
    ) -> None:
        self._host_keys = list(host_keys)
        self._methods = list(methods)
        self._client_key = client_key
        self._algorithms = dict(algorithms or {})
        self._listener = socket.create_server((HOST, 0))
        self._transport: _ServerTransport | None = None
        self.port: int = self._listener.getsockname()[1]
        self.attempts: list[str] = []
        self.pty: tuple[str, int, int] | None = None
        self.resizes: list[tuple[int, int]] = []
        self.received = b""
        self.resized = threading.Event()
        self.shell_ready = threading.Event()
        self.channel: paramiko.Channel | None = None
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> SshTestServer:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._listener.close()
        if self._transport is not None:
            self._transport.close()

    @property
    def kex_name(self) -> str:
        """The key exchange algorithm that client and server agreed on."""
        assert self._transport is not None
        return self._transport.agreed_kex

    @property
    def client_disconnected(self) -> bool:
        """Waits until the client has closed its connection."""
        if self._transport is None:
            return False
        self._transport.join(5)
        return not self._transport.is_alive()

    def _serve(self) -> None:
        try:
            sock, _ = self._listener.accept()
            self._transport = _ServerTransport(sock)
            for key in self._host_keys:
                self._transport.add_server_key(key)
            options = self._transport.get_security_options()
            for name, values in self._algorithms.items():
                setattr(options, name, values)
            self._transport.start_server(server=self)
            self.channel = self._transport.accept(10)
            if self.channel is None or not self.shell_ready.wait(10):
                return
            while data := self.channel.recv(1024):
                self.received += data
                self.channel.sendall(data)
        except (OSError, EOFError, paramiko.SSHException):
            pass

    # --- paramiko.ServerInterface ---

    def get_allowed_auths(self, username: str) -> str:
        return ",".join(self._methods)

    def check_auth_password(self, username: str, password: str) -> int:
        if "password" not in self._methods:
            return paramiko.AUTH_FAILED
        self.attempts.append("password")
        return self._result(username == USER and password == PASSWORD)

    def check_auth_publickey(self, username: str, key: paramiko.PKey) -> int:
        self.attempts.append("publickey")
        return self._result(
            "publickey" in self._methods and username == USER and key == self._client_key
        )

    def check_auth_interactive(self, username: str, submethods: str) -> int | object:
        if "keyboard-interactive" not in self._methods or username != USER:
            return paramiko.AUTH_FAILED
        self.attempts.append("keyboard-interactive")
        return paramiko.InteractiveQuery("", "", ("Password: ", False))

    def check_auth_interactive_response(self, responses: list[str]) -> int:
        return self._result(list(responses) == [PASSWORD])

    @staticmethod
    def _result(ok: bool) -> int:
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return paramiko.OPEN_SUCCEEDED

    def check_channel_pty_request(
        self,
        channel: paramiko.Channel,
        term: bytes,
        width: int,
        height: int,
        pixelwidth: int,
        pixelheight: int,
        modes: bytes,
    ) -> bool:
        self.pty = (term.decode(), width, height)
        return True

    def check_channel_shell_request(self, channel: paramiko.Channel) -> bool:
        self.shell_ready.set()
        return True

    def check_channel_window_change_request(
        self,
        channel: paramiko.Channel,
        width: int,
        height: int,
        pixelwidth: int,
        pixelheight: int,
    ) -> bool:
        self.resizes.append((width, height))
        self.resized.set()
        return True
