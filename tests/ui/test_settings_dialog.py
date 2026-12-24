from __future__ import annotations

from typing import TypeVar

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFontComboBox,
    QPushButton,
    QSpinBox,
    QWidget,
)
from pytestqt.qtbot import QtBot

from hosttabs.domain.models import Settings
from hosttabs.ui.dialogs.settings import SettingsDialog

W = TypeVar("W", bound=QWidget)
# Not installed anywhere, so the tests do not depend on the fonts of the computer.
FONT = "HostTabs Test Mono"
CHANGED = Settings(
    font_family=FONT,
    font_size=14,
    auto_lock_minutes=0,
    scrollback_lines=1234,
    backspace_sends_ctrl_h=True,
)


def open_dialog(qtbot: QtBot, settings: Settings | None = None) -> SettingsDialog:
    dialog = SettingsDialog(settings or Settings())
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


# --- settings ---


def test_labels(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert dialog.findChild(QPushButton, "change_master") is None  # every file has its own password
    assert dialog.windowTitle() == "Ayarlar"
    assert child(dialog, QPushButton, "ok").text().replace("&", "") == "Kaydet"
    assert child(dialog, QPushButton, "cancel").text().replace("&", "") == "Vazgeç"
    combo = child(dialog, QFontComboBox, "font_family")
    assert combo.fontFilters() == QFontComboBox.FontFilter.MonospacedFonts
    assert child(dialog, QSpinBox, "auto_lock").specialValueText() == "Kapalı"


@pytest.mark.parametrize("settings", [Settings(), CHANGED])
def test_values_round_trip(qtbot: QtBot, settings: Settings) -> None:
    dialog = open_dialog(qtbot, settings)
    assert dialog.result_settings() == settings
    click(qtbot, dialog, "ok")
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.result_settings() == settings


def test_change_every_value(qtbot: QtBot) -> None:
    original = Settings()
    dialog = open_dialog(qtbot, original)
    child(dialog, QCheckBox, "default_font").setChecked(False)
    child(dialog, QFontComboBox, "font_family").setEditText(FONT)
    child(dialog, QSpinBox, "font_size").setValue(14)
    child(dialog, QSpinBox, "auto_lock").setValue(0)
    child(dialog, QSpinBox, "scrollback").setValue(1234)
    child(dialog, QCheckBox, "backspace_ctrl_h").setChecked(True)
    assert dialog.result_settings() == CHANGED
    assert original == Settings()


def test_default_font(qtbot: QtBot) -> None:
    # An empty family means the system font; the font list cannot show that.
    dialog = open_dialog(qtbot, CHANGED)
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


def test_default_font_is_checked_at_the_start(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert child(dialog, QCheckBox, "default_font").isChecked()
    assert not child(dialog, QFontComboBox, "font_family").isEnabled()


@pytest.mark.parametrize(
    ("name", "low", "high"),
    [("font_size", 6, 72), ("auto_lock", 0, 1440), ("scrollback", 0, 20000)],
)
def test_ranges(qtbot: QtBot, name: str, low: int, high: int) -> None:
    dialog = open_dialog(qtbot)
    box = child(dialog, QSpinBox, name)
    assert (box.minimum(), box.maximum()) == (low, high)


@pytest.mark.parametrize(
    ("value", "expected"), [(-(10**12), (6, 0, 0)), (10**12, (72, 1440, 20000))]
)
def test_values_out_of_range_in_the_file(
    qtbot: QtBot, value: int, expected: tuple[int, int, int]
) -> None:
    dialog = open_dialog(qtbot, Settings("", value, value, value))
    assert dialog.result_settings() == Settings("", *expected)


def test_cancel(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    click(qtbot, dialog, "cancel")
    assert not dialog.isVisible()
    assert dialog.result() == QDialog.DialogCode.Rejected


def test_width(qtbot: QtBot) -> None:
    assert open_dialog(qtbot).width() >= 420
