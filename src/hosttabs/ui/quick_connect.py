from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hosttabs.domain.errors import ValidationError
from hosttabs.domain.models import Connection, LoginProfile, Protocol
from hosttabs.domain.validation import validate_connection
from hosttabs.ui.dialogs.serial_fields import SerialFieldsWidget

_PROTOCOLS = (Protocol.SSH, Protocol.TELNET, Protocol.SERIAL)


class QuickConnectForm(QWidget):
    connect_requested = Signal(object)

    def __init__(self, ports: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ports = ports
        self._serial: SerialFieldsWidget | None = None
        self.setMaximumWidth(520)
        self._form = QFormLayout(self)
        self._form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        heading = QLabel("Hızlı bağlantı")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        self._form.addRow(heading)
        self._protocol = QComboBox()
        self._protocol.setObjectName("quick_protocol")
        self._protocol.addItems(["SSH", "Telnet", "Seri"])
        self._form.addRow("Protokol", self._protocol)
        self._host = QLineEdit()
        self._host.setObjectName("quick_host")
        self._form.addRow("Adres", self._host)
        self._port = QLineEdit()
        self._port.setObjectName("quick_port")
        self._form.addRow("Port", self._port)
        self._host.installEventFilter(self)
        self._port.installEventFilter(self)
        self._legacy = QCheckBox("Eski SSH algoritmalarına izin ver")
        self._legacy.setObjectName("quick_legacy")
        self._form.addRow(self._legacy)
        self._serial_row = self._form.rowCount()
        self._error = QLabel()
        self._error.setObjectName("quick_error")
        self._error.setTextFormat(Qt.TextFormat.PlainText)
        self._error.setWordWrap(True)
        self._form.addRow(self._error)
        ok = QPushButton("Bağlan")
        ok.setObjectName("quick_ok")
        ok.clicked.connect(self._submit)
        self._form.addRow(ok)
        self._protocol.currentIndexChanged.connect(self._update_rows)
        self._update_rows()

    def focus_address(self) -> None:
        if self._host.isHidden():
            self._protocol.setCurrentIndex(0)
        self._host.setFocus()
        self._host.selectAll()

    def _update_rows(self) -> None:
        protocol = _PROTOCOLS[self._protocol.currentIndex()]
        serial = protocol is Protocol.SERIAL
        self._error.clear()
        self._port.setPlaceholderText("22" if protocol is Protocol.SSH else "23")
        self._form.setRowVisible(self._host, not serial)
        self._form.setRowVisible(self._port, not serial)
        self._form.setRowVisible(self._legacy, protocol is Protocol.SSH)
        if serial and self._serial is None:
            self._serial = SerialFieldsWidget(self._ports)
            self._form.insertRow(self._serial_row, self._serial)
            self._serial.show()
            for edit in self._serial.findChildren(QLineEdit):
                edit.installEventFilter(self)
        elif self._serial is not None:
            if serial:
                self._serial.refresh()
            self._form.setRowVisible(self._serial, serial)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self._submit()
            return True
        return False

    def _read_connection(self) -> Connection:
        protocol = _PROTOCOLS[self._protocol.currentIndex()]
        login = LoginProfile(auto_login=protocol is Protocol.SSH)
        if protocol is Protocol.SERIAL:
            assert self._serial is not None
            settings = self._serial.value()
            if not settings.device:
                raise ValidationError("serial.device", "Seri cihaz adı boş olamaz")
            return Connection(
                Connection.new_id(), settings.device, protocol, serial=settings, login=login
            )
        host = self._host.text().strip()
        if not host:
            raise ValidationError("host", "Adres boş olamaz")
        port = self._port.text().strip()
        if port and not re.fullmatch("[0-9]{1,5}", port):
            raise ValidationError("port", "Port 1 ile 65535 arasında olmalı")
        return Connection(
            Connection.new_id(),
            host,
            protocol,
            host=host,
            port=int(port) if port else None,
            legacy_ssh=protocol is Protocol.SSH and self._legacy.isChecked(),
            login=login,
        )

    def _submit(self) -> None:
        try:
            connection = self._read_connection()
            validate_connection(connection)
        except ValidationError as error:
            self._error.setText(error.message)
            name = (
                error.field.removeprefix("serial.")
                if error.field.startswith("serial.")
                else "quick_" + error.field
            )
            field = self.findChild(QWidget, name)
            if field is not None:
                field.setFocus()
            return
        self._error.clear()
        self.connect_requested.emit(connection)


class QuickConnectDialog(QDialog):
    def __init__(self, ports: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Hızlı bağlantı")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QuickConnectForm(ports)
        form.connect_requested.connect(self._accept_connection)
        layout.addWidget(form)
        cancel = QPushButton("Vazgeç")
        cancel.setObjectName("cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)
        form.focus_address()

    def _accept_connection(self, connection: Connection) -> None:
        self._connection = connection
        self.accept()

    def result_connection(self) -> Connection:
        return self._connection
