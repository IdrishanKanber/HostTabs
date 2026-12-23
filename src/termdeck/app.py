from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import cast

from PySide6.QtCore import QLibraryInfo, QLockFile, QSettings, QTranslator
from PySide6.QtWidgets import QApplication, QMessageBox

from termdeck import __version__
from termdeck.application.ports import HostKeyStore
from termdeck.application.session import Session
from termdeck.application.workspace import Workspace
from termdeck.domain.errors import TermDeckError
from termdeck.domain.models import Connection, HostKey, Secrets, SessionState, Settings
from termdeck.infrastructure.encrypted_file import EncryptedFile
from termdeck.infrastructure.fs import data_dir, ensure_dir
from termdeck.infrastructure.json_repository import JsonSettingsRepository
from termdeck.infrastructure.terminal.pyte_emulator import PyteEmulator
from termdeck.infrastructure.transports.factory import DefaultTransportFactory
from termdeck.infrastructure.transports.serial_port import list_serial_ports
from termdeck.ui.dialogs.host_key import ask_unknown_host_key
from termdeck.ui.main_window import MainWindow
from termdeck.ui.thread_bridge import MainThreadCaller


def _configure_logging(folder: Path) -> None:
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    handler = RotatingFileHandler(
        folder / "termdeck.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(handler)
    logger = logging.getLogger("termdeck")
    logger.setLevel(logging.INFO)
    logger.info("TermDeck %s started", __version__)


def build_main_window(home: Path | None = None) -> MainWindow:
    folder = ensure_dir(home or data_dir())
    _configure_logging(folder)
    workspace = Workspace(EncryptedFile, time, Settings().auto_lock_minutes)
    caller = MainThreadCaller()

    def check(host: str, port: int, key: HostKey) -> bool:
        return caller.call(lambda: ask_unknown_host_key(window, host, port, key))

    def session(
        host_keys: HostKeyStore,
        connection: Connection,
        secrets: Secrets | None,
        on_data: Callable[[bytes], None],
        on_state: Callable[[SessionState, str | None], None],
    ) -> Session:
        return Session(
            connection, secrets, DefaultTransportFactory(host_keys), check, time, on_data, on_state
        )

    window = MainWindow(
        workspace,
        JsonSettingsRepository(folder / "settings.json"),
        session,
        PyteEmulator,
        list_serial_ports,
        QSettings(str(folder / "window.ini"), QSettings.Format.IniFormat),
    )
    return window


def _log_exception(
    kind: type[BaseException], value: BaseException | None, tb: TracebackType | None
) -> None:
    logging.getLogger(__name__).error("%s\n%s", kind.__name__, "".join(traceback.format_tb(tb)))


def _thread_error(args: threading.ExceptHookArgs) -> None:
    _log_exception(args.exc_type, args.exc_value, args.exc_traceback)


def install_translation(app: QApplication) -> bool:
    translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    return translator.load("qtbase_tr", translations) and app.installTranslator(translator)


def run() -> int:
    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
    install_translation(app)
    try:
        folder = ensure_dir(data_dir())
        lock = QLockFile(str(folder / "termdeck.lock"))
        if not lock.tryLock(0):
            if lock.error() != QLockFile.LockError.LockFailedError:
                raise OSError("Veri klasörü kilitlenemedi")
            QMessageBox.warning(None, "TermDeck", "TermDeck zaten açık")
            return 1
        window = build_main_window(folder)
    except (TermDeckError, OSError) as error:
        QMessageBox.critical(None, "TermDeck", f"TermDeck başlatılamadı\n{error}")
        return 1
    sys.excepthook = _log_exception
    threading.excepthook = _thread_error
    window.show()
    window.start()
    return app.exec()
