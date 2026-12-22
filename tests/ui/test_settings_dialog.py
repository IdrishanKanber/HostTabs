from __future__ import annotations

from typing import TypeVar

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFontComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QWidget,
)
from pytestqt.qtbot import QtBot

from termdeck.domain.errors import StorageError, ValidationError, WrongMasterPassword
from termdeck.domain.models import Settings
from termdeck.ui.dialogs.settings import SettingsDialog

W = TypeVar("W", bound=QWidget)
OLD = "Old-Secret-ğ"
NEW = "New-Secret-ş"
MASTER_FIELDS = ("old_master", "new_master", "repeat_master")
# Not installed anywhere, so the tests do not depend on the fonts of the computer.
FONT = "TermDeck Test Mono"
CHANGED = Settings(
    font_family=FONT,
    font_size=14,
    auto_lock_minutes=0,
    scrollback_lines=1234,
    backspace_sends_ctrl_h=True,
)


class ChangeMaster:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.error: Exception | None = None

    def __call__(self, old: str, new: str) -> None:
        self.calls.append((old, new))
        if self.error is not None:
            raise self.error


@pytest.fixture
def change_master() -> ChangeMaster:
    return ChangeMaster()


def open_dialog(
    qtbot: QtBot, change_master: ChangeMaster, settings: Settings | None = None
) -> SettingsDialog:
    dialog = SettingsDialog(settings or Settings(), change_master)
    qtbot.addWidget(dialog)
    with qtbot.waitExposed(dialog):
        dialog.open()
    return dialog


def child(dialog: QDialog, kind: type[W], name: str) -> W:
    widget = dialog.findChild(kind, name)
    assert widget is not None, name
    return widget


def click(qtbot: QtBot, dialog: QDialog, name: str) -> None:
    qtbot.mouseClick(child(dialog, QPushButton, name), Qt.MouseButton.LeftButton)


def fill_master(dialog: QDialog, old: str, new: str, repeat: str) -> None:
    for name, text in zip(MASTER_FIELDS, (old, new, repeat), strict=True):
        child(dialog, QLineEdit, name).setText(text)


def master_texts(dialog: QDialog) -> list[str]:
    return [child(dialog, QLineEdit, name).text() for name in MASTER_FIELDS]


def status(dialog: QDialog) -> str:
    label = child(dialog, QLabel, "master_status")
    assert label.textFormat() == Qt.TextFormat.PlainText
    return label.text()


# --- settings ---


def test_labels(qtbot: QtBot, change_master: ChangeMaster) -> None:
    dialog = open_dialog(qtbot, change_master)
    assert dialog.windowTitle() == "Ayarlar"
    assert child(dialog, QPushButton, "ok").text().replace("&", "") == "Kaydet"
    assert child(dialog, QPushButton, "cancel").text().replace("&", "") == "Vazgeç"
    combo = child(dialog, QFontComboBox, "font_family")
    assert combo.fontFilters() == QFontComboBox.FontFilter.MonospacedFonts
    assert child(dialog, QSpinBox, "auto_lock").specialValueText() == "Kapalı"


@pytest.mark.parametrize("settings", [Settings(), CHANGED])
def test_values_round_trip(qtbot: QtBot, change_master: ChangeMaster, settings: Settings) -> None:
    dialog = open_dialog(qtbot, change_master, settings)
    assert dialog.result_settings() == settings
    click(qtbot, dialog, "ok")
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.result_settings() == settings


def test_change_every_value(qtbot: QtBot, change_master: ChangeMaster) -> None:
    original = Settings()
    dialog = open_dialog(qtbot, change_master, original)
    child(dialog, QCheckBox, "default_font").setChecked(False)
    child(dialog, QFontComboBox, "font_family").setCurrentFont(QFont(FONT))
    child(dialog, QSpinBox, "font_size").setValue(14)
    child(dialog, QSpinBox, "auto_lock").setValue(0)
    child(dialog, QSpinBox, "scrollback").setValue(1234)
    child(dialog, QCheckBox, "backspace_ctrl_h").setChecked(True)
    assert dialog.result_settings() == CHANGED
    assert original == Settings()


def test_default_font(qtbot: QtBot, change_master: ChangeMaster) -> None:
    # An empty family means the system font; the font list cannot show that.
    dialog = open_dialog(qtbot, change_master, CHANGED)
    default = child(dialog, QCheckBox, "default_font")
    combo = child(dialog, QFontComboBox, "font_family")
    assert not default.isChecked()
    assert combo.isEnabled()
    default.setChecked(True)
    assert not combo.isEnabled()
    assert dialog.result_settings().font_family == ""
    default.setChecked(False)
    assert combo.isEnabled()
    assert dialog.result_settings().font_family == FONT


def test_default_font_is_checked_at_the_start(qtbot: QtBot, change_master: ChangeMaster) -> None:
    dialog = open_dialog(qtbot, change_master)
    assert child(dialog, QCheckBox, "default_font").isChecked()
    assert not child(dialog, QFontComboBox, "font_family").isEnabled()


@pytest.mark.parametrize(
    ("name", "low", "high"),
    [("font_size", 6, 72), ("auto_lock", 0, 1440), ("scrollback", 0, 20000)],
)
def test_ranges(qtbot: QtBot, change_master: ChangeMaster, name: str, low: int, high: int) -> None:
    dialog = open_dialog(qtbot, change_master)
    box = child(dialog, QSpinBox, name)
    assert (box.minimum(), box.maximum()) == (low, high)


@pytest.mark.parametrize(
    ("value", "expected"), [(-(10**12), (6, 0, 0)), (10**12, (72, 1440, 20000))]
)
def test_values_out_of_range_in_the_file(
    qtbot: QtBot, change_master: ChangeMaster, value: int, expected: tuple[int, int, int]
) -> None:
    dialog = open_dialog(qtbot, change_master, Settings("", value, value, value))
    assert dialog.result_settings() == Settings("", *expected)


def test_cancel(qtbot: QtBot, change_master: ChangeMaster) -> None:
    dialog = open_dialog(qtbot, change_master)
    click(qtbot, dialog, "cancel")
    assert not dialog.isVisible()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert change_master.calls == []


# --- master password ---


def test_change_master(qtbot: QtBot, change_master: ChangeMaster) -> None:
    dialog = open_dialog(qtbot, change_master)
    for name in MASTER_FIELDS:
        assert child(dialog, QLineEdit, name).echoMode() == QLineEdit.EchoMode.Password
    assert status(dialog) == ""
    fill_master(dialog, OLD, NEW, NEW)
    click(qtbot, dialog, "change_master")
    assert change_master.calls == [(OLD, NEW)]
    assert status(dialog) == "Ana parola değiştirildi"
    assert master_texts(dialog) == ["", "", ""]
    assert dialog.isVisible()


def test_change_master_mismatch(qtbot: QtBot, change_master: ChangeMaster) -> None:
    dialog = open_dialog(qtbot, change_master)
    fill_master(dialog, OLD, NEW, NEW + " ")
    click(qtbot, dialog, "change_master")
    assert status(dialog) == "Parolalar eşleşmiyor"
    assert change_master.calls == []


def test_change_master_wrong_password(qtbot: QtBot, change_master: ChangeMaster) -> None:
    change_master.error = WrongMasterPassword("Ana parola yanlış")
    dialog = open_dialog(qtbot, change_master)
    fill_master(dialog, "wrong", NEW, NEW)
    click(qtbot, dialog, "change_master")
    assert status(dialog) == "Ana parola yanlış"
    assert master_texts(dialog) == ["", NEW, NEW]  # only the wrong one must be typed again
    assert dialog.focusWidget() is child(dialog, QLineEdit, "old_master")
    change_master.error = None
    child(dialog, QLineEdit, "old_master").setText(OLD)
    click(qtbot, dialog, "change_master")
    assert status(dialog) == "Ana parola değiştirildi"


@pytest.mark.parametrize(
    "problem",
    [
        ValidationError("master_password", "Ana parola en az 8 karakter olmalı"),
        StorageError("Kasa dosyası <i>yazılamadı</i>"),
    ],
)
def test_change_master_other_errors(
    qtbot: QtBot, change_master: ChangeMaster, problem: Exception
) -> None:
    change_master.error = problem
    dialog = open_dialog(qtbot, change_master)
    fill_master(dialog, OLD, NEW, NEW)
    click(qtbot, dialog, "change_master")
    assert status(dialog) == str(problem)
    assert dialog.isVisible()


@pytest.mark.parametrize("name", MASTER_FIELDS)
@pytest.mark.parametrize("by_enter", [False, True])
def test_save_does_not_silently_skip_the_master_password(
    qtbot: QtBot, change_master: ChangeMaster, name: str, by_enter: bool
) -> None:
    # Otherwise the user believes that the master password was changed.
    dialog = open_dialog(qtbot, change_master)
    edit = child(dialog, QLineEdit, name)
    edit.setText(NEW)
    if by_enter:
        qtbot.keyClick(edit, Qt.Key.Key_Return)
    else:
        click(qtbot, dialog, "ok")
    assert dialog.isVisible()
    assert change_master.calls == []
    assert status(dialog) == "Ana parola henüz değiştirilmedi. Değiştirin veya alanları boşaltın."
    fill_master(dialog, "", "", "")
    click(qtbot, dialog, "ok")
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_passwords_are_not_kept_after_cancel(qtbot: QtBot, change_master: ChangeMaster) -> None:
    dialog = open_dialog(qtbot, change_master)
    fill_master(dialog, OLD, NEW, NEW)
    click(qtbot, dialog, "cancel")
    assert not dialog.isVisible()
    assert master_texts(dialog) == ["", "", ""]
