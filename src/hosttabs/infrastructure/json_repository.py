from __future__ import annotations

from pathlib import Path

from hosttabs.domain.errors import StorageError
from hosttabs.domain.models import Settings
from hosttabs.infrastructure.codec import (
    settings_from_json,
    settings_to_json,
)
from hosttabs.infrastructure.fs import atomic_write_bytes


def _read(path: Path, label: str) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise StorageError(f"{label} dosyası okunamadı") from exc


def _write(path: Path, text: str, label: str) -> None:
    try:
        atomic_write_bytes(path, text.encode("utf-8"))
    except (OSError, UnicodeError) as exc:
        raise StorageError(f"{label} dosyası yazılamadı") from exc


class JsonSettingsRepository:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Settings:
        text = _read(self._path, "Ayar")
        return Settings() if text is None else settings_from_json(text)

    def save(self, settings: Settings) -> None:
        _write(self._path, settings_to_json(settings), "Ayar")
