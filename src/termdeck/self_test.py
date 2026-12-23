from __future__ import annotations

import logging
import secrets
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from termdeck import __version__


def _check() -> None:
    from PySide6.QtWidgets import QApplication

    from termdeck.app import build_main_window, install_translation
    from termdeck.domain.models import Connection, Library, Protocol, Secrets
    from termdeck.infrastructure.encrypted_file import EncryptedFile
    from termdeck.infrastructure.transports.serial_port import list_serial_ports

    app = cast(QApplication, QApplication.instance() or QApplication([]))
    if not install_translation(app):
        raise RuntimeError("Qt Türkçe çevirisi yüklenemedi")
    list_serial_ports()
    root = logging.getLogger()
    before = set(root.handlers)
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        try:
            window = build_main_window(folder)
            try:
                window.show()
                window.start()
                app.processEvents()
                store = EncryptedFile(folder / "test.termdeck")
                password = secrets.token_urlsafe()
                device = Connection("test", "Test", Protocol.SSH, host="192.0.2.1")
                library = Library((device,))
                credentials = Secrets(password=secrets.token_urlsafe())
                try:
                    store.create(password)
                    store.save(library)
                    store.put(device.id, credentials)
                    store.lock()
                    store.unlock(password)
                    if store.load() != library or store.get(device.id) != credentials:
                        raise RuntimeError("Şifreli dosya doğrulanamadı")
                finally:
                    store.lock()
            finally:
                window.close()
        finally:
            for handler in set(root.handlers) - before:
                root.removeHandler(handler)
                handler.close()


def run(report: Path) -> int:
    try:
        _check()
    except Exception:
        report.write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    report.write_text(f"TermDeck {__version__} OK\n", encoding="utf-8")
    return 0
