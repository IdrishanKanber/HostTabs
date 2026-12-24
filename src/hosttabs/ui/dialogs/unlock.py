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


class UnlockDialog(QDialog):
    def __init__(
        self,
        file: str,
        submit: Callable[[str], None],
        create: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(420)
        self._submit = submit
        self.setWindowTitle("Yeni dosya" if create else "Dosyayı aç")
        form = QFormLayout(self)
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setObjectName("file")
        label.setText(file)
        label.setWordWrap(True)
        form.addRow(label)
        if create:
            info = QLabel("Bu parolayı unutursanız dosyadaki hiçbir şey kurtarılamaz.")
            info.setWordWrap(True)
            form.addRow(info)
        self._password = QLineEdit()
        self._password.setObjectName("password")
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Parola", self._password)
        self._repeat: QLineEdit | None = None
        if create:
            self._repeat = QLineEdit()
            self._repeat.setObjectName("repeat")
            self._repeat.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow("Parola tekrarı", self._repeat)

        self._error = QLabel()
        self._error.setObjectName("error")
        self._error.setTextFormat(Qt.TextFormat.PlainText)
        self._error.setWordWrap(True)
        form.addRow(self._error)
        buttons = QDialogButtonBox()
        role = QDialogButtonBox.ButtonRole
        ok = buttons.addButton("Oluştur" if create else "Aç", role.AcceptRole)
        ok.setObjectName("ok")
        buttons.addButton("Vazgeç", role.RejectRole).setObjectName("cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        ok.setDefault(True)
        self._password.setFocus()

    def _show_error(self, text: str) -> None:
        self._error.setText(text)
        self.adjustSize()

    def accept(self) -> None:
        password = self._password.text()
        try:
            if self._repeat is not None and password != self._repeat.text():
                self._show_error("Parolalar eşleşmiyor")
                return
            self._submit(password)
        except HostTabsError as error:
            self._show_error(str(error))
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
