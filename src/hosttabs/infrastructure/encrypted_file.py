from __future__ import annotations

import base64
import json
import threading
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from types import MappingProxyType

from hosttabs.domain.errors import (
    StorageError,
    ValidationError,
    VaultCorrupted,
    VaultLocked,
    WrongMasterPassword,
)
from hosttabs.domain.models import HostKey, Library, Secrets
from hosttabs.infrastructure.codec import library_from_json, library_to_json
from hosttabs.infrastructure.fs import atomic_write_bytes
from hosttabs.infrastructure.vault_crypto import (
    KdfParams,
    derive_key,
    header_dict,
    open_sealed,
    seal,
)

_CHANGED = "Dosya başka bir program tarafından değiştirilmiş. Kilitleyip yeniden açın."
_CORRUPT = "Bu bir HostTabs dosyası değil veya dosya bozuk"


@dataclass(frozen=True, slots=True, repr=False)
class _State:
    library: Library
    secrets: Mapping[str, Secrets]
    hosts: Mapping[tuple[str, int], HostKey]
    key: bytes
    params: KdfParams
    raw: bytes

    def encode(self) -> bytes:
        content = {
            "schema_version": 1,
            "library": json.loads(library_to_json(self.library)),
            "secrets": {k: asdict(v) for k, v in self.secrets.items()},
            "host_keys": [
                {"host": h, "port": p, **asdict(key)} for (h, p), key in self.hosts.items()
            ],
        }
        plaintext = json.dumps(content, ensure_ascii=False, allow_nan=False).encode()
        return seal(self.key, header_dict(self.params), plaintext)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _decode(raw: bytes, password: str) -> _State:
    try:
        plain, key, params = open_sealed(raw, password)
        data = json.loads(plain.decode(), object_pairs_hook=_unique)
        version = data["schema_version"]
        if type(version) is not int or version < 1:
            raise ValueError
        if version > 1:
            raise StorageError("Dosya daha yeni bir HostTabs sürümüyle kaydedilmiş")
        if set(data) != {"schema_version", "library", "secrets", "host_keys"}:
            raise ValueError
        if data["library"]["schema_version"] != 1:
            raise ValueError
        try:
            library = library_from_json(json.dumps(data["library"], allow_nan=False))
        except StorageError:
            raise ValueError from None
        if not isinstance(data["secrets"], dict) or not isinstance(data["host_keys"], list):
            raise ValueError
        secrets = {}
        for cid, entry in data["secrets"].items():
            if not isinstance(entry, dict) or any(
                v is not None and not isinstance(v, str) for v in entry.values()
            ):
                raise ValueError
            secrets[cid] = Secrets(**entry)
        hosts = {}
        for row in data["host_keys"]:
            if not isinstance(row, dict) or set(row) != {"host", "port", "key_type", "key_base64"}:
                raise ValueError
            host, port = row["host"], row["port"]
            kind, encoded = row["key_type"], row["key_base64"]
            if not all(isinstance(v, str) and v for v in (host, kind, encoded)):
                raise ValueError
            if type(port) is not int or not 1 <= port <= 65535 or (host, port) in hosts:
                raise ValueError
            base64.b64decode(encoded, validate=True)
            hosts[host, port] = HostKey(kind, encoded)
        return _State(library, MappingProxyType(secrets), MappingProxyType(hosts), key, params, raw)
    except WrongMasterPassword:
        raise WrongMasterPassword("Parola yanlış") from None
    except (VaultCorrupted, TypeError, ValueError, KeyError, OverflowError, RecursionError):
        raise VaultCorrupted(_CORRUPT) from None


class EncryptedFile:
    def __init__(
        self, path: Path, kdf_iterations: int = 3, kdf_memory_kib: int = 65536, kdf_lanes: int = 4
    ) -> None:
        self._path = path
        self._defaults = (kdf_iterations, kdf_memory_kib, kdf_lanes)
        self._lock = threading.RLock()
        self._state: _State | None = None

    def exists(self) -> bool:
        with self._lock:
            return self._path.exists()

    def _new_key(self, password: str) -> tuple[bytes, KdfParams]:
        if len(password) < 8:
            raise ValidationError("password", "Parola en az 8 karakter olmalı")
        params = KdfParams.generate(*self._defaults)
        return derive_key(password, params), params

    def create(self, master_password: str) -> None:
        with self._lock:
            key, params = self._new_key(master_password)
            state = _State(Library(), MappingProxyType({}), MappingProxyType({}), key, params, b"")
            raw = state.encode()
            try:
                # Reserve the name exclusively, even if another creator races us.
                self._path.touch(exist_ok=False)
            except FileExistsError:
                raise StorageError("Bu adda bir dosya zaten var") from None
            except OSError:
                raise StorageError("Dosya yazılamadı") from None
            try:
                atomic_write_bytes(self._path, raw)
            except OSError:
                with suppress(OSError):
                    self._path.unlink(missing_ok=True)
                raise StorageError("Dosya yazılamadı") from None
            self._state = replace(state, raw=raw)

    def _read(self) -> bytes:
        try:
            return self._path.read_bytes()
        except FileNotFoundError:
            raise StorageError("Dosya bulunamadı") from None
        except OSError:
            raise StorageError("Dosya okunamadı") from None

    def _commit(self, state: _State) -> None:
        if state == self._state:
            return
        try:
            raw = state.encode()
            if self._read() != state.raw:
                raise StorageError(_CHANGED)
            atomic_write_bytes(self._path, raw)
        except (OSError, ValueError):
            raise StorageError("Dosya yazılamadı") from None
        if self._state is not None:
            self._state = replace(state, raw=raw)

    def unlock(self, master_password: str) -> None:
        with self._lock:
            self._state = None
            self._state = _decode(self._read(), master_password)

    def lock(self) -> None:
        with self._lock:
            self._state = None

    def is_unlocked(self) -> bool:
        with self._lock:
            return self._state is not None

    def change_master_password(self, old: str, new: str) -> None:
        with self._lock:
            raw = self._read()
            if self._state is not None and raw != self._state.raw:
                raise StorageError(_CHANGED)
            state = _decode(raw, old)
            key, params = self._new_key(new)
            self._commit(replace(state, key=key, params=params))

    def _current(self, *, ssh: bool = False) -> _State:
        if self._state is None:
            if ssh:
                raise StorageError("Dosya kilitli")
            raise VaultLocked("Dosya kilitli")
        return self._state

    def load(self) -> Library:
        with self._lock:
            return self._current().library

    def save(self, library: Library) -> None:
        with self._lock:
            state = self._current()
            ids = {c.id for c in library.connections}
            secrets = {k: v for k, v in state.secrets.items() if k in ids}
            self._commit(replace(state, library=library, secrets=MappingProxyType(secrets)))

    def get(self, connection_id: str) -> Secrets | None:
        with self._lock:
            return self._current().secrets.get(connection_id)

    def put(self, connection_id: str, secrets: Secrets) -> None:
        with self._lock:
            state = self._current()
            entries = dict(state.secrets)
            if secrets.is_empty():
                entries.pop(connection_id, None)
            else:
                entries[connection_id] = secrets
            self._commit(replace(state, secrets=MappingProxyType(entries)))

    def delete(self, connection_id: str) -> None:
        self.put(connection_id, Secrets())

    def lookup(self, host: str, port: int) -> HostKey | None:
        with self._lock:
            return self._current(ssh=True).hosts.get((host, port))

    def remember(self, host: str, port: int, key: HostKey) -> None:
        with self._lock:
            state = self._current(ssh=True)
            hosts = dict(state.hosts)
            hosts[host, port] = key
            self._commit(replace(state, hosts=MappingProxyType(hosts)))

    def forget(self, host: str, port: int) -> None:
        with self._lock:
            state = self._current(ssh=True)
            hosts = dict(state.hosts)
            hosts.pop((host, port), None)
            self._commit(replace(state, hosts=MappingProxyType(hosts)))
