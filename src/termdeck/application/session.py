from __future__ import annotations

import codecs
import threading
from collections.abc import Callable

from termdeck.application.autologin import AutoLogin
from termdeck.application.ports import Clock, HostKeyCallback, Transport, TransportFactory
from termdeck.domain.errors import TransportClosed, TransportError
from termdeck.domain.models import Connection, Protocol, Secrets, SessionState


class Session:
    def __init__(
        self,
        connection: Connection,
        secrets: Secrets | None,
        factory: TransportFactory,
        host_key_check: HostKeyCallback,
        clock: Clock,
        on_data: Callable[[bytes], None],
        on_state: Callable[[SessionState, str | None], None],
    ) -> None:
        self._connection = connection
        self._secrets = secrets
        self._factory = factory
        self._host_key_check = host_key_check
        self._clock = clock
        self._on_data = on_data
        self._on_state = on_state
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._transport: Transport | None = None
        self._login: AutoLogin | None = None
        self.state = SessionState.CLOSED
        self.last_error: TransportError | None = None

    def _emit(self, state: SessionState, message: str | None = None) -> None:
        self.state = state
        self._on_state(state, message)

    def start(self, cols: int, rows: int) -> None:
        threading.Thread(target=self.run, args=(cols, rows), daemon=True).start()

    def run(self, cols: int, rows: int) -> None:
        self._emit(SessionState.CONNECTING)
        try:
            transport = self._factory.create(self._connection, self._secrets, self._host_key_check)
            try:
                if not self._stop.is_set():
                    transport.open(cols, rows)
                    self._read_loop(transport)
            finally:
                with self._lock:
                    self._transport = None
                    self._login = None
                transport.close()
        except TransportClosed:
            pass
        except TransportError as error:
            self.last_error = error
            message = str(error)
            if self._secrets:
                for secret in (
                    self._secrets.password,
                    self._secrets.enable_secret,
                    self._secrets.key_passphrase,
                ):
                    if secret and secret in message:
                        message = "Bağlantı hatası"
                        break
            self._emit(SessionState.FAILED, message)
            return
        self._emit(SessionState.CLOSED)

    def _read_loop(self, transport: Transport) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        conn = self._connection
        login = AutoLogin(
            conn.login,
            conn.username,
            self._secrets,
            self._clock,
            skip_credentials=conn.protocol is Protocol.SSH,
        )
        with self._lock:
            if self._stop.is_set():
                return
            self._transport = transport
            self._login = login
        self._emit(SessionState.CONNECTED if login.finished else SessionState.AUTHENTICATING)
        while not self._stop.is_set():
            data = transport.read(0.1)
            if data:
                self._on_data(data)
            with self._lock:
                if self._stop.is_set():
                    return
                login.check_timeout()
                if data:
                    for reply in login.feed(decoder.decode(data)):
                        transport.write(reply)
            if self.state is SessionState.AUTHENTICATING and login.finished:
                self._emit(SessionState.CONNECTED, login.failure_reason)

    def write(self, data: bytes) -> None:
        with self._lock:
            if self._transport is not None and not self._stop.is_set():
                if self._login is not None:
                    self._login.cancel()
                self._transport.write(data)

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            if self._transport is not None and not self._stop.is_set():
                self._transport.resize(cols, rows)

    def close(self) -> None:
        self._stop.set()
