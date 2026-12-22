from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton
from pytestqt.qtbot import QtBot

from termdeck.application.vault_service import VaultService
from termdeck.domain.errors import StorageError, VaultCorrupted
from termdeck.ui.dialogs.unlock import UnlockDialog
from tests.fakes import FakeClock, FakeVault

PASSWORD = "Sup3r-Secret-ğ"
ACCEPTED = QDialog.DialogCode.Accepted


class BrokenVault(FakeVault):
    def __init__(self, error: Exception, master: str | None = None) -> None:
        super().__init__(master)
        self.error = error

    def create(self, master_password: str) -> None:
        raise self.error

    def unlock(self, master_password: str) -> None:
        raise self.error


def open_dialog(qtbot: QtBot, vault: FakeVault) -> tuple[UnlockDialog, VaultService]:
    service = VaultService(vault, FakeClock(), 15)
    dialog = UnlockDialog(service)
    qtbot.addWidget(dialog)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog, service


def field(dialog: QDialog, name: str) -> QLineEdit:
    widget = dialog.findChild(QLineEdit, name)
    assert widget is not None, name
    return widget


def error(dialog: QDialog) -> str:
    label = dialog.findChild(QLabel, "error")
    assert label is not None
    assert label.textFormat() == Qt.TextFormat.PlainText
    return label.text()


def click(qtbot: QtBot, dialog: QDialog, name: str) -> None:
    button = dialog.findChild(QPushButton, name)
    assert button is not None, name
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def button_text(dialog: QDialog, name: str) -> str:
    button = dialog.findChild(QPushButton, name)
    assert button is not None, name
    return button.text().replace("&", "")


def is_open(dialog: QDialog) -> bool:
    return dialog.isVisible()


# --- first start: create ---


def test_create_mode(qtbot: QtBot) -> None:
    dialog, _ = open_dialog(qtbot, FakeVault())
    assert dialog.windowTitle() == "Ana parola oluştur"
    assert button_text(dialog, "ok") == "Oluştur"
    assert button_text(dialog, "cancel") == "Vazgeç"
    for name in ("password", "repeat"):
        assert field(dialog, name).echoMode() == QLineEdit.EchoMode.Password
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert (
        "Ana parolanızı unutursanız kayıtlı şifreler kurtarılamaz. Bağlantı listeniz etkilenmez."
        in texts
    )
    assert error(dialog) == ""


def test_create(qtbot: QtBot) -> None:
    vault = FakeVault()
    dialog, service = open_dialog(qtbot, vault)
    qtbot.keyClicks(field(dialog, "password"), "Sup3r-Secret")
    qtbot.keyClicks(field(dialog, "repeat"), "Sup3r-Secret")
    click(qtbot, dialog, "ok")
    assert not is_open(dialog)
    assert dialog.result() == ACCEPTED
    assert service.is_unlocked()
    assert vault.master == "Sup3r-Secret"


def test_create_mismatch(qtbot: QtBot) -> None:
    vault = FakeVault()
    dialog, _ = open_dialog(qtbot, vault)
    field(dialog, "password").setText(PASSWORD)
    field(dialog, "repeat").setText(PASSWORD + " ")
    click(qtbot, dialog, "ok")
    assert error(dialog) == "Parolalar eşleşmiyor"
    assert is_open(dialog)
    assert vault.master is None
    field(dialog, "repeat").setText(PASSWORD)
    click(qtbot, dialog, "ok")
    assert dialog.result() == ACCEPTED


@pytest.mark.parametrize("password", ["", "short"])
def test_create_too_short(qtbot: QtBot, password: str) -> None:
    vault = FakeVault()
    dialog, _ = open_dialog(qtbot, vault)
    field(dialog, "password").setText(password)
    field(dialog, "repeat").setText(password)
    click(qtbot, dialog, "ok")
    assert error(dialog) == "Ana parola en az 8 karakter olmalı"
    assert is_open(dialog)
    assert vault.master is None


# --- unlock ---


def test_unlock_mode(qtbot: QtBot) -> None:
    dialog, _ = open_dialog(qtbot, FakeVault(PASSWORD))
    assert dialog.windowTitle() == "Kasa kilidini aç"
    assert button_text(dialog, "ok") == "Kilidi aç"
    assert button_text(dialog, "cancel") == "Vazgeç"
    assert field(dialog, "password").echoMode() == QLineEdit.EchoMode.Password
    assert dialog.findChild(QLineEdit, "repeat") is None
    assert dialog.focusWidget() is field(dialog, "password")


def test_unlock_wrong_then_right(qtbot: QtBot) -> None:
    dialog, service = open_dialog(qtbot, FakeVault(PASSWORD))
    field(dialog, "password").setText("wrong password")
    click(qtbot, dialog, "ok")
    assert error(dialog) == "Ana parola yanlış"
    assert is_open(dialog)
    assert not service.is_unlocked()
    assert field(dialog, "password").text() == ""
    assert dialog.focusWidget() is field(dialog, "password")  # ready for the next try
    field(dialog, "password").setText(PASSWORD)
    qtbot.keyClick(field(dialog, "password"), Qt.Key.Key_Return)
    assert not is_open(dialog)
    assert dialog.result() == ACCEPTED
    assert service.is_unlocked()


@pytest.mark.parametrize("master", [None, PASSWORD])
@pytest.mark.parametrize(
    "problem", [VaultCorrupted("Kasa dosyası bozuk"), StorageError("Kasa <i>okunamadı</i>")]
)
def test_other_errors_are_shown(qtbot: QtBot, problem: Exception, master: str | None) -> None:
    dialog, _ = open_dialog(qtbot, BrokenVault(problem, master))
    for edit in dialog.findChildren(QLineEdit):
        edit.setText(PASSWORD)
    click(qtbot, dialog, "ok")
    assert error(dialog) == str(problem)
    assert is_open(dialog)


# --- both ---


@pytest.mark.parametrize("master", [None, PASSWORD])
def test_cancel(qtbot: QtBot, master: str | None) -> None:
    vault = FakeVault(master)
    dialog, service = open_dialog(qtbot, vault)
    for edit in dialog.findChildren(QLineEdit):
        edit.setText(PASSWORD)
    click(qtbot, dialog, "cancel")
    assert not is_open(dialog)
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not service.is_unlocked()
    assert vault.master == master


@pytest.mark.parametrize("master", [None, PASSWORD])
@pytest.mark.parametrize("button", ["ok", "cancel"])
def test_password_is_not_kept_after_closing(qtbot: QtBot, master: str | None, button: str) -> None:
    dialog, _ = open_dialog(qtbot, FakeVault(master))
    edits = dialog.findChildren(QLineEdit)
    for edit in edits:
        edit.setText(PASSWORD)
    click(qtbot, dialog, button)
    assert not is_open(dialog)
    assert [edit.text() for edit in edits] == [""] * len(edits)
