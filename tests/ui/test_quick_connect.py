from __future__ import annotations

from typing import TypeVar

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from hosttabs.domain.models import Connection, LoginProfile, Protocol, SerialSettings
from hosttabs.ui.quick_connect import QuickConnectDialog, QuickConnectForm

W = TypeVar("W", bound=QWidget)
MANUAL = LoginProfile(auto_login=False)


class Bench:
    def __init__(self, qtbot: QtBot) -> None:
        self.qtbot = qtbot
        self.ports = ["COM3"]
        self.port_calls = 0
        self.requests: list[Connection] = []
        self.form = QuickConnectForm(self.list_ports)
        qtbot.addWidget(self.form)
        self.form.connect_requested.connect(self.requests.append)
        with qtbot.waitExposed(self.form):
            self.form.show()

    def list_ports(self) -> list[str]:
        self.port_calls += 1
        return list(self.ports)

    def child(self, kind: type[W], name: str) -> W:
        found = self.form.findChild(kind, name)
        assert found is not None, name
        return found

    def edit(self, name: str) -> QLineEdit:
        return self.child(QLineEdit, name)

    def protocol(self, label: str) -> None:
        box = self.child(QComboBox, "quick_protocol")
        assert box.findText(label) >= 0
        box.setCurrentText(label)

    def visible(self, name: str) -> bool:
        found = self.form.findChild(QWidget, name)
        return found is not None and found.isVisibleTo(self.form)

    def click(self) -> None:
        self.child(QPushButton, "quick_ok").click()

    @property
    def error(self) -> str:
        label = self.child(QLabel, "quick_error")
        assert label.textFormat() == Qt.TextFormat.PlainText
        return label.text()


@pytest.fixture
def bench(qtbot: QtBot) -> Bench:
    return Bench(qtbot)


# --- form ---


def test_first_look(bench: Bench) -> None:
    box = bench.child(QComboBox, "quick_protocol")
    assert [box.itemText(i) for i in range(box.count())] == ["SSH", "Telnet", "Seri"]
    assert box.currentText() == "SSH"
    assert bench.edit("quick_host").text() == ""
    assert not bench.child(QCheckBox, "quick_legacy").isChecked()
    assert bench.child(QPushButton, "quick_ok").text().replace("&", "") == "Bağlan"
    assert bench.error == ""
    assert "Hızlı bağlantı" in [label.text() for label in bench.form.findChildren(QLabel)]


def test_focus(bench: Bench) -> None:
    bench.edit("quick_host").setText("old")
    bench.child(QPushButton, "quick_ok").setFocus()
    bench.form.focus_address()
    assert bench.form.focusWidget() is bench.edit("quick_host")
    bench.qtbot.keyClicks(bench.edit("quick_host"), "new")
    assert bench.edit("quick_host").text() == "new"  # typing replaces the old address


def test_fields_of_the_protocol(bench: Bench) -> None:
    names = ("quick_host", "quick_port", "quick_legacy", "device", "baudrate")
    for label, expected in (
        ("SSH", (True, True, True, False, False)),
        ("Telnet", (True, True, False, False, False)),
        ("Seri", (False, False, False, True, True)),
        ("SSH", (True, True, True, False, False)),
    ):
        bench.protocol(label)
        assert tuple(bench.visible(name) for name in names) == expected, label


def test_default_port_is_shown(bench: Bench) -> None:
    assert bench.edit("quick_port").placeholderText() == "22"
    bench.protocol("Telnet")
    assert bench.edit("quick_port").placeholderText() == "23"


def test_ssh(bench: Bench) -> None:
    bench.edit("quick_host").setText("10.0.0.5")
    bench.click()
    [connection] = bench.requests
    assert len(connection.id) == 32
    assert connection == Connection(connection.id, "10.0.0.5", Protocol.SSH, host="10.0.0.5")
    bench.click()
    assert bench.requests[1].id != connection.id


def test_ssh_with_port_and_old_algorithms(bench: Bench) -> None:
    bench.edit("quick_host").setText("sw1")
    bench.edit("quick_port").setText("2222")
    bench.child(QCheckBox, "quick_legacy").setChecked(True)
    bench.click()
    [connection] = bench.requests
    assert (connection.port, connection.legacy_ssh) == (2222, True)


def test_telnet(bench: Bench) -> None:
    bench.child(QCheckBox, "quick_legacy").setChecked(True)  # belongs to SSH only
    bench.protocol("Telnet")
    bench.edit("quick_host").setText("sw1")
    bench.click()
    [c] = bench.requests
    # The device asks in the terminal, there is nothing to log in with.
    assert c == Connection(c.id, "sw1", Protocol.TELNET, host="sw1", login=MANUAL)


def test_serial(bench: Bench) -> None:
    bench.edit("quick_host").setText("sw1")
    bench.edit("quick_port").setText("x")  # a hidden field cannot block the connection
    bench.protocol("Seri")
    bench.child(QComboBox, "device").setEditText(" COM9 ")
    bench.child(QComboBox, "baudrate").setEditText("115200")
    bench.click()
    [c] = bench.requests
    serial = SerialSettings("COM9", 115200)
    assert c == Connection(c.id, "COM9", Protocol.SERIAL, serial=serial, login=MANUAL)


def test_serial_ports_are_fresh(bench: Bench) -> None:
    assert bench.port_calls == 0  # slow on some computers, and most users need SSH
    bench.protocol("Seri")
    device = bench.child(QComboBox, "device")
    assert device.currentText() == "COM3"
    bench.protocol("SSH")
    bench.ports.append("COM4")  # the console cable was plugged in
    bench.protocol("Seri")
    assert [device.itemText(i) for i in range(device.count())] == ["COM3", "COM4"]
    assert device.currentText() == "COM3"


def test_address_is_trimmed(bench: Bench) -> None:
    bench.edit("quick_host").setText("  10.0.0.5\t")
    bench.edit("quick_port").setText(" 22 ")
    bench.click()
    [connection] = bench.requests
    assert (connection.name, connection.host, connection.port) == ("10.0.0.5", "10.0.0.5", 22)


@pytest.mark.parametrize("name", ["quick_host", "quick_port"])
@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_connects_once(bench: Bench, name: str, key: Qt.Key) -> None:
    bench.edit("quick_host").setText("sw1")
    bench.qtbot.keyClick(bench.edit(name), key)
    assert len(bench.requests) == 1


@pytest.mark.parametrize("name", ["device", "baudrate"])
def test_enter_in_a_serial_field(bench: Bench, name: str) -> None:
    bench.protocol("Seri")
    field = bench.child(QComboBox, name).lineEdit()
    assert field is not None
    bench.qtbot.keyClick(field, Qt.Key.Key_Return)
    assert len(bench.requests) == 1


@pytest.mark.parametrize(
    ("host", "port", "focus", "message"),
    [
        ("", "", "quick_host", "Adres boş olamaz"),
        ("  ", "", "quick_host", "Adres boş olamaz"),
        ("sw1", "0", "quick_port", "Port 1 ile 65535 arasında olmalı"),
        ("sw1", "65536", "quick_port", "Port 1 ile 65535 arasında olmalı"),
        ("sw1", "ssh", "quick_port", "Port 1 ile 65535 arasında olmalı"),
        ("sw1", "²", "quick_port", "Port 1 ile 65535 arasında olmalı"),
    ],
)
def test_errors(bench: Bench, host: str, port: str, focus: str, message: str) -> None:
    bench.edit("quick_host").setText(host)
    bench.edit("quick_port").setText(port)
    bench.click()
    assert bench.requests == []
    assert bench.error == message
    assert bench.form.focusWidget() is bench.edit(focus)
    bench.edit("quick_host").setText("sw1")
    bench.edit("quick_port").setText("")
    bench.click()
    assert len(bench.requests) == 1
    assert bench.error == ""


@pytest.mark.parametrize(
    ("name", "text", "message"),
    [
        ("device", " ", "Seri cihaz adı boş olamaz"),
        ("baudrate", "x", "Bağlantı hızı sıfırdan büyük olmalı"),
    ],
)
def test_serial_errors(bench: Bench, name: str, text: str, message: str) -> None:
    bench.protocol("Seri")
    bench.child(QComboBox, name).setEditText(text)
    bench.click()
    assert bench.requests == []
    assert bench.error == message


# --- the same form in a window ---


def open_dialog(qtbot: QtBot) -> tuple[QuickConnectDialog, list[Connection]]:
    dialog = QuickConnectDialog(lambda: ["COM3"])
    qtbot.addWidget(dialog)
    form = dialog.findChild(QuickConnectForm)
    assert form is not None
    requests: list[Connection] = []
    form.connect_requested.connect(requests.append)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog, requests


@pytest.mark.parametrize("how", ["enter", "click"])
def test_dialog(qtbot: QtBot, how: str) -> None:
    dialog, requests = open_dialog(qtbot)
    assert dialog.windowTitle() == "Hızlı bağlantı"
    assert dialog.width() >= 420
    host = dialog.findChild(QLineEdit, "quick_host")
    ok = dialog.findChild(QPushButton, "quick_ok")
    assert host is not None
    assert ok is not None
    assert dialog.focusWidget() is host
    host.setText("sw1")
    if how == "enter":
        qtbot.keyClick(host, Qt.Key.Key_Return)
    else:
        ok.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert len(requests) == 1  # Enter must not press the button as well
    assert dialog.result_connection() == requests[0]


def test_enter_in_the_serial_field_of_the_dialog(qtbot: QtBot) -> None:
    dialog, requests = open_dialog(qtbot)
    protocol = dialog.findChild(QComboBox, "quick_protocol")
    assert protocol is not None
    protocol.setCurrentText("Seri")
    device = dialog.findChild(QComboBox, "device")
    assert device is not None
    field = device.lineEdit()
    assert field is not None
    qtbot.keyClick(field, Qt.Key.Key_Return)
    assert len(requests) == 1  # not "Yenile"
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_dialog_stays_open_after_an_error(qtbot: QtBot) -> None:
    dialog, requests = open_dialog(qtbot)
    host = dialog.findChild(QLineEdit, "quick_host")
    assert host is not None
    qtbot.keyClick(host, Qt.Key.Key_Return)
    assert dialog.isVisible()
    assert requests == []


@pytest.mark.parametrize("how", ["escape", "click"])
def test_dialog_cancel(qtbot: QtBot, how: str) -> None:
    dialog, requests = open_dialog(qtbot)
    cancel = dialog.findChild(QPushButton, "cancel")
    assert cancel is not None
    assert cancel.text().replace("&", "") == "Vazgeç"
    if how == "escape":
        qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    else:
        cancel.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.isVisible()
    assert requests == []
