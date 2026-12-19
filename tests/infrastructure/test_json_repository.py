from __future__ import annotations

from pathlib import Path

import pytest
from termdeck.infrastructure.json_repository import JsonConnectionRepository, JsonSettingsRepository

from termdeck.domain.errors import StorageError
from termdeck.domain.models import Connection, Library, Protocol, Settings

LIB = Library(
    connections=(
        Connection(id="x", name="SW", protocol=Protocol.TELNET, host="h", group="İstanbul"),
    ),
    empty_groups=("Boş",),
)


def test_missing_file_is_empty(tmp_path: Path) -> None:
    assert JsonConnectionRepository(tmp_path / "connections.json").load() == Library()
    assert JsonSettingsRepository(tmp_path / "settings.json").load() == Settings()


def test_round_trip_creates_parent_dir(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "connections.json"
    JsonConnectionRepository(path).save(LIB)
    assert JsonConnectionRepository(path).load() == LIB
    assert "İstanbul" in path.read_text(encoding="utf-8")


def test_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    JsonSettingsRepository(path).save(Settings(font_size=15))
    assert JsonSettingsRepository(path).load() == Settings(font_size=15)


@pytest.mark.parametrize(
    "content", [b"{broken", b'{"schema_version": 2, "connections": []}', b"\xff\xfe\x00"]
)
def test_bad_file_raises_and_is_untouched(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "connections.json"
    path.write_bytes(content)
    with pytest.raises(StorageError):
        JsonConnectionRepository(path).load()
    assert path.read_bytes() == content


def test_unreadable_path_raises_storage_error(tmp_path: Path) -> None:
    path = tmp_path / "connections.json"
    path.mkdir()
    with pytest.raises(StorageError):
        JsonConnectionRepository(path).load()
