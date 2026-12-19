from __future__ import annotations

import pytest
from termdeck.application.vault_service import VaultService

from termdeck.domain.errors import WrongMasterPassword
from tests.fakes import FakeClock, FakeVault

MIN = 60.0


def make(master: str | None = "master-pass", minutes: int = 15):  # type: ignore[no-untyped-def]
    vault, clock = FakeVault(master=master), FakeClock()
    svc = VaultService(vault, clock, minutes)
    events: list[bool] = []
    svc.add_listener(events.append)
    return svc, vault, clock, events


def test_needs_setup() -> None:
    assert make(master=None)[0].needs_setup()
    assert not make()[0].needs_setup()


def test_create_unlocks_and_notifies() -> None:
    svc, _, _, events = make(master=None)
    svc.create("new-master")
    assert svc.is_unlocked() and events == [True]


def test_unlock_lock_notify() -> None:
    svc, _, _, events = make()
    svc.unlock("master-pass")
    svc.lock()
    svc.lock()
    assert events == [True, False]
    assert not svc.is_unlocked()


def test_wrong_password() -> None:
    svc, _, _, events = make()
    with pytest.raises(WrongMasterPassword):
        svc.unlock("nope")
    assert events == [] and not svc.is_unlocked()


def test_auto_lock_after_idle() -> None:
    svc, _, clock, events = make()
    clock.advance(100 * MIN)  # time before unlock does not count
    svc.unlock("master-pass")
    clock.advance(15 * MIN - 1)
    assert svc.check_idle() is False and svc.is_unlocked()
    clock.advance(1)
    assert svc.check_idle() is True
    assert not svc.is_unlocked() and events == [True, False]


def test_touch_resets_timer() -> None:
    svc, _, clock, _ = make()
    svc.unlock("master-pass")
    clock.advance(10 * MIN)
    svc.touch()
    clock.advance(10 * MIN)
    assert svc.check_idle() is False
    clock.advance(5 * MIN)
    assert svc.check_idle() is True


def test_zero_disables() -> None:
    svc, _, clock, _ = make(minutes=0)
    svc.unlock("master-pass")
    clock.advance(10_000 * MIN)
    assert svc.check_idle() is False and svc.is_unlocked()


def test_set_minutes() -> None:
    svc, _, clock, _ = make()
    svc.unlock("master-pass")
    svc.set_auto_lock_minutes(1)
    clock.advance(MIN)
    assert svc.check_idle() is True


def test_check_idle_when_locked() -> None:
    svc, _, clock, events = make()
    clock.advance(100 * MIN)
    assert svc.check_idle() is False and events == []


def test_change_master_password() -> None:
    svc, vault, _, _ = make()
    svc.change_master_password("master-pass", "other-pass")
    assert vault.master == "other-pass"
