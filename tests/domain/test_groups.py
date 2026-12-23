from __future__ import annotations

from hosttabs.domain.groups import (
    SEPARATOR,
    GroupNode,
    build_tree,
    is_same_or_inside,
    normalize_group,
    rename_group,
    split_group,
)
from hosttabs.domain.models import Connection, Library, Protocol


def _c(name: str, group: str) -> Connection:
    return Connection(id=name, name=name, protocol=Protocol.TELNET, host="h", group=group)


def test_separator() -> None:
    assert SEPARATOR == "/"


def test_normalize() -> None:
    assert normalize_group(" A // B/ ") == "A/B"
    assert normalize_group("") == ""
    assert normalize_group("///") == ""
    assert normalize_group("Müşteri A/İstanbul") == "Müşteri A/İstanbul"


def test_split() -> None:
    assert split_group("A/B/C") == ("A", "B", "C")
    assert split_group("") == ()


def test_is_same_or_inside() -> None:
    assert is_same_or_inside("A/B", "A/B")
    assert is_same_or_inside("A/B/C", "A")
    assert is_same_or_inside("A", "")
    assert is_same_or_inside("", "")
    assert not is_same_or_inside("A/BC", "A/B")
    assert not is_same_or_inside("A", "A/B")


def test_rename() -> None:
    assert rename_group("A/B/C", "A/B", "X") == "X/C"
    assert rename_group("A/B", "A/B", "X/Y") == "X/Y"
    assert rename_group("A/BC", "A/B", "X") == "A/BC"
    assert rename_group("Q", "A", "X") == "Q"


def _child(node: GroupNode, name: str) -> GroupNode:
    matches = [c for c in node.children if c.name == name]
    assert len(matches) == 1, f"{name} not in {[c.name for c in node.children]}"
    return matches[0]


def test_build_tree() -> None:
    lib = Library(
        connections=(_c("sw2", "A/DC1"), _c("SW1", "A/DC1"), _c("root-sw", ""), _c("b1", "B")),
        empty_groups=("A/Empty", "C/D"),
    )
    root = build_tree(lib)
    assert root.name == "" and root.path == ""
    assert [c.name for c in root.connections] == ["root-sw"]
    assert [g.name for g in root.children] == ["A", "B", "C"]
    a = _child(root, "A")
    assert a.path == "A"
    assert [g.name for g in a.children] == ["DC1", "Empty"]
    dc1 = _child(a, "DC1")
    assert dc1.path == "A/DC1"
    assert [c.name for c in dc1.connections] == ["SW1", "sw2"]
    assert _child(a, "Empty").connections == ()
    d = _child(_child(root, "C"), "D")
    assert d.path == "C/D" and d.children == () and d.connections == ()


def test_tree_sort_uses_casefold() -> None:
    names = ["ılgaz", "İzmir", "Ankara", "bursa"]
    lib = Library(connections=tuple(_c(n, "") for n in names))
    root = build_tree(lib)
    assert [c.name for c in root.connections] == sorted(names, key=str.casefold)


def test_empty_library() -> None:
    root = build_tree(Library())
    assert root.children == () and root.connections == ()
