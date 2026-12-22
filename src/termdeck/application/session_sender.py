from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from typing import Protocol

from termdeck.domain.errors import TransportClosed, TransportError


class _Session(Protocol):
    def write(self, data: bytes) -> None: ...
    def resize(self, cols: int, rows: int) -> None: ...


class SessionSender:
    def __init__(self, session: _Session, on_error: Callable[[str], None]) -> None:
        self._session = session
        self._on_error = on_error
        self._pending: deque[bytes | tuple[int, int]] = deque()
        self._ready = threading.Condition()
        self._closed = False
        threading.Thread(target=self._run, daemon=True).start()

    def write(self, data: bytes) -> None:
        self._enqueue(data)

    def resize(self, cols: int, rows: int) -> None:
        self._enqueue((cols, rows))

    def _enqueue(self, item: bytes | tuple[int, int]) -> None:
        with self._ready:
            if not self._closed:
                self._pending.append(item)
                self._ready.notify()

    def close(self) -> None:
        with self._ready:
            self._closed = True
            self._pending.clear()
            self._ready.notify()

    def _run(self) -> None:
        while True:
            with self._ready:
                self._ready.wait_for(lambda: self._closed or bool(self._pending))
                if self._closed:
                    return
                item = self._pending.popleft()
            try:
                if isinstance(item, bytes):
                    self._session.write(item)
                else:
                    self._session.resize(*item)
            except TransportClosed:
                continue
            except TransportError as error:
                with self._ready:
                    if self._closed:
                        return
                    self._pending.clear()
                self._on_error(str(error))
