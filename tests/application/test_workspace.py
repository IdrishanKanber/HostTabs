from __future__ import annotations

import os
from pathlib import Path

import pytest

from hosttabs.application.workspace import OpenFile, Workspace
from hosttabs.domain.errors import StorageError, VaultLocked, WrongMasterPassword
from hosttabs.domain.models import Connection, Library, Protocol, Secrets
from tests.fakes import FakeClock, FakeFile

PW = "parola-1"
SW1 = Connection("c1", "SW1", Protocol.TELNET, "A", host="h")


class Bench:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.clock = FakeClock()
        self.disk: dict[Path, FakeFile] = {}
        self.workspace = Workspace(self.store, self.clock, 15)
        self.changes = 0
        self.workspace.add_listener(self._changed)

    def _changed(self) -> None:
        self.changes += 1

    def store(self, path: Path) -> FakeFile:
        return self.disk.setdefault(path, FakeFile())

    def existing(self, name: str, *connections: Connection) -> Path:
        path = self.folder / name
        self.disk[path] = FakeFile(PW)
        self.disk[path].library = Library(connections)
        return path


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path.resolve())


def test_starts_empty(bench: Bench) -> None:
    assert bench.workspace.files == ()
    assert not bench.workspace.check_idle()


def test_create(bench: Bench) -> None:
    file = bench.workspace.create(bench.folder / "İşyeri.hosttabs", PW)
    assert bench.workspace.files == (file,)
    assert file.name == "İşyeri"
    assert file.path == bench.folder / "İşyeri.hosttabs"
    assert file.is_unlocked()
    assert bench.changes == 1
    file.connections.add(SW1, Secrets(password="x"))
    file.groups.create("B")
    assert bench.disk[file.path].library == Library((SW1,), ("B",))
    assert bench.disk[file.path].data == {"c1": Secrets(password="x")}


def test_failed_create_adds_nothing(bench: Bench) -> None:
    path = bench.existing("a.hosttabs", SW1)
    with pytest.raises(StorageError):
        bench.workspace.create(path, PW)
    assert bench.workspace.files == ()
    assert bench.changes == 0


def test_open_asks_for_the_password_of_the_file(bench: Bench) -> None:
    file = bench.workspace.open(bench.existing("a.hosttabs", SW1))
    assert bench.workspace.files == (file,)
    assert not file.is_unlocked()
    for name in ("connections", "groups"):
        with pytest.raises(VaultLocked, match="Dosya kilitli"):
            getattr(file, name)
    with pytest.raises(WrongMasterPassword):
        file.unlock("wrong")
    assert not file.is_unlocked()
    before = bench.changes
    file.unlock(PW)
    assert bench.changes == before + 1
    assert file.connections.library() == Library((SW1,))
    assert file.groups.tree().children[0].name == "A"


def test_several_files_are_open_together(bench: Bench) -> None:
    first = bench.workspace.open(bench.existing("a.hosttabs", SW1))
    second = bench.workspace.create(bench.folder / "b.hosttabs", "parola-2")
    first.unlock(PW)
    assert bench.workspace.files == (first, second)
    second.connections.add(Connection("c2", "SW2", Protocol.TELNET, host="h2"))
    assert [c.name for c in first.connections.library().connections] == ["SW1"]
    assert [c.name for c in second.connections.library().connections] == ["SW2"]
    first.lock()
    assert second.is_unlocked()


def test_same_file_is_opened_only_once(bench: Bench) -> None:
    path = bench.existing("a.hosttabs", SW1)
    file = bench.workspace.open(path)
    file.unlock(PW)
    changes = bench.changes
    assert bench.workspace.open(path) is file
    assert bench.workspace.open(bench.folder / "x" / ".." / "a.hosttabs") is file
    assert file.is_unlocked()
    assert bench.workspace.files == (file,)
    assert bench.changes == changes


def test_same_file_with_another_name(bench: Bench) -> None:
    path = bench.existing("a.hosttabs", SW1)
    path.write_bytes(b"x")
    link = bench.folder / "b.hosttabs"
    try:
        os.link(path, link)
    except OSError:
        pytest.skip("no links here")
    file = bench.workspace.open(path)
    assert bench.workspace.open(link) is file


def test_lock_forgets_the_connections(bench: Bench) -> None:
    file = bench.workspace.open(bench.existing("a.hosttabs", SW1))
    file.unlock(PW)
    file.connections.library()
    file.lock()
    with pytest.raises(VaultLocked):
        file.connections  # noqa: B018
    # Changed by somebody else in the meantime.
    bench.disk[file.path].library = Library()
    file.unlock(PW)
    assert file.connections.library() == Library()


def test_services_stay_the_same_while_open(bench: Bench) -> None:
    file = bench.workspace.create(bench.folder / "a.hosttabs", PW)
    assert file.connections is file.connections
    file.connections.add(SW1)
    assert file.groups.tree().children[0].connections == (SW1,)


def test_close(bench: Bench) -> None:
    first = bench.workspace.create(bench.folder / "a.hosttabs", PW)
    second = bench.workspace.create(bench.folder / "b.hosttabs", PW)
    before = bench.changes
    bench.workspace.close(first)
    assert bench.workspace.files == (second,)
    assert not first.is_unlocked()
    assert bench.changes == before + 1
    again = bench.workspace.open(first.path)
    assert again is not first
    assert bench.workspace.files == (second, again)


def test_host_keys_belong_to_the_file(bench: Bench) -> None:
    file = bench.workspace.create(bench.folder / "a.hosttabs", PW)
    assert file.host_keys is bench.disk[file.path]


def test_change_password(bench: Bench) -> None:
    file = bench.workspace.create(bench.folder / "a.hosttabs", PW)
    file.change_password(PW, "parola-2")
    file.lock()
    file.unlock("parola-2")


# --- auto lock ---


def two_open_files(bench: Bench) -> tuple[OpenFile, OpenFile]:
    a = bench.workspace.create(bench.folder / "a.hosttabs", PW)
    b = bench.workspace.create(bench.folder / "b.hosttabs", PW)
    bench.changes = 0
    return a, b


def test_lock_all(bench: Bench) -> None:
    files = two_open_files(bench)
    bench.workspace.lock_all()
    assert not any(file.is_unlocked() for file in files)
    assert bench.workspace.files == files
    assert bench.changes == 1
    bench.workspace.lock_all()
    assert bench.changes == 1


def test_lock_twice_reports_once(bench: Bench) -> None:
    a, _ = two_open_files(bench)
    a.lock()
    a.lock()
    assert bench.changes == 1


def test_auto_lock(bench: Bench) -> None:
    files = two_open_files(bench)
    bench.clock.advance(15 * 60 - 1)
    assert not bench.workspace.check_idle()
    bench.workspace.touch()
    bench.clock.advance(15 * 60 - 1)
    assert not bench.workspace.check_idle()
    bench.clock.advance(1)
    assert bench.workspace.check_idle()
    assert not any(file.is_unlocked() for file in files)
    assert not bench.workspace.check_idle()


def test_auto_lock_can_be_changed_and_switched_off(bench: Bench) -> None:
    two_open_files(bench)
    bench.workspace.set_auto_lock_minutes(0)
    bench.clock.advance(10**6)
    assert not bench.workspace.check_idle()
    bench.workspace.set_auto_lock_minutes(1)
    assert bench.workspace.check_idle()


@pytest.mark.parametrize("how", ["create", "unlock"])
def test_opening_counts_as_activity(bench: Bench, how: str) -> None:
    path = bench.existing("a.hosttabs", SW1)
    file = bench.workspace.open(path)
    bench.clock.advance(10**6)
    if how == "unlock":
        file.unlock(PW)
    else:
        file = bench.workspace.create(bench.folder / "b.hosttabs", PW)
    assert not bench.workspace.check_idle()
    assert file.is_unlocked()
