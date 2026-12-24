from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from hosttabs.application.memory_host_keys import MemoryHostKeys
from hosttabs.application.ports import HostKeyStore
from hosttabs.domain.models import HostKey

KEY = HostKey("ssh-ed25519", "AAAA")
OTHER = HostKey("ssh-rsa", "BBBB")


def test_implements_the_port() -> None:
    assert isinstance(MemoryHostKeys(), HostKeyStore)


def test_remember_and_forget() -> None:
    keys = MemoryHostKeys()
    assert keys.lookup("sw1", 22) is None
    keys.remember("sw1", 22, KEY)
    keys.remember("sw1", 2222, OTHER)
    assert keys.lookup("sw1", 22) == KEY
    assert keys.lookup("sw1", 2222) == OTHER
    assert keys.lookup("sw2", 22) is None
    keys.remember("sw1", 22, OTHER)
    assert keys.lookup("sw1", 22) == OTHER
    keys.forget("sw1", 22)
    keys.forget("sw1", 22)  # nothing to do
    assert keys.lookup("sw1", 22) is None
    assert keys.lookup("sw1", 2222) == OTHER


def test_every_program_start_begins_empty() -> None:
    MemoryHostKeys().remember("sw1", 22, KEY)
    assert MemoryHostKeys().lookup("sw1", 22) is None


def test_shows_no_address() -> None:
    keys = MemoryHostKeys()
    keys.remember("10.20.30.40", 22, KEY)
    assert "10.20.30.40" not in repr(keys)


def test_sessions_use_it_at_the_same_time() -> None:
    keys = MemoryHostKeys()

    def work(number: int) -> bool:
        host = f"sw{number}"
        for _ in range(200):
            keys.remember(host, 22, KEY)
            if keys.lookup(host, 22) != KEY:
                return False
            keys.forget(host, 22)
        return keys.lookup(host, 22) is None

    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(work, range(8)))
