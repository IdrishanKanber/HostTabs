from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from enum import Enum
from uuid import uuid4


class Protocol(str, Enum):  # noqa: UP042
    SSH = "ssh"
    TELNET = "telnet"
    SERIAL = "serial"


@dataclass(frozen=True, slots=True)
class SerialSettings:
    device: str
    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: float = 1
    flow_control: str = "none"


@dataclass(frozen=True, slots=True)
class LoginProfile:
    auto_login: bool = True
    use_enable: bool = False
    username_prompt: str = r"(?i)(username|login|user name)\s*:\s*$"
    password_prompt: str = r"(?i)password\s*:\s*$"
    user_mode_prompt: str = r">\s*$"
    enable_command: str = "enable"
    timeout_seconds: float = 10.0


@dataclass(frozen=True, slots=True)
class Secrets:
    password: str | None = None
    enable_secret: str | None = None
    key_passphrase: str | None = None

    def __repr__(self) -> str:
        def mask(value: str | None) -> str:
            return "None" if value is None else "***"

        return (
            f"Secrets(password={mask(self.password)}, enable_secret={mask(self.enable_secret)}, "
            f"key_passphrase={mask(self.key_passphrase)})"
        )

    def is_empty(self) -> bool:
        return self.password is None and self.enable_secret is None and self.key_passphrase is None


@dataclass(frozen=True, slots=True)
class HostKey:
    key_type: str
    key_base64: str

    @property
    def fingerprint(self) -> str:
        digest = hashlib.sha256(base64.b64decode(self.key_base64)).digest()
        return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


@dataclass(frozen=True, slots=True)
class Connection:
    id: str
    name: str
    protocol: Protocol
    group: str = ""
    host: str | None = None
    port: int | None = None
    username: str | None = None
    ssh_key_path: str | None = None
    serial: SerialSettings | None = None
    login: LoginProfile = field(default_factory=LoginProfile)
    legacy_ssh: bool = False
    notes: str = ""

    @staticmethod
    def new_id() -> str:
        return uuid4().hex


@dataclass(frozen=True, slots=True)
class Library:
    connections: tuple[Connection, ...] = ()
    empty_groups: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Settings:
    font_family: str = ""
    font_size: int = 11
    auto_lock_minutes: int = 15
    scrollback_lines: int = 5000
    backspace_sends_ctrl_h: bool = False


class SessionState(str, Enum):  # noqa: UP042
    CONNECTING = "connecting"
    AUTHENTICATING = "authenticating"
    CONNECTED = "connected"
    CLOSED = "closed"
    FAILED = "failed"
