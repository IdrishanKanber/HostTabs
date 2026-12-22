from __future__ import annotations

import pytest

from termdeck.application.autologin import AutoLogin, LoginState
from termdeck.domain.models import LoginProfile, Secrets
from tests.fakes import FakeClock

PW = Secrets(password="pw-ğ", enable_secret="en")


def make(
    profile: LoginProfile | None = None,
    username: str | None = "admin",
    secrets: Secrets | None = PW,
    skip_credentials: bool = False,
    clock: FakeClock | None = None,
) -> AutoLogin:
    return AutoLogin(
        profile or LoginProfile(),
        username,
        secrets,
        clock or FakeClock(),
        skip_credentials=skip_credentials,
    )


ENABLE = LoginProfile(use_enable=True)


def test_username_password_done() -> None:
    a = make()
    assert a.state is LoginState.WAIT_USERNAME and not a.finished
    assert a.feed("User Access Verification\r\n\r\nUsername: ") == [b"admin\r"]
    assert a.state is LoginState.WAIT_PASSWORD
    assert a.feed("Password: ") == ["pw-ğ\r".encode()]
    assert a.state is LoginState.WAIT_USER_PROMPT
    assert a.feed("\r\nSW1>") == []
    assert a.state is LoginState.DONE and a.finished
    assert a.failure_reason is None
    assert a.feed("Username: ") == []


@pytest.mark.parametrize("prompt", ["login: ", "User Name:", "USERNAME : "])
def test_username_prompt_variants(prompt: str) -> None:
    assert make().feed(prompt) == [b"admin\r"]


def test_prompt_split_across_feeds() -> None:
    a = make()
    assert a.feed("Usern") == []
    assert a.feed("ame: ") == [b"admin\r"]
    assert a.feed("Pass") == []
    assert a.feed("word:") == ["pw-ğ\r".encode()]


def test_not_a_prompt_when_text_follows() -> None:
    assert make().feed("Username: admin logged in earlier\r\n") == []


def test_long_banner_then_prompt() -> None:
    a = make()
    assert a.feed("x" * 10_000) == []
    assert a.feed("\r\nUsername: ") == [b"admin\r"]


def test_password_only_device() -> None:
    a = make()
    assert a.feed("Password: ") == ["pw-ğ\r".encode()]
    assert a.state is LoginState.WAIT_USER_PROMPT


def test_privileged_prompt_finishes() -> None:
    a = make()
    a.feed("Username: ")
    a.feed("Password: ")
    assert a.feed("SW1#") == []
    assert a.state is LoginState.DONE


@pytest.mark.parametrize("again", ["Password: ", "\r\n% Login invalid\r\n\r\nUsername: "])
def test_wrong_password_gives_up(again: str) -> None:
    a = make()
    a.feed("Username: ")
    a.feed("Password: ")
    assert a.feed(again) == []
    assert a.state is LoginState.GAVE_UP and a.finished
    assert a.failure_reason == "Şifre reddedildi"


def test_missing_username() -> None:
    a = make(username=None)
    assert a.feed("Username: ") == []
    assert a.state is LoginState.GAVE_UP
    assert a.failure_reason == "Kullanıcı adı tanımlı değil"


@pytest.mark.parametrize("secrets", [None, Secrets(enable_secret="x")])
def test_missing_password(secrets: Secrets | None) -> None:
    a = make(secrets=secrets)
    a.feed("Username: ")
    assert a.feed("Password: ") == []
    assert a.state is LoginState.GAVE_UP
    assert a.failure_reason == "Şifre tanımlı değil"


def test_enable_flow() -> None:
    a = make(ENABLE)
    a.feed("Username: ")
    a.feed("Password: ")
    assert a.feed("SW1>") == [b"enable\r"]
    assert a.state is LoginState.WAIT_ENABLE_PASSWORD
    assert a.feed("Password: ") == [b"en\r"]
    assert a.feed("\r\nSW1#") == []
    assert a.state is LoginState.DONE


def test_enable_without_password_prompt() -> None:
    a = make(ENABLE)
    a.feed("Username: ")
    a.feed("Password: ")
    a.feed("SW1>")
    assert a.feed("SW1#") == []
    assert a.state is LoginState.DONE


def test_enable_custom_command() -> None:
    a = make(LoginProfile(use_enable=True, enable_command="super"))
    a.feed("Password: ")
    assert a.feed("<SW1>") == [b"super\r"]


@pytest.mark.parametrize("again", ["Password: ", "\r\n% Access denied\r\n\r\nSW1>"])
def test_enable_rejected(again: str) -> None:
    a = make(ENABLE)
    a.feed("Password: ")
    a.feed("SW1>")
    a.feed("Password: ")
    assert a.feed(again) == []
    assert a.state is LoginState.GAVE_UP
    assert a.failure_reason == "Enable şifresi reddedildi"


def test_enable_secret_missing() -> None:
    a = make(ENABLE, secrets=Secrets(password="pw"))
    a.feed("Password: ")
    a.feed("SW1>")
    assert a.feed("Password: ") == []
    assert a.failure_reason == "Enable şifresi tanımlı değil"


def test_already_privileged_with_enable() -> None:
    a = make(ENABLE)
    a.feed("Password: ")
    assert a.feed("SW1#") == []
    assert a.state is LoginState.DONE


def test_auto_login_off() -> None:
    a = make(LoginProfile(auto_login=False))
    assert a.state is LoginState.DONE
    assert a.feed("Username: ") == []


def test_ssh_mode_without_enable() -> None:
    assert make(skip_credentials=True).state is LoginState.DONE


def test_ssh_mode_with_enable() -> None:
    a = make(ENABLE, skip_credentials=True)
    assert a.state is LoginState.WAIT_USER_PROMPT
    assert a.feed("Last login: x\r\nSW1>") == [b"enable\r"]
    assert a.feed("Password: ") == [b"en\r"]
    assert a.feed("SW1#") == []
    assert a.state is LoginState.DONE


def test_timeout() -> None:
    clock = FakeClock()
    a = make(clock=clock)
    clock.advance(9.9)
    a.check_timeout()
    assert a.state is LoginState.WAIT_USERNAME
    clock.advance(0.1)
    a.check_timeout()
    assert a.state is LoginState.GAVE_UP
    assert a.failure_reason == "Otomatik giriş zaman aşımına uğradı"


def test_timeout_after_done_is_ignored() -> None:
    clock = FakeClock()
    a = make(LoginProfile(auto_login=False), clock=clock)
    clock.advance(100)
    a.check_timeout()
    assert a.state is LoginState.DONE and a.failure_reason is None


def test_cancel() -> None:
    a = make()
    a.cancel()
    assert a.state is LoginState.DONE
    assert a.feed("Username: ") == []


def test_cancel_keeps_gave_up() -> None:
    a = make(username=None)
    a.feed("Username: ")
    a.cancel()
    assert a.state is LoginState.GAVE_UP
