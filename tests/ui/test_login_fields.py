from __future__ import annotations

from typing import TypeVar

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QLineEdit, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from hosttabs.domain.models import LoginProfile
from hosttabs.ui.dialogs.login_fields import LoginFieldsWidget

W = TypeVar("W", bound=QWidget)
TEXTS = ("username_prompt", "password_prompt", "user_mode_prompt", "enable_command")
CUSTOM = LoginProfile(
    auto_login=False,
    use_enable=True,
    username_prompt=r"Kullanıcı:\s*$",
    password_prompt=r" Parola: $",
    user_mode_prompt=r"\$ $",
    enable_command="super",
    timeout_seconds=2.5,
)


@pytest.fixture
def widget(qtbot: QtBot) -> LoginFieldsWidget:
    fields = LoginFieldsWidget()
    qtbot.addWidget(fields)
    with qtbot.waitExposed(fields):
        fields.show()
    return fields


def child(parent: QWidget, kind: type[W], name: str) -> W:
    found = parent.findChild(kind, name)
    assert found is not None, name
    return found


def test_defaults(widget: LoginFieldsWidget) -> None:
    assert widget.value() == LoginProfile()
    for name, label in (("auto_login", "Otomatik giriş"), ("use_enable", "Enable moduna geç")):
        assert child(widget, QCheckBox, name).text().replace("&", "") == label


@pytest.mark.parametrize("profile", [CUSTOM, LoginProfile(timeout_seconds=600)])
def test_round_trip(widget: LoginFieldsWidget, profile: LoginProfile) -> None:
    widget.set_value(profile)
    assert widget.value() == profile


def test_edit_every_field(widget: LoginFieldsWidget) -> None:
    child(widget, QCheckBox, "auto_login").setChecked(False)
    child(widget, QCheckBox, "use_enable").setChecked(True)
    for name in TEXTS:
        child(widget, QLineEdit, name).setText(getattr(CUSTOM, name))
    child(widget, QDoubleSpinBox, "timeout_seconds").setValue(2.5)
    assert widget.value() == CUSTOM


def test_reset(qtbot: QtBot, widget: LoginFieldsWidget) -> None:
    widget.set_value(CUSTOM)
    button = child(widget, QPushButton, "reset")
    assert button.text().replace("&", "") == "Varsayılanlara dön"
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert widget.value() == LoginProfile()


@pytest.mark.parametrize("name", TEXTS)
@pytest.mark.parametrize("text", ["", "  "])
def test_blank_means_default(widget: LoginFieldsWidget, name: str, text: str) -> None:
    # An empty pattern matches everything: the password would be sent at the wrong moment.
    edit = child(widget, QLineEdit, name)
    edit.setText(text)
    assert widget.value() == LoginProfile()
    assert edit.placeholderText() == getattr(LoginProfile(), name)


def test_enable_needs_auto_login(widget: LoginFieldsWidget) -> None:
    auto, enable = (child(widget, QCheckBox, n) for n in ("auto_login", "use_enable"))
    enable.setChecked(True)
    auto.setChecked(False)
    assert not enable.isEnabled()
    assert widget.value().use_enable  # remembered
    auto.setChecked(True)
    assert enable.isEnabled()


def test_timeout_is_never_zero(widget: LoginFieldsWidget) -> None:
    box = child(widget, QDoubleSpinBox, "timeout_seconds")
    box.setValue(0)
    assert widget.value().timeout_seconds > 0
