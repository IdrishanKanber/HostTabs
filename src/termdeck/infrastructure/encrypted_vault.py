from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from termdeck.domain.errors import StorageError, ValidationError, VaultCorrupted, VaultLocked
from termdeck.domain.models import Secrets
from termdeck.infrastructure.fs import atomic_write_bytes
from termdeck.infrastructure.vault_crypto import (
    KdfParams,
    _unique_fields,
    derive_key,
    header_dict,
    open_sealed,
    seal,
)


def _validate_password(password: str) -> None:
    if len(password) < 8:
        raise ValidationError("master_password", "Ana parola en az 8 karakter olmalı")


def _decode_entries(plaintext: bytes) -> dict[str, Secrets]:
    try:
        data = json.loads(plaintext.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(data, dict):
            raise ValueError
        entries = {}
        for connection_id, fields in data.items():
            if not isinstance(fields, dict) or fields.keys() != {
                "password",
                "enable_secret",
                "key_passphrase",
            }:
                raise ValueError
            if any(v is not None and not isinstance(v, str) for v in fields.values()):
                raise ValueError
            entries[connection_id] = Secrets(**fields)
        return entries
    except (ValueError, TypeError, RecursionError):
        raise VaultCorrupted("Kasa içeriği bozuk") from None


class EncryptedFileVault:
    def __init__(
        self, path: Path, kdf_iterations: int = 3, kdf_memory_kib: int = 65536, kdf_lanes: int = 4
    ) -> None:
        self._path = path
        self._defaults = (kdf_iterations, kdf_memory_kib, kdf_lanes)
        self._key: bytes | None = None
        self._entries: dict[str, Secrets] | None = None
        self._params: KdfParams | None = None

    def __repr__(self) -> str:
        state = "unlocked" if self.is_unlocked() else "locked"
        return f"EncryptedFileVault(path={self._path!r}, state={state})"

    def exists(self) -> bool:
        try:
            self._path.stat()
        except FileNotFoundError:
            return False
        except OSError:
            raise StorageError("Kasa dosyası denetlenemedi") from None
        return True

    def create(self, master_password: str) -> None:
        if self.exists():
            raise StorageError("Kasa dosyası zaten var")
        _validate_password(master_password)
        params = KdfParams.generate(*self._defaults)
        self._write({}, derive_key(master_password, params), params, keep_open=True)

    def _read(self, password: str) -> tuple[dict[str, Secrets], bytes, KdfParams]:
        try:
            data = self._path.read_bytes()
        except FileNotFoundError:
            raise StorageError("Kasa dosyası bulunamadı") from None
        except OSError:
            raise StorageError("Kasa dosyası okunamadı") from None
        plaintext, key, params = open_sealed(data, password)
        return _decode_entries(plaintext), key, params

    def _write(
        self, entries: dict[str, Secrets], key: bytes, params: KdfParams, *, keep_open: bool
    ) -> None:
        plaintext = json.dumps({cid: asdict(s) for cid, s in entries.items()}).encode()
        data = seal(key, header_dict(params), plaintext)
        try:
            atomic_write_bytes(self._path, data)
        except OSError:
            raise StorageError("Kasa dosyası yazılamadı") from None
        if keep_open:
            self._entries, self._key, self._params = entries, key, params

    def unlock(self, master_password: str) -> None:
        self.lock()
        self._entries, self._key, self._params = self._read(master_password)

    def lock(self) -> None:
        self._key = None
        self._entries = None
        self._params = None

    def is_unlocked(self) -> bool:
        return self._key is not None

    def get(self, connection_id: str) -> Secrets | None:
        if self._entries is None:
            raise VaultLocked("Kasa kilitli")
        return self._entries.get(connection_id)

    def put(self, connection_id: str, secrets: Secrets) -> None:
        if self._entries is None or self._key is None or self._params is None:
            raise VaultLocked("Kasa kilitli")
        entries = self._entries.copy()
        if secrets.is_empty():
            entries.pop(connection_id, None)
        else:
            entries[connection_id] = secrets
        self._write(entries, self._key, self._params, keep_open=True)

    def delete(self, connection_id: str) -> None:
        self.put(connection_id, Secrets())

    def change_master_password(self, old: str, new: str) -> None:
        entries, _, previous = self._read(old)
        _validate_password(new)
        params = KdfParams.generate(previous.iterations, previous.memory_kib, previous.lanes)
        self._write(entries, derive_key(new, params), params, keep_open=self.is_unlocked())
