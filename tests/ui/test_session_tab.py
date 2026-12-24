from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest
import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

import hosttabs.ui.session_tab as module
from hosttabs.application.session import Session
from hosttabs.domain.errors import (
    AuthenticationFailed,
    ConnectCancelled,
    HostKeyChanged,
    TransportError,
    VaultLocked,
)
from hosttabs.domain.models import Connection, LoginProfile, Protocol, SessionState, Settings
from hosttabs.ui.session_tab import SessionTab
from hosttabs.ui.terminal_widget import TerminalWidget
from tests.fakes import FakeClock, FakeEmulator, FakeTransport, FakeTransportFactory

S = SessionState
SW1 = Connection("1", "SW1", Protocol.SSH, host="10.0.0.1", login=LoginProfile(auto_login=False))
CHANGED = HostKeyChanged("10.0.0.1", 22, "SHA256:old", "SHA256:new")


class ScriptedSession:
    """The test plays the worker thread through `on_data` and `on_state`."""

    def __init__(
        self,
        on_data: Callable[[bytes], None],
        on_state: Callable[[SessionState, str | None], None],
    ) -> None:
        self.on_data = on_data
        self.on_state = on_state
        self.last_error: TransportError | None = None
        self.started: list[tuple[int, int]] = []
        self.sent: list[object] = []
        self.closed = 0

    def start(self, cols: int, rows: int) -> None:
        self.started.append((cols, rows))

    def write(self, data: bytes) -> None:
        self.sent.append(data)

    def resize(self, cols: int, rows: int) -> None:
        self.sent.append((cols, rows))

    def close(self) -> None:
        self.closed += 1


class Emulator(FakeEmulator):
    """Counts the work and remembers the size of every piece."""

    delay = 0.0

    def __init__(self, cols: int, rows: int) -> None:
        super().__init__(cols, rows)
        self.pieces: list[bytes] = []
        self.snapshots = 0
        self.threads: set[threading.Thread] = set()

    def feed(self, data: bytes) -> None:
        self.threads.add(threading.current_thread())
        self.pieces.append(data)
        self.fed = (self.fed + data)[-200:]
        if self.delay:
            time.sleep(self.delay)

    @property
    def received(self) -> bytes:
        return b"".join(self.pieces)

    def snapshot(self):  # type: ignore[no-untyped-def]
        self.snapshots += 1
        return super().snapshot()


class Bench:
    def __init__(self, qtbot: QtBot) -> None:
        self.qtbot = qtbot
        self.sessions: list[ScriptedSession] = []
        self.emulators: list[Emulator] = []
        self.forgotten: list[tuple[str, int]] = []
        self.states: list[object] = []
        self.error: Exception | None = None
        self.window = QWidget()
        qtbot.addWidget(self.window)
        self.window.resize(900, 600)
        self.tab = SessionTab(
            SW1,
            self.make_session,  # type: ignore[arg-type]
            self.make_emulator,
            Settings(),
            lambda host, port: self.forgotten.append((host, port)),
            parent=self.window,
        )
        self.tab.resize(800, 500)
        self.tab.state_changed.connect(self.states.append)

    def make_session(
        self,
        on_data: Callable[[bytes], None],
        on_state: Callable[[SessionState, str | None], None],
    ) -> ScriptedSession:
        if self.error is not None:
            raise self.error
        self.sessions.append(ScriptedSession(on_data, on_state))
        return self.sessions[-1]

    def make_emulator(self, cols: int, rows: int) -> Emulator:
        self.emulators.append(Emulator(cols, rows))
        return self.emulators[-1]

    def start(self) -> None:
        with self.qtbot.waitExposed(self.window):
            self.window.show()
        self.qtbot.wait(150)  # the terminal has reported its first size
        self.tab.start()

    @property
    def session(self) -> ScriptedSession:
        return self.sessions[-1]

    @property
    def emulator(self) -> Emulator:
        return self.emulators[-1]

    @property
    def terminal(self) -> TerminalWidget:
        found = self.tab.findChild(TerminalWidget)
        assert found is not None
        return found

    @property
    def info(self) -> str:
        label = self.tab.findChild(QLabel, "info")
        assert label is not None
        assert label.textFormat() == Qt.TextFormat.PlainText
        return label.text()

    @property
    def reconnect(self) -> QPushButton:
        button = self.tab.findChild(QPushButton, "reconnect")
        assert button is not None
        return button

    def state(self, state: SessionState, message: str | None = None) -> None:
        self.session.on_state(state, message)
        self.qtbot.waitUntil(lambda: self.tab.state is state, timeout=2000)

    def wait(self, condition: Callable[[], bool], timeout: int = 5000) -> None:
        self.qtbot.waitUntil(condition, timeout=timeout)


@pytest.fixture
def bench(qtbot: QtBot) -> Bench:
    return Bench(qtbot)


@pytest.fixture
def started(bench: Bench) -> Bench:
    bench.start()
    return bench


def in_thread(work: Callable[[], None]) -> threading.Thread:
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


# --- with a real session ---


def test_with_a_real_session(qtbot: QtBot) -> None:
    transport = FakeTransport([b"SW1#"], close_when_done=False)
    emulators: list[FakeEmulator] = []

    def make_emulator(cols: int, rows: int) -> FakeEmulator:
        emulators.append(FakeEmulator(cols, rows))
        return emulators[-1]

    tab = SessionTab(
        SW1,
        lambda on_data, on_state: Session(
            SW1,
            None,
            FakeTransportFactory(transport),
            lambda *args: True,
            FakeClock(),
            on_data,
            on_state,
        ),
        make_emulator,
        Settings(),
        lambda host, port: None,
    )
    qtbot.addWidget(tab)
    with qtbot.waitExposed(tab):
        tab.show()
    tab.start()
    qtbot.waitUntil(lambda: tab.is_connected() and emulators[0].fed == b"SW1#")
    terminal = tab.findChild(TerminalWidget)
    assert terminal is not None
    qtbot.keyClicks(terminal, "sh")
    qtbot.waitUntil(lambda: transport.written == b"sh")
    tab.close_session()
    assert not tab.is_connected()
    qtbot.waitUntil(lambda: transport.closed)


# --- start and state ---


def test_start(started: Bench) -> None:
    size = started.terminal.grid_size()
    assert started.session.started == [size]
    assert (started.emulator.cols, started.emulator.rows) == size
    assert started.tab.connection is SW1
    assert started.info == "Bağlanıyor…"
    assert started.reconnect.isHidden()
    assert started.tab.focusProxy() is started.terminal


@pytest.mark.parametrize(
    ("state", "message", "text", "connected", "can_reconnect"),
    [
        (S.CONNECTING, None, "Bağlanıyor…", False, False),
        (S.AUTHENTICATING, None, "Kimlik doğrulanıyor…", True, False),
        (S.CONNECTED, None, "Bağlı", True, False),
        (S.CONNECTED, "Şifre reddedildi", "Bağlı · Şifre reddedildi", True, False),
        (S.CLOSED, None, "Bağlantı kapandı", False, True),
        (S.FAILED, "Bağlantı <b>reddedildi</b>", "Hata: Bağlantı <b>reddedildi</b>", False, True),
    ],
)
def test_states(
    started: Bench,
    state: SessionState,
    message: str | None,
    text: str,
    connected: bool,
    can_reconnect: bool,
) -> None:
    started.states.clear()
    started.session.on_state(state, message)
    started.wait(lambda: bool(started.states))
    assert started.states == [state]
    assert started.states[0] is state
    assert started.tab.state is state
    assert started.info == text
    assert started.tab.is_connected() is connected
    assert started.reconnect.isHidden() is not can_reconnect


def test_callbacks_only_touch_the_gui_later(started: Bench) -> None:
    # They run in the worker thread; widgets may only be used in the GUI thread.
    started.session.on_state(S.CONNECTED, None)
    started.session.on_data(b"x")
    assert started.info == "Bağlanıyor…"
    assert started.emulator.pieces == []


def test_error_while_creating_the_session(bench: Bench) -> None:
    bench.error = VaultLocked("Kasa kilitli")
    bench.start()
    assert bench.tab.state is S.FAILED
    assert bench.info == "Hata: Kasa kilitli"
    assert not bench.reconnect.isHidden()
    bench.error = None
    bench.qtbot.mouseClick(bench.reconnect, Qt.MouseButton.LeftButton)
    assert len(bench.sessions) == 1
    assert bench.info == "Bağlanıyor…"


def test_cancelled_by_the_user(bench: Bench) -> None:
    bench.error = ConnectCancelled("Bağlantıdan vazgeçildi")
    bench.start()
    assert bench.tab.state is S.CLOSED  # not an error
    assert bench.info == "Bağlantıdan vazgeçildi"
    assert not bench.reconnect.isHidden()


# --- refused login ---


def test_refused_login(started: Bench) -> None:
    refused: list[object] = []
    started.tab.login_refused.connect(lambda: refused.append(started.tab.state))
    started.session.last_error = AuthenticationFailed("Kimlik doğrulama başarısız")
    started.state(S.FAILED, "Kimlik doğrulama başarısız")
    started.wait(lambda: bool(refused))
    assert refused == [S.FAILED]
    assert started.info == "Hata: Kimlik doğrulama başarısız"
    assert len(started.sessions) == 1  # never reconnects by itself


@pytest.mark.parametrize("error", [None, TransportError("Bağlantı reddedildi")])
def test_other_errors_are_not_a_refused_login(started: Bench, error: TransportError | None) -> None:
    refused: list[object] = []
    started.tab.login_refused.connect(lambda: refused.append(1))
    started.session.last_error = error
    started.state(S.FAILED, "x")
    started.wait(lambda: started.tab.state is S.FAILED)
    assert refused == []


# --- data ---


def test_data_reaches_the_terminal(started: Bench) -> None:
    before = started.terminal.grab().toImage()
    in_thread(lambda: started.session.on_data(b"SW1#"))
    started.wait(lambda: started.emulator.received == b"SW1#")
    assert started.emulator.threads == {threading.main_thread()}
    started.wait(lambda: started.terminal.grab().toImage() != before)


def test_many_small_chunks_are_drawn_together(started: Bench) -> None:
    before = started.emulator.snapshots
    for number in range(500):
        started.session.on_data(b"%d," % number)
    started.wait(lambda: started.emulator.received.endswith(b"499,"))
    assert started.emulator.received == b"".join(b"%d," % n for n in range(500))
    assert started.emulator.snapshots - before <= 5


def test_long_output_does_not_freeze_the_window(
    started: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Emulator, "delay", 0.002)
    size = 300 * 4096
    ticks: list[int] = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(5)
    in_thread(lambda: started.session.on_data(b"x" * size))
    started.wait(lambda: sum(map(len, started.emulator.pieces)) == size, timeout=20000)
    timer.stop()
    assert max(map(len, started.emulator.pieces)) <= 4096
    assert len(ticks) >= 10  # 0.6 s of work; other events must get their turn


def test_fast_device_has_to_wait(started: Bench) -> None:
    # Without a limit, endless output would fill the memory.
    chunk = b"x" * 65536
    sent: list[int] = []

    def produce() -> None:
        for number in range(100):
            started.session.on_data(chunk)
            sent.append(number)

    thread = in_thread(produce)
    time.sleep(0.4)  # the GUI thread is busy
    assert 1 <= len(sent) <= 40
    started.wait(lambda: not thread.is_alive(), timeout=20000)
    total = 100 * len(chunk)
    started.wait(lambda: sum(map(len, started.emulator.pieces)) == total, timeout=20000)


def test_output_before_the_end_is_still_shown(started: Bench) -> None:
    started.session.on_data(b"Connection closed by peer")
    started.state(S.CLOSED)
    started.wait(lambda: started.emulator.received == b"Connection closed by peer")


# --- input ---


def test_typing(started: Bench) -> None:
    started.state(S.CONNECTED)
    started.qtbot.keyClicks(started.terminal, "sh")
    started.wait(lambda: started.session.sent == [b"s", b"h"])


def test_slow_device_does_not_freeze_the_window(started: Bench) -> None:
    gate = threading.Event()
    started.session.write = lambda data: None if gate.wait(5) else None  # type: ignore[method-assign]
    started.state(S.CONNECTED)
    start = time.monotonic()
    started.qtbot.keyClicks(started.terminal, "show")
    started.tab.resize(600, 400)
    started.qtbot.wait(200)
    assert time.monotonic() - start < 2
    gate.set()


def test_write_error_is_shown(started: Bench) -> None:
    def write(data: bytes) -> None:
        raise TransportError("Seri porta yazılamadı")

    started.session.write = write  # type: ignore[method-assign]
    started.state(S.CONNECTED)
    started.qtbot.keyClicks(started.terminal, "x")
    started.wait(lambda: started.info == "Hata: Seri porta yazılamadı")
    assert started.tab.state is S.CONNECTED


def test_scroll_and_type(started: Bench) -> None:
    started.state(S.CONNECTED)
    before = started.emulator.snapshots
    started.terminal.scroll_requested.emit(-3)
    assert started.emulator.scrolled == -3
    assert started.emulator.snapshots > before
    started.qtbot.keyClicks(started.terminal, "x")
    assert started.emulator.scrolled == 0  # typing goes back to the bottom


# --- size ---


def test_resize(started: Bench) -> None:
    started.state(S.CONNECTED)
    started.session.sent.clear()
    started.tab.resize(500, 300)
    started.wait(lambda: bool(started.session.sent))
    size = started.terminal.grid_size()
    assert started.session.sent == [size]
    assert (started.emulator.cols, started.emulator.rows) == size


@pytest.mark.parametrize("state", [S.CONNECTED, S.AUTHENTICATING])
def test_resize_while_connecting_is_sent_later(started: Bench, state: SessionState) -> None:
    # A session ignores the size until the transport is open.
    started.tab.resize(500, 300)
    size = started.terminal.grid_size()
    started.wait(lambda: (started.emulator.cols, started.emulator.rows) == size)
    started.session.sent.clear()
    started.state(state)
    started.wait(lambda: started.session.sent == [size])


def test_reconnect_button_does_not_move_the_terminal(started: Bench) -> None:
    # Otherwise the device would get a new size at every reconnect.
    started.state(S.CONNECTED)
    started.qtbot.wait(50)
    before = started.terminal.geometry()
    started.state(S.CLOSED)
    assert not started.reconnect.isHidden()
    started.qtbot.wait(50)
    assert started.terminal.geometry() == before


# --- settings ---


def test_settings(bench: Bench) -> None:
    bench.start()
    bench.state(S.CONNECTED)
    cols, _ = bench.terminal.grid_size()
    bench.tab.apply_settings(Settings(font_size=30, backspace_sends_ctrl_h=True))
    assert bench.terminal.grid_size()[0] < cols
    bench.session.sent.clear()
    bench.qtbot.keyClick(bench.terminal, Qt.Key.Key_Backspace)
    bench.wait(lambda: b"\x08" in bench.session.sent)


# --- reconnect ---


def test_reconnect(started: Bench) -> None:
    started.session.on_data(b"old")
    started.state(S.CLOSED)
    old = started.session
    old.on_data(b"queued")  # still on its way to the GUI thread
    old.on_state(S.FAILED, "queued")
    started.reconnect.click()
    assert len(started.sessions) == 2
    assert len(started.emulators) == 2
    assert started.session.started == [started.terminal.grid_size()]
    assert started.info == "Bağlanıyor…"
    assert started.reconnect.isHidden()
    assert old.closed == 1
    # The old worker may still be busy; it must not disturb the new session.
    old.on_data(b"late")
    old.on_state(S.FAILED, "late")
    started.session.on_data(b"new")
    started.wait(lambda: started.emulator.received == b"new")
    started.qtbot.wait(50)
    assert started.tab.state is S.CONNECTING
    started.state(S.CONNECTED)
    started.qtbot.keyClicks(started.terminal, "x")
    started.wait(lambda: started.session.sent == [b"x"])
    assert old.sent == []


# --- changed host key ---


@pytest.mark.parametrize("forget", [True, False])
def test_changed_host_key(started: Bench, monkeypatch: pytest.MonkeyPatch, forget: bool) -> None:
    asked: list[tuple[object, object]] = []

    def show(parent: object, error: object) -> bool:
        asked.append((parent, error))
        return forget

    monkeypatch.setattr(module, "show_host_key_changed", show)
    started.session.last_error = CHANGED
    started.state(S.FAILED, str(CHANGED))
    started.wait(lambda: bool(asked))
    assert asked == [(started.tab, CHANGED)]
    assert started.forgotten == ([("10.0.0.1", 22)] if forget else [])
    expected = "Eski anahtar silindi. Yeniden bağlanabilirsiniz." if forget else f"Hata: {CHANGED}"
    assert started.info == expected
    assert len(started.sessions) == 1  # never reconnects by itself


def test_forget_can_fail(started: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    def forget(host: str, port: int) -> None:
        raise module.HostTabsError("Dosya yazılamadı")

    monkeypatch.setattr(module, "show_host_key_changed", lambda parent, error: True)
    monkeypatch.setattr(started.tab, "_forget_host_key", forget)
    started.session.last_error = CHANGED
    started.state(S.FAILED, "x")
    started.wait(lambda: started.info == "Hata: Dosya yazılamadı")


# --- close ---


def test_close_session(started: Bench) -> None:
    started.state(S.CONNECTED)
    started.states.clear()
    started.tab.close_session()
    started.tab.close_session()
    assert started.session.closed == 1
    assert started.tab.state is S.CLOSED
    assert not started.tab.is_connected()
    assert started.states == [S.CLOSED]


def test_close_before_start(bench: Bench) -> None:
    bench.tab.close_session()
    assert bench.sessions == []


def test_close_releases_a_waiting_worker(started: Bench) -> None:
    def produce() -> None:
        for _ in range(100):
            started.session.on_data(b"x" * 65536)

    thread = in_thread(produce)
    time.sleep(0.2)
    assert thread.is_alive()
    started.tab.close_session()
    thread.join(2)
    assert not thread.is_alive()


def test_worker_may_outlive_the_tab(started: Bench) -> None:
    session = started.session
    started.tab.close_session()
    shiboken6.delete(started.tab)
    session.on_data(b"late")
    session.on_state(S.CLOSED, None)
