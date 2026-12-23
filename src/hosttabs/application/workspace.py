from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from hosttabs.application.connection_service import ConnectionService
from hosttabs.application.group_service import GroupService
from hosttabs.application.ports import Clock, ConnectionRepository, HostKeyStore, SecretVault
from hosttabs.domain.errors import VaultLocked


class FileStore(ConnectionRepository, SecretVault, HostKeyStore, Protocol):
    pass


class OpenFile:
    def __init__(
        self, path: Path, store: FileStore, touch: Callable[[], None], notify: Callable[[], None]
    ) -> None:
        self.path = path
        self.name = path.stem
        self._store = store
        self._touch = touch
        self._notify = notify
        self._connections: ConnectionService | None = None
        self._groups: GroupService | None = None
        if store.is_unlocked():
            self._attach()

    def _attach(self) -> None:
        self._connections = ConnectionService(self._store, self._store)
        self._groups = GroupService(self._connections)
        self._touch()

    @property
    def host_keys(self) -> HostKeyStore:
        return self._store

    @property
    def connections(self) -> ConnectionService:
        if self._connections is None:
            raise VaultLocked("Dosya kilitli")
        return self._connections

    @property
    def groups(self) -> GroupService:
        if self._groups is None:
            raise VaultLocked("Dosya kilitli")
        return self._groups

    def is_unlocked(self) -> bool:
        return self._store.is_unlocked()

    def unlock(self, password: str) -> None:
        was_open = self.is_unlocked()
        self._lock()
        try:
            self._store.unlock(password)
            self._attach()
        finally:
            if was_open != self.is_unlocked():
                self._notify()

    def _lock(self) -> None:
        self._store.lock()
        self._connections = None
        self._groups = None

    def lock(self) -> None:
        if self.is_unlocked():
            self._lock()
            self._notify()

    def change_password(self, old: str, new: str) -> None:
        self._store.change_master_password(old, new)


class Workspace:
    def __init__(
        self, open_store: Callable[[Path], FileStore], clock: Clock, auto_lock_minutes: int
    ) -> None:
        self._open_store = open_store
        self._clock = clock
        self._minutes = auto_lock_minutes
        self._files: list[OpenFile] = []
        self._listeners: list[Callable[[], None]] = []
        self.touch()

    @property
    def files(self) -> tuple[OpenFile, ...]:
        return tuple(self._files)

    def add_listener(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def _notify(self) -> None:
        for fn in tuple(self._listeners):
            fn()

    def _add(self, path: Path, store: FileStore) -> OpenFile:
        file = OpenFile(path, store, self.touch, self._notify)
        self._files.append(file)
        self._notify()
        return file

    def create(self, path: Path, password: str) -> OpenFile:
        path = path.resolve()
        store = self._open_store(path)
        store.create(password)
        return self._add(path, store)

    def open(self, path: Path) -> OpenFile:
        path = path.resolve()
        for file in self._files:
            try:
                if file.path == path or file.path.samefile(path):
                    return file
            except OSError:
                continue
        store = self._open_store(path)
        store.lock()
        return self._add(path, store)

    def close(self, file: OpenFile) -> None:
        if file in self._files:
            file._lock()
            self._files.remove(file)
            self._notify()

    def lock_all(self) -> None:
        changed = False
        for file in self._files:
            if file.is_unlocked():
                file._lock()
                changed = True
        if changed:
            self._notify()

    def touch(self) -> None:
        self._last_activity = self._clock.monotonic()

    def set_auto_lock_minutes(self, m: int) -> None:
        self._minutes = m

    def check_idle(self) -> bool:
        if not self._minutes or self._clock.monotonic() - self._last_activity < 60 * self._minutes:
            return False
        if not any(file.is_unlocked() for file in self._files):
            return False
        self.lock_all()
        return True
