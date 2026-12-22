from __future__ import annotations

from typing import TypeVar

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from termdeck.domain.models import Connection, LoginProfile, Protocol, Secrets, SerialSettings
from termdeck.ui.dialogs.connection_edit import ConnectionEditDialog

W = TypeVar("W", bound=QWidget)
ACCEPTED = QDialog.DialogCode.Accepted
SECRETS = Secrets("Sup3r-Secret-ğ", "Enable-Secret", "Key-Secret")
SECRET_FIELDS = ("password", "enable_secret", "key_passphrase")
SSH = Connection(
    id="id-1",
    name="DC1-SW01",
    protocol=Protocol.SSH,
    group="Müşteri A/İstanbul",
    host="10.0.0.1",
    port=2222,
    username="admin",
    ssh_key_path="/keys/id_ed25519",
    login=LoginProfile(use_enable=True, timeout_seconds=20),
    legacy_ssh=True,
    notes="Kat 2\nKabin 4",
)
TELNET = Connection("id-2", "DC1-SW02", Protocol.TELNET, host="sw2")
SERIAL = Connection(
    "id-3", "Konsol", Protocol.SERIAL, serial=SerialSettings("COM9", 115200, 7, "E", 2, "rtscts")
)


class Unlock:
    """Stands for the unlock dialog. Returns the stored secrets, None if cancelled."""

    def __init__(self, result: Secrets | None = None) -> None:
        self.result = result
        self.calls = 0

    def __call__(self) -> Secrets | None:
        self.calls += 1
        return self.result


def open_dialog(
    qtbot: QtBot,
    existing: Connection | None = None,
    secrets: Secrets | None = Secrets(),  # noqa: B008
    unlock: Unlock | None = None,
    group: str = "",
) -> ConnectionEditDialog:
    dialog = ConnectionEditDialog(
        ["Müşteri A", "Müşteri A/İstanbul"],
        lambda: ["COM3"],
        secrets,
        unlock or Unlock(),
        existing=existing,
        group=group,
    )
    qtbot.addWidget(dialog)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog


def child(dialog: QWidget, kind: type[W], name: str) -> W:
    widget = dialog.findChild(kind, name)
    assert widget is not None, name
    return widget


def edit(dialog: QWidget, name: str) -> QLineEdit:
    return child(dialog, QLineEdit, name)


def click(qtbot: QtBot, dialog: QWidget, name: str) -> None:
    qtbot.mouseClick(child(dialog, QPushButton, name), Qt.MouseButton.LeftButton)


def set_protocol(dialog: QWidget, label: str) -> None:
    box = child(dialog, QComboBox, "protocol")
    index = box.findText(label)
    assert index >= 0
    box.setCurrentIndex(index)


def visible(dialog: QWidget, name: str) -> bool:
    return child(dialog, QWidget, name).isVisibleTo(dialog)


def error(dialog: QWidget) -> str:
    label = child(dialog, QLabel, "error")
    assert label.textFormat() == Qt.TextFormat.PlainText
    return label.text()


def save(qtbot: QtBot, dialog: ConnectionEditDialog) -> Connection:
    click(qtbot, dialog, "ok")
    assert dialog.result() == ACCEPTED, error(dialog)
    return dialog.result_connection()


# --- new connection ---


def test_new_dialog(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert dialog.windowTitle() == "Yeni bağlantı"
    assert child(dialog, QPushButton, "ok").text().replace("&", "") == "Kaydet"
    assert child(dialog, QPushButton, "cancel").text().replace("&", "") == "Vazgeç"
    protocol = child(dialog, QComboBox, "protocol")
    assert [protocol.itemText(i) for i in range(protocol.count())] == ["SSH", "Telnet", "Seri"]
    assert protocol.currentText() == "SSH"
    assert not child(dialog, QCheckBox, "legacy_ssh").isChecked()
    assert dialog.focusWidget() is edit(dialog, "name")
    assert error(dialog) == ""


def test_new_ssh(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    edit(dialog, "name").setText(" SW1 ")
    child(dialog, QComboBox, "group").setEditText(" Müşteri B / Ankara/ ")
    edit(dialog, "host").setText(" 10.0.0.5 ")
    edit(dialog, "username").setText(" admin ")
    edit(dialog, "password").setText(" p w ")
    connection = save(qtbot, dialog)
    assert connection.id
    assert connection == Connection(
        connection.id,
        "SW1",
        Protocol.SSH,
        group="Müşteri B/Ankara",
        host="10.0.0.5",
        username="admin",
    )
    assert dialog.result_secrets() == Secrets(password=" p w ")  # never stripped


def test_every_new_connection_has_its_own_id(qtbot: QtBot) -> None:
    ids = set()
    for _ in range(2):
        dialog = open_dialog(qtbot)
        edit(dialog, "name").setText("SW1")
        edit(dialog, "host").setText("sw1")
        ids.add(save(qtbot, dialog).id)
        assert dialog.result_secrets() is None  # nothing to store
    assert len(ids) == 2


def test_new_serial(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    edit(dialog, "name").setText("Konsol")
    set_protocol(dialog, "Seri")
    connection = save(qtbot, dialog)
    assert connection == Connection(
        connection.id, "Konsol", Protocol.SERIAL, serial=SerialSettings("COM3")
    )


def test_new_connection_in_a_group(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, group="Müşteri A/İstanbul")
    box = child(dialog, QComboBox, "group")
    assert box.currentText() == "Müşteri A/İstanbul"
    assert box.findText("Müşteri A") >= 0


def test_typed_group_is_not_completed(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    line = child(dialog, QComboBox, "group").lineEdit()
    assert line is not None
    assert line.text() == ""
    line.setFocus()
    qtbot.keyClicks(line, "M")
    qtbot.keyClick(line, Qt.Key.Key_Tab)
    assert line.text() == "M"


# --- existing connection ---


@pytest.mark.parametrize("connection", [SSH, TELNET, SERIAL])
def test_unchanged(qtbot: QtBot, connection: Connection) -> None:
    dialog = open_dialog(qtbot, connection, Secrets("a", "b"))
    assert dialog.windowTitle() == "Bağlantıyı düzenle"
    assert save(qtbot, dialog) == connection
    assert dialog.result_secrets() is None


def test_edit_keeps_the_id(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, TELNET)
    edit(dialog, "name").setText("New name")
    edit(dialog, "port").setText("2323")
    child(dialog, QPlainTextEdit, "notes").setPlainText("a\nb")
    connection = save(qtbot, dialog)
    assert (connection.id, connection.name) == ("id-2", "New name")
    assert (connection.port, connection.notes) == (2323, "a\nb")


# --- protocol ---


def test_fields_of_the_protocol(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    child(dialog, QToolButton, "advanced").click()
    network = {"host", "port"}
    only_ssh = {"ssh_key_path", "browse_key", "key_passphrase", "legacy_ssh"}
    always = {"name", "group", "username", "password", "enable_secret", "notes", "auto_login"}
    for label, shown in (
        ("Seri", always | {"device", "baudrate"}),
        ("Telnet", always | network),
        ("SSH", always | network | only_ssh),
    ):
        set_protocol(dialog, label)
        for name in always | network | only_ssh | {"device", "baudrate"}:
            assert visible(dialog, name) == (name in shown), (label, name)


def test_default_port_is_shown(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert edit(dialog, "port").placeholderText() == "22"
    set_protocol(dialog, "Telnet")
    assert edit(dialog, "port").placeholderText() == "23"
    assert edit(dialog, "port").text() == ""


def test_other_protocol_drops_fields_that_do_not_belong(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, SECRETS)
    set_protocol(dialog, "Telnet")
    connection = save(qtbot, dialog)
    assert connection.protocol is Protocol.TELNET
    assert connection.host == SSH.host
    assert connection.ssh_key_path is None
    assert connection.legacy_ssh is False
    assert dialog.result_secrets() == Secrets(SECRETS.password, SECRETS.enable_secret)

    dialog = open_dialog(qtbot, SSH, SECRETS)
    set_protocol(dialog, "Seri")
    connection = save(qtbot, dialog)
    assert (connection.host, connection.port) == (None, None)
    assert connection.serial == SerialSettings("COM3")
    assert connection.username == "admin"


def test_values_survive_a_visit_to_another_protocol(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, SECRETS)
    set_protocol(dialog, "Seri")
    set_protocol(dialog, "SSH")
    assert save(qtbot, dialog) == SSH
    assert dialog.result_secrets() is None


# --- advanced ---


def test_advanced_is_closed_at_first(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    button = child(dialog, QToolButton, "advanced")
    assert button.text() == "Gelişmiş"
    for expected in (False, True, False):
        assert visible(dialog, "legacy_ssh") is expected
        assert visible(dialog, "password_prompt") is expected
        button.click()


def test_legacy_ssh(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    edit(dialog, "name").setText("Old switch")
    edit(dialog, "host").setText("sw")
    child(dialog, QCheckBox, "legacy_ssh").setChecked(True)
    assert save(qtbot, dialog).legacy_ssh is True


def test_enable_password_turns_enable_on(qtbot: QtBot) -> None:
    # The checkbox is hidden under "Gelişmiş"; without it the password would do nothing.
    dialog = open_dialog(qtbot)
    box = child(dialog, QCheckBox, "use_enable")
    qtbot.keyClicks(edit(dialog, "enable_secret"), "a")
    assert box.isChecked()
    box.setChecked(False)
    qtbot.keyClicks(edit(dialog, "enable_secret"), "b")
    assert not box.isChecked()  # the user decided otherwise


def test_opening_does_not_turn_enable_on(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, TELNET, SECRETS)
    assert not child(dialog, QCheckBox, "use_enable").isChecked()


# --- errors ---


@pytest.mark.parametrize(
    ("connection", "name", "text", "message"),
    [
        (SSH, "name", " ", "Ad boş olamaz"),
        (SSH, "host", " ", "Adres boş olamaz"),
        (SSH, "port", "0", "Port 1 ile 65535 arasında olmalı"),
        (SSH, "port", "65536", "Port 1 ile 65535 arasında olmalı"),
        (SSH, "port", "ssh", "Port 1 ile 65535 arasında olmalı"),
        (SSH, "port", "٢٢", "Port 1 ile 65535 arasında olmalı"),
        (SSH, "port", "9" * 5000, "Port 1 ile 65535 arasında olmalı"),
        (SSH, "password_prompt", "(", "Geçersiz düzenli ifade"),
        (SERIAL, "device", " ", "Seri cihaz adı boş olamaz"),
        (SERIAL, "baudrate", "x", "Bağlantı hızı sıfırdan büyük olmalı"),
    ],
)
def test_error_is_shown_at_its_field(
    qtbot: QtBot, connection: Connection, name: str, text: str, message: str
) -> None:
    dialog = open_dialog(qtbot, connection)
    widget = child(dialog, QWidget, name)
    line = widget.lineEdit() if isinstance(widget, QComboBox) else widget
    assert isinstance(line, QLineEdit)
    original = line.text()
    line.setText(text)
    child(dialog, QPushButton, "cancel").setFocus()
    click(qtbot, dialog, "ok")
    assert dialog.isVisible()
    assert error(dialog) == message
    assert dialog.focusWidget() in (widget, line)
    assert widget.isVisibleTo(dialog)  # "Gelişmiş" is opened if needed
    line.setText(original)
    assert save(qtbot, dialog) == connection


def test_hidden_fields_cannot_block_saving(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SERIAL)
    set_protocol(dialog, "Telnet")
    child(dialog, QComboBox, "baudrate").setEditText("x")
    edit(dialog, "host").setText("sw")
    assert save(qtbot, dialog).serial is None
    dialog = open_dialog(qtbot, SSH)
    edit(dialog, "port").setText("x")
    set_protocol(dialog, "Seri")
    assert save(qtbot, dialog).port is None


def test_cancel(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH)
    edit(dialog, "name").setText("")
    click(qtbot, dialog, "cancel")
    assert not dialog.isVisible()
    assert dialog.result() == QDialog.DialogCode.Rejected


# --- passwords ---


def test_stored_passwords_are_shown_hidden(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, SECRETS)
    assert not visible(dialog, "unlock")
    show = child(dialog, QCheckBox, "show_secrets")
    assert show.text().replace("&", "") == "Şifreleri göster"
    for checked, mode in (
        (False, QLineEdit.EchoMode.Password),
        (True, QLineEdit.EchoMode.Normal),
        (False, QLineEdit.EchoMode.Password),
    ):
        show.setChecked(checked)
        for name in SECRET_FIELDS:
            assert edit(dialog, name).echoMode() == mode
    assert [edit(dialog, n).text() for n in SECRET_FIELDS] == [
        SECRETS.password,
        SECRETS.enable_secret,
        SECRETS.key_passphrase,
    ]


def test_changing_one_password_keeps_the_others(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, SECRETS)
    edit(dialog, "password").setText("new")
    save(qtbot, dialog)
    assert dialog.result_secrets() == Secrets("new", "Enable-Secret", "Key-Secret")


def test_removing_all_passwords(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, SECRETS)
    for name in SECRET_FIELDS:
        edit(dialog, name).clear()
    save(qtbot, dialog)
    assert dialog.result_secrets() == Secrets()  # not None: they must be deleted


def test_locked_vault(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, None)
    assert visible(dialog, "unlock")
    assert child(dialog, QPushButton, "unlock").text().replace("&", "") == "Kilidi aç"
    for name in SECRET_FIELDS:
        assert not edit(dialog, name).isEnabled()
    edit(dialog, "name").setText("New name")
    assert save(qtbot, dialog).name == "New name"
    assert dialog.result_secrets() is None  # the stored ones stay


def test_unlock_loads_the_stored_passwords(qtbot: QtBot) -> None:
    unlock = Unlock(None)
    dialog = open_dialog(qtbot, SSH, None, unlock)
    click(qtbot, dialog, "unlock")  # cancelled by the user
    assert unlock.calls == 1
    assert visible(dialog, "unlock")
    assert not edit(dialog, "password").isEnabled()
    unlock.result = SECRETS
    click(qtbot, dialog, "unlock")
    assert unlock.calls == 2
    assert not visible(dialog, "unlock")
    assert edit(dialog, "password").isEnabled()
    # Without the stored values, saving a new password would delete the other two.
    edit(dialog, "password").setText("new")
    save(qtbot, dialog)
    assert dialog.result_secrets() == Secrets("new", "Enable-Secret", "Key-Secret")


def test_unlock_alone_changes_nothing(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, SSH, None, Unlock(SECRETS))
    click(qtbot, dialog, "unlock")
    save(qtbot, dialog)
    assert dialog.result_secrets() is None


@pytest.mark.parametrize("button", ["ok", "cancel"])
def test_passwords_are_not_kept_in_the_fields(qtbot: QtBot, button: str) -> None:
    dialog = open_dialog(qtbot, SSH, SECRETS)
    edit(dialog, "password").setText("new")
    click(qtbot, dialog, button)
    assert not dialog.isVisible()
    assert [edit(dialog, name).text() for name in SECRET_FIELDS] == ["", "", ""]


# --- key file ---


def test_browse_key(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    chosen = ["/home/me/.ssh/id_rsa", ""]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (chosen.pop(0), ""))
    dialog = open_dialog(qtbot, SSH)
    click(qtbot, dialog, "browse_key")
    assert edit(dialog, "ssh_key_path").text() == "/home/me/.ssh/id_rsa"
    click(qtbot, dialog, "browse_key")  # cancelled
    assert save(qtbot, dialog).ssh_key_path == "/home/me/.ssh/id_rsa"
