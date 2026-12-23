from __future__ import annotations

import json

import pytest

from hosttabs.domain.errors import StorageError
from hosttabs.domain.models import (
    Connection,
    Library,
    LoginProfile,
    Protocol,
    SerialSettings,
    Settings,
)
from hosttabs.infrastructure.codec import (
    library_from_json,
    library_to_json,
    settings_from_json,
    settings_to_json,
)

FULL = Library(
    connections=(
        Connection(
            id="a" * 32,
            name="Çekirdek-SW İstanbul",
            protocol=Protocol.SSH,
            group="Müşteri Ğ/İstanbul",
            host="10.0.0.1",
            port=2222,
            username="admin",
            ssh_key_path="/home/u/.ssh/id_ed25519",
            login=LoginProfile(use_enable=True, timeout_seconds=5.5, enable_command="en"),
            legacy_ssh=True,
            notes="çok satırlı\nnot",
        ),
        Connection(
            id="b" * 32,
            name="Konsol",
            protocol=Protocol.SERIAL,
            serial=SerialSettings(
                device="COM3",
                baudrate=115200,
                bytesize=7,
                parity="E",
                stopbits=1.5,
                flow_control="rtscts",
            ),
            login=LoginProfile(auto_login=False),
        ),
        Connection(id="c" * 32, name="Eski", protocol=Protocol.TELNET, host="sw.local"),
    ),
    empty_groups=("Boş Grup", "Müşteri Ğ/Yedek"),
)


def test_full_round_trip() -> None:
    assert library_from_json(library_to_json(FULL)) == FULL


def test_json_shape() -> None:
    text = library_to_json(FULL)
    data = json.loads(text)
    assert data["schema_version"] == 1
    assert data["connections"][0]["protocol"] == "ssh"
    assert data["empty_groups"] == ["Boş Grup", "Müşteri Ğ/Yedek"]
    assert "Müşteri Ğ" in text  # ensure_ascii=False
    assert "\n  " in text  # indent=2


def test_empty_library() -> None:
    assert library_from_json(library_to_json(Library())) == Library()


def test_minimal_connection_gets_defaults_and_unknown_keys_ignored() -> None:
    text = json.dumps(
        {
            "schema_version": 1,
            "future_field": True,
            "connections": [
                {"id": "x", "name": "SW", "protocol": "telnet", "host": "h", "color": "red"}
            ],
        }
    )
    lib = library_from_json(text)
    assert lib.connections == (Connection(id="x", name="SW", protocol=Protocol.TELNET, host="h"),)
    assert lib.empty_groups == ()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{not json",
        "[]",
        json.dumps({"connections": []}),
        json.dumps({"schema_version": 2, "connections": []}),
        json.dumps({"schema_version": "1", "connections": []}),
        json.dumps({"schema_version": 1, "connections": {}}),
        json.dumps(
            {"schema_version": 1, "connections": [{"id": "x", "name": "a", "protocol": "ftp"}]}
        ),
        json.dumps({"schema_version": 1, "connections": [{"name": "no id", "protocol": "ssh"}]}),
    ],
)
def test_bad_input_raises_storage_error(text: str) -> None:
    with pytest.raises(StorageError):
        library_from_json(text)


def test_settings_round_trip() -> None:
    s = Settings(
        font_family="DejaVu Sans Mono",
        font_size=13,
        auto_lock_minutes=0,
        scrollback_lines=10000,
        backspace_sends_ctrl_h=True,
    )
    assert settings_from_json(settings_to_json(s)) == s


def test_partial_settings_use_defaults() -> None:
    assert settings_from_json('{"font_size": 14, "unknown": 1}') == Settings(font_size=14)


@pytest.mark.parametrize("text", ["", "{bad", "[]"])
def test_bad_settings(text: str) -> None:
    with pytest.raises(StorageError):
        settings_from_json(text)
