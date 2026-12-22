from __future__ import annotations

import base64
import json

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from termdeck.domain.errors import VaultCorrupted, WrongMasterPassword
from termdeck.infrastructure.vault_crypto import (
    KdfParams,
    aad,
    derive_key,
    header_dict,
    open_sealed,
    seal,
)

FAST = {"iterations": 1, "memory_kib": 8, "lanes": 1}
PW = "Ana-Parola-ğüşİ"


def _params() -> KdfParams:
    return KdfParams.generate(**FAST)


def _sealed(plaintext: bytes = b'{"c1": {"password": "s3cret"}}') -> tuple[bytes, KdfParams]:
    params = _params()
    return seal(derive_key(PW, params), header_dict(params), plaintext), params


def test_generate() -> None:
    a, b = _params(), _params()
    assert len(a.salt) == 16 and a.salt != b.salt
    assert (a.iterations, a.memory_kib, a.lanes) == (1, 8, 1)


def test_default_params_match_spec() -> None:
    p = KdfParams(salt=b"s" * 16)
    assert (p.iterations, p.memory_kib, p.lanes) == (3, 65536, 4)
    g = KdfParams.generate()
    assert (g.iterations, g.memory_kib, g.lanes) == (3, 65536, 4)


def test_derive_key_uses_argon2id() -> None:
    p = _params()
    expected = Argon2id(salt=p.salt, length=32, iterations=1, lanes=1, memory_cost=8).derive(
        PW.encode("utf-8")
    )
    assert derive_key(PW, p) == expected
    assert derive_key(PW + "x", p) != expected


def test_header_and_aad() -> None:
    p = KdfParams(salt=b"\x01" * 16, **FAST)
    h = header_dict(p)
    assert h == {
        "format": "termdeck-vault",
        "version": 1,
        "kdf": {
            "name": "argon2id",
            "salt": base64.b64encode(b"\x01" * 16).decode(),
            "iterations": 1,
            "memory_kib": 8,
            "lanes": 1,
        },
    }
    assert aad(h) == json.dumps(h, sort_keys=True, separators=(",", ":")).encode()


def test_round_trip() -> None:
    data, params = _sealed(b"hello")
    plaintext, key, got = open_sealed(data, PW)
    assert plaintext == b"hello"
    assert key == derive_key(PW, params)
    assert got == params


def test_file_layout_and_aad_binding() -> None:
    data, params = _sealed(b"hello")
    doc = json.loads(data)
    assert set(doc) == {"format", "version", "kdf", "nonce", "ciphertext"}
    nonce = base64.b64decode(doc["nonce"])
    ct = base64.b64decode(doc["ciphertext"])
    assert len(nonce) == 12
    key = derive_key(PW, params)
    header = {k: doc[k] for k in ("format", "version", "kdf")}
    assert AESGCM(key).decrypt(nonce, ct, aad(header)) == b"hello"
    with pytest.raises(InvalidTag):
        AESGCM(key).decrypt(nonce, ct, None)


def test_fresh_nonce_each_seal() -> None:
    params = _params()
    key = derive_key(PW, params)
    a = json.loads(seal(key, header_dict(params), b"same"))
    b = json.loads(seal(key, header_dict(params), b"same"))
    assert a["nonce"] != b["nonce"] and a["ciphertext"] != b["ciphertext"]


def test_wrong_password() -> None:
    data, _ = _sealed()
    with pytest.raises(WrongMasterPassword):
        open_sealed(data, "wrong-password")


def test_tampered_ciphertext() -> None:
    data, _ = _sealed()
    doc = json.loads(data)
    ct = bytearray(base64.b64decode(doc["ciphertext"]))
    ct[0] ^= 1
    doc["ciphertext"] = base64.b64encode(bytes(ct)).decode()
    with pytest.raises(WrongMasterPassword):
        open_sealed(json.dumps(doc).encode(), PW)


def test_tampered_header() -> None:
    data, _ = _sealed()
    doc = json.loads(data)
    doc["kdf"]["iterations"] = 2
    with pytest.raises((WrongMasterPassword, VaultCorrupted)):
        open_sealed(json.dumps(doc).encode(), PW)


def _mutations() -> list[bytes]:
    data, _ = _sealed()
    doc = json.loads(data)
    out = [data[: len(data) // 2], b"", b"not json", b"[]"]
    for key in ("nonce", "ciphertext", "kdf", "format"):
        d = dict(doc)
        del d[key]
        out.append(json.dumps(d).encode())
    out.append(json.dumps({**doc, "format": "other"}).encode())
    out.append(json.dumps({**doc, "version": 2}).encode())
    out.append(json.dumps({**doc, "nonce": "!!!notbase64"}).encode())
    out.append(json.dumps({**doc, "nonce": base64.b64encode(b"12345").decode()}).encode())
    out.append(json.dumps({**doc, "kdf": {**doc["kdf"], "name": "scrypt"}}).encode())
    return out


@pytest.mark.parametrize("data", _mutations())
def test_corrupted(data: bytes) -> None:
    with pytest.raises(VaultCorrupted):
        open_sealed(data, PW)
