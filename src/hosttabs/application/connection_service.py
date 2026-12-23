from __future__ import annotations

from dataclasses import replace

from hosttabs.application.ports import ConnectionRepository, SecretVault
from hosttabs.domain.errors import ValidationError, VaultLocked
from hosttabs.domain.groups import is_same_or_inside
from hosttabs.domain.models import Connection, Library, Secrets
from hosttabs.domain.validation import validate_connection


class ConnectionService:
    def __init__(self, repo: ConnectionRepository, vault: SecretVault) -> None:
        self._repo = repo
        self._vault = vault
        self._library: Library | None = None
        self.pending_secret_deletes: set[str] = set()

    def library(self) -> Library:
        if self._library is None:
            self._library = self._repo.load()
        return self._library

    def get(self, id: str) -> Connection:
        for c in self.library().connections:
            if c.id == id:
                return c
        raise KeyError(id)

    def replace_library(self, lib: Library) -> None:
        for c in lib.connections:
            validate_connection(c)
        self._repo.save(lib)
        self._library = lib

    def _save_change(
        self,
        connections: tuple[Connection, ...],
        old_group: str = "",
        current: Connection | None = None,
        secrets: Secrets | None = None,
    ) -> None:
        groups = set(self.library().empty_groups)
        if current is not None:
            groups = {g for g in groups if not is_same_or_inside(current.group, g)}
        if old_group and not any(is_same_or_inside(c.group, old_group) for c in connections):
            groups.add(old_group)

        if secrets is not None and not secrets.is_empty() and not self._vault.is_unlocked():
            raise VaultLocked("Kasa kilitli")
        self.replace_library(Library(connections, tuple(sorted(groups))))
        if current is not None and secrets is not None:
            if secrets.is_empty():
                self._delete_secrets(current.id)
            else:
                self._vault.put(current.id, secrets)
                self.pending_secret_deletes.discard(current.id)

    def add(self, c: Connection, secrets: Secrets | None = None) -> None:
        connections = self.library().connections
        if any(item.id == c.id for item in connections):
            raise ValidationError("id", "Bu kimlikte bir bağlantı zaten var")
        self._save_change((*connections, c), current=c, secrets=secrets)

    def update(self, c: Connection, secrets: Secrets | None = None) -> None:
        old = self.get(c.id)
        connections = tuple(c if item.id == c.id else item for item in self.library().connections)
        self._save_change(connections, old.group, c, secrets)

    def delete(self, id: str) -> None:
        old = self.get(id)
        remaining = tuple(c for c in self.library().connections if c.id != id)
        self._save_change(remaining, old.group)
        self._delete_secrets(id)

    def _delete_secrets(self, id: str) -> None:
        self.pending_secret_deletes.add(id)
        if self._vault.is_unlocked():
            self._vault.delete(id)
            self.pending_secret_deletes.discard(id)

    def flush_pending_deletes(self) -> None:
        for id in self.pending_secret_deletes.copy():
            self._vault.delete(id)
            self.pending_secret_deletes.remove(id)

    def duplicate(self, id: str) -> Connection:
        original = self.get(id)
        copy = replace(original, id=Connection.new_id(), name=f"{original.name} (kopya)")
        self.add(copy, self.secrets_for(id) if self._vault.is_unlocked() else None)
        return copy

    def secrets_for(self, id: str) -> Secrets | None:
        return self._vault.get(id)
