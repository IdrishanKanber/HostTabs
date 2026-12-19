from __future__ import annotations

import dataclasses

import pytest
from termdeck.application.connection_service import ConnectionService

from termdeck.domain.errors import ValidationError, VaultLocked
from termdeck.domain.models import Connection, Library, Protocol, Secrets
from tests.fakes import FakeRepository, FakeVault

SW1 = Connection(id="c1", name="SW1", protocol=Protocol.SSH, host="10.0.0.1", group="A/DC1")
SW2 = Connection(id="c2", name="SW2", protocol=Protocol.TELNET, host="10.0.0.2", group="A/DC1")
PW = Secrets(password="Sw1tch-ğ")


def make(
    lib: Library | None = None, unlocked: bool = True
) -> tuple[ConnectionService, FakeRepository, FakeVault]:
    repo = FakeRepository(lib)
    vault = FakeVault(master="master-pass", unlocked=unlocked)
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


def test_add_without_secrets_while_locked() -> None:
    svc, repo, _ = make(unlocked=False)
    svc.add(SW1)
    assert repo.library.connections == (SW1,)


def test_add_with_secrets_while_locked_saves_nothing() -> None:
    svc, repo, _ = make(unlocked=False)
    with pytest.raises(VaultLocked):
        svc.add(SW1, PW)
    assert repo.saves == 0
    assert svc.library().connections == ()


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


def test_update_missing() -> None:
    svc, _, _ = make()
    with pytest.raises(KeyError):
        svc.update(SW1)


def test_delete_unlocked_removes_secrets() -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)
    svc.delete("c1")
    assert repo.library.connections == ()
    assert "c1" not in vault.data


def test_delete_locked_is_flushed_later() -> None:
    svc, repo, vault = make()
    svc.add(SW1, PW)
    vault.lock()
    svc.delete("c1")
    assert repo.library.connections == ()
    assert svc.pending_secret_deletes == {"c1"}
    vault.unlock("master-pass")
    svc.flush_pending_deletes()
    assert "c1" not in vault.data
    assert svc.pending_secret_deletes == set()


def test_duplicate() -> None:
    svc, _, vault = make()
    svc.add(SW1, PW)
    copy = svc.duplicate("c1")
    assert copy.id != "c1" and len(copy.id) == 32
    assert copy.name == "SW1 (kopya)"
    assert copy.group == SW1.group and copy.host == SW1.host
    assert svc.get(copy.id) == copy
    assert vault.data[copy.id] == PW


def test_duplicate_while_locked_has_no_secrets() -> None:
    svc, _, vault = make()
    svc.add(SW1, PW)
    vault.lock()
    copy = svc.duplicate("c1")
    vault.unlock("master-pass")
    assert copy.id not in vault.data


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
