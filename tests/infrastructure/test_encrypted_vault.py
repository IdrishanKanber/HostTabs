from __future__ import annotations

import json
from pathlib import Path

import pytest
from termdeck.infrastructure.encrypted_vault import EncryptedFileVault

from termdeck.domain.errors import (
    StorageError,
    ValidationError,
    VaultCorrupted,
    VaultLocked,
    WrongMasterPassword,
)
from termdeck.domain.models import Secrets

MASTER = "Ana-Parola-ğüşİ"
S1 = Secrets(password="Sw1tch-şifre", enable_secret="En@ble-ı")


def make(path: Path) -> EncryptedFileVault:
    return EncryptedFileVault(path, kdf_iterations=1, kdf_memory_kib=8, kdf_lanes=1)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "vault.bin"


def test_create(path: Path) -> None:
    v = make(path)
    assert not v.exists()
    v.create(MASTER)
    assert v.exists() and v.is_unlocked() and path.is_file()


def test_create_twice(path: Path) -> None:
    make(path).create(MASTER)
    with pytest.raises(StorageError):
        make(path).create(MASTER)


def test_short_master(path: Path) -> None:
    with pytest.raises(ValidationError) as info:
        make(path).create("1234567")
    assert info.value.field == "master_password"
    assert not path.exists()


def test_persisted_round_trip(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    v.put("c2", Secrets(key_passphrase="kp"))
    v.lock()
    w = make(path)
    assert not w.is_unlocked()
    w.unlock(MASTER)
    assert w.get("c1") == S1
    assert w.get("c2") == Secrets(key_passphrase="kp")
    assert w.get("missing") is None


def test_wrong_master_stays_locked(path: Path) -> None:
    make(path).create(MASTER)
    v = make(path)
    with pytest.raises(WrongMasterPassword):
        v.unlock("yanlış-parola")
    assert not v.is_unlocked()


def test_unlock_without_file(path: Path) -> None:
    with pytest.raises(StorageError):
        make(path).unlock(MASTER)


def test_locked_access(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    v.lock()
    with pytest.raises(VaultLocked):
        v.get("c1")
    with pytest.raises(VaultLocked):
        v.put("c1", S1)
    with pytest.raises(VaultLocked):
        v.delete("c1")


def test_put_empty_and_delete(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    v.put("c2", S1)
    v.put("c1", Secrets())
    v.delete("c2")
    v.delete("never-existed")
    w = make(path)
    w.unlock(MASTER)
    assert w.get("c1") is None and w.get("c2") is None


def test_change_master_password(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    salt_before = json.loads(path.read_bytes())["kdf"]["salt"]
    with pytest.raises(WrongMasterPassword):
        v.change_master_password("wrong-old", "Yeni-Parola-1")
    with pytest.raises(ValidationError):
        v.change_master_password(MASTER, "short")
    v.change_master_password(MASTER, "Yeni-Parola-1")
    assert json.loads(path.read_bytes())["kdf"]["salt"] != salt_before
    w = make(path)
    with pytest.raises(WrongMasterPassword):
        w.unlock(MASTER)
    w.unlock("Yeni-Parola-1")
    assert w.get("c1") == S1


def test_corrupted_file_untouched(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    broken = path.read_bytes()[:-20]
    path.write_bytes(broken)
    w = make(path)
    with pytest.raises(VaultCorrupted):
        w.unlock(MASTER)
    assert path.read_bytes() == broken
    assert not w.is_unlocked()


def test_no_plaintext_on_disk(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    raw = path.read_bytes()
    for secret in (MASTER, S1.password, S1.enable_secret):
        assert secret is not None
        assert secret.encode("utf-8") not in raw
        assert secret.encode("ascii", "ignore") not in raw


def test_repr_has_no_secrets(path: Path) -> None:
    v = make(path)
    v.create(MASTER)
    v.put("c1", S1)
    assert "Sw1tch" not in repr(v) and MASTER not in repr(v)
