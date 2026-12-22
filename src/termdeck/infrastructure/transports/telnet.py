from __future__ import annotations

import select
import socket
import threading
from contextlib import suppress

from termdeck.domain.errors import TransportClosed, TransportError
from termdeck.infrastructure.transports.telnet_parser import TelnetParser


def _io_error(error: OSError) -> TransportError:
    if isinstance(error, (BrokenPipeError, ConnectionResetError)):
        return TransportClosed("Bağlantı kapandı")
    return TransportError(f"Bağlantı hatası: {error}")


class TelnetTransport:
    def __init__(self, host: str, port: int, connect_timeout: float = 10.0) -> None:
        self._host = host
        self._port = port
        self._timeout = connect_timeout
        self._lock = threading.Lock()
        self._socket: socket.socket | None = None
        self._parser = TelnetParser()

    def open(self, cols: int, rows: int) -> None:
        address = (self._host, self._port)
        try:
            sock = socket.create_connection(address, timeout=self._timeout)
        except (socket.gaierror, UnicodeError) as error:
            raise TransportError(f"Sunucu bulunamadı: {self._host}") from error
        except ConnectionRefusedError as error:
            raise TransportError(f"Bağlantı reddedildi: {self._host}:{self._port}") from error
        except TimeoutError as error:
            raise TransportError(
                f"Bağlantı zaman aşımına uğradı: {self._host}:{self._port}"
            ) from error
        except OSError as error:
            raise TransportError(f"Bağlantı hatası: {error}") from error
        with self._lock:
            if self._socket is not None:
                with suppress(OSError):
                    self._socket.close()
            self._parser = TelnetParser()
            self._parser.set_size(cols, rows)
            self._socket = sock

    def _connected(self) -> socket.socket:
        if self._socket is None:
            raise TransportClosed("Bağlantı kapandı")
        return self._socket

    def _send(self, data: bytes) -> None:
        try:
            self._connected().sendall(data)
        except OSError as error:
            raise _io_error(error) from error

    def read(self, timeout: float) -> bytes:
        with self._lock:
            sock = self._connected()
        try:
            ready, _, _ = select.select([sock], [], [], timeout)
            if not ready:
                return b""
            chunk = sock.recv(65536)
        except (OSError, ValueError) as error:
            # A concurrent close can invalidate the descriptor before select.
            if sock is not self._socket:
                raise TransportClosed("Bağlantı kapandı") from error
            if isinstance(error, ValueError):
                raise TransportError(f"Bağlantı hatası: {error}") from error
            raise _io_error(error) from error

        with self._lock:
            if not chunk or sock is not self._socket:
                raise TransportClosed("Bağlantı kapandı")
            data, replies = self._parser.feed(chunk)
            if replies:
                self._send(replies)
            return data

    def write(self, data: bytes) -> None:
        with self._lock:
            self._send(self._parser.escape(data))

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            self._parser.set_size(cols, rows)
            if self._socket is not None and self._parser.naws_enabled:
                self._send(self._parser.naws(cols, rows))

    def close(self) -> None:
        with self._lock:
            sock, self._socket = self._socket, None
            if sock is not None:
                with suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                with suppress(OSError):
                    sock.close()
