from __future__ import annotations


class TermDeckError(Exception):
    pass


class ValidationError(TermDeckError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


class VaultLocked(TermDeckError):
    pass


class WrongMasterPassword(TermDeckError):
    pass


class VaultCorrupted(TermDeckError):
    pass


class StorageError(TermDeckError):
    pass


class TransportError(TermDeckError):
    pass


class TransportClosed(TransportError):
    pass


class HostKeyRejected(TransportError):
    pass


class HostKeyChanged(TransportError):
    def __init__(
        self, host: str, port: int, expected_fingerprint: str, actual_fingerprint: str
    ) -> None:
        self.host = host
        self.port = port
        self.expected_fingerprint = expected_fingerprint
        self.actual_fingerprint = actual_fingerprint
        super().__init__(
            f"{host}:{port} için sunucu anahtarı değişti. "
            f"Beklenen parmak izi: {expected_fingerprint}, alınan: {actual_fingerprint}"
        )
