from __future__ import annotations

import dataclasses

import pytest

from hosttabs.application.connection_service import ConnectionService
from hosttabs.domain.errors import StorageError, ValidationError, VaultLocked
from hosttabs.domain.models import Connection, Library, Protocol, Secrets
from tests.fakes import FakeRepository, FakeVault

SW1 = Connection(id="c1", name="SW1", protocol=Protocol.SSH, host="10.0.0.1", group="A/DC1")
SW2 = Connection(id="c2", name="SW2", protocol=Protocol.TELNET, host="10.0.0.2", group="A/DC1")
PW = Secrets(password="Sw1tch-ğ")


def make(lib: Library | None = None) -> tuple[ConnectionService, FakeRepository, FakeVault]:
    repo = FakeRepository(lib)
    vault = FakeVault(master="master-pass", unlocked=True)
    return ConnectionService(repo, vault), repo, vault


def test_library_loaded_once() -> None:
    svc, repo, _ = make(Library(connections=(SW1,)))
    assert svc.library().connections == (SW1,)
    svc.library()
    assert repo.loads == 1


def test_add_and_get_with_secrets() -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)
    assert svc.get("c1") == SW1
    assert repo.library.connections == (SW1,)
    assert repo.saves == 1
    assert vault.data["c1"] == PW


def test_add_invalid_saves_nothing() -> None:
    svc, repo, _ = make()
    with pytest.raises(ValidationError):
        svc.add(dataclasses.replace(SW1, name=""))
    assert repo.saves == 0


def test_add_duplicate_id() -> None:
    svc, _, _ = make(Library(connections=(SW1,)))
    with pytest.raises(ValidationError) as info:
        svc.add(dataclasses.replace(SW1, name="Other"))
    assert info.value.field == "id"


def test_get_missing() -> None:
    svc, _, _ = make()
    with pytest.raises(KeyError):
        svc.get("nope")


def test_update_keeps_secrets_when_none() -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)
    svc.update(dataclasses.replace(SW1, name="SW1-new"))
    assert svc.get("c1").name == "SW1-new"
    assert vault.data["c1"] == PW
    assert repo.saves == 2


def test_update_replaces_secrets() -> None:
    svc, _, vault = make()
    svc.add(SW1, PW)
    svc.update(SW1, Secrets(password="new"))
    assert vault.data["c1"] == Secrets(password="new")


def test_update_with_empty_secrets_deletes_them() -> None:
    svc, _, vault = make()
    svc.add(SW1, PW)
    svc.update(SW1, Secrets())
    assert "c1" not in vault.data


def test_update_missing() -> None:
    svc, _, _ = make()
    with pytest.raises(KeyError):
        svc.update(SW1)


def test_delete_removes_secrets() -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)
    svc.delete("c1")
    assert repo.library.connections == ()
    assert "c1" not in vault.data


def test_failed_delete_keeps_the_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)

    def fail(library: Library) -> None:
        raise StorageError("Dosya yazılamadı")

    monkeypatch.setattr(repo, "save", fail)
    with pytest.raises(StorageError):
        svc.delete("c1")
    assert svc.library().connections == (SW1,)
    assert vault.data["c1"] == PW


def test_duplicate() -> None:
    svc, _, vault = make()
    svc.add(SW1, PW)
    copy = svc.duplicate("c1")
    assert copy.id != "c1" and len(copy.id) == 32
    assert copy.name == "SW1 (kopya)"
    assert copy.group == SW1.group and copy.host == SW1.host
    assert svc.get(copy.id) == copy
    assert vault.data[copy.id] == PW


def test_duplicate_while_locked_saves_nothing() -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)
    vault.lock()
    with pytest.raises(VaultLocked):
        svc.duplicate("c1")  # a copy without its passwords would go unnoticed
    assert repo.library.connections == (SW1,)


def test_no_postponed_deletes() -> None:
    # Connections and passwords are in the same file: both are deleted at once or not at all.
    svc, _, _ = make()
    assert not hasattr(svc, "pending_secret_deletes")
    assert not hasattr(svc, "flush_pending_deletes")


def test_secrets_for() -> None:
    svc, _, vault = make()
    svc.add(SW1, PW)
    svc.add(SW2)
    assert svc.secrets_for("c1") == PW
    assert svc.secrets_for("c2") is None
    vault.lock()
    with pytest.raises(VaultLocked):
        svc.secrets_for("c1")


def test_replace_library_validates_and_saves() -> None:
    svc, repo, _ = make()
    svc.replace_library(Library(connections=(SW1,), empty_groups=("X",)))
    assert repo.library.empty_groups == ("X",)
    assert svc.library().connections == (SW1,)
    with pytest.raises(ValidationError):
        svc.replace_library(Library(connections=(dataclasses.replace(SW1, host=None),)))
    assert svc.library().connections == (SW1,)


def test_adding_into_empty_group_removes_it_and_ancestors() -> None:
    svc, _, _ = make(Library(empty_groups=("A", "A/DC1", "B")))
    svc.add(SW1)
    assert svc.library().empty_groups == ("B",)


def test_deleting_last_connection_keeps_group() -> None:
    svc, _, _ = make(Library(connections=(SW1, SW2)))
    svc.delete("c1")
    assert svc.library().empty_groups == ()
    svc.delete("c2")
    assert svc.library().empty_groups == ("A/DC1",)


def test_moving_last_connection_keeps_old_group() -> None:
    svc, _, _ = make(Library(connections=(SW1,), empty_groups=("Z",)))
    svc.update(dataclasses.replace(SW1, group="B"))
    assert svc.library().empty_groups == ("A/DC1", "Z")


def test_root_group_is_never_an_empty_group() -> None:
    root = dataclasses.replace(SW1, group="")
    svc, _, _ = make(Library(connections=(root,)))
    svc.delete("c1")
    assert svc.library().empty_groups == ()
