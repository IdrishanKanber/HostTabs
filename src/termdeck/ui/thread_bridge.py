from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QObject, Qt, Signal, Slot

T = TypeVar("T")


class MainThreadCaller(QObject):
    _requested = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._gui_thread = threading.get_ident()
        self._requested.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _run(self, invoke: Callable[[], None]) -> None:
        invoke()

    def call(self, fn: Callable[[], T]) -> T:
        if threading.get_ident() == self._gui_thread:
            return fn()

        # A modal dialog can process another request before this one finishes.
        done = threading.Event()
        result: T
        error: BaseException | None = None

        def invoke() -> None:
            nonlocal result, error
            try:
                result = fn()
            except BaseException as exc:
                error = exc
            finally:
                done.set()

        self._requested.emit(invoke)
        done.wait()
        if error is not None:
            raise error
        return result
