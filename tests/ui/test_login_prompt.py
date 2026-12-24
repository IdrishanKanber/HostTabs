from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QLineEdit, QWidget
from pytestqt.qtbot import QtBot

from hosttabs.domain.errors import ConnectCancelled
from hosttabs.domain.models import Connection, Protocol, Secrets, SerialSettings
from hosttabs.ui.dialogs.credentials import CredentialsDialog
from hosttabs.ui.login_prompt import LoginPrompt

SSH = Connection("1", "SW1", Protocol.SSH, host="h", username="admin")
KEY = replace(SSH, ssh_key_path="/key")
PW = Secrets("stored", "enable", "key")
REFUSED = "Kimlik doğrulama başarısız"


class User:
    """Plays the user. Every window must be expected."""

    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
        self.parent = QWidget()
        qtbot.addWidget(self.parent)
        self.saved: list[tuple[str, str]] = []
        self.can_save = True
        self.shown: list[tuple[str, str, str]] = []
        self.answers: list[Callable[[QDialog], None]] = []
        monkeypatch.setattr(CredentialsDialog, "exec", lambda dialog: self._run(dialog))
        self.prompt = LoginPrompt(self.parent, self.save)

    def save(self, username: str, password: str) -> bool:
        self.saved.append((username, password))
        return self.can_save

    def _run(self, dialog: QDialog) -> int:
        assert self.answers, "unexpected window"
        fields = [dialog.findChild(QLineEdit, n) for n in ("username", "password")]
        error = dialog.findChild(QLabel, "error")
        assert error is not None
        self.shown.append((*(f.text() for f in fields if f), error.text()))  # type: ignore[arg-type]
        self.answers.pop(0)(dialog)
        return dialog.result()


@pytest.fixture
def user(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> User:
    return User(qtbot, monkeypatch)


def type_in(password: str, username: str | None = None, save: bool = False) -> Callable[..., None]:
    def answer(dialog: QDialog) -> None:
        for name, value in (("username", username), ("password", password)):
            field = dialog.findChild(QLineEdit, name)
            assert field is not None
            if value is not None:
                field.setText(value)
        if save:
            box = dialog.findChild(QCheckBox, "save")
            assert box is not None
            box.setChecked(True)
        dialog.accept()

    return answer


def cancel(dialog: QDialog) -> None:
    dialog.reject()


# --- when it asks ---


@pytest.mark.parametrize(
    ("connection", "secrets"),
    [
        (SSH, PW),
        (KEY, None),
        (Connection("2", "T", Protocol.TELNET, host="h"), None),  # asks in the terminal
        (Connection("3", "C", Protocol.SERIAL, serial=SerialSettings("COM1")), None),
    ],
)
def test_nothing_is_missing(user: User, connection: Connection, secrets: Secrets | None) -> None:
    assert user.prompt.complete(connection, secrets) == (connection, secrets)
    assert user.shown == []


@pytest.mark.parametrize("secrets", [None, Secrets(enable_secret="enable")])
def test_missing_password(user: User, secrets: Secrets | None) -> None:
    user.answers = [type_in("typed")]
    connection, result = user.prompt.complete(SSH, secrets)
    assert user.shown == [("admin", "", "")]
    assert connection == SSH
    assert result == replace(secrets or Secrets(), password="typed")


def test_missing_username_keeps_the_stored_password(user: User) -> None:
    user.answers = [type_in("stored", "root")]
    connection, secrets = user.prompt.complete(replace(SSH, username=None), PW)
    assert user.shown == [("", "stored", "")]
    assert connection == replace(SSH, username="root")
    assert secrets == PW


@pytest.mark.parametrize(("connection", "password"), [(SSH, ""), (KEY, None)])
def test_empty_password(user: User, connection: Connection, password: str | None) -> None:
    # Without a key it is a password like any other, with a key it means "only the key".
    user.answers = [type_in("", "admin")]
    _, secrets = user.prompt.complete(replace(connection, username=None), None)
    assert (secrets or Secrets()).password == password


def test_cancel(user: User) -> None:
    user.answers = [cancel]
    with pytest.raises(ConnectCancelled, match="^Bağlantıdan vazgeçildi$"):
        user.prompt.complete(SSH, None)


# --- refused by the device ---


def test_refused_password_is_asked_again(user: User) -> None:
    user.prompt.complete(SSH, PW)
    user.prompt.refused()
    user.answers = [type_in("new")]
    _, secrets = user.prompt.complete(SSH, PW)
    assert user.shown == [("admin", "", REFUSED)]  # the refused password is not offered again
    assert secrets == Secrets("new", "enable", "key")


def test_refused_typed_username_is_offered_again(user: User) -> None:
    user.answers = [type_in("a", "root"), type_in("b")]
    user.prompt.complete(SSH, None)
    user.prompt.refused()
    connection, _ = user.prompt.complete(SSH, None)
    assert user.shown[1] == ("root", "", REFUSED)
    assert connection.username == "root"


@pytest.mark.parametrize("answer", ["cancel", "type"])
def test_refused_password_is_never_sent_by_itself(user: User, answer: str) -> None:
    # Some devices lock the account after a few wrong passwords.
    user.prompt.complete(SSH, PW)
    user.prompt.refused()
    if answer == "cancel":
        user.answers = [cancel, type_in("new")]
        with pytest.raises(ConnectCancelled):
            user.prompt.complete(SSH, PW)
    else:
        user.answers = [type_in("new"), type_in("new")]
        user.prompt.complete(SSH, PW)
        user.prompt.connected()
    user.prompt.complete(SSH, PW)  # "Yeniden bağlan"
    assert user.shown[1] == ("admin", "", "")


# --- save ---


def test_saved_only_after_the_login(user: User) -> None:
    user.answers = [type_in("wrong", save=True), type_in("right", "root", save=True)]
    user.prompt.complete(SSH, None)
    user.prompt.refused()
    user.prompt.complete(SSH, None)
    assert user.saved == []
    user.prompt.connected()
    user.prompt.connected()  # for example first "authenticating", then "connected"
    assert user.saved == [("root", "right")]
    stored = replace(SSH, username="root")
    assert user.prompt.complete(stored, PW) == (stored, PW)  # nothing to ask any more


def test_refused_password_is_not_saved(user: User) -> None:
    user.answers = [type_in("wrong", save=True)]
    user.prompt.complete(SSH, None)
    user.prompt.refused()
    assert "wrong" not in repr(vars(user.prompt))
    user.prompt.connected()
    assert user.saved == []


def test_not_saved_without_the_box(user: User) -> None:
    user.answers = [type_in("typed")]
    user.prompt.complete(SSH, None)
    user.prompt.connected()
    assert user.saved == []


def test_empty_password_and_save(user: User) -> None:
    user.answers = [type_in("", save=True)]
    user.prompt.complete(SSH, None)
    user.prompt.connected()
    assert user.saved == [("admin", "")]


def test_failed_save_asks_again(user: User) -> None:
    user.can_save = False
    user.prompt.refused()
    user.answers = [type_in("new", save=True), type_in("new")]
    user.prompt.complete(SSH, PW)
    user.prompt.connected()
    user.prompt.complete(SSH, PW)  # the file still has the refused password
    assert len(user.shown) == 2


def test_password_does_not_stay_in_memory(user: User) -> None:
    user.answers = [type_in("typed-Zx81", save=True)]
    user.prompt.complete(SSH, None)
    user.prompt.connected()
    assert "typed-Zx81" not in repr(vars(user.prompt))


def test_without_a_file(user: User) -> None:
    prompt = LoginPrompt(user.parent, None)

    def answer(dialog: QDialog) -> None:
        assert dialog.findChild(QCheckBox, "save") is None
        type_in("typed")(dialog)

    user.answers = [answer]
    _, secrets = prompt.complete(SSH, None)
    prompt.connected()
    assert secrets == Secrets("typed")
