from __future__ import annotations

from pathlib import Path

from termdeck.domain.errors import StorageError
from termdeck.domain.models import Library, Settings
from termdeck.infrastructure.codec import (
    library_from_json,
    library_to_json,
    settings_from_json,
    settings_to_json,
)
from termdeck.infrastructure.fs import atomic_write_bytes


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


class JsonConnectionRepository:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Library:
        text = _read(self._path, "Bağlantı")
        return Library() if text is None else library_from_json(text)

    def save(self, library: Library) -> None:
        _write(self._path, library_to_json(library), "Bağlantı")


class JsonSettingsRepository:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Settings:
        text = _read(self._path, "Ayar")
        return Settings() if text is None else settings_from_json(text)

    def save(self, settings: Settings) -> None:
        _write(self._path, settings_to_json(settings), "Ayar")
