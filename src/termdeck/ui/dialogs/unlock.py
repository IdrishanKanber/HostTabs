from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from termdeck.application.vault_service import VaultService
from termdeck.domain.errors import TermDeckError, WrongMasterPassword


class UnlockDialog(QDialog):
    def __init__(self, vault: VaultService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vault = vault
        create = vault.needs_setup()
        self.setWindowTitle("Ana parola oluştur" if create else "Kasa kilidini aç")
        form = QFormLayout(self)
        if create:
            info = QLabel(
                "Ana parolanızı unutursanız kayıtlı şifreler kurtarılamaz. "
                "Bağlantı listeniz etkilenmez."
            )
            info.setWordWrap(True)
            form.addRow(info)
        self._password = QLineEdit()
        self._password.setObjectName("password")
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Ana parola", self._password)
        self._repeat: QLineEdit | None = None
        if create:
            self._repeat = QLineEdit()
            self._repeat.setObjectName("repeat")
            self._repeat.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow("Ana parola tekrarı", self._repeat)

        self._error = QLabel()
        self._error.setObjectName("error")
        self._error.setTextFormat(Qt.TextFormat.PlainText)
        self._error.setWordWrap(True)
        form.addRow(self._error)
        buttons = QDialogButtonBox()
        role = QDialogButtonBox.ButtonRole
        ok = buttons.addButton("Oluştur" if create else "Kilidi aç", role.AcceptRole)
        ok.setObjectName("ok")
        buttons.addButton("Vazgeç", role.RejectRole).setObjectName("cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        ok.setDefault(True)
        self._password.setFocus()

    def accept(self) -> None:
        password = self._password.text()
        try:
            if self._repeat is None:
                self._vault.unlock(password)
            else:
                if password != self._repeat.text():
                    self._error.setText("Parolalar eşleşmiyor")
                    return
                self._vault.create(password)
        except TermDeckError as error:
            self._error.setText(str(error))
            if isinstance(error, WrongMasterPassword):
                self._password.clear()
            self._password.setFocus()
            return
        super().accept()

    def done(self, result: int) -> None:
        self._password.clear()
        if self._repeat is not None:
            self._repeat.clear()
        super().done(result)
