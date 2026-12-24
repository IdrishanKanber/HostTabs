from __future__ import annotations

import threading
import time
from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from hosttabs.application.ports import EmulatorFactory, TerminalEmulator
from hosttabs.application.session import Session
from hosttabs.application.session_sender import SessionSender
from hosttabs.domain.errors import (
    AuthenticationFailed,
    ConnectCancelled,
    HostKeyChanged,
    HostTabsError,
)
from hosttabs.domain.models import Connection, SessionState, Settings
from hosttabs.ui.dialogs.host_key import show_host_key_changed
from hosttabs.ui.terminal_widget import TerminalWidget

_LIMIT = 1024 * 1024
_MakeSession = Callable[
    [Callable[[bytes], None], Callable[[SessionState, str | None], None]], Session
]


class _Link:
    """Keep worker notifications and shutdown ordered for one session."""

    def __init__(self, tab: SessionTab) -> None:
        self._ready = tab._data.emit
        self._state = tab._state.emit
        self._error = tab._error.emit
        self._condition = threading.Condition()
        self._buffer = bytearray()
        self._closed = False

    def data(self, data: bytes) -> None:
        offset = 0
        with self._condition:
            while offset < len(data):
                self._condition.wait_for(lambda: self._closed or len(self._buffer) < _LIMIT)
                if self._closed:
                    return
                empty = not self._buffer
                end = min(len(data), offset + _LIMIT - len(self._buffer))
                self._buffer.extend(data[offset:end])
                offset = end
                if empty:
                    self._ready(self)

    def take(self) -> bytes:
        with self._condition:
            piece = bytes(self._buffer[:4096])
            del self._buffer[:4096]
            self._condition.notify_all()
            return piece

    def pending(self) -> bool:
        with self._condition:
            return bool(self._buffer)

    def state(self, state: SessionState, message: str | None = None) -> None:
        with self._condition:
            if not self._closed:
                self._state(self, state, message)

    def error(self, message: str) -> None:
        with self._condition:
            if not self._closed:
                self._error(self, message)

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._buffer.clear()
            self._condition.notify_all()


class SessionTab(QWidget):
    state_changed = Signal(object)
    login_refused = Signal()
    _data = Signal(object)
    _state = Signal(object, object, object)
    _error = Signal(object, str)

    def __init__(
        self,
        connection: Connection,
        make_session: _MakeSession,
        emulator_factory: EmulatorFactory,
        settings: Settings,
        forget_host_key: Callable[[str, int], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.connection = connection
        self.state = SessionState.CLOSED
        self._make_session = make_session
        self._factory = emulator_factory
        self._forget_host_key = forget_host_key
        self._link: _Link | None = None
        self._session: Session | None = None
        self._sender: SessionSender | None = None
        self._emulator: TerminalEmulator | None = None
        self._history = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self._info = QLabel("Bağlantı kapandı")
        self._info.setObjectName("info")
        self._info.setTextFormat(Qt.TextFormat.PlainText)
        self._info.setWordWrap(True)
        self._reconnect = QPushButton("Yeniden bağlan")
        self._reconnect.setObjectName("reconnect")
        self._reconnect.clicked.connect(self.start)
        # Keep the height of the bar, so that the terminal never changes its size.
        policy = self._reconnect.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._reconnect.setSizePolicy(policy)
        bar.addWidget(self._info, 1)
        bar.addWidget(self._reconnect)
        layout.addLayout(bar)
        self._terminal = TerminalWidget()
        layout.addWidget(self._terminal, 1)
        self.setFocusProxy(self._terminal)
        self.apply_settings(settings)
        self._terminal.data_typed.connect(self._write)
        self._terminal.scroll_requested.connect(self._scroll)
        self._terminal.size_changed.connect(self._resize)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._drain)
        queued = Qt.ConnectionType.QueuedConnection
        self._data.connect(self._schedule, queued)
        self._state.connect(self._on_state, queued)
        self._error.connect(self._on_error, queued)

    def apply_settings(self, settings: Settings) -> None:
        self._terminal.set_font(settings.font_family, settings.font_size)
        self._terminal.set_backspace_ctrl_h(settings.backspace_sends_ctrl_h)

    def start(self) -> None:
        self.close_session()
        self._size = self._known_size = self._terminal.grid_size()
        self._emulator = self._factory(*self._size)
        self._draw()
        link = _Link(self)
        self._link = link
        try:
            session = self._make_session(link.data, link.state)
        except HostTabsError as error:
            link.close()
            self._link = None
            state = (
                SessionState.CLOSED if isinstance(error, ConnectCancelled) else SessionState.FAILED
            )
            self._show_state(state, str(error))
            return
        self._session = session
        self._sender = SessionSender(session, link.error)
        self._show_state(SessionState.CONNECTING)
        session.start(*self._size)

    def close_session(self) -> None:
        if self._session is None:
            return
        self._timer.stop()
        if self._link:
            self._link.close()
            self._link = None
        if self._sender:
            self._sender.close()
            self._sender = None
        self._session.close()
        self._session = None
        self._show_state(SessionState.CLOSED)

    def is_connected(self) -> bool:
        return self.state in (SessionState.AUTHENTICATING, SessionState.CONNECTED)

    def _show_state(self, state: SessionState, message: str | None = None) -> None:
        self.state = state
        texts = {
            SessionState.CONNECTING: "Bağlanıyor…",
            SessionState.AUTHENTICATING: "Kimlik doğrulanıyor…",
            SessionState.CONNECTED: f"Bağlı · {message}" if message else "Bağlı",
            SessionState.CLOSED: message or "Bağlantı kapandı",
            SessionState.FAILED: f"Hata: {message or 'Bağlantı hatası'}",
        }
        self._info.setText(texts[state])
        self._reconnect.setVisible(state in (SessionState.CLOSED, SessionState.FAILED))
        self.state_changed.emit(state)

    def _on_error(self, link: _Link, message: str) -> None:
        if link is self._link:
            self._info.setText(f"Hata: {message}")

    def _on_state(self, link: _Link, state: SessionState, message: str | None) -> None:
        if link is not self._link:
            return
        self._show_state(state, message)
        if self.is_connected():
            self._send_size()
        if state is SessionState.FAILED and self._session:
            error = self._session.last_error
            if isinstance(error, AuthenticationFailed):
                self.login_refused.emit()
                return
            if (
                isinstance(error, HostKeyChanged)
                and show_host_key_changed(self, error)
                and link is self._link
            ):
                try:
                    self._forget_host_key(error.host, error.port)
                except HostTabsError as exc:
                    self._on_error(link, str(exc))
                else:
                    self._info.setText("Eski anahtar silindi. Yeniden bağlanabilirsiniz.")

    def _schedule(self, link: _Link) -> None:
        if link is self._link and not self._timer.isActive() and link.pending():
            self._timer.start()

    def _drain(self) -> None:
        link = self._link
        if link is None or self._emulator is None:
            return
        deadline = time.monotonic() + 0.015
        while piece := link.take():
            self._emulator.feed(piece)
            if time.monotonic() >= deadline:
                break
        self._draw()
        self._schedule(link)

    def _draw(self) -> None:
        if self._emulator:
            snapshot = self._emulator.snapshot()
            self._history = snapshot.in_history
            self._terminal.set_snapshot(snapshot)

    def _scroll(self, lines: int) -> None:
        if self._emulator:
            self._emulator.scroll_history(lines)
            self._draw()

    def _write(self, data: bytes) -> None:
        if self._history and self._emulator:
            self._emulator.reset_scroll()
            self._draw()
        if self._sender:
            self._sender.write(data)

    def _resize(self, cols: int, rows: int) -> None:
        if self._emulator and (cols, rows) != self._size:
            self._size = (cols, rows)
            self._emulator.resize(cols, rows)
            self._draw()
            self._send_size()

    def _send_size(self) -> None:
        # During connection setup only the latest grid matters.
        if self._sender and self.is_connected() and self._size != self._known_size:
            self._sender.resize(*self._size)
            self._known_size = self._size
