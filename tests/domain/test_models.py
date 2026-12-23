from __future__ import annotations

import base64
import dataclasses
import hashlib

import pytest

from hosttabs.domain.models import (
    Connection,
    HostKey,
    Library,
    LoginProfile,
    Protocol,
    Secrets,
    SerialSettings,
    SessionState,
    Settings,
)


def test_protocol_values() -> None:
    assert [p.value for p in Protocol] == ["ssh", "telnet", "serial"]
    assert Protocol("telnet") is Protocol.TELNET


def test_serial_defaults() -> None:
    s = SerialSettings(device="COM3")
    assert (s.baudrate, s.bytesize, s.parity, s.stopbits, s.flow_control) == (
        9600,
        8,
        "N",
        1,
        "none",
    )


def test_login_profile_defaults() -> None:
    p = LoginProfile()
    assert p.auto_login is True
    assert p.use_enable is False
    assert p.username_prompt == r"(?i)(username|login|user name)\s*:\s*$"
    assert p.password_prompt == r"(?i)password\s*:\s*$"
    assert p.user_mode_prompt == r">\s*$"
    assert p.enable_command == "enable"
    assert p.timeout_seconds == 10.0


def test_connection_defaults() -> None:
    c = Connection(id="x", name="SW1", protocol=Protocol.SSH)
    assert c.group == ""
    assert c.host is None and c.port is None and c.username is None
    assert c.ssh_key_path is None and c.serial is None
    assert c.login == LoginProfile()
    assert c.legacy_ssh is False
    assert c.notes == ""


def test_connection_login_not_shared() -> None:
    a = Connection(id="a", name="A", protocol=Protocol.SSH)
    b = Connection(id="b", name="B", protocol=Protocol.SSH)
    assert a.login == b.login


def test_frozen() -> None:
    c = Connection(id="x", name="SW1", protocol=Protocol.SSH)
    with pytest.raises(dataclasses.FrozenInstanceError):
        c.name = "other"  # type: ignore[misc]
    changed = dataclasses.replace(c, name="SW2")
    assert changed.name == "SW2" and c.name == "SW1"


def test_new_id() -> None:
    ids = {Connection.new_id() for _ in range(100)}
    assert len(ids) == 100
    for i in ids:
        assert len(i) == 32
        int(i, 16)


def test_secrets_repr_hides_values() -> None:
    s = Secrets(password="p@ss-ğ", enable_secret="en4ble", key_passphrase=None)
    text = repr(s)
    assert "p@ss" not in text and "en4ble" not in text
    assert "***" in text
    assert "None" in text
    assert str(s) == text


def test_secrets_is_empty() -> None:
    assert Secrets().is_empty()
    assert not Secrets(password="x").is_empty()
    assert not Secrets(key_passphrase="x").is_empty()


def test_host_key_fingerprint() -> None:
    raw = b"\x00\x00\x00\x0bssh-ed25519" + bytes(range(32))
    b64 = base64.b64encode(raw).decode()
    expected = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    assert HostKey(key_type="ssh-ed25519", key_base64=b64).fingerprint == expected


def test_library_defaults() -> None:
    lib = Library()
    assert lib.connections == () and lib.empty_groups == ()


def test_settings_defaults() -> None:
    s = Settings()
    assert s.font_family == ""
    assert s.font_size == 11
    assert s.auto_lock_minutes == 15
    assert s.scrollback_lines == 5000
    assert s.backspace_sends_ctrl_h is False


def test_session_state_values() -> None:
    assert [s.value for s in SessionState] == [
        "connecting",
        "authenticating",
        "connected",
        "closed",
        "failed",
    ]
