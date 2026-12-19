from __future__ import annotations

import typing

import pytest

from termdeck.application import ports
from tests import fakes


@pytest.mark.parametrize(
    ("fake", "port"),
    [
        (fakes.FakeRepository(), ports.ConnectionRepository),
        (fakes.FakeSettingsRepository(), ports.SettingsRepository),
        (fakes.FakeVault(), ports.SecretVault),
        (fakes.FakeTransport(), ports.Transport),
        (fakes.FakeTransportFactory(), ports.TransportFactory),
        (fakes.FakeEmulator(), ports.TerminalEmulator),
        (fakes.FakeHostKeyStore(), ports.HostKeyStore),
        (fakes.FakeClock(), ports.Clock),
    ],
)
def test_fakes_satisfy_ports(fake: object, port: type) -> None:
    assert isinstance(fake, port)


def test_object_does_not_satisfy_port() -> None:
    assert not isinstance(object(), ports.SecretVault)


def test_aliases_exist() -> None:
    assert typing.get_origin(ports.HostKeyCallback) is not None
    assert typing.get_origin(ports.EmulatorFactory) is not None
