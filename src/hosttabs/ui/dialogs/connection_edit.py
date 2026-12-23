from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from hosttabs.domain.errors import ValidationError
from hosttabs.domain.groups import normalize_group
from hosttabs.domain.models import Connection, Protocol, Secrets
from hosttabs.domain.validation import validate_connection
from hosttabs.ui.dialogs.login_fields import LoginFieldsWidget
from hosttabs.ui.dialogs.serial_fields import SerialFieldsWidget, editable_combo

_PROTOCOLS = (Protocol.SSH, Protocol.TELNET, Protocol.SERIAL)


def _edit(name: str, text: str | None = None) -> QLineEdit:
    field = QLineEdit(text or "")
    field.setObjectName(name)
    return field


class ConnectionEditDialog(QDialog):
    def __init__(
        self,
        groups: list[str],
        ports: Callable[[], list[str]],
        secrets: Secrets | None,
        unlock: Callable[[], Secrets | None],
        existing: Connection | None = None,
        group: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bağlantıyı düzenle" if existing else "Yeni bağlantı")
        self.resize(540, 630)
        self._unlock = unlock
        self._changes: Secrets | None = None
        self._connection = existing or Connection(Connection.new_id(), "", Protocol.SSH, group)
        c = self._connection
        layout = QVBoxLayout(self)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        content = QWidget()
        self._form = QFormLayout(content)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll)
        self._name = _edit("name", c.name)
        self._group = editable_combo("group")
        self._group.addItems(groups)
        self._group.setEditText(c.group)
        self._protocol = QComboBox()
        self._protocol.setObjectName("protocol")
        self._protocol.addItems(["SSH", "Telnet", "Seri"])
        self._protocol.setCurrentIndex(_PROTOCOLS.index(c.protocol))
        self._host = _edit("host", c.host)
        self._port = _edit("port", str(c.port) if c.port is not None else "")
        self._serial = SerialFieldsWidget(ports)
        if c.serial:
            self._serial.set_value(c.serial)
        self._username = _edit("username", c.username)
        self._form.addRow("Ad", self._name)
        self._form.addRow("Grup", self._group)
        self._form.addRow("Protokol", self._protocol)
        self._form.addRow("Adres", self._host)
        self._form.addRow("Port", self._port)
        self._form.addRow(self._serial)
        self._form.addRow("Kullanıcı adı", self._username)
        self._add_credentials(secrets)
        self._notes = QPlainTextEdit()
        self._notes.setObjectName("notes")
        self._notes.setTabChangesFocus(True)
        self._notes.setPlainText(c.notes)
        self._notes.setFixedHeight(80)
        self._form.addRow("Notlar", self._notes)
        self._advanced = QToolButton()
        self._advanced.setObjectName("advanced")
        self._advanced.setText("Gelişmiş")
        self._advanced.setCheckable(True)
        self._legacy = QCheckBox("Eski SSH algoritmalarına izin ver (eski cihazlar için)")
        self._legacy.setObjectName("legacy_ssh")
        self._legacy.setChecked(c.legacy_ssh)
        self._login = LoginFieldsWidget()
        self._login.set_value(c.login)
        self._form.addRow(self._advanced)
        self._form.addRow(self._legacy)
        self._form.addRow(self._login)
        self._advanced.toggled.connect(self._update_rows)
        self._protocol.currentIndexChanged.connect(self._update_rows)
        self._update_rows()

        self._error = QLabel()
        self._error.setObjectName("error")
        self._error.setTextFormat(Qt.TextFormat.PlainText)
        self._error.setWordWrap(True)
        layout.addWidget(self._error)
        buttons = QDialogButtonBox()
        role = QDialogButtonBox.ButtonRole
        ok = buttons.addButton("Kaydet", role.AcceptRole)
        ok.setObjectName("ok")
        buttons.addButton("Vazgeç", role.RejectRole).setObjectName("cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ok.setDefault(True)
        self._name.setFocus()

    def _add_credentials(self, secrets: Secrets | None) -> None:
        self._password = _edit("password")
        self._enable = _edit("enable_secret")
        self._passphrase = _edit("key_passphrase")
        self._fields = (self._password, self._enable, self._passphrase)
        self._show = QCheckBox("Şifreleri göster")
        self._show.setObjectName("show_secrets")
        self._show.toggled.connect(self._show_secrets)
        self._show_secrets(False)
        self._unlock_button = QPushButton("Kilidi aç")
        self._unlock_button.setObjectName("unlock")
        self._unlock_button.clicked.connect(self._load_secrets)
        self._key = _edit("ssh_key_path", self._connection.ssh_key_path)
        browse = QPushButton("Gözat")
        browse.setObjectName("browse_key")
        browse.clicked.connect(self._browse)
        self._key_row = QHBoxLayout()
        self._key_row.addWidget(self._key, 1)
        self._key_row.addWidget(browse)
        self._form.addRow("Şifre", self._password)
        self._form.addRow("Enable şifresi", self._enable)
        self._form.addRow("SSH anahtar dosyası", self._key_row)
        self._form.addRow("Anahtar parolası", self._passphrase)
        self._form.addRow(self._show)
        self._form.addRow(self._unlock_button)
        self._enable_empty = True
        self._enable.textEdited.connect(self._enable_edited)
        self._enable.textChanged.connect(self._track_empty)
        self._set_secrets(secrets)

    def _enable_edited(self, text: str) -> None:
        if text and self._enable_empty:
            self._login.use_enable.setChecked(True)

    def _track_empty(self, text: str) -> None:
        self._enable_empty = not text

    def _show_secrets(self, show: bool) -> None:
        for field in self._fields:
            field.setEchoMode(QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password)

    def _set_secrets(self, secrets: Secrets | None) -> None:
        self._stored = secrets
        self._unlock_button.setVisible(secrets is None)
        self._show.setEnabled(secrets is not None)
        for field in self._fields:
            field.setEnabled(secrets is not None)
        if secrets is not None:
            self._password.setText(secrets.password or "")
            self._enable.setText(secrets.enable_secret or "")
            self._passphrase.setText(secrets.key_passphrase or "")

    def _load_secrets(self) -> None:
        secrets = self._unlock()
        if secrets is not None:
            self._set_secrets(secrets)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "SSH anahtar dosyası seç")
        if path:
            self._key.setText(path)

    def _update_rows(self) -> None:
        protocol = _PROTOCOLS[self._protocol.currentIndex()]
        ssh = protocol is Protocol.SSH
        serial = protocol is Protocol.SERIAL
        advanced = self._advanced.isChecked()
        self._port.setPlaceholderText("22" if ssh else "23")
        self._form.setRowVisible(self._host, not serial)
        self._form.setRowVisible(self._port, not serial)
        self._form.setRowVisible(self._serial, serial)
        self._form.setRowVisible(self._key_row, ssh)
        self._form.setRowVisible(self._passphrase, ssh)
        self._form.setRowVisible(self._legacy, ssh and advanced)
        self._form.setRowVisible(self._login, advanced)

    def _read_connection(self) -> Connection:
        protocol = _PROTOCOLS[self._protocol.currentIndex()]
        ssh = protocol is Protocol.SSH
        serial = protocol is Protocol.SERIAL
        port = "" if serial else self._port.text()
        if port and not re.fullmatch("[0-9]{1,5}", port):
            raise ValidationError("port", "Port 1 ile 65535 arasında olmalı")
        return Connection(
            id=self._connection.id,
            name=self._name.text().strip(),
            protocol=protocol,
            group=normalize_group(self._group.currentText()),
            host=None if serial else self._host.text().strip() or None,
            port=int(port) if port else None,
            username=self._username.text().strip() or None,
            ssh_key_path=(self._key.text().strip() or None) if ssh else None,
            serial=self._serial.value() if serial else None,
            login=self._login.value(),
            legacy_ssh=ssh and self._legacy.isChecked(),
            notes=self._notes.toPlainText(),
        )

    def accept(self) -> None:
        try:
            connection = self._read_connection()
            validate_connection(connection)
        except ValidationError as error:
            self._error.setText(error.message)
            if error.field.startswith("login."):
                self._advanced.setChecked(True)
            field = self.findChild(QWidget, error.field.split(".")[-1])
            if field is not None:
                field.setFocus()
                # Wait for the expanded form to update the scroll range.
                QTimer.singleShot(0, self, lambda: self._scroll.ensureWidgetVisible(field))
            return
        self._connection = connection
        if self._stored is not None:
            current = Secrets(
                self._password.text() or None,
                self._enable.text() or None,
                (self._passphrase.text() or None) if connection.protocol is Protocol.SSH else None,
            )
            self._changes = current if current != self._stored else None
        super().accept()

    def done(self, result: int) -> None:
        for field in self._fields:
            field.clear()
        self._stored = None
        super().done(result)

    def result_connection(self) -> Connection:
        return self._connection

    def result_secrets(self) -> Secrets | None:
        return self._changes
