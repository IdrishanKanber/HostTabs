from __future__ import annotations

from threading import Lock

from hosttabs.domain.models import HostKey


class MemoryHostKeys:
    def __init__(self) -> None:
        self._keys: dict[tuple[str, int], HostKey] = {}
        self._lock = Lock()

    def lookup(self, host: str, port: int) -> HostKey | None:
        with self._lock:
            return self._keys.get((host, port))

    def remember(self, host: str, port: int, key: HostKey) -> None:
        with self._lock:
            self._keys[host, port] = key

    def forget(self, host: str, port: int) -> None:
        with self._lock:
            self._keys.pop((host, port), None)
