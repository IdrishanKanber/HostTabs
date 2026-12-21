from __future__ import annotations

import re
from enum import Enum, auto

from termdeck.application.ports import Clock
from termdeck.domain.models import LoginProfile, Secrets


class LoginState(Enum):
    WAIT_USERNAME = auto()
    WAIT_PASSWORD = auto()
    WAIT_USER_PROMPT = auto()
    WAIT_ENABLE_PASSWORD = auto()
    DONE = auto()
    GAVE_UP = auto()


class AutoLogin:
    def __init__(
        self,
        profile: LoginProfile,
        username: str | None,
        secrets: Secrets | None,
        clock: Clock,
        skip_credentials: bool = False,
    ) -> None:
        self._profile = profile
        self._username = username
        self._secrets = secrets or Secrets()
        self._clock = clock
        self._start = clock.monotonic()
        self._skip_credentials = skip_credentials
        self._enable_sent = False
        self._buffer = ""
        self.failure_reason: str | None = None
        if not profile.auto_login or (skip_credentials and not profile.use_enable):
            self.state = LoginState.DONE
        elif skip_credentials:
            self.state = LoginState.WAIT_USER_PROMPT
        else:
            self.state = LoginState.WAIT_USERNAME

    @property
    def finished(self) -> bool:
        return self.state in (LoginState.DONE, LoginState.GAVE_UP)

    def _transition(self, state: LoginState) -> None:
        self.state = state
        self._buffer = ""

    def _fail(self, reason: str) -> None:
        self.failure_reason = reason
        self._transition(LoginState.GAVE_UP)

    def cancel(self) -> None:
        if not self.finished:
            self._transition(LoginState.DONE)

    def check_timeout(self) -> None:
        if (
            not self.finished
            and self._clock.monotonic() - self._start >= self._profile.timeout_seconds
        ):
            self._fail("Otomatik giriş zaman aşımına uğradı")

    def _send(self, value: str, state: LoginState) -> list[bytes]:
        self._transition(state)
        return [value.encode("utf-8") + b"\r"]

    def feed(self, text: str) -> list[bytes]:
        if self.finished:
            return []
        self._buffer = (self._buffer + text[-512:])[-512:]
        profile = self._profile
        password = re.search(profile.password_prompt, self._buffer)
        if self.state in (LoginState.WAIT_USERNAME, LoginState.WAIT_PASSWORD):
            if self.state is LoginState.WAIT_USERNAME and re.search(
                profile.username_prompt, self._buffer
            ):
                if self._username:
                    return self._send(self._username, LoginState.WAIT_PASSWORD)
                self._fail("Kullanıcı adı tanımlı değil")
            elif password:
                if self._secrets.password:
                    return self._send(self._secrets.password, LoginState.WAIT_USER_PROMPT)
                self._fail("Şifre tanımlı değil")
            return []

        privileged = re.search(r"#\s*$", self._buffer)
        user_mode = re.search(profile.user_mode_prompt, self._buffer)
        if self.state is LoginState.WAIT_USER_PROMPT:
            if password and self._skip_credentials:
                return []
            if password or re.search(profile.username_prompt, self._buffer):
                self._fail("Şifre reddedildi")
            elif privileged:
                self._transition(LoginState.DONE)
            elif user_mode:
                if profile.use_enable:
                    return self._send(profile.enable_command, LoginState.WAIT_ENABLE_PASSWORD)
                self._transition(LoginState.DONE)
        elif privileged:
            self._transition(LoginState.DONE)
        elif self._enable_sent and (password or user_mode):
            self._fail("Enable şifresi reddedildi")
        elif password:
            if self._secrets.enable_secret:
                self._enable_sent = True
                return self._send(self._secrets.enable_secret, LoginState.WAIT_ENABLE_PASSWORD)
            self._fail("Enable şifresi tanımlı değil")
        return []
