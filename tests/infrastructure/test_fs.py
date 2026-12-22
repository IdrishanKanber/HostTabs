from __future__ import annotations

import os
from pathlib import Path

import pytest

from termdeck.infrastructure.fs import atomic_write_bytes, data_dir, ensure_dir

HOME = Path("/home/u")


def test_termdeck_home_wins() -> None:
    env = {"TERMDECK_HOME": "/tmp/td", "APPDATA": "C:/AppData", "XDG_DATA_HOME": "/x"}
    for platform in ("win32", "darwin", "linux"):
        assert data_dir(env=env, platform=platform, home=HOME) == Path("/tmp/td")


def test_windows() -> None:
    assert data_dir(env={"APPDATA": "C:/Users/u/AppData/Roaming"}, platform="win32", home=HOME) == (
        Path("C:/Users/u/AppData/Roaming") / "TermDeck"
    )


def test_windows_without_appdata() -> None:
    assert (
        data_dir(env={}, platform="win32", home=HOME) == HOME / "AppData" / "Roaming" / "TermDeck"
    )


def test_macos() -> None:
    assert data_dir(env={}, platform="darwin", home=HOME) == (
        HOME / "Library" / "Application Support" / "TermDeck"
    )


def test_linux_xdg() -> None:
    assert data_dir(env={"XDG_DATA_HOME": "/x"}, platform="linux", home=HOME) == Path("/x/termdeck")


def test_linux_default() -> None:
    assert data_dir(env={}, platform="linux", home=HOME) == HOME / ".local" / "share" / "termdeck"


def test_data_dir_does_not_create(tmp_path: Path) -> None:
    target = tmp_path / "td"
    data_dir(env={"TERMDECK_HOME": str(target)})
    assert not target.exists()


def test_ensure_dir(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b"
    assert ensure_dir(target) == target
    assert target.is_dir()
    assert ensure_dir(target) == target


def test_atomic_write_creates_and_replaces(tmp_path: Path) -> None:
    f = tmp_path / "x.json"
    atomic_write_bytes(f, b"one")
    atomic_write_bytes(f, b"two")
    assert f.read_bytes() == b"two"
    assert os.listdir(tmp_path) == ["x.json"]


def test_atomic_write_failure_keeps_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = tmp_path / "x.json"
    f.write_bytes(b"old")

    def boom(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic_write_bytes(f, b"new")
    assert f.read_bytes() == b"old"
    assert os.listdir(tmp_path) == ["x.json"]
