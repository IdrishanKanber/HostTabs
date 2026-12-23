from __future__ import annotations

import base64
import sys
from collections.abc import Callable, Iterator

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from pytestqt.qtbot import QtBot

from hosttabs.domain.errors import HostKeyChanged
from hosttabs.domain.models import HostKey
from hosttabs.ui.dialogs.host_key import ask_unknown_host_key, show_host_key_changed

KEY = HostKey("ssh-ed25519", base64.b64encode(b"a public key").decode())
CHANGED = HostKeyChanged("10.0.0.1", 2222, "SHA256:oldold", "SHA256:newnew")
FORGET = "Eski anahtarı sil"


class Opened:
    """What the user saw in the message box."""

    def __init__(self, box: QMessageBox) -> None:
        self.title = box.windowTitle()
        self.text = "\n".join([box.text(), box.informativeText(), box.detailedText()])
        self.main_text = box.text() + "\n" + box.informativeText()
        self.format = box.textFormat()
        self.icon = box.icon()
        self.parent = box.parent()
        self.buttons = {button.text().replace("&", "") for button in box.buttons()}


class User:
    """Answers the next message box; without this, exec() would block the test."""

    def __init__(self) -> None:
        self.seen: list[Opened] = []
        self._act: Callable[[QMessageBox], None] = lambda box: None
        self._timer = QTimer()
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._poll)

    def clicks(self, text: str) -> None:
        def act(box: QMessageBox) -> None:
            for button in box.buttons():
                if button.text().replace("&", "") == text:
                    button.click()

        self._start(act)

    def presses(self, key: Qt.Key) -> None:
        self._start(lambda box: QTest.keyClick(box, key))

    def _start(self, act: Callable[[QMessageBox], None]) -> None:
        self._act = act
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _poll(self) -> None:
        box = QApplication.activeModalWidget()
        if box is None:
            return
        self._timer.stop()
        try:
            assert isinstance(box, QMessageBox)
            self.seen.append(Opened(box))
            self._act(box)
        finally:
            if box.isVisible():  # the expected button is missing; do not hang
                box.done(-1)


@pytest.fixture
def user(qtbot: QtBot) -> Iterator[User]:
    person = User()
    yield person
    person.stop()


@pytest.fixture
def window(qtbot: QtBot) -> QWidget:
    widget = QWidget()
    qtbot.addWidget(widget)
    return widget


# --- unknown key ---


@pytest.mark.parametrize(("answer", "expected"), [("Evet", True), ("Hayır", False)])
def test_unknown_key_answer(user: User, window: QWidget, answer: str, expected: bool) -> None:
    user.clicks(answer)
    assert ask_unknown_host_key(window, "sw1.local", 2222, KEY) is expected
    [box] = user.seen
    assert box.buttons == {"Evet", "Hayır"}
    assert box.parent is window


def test_unknown_key_text(user: User) -> None:
    user.clicks("Hayır")
    ask_unknown_host_key(None, "sw1.local", 2222, KEY)
    [box] = user.seen
    if sys.platform != "darwin":  # Qt shows no title there
        assert box.title == "Bilinmeyen sunucu anahtarı"
    for part in (
        "sw1.local:2222",
        "ssh-ed25519",
        KEY.fingerprint,
        "Bu anahtara güveniyor musunuz?",
    ):
        assert part in box.main_text


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_unknown_key_is_not_trusted_by_accident(user: User, key: Qt.Key) -> None:
    user.presses(key)
    assert ask_unknown_host_key(None, "sw1", 22, KEY) is False
    assert len(user.seen) == 1


def test_unknown_key_text_is_not_html(user: User) -> None:
    user.clicks("Hayır")
    ask_unknown_host_key(None, "<b>sw1</b>", 22, HostKey("<i>ssh-rsa</i>", KEY.key_base64))
    [box] = user.seen
    assert box.format == Qt.TextFormat.PlainText
    assert "<b>sw1</b>:22" in box.main_text


# --- changed key ---


@pytest.mark.parametrize(("answer", "expected"), [(FORGET, True), ("Vazgeç", False)])
def test_changed_key_answer(user: User, window: QWidget, answer: str, expected: bool) -> None:
    user.clicks(answer)
    assert show_host_key_changed(window, CHANGED) is expected
    [box] = user.seen
    assert box.buttons == {FORGET, "Vazgeç"}
    assert box.parent is window


def test_changed_key_text(user: User) -> None:
    user.clicks("Vazgeç")
    show_host_key_changed(None, CHANGED)
    [box] = user.seen
    if sys.platform != "darwin":
        assert box.title == "Sunucu anahtarı değişti"
    assert box.icon == QMessageBox.Icon.Warning
    assert box.format == Qt.TextFormat.PlainText
    for part in ("10.0.0.1:2222", "SHA256:oldold", "SHA256:newnew"):
        assert part in box.main_text


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_changed_key_is_not_forgotten_by_accident(user: User, key: Qt.Key) -> None:
    user.presses(key)
    assert show_host_key_changed(None, CHANGED) is False
    assert len(user.seen) == 1
