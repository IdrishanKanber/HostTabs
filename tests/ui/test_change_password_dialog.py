from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton
from pytestqt.qtbot import QtBot

from hosttabs.domain.errors import StorageError, ValidationError, WrongMasterPassword
from hosttabs.ui.dialogs.change_password import ChangePasswordDialog

OLD = "Old-Secret-ğ"
NEW = "New-Secret-ş"
FIELDS = ("old", "new", "repeat")
FILE = "/veri/<b>İşyeri</b>.hosttabs"


class Change:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.error: Exception | None = None

    def __call__(self, old: str, new: str) -> None:
        self.calls.append((old, new))
        if self.error is not None:
            raise self.error


@pytest.fixture
def change() -> Change:
    return Change()


@pytest.fixture
def dialog(qtbot: QtBot, change: Change) -> ChangePasswordDialog:
    dialog = ChangePasswordDialog(FILE, change)
    qtbot.addWidget(dialog)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog


def field(dialog: QDialog, name: str) -> QLineEdit:
    found = dialog.findChild(QLineEdit, name)
    assert found is not None, name
    return found


def fill(dialog: QDialog, *texts: str) -> None:
    for name, text in zip(FIELDS, texts, strict=True):
        field(dialog, name).setText(text)


def texts(dialog: QDialog) -> list[str]:
    return [field(dialog, name).text() for name in FIELDS]


def click(qtbot: QtBot, dialog: QDialog, name: str) -> None:
    button = dialog.findChild(QPushButton, name)
    assert button is not None, name
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def label(dialog: QDialog, name: str) -> str:
    found = dialog.findChild(QLabel, name)
    assert found is not None
    assert found.textFormat() == Qt.TextFormat.PlainText
    return found.text()


def test_texts(dialog: ChangePasswordDialog) -> None:
    assert dialog.windowTitle() == "Parolayı değiştir"
    assert label(dialog, "file") == FILE
    assert label(dialog, "error") == ""
    for name in FIELDS:
        assert field(dialog, name).echoMode() == QLineEdit.EchoMode.Password


def test_change(qtbot: QtBot, dialog: ChangePasswordDialog, change: Change) -> None:
    fill(dialog, OLD, NEW, NEW)
    click(qtbot, dialog, "ok")
    assert change.calls == [(OLD, NEW)]
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert texts(dialog) == ["", "", ""]


def test_mismatch(qtbot: QtBot, dialog: ChangePasswordDialog, change: Change) -> None:
    fill(dialog, OLD, NEW, NEW + " ")
    click(qtbot, dialog, "ok")
    assert label(dialog, "error") == "Parolalar eşleşmiyor"
    assert change.calls == []
    assert dialog.isVisible()


def test_wrong_password(qtbot: QtBot, dialog: ChangePasswordDialog, change: Change) -> None:
    change.error = WrongMasterPassword("Parola yanlış")
    fill(dialog, "wrong", NEW, NEW)
    click(qtbot, dialog, "ok")
    assert label(dialog, "error") == "Parola yanlış"
    assert texts(dialog) == ["", NEW, NEW]  # only the wrong one must be typed again
    assert dialog.focusWidget() is field(dialog, "old")


@pytest.mark.parametrize(
    "problem",
    [
        ValidationError("password", "Parola en az 8 karakter olmalı"),
        StorageError("Dosya <i>yazılamadı</i>"),
    ],
)
def test_other_errors(
    qtbot: QtBot, dialog: ChangePasswordDialog, change: Change, problem: Exception
) -> None:
    change.error = problem
    fill(dialog, OLD, NEW, NEW)
    click(qtbot, dialog, "ok")
    assert label(dialog, "error") == str(problem)
    assert dialog.isVisible()


def test_cancel(qtbot: QtBot, dialog: ChangePasswordDialog, change: Change) -> None:
    fill(dialog, OLD, NEW, NEW)
    click(qtbot, dialog, "cancel")
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert change.calls == []
    assert texts(dialog) == ["", "", ""]


LONG = "Dosya başka bir program tarafından değiştirilmiş. Kilitleyip yeniden açın. " * 2


def assert_nothing_is_cut(dialog: QDialog) -> None:
    for text in dialog.findChildren(QLabel):
        if text.wordWrap():
            assert text.height() >= text.heightForWidth(text.width()), text.text()


def test_width(dialog: ChangePasswordDialog) -> None:
    # Narrower windows cut their own title.
    assert dialog.width() >= 420
    assert_nothing_is_cut(dialog)


def test_long_error_is_not_cut(dialog: ChangePasswordDialog, change: Change) -> None:
    fill(dialog, OLD, NEW, NEW)
    change.error = StorageError(LONG)
    dialog.accept()
    error = dialog.findChild(QLabel, "error")
    assert error is not None
    assert error.text() == LONG
    assert_nothing_is_cut(dialog)
