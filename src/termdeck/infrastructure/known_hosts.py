from __future__ import annotations

from base64 import b64decode
from pathlib import Path

import paramiko

from termdeck.domain.errors import StorageError
from termdeck.domain.models import HostKey
from termdeck.infrastructure.fs import atomic_write_bytes


def _name(host: str, port: int) -> str:
    if not host or "," in host or any(ch.isspace() for ch in host):
        raise StorageError("Geçersiz sunucu adı")
    return host if port == 22 else f"[{host}]:{port}"


def _parse_key(key_type: str, encoded: str) -> paramiko.PKey:
    try:
        return paramiko.PKey.from_type_string(key_type, b64decode(encoded, validate=True))
    except Exception:
        raise StorageError("Sunucu anahtarı okunamadı") from None


class KnownHostsStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def _load(self) -> paramiko.HostKeys:
        keys = paramiko.HostKeys()
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return keys
        except (OSError, UnicodeError) as exc:
            raise StorageError("Sunucu anahtarları dosyası okunamadı") from exc

        # HostKeys.load silently skips malformed entries. Reject them before any rewrite.
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 3:
                raise StorageError("Sunucu anahtarları dosyası okunamadı")
            key = _parse_key(parts[1], parts[2])
            for name in parts[0].split(","):
                keys.add(name, key.get_name(), key)
        return keys

    def _save(self, keys: paramiko.HostKeys) -> None:
        text = "".join(
            f"{name} {key.get_name()} {key.get_base64()}\n"
            for name, entries in keys.items()
            for key in entries.values()
        )
        try:
            atomic_write_bytes(self._path, text.encode("utf-8"))
        except OSError as exc:
            raise StorageError("Sunucu anahtarları dosyası yazılamadı") from exc

    def lookup(self, host: str, port: int) -> HostKey | None:
        entries = self._load().lookup(_name(host, port))
        if not entries:
            return None
        key = next(iter(entries.values()))
        return HostKey(key.get_name(), key.get_base64())

    def remember(self, host: str, port: int, key: HostKey) -> None:
        name = _name(host, port)
        parsed = _parse_key(key.key_type, key.key_base64)
        keys = self._load()
        while name in keys:
            del keys[name]
        keys.add(name, parsed.get_name(), parsed)
        self._save(keys)

    def forget(self, host: str, port: int) -> None:
        name = _name(host, port)
        keys = self._load()
        while name in keys:
            del keys[name]
        self._save(keys)
