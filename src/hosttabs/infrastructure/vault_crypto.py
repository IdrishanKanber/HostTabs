from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from hosttabs.domain.errors import VaultCorrupted, WrongMasterPassword


@dataclass(frozen=True, slots=True)
class KdfParams:
    salt: bytes
    iterations: int = 3
    memory_kib: int = 65536
    lanes: int = 4

    @staticmethod
    def generate(iterations: int = 3, memory_kib: int = 65536, lanes: int = 4) -> KdfParams:
        return KdfParams(os.urandom(16), iterations, memory_kib, lanes)

    def __post_init__(self) -> None:
        # Bound resource use before processing an unauthenticated file header.
        if (
            not isinstance(self.salt, bytes)
            or len(self.salt) != 16
            or any(type(n) is not int for n in (self.iterations, self.memory_kib, self.lanes))
            or not 1 <= self.iterations <= 32
            or not 1 <= self.lanes <= 64
            or not 8 * self.lanes <= self.memory_kib <= 524288
        ):
            raise VaultCorrupted("Geçersiz kasa parametreleri")


def derive_key(password: str, params: KdfParams) -> bytes:
    kdf = Argon2id(
        salt=params.salt,
        length=32,
        iterations=params.iterations,
        lanes=params.lanes,
        memory_cost=params.memory_kib,
    )
    return kdf.derive(password.encode("utf-8"))


def _encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode(value: object) -> bytes:
    if not isinstance(value, str):
        raise TypeError
    data = base64.b64decode(value, validate=True)
    if _encode(data) != value:
        raise ValueError
    return data


def header_dict(params: KdfParams) -> dict[str, Any]:
    return {
        # The program's first name. Changing it makes every existing file unreadable.
        "format": "termdeck-vault",
        "version": 1,
        "kdf": {
            "name": "argon2id",
            "salt": _encode(params.salt),
            "iterations": params.iterations,
            "memory_kib": params.memory_kib,
            "lanes": params.lanes,
        },
    }


def aad(header: dict[str, Any]) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode()


def seal(key: bytes, header: dict[str, Any], plaintext: bytes) -> bytes:
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad(header))
    return json.dumps(
        {**header, "nonce": _encode(nonce), "ciphertext": _encode(ciphertext)}
    ).encode()


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def open_sealed(data: bytes, password: str) -> tuple[bytes, bytes, KdfParams]:
    try:
        header = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(header, dict) or type(header["version"]) is not int:
            raise ValueError
        nonce = _decode(header.pop("nonce"))
        ciphertext = _decode(header.pop("ciphertext"))
        if len(nonce) != 12 or len(ciphertext) < 16:
            raise ValueError
        kdf = header["kdf"]
        params = KdfParams(_decode(kdf["salt"]), kdf["iterations"], kdf["memory_kib"], kdf["lanes"])
        if header != header_dict(params):
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError):
        raise VaultCorrupted("Kasa dosyası bozuk") from None

    key = derive_key(password, params)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad(header))
    except InvalidTag:
        raise WrongMasterPassword("Ana parola yanlış") from None
    return plaintext, key, params
