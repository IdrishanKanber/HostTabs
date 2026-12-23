from __future__ import annotations

import pytest

from hosttabs.application.connection_service import ConnectionService
from hosttabs.application.group_service import GroupService
from hosttabs.domain.errors import ValidationError
from hosttabs.domain.models import Connection, Library, Protocol
from tests.fakes import FakeRepository, FakeVault


def _c(id_: str, group: str) -> Connection:
    return Connection(id=id_, name=id_, protocol=Protocol.TELNET, host="h", group=group)


def make(lib: Library | None = None) -> tuple[GroupService, ConnectionService, FakeRepository]:
    repo = FakeRepository(lib)
    conns = ConnectionService(repo, FakeVault(master="master-pass", unlocked=True))
    return GroupService(conns), conns, repo


def test_create_normalizes_and_saves() -> None:
    groups, conns, repo = make()
    groups.create(" A / B ")
    assert conns.library().empty_groups == ("A/B",)
    assert repo.saves == 1
    assert [g.name for g in groups.tree().children] == ["A"]


def test_create_is_idempotent() -> None:
    groups, conns, _ = make()
    groups.create("A")
    groups.create("A")
    assert conns.library().empty_groups == ("A",)


def test_create_existing_non_empty_group_is_noop() -> None:
    groups, conns, _ = make(Library(connections=(_c("x", "A/B"),)))
    groups.create("A")
    groups.create("A/B")
    assert conns.library().empty_groups == ()


def test_create_blank_rejected() -> None:
    groups, _, _ = make()
    with pytest.raises(ValidationError) as info:
        groups.create("  /  ")
    assert info.value.field == "group"


def test_rename_moves_connections_and_empty_subgroups() -> None:
    lib = Library(
        connections=(_c("x", "A/DC1"), _c("y", "A"), _c("z", "AB")),
        empty_groups=("A/E", "Q"),
    )
    groups, conns, _ = make(lib)
    groups.rename("A", "X/Y")
    by_id = {c.id: c.group for c in conns.library().connections}
    assert by_id == {"x": "X/Y/DC1", "y": "X/Y", "z": "AB"}
    assert conns.library().empty_groups == ("Q", "X/Y/E")


def test_delete_empty_group_and_its_empty_children() -> None:
    groups, conns, _ = make(Library(empty_groups=("C", "C/D", "E")))
    groups.delete("C")
    assert conns.library().empty_groups == ("E",)


def test_delete_non_empty_rejected() -> None:
    groups, conns, _ = make(Library(connections=(_c("x", "A/B"),)))
    with pytest.raises(ValidationError) as info:
        groups.delete("A")
    assert info.value.field == "group"
    assert info.value.message == "Grup boş değil"
    assert conns.library().connections[0].group == "A/B"


def test_move_connection() -> None:
    groups, conns, _ = make(Library(connections=(_c("x", "A"),), empty_groups=("C/D",)))
    groups.move_connection("x", " C/D ")
    assert conns.get("x").group == "C/D"
    assert conns.library().empty_groups == ("A",)
