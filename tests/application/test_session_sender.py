from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator

import pytest

from hosttabs.application.session_sender import SessionSender
from hosttabs.domain.errors import TransportClosed, TransportError


class SlowSession:
    """Records the calls. `gate` blocks them, like a device that does not read."""

    def __init__(self) -> None:
        self.calls: list[object] = []
        self.gate = threading.Event()
        self.gate.set()
        self.entered = threading.Event()
        self.error: Exception | None = None

    def _call(self, call: object) -> None:
        self.entered.set()
        assert self.gate.wait(5)
        self.calls.append(call)
        if self.error is not None:
            raise self.error

    def write(self, data: bytes) -> None:
        self._call(data)

    def resize(self, cols: int, rows: int) -> None:
        self._call((cols, rows))


@pytest.fixture
def session() -> SlowSession:
    return SlowSession()


@pytest.fixture
def errors() -> list[str]:
    return []


@pytest.fixture
def sender(session: SlowSession, errors: list[str]) -> Iterator[SessionSender]:
    sender = SessionSender(session, errors.append)
    yield sender
    session.gate.set()
    sender.close()


def wait(condition: Callable[[], bool]) -> None:
    end = time.monotonic() + 3
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def test_order(session: SlowSession, sender: SessionSender) -> None:
    sender.write(b"a")
    sender.resize(100, 30)
    sender.write(b"b")
    wait(lambda: len(session.calls) == 3)
    assert session.calls == [b"a", (100, 30), b"b"]


def test_caller_never_waits_for_the_device(session: SlowSession, sender: SessionSender) -> None:
    session.gate.clear()
    start = time.monotonic()
    for _ in range(100):
        sender.write(b"x")
        sender.resize(80, 24)
    assert time.monotonic() - start < 1
    assert session.calls == []
    session.gate.set()
    wait(lambda: len(session.calls) == 200)


def test_error_is_reported_and_the_rest_is_dropped(
    session: SlowSession, sender: SessionSender, errors: list[str]
) -> None:
    # Otherwise every waiting key would block for the full timeout again.
    session.gate.clear()
    session.error = TransportError("Seri porta yazılamadı")
    sender.write(b"a")
    assert session.entered.wait(3)
    sender.write(b"b")
    sender.write(b"c")
    session.gate.set()
    wait(lambda: errors == ["Seri porta yazılamadı"])
    session.error = None
    sender.write(b"d")  # still usable
    wait(lambda: len(session.calls) == 2)
    assert session.calls == [b"a", b"d"]


def test_closed_transport_is_not_an_error(
    session: SlowSession, sender: SessionSender, errors: list[str]
) -> None:
    session.error = TransportClosed("Bağlantı kapandı")
    sender.write(b"a")  # the read loop reports the end of the connection
    session.error = TransportClosed("Bağlantı kapandı")
    wait(lambda: session.calls == [b"a"])
    time.sleep(0.05)
    assert errors == []


def test_close_drops_waiting_data_without_blocking(session: SlowSession) -> None:
    before = set(threading.enumerate())
    sender = SessionSender(session, lambda message: None)
    [worker] = set(threading.enumerate()) - before
    session.gate.clear()
    sender.write(b"a")
    assert session.entered.wait(3)
    sender.write(b"b")
    start = time.monotonic()
    sender.close()
    sender.close()
    sender.write(b"c")
    assert time.monotonic() - start < 1
    session.gate.set()
    worker.join(3)
    assert not worker.is_alive()
    assert session.calls == [b"a"]


def test_no_error_after_close(session: SlowSession, errors: list[str]) -> None:
    before = set(threading.enumerate())
    sender = SessionSender(session, errors.append)
    [worker] = set(threading.enumerate()) - before
    session.gate.clear()
    session.error = TransportError("x")
    sender.write(b"a")
    assert session.entered.wait(3)
    sender.close()
    session.gate.set()
    worker.join(3)
    assert not worker.is_alive()
    assert errors == []
