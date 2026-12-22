from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtWidgets import QComboBox, QFormLayout, QHBoxLayout, QPushButton, QWidget

from termdeck.domain.errors import ValidationError
from termdeck.domain.models import SerialSettings


def editable_combo(name: str) -> QComboBox:
    box = QComboBox()
    box.setObjectName(name)
    box.setEditable(True)
    box.setCompleter(None)  # type: ignore[arg-type]  # Qt accepts null to disable completion.
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    return box


def _choices(name: str, choices: dict[str, str | float]) -> QComboBox:
    box = QComboBox()
    box.setObjectName(name)
    for label, value in choices.items():
        box.addItem(label, value)
    return box


class SerialFieldsWidget(QWidget):
    def __init__(self, ports: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ports = ports
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self._device = editable_combo("device")
        refresh = QPushButton("Yenile")
        refresh.setObjectName("refresh")
        refresh.clicked.connect(self._refresh)
        row = QHBoxLayout()
        row.addWidget(self._device, 1)
        row.addWidget(refresh)
        form.addRow("Seri cihaz", row)
        self._speed = editable_combo("baudrate")
        self._speed.addItems(["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"])
        self._bits = _choices("bytesize", {str(n): n for n in range(5, 9)})
        self._parity = _choices(
            "parity", {"Yok": "N", "Çift": "E", "Tek": "O", "Mark": "M", "Space": "S"}
        )
        self._stop = _choices("stopbits", {"1": 1, "1,5": 1.5, "2": 2})
        self._flow = _choices(
            "flow_control", {"Yok": "none", "RTS-CTS": "rtscts", "XON-XOFF": "xonxoff"}
        )
        form.addRow("Bağlantı hızı (baud)", self._speed)
        form.addRow("Veri biti", self._bits)
        form.addRow("Eşlik", self._parity)
        form.addRow("Dur biti", self._stop)
        form.addRow("Akış denetimi", self._flow)
        self._refresh()
        self.set_value(SerialSettings(self._device.currentText()))

    def _refresh(self) -> None:
        device = self._device.currentText()
        self._device.clear()
        self._device.addItems(self._ports())
        if device:
            self._device.setCurrentText(device)

    def set_value(self, s: SerialSettings) -> None:
        self._device.setCurrentText(s.device)
        self._speed.setCurrentText(str(s.baudrate))
        for box, value in (
            (self._bits, s.bytesize),
            (self._parity, s.parity),
            (self._stop, s.stopbits),
            (self._flow, s.flow_control),
        ):
            box.setCurrentIndex(box.findData(value))

    def value(self) -> SerialSettings:
        speed = self._speed.currentText()
        if not re.fullmatch("[0-9]{1,9}", speed) or int(speed) == 0:
            raise ValidationError("serial.baudrate", "Bağlantı hızı sıfırdan büyük olmalı")
        return SerialSettings(
            self._device.currentText().strip(),
            int(speed),
            self._bits.currentData(),
            self._parity.currentData(),
            self._stop.currentData(),
            self._flow.currentData(),
        )
