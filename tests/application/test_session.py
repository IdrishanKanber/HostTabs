from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable

from termdeck.application.session import Session

from termdeck.domain.errors import TransportError
from termdeck.domain.models import (
    Connection,
    HostKey,
    LoginProfile,
    Protocol,
    Secrets,
    SessionState,
)
from tests.fakes import FakeClock, FakeTransport, FakeTransportFactory

TELNET = Connection(id="t", name="SW1", protocol=Protocol.TELNET, host="h", username="admin")
SSH = Connection(id="s", name="SW2", protocol=Protocol.SSH, host="h", username="admin")
PW = Secrets(password="pw", enable_secret="en")

S = SessionState


def _accept(host: str, port: int, key: HostKey) -> bool:
    return True


class Rec:
    def __init__(self) -> None:
        self.data = b""
        self.states: list[tuple[SessionState, str | None]] = []
        self.lock = threading.Lock()

    def on_data(self, data: bytes) -> None:
        self.data += data

    def on_state(self, state: SessionState, message: str | None) -> None:
        with self.lock:
            self.states.append((state, message))

    @property
    def names(self) -> list[SessionState]:
        return [s for s, _ in self.states]


def make(
    transport: FakeTransport,
    conn: Connection = TELNET,
    secrets: Secrets | None = PW,
    clock: FakeClock | None = None,
    on_data: Callable[[bytes], None] | None = None,
) -> tuple[Session, Rec, FakeTransportFactory]:
    rec = Rec()
    factory = FakeTransportFactory(transport)
    session = Session(
        conn,
        secrets,
        factory,
        _accept,
        clock or FakeClock(),
        on_data or rec.on_data,
        rec.on_state,
    )
    return session, rec, factory


def _wait(cond: Callable[[], bool], timeout: float = 2.0) -> None:
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def test_telnet_auto_login() -> None:
    t = FakeTransport([b"Username: ", b"Password: ", b"\r\nSW1>"])
    session, rec, factory = make(t)
    session.run(80, 24)
    assert rec.states == [
        (S.CONNECTING, None),
        (S.AUTHENTICATING, None),
        (S.CONNECTED, None),
        (S.CLOSED, None),
    ]
    assert t.writes == [b"admin\r", b"pw\r"]
    assert rec.data == b"Username: Password: \r\nSW1>"
    assert t.opened_with == (80, 24)
    assert factory.calls == [(TELNET, PW)]
    assert session.state is S.CLOSED


def test_auto_login_off() -> None:
    conn = dataclasses.replace(TELNET, login=LoginProfile(auto_login=False))
    t = FakeTransport([b"Username: "])
    session, rec, _ = make(t, conn)
    session.run(80, 24)
    assert rec.names == [S.CONNECTING, S.CONNECTED, S.CLOSED]
    assert t.writes == []


def test_ssh_connects_directly() -> None:
    session, rec, _ = make(FakeTransport([b"SW2>"]), SSH)
    session.run(80, 24)
    assert rec.names == [S.CONNECTING, S.CONNECTED, S.CLOSED]


def test_gave_up_reports_reason() -> None:
    t = FakeTransport([b"Username: ", b"Password: ", b"Password: "])
    session, rec, _ = make(t)
    session.run(80, 24)
    assert (S.CONNECTED, "Şifre reddedildi") in rec.states
    assert t.writes == [b"admin\r", b"pw\r"]


def test_user_typing_cancels_auto_login() -> None:
    t = FakeTransport([b"banner\r\n", b"Username: "])
    holder: list[Session] = []

    def on_data(data: bytes) -> None:
        if data == b"banner\r\n":
            holder[0].write(b"x")

    session, rec, _ = make(t, on_data=on_data)
    holder.append(session)
    session.run(80, 24)
    assert t.writes == [b"x"]
    assert rec.names == [S.CONNECTING, S.AUTHENTICATING, S.CONNECTED, S.CLOSED]


def test_open_failure() -> None:
    err = TransportError("Bağlantı reddedildi: h:23")
    session, rec, _ = make(FakeTransport(open_error=err))
    session.run(80, 24)
    assert rec.states == [(S.CONNECTING, None), (S.FAILED, "Bağlantı reddedildi: h:23")]
    assert session.last_error is err
    assert session.state is S.FAILED


def test_read_failure() -> None:
    session, rec, _ = make(FakeTransport([b"SW2>", TransportError("Bağlantı koptu")]), SSH)
    session.run(80, 24)
    assert rec.states[-1] == (S.FAILED, "Bağlantı koptu")


def test_utf8_split_prompt() -> None:
    conn = dataclasses.replace(TELNET, login=LoginProfile(username_prompt=r"Kullanıcı adı:\s*$"))
    raw = "Kullanıcı adı: ".encode()
    cut = raw.index("ı".encode()) + 1  # inside the 2-byte "ı"
    t = FakeTransport([raw[:cut], raw[cut:]])
    session, rec, _ = make(t, conn)
    session.run(80, 24)
    assert rec.data == raw
    assert t.writes == [b"admin\r"]


def test_start_close_and_resize() -> None:
    t = FakeTransport(close_when_done=False)
    conn = dataclasses.replace(TELNET, login=LoginProfile(auto_login=False))
    session, rec, _ = make(t, conn)
    session.start(80, 24)
    _wait(lambda: S.CONNECTED in rec.names)
    session.resize(100, 30)
    assert t.resizes == [(100, 30)]
    session.write(b"show ver\r")
    assert t.writes == [b"show ver\r"]
    session.close()
    _wait(lambda: S.CLOSED in rec.names, timeout=1.0)
    session.close()
    time.sleep(0.2)
    assert rec.names.count(S.CLOSED) == 1
    assert t.closed and session.state is S.CLOSED


def test_auto_login_timeout() -> None:
    clock = FakeClock()
    t = FakeTransport([b"banner"], close_when_done=False)
    session, rec, _ = make(t, clock=clock)
    session.start(80, 24)
    _wait(lambda: rec.data == b"banner")
    clock.advance(11)
    _wait(lambda: (S.CONNECTED, "Otomatik giriş zaman aşımına uğradı") in rec.states)
    session.close()


def test_write_before_open_is_ignored() -> None:
    session, _, _ = make(FakeTransport())
    session.write(b"x")
    session.resize(1, 1)
