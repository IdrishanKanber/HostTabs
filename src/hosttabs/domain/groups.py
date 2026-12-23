from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from hosttabs.domain.models import Connection, Library

SEPARATOR = "/"


def split_group(path: str) -> tuple[str, ...]:
    return tuple(part for part in map(str.strip, path.split(SEPARATOR)) if part)


def normalize_group(path: str) -> str:
    return SEPARATOR.join(split_group(path))


def is_same_or_inside(path: str, ancestor: str) -> bool:
    return not ancestor or path == ancestor or path.startswith(ancestor + SEPARATOR)


def rename_group(path: str, old: str, new: str) -> str:
    if not is_same_or_inside(path, old):
        return path
    suffix = path.removeprefix(old).lstrip(SEPARATOR)
    return SEPARATOR.join(part for part in (new, suffix) if part)


@dataclass(frozen=True, slots=True)
class GroupNode:
    name: str
    path: str
    children: tuple[GroupNode, ...]
    connections: tuple[Connection, ...]


def build_tree(library: Library) -> GroupNode:
    children: dict[str, dict[str, str]] = defaultdict(dict)
    connections: dict[str, list[Connection]] = defaultdict(list)

    def add_group(path: str) -> str:
        parent = ""
        for name in split_group(path):
            child = f"{parent}/{name}" if parent else name
            children[parent][name] = child
            parent = child
        return parent

    for connection in library.connections:
        connections[add_group(connection.group)].append(connection)
    for path in library.empty_groups:
        add_group(path)

    def build_node(name: str, path: str) -> GroupNode:
        groups = children[path]
        return GroupNode(
            name=name,
            path=path,
            children=tuple(build_node(n, groups[n]) for n in sorted(groups, key=str.casefold)),
            connections=tuple(sorted(connections[path], key=lambda c: c.name.casefold())),
        )

    return build_node("", "")
