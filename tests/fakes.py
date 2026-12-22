"""In-memory fakes of the application ports, shared by all tests. Do not edit."""

from __future__ import annotations

import time
from collections.abc import Iterable

from termdeck.domain.errors import (
    StorageError,
    TransportClosed,
    TransportError,
    ValidationError,
    VaultLocked,
    WrongMasterPassword,
)
from termdeck.domain.models import Connection, HostKey, Library, Secrets, Settings
from termdeck.domain.screen import Cell, ScreenSnapshot


class FakeRepository:
    def __init__(self, library: Library | None = None) -> None:
        self.library = library or Library()
        self.loads = 0
        self.saves = 0

    def load(self) -> Library:
        self.loads += 1
        return self.library

    def save(self, library: Library) -> None:
        self.saves += 1
        self.library = library


class FakeSettingsRepository:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.saves = 0

    def load(self) -> Settings:
        return self.settings

    def save(self, settings: Settings) -> None:
        self.saves += 1
        self.settings = settings


class FakeVault:
    def __init__(self, master: str | None = None, unlocked: bool = False) -> None:
        self.master = master
        self.unlocked = unlocked and master is not None
        self.data: dict[str, Secrets] = {}

    def exists(self) -> bool:
        return self.master is not None

    def create(self, master_password: str) -> None:
        if self.master is not None:
            raise StorageError("exists")
        if len(master_password) < 8:
            raise ValidationError("master_password", "Ana parola en az 8 karakter olmalı")
        self.master = master_password
        self.unlocked = True

    def unlock(self, master_password: str) -> None:
        if master_password != self.master:
            raise WrongMasterPassword("Ana parola yanlış")
        self.unlocked = True

    def lock(self) -> None:
        self.unlocked = False

    def is_unlocked(self) -> bool:
        return self.unlocked

    def _check(self) -> None:
        if not self.unlocked:
            raise VaultLocked("Kasa kilitli")

    def get(self, connection_id: str) -> Secrets | None:
        self._check()
        return self.data.get(connection_id)

    def put(self, connection_id: str, secrets: Secrets) -> None:
        self._check()
        if secrets.is_empty():
            self.data.pop(connection_id, None)
        else:
            self.data[connection_id] = secrets

    def delete(self, connection_id: str) -> None:
        self._check()
        self.data.pop(connection_id, None)

    def change_master_password(self, old: str, new: str) -> None:
        if old != self.master:
            raise WrongMasterPassword("Ana parola yanlış")
        self.master = new


class FakeTransport:
    """Scripted transport. `script` items are returned by read() in order;
    an Exception item is raised instead. When the script is exhausted, read()
    returns b"" (or raises TransportClosed if close_when_done)."""

    def __init__(
        self,
        script: Iterable[bytes | Exception] = (),
        open_error: TransportError | None = None,
        close_when_done: bool = True,
    ) -> None:
        self.script = list(script)
        self.open_error = open_error
        self.close_when_done = close_when_done
        self.opened_with: tuple[int, int] | None = None
        self.writes: list[bytes] = []
        self.resizes: list[tuple[int, int]] = []
        self.closed = False

    def open(self, cols: int, rows: int) -> None:
        if self.open_error is not None:
            raise self.open_error
        self.opened_with = (cols, rows)

    def read(self, timeout: float) -> bytes:
        if self.closed:
            raise TransportClosed("closed")
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if self.close_when_done:
            raise TransportClosed("closed")
        time.sleep(min(timeout, 0.01))
        return b""

    def write(self, data: bytes) -> None:
        self.writes.append(data)

    def resize(self, cols: int, rows: int) -> None:
        self.resizes.append((cols, rows))

    def close(self) -> None:
        self.closed = True

    @property
    def written(self) -> bytes:
        return b"".join(self.writes)


class FakeTransportFactory:
    def __init__(self, transport: FakeTransport | None = None) -> None:
        self.transport = transport or FakeTransport()
        self.calls: list[tuple[Connection, Secrets | None]] = []

    def create(
        self, connection: Connection, secrets: Secrets | None, host_key_check: object
    ) -> FakeTransport:
        self.calls.append((connection, secrets))
        return self.transport


class FakeHostKeyStore:
    def __init__(self) -> None:
        self.keys: dict[tuple[str, int], HostKey] = {}

    def lookup(self, host: str, port: int) -> HostKey | None:
        return self.keys.get((host, port))

    def remember(self, host: str, port: int, key: HostKey) -> None:
        self.keys[(host, port)] = key

    def forget(self, host: str, port: int) -> None:
        self.keys.pop((host, port), None)


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeEmulator:
    """Keeps raw bytes; snapshot shows them as one line."""

    def __init__(self, cols: int = 80, rows: int = 24) -> None:
        self.cols, self.rows = cols, rows
        self.fed = b""
        self.scrolled = 0

    def feed(self, data: bytes) -> None:
        self.fed += data

    def resize(self, cols: int, rows: int) -> None:
        self.cols, self.rows = cols, rows

    def snapshot(self) -> ScreenSnapshot:
        text = self.fed.decode("utf-8", "replace").replace("\r", "").split("\n")[-1]
        row = tuple(Cell(ch) for ch in text[: self.cols].ljust(self.cols))
        blank = tuple(Cell() for _ in range(self.cols))
        lines = (row,) + tuple(blank for _ in range(self.rows - 1))
        return ScreenSnapshot(
            cols=self.cols,
            rows=self.rows,
            lines=lines,
            cursor_x=0,
            cursor_y=0,
            cursor_visible=True,
            app_cursor=False,
            dirty=frozenset(range(self.rows)),
            in_history=self.scrolled != 0,
        )

    def scroll_history(self, lines: int) -> None:
        self.scrolled += lines

    def reset_scroll(self) -> None:
        self.scrolled = 0


class FakeFile(FakeVault):
    """One encrypted file: connections, secrets and host keys behind one password."""

    def __init__(self, master: str | None = None) -> None:
        super().__init__(master)
        self.library = Library()
        self.hosts = FakeHostKeyStore()

    def load(self) -> Library:
        self._check()
        return self.library

    def save(self, library: Library) -> None:
        self._check()
        self.library = library
        ids = {c.id for c in library.connections}
        self.data = {id: secrets for id, secrets in self.data.items() if id in ids}

    def lookup(self, host: str, port: int) -> HostKey | None:
        return self.hosts.lookup(host, port)

    def remember(self, host: str, port: int, key: HostKey) -> None:
        self.hosts.remember(host, port, key)

    def forget(self, host: str, port: int) -> None:
        self.hosts.forget(host, port)
