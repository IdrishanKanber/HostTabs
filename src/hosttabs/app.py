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
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from hosttabs import __version__
from hosttabs.application.ports import HostKeyStore
from hosttabs.application.session import Session
from hosttabs.application.workspace import Workspace
from hosttabs.domain.errors import HostTabsError
from hosttabs.domain.models import Connection, HostKey, Secrets, SessionState, Settings
from hosttabs.infrastructure.encrypted_file import EncryptedFile
from hosttabs.infrastructure.fs import copy_old_settings, data_dir, ensure_dir
from hosttabs.infrastructure.json_repository import JsonSettingsRepository
from hosttabs.infrastructure.terminal.pyte_emulator import PyteEmulator
from hosttabs.infrastructure.transports.factory import DefaultTransportFactory
from hosttabs.infrastructure.transports.serial_port import list_serial_ports
from hosttabs.ui.dialogs.host_key import ask_unknown_host_key
from hosttabs.ui.main_window import MainWindow
from hosttabs.ui.thread_bridge import MainThreadCaller


def _configure_logging(folder: Path) -> None:
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    handler = RotatingFileHandler(
        folder / "hosttabs.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(handler)
    logger = logging.getLogger("hosttabs")
    logger.setLevel(logging.INFO)
    logger.info("HostTabs %s started", __version__)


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


def install_icon(app: QApplication) -> bool:
    app.setDesktopFileName("hosttabs")  # Wayland takes the icon from hosttabs.desktop
    icon = QIcon(str(Path(__file__).with_name("icon.ico")))
    if sys.platform != "darwin":  # the .app has its own icon, drawn for the Dock
        app.setWindowIcon(icon)
    return not icon.pixmap(32, 32).isNull()


def run() -> int:
    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
    install_translation(app)
    install_icon(app)
    try:
        folder = data_dir()
        copy_old_settings(folder)
        ensure_dir(folder)
        lock = QLockFile(str(folder / "hosttabs.lock"))
        if not lock.tryLock(0):
            if lock.error() != QLockFile.LockError.LockFailedError:
                raise OSError("Veri klasörü kilitlenemedi")
            QMessageBox.warning(None, "HostTabs", "HostTabs zaten açık")
            return 1
        window = build_main_window(folder)
    except (HostTabsError, OSError) as error:
        QMessageBox.critical(None, "HostTabs", f"HostTabs başlatılamadı\n{error}")
        return 1
    sys.excepthook = _log_exception
    threading.excepthook = _thread_error
    window.show()
    window.start()
    return app.exec()
