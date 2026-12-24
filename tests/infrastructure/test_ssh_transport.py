from __future__ import annotations

import dataclasses
import logging
import socket
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path

import paramiko
import pytest

from hosttabs.application.ports import Transport
from hosttabs.domain.errors import (
    AuthenticationFailed,
    HostKeyChanged,
    HostKeyRejected,
    StorageError,
    TransportClosed,
    TransportError,
)
from hosttabs.domain.models import Connection, HostKey, Protocol, Secrets
from hosttabs.infrastructure.transports.ssh import SshTransport
from tests.fakes import FakeHostKeyStore
from tests.ssh_server import HOST, PASSWORD, USER, SshTestServer, ed25519_pem, load_ed25519

SERVER_KEY = load_ed25519(ed25519_pem())
ECDSA_KEY = paramiko.ECDSAKey.generate()
RSA_KEY = paramiko.RSAKey.generate(2048)
PW = Secrets(password=PASSWORD)
AUTH_FAILED = "Kimlik doğrulama başarısız"
NO_COMMON_ALGORITHM = "Cihazla ortak SSH algoritması bulunamadı"

# What an old switch supports. Modern settings must refuse it, `legacy_ssh` must accept it.
OLD_SWITCH = {
    "kex": ("diffie-hellman-group1-sha1",),
    "key_types": ("ssh-rsa",),
    "ciphers": ("aes128-cbc", "3des-cbc"),
    "digests": ("hmac-sha1",),
}


def accept(host: str, port: int, key: HostKey) -> bool:
    return True


def refuse(host: str, port: int, key: HostKey) -> bool:
    return False


def never_ask(host: str, port: int, key: HostKey) -> bool:
    raise AssertionError("the user must not be asked")


def host_key(key: paramiko.PKey) -> HostKey:
    return HostKey(key.get_name(), key.get_base64())


def connect(
    port: int,
    secrets: Secrets | None = PW,
    store: FakeHostKeyStore | None = None,
    ask: Callable[[str, int, HostKey], bool] = accept,
    timeout: float = 5.0,
    **changes: object,
) -> SshTransport:
    connection = Connection(
        id="s", name="SW1", protocol=Protocol.SSH, host=HOST, port=port, username=USER
    )
    connection = dataclasses.replace(connection, **changes)  # type: ignore[arg-type]
    return SshTransport(connection, secrets, store or FakeHostKeyStore(), ask, timeout)


def read_until(transport: SshTransport, expected: bytes) -> bytes:
    data = b""
    deadline = time.monotonic() + 5
    while len(data) < len(expected) and time.monotonic() < deadline:
        data += transport.read(0.1)
    return data


def open_error(transport: SshTransport) -> TransportError:
    with pytest.raises(TransportError) as info:
        transport.open(80, 24)
    with pytest.raises(TransportClosed):
        transport.read(0.01)
    return info.value


def test_implements_port() -> None:
    assert isinstance(connect(22), Transport)


# --- session ---


def test_password_login_and_echo() -> None:
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port)
        transport.open(132, 43)
        assert server.pty == ("xterm-256color", 132, 43)
        assert server.attempts == ["password"]
        transport.write("şhow ver\r".encode())
        assert read_until(transport, "şhow ver\r".encode()) == "şhow ver\r".encode()
        transport.close()


def test_read_without_data_returns_empty() -> None:
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port)
        transport.open(80, 24)
        start = time.monotonic()
        assert transport.read(0.05) == b""
        assert time.monotonic() - start < 2
        transport.close()


def test_resize() -> None:
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port)
        transport.open(80, 24)
        transport.resize(100, 40)
        assert server.resized.wait(5)
        assert server.resizes == [(100, 40)]
        transport.close()


def test_server_close_after_last_data() -> None:
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port)
        transport.open(80, 24)
        assert server.shell_ready.wait(5)
        deadline = time.monotonic() + 5
        while server.channel is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.channel is not None
        server.channel.sendall(b"bye")
        server.channel.send_exit_status(0)
        server.channel.close()
        assert read_until(transport, b"bye") == b"bye"
        with pytest.raises(TransportClosed):
            for _ in range(50):
                transport.read(0.1)
        with pytest.raises(TransportClosed):  # the close message may arrive a bit after EOF
            for _ in range(100):
                transport.write(b"x")
                time.sleep(0.02)
        transport.resize(100, 40)  # ignored
        transport.close()


def test_close_is_idempotent() -> None:
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port)
        transport.open(80, 24)
        transport.close()
        transport.close()
        assert server.client_disconnected
        with pytest.raises(TransportClosed):
            transport.read(0.01)
        with pytest.raises(TransportClosed):
            transport.write(b"x")
        transport.resize(100, 40)  # ignored


def test_not_opened() -> None:
    transport = connect(22)
    with pytest.raises(TransportClosed):
        transport.read(0.01)
    with pytest.raises(TransportClosed):
        transport.write(b"x")
    transport.resize(100, 40)  # ignored
    transport.close()


# --- authentication ---


def test_wrong_password_is_sent_only_once() -> None:
    # Trying it again as keyboard-interactive could lock the user's account.
    methods = ("password", "keyboard-interactive")
    with SshTestServer([SERVER_KEY], methods) as server:
        error = open_error(connect(server.port, Secrets(password="wrong-pw")))
        assert str(error) == AUTH_FAILED
        assert server.attempts == ["password"]
        assert server.client_disconnected


@pytest.mark.parametrize("method", ["password", "keyboard-interactive"])
def test_empty_password(monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    # The factory setting of some devices.
    monkeypatch.setattr("tests.ssh_server.PASSWORD", "")
    with SshTestServer([SERVER_KEY], (method,)) as server:
        transport = connect(server.port, Secrets(password=""))
        transport.open(80, 24)
        assert server.attempts == [method]
        transport.close()


@pytest.mark.parametrize("method", ["password", "keyboard-interactive", "publickey"])
def test_refused_login_has_its_own_error(tmp_path: Path, method: str) -> None:
    path = tmp_path / "id"
    path.write_text(ed25519_pem(), encoding="ascii")
    changes = {"ssh_key_path": str(path)} if method == "publickey" else {}
    secrets = None if method == "publickey" else Secrets(password="wrong-pw")
    with SshTestServer([SERVER_KEY], (method,), ECDSA_KEY) as server:
        error = open_error(connect(server.port, secrets, **changes))
    assert type(error) is AuthenticationFailed
    assert str(error) == AUTH_FAILED


def test_other_errors_are_not_a_refused_login() -> None:
    with SshTestServer([SERVER_KEY]) as server:
        assert not isinstance(open_error(connect(server.port, ask=refuse)), AuthenticationFailed)
    assert not isinstance(open_error(connect(server.port)), AuthenticationFailed)


def test_keyboard_interactive() -> None:
    with SshTestServer([SERVER_KEY], ("keyboard-interactive",)) as server:
        transport = connect(server.port)
        transport.open(80, 24)
        assert server.attempts == ["keyboard-interactive"]
        transport.close()


def test_keyboard_interactive_wrong_password() -> None:
    with SshTestServer([SERVER_KEY], ("keyboard-interactive",)) as server:
        error = open_error(connect(server.port, Secrets(password="wrong-pw")))
        assert str(error) == AUTH_FAILED
        assert server.attempts == ["keyboard-interactive"]


@pytest.mark.parametrize("passphrase", [None, "anahtar-ğüş"])
def test_key_file(tmp_path: Path, passphrase: str | None) -> None:
    pem = ed25519_pem(passphrase)
    path = tmp_path / "id"
    path.write_text(pem, encoding="ascii")
    client_key = load_ed25519(pem, passphrase)
    with SshTestServer([SERVER_KEY], ("publickey",), client_key) as server:
        secrets = Secrets(key_passphrase=passphrase) if passphrase else None
        transport = connect(server.port, secrets, ssh_key_path=str(path))
        transport.open(80, 24)
        assert set(server.attempts) == {"publickey"}
        transport.close()


def test_refused_key_falls_back_to_password(tmp_path: Path) -> None:
    path = tmp_path / "id"
    path.write_text(ed25519_pem(), encoding="ascii")
    with SshTestServer([SERVER_KEY], ("publickey", "password"), ECDSA_KEY) as server:
        transport = connect(server.port, ssh_key_path=str(path))
        transport.open(80, 24)
        assert server.attempts[0] == "publickey"
        assert server.attempts[-1] == "password"
        transport.close()


def test_refused_key_without_password(tmp_path: Path) -> None:
    path = tmp_path / "id"
    path.write_text(ed25519_pem(), encoding="ascii")
    with SshTestServer([SERVER_KEY], ("publickey",), ECDSA_KEY) as server:
        assert str(open_error(connect(server.port, None, ssh_key_path=str(path)))) == AUTH_FAILED


@pytest.mark.parametrize("case", ["missing", "garbage", "no passphrase", "wrong passphrase"])
def test_unreadable_key_file(tmp_path: Path, case: str) -> None:
    path = tmp_path / "id"
    if case == "garbage":
        path.write_text("not a key", encoding="ascii")
    elif case != "missing":
        path.write_text(ed25519_pem("right-passphrase"), encoding="ascii")
    secrets = Secrets(key_passphrase="wrong-passphrase") if case == "wrong passphrase" else None
    with SshTestServer([SERVER_KEY], ("publickey",)) as server:
        error = open_error(connect(server.port, secrets, ssh_key_path=str(path)))
        assert str(error) == f"Anahtar dosyası okunamadı: {path}"
        assert server.attempts == []


@pytest.mark.parametrize(
    ("secrets", "changes", "message"),
    [
        (PW, {"username": None}, "Kullanıcı adı tanımlı değil"),
        (None, {}, "Şifre tanımlı değil"),
        (Secrets(enable_secret="en"), {}, "Şifre tanımlı değil"),
    ],
)
def test_missing_credentials(
    monkeypatch: pytest.MonkeyPatch,
    secrets: Secrets | None,
    changes: dict[str, object],
    message: str,
) -> None:
    def fail(*args: object, **kwargs: object) -> socket.socket:
        raise AssertionError("must fail before connecting")

    monkeypatch.setattr(socket, "create_connection", fail)
    assert str(open_error(connect(22, secrets, **changes))) == message


def test_secrets_never_leak(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    secret = "gizli-Zx81"
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port, Secrets(password=secret, key_passphrase=secret))
        error = open_error(transport)
    assert secret not in "".join(traceback.format_exception(error))
    assert secret not in repr(transport)
    assert secret not in caplog.text


# --- host key ---


def test_unknown_host_key_is_asked_and_remembered() -> None:
    asked: list[tuple[str, int, HostKey]] = []

    def ask(host: str, port: int, key: HostKey) -> bool:
        asked.append((host, port, key))
        return True

    store = FakeHostKeyStore()
    with SshTestServer([SERVER_KEY]) as server:
        transport = connect(server.port, store=store, ask=ask)
        transport.open(80, 24)
        transport.close()
        assert asked == [(HOST, server.port, host_key(SERVER_KEY))]
        assert store.lookup(HOST, server.port) == host_key(SERVER_KEY)


def test_known_host_key_is_not_asked() -> None:
    store = FakeHostKeyStore()
    with SshTestServer([SERVER_KEY]) as server:
        store.remember(HOST, server.port, host_key(SERVER_KEY))
        transport = connect(server.port, store=store, ask=never_ask)
        transport.open(80, 24)
        transport.close()


@pytest.mark.parametrize("known", [ECDSA_KEY, RSA_KEY], ids=["ecdsa", "rsa"])
def test_known_key_type_is_preferred(known: paramiko.PKey) -> None:
    # A server with several host keys must not look like a changed host key.
    store = FakeHostKeyStore()
    with SshTestServer([SERVER_KEY, ECDSA_KEY, RSA_KEY]) as server:
        store.remember(HOST, server.port, host_key(known))
        transport = connect(server.port, store=store, ask=never_ask)
        transport.open(80, 24)
        transport.close()


def test_rejected_host_key_sends_no_credentials() -> None:
    store = FakeHostKeyStore()
    with SshTestServer([SERVER_KEY]) as server:
        error = open_error(connect(server.port, store=store, ask=refuse))
        assert isinstance(error, HostKeyRejected)
        assert server.client_disconnected
        assert server.attempts == []
        assert store.keys == {}


@pytest.mark.parametrize("known", [load_ed25519(ed25519_pem()), ECDSA_KEY], ids=["same", "other"])
def test_changed_host_key_sends_no_credentials(known: paramiko.PKey) -> None:
    store = FakeHostKeyStore()
    with SshTestServer([SERVER_KEY]) as server:
        store.remember(HOST, server.port, host_key(known))
        error = open_error(connect(server.port, store=store, ask=never_ask))
        assert isinstance(error, HostKeyChanged)
        assert error.expected_fingerprint == host_key(known).fingerprint
        assert error.actual_fingerprint == host_key(SERVER_KEY).fingerprint
        assert server.client_disconnected
        assert server.attempts == []
        assert store.lookup(HOST, server.port) == host_key(known)


@pytest.mark.parametrize("method", ["lookup", "remember"])
def test_store_error_becomes_transport_error(monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    # Session only handles TransportError; anything else would kill its thread silently.
    def fail(*args: object) -> None:
        raise StorageError("Sunucu anahtarları dosyası okunamadı")

    store = FakeHostKeyStore()
    monkeypatch.setattr(store, method, fail)
    with SshTestServer([SERVER_KEY]) as server:
        error = open_error(connect(server.port, store=store))
        assert str(error) == "Sunucu anahtarları dosyası okunamadı"
        assert server.attempts == []


# --- connection errors ---


def test_refused() -> None:
    with socket.create_server((HOST, 0)) as listener:
        port = listener.getsockname()[1]
    assert str(open_error(connect(port))) == f"Bağlantı reddedildi: {HOST}:{port}"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (socket.gaierror(-2, "unknown"), "Sunucu bulunamadı: sw1"),
        (UnicodeError("label too long"), "Sunucu bulunamadı: sw1"),
        (ConnectionRefusedError(), "Bağlantı reddedildi: sw1:22"),
        (TimeoutError(), "Bağlantı zaman aşımına uğradı: sw1:22"),
        (OSError("no route"), "Bağlantı hatası: no route"),
    ],
)
def test_open_errors(monkeypatch: pytest.MonkeyPatch, error: Exception, message: str) -> None:
    calls: list[tuple[object, object]] = []

    def fail(address: object, timeout: object = None) -> socket.socket:
        calls.append((address, timeout))
        raise error

    monkeypatch.setattr(socket, "create_connection", fail)
    assert str(open_error(connect(None, host="sw1"))) == message  # type: ignore[arg-type]
    assert calls == [(("sw1", 22), 5.0)]


def test_silent_server_times_out() -> None:
    with socket.create_server((HOST, 0)) as listener:
        port = listener.getsockname()[1]
        start = time.monotonic()
        error = open_error(connect(port, timeout=0.5))
        assert str(error) == f"Bağlantı zaman aşımına uğradı: {HOST}:{port}"
        assert time.monotonic() - start < 5


def test_not_an_ssh_server() -> None:
    with socket.create_server((HOST, 0)) as listener:
        port = listener.getsockname()[1]
        transport = connect(port)

        def answer() -> None:
            client, _ = listener.accept()
            client.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            client.close()

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        assert str(open_error(transport)) == "SSH oturumu kurulamadı"
        thread.join(5)


def test_no_common_algorithm(monkeypatch: pytest.MonkeyPatch) -> None:
    kex = "ecdh-sha2-nistp256"
    others = tuple(name for name in paramiko.Transport._preferred_kex if name != kex)
    with SshTestServer([SERVER_KEY], algorithms={"kex": (kex,)}) as server:
        monkeypatch.setattr(paramiko.Transport, "_preferred_kex", others)
        assert str(open_error(connect(server.port))) == NO_COMMON_ALGORITHM


# --- legacy algorithms (old switches) ---


@pytest.mark.parametrize(
    "algorithms",
    [
        OLD_SWITCH,
        {"kex": ("diffie-hellman-group1-sha1",)},
        {"kex": ("diffie-hellman-group14-sha1",)},
        {"kex": ("diffie-hellman-group-exchange-sha1",)},
        {"key_types": ("ssh-rsa",)},
    ],
    ids=["old switch", "group1", "group14", "group exchange", "ssh-rsa"],
)
def test_old_algorithms_are_off_by_default(algorithms: dict[str, tuple[str, ...]]) -> None:
    with SshTestServer([RSA_KEY], algorithms=algorithms) as server:
        assert str(open_error(connect(server.port))) == NO_COMMON_ALGORITHM
        assert server.attempts == []


@pytest.mark.parametrize(
    "algorithms",
    [OLD_SWITCH, {"kex": ("diffie-hellman-group14-sha1",)}],
    ids=["old switch", "group14"],
)
def test_legacy_ssh_connects_to_old_switch(algorithms: dict[str, tuple[str, ...]]) -> None:
    store = FakeHostKeyStore()
    with SshTestServer([RSA_KEY], algorithms=algorithms) as server:
        transport = connect(server.port, store=store, legacy_ssh=True)
        transport.open(80, 24)
        transport.write(b"show ver\r")
        assert read_until(transport, b"show ver\r") == b"show ver\r"
        transport.close()
        assert store.lookup(HOST, server.port) == host_key(RSA_KEY)


def test_legacy_ssh_with_known_host_key() -> None:
    store = FakeHostKeyStore()
    with SshTestServer([RSA_KEY], algorithms=OLD_SWITCH) as server:
        store.remember(HOST, server.port, host_key(RSA_KEY))
        transport = connect(server.port, store=store, ask=never_ask, legacy_ssh=True)
        transport.open(80, 24)
        transport.close()


def test_legacy_ssh_still_refuses_changed_host_key() -> None:
    store = FakeHostKeyStore()
    with SshTestServer([RSA_KEY], algorithms=OLD_SWITCH) as server:
        store.remember(HOST, server.port, host_key(SERVER_KEY))
        error = open_error(connect(server.port, store=store, ask=never_ask, legacy_ssh=True))
        assert isinstance(error, HostKeyChanged)
        assert server.attempts == []


def test_legacy_ssh_prefers_modern_algorithms() -> None:
    kex = ("diffie-hellman-group1-sha1", "ecdh-sha2-nistp256")
    with SshTestServer([SERVER_KEY, RSA_KEY], algorithms={"kex": kex}) as server:
        transport = connect(server.port, legacy_ssh=True)
        transport.open(80, 24)
        assert server.kex_name == "ecdh-sha2-nistp256"
        transport.close()
