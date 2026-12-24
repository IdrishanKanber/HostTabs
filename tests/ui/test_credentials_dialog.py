from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QLineEdit, QPushButton
from pytestqt.qtbot import QtBot

from hosttabs.ui.dialogs.credentials import CredentialsDialog

ACCEPTED = QDialog.DialogCode.Accepted
NAME = "<b>DC1</b>-SW01"
LONG = "Kimlik doğrulama başarısız. " * 6


def open_dialog(
    qtbot: QtBot,
    username: str = "",
    password: str = "",
    can_save: bool = True,
    error: str = "",
) -> CredentialsDialog:
    dialog = CredentialsDialog(NAME, username, password, can_save, error)
    qtbot.addWidget(dialog)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog


def field(dialog: QDialog, name: str) -> QLineEdit:
    found = dialog.findChild(QLineEdit, name)
    assert found is not None, name
    return found


def button(dialog: QDialog, name: str) -> QPushButton:
    found = dialog.findChild(QPushButton, name)
    assert found is not None, name
    return found


def error(dialog: QDialog) -> str:
    label = dialog.findChild(QLabel, "error")
    assert label is not None
    assert label.textFormat() == Qt.TextFormat.PlainText
    assert label.height() >= label.heightForWidth(label.width())
    return label.text()


def test_texts(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert dialog.windowTitle() == "Giriş bilgileri"
    assert dialog.width() >= 420
    name = dialog.findChild(QLabel, "name")
    assert name is not None
    assert name.textFormat() == Qt.TextFormat.PlainText
    assert name.text() == NAME
    assert button(dialog, "ok").text().replace("&", "") == "Bağlan"
    assert button(dialog, "cancel").text().replace("&", "") == "Vazgeç"
    assert field(dialog, "password").echoMode() == QLineEdit.EchoMode.Password
    assert error(dialog) == ""


@pytest.mark.parametrize(("username", "focus"), [("", "username"), ("admin", "password")])
def test_first_empty_field_has_the_focus(qtbot: QtBot, username: str, focus: str) -> None:
    dialog = open_dialog(qtbot, username)
    assert field(dialog, "username").text() == username
    assert dialog.focusWidget() is field(dialog, focus)


def test_result(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    qtbot.keyClicks(field(dialog, "username"), " admin ")
    qtbot.keyClicks(field(dialog, "password"), " p w ")
    qtbot.keyClick(field(dialog, "password"), Qt.Key.Key_Return)
    assert dialog.result() == ACCEPTED
    assert dialog.result_username() == "admin"
    assert dialog.result_password() == " p w "  # spaces can belong to a password
    assert not dialog.save_requested()


def test_given_password_is_kept(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, "", "stored")
    field(dialog, "username").setText("admin")
    button(dialog, "ok").click()
    assert dialog.result_password() == "stored"


def test_save_box(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, "admin")
    box = dialog.findChild(QCheckBox, "save")
    assert box is not None
    assert box.text().replace("&", "") == "Dosyaya kaydet"
    assert not box.isChecked()  # nothing is stored unless the user wants it
    box.setChecked(True)
    button(dialog, "ok").click()
    assert dialog.save_requested()


def test_no_save_box_without_a_file(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, "admin", can_save=False)
    assert dialog.findChild(QCheckBox, "save") is None
    button(dialog, "ok").click()
    assert not dialog.save_requested()


@pytest.mark.parametrize("username", ["", "  "])
def test_username_is_needed(qtbot: QtBot, username: str) -> None:
    dialog = open_dialog(qtbot, username)
    field(dialog, "password").setText("x")
    button(dialog, "ok").click()
    assert dialog.isVisible()
    assert error(dialog) == "Kullanıcı adı boş olamaz"
    assert dialog.focusWidget() is field(dialog, "username")


def test_password_may_be_empty(qtbot: QtBot) -> None:
    # The factory setting of some devices.
    dialog = open_dialog(qtbot, "admin")
    button(dialog, "ok").click()
    assert dialog.result() == ACCEPTED
    assert dialog.result_password() == ""


def test_error_is_shown(qtbot: QtBot) -> None:
    assert error(open_dialog(qtbot, "admin", error=LONG)) == LONG


@pytest.mark.parametrize("name", ["ok", "cancel"])
def test_password_is_not_kept_in_the_field(qtbot: QtBot, name: str) -> None:
    dialog = open_dialog(qtbot, "admin", "stored")
    button(dialog, name).click()
    assert not dialog.isVisible()
    assert field(dialog, "password").text() == ""
    assert dialog.result_password() == ("stored" if name == "ok" else "")
