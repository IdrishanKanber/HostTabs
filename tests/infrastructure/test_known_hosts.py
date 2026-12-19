from __future__ import annotations

from pathlib import Path

import paramiko
import pytest
from termdeck.infrastructure.known_hosts import KnownHostsStore

from termdeck.domain.models import HostKey


def _key() -> HostKey:
    k = paramiko.ECDSAKey.generate()
    return HostKey(key_type=k.get_name(), key_base64=k.get_base64())


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "known_hosts"


def test_unknown_and_missing_file(path: Path) -> None:
    store = KnownHostsStore(path)
    assert store.lookup("10.0.0.1", 22) is None
    assert not path.exists()


def test_remember_persists(path: Path) -> None:
    key = _key()
    KnownHostsStore(path).remember("10.0.0.1", 22, key)
    assert KnownHostsStore(path).lookup("10.0.0.1", 22) == key
    assert path.read_text().startswith("10.0.0.1 ")


def test_non_default_port_uses_brackets(path: Path) -> None:
    key = _key()
    KnownHostsStore(path).remember("sw.local", 2222, key)
    assert "[sw.local]:2222 " in path.read_text()
    store = KnownHostsStore(path)
    assert store.lookup("sw.local", 2222) == key
    assert store.lookup("sw.local", 22) is None


def test_remember_replaces(path: Path) -> None:
    old, new = _key(), _key()
    store = KnownHostsStore(path)
    store.remember("h", 22, old)
    store.remember("h", 22, new)
    assert KnownHostsStore(path).lookup("h", 22) == new
    assert len([ln for ln in path.read_text().splitlines() if ln.strip()]) == 1


def test_forget(path: Path) -> None:
    store = KnownHostsStore(path)
    store.remember("h", 22, _key())
    store.remember("g", 22, _key())
    store.forget("h", 22)
    reloaded = KnownHostsStore(path)
    assert reloaded.lookup("h", 22) is None
    assert reloaded.lookup("g", 22) is not None
