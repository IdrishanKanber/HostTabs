from __future__ import annotations

import paramiko

from termdeck.application.ports import HostKeyCallback, HostKeyStore
from termdeck.domain.errors import HostKeyChanged, HostKeyRejected
from termdeck.domain.models import HostKey


def to_host_key(key: paramiko.PKey) -> HostKey:
    return HostKey(key.get_name(), key.get_base64())


def verify_host_key(
    store: HostKeyStore, host: str, port: int, key: HostKey, ask: HostKeyCallback
) -> None:
    known = store.lookup(host, port)
    if known is not None:
        if known != key:
            raise HostKeyChanged(host, port, known.fingerprint, key.fingerprint)
        return
    if not ask(host, port, key):
        raise HostKeyRejected("Sunucu anahtarı reddedildi")
    store.remember(host, port, key)
