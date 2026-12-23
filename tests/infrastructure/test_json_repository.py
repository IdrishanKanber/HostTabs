from __future__ import annotations

from pathlib import Path

import pytest

from termdeck.domain.errors import StorageError
from termdeck.domain.models import Settings
from termdeck.infrastructure.json_repository import JsonSettingsRepository


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "sub" / "settings.json"


def test_missing_file_means_defaults(path: Path) -> None:
    assert JsonSettingsRepository(path).load() == Settings()


def test_round_trip_creates_parent_dir(path: Path) -> None:
    settings = Settings(font_family="Yazı Tipi-ğ", font_size=15)
    JsonSettingsRepository(path).save(settings)
    assert JsonSettingsRepository(path).load() == settings
    assert "Yazı Tipi-ğ" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("content", [b"{broken", b"[]", b"\xff\xfe\x00"])
def test_bad_file_raises_and_is_untouched(path: Path, content: bytes) -> None:
    path.parent.mkdir()
    path.write_bytes(content)
    with pytest.raises(StorageError):
        JsonSettingsRepository(path).load()
    assert path.read_bytes() == content


def test_unreadable_path_raises_storage_error(path: Path) -> None:
    path.mkdir(parents=True)
    with pytest.raises(StorageError):
        JsonSettingsRepository(path).load()
