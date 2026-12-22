from __future__ import annotations

import dataclasses

import pytest

from termdeck.domain.errors import ValidationError
from termdeck.domain.models import Connection, LoginProfile, Protocol, SerialSettings
from termdeck.domain.validation import effective_port, validate_connection

SSH = Connection(id="1", name="SW1", protocol=Protocol.SSH, host="10.0.0.1", group="A/B")
TELNET = Connection(id="2", name="SW2", protocol=Protocol.TELNET, host="sw2.local")
SERIAL = Connection(
    id="3", name="Konsol", protocol=Protocol.SERIAL, serial=SerialSettings(device="/dev/ttyUSB0")
)


@pytest.mark.parametrize("conn", [SSH, TELNET, SERIAL])
def test_valid_connections(conn: Connection) -> None:
    validate_connection(conn)


def test_ssh_with_key_and_legacy_is_valid() -> None:
    validate_connection(
        dataclasses.replace(SSH, ssh_key_path="/home/u/.ssh/id_ed25519", legacy_ssh=True, port=2222)
    )


def _r(c: Connection, **kw: object) -> Connection:
    return dataclasses.replace(c, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("conn", "field"),
    [
        (_r(SSH, name="   "), "name"),
        (_r(SSH, host=None), "host"),
        (_r(TELNET, host=" "), "host"),
        (_r(SSH, port=0), "port"),
        (_r(SSH, port=65536), "port"),
        (_r(SSH, serial=SerialSettings(device="COM1")), "serial"),
        (_r(SERIAL, serial=None), "serial"),
        (_r(SERIAL, serial=SerialSettings(device=" ")), "serial.device"),
        (_r(SERIAL, serial=SerialSettings(device="COM1", baudrate=0)), "serial.baudrate"),
        (_r(SERIAL, serial=SerialSettings(device="COM1", bytesize=9)), "serial.bytesize"),
        (_r(SERIAL, serial=SerialSettings(device="COM1", parity="X")), "serial.parity"),
        (_r(SERIAL, serial=SerialSettings(device="COM1", stopbits=3)), "serial.stopbits"),
        (
            _r(SERIAL, serial=SerialSettings(device="COM1", flow_control="dtr")),
            "serial.flow_control",
        ),
        (_r(TELNET, ssh_key_path="/k"), "ssh_key_path"),
        (_r(SERIAL, ssh_key_path="/k"), "ssh_key_path"),
        (_r(TELNET, legacy_ssh=True), "legacy_ssh"),
        (_r(SSH, login=LoginProfile(username_prompt="(")), "login.username_prompt"),
        (_r(SSH, login=LoginProfile(password_prompt="[")), "login.password_prompt"),
        (_r(SSH, login=LoginProfile(user_mode_prompt="(")), "login.user_mode_prompt"),
        (_r(SSH, login=LoginProfile(timeout_seconds=0)), "login.timeout_seconds"),
        (_r(SSH, group="A//B"), "group"),
        (_r(SSH, group="/A"), "group"),
        (_r(SSH, group="A/"), "group"),
        (_r(SSH, group=" A/B"), "group"),
    ],
)
def test_invalid(conn: Connection, field: str) -> None:
    with pytest.raises(ValidationError) as info:
        validate_connection(conn)
    assert info.value.field == field
    assert info.value.message


def test_messages_are_turkish() -> None:
    with pytest.raises(ValidationError) as info:
        validate_connection(_r(SSH, name=""))
    assert info.value.message == "Ad boş olamaz"


@pytest.mark.parametrize("parity", ["N", "E", "O", "M", "S"])
def test_parities(parity: str) -> None:
    validate_connection(_r(SERIAL, serial=SerialSettings(device="COM1", parity=parity)))


@pytest.mark.parametrize("stopbits", [1, 1.5, 2])
def test_stopbits(stopbits: float) -> None:
    validate_connection(_r(SERIAL, serial=SerialSettings(device="COM1", stopbits=stopbits)))


def test_effective_port() -> None:
    assert effective_port(SSH) == 22
    assert effective_port(TELNET) == 23
    assert effective_port(_r(SSH, port=2222)) == 2222
    assert effective_port(_r(TELNET, port=2323)) == 2323
    assert effective_port(SERIAL) is None
