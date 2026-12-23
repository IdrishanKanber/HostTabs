from __future__ import annotations

import json
import threading
from dataclasses import replace
from pathlib import Path

import pytest

import hosttabs.infrastructure.encrypted_file as module
from hosttabs.application.connection_service import ConnectionService
from hosttabs.application.ports import ConnectionRepository, HostKeyStore, SecretVault
from hosttabs.domain.errors import (
    StorageError,
    ValidationError,
    VaultCorrupted,
    VaultLocked,
    WrongMasterPassword,
)
from hosttabs.domain.models import (
    Connection,
    HostKey,
    Library,
    LoginProfile,
    Protocol,
    Secrets,
    SerialSettings,
)
from hosttabs.infrastructure.encrypted_file import EncryptedFile
from hosttabs.infrastructure.vault_crypto import KdfParams, derive_key, header_dict, seal

PASSWORD = "Dosya-Parolası-ğ"
SW1 = Connection(
    "c1",
    "Omurga-İst",
    Protocol.SSH,
    "Müşteri/İzmir",
    host="10.20.30.40",
    port=2222,
    username="yönetici",
    ssh_key_path="/home/x/key",
    login=LoginProfile(auto_login=False),
    legacy_ssh=True,
    notes="Kabin-7 ğüş",
)
COM = Connection("c2", "Konsol", Protocol.SERIAL, serial=SerialSettings("COM3", stopbits=1.5))
LIBRARY = Library((SW1, COM), ("Boş",))
S1 = Secrets(password="Sw1tch-şifre", enable_secret="En@ble-ı")
KEY = HostKey("ssh-ed25519", "AAAAC3NzaC1lZDI1NTE5AAAAIGFh")
OTHER = HostKey("ssh-ed25519", "AAAAC3NzaC1lZDI1NTE5AAAAIGJi")


def make(path: Path) -> EncryptedFile:
    return EncryptedFile(path, kdf_iterations=1, kdf_memory_kib=8, kdf_lanes=1)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "İşyeri.hosttabs"


@pytest.fixture
def file(path: Path) -> EncryptedFile:
    file = make(path)
    file.create(PASSWORD)
    return file


def reopened(path: Path) -> EncryptedFile:
    file = make(path)
    file.unlock(PASSWORD)
    return file


def write_plaintext(path: Path, plaintext: bytes) -> None:
    params = KdfParams.generate(1, 8, 1)
    path.write_bytes(seal(derive_key(PASSWORD, params), header_dict(params), plaintext))


def test_implements_the_ports(path: Path) -> None:
    file = make(path)
    assert isinstance(file, ConnectionRepository)
    assert isinstance(file, SecretVault)
    assert isinstance(file, HostKeyStore)


def test_strong_key_derivation_is_the_default(path: Path) -> None:
    EncryptedFile(path).create(PASSWORD)
    kdf = json.loads(path.read_text())["kdf"]
    assert (kdf["iterations"], kdf["memory_kib"], kdf["lanes"]) == (3, 65536, 4)


# --- content ---


def test_new_file_is_empty(file: EncryptedFile, path: Path) -> None:
    assert file.exists()
    assert file.is_unlocked()
    assert reopened(path).load() == Library()


def test_everything_is_kept(file: EncryptedFile, path: Path) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    file.remember("10.20.30.40", 2222, KEY)
    file.remember("10.20.30.40", 22, OTHER)
    again = reopened(path)
    assert again.load() == LIBRARY
    assert again.get("c1") == S1
    assert again.get("c2") is None
    assert again.lookup("10.20.30.40", 2222) == KEY
    assert again.lookup("10.20.30.40", 22) == OTHER
    assert again.lookup("10.20.30.41", 22) is None


def test_nothing_is_readable_without_the_password(file: EncryptedFile, path: Path) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    file.remember("192.0.2.77", 22, KEY)
    assert [p.name for p in path.parent.iterdir()] == [path.name]
    data = path.read_bytes()
    hidden = [SW1.host, SW1.name, SW1.group, SW1.username, SW1.notes, S1.password]
    for text in [*hidden, "192.0.2.77", KEY.key_base64, PASSWORD, "Konsol", "COM3", "Boş"]:
        assert text is not None
        assert text.encode() not in data
        assert json.dumps(text)[1:-1].encode() not in data


def test_secrets_of_deleted_connections_are_removed(file: EncryptedFile, path: Path) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    file.save(Library((COM,)))
    file.save(LIBRARY)
    assert file.get("c1") is None
    assert reopened(path).get("c1") is None


def test_delete_and_empty_secrets(file: EncryptedFile, path: Path) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    file.put("c2", S1)
    file.delete("c1")
    file.delete("unknown")
    file.put("c2", Secrets())
    assert reopened(path).get("c1") is None
    assert reopened(path).get("c2") is None


def test_host_key_is_replaced_and_forgotten(file: EncryptedFile, path: Path) -> None:
    file.remember("h", 22, KEY)
    file.remember("h", 22, OTHER)
    assert reopened(path).lookup("h", 22) == OTHER
    file.forget("h", 22)
    file.forget("h", 22)
    assert reopened(path).lookup("h", 22) is None


def test_works_with_the_connection_service(file: EncryptedFile, path: Path) -> None:
    service = ConnectionService(file, file)
    service.add(SW1, S1)
    copy = service.duplicate("c1")
    service.delete("c1")
    again = reopened(path)
    assert [c.id for c in again.load().connections] == [copy.id]
    assert again.get(copy.id) == S1
    assert again.get("c1") is None


def test_connection_service_changes_nothing_while_locked(file: EncryptedFile, path: Path) -> None:
    service = ConnectionService(file, file)
    service.add(SW1, S1)
    raw = path.read_bytes()
    file.lock()
    for change in (
        lambda: service.add(COM),
        lambda: service.add(COM, S1),
        lambda: service.update(replace(SW1, name="x")),
        lambda: service.update(SW1, Secrets()),
        lambda: service.delete("c1"),
        lambda: service.duplicate("c1"),
    ):
        with pytest.raises(VaultLocked):
            change()
        assert path.read_bytes() == raw
        assert service.library().connections == (SW1,)


# --- password ---


@pytest.mark.parametrize("password", ["", "1234567"])
def test_short_password(path: Path, password: str) -> None:
    with pytest.raises(ValidationError, match="Parola en az 8 karakter olmalı") as info:
        make(path).create(password)
    assert info.value.field == "password"
    assert not path.exists()


def test_create_never_replaces_a_file(path: Path) -> None:
    path.write_bytes(b"important")
    with pytest.raises(StorageError, match="Bu adda bir dosya zaten var"):
        make(path).create(PASSWORD)
    assert path.read_bytes() == b"important"


def test_wrong_password(file: EncryptedFile, path: Path) -> None:
    again = make(path)
    with pytest.raises(WrongMasterPassword, match="^Parola yanlış$"):
        again.unlock(PASSWORD + "x")
    assert not again.is_unlocked()


def test_locked(file: EncryptedFile) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    file.lock()
    file.lock()
    assert not file.is_unlocked()
    for call in (
        file.load,
        lambda: file.save(LIBRARY),
        lambda: file.get("c1"),
        lambda: file.put("c1", S1),
        lambda: file.delete("c1"),
    ):
        with pytest.raises(VaultLocked, match="Dosya kilitli"):
            call()
    # A session thread uses the host keys. It understands only StorageError.
    for call in (
        lambda: file.lookup("h", 22),
        lambda: file.remember("h", 22, KEY),
        lambda: file.forget("h", 22),
    ):
        with pytest.raises(StorageError, match="Dosya kilitli"):
            call()


def test_change_password(file: EncryptedFile, path: Path) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    before = json.loads(path.read_text())["kdf"]["salt"]
    with pytest.raises(WrongMasterPassword, match="^Parola yanlış$"):
        file.change_master_password("wrong-one", "yeni-parola")
    with pytest.raises(ValidationError):
        file.change_master_password(PASSWORD, "short")
    assert file.is_unlocked()
    file.change_master_password(PASSWORD, "yeni-parola")
    assert json.loads(path.read_text())["kdf"]["salt"] != before
    file.save(Library((SW1,)))  # still usable, with the new key
    again = make(path)
    with pytest.raises(WrongMasterPassword):
        again.unlock(PASSWORD)
    again.unlock("yeni-parola")
    assert again.load() == Library((SW1,))
    assert again.get("c1") == S1


def test_change_password_while_locked(file: EncryptedFile, path: Path) -> None:
    file.lock()
    file.change_master_password(PASSWORD, "yeni-parola")
    assert not file.is_unlocked()
    make(path).unlock("yeni-parola")


# --- damaged files ---


@pytest.mark.parametrize("data", [b"", b"hello", b"\xff\x00", b"{}", b"[1]"])
def test_not_a_hosttabs_file(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    with pytest.raises(VaultCorrupted, match="Bu bir HostTabs dosyası değil veya dosya bozuk"):
        make(path).unlock(PASSWORD)
    assert path.read_bytes() == data


GOOD_KEY = {"host": "h", "port": 22, "key_type": KEY.key_type, "key_base64": KEY.key_base64}
LIB = {"schema_version": 1, "connections": [], "empty_groups": []}
GOOD = {"schema_version": 1, "library": LIB, "secrets": {}, "host_keys": [GOOD_KEY]}


def test_format(path: Path) -> None:
    write_plaintext(path, json.dumps(GOOD).encode())
    assert reopened(path).lookup("h", 22) == KEY


@pytest.mark.parametrize(
    "change",
    [
        {"library": None},
        {"library": {**LIB, "schema_version": 2}},
        {"library": {**LIB, "connections": [{"id": 1}]}},
        {"secrets": []},
        {"secrets": {"c1": {"password": 1}}},
        {"secrets": {"c1": {"password": "x", "unknown": "y"}}},
        {"host_keys": {}},
        {"host_keys": [{**GOOD_KEY, "port": "22"}]},
        {"host_keys": [{**GOOD_KEY, "port": True}]},
        {"host_keys": [{**GOOD_KEY, "key_base64": "?"}]},
        {"host_keys": [{"host": "h"}]},
        {"schema_version": "1"},
        {"schema_version": 0},
    ],
)
def test_damaged_content(path: Path, change: dict[str, object]) -> None:
    write_plaintext(path, json.dumps({**GOOD, **change}).encode())
    file = make(path)
    with pytest.raises(VaultCorrupted) as info:
        file.unlock(PASSWORD)
    assert not file.is_unlocked()
    assert info.value.__cause__ is None  # it could quote the content
    assert info.value.__suppress_context__ or info.value.__context__ is None


@pytest.mark.parametrize("plaintext", [b"", b"[]", b"\xff", b"[" * 100_000])
def test_damaged_json(path: Path, plaintext: bytes) -> None:
    write_plaintext(path, plaintext)
    with pytest.raises(VaultCorrupted):
        make(path).unlock(PASSWORD)


def test_file_of_a_newer_version(path: Path) -> None:
    write_plaintext(path, json.dumps({**GOOD, "schema_version": 2}).encode())
    with pytest.raises(StorageError, match="daha yeni bir HostTabs sürümü"):
        make(path).unlock(PASSWORD)


def test_missing_file(path: Path) -> None:
    assert not make(path).exists()
    with pytest.raises(StorageError, match="Dosya bulunamadı"):
        make(path).unlock(PASSWORD)


# --- writing ---


def test_failed_write_changes_nothing(
    file: EncryptedFile, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    before = path.read_bytes()

    def fail(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(module, "atomic_write_bytes", fail)
    for call in (
        lambda: file.save(Library()),
        lambda: file.put("c1", Secrets(password="new")),
        lambda: file.remember("h", 22, KEY),
        lambda: file.change_master_password(PASSWORD, "yeni-parola"),
    ):
        with pytest.raises(StorageError, match="Dosya yazılamadı"):
            call()
    assert path.read_bytes() == before
    assert file.load() == LIBRARY
    assert file.get("c1") == S1
    assert file.lookup("h", 22) is None
    monkeypatch.undo()
    file.save(LIBRARY)  # the old key is still in use
    assert reopened(path).get("c1") == S1


def test_changes_of_another_program_are_not_overwritten(file: EncryptedFile, path: Path) -> None:
    # For example a file on a network drive that a colleague has open.
    other = reopened(path)
    other.save(LIBRARY)
    for call in (
        lambda: file.save(Library((COM,))),
        lambda: file.remember("h", 22, KEY),
    ):
        with pytest.raises(StorageError, match="başka bir program tarafından değiştirilmiş"):
            call()
    assert reopened(path).load() == LIBRARY
    file.unlock(PASSWORD)  # reads it again
    assert file.load() == LIBRARY
    file.save(Library((COM,)))
    assert reopened(path).load() == Library((COM,))


def test_removed_file_is_not_created_again(file: EncryptedFile, path: Path) -> None:
    # The USB stick may be gone; its folder could now belong to something else.
    path.unlink()
    with pytest.raises(StorageError, match="Dosya bulunamadı"):
        file.save(LIBRARY)
    assert not path.exists()


def test_session_threads_and_the_window_write_at_the_same_time(
    file: EncryptedFile, path: Path
) -> None:
    connections = tuple(replace(COM, id=str(n)) for n in range(15))
    file.save(Library(connections))
    errors: list[Exception] = []

    def work(call: object) -> None:
        try:
            for n in range(15):
                call(n)  # type: ignore[operator]
        except Exception as error:
            errors.append(error)

    calls = (
        lambda n: file.put(str(n), S1),
        lambda n: file.remember("a", n + 1, KEY),
        lambda n: file.remember("b", n + 1, KEY),
    )
    threads = [threading.Thread(target=work, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert errors == []
    again = reopened(path)
    assert all(again.get(str(n)) == S1 for n in range(15))
    assert all(again.lookup(h, n + 1) == KEY for h in "ab" for n in range(15))


def test_repr_shows_no_content(file: EncryptedFile) -> None:
    file.save(LIBRARY)
    file.put("c1", S1)
    text = repr(file) + str(vars(file).keys())
    for hidden in ("10.20.30.40", "Omurga", "Sw1tch", PASSWORD):
        assert hidden not in text
