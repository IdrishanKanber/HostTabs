from __future__ import annotations

import pytest

from hosttabs.domain import errors as e


@pytest.mark.parametrize(
    "cls",
    [
        e.ValidationError,
        e.VaultLocked,
        e.WrongMasterPassword,
        e.VaultCorrupted,
        e.StorageError,
        e.TransportError,
        e.TransportClosed,
        e.HostKeyRejected,
        e.HostKeyChanged,
        e.AuthenticationFailed,
        e.ConnectCancelled,
    ],
)
def test_all_errors_are_hosttabs_errors(cls: type) -> None:
    assert issubclass(cls, e.HostTabsError)
    assert issubclass(e.HostTabsError, Exception)


@pytest.mark.parametrize(
    "cls", [e.TransportClosed, e.HostKeyRejected, e.HostKeyChanged, e.AuthenticationFailed]
)
def test_transport_subclasses(cls: type) -> None:
    assert issubclass(cls, e.TransportError)


def test_validation_error_fields() -> None:
    err = e.ValidationError("host", "Adres boş olamaz")
    assert err.field == "host"
    assert err.message == "Adres boş olamaz"
    assert str(err) == "Adres boş olamaz"


def test_host_key_changed_fields_and_message() -> None:
    err = e.HostKeyChanged("10.0.0.1", 22, "SHA256:old", "SHA256:new")
    assert (err.host, err.port) == ("10.0.0.1", 22)
    assert err.expected_fingerprint == "SHA256:old"
    assert err.actual_fingerprint == "SHA256:new"
    assert "SHA256:old" in str(err)
    assert "SHA256:new" in str(err)
    assert "10.0.0.1" in str(err)


def test_simple_errors_accept_message() -> None:
    assert str(e.TransportError("Bağlantı reddedildi")) == "Bağlantı reddedildi"
