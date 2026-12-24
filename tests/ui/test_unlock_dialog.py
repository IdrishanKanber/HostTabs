from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton
from pytestqt.qtbot import QtBot

from hosttabs.domain.errors import (
    StorageError,
    ValidationError,
    VaultCorrupted,
    WrongMasterPassword,
)
from hosttabs.ui.dialogs.unlock import UnlockDialog

PASSWORD = "Sup3r-Secret-ğ"
ACCEPTED = QDialog.DialogCode.Accepted
FILE = "/veri/<b>İşyeri</b>.hosttabs"
both = pytest.mark.parametrize("create", [True, False])


class Submit:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.error: Exception | None = None

    def __call__(self, password: str) -> None:
        self.calls.append(password)
        if self.error is not None:
            raise self.error


@pytest.fixture
def submit() -> Submit:
    return Submit()


def open_dialog(qtbot: QtBot, submit: Submit, create: bool) -> UnlockDialog:
    dialog = UnlockDialog(FILE, submit, create)
    qtbot.addWidget(dialog)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog


def field(dialog: QDialog, name: str) -> QLineEdit:
    widget = dialog.findChild(QLineEdit, name)
    assert widget is not None, name
    return widget


def label(dialog: QDialog, name: str) -> str:
    found = dialog.findChild(QLabel, name)
    assert found is not None
    assert found.textFormat() == Qt.TextFormat.PlainText
    return found.text()


def button(dialog: QDialog, name: str) -> QPushButton:
    found = dialog.findChild(QPushButton, name)
    assert found is not None, name
    return found


def click(qtbot: QtBot, dialog: QDialog, name: str) -> None:
    qtbot.mouseClick(button(dialog, name), Qt.MouseButton.LeftButton)


@both
def test_texts(qtbot: QtBot, submit: Submit, create: bool) -> None:
    dialog = open_dialog(qtbot, submit, create)
    assert dialog.windowTitle() == ("Yeni dosya" if create else "Dosyayı aç")
    assert label(dialog, "file") == FILE  # several files may ask for a password
    assert label(dialog, "error") == ""
    assert button(dialog, "ok").text().replace("&", "") == ("Oluştur" if create else "Aç")
    assert button(dialog, "cancel").text().replace("&", "") == "Vazgeç"
    texts = [found.text() for found in dialog.findChildren(QLabel)]
    warning = "Bu parolayı unutursanız dosyadaki hiçbir şey kurtarılamaz."
    assert (warning in texts) is create
    assert (dialog.findChild(QLineEdit, "repeat") is not None) is create
    for edit in dialog.findChildren(QLineEdit):
        assert edit.echoMode() == QLineEdit.EchoMode.Password
    assert dialog.focusWidget() is field(dialog, "password")


def test_create(qtbot: QtBot, submit: Submit) -> None:
    dialog = open_dialog(qtbot, submit, True)
    field(dialog, "password").setText(PASSWORD)
    field(dialog, "repeat").setText(PASSWORD + " ")
    click(qtbot, dialog, "ok")
    assert label(dialog, "error") == "Parolalar eşleşmiyor"
    assert submit.calls == []
    assert dialog.isVisible()
    field(dialog, "repeat").setText(PASSWORD)
    click(qtbot, dialog, "ok")
    assert dialog.result() == ACCEPTED
    assert submit.calls == [PASSWORD]


def test_unlock_wrong_then_right(qtbot: QtBot, submit: Submit) -> None:
    dialog = open_dialog(qtbot, submit, False)
    submit.error = WrongMasterPassword("Parola yanlış")
    field(dialog, "password").setText("wrong")
    click(qtbot, dialog, "ok")
    assert label(dialog, "error") == "Parola yanlış"
    assert dialog.isVisible()
    assert field(dialog, "password").text() == ""
    assert dialog.focusWidget() is field(dialog, "password")  # ready for the next try
    submit.error = None
    field(dialog, "password").setText(PASSWORD)
    qtbot.keyClick(field(dialog, "password"), Qt.Key.Key_Return)
    assert not dialog.isVisible()
    assert dialog.result() == ACCEPTED


@both
@pytest.mark.parametrize(
    "problem",
    [
        VaultCorrupted("Dosya bozuk"),
        StorageError("Dosya <i>okunamadı</i>"),
        ValidationError("password", "Parola en az 8 karakter olmalı"),
    ],
)
def test_other_errors_are_shown(
    qtbot: QtBot, submit: Submit, problem: Exception, create: bool
) -> None:
    dialog = open_dialog(qtbot, submit, create)
    submit.error = problem
    for edit in dialog.findChildren(QLineEdit):
        edit.setText(PASSWORD)
    click(qtbot, dialog, "ok")
    assert label(dialog, "error") == str(problem)
    assert dialog.isVisible()


@both
@pytest.mark.parametrize("name", ["ok", "cancel"])
def test_password_is_not_kept_after_closing(
    qtbot: QtBot, submit: Submit, name: str, create: bool
) -> None:
    dialog = open_dialog(qtbot, submit, create)
    edits = dialog.findChildren(QLineEdit)
    for edit in edits:
        edit.setText(PASSWORD)
    click(qtbot, dialog, name)
    assert not dialog.isVisible()
    assert (dialog.result() == ACCEPTED) is (name == "ok")
    assert submit.calls == ([PASSWORD] if name == "ok" else [])
    assert [edit.text() for edit in edits] == [""] * len(edits)


LONG = "Dosya başka bir program tarafından değiştirilmiş. Kilitleyip yeniden açın. " * 2


def assert_nothing_is_cut(dialog: QDialog) -> None:
    for text in dialog.findChildren(QLabel):
        if text.wordWrap():
            assert text.height() >= text.heightForWidth(text.width()), text.text()


@both
def test_width(qtbot: QtBot, submit: Submit, create: bool) -> None:
    # Narrower windows cut their own title.
    dialog = open_dialog(qtbot, submit, create)
    assert dialog.width() >= 420
    assert_nothing_is_cut(dialog)


@both
def test_long_error_is_not_cut(qtbot: QtBot, submit: Submit, create: bool) -> None:
    dialog = open_dialog(qtbot, submit, create)
    submit.error = StorageError(LONG)
    dialog.accept()
    assert label(dialog, "error") == LONG
    assert_nothing_is_cut(dialog)
