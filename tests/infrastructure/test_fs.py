from __future__ import annotations

import os
from pathlib import Path

import pytest

from hosttabs.infrastructure.fs import (
    atomic_write_bytes,
    copy_old_settings,
    data_dir,
    ensure_dir,
)

HOME = Path("/home/u")


def test_hosttabs_home_wins() -> None:
    env = {"HOSTTABS_HOME": "/tmp/td", "APPDATA": "C:/AppData", "XDG_DATA_HOME": "/x"}
    for platform in ("win32", "darwin", "linux"):
        assert data_dir(env=env, platform=platform, home=HOME) == Path("/tmp/td")


def test_windows() -> None:
    assert data_dir(env={"APPDATA": "C:/Users/u/AppData/Roaming"}, platform="win32", home=HOME) == (
        Path("C:/Users/u/AppData/Roaming") / "HostTabs"
    )


def test_windows_without_appdata() -> None:
    assert (
        data_dir(env={}, platform="win32", home=HOME) == HOME / "AppData" / "Roaming" / "HostTabs"
    )


def test_macos() -> None:
    assert data_dir(env={}, platform="darwin", home=HOME) == (
        HOME / "Library" / "Application Support" / "HostTabs"
    )


def test_linux_xdg() -> None:
    assert data_dir(env={"XDG_DATA_HOME": "/x"}, platform="linux", home=HOME) == Path("/x/hosttabs")


def test_linux_default() -> None:
    assert data_dir(env={}, platform="linux", home=HOME) == HOME / ".local" / "share" / "hosttabs"


def test_data_dir_does_not_create(tmp_path: Path) -> None:
    target = tmp_path / "td"
    data_dir(env={"HOSTTABS_HOME": str(target)})
    assert not target.exists()


@pytest.mark.parametrize(("old", "new"), [("termdeck", "hosttabs"), ("TermDeck", "HostTabs")])
def test_old_settings_are_copied_once(tmp_path: Path, old: str, new: str) -> None:
    source = ensure_dir(tmp_path / old)
    for name in ("settings.json", "window.ini", "termdeck.log", "termdeck.lock"):
        (source / name).write_text(name)
    folder = tmp_path / new
    copy_old_settings(folder)
    assert {f.name for f in folder.iterdir()} == {"settings.json", "window.ini"}
    assert (folder / "window.ini").read_text() == "window.ini"
    assert len(list(source.iterdir())) == 4  # the old program still works
    (folder / "window.ini").write_text("new")
    copy_old_settings(folder)
    assert (folder / "window.ini").read_text() == "new"


def test_no_old_settings(tmp_path: Path) -> None:
    copy_old_settings(tmp_path / "hosttabs")
    ensure_dir(tmp_path / "termdeck")
    copy_old_settings(tmp_path / "hosttabs")
    copy_old_settings(tmp_path / "chosen")  # HOSTTABS_HOME
    assert os.listdir(tmp_path) == ["termdeck"]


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
