from __future__ import annotations

import re

from hosttabs.domain.errors import ValidationError
from hosttabs.domain.groups import normalize_group
from hosttabs.domain.models import Connection, Protocol, SerialSettings


def effective_port(c: Connection) -> int | None:
    if c.protocol == Protocol.SERIAL:
        return None
    if c.port is not None:
        return c.port
    return 22 if c.protocol == Protocol.SSH else 23


def _validate_serial(serial: SerialSettings | None) -> None:
    if serial is None:
        raise ValidationError("serial", "Seri bağlantı ayarları gerekli")
    if not serial.device.strip():
        raise ValidationError("serial.device", "Seri cihaz adı boş olamaz")
    if serial.baudrate <= 0:
        raise ValidationError("serial.baudrate", "Bağlantı hızı sıfırdan büyük olmalı")
    if serial.bytesize not in {5, 6, 7, 8}:
        raise ValidationError("serial.bytesize", "Veri biti sayısı 5 ile 8 arasında olmalı")
    if serial.parity not in {"N", "E", "O", "M", "S"}:
        raise ValidationError("serial.parity", "Geçersiz eşlik ayarı")
    if serial.stopbits not in {1, 1.5, 2}:
        raise ValidationError("serial.stopbits", "Dur biti sayısı 1, 1,5 veya 2 olmalı")
    if serial.flow_control not in {"none", "rtscts", "xonxoff"}:
        raise ValidationError("serial.flow_control", "Geçersiz akış denetimi")


def validate_connection(c: Connection) -> None:
    if not c.name.strip():
        raise ValidationError("name", "Ad boş olamaz")
    if c.protocol == Protocol.SERIAL:
        _validate_serial(c.serial)
    else:
        if not c.host or not c.host.strip():
            raise ValidationError("host", "Adres boş olamaz")
        if c.port is not None and not 1 <= c.port <= 65535:
            raise ValidationError("port", "Port 1 ile 65535 arasında olmalı")
        if c.serial is not None:
            raise ValidationError("serial", "Seri ayarlar yalnızca seri bağlantıda kullanılabilir")

    if c.protocol != Protocol.SSH:
        if c.ssh_key_path is not None:
            raise ValidationError("ssh_key_path", "Anahtar yolu yalnızca SSH için kullanılabilir")
        if c.legacy_ssh:
            raise ValidationError("legacy_ssh", "Eski SSH modu yalnızca SSH için kullanılabilir")

    for field, pattern in (
        ("login.username_prompt", c.login.username_prompt),
        ("login.password_prompt", c.login.password_prompt),
        ("login.user_mode_prompt", c.login.user_mode_prompt),
    ):
        try:
            re.compile(pattern)
        except (re.error, OverflowError) as exc:
            raise ValidationError(field, "Geçersiz düzenli ifade") from exc
    if not c.login.timeout_seconds > 0:
        raise ValidationError("login.timeout_seconds", "Zaman aşımı sıfırdan büyük olmalı")
    if c.group != normalize_group(c.group):
        raise ValidationError("group", "Grup yolu boş bölüm veya kenar boşluğu içeremez")
