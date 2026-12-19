from __future__ import annotations

from collections.abc import Callable

from termdeck.application.ports import Clock, SecretVault


class VaultService:
    def __init__(self, vault: SecretVault, clock: Clock, auto_lock_minutes: int) -> None:
        self._vault = vault
        self._clock = clock
        self._minutes = auto_lock_minutes
        self._listeners: list[Callable[[bool], None]] = []
        self._last_activity = clock.monotonic()

    def needs_setup(self) -> bool:
        return not self._vault.exists()

    def is_unlocked(self) -> bool:
        return self._vault.is_unlocked()

    def add_listener(self, fn: Callable[[bool], None]) -> None:
        self._listeners.append(fn)

    def _notify_change(self, previous: bool) -> None:
        current = self.is_unlocked()
        if previous != current:
            for listener in tuple(self._listeners):
                listener(current)

    def create(self, pw: str) -> None:
        previous = self.is_unlocked()
        self._vault.create(pw)
        self.touch()
        self._notify_change(previous)

    def unlock(self, pw: str) -> None:
        previous = self.is_unlocked()
        try:
            self._vault.unlock(pw)
            self.touch()
        finally:
            self._notify_change(previous)

    def lock(self) -> None:
        previous = self.is_unlocked()
        self._vault.lock()
        self._notify_change(previous)

    def touch(self) -> None:
        self._last_activity = self._clock.monotonic()

    def check_idle(self) -> bool:
        if not self.is_unlocked() or self._minutes == 0:
            return False
        if self._clock.monotonic() - self._last_activity < self._minutes * 60:
            return False
        self.lock()
        return True

    def set_auto_lock_minutes(self, m: int) -> None:
        self._minutes = m

    def change_master_password(self, old: str, new: str) -> None:
        self._vault.change_master_password(old, new)
