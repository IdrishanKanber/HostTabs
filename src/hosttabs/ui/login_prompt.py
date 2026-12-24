from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtWidgets import QDialog, QWidget

from hosttabs.domain.errors import ConnectCancelled
from hosttabs.domain.models import Connection, Protocol, Secrets
from hosttabs.ui.dialogs.credentials import CredentialsDialog


class LoginPrompt:
    def __init__(self, parent: QWidget, save: Callable[[str, str], bool] | None) -> None:
        self._parent = parent
        self._save = save
        self._username = ""
        self._ask_again = False
        self._error = ""
        self._pending: str | None = None

    def complete(
        self, connection: Connection, secrets: Secrets | None
    ) -> tuple[Connection, Secrets | None]:
        self._pending = None
        stored = secrets or Secrets()
        missing = stored.password is None and not connection.ssh_key_path
        if connection.protocol is not Protocol.SSH or (
            not self._ask_again and (connection.username or "").strip() and not missing
        ):
            return connection, secrets

        dialog = CredentialsDialog(
            connection.name,
            self._username or connection.username or "",
            "" if self._ask_again else stored.password or "",
            self._save is not None,
            self._error,
            self._parent,
        )
        self._error = ""
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                raise ConnectCancelled("Bağlantıdan vazgeçildi")
            self._username = dialog.result_username()
            password = dialog.result_password()
            self._ask_again = True
            if dialog.save_requested():
                self._pending = password
            return replace(connection, username=self._username), replace(
                stored, password=None if connection.ssh_key_path and not password else password
            )
        finally:
            dialog.deleteLater()

    def refused(self) -> None:
        self._pending = None
        self._ask_again = True
        self._error = "Kimlik doğrulama başarısız"

    def connected(self) -> None:
        password, self._pending = self._pending, None
        if password is not None and self._save is not None and self._save(self._username, password):
            self._ask_again = False
            self._username = ""
