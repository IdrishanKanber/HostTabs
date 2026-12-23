from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextlib import suppress
from typing import Any

import serial
from serial.tools import list_ports

from hosttabs.domain.errors import TransportClosed, TransportError
from hosttabs.domain.models import SerialSettings


def list_serial_ports() -> list[str]:
    return sorted(port.device for port in list_ports.comports())


class SerialTransport:
    def __init__(
        self, settings: SerialSettings, opener: Callable[..., Any] = serial.serial_for_url
    ) -> None:
        self._settings = settings
        self._opener = opener
        self._port: Any = None
        self._lock = threading.Lock()

    def open(self, cols: int, rows: int) -> None:
        self.close()
        settings = self._settings
        port = None
        try:
            port = self._opener(
                settings.device,
                baudrate=settings.baudrate,
                bytesize=settings.bytesize,
                parity=settings.parity,
                stopbits=settings.stopbits,
                rtscts=settings.flow_control == "rtscts",
                xonxoff=settings.flow_control == "xonxoff",
                timeout=0,
                write_timeout=10,
                exclusive=True,
            )
            port.write(b"\r")
        except Exception as error:
            if port is not None:
                with suppress(Exception):
                    port.close()
            raise TransportError(f"Seri port açılamadı: {settings.device} ({error})") from None
        self._port = port

    def _io_error(self, port: Any, error: Exception) -> TransportError:
        if port is not self._port:
            return TransportClosed("Bağlantı kapandı")
        return TransportError(f"Seri port hatası: {self._settings.device} ({error})")

    def read(self, timeout: float) -> bytes:
        port = self._port
        deadline = time.monotonic() + timeout
        try:
            while port is not None and port is self._port:
                waiting = port.in_waiting
                if waiting:
                    data = bytes(port.read(waiting))
                    if port is not self._port:
                        break
                    return data
                if time.monotonic() >= deadline:
                    return b""
                time.sleep(0.01)
        except (OSError, TypeError) as error:
            raise self._io_error(port, error) from None
        raise TransportClosed("Bağlantı kapandı")

    def write(self, data: bytes) -> None:
        with self._lock:
            port = self._port
            if port is None:
                raise TransportClosed("Bağlantı kapandı")
            offset = 0
            try:
                while offset < len(data):
                    if port is not self._port:
                        raise TransportClosed("Bağlantı kapandı")
                    sent = port.write(data[offset : offset + 256])
                    if not sent:
                        raise serial.SerialTimeoutException()
                    offset += sent
            except serial.SerialTimeoutException:
                if port is not self._port:
                    raise TransportClosed("Bağlantı kapandı") from None
                raise TransportError(
                    f"Seri porta yazılamadı: {self._settings.device} zaman aşımına uğradı"
                ) from None
            except (OSError, TypeError) as error:
                raise self._io_error(port, error) from None

    def resize(self, cols: int, rows: int) -> None:
        pass

    def close(self) -> None:
        port, self._port = self._port, None
        if port is not None:
            with suppress(Exception):
                port.close()
