from __future__ import annotations

import paramiko
import pytest

from hosttabs.domain.errors import HostKeyChanged, HostKeyRejected
from hosttabs.domain.models import HostKey
from hosttabs.infrastructure.transports.ssh_hostkey import to_host_key, verify_host_key
from tests.fakes import FakeHostKeyStore
from tests.ssh_server import ed25519_pem, load_ed25519

KEY = HostKey("ssh-ed25519", "AAAA")
OTHER = HostKey("ssh-ed25519", "BBBB")


class Ask:
    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.calls: list[tuple[str, int, HostKey]] = []

    def __call__(self, host: str, port: int, key: HostKey) -> bool:
        self.calls.append((host, port, key))
        return self.answer


@pytest.mark.parametrize("make", [lambda: load_ed25519(ed25519_pem()), paramiko.ECDSAKey.generate])
def test_to_host_key(make: object) -> None:
    key = make()  # type: ignore[operator]
    host_key = to_host_key(key)
    assert host_key == HostKey(key.get_name(), key.get_base64())
    assert host_key.fingerprint == key.fingerprint


def test_known_key_is_accepted_without_asking() -> None:
    store, ask = FakeHostKeyStore(), Ask(False)
    store.remember("sw1", 22, KEY)
    verify_host_key(store, "sw1", 22, KEY, ask)
    assert ask.calls == []


@pytest.mark.parametrize("actual", [OTHER, HostKey("ssh-rsa", "AAAA")])
def test_changed_key_is_refused_without_asking(actual: HostKey) -> None:
    store, ask = FakeHostKeyStore(), Ask(True)
    store.remember("sw1", 22, KEY)
    with pytest.raises(HostKeyChanged) as info:
        verify_host_key(store, "sw1", 22, actual, ask)
    assert (info.value.host, info.value.port) == ("sw1", 22)
    assert info.value.expected_fingerprint == KEY.fingerprint
    assert info.value.actual_fingerprint == actual.fingerprint
    assert ask.calls == []
    assert store.lookup("sw1", 22) == KEY


def test_unknown_key_accepted_is_remembered() -> None:
    store, ask = FakeHostKeyStore(), Ask(True)
    verify_host_key(store, "sw1", 2222, KEY, ask)
    assert ask.calls == [("sw1", 2222, KEY)]
    assert store.keys == {("sw1", 2222): KEY}


def test_unknown_key_rejected_is_not_remembered() -> None:
    store, ask = FakeHostKeyStore(), Ask(False)
    with pytest.raises(HostKeyRejected) as info:
        verify_host_key(store, "sw1", 22, KEY, ask)
    assert str(info.value) == "Sunucu anahtarı reddedildi"
    assert store.keys == {}
