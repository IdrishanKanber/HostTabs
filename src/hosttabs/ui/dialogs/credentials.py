from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QWidget,
)


class CredentialsDialog(QDialog):
    def __init__(
        self,
        name: str,
        username: str,
        password: str,
        can_save: bool,
        error: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Giriş bilgileri")
        self.setMinimumWidth(420)
        self._result_username = ""
        self._result_password = ""
        form = QFormLayout(self)
        label = QLabel()
        label.setObjectName("name")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setText(name)
        form.addRow(label)
        self._username = QLineEdit(username)
        self._username.setObjectName("username")
        form.addRow("Kullanıcı adı", self._username)
        self._password = QLineEdit()
        self._password.setObjectName("password")
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        self._password.setText(password)
        form.addRow("Parola", self._password)
        self._save: QCheckBox | None = None
        if can_save:
            self._save = QCheckBox("Dosyaya kaydet")
            self._save.setObjectName("save")
            form.addRow(self._save)
        self._error = QLabel()
        self._error.setObjectName("error")
        self._error.setTextFormat(Qt.TextFormat.PlainText)
        self._error.setWordWrap(True)
        form.addRow(self._error)
        buttons = QDialogButtonBox()
        role = QDialogButtonBox.ButtonRole
        ok = buttons.addButton("Bağlan", role.AcceptRole)
        ok.setObjectName("ok")
        buttons.addButton("Vazgeç", role.RejectRole).setObjectName("cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        ok.setDefault(True)
        self._show_error(error)
        (self._password if username.strip() else self._username).setFocus()

    def _show_error(self, text: str) -> None:
        self._error.setText(text)
        self.adjustSize()

    def accept(self) -> None:
        username = self._username.text().strip()
        if not username:
            self._show_error("Kullanıcı adı boş olamaz")
            self._username.setFocus()
            return
        self._result_username = username
        self._result_password = self._password.text()
        super().accept()

    def done(self, result: int) -> None:
        self._password.clear()
        if result != QDialog.DialogCode.Accepted:
            self._result_username = self._result_password = ""
        super().done(result)

    def result_username(self) -> str:
        return self._result_username

    def result_password(self) -> str:
        return self._result_password

    def save_requested(self) -> bool:
        return self._save is not None and self._save.isChecked()
