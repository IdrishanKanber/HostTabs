from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from hosttabs.domain.errors import HostTabsError, WrongMasterPassword


class ChangePasswordDialog(QDialog):
    def __init__(
        self, file: str, change: Callable[[str, str], None], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(420)
        self._change = change
        self.setWindowTitle("Parolayı değiştir")
        form = QFormLayout(self)
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setObjectName("file")
        label.setText(file)
        label.setWordWrap(True)
        form.addRow(label)
        self._old = QLineEdit()
        self._new = QLineEdit()
        self._repeat = QLineEdit()
        for edit, name, title in (
            (self._old, "old", "Mevcut parola"),
            (self._new, "new", "Yeni parola"),
            (self._repeat, "repeat", "Yeni parola tekrarı"),
        ):
            edit.setObjectName(name)
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(title, edit)
        self._error = QLabel()
        self._error.setObjectName("error")
        self._error.setTextFormat(Qt.TextFormat.PlainText)
        self._error.setWordWrap(True)
        form.addRow(self._error)
        buttons = QDialogButtonBox()
        role = QDialogButtonBox.ButtonRole
        ok = buttons.addButton("Değiştir", role.AcceptRole)
        ok.setObjectName("ok")
        buttons.addButton("Vazgeç", role.RejectRole).setObjectName("cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        ok.setDefault(True)
        self._old.setFocus()

    def _show_error(self, text: str) -> None:
        self._error.setText(text)
        self.adjustSize()

    def accept(self) -> None:
        password = self._new.text()
        try:
            if password != self._repeat.text():
                self._show_error("Parolalar eşleşmiyor")
                return
            self._change(self._old.text(), password)
        except HostTabsError as error:
            self._show_error(str(error))
            if isinstance(error, WrongMasterPassword):
                self._old.clear()
            self._old.setFocus()
            return
        super().accept()

    def done(self, result: int) -> None:
        self._old.clear()
        self._new.clear()
        self._repeat.clear()
        super().done(result)
