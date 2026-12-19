from __future__ import annotations

import json
import math
from dataclasses import asdict
from functools import cache
from typing import Any, get_type_hints

from termdeck.domain.errors import StorageError
from termdeck.domain.models import (
    Connection,
    Library,
    LoginProfile,
    Protocol,
    SerialSettings,
    Settings,
)


def library_to_json(lib: Library) -> str:
    return json.dumps({"schema_version": 1, **asdict(lib)}, indent=2, ensure_ascii=False)


def settings_to_json(s: Settings) -> str:
    return json.dumps(asdict(s), indent=2, ensure_ascii=False)


@cache
def _field_types(model: type) -> dict[str, Any]:
    return get_type_hints(model)


def _fields(model: type, data: object) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise TypeError
    values = {}
    for name, expected in _field_types(model).items():
        if name not in data:
            continue
        value = data[name]
        if expected is Protocol:
            value = Protocol(value)
        elif expected is LoginProfile:
            value = LoginProfile(**_fields(LoginProfile, value))
        elif expected == SerialSettings | None and value is not None:
            value = SerialSettings(**_fields(SerialSettings, value))
        elif expected is float:
            if type(value) not in (int, float) or not math.isfinite(value):
                raise TypeError
        elif not isinstance(value, expected) or (type(value) is bool and expected is not bool):
            raise TypeError
        values[name] = value
    return values


def library_from_json(text: str) -> Library:
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise TypeError
        version = data["schema_version"]
        if type(version) is not int or version > 1:
            raise ValueError
        connections = data["connections"]
        groups = data.get("empty_groups", [])
        if not isinstance(connections, list) or not isinstance(groups, list):
            raise TypeError
        if not all(isinstance(group, str) for group in groups):
            raise TypeError
        return Library(
            connections=tuple(Connection(**_fields(Connection, c)) for c in connections),
            empty_groups=tuple(groups),
        )
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise StorageError("Bağlantı dosyası okunamadı: Geçersiz veri veya şema sürümü") from None


def settings_from_json(text: str) -> Settings:
    try:
        return Settings(**_fields(Settings, json.loads(text)))
    except (TypeError, ValueError, RecursionError):
        raise StorageError("Ayar dosyası okunamadı: Geçersiz veri") from None
