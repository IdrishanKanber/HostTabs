from __future__ import annotations

from typing import TypeVar

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from hosttabs.domain.errors import ValidationError
from hosttabs.domain.models import SerialSettings
from hosttabs.ui.dialogs.serial_fields import SerialFieldsWidget

W = TypeVar("W", bound=QWidget)


class Ports:
    def __init__(self, *names: str) -> None:
        self.names = list(names)

    def __call__(self) -> list[str]:
        return list(self.names)


def make(qtbot: QtBot, *ports: str) -> tuple[SerialFieldsWidget, Ports]:
    source = Ports(*ports)
    widget = SerialFieldsWidget(source)
    qtbot.addWidget(widget)
    with qtbot.waitExposed(widget):
        widget.show()
    return widget, source


def child(parent: QWidget, kind: type[W], name: str) -> W:
    widget = parent.findChild(kind, name)
    assert widget is not None, name
    return widget


def combo(parent: QWidget, name: str) -> QComboBox:
    return child(parent, QComboBox, name)


def items(box: QComboBox) -> list[str]:
    return [box.itemText(i) for i in range(box.count())]


def test_defaults(qtbot: QtBot) -> None:
    widget, _ = make(qtbot, "COM3", "COM7")
    assert widget.value() == SerialSettings("COM3")  # 9600 8N1, first port
    assert items(combo(widget, "device")) == ["COM3", "COM7"]


def test_no_ports(qtbot: QtBot) -> None:
    widget, _ = make(qtbot)
    assert widget.value() == SerialSettings("")


@pytest.mark.parametrize(
    "settings",
    [
        SerialSettings("COM7"),
        SerialSettings("/dev/ttyUSB9", 115200, 7, "E", 2, "rtscts"),  # not plugged in
        SerialSettings("COM3", 1200, 5, "O", 1.5, "xonxoff"),
        SerialSettings("COM3", 74880, 6, "M", 1, "none"),  # unusual speed
        SerialSettings("COM3", 9600, 8, "S"),
    ],
)
def test_round_trip(qtbot: QtBot, settings: SerialSettings) -> None:
    widget, _ = make(qtbot, "COM3", "COM7")
    widget.set_value(settings)
    assert widget.value() == settings


def test_choices(qtbot: QtBot) -> None:
    widget, _ = make(qtbot)
    speeds = ["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"]
    assert items(combo(widget, "baudrate")) == speeds
    assert items(combo(widget, "bytesize")) == ["5", "6", "7", "8"]
    assert items(combo(widget, "stopbits")) == ["1", "1,5", "2"]
    for name, labels, field, values in (
        ("parity", ["Yok", "Çift", "Tek", "Mark", "Space"], "parity", "NEOMS"),
        ("flow_control", ["Yok", "RTS-CTS", "XON-XOFF"], "flow_control", None),
    ):
        box = combo(widget, name)
        assert items(box) == labels
        expected = list(values) if values else ["none", "rtscts", "xonxoff"]
        for index, value in enumerate(expected):
            box.setCurrentIndex(index)
            assert getattr(widget.value(), field) == value


def test_typed_values_are_taken_as_they_are(qtbot: QtBot) -> None:
    # Automatic completion would turn COM1 into COM10 and 960 into 9600.
    widget, _ = make(qtbot, "COM10")
    for name, text in (("device", "COM1"), ("baudrate", "960")):
        box = combo(widget, name)
        edit = box.lineEdit()
        assert edit is not None
        edit.selectAll()
        qtbot.keyClicks(edit, text)
        qtbot.keyClick(edit, Qt.Key.Key_Tab)
    assert widget.value() == SerialSettings("COM1", 960)


def test_device_is_stripped(qtbot: QtBot) -> None:
    widget, _ = make(qtbot)
    combo(widget, "device").setEditText(" COM4 ")
    assert widget.value().device == "COM4"


def test_refresh(qtbot: QtBot) -> None:
    widget, ports = make(qtbot)
    refresh = child(widget, QPushButton, "refresh")
    ports.names = ["COM5", "COM6"]
    qtbot.mouseClick(refresh, Qt.MouseButton.LeftButton)
    assert items(combo(widget, "device")) == ["COM5", "COM6"]
    assert widget.value().device == "COM5"
    combo(widget, "device").setEditText("COM9")
    ports.names = ["COM5"]
    qtbot.mouseClick(refresh, Qt.MouseButton.LeftButton)
    assert items(combo(widget, "device")) == ["COM5"]
    assert widget.value().device == "COM9"  # keeps what the user typed


@pytest.mark.parametrize("text", ["", "fast", "-9600", "9600.5", "٩٦٠٠", "9" * 5000])
def test_invalid_speed(qtbot: QtBot, text: str) -> None:
    widget, _ = make(qtbot, "COM3")
    edit = combo(widget, "baudrate").lineEdit()
    assert edit is not None
    edit.setMaxLength(10000)
    combo(widget, "baudrate").setEditText(text)
    with pytest.raises(ValidationError) as info:
        widget.value()
    assert info.value.field == "serial.baudrate"
    assert info.value.message == "Bağlantı hızı sıfırdan büyük olmalı"
