from __future__ import annotations

from dataclasses import replace

from termdeck.application.connection_service import ConnectionService
from termdeck.domain.errors import ValidationError
from termdeck.domain.groups import (
    GroupNode,
    build_tree,
    is_same_or_inside,
    normalize_group,
    rename_group,
)
from termdeck.domain.models import Library


class GroupService:
    def __init__(self, connections: ConnectionService) -> None:
        self._connections = connections

    def tree(self) -> GroupNode:
        return build_tree(self._connections.library())

    def create(self, path: str) -> None:
        path = normalize_group(path)
        if not path:
            raise ValidationError("group", "Grup adı boş olamaz")
        lib = self._connections.library()
        if path in lib.empty_groups or any(
            is_same_or_inside(c.group, path) for c in lib.connections
        ):
            return
        groups = tuple(sorted({*lib.empty_groups, path}))
        self._connections.replace_library(replace(lib, empty_groups=groups))

    def rename(self, old: str, new: str) -> None:
        old, new = normalize_group(old), normalize_group(new)
        lib = self._connections.library()
        connections = tuple(
            replace(c, group=rename_group(c.group, old, new)) for c in lib.connections
        )
        groups = {rename_group(g, old, new) for g in lib.empty_groups}
        empty = tuple(
            g
            for g in sorted(groups)
            if g and not any(is_same_or_inside(c.group, g) for c in connections)
        )
        self._connections.replace_library(Library(connections, empty))

    def move_connection(self, id: str, group: str) -> None:
        c = self._connections.get(id)
        self._connections.update(replace(c, group=normalize_group(group)))

    def delete(self, path: str) -> None:
        path = normalize_group(path)
        lib = self._connections.library()
        if any(is_same_or_inside(c.group, path) for c in lib.connections):
            raise ValidationError("group", "Grup boş değil")
        groups = {g for g in lib.empty_groups if not is_same_or_inside(g, path)}
        self._connections.replace_library(replace(lib, empty_groups=tuple(sorted(groups))))
