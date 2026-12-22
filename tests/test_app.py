"""The whole application with real files, real encryption and a local SSH server."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import paramiko
import pytest
from PySide6.QtWidgets import QDialog, QLineEdit
from pytestqt.qtbot import QtBot

import termdeck.app as app
from termdeck.domain.models import HostKey
from termdeck.ui.connection_tree import ConnectionTree
from termdeck.ui.dialogs.connection_edit import ConnectionEditDialog
from termdeck.ui.dialogs.unlock import UnlockDialog
from termdeck.ui.main_window import MainWindow
from termdeck.ui.tabs import SessionTabs
from termdeck.ui.terminal_widget import TerminalWidget
from tests.ssh_server import HOST, PASSWORD, USER, SshTestServer, ed25519_pem, load_ed25519

SECRET = "Sup3r-Secret-ğ"
MASTER = "Ana-Parola-ş1"


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield
    for handler in [h for h in root.handlers if h not in before]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def fill(**values: str) -> Callable[[QDialog], int]:
    def run(dialog: QDialog) -> int:
        for name, value in values.items():
            field = dialog.findChild(QLineEdit, name)
            assert field is not None, name
            field.setText(value)
        dialog.accept()
        return dialog.result()

    return run


def child(window: MainWindow, kind: type) -> object:
    found = window.findChild(kind)
    assert found is not None
    return found


def start(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, home: Path) -> MainWindow:
    monkeypatch.setattr(UnlockDialog, "exec", fill(password=MASTER, repeat=MASTER))
    window = app.build_main_window(home)
    qtbot.addWidget(window)
    with qtbot.waitExposed(window):
        window.show()
    window.start()
    return window


def assert_no_secret(home: Path, *secrets: str) -> None:
    files = [p for p in home.rglob("*") if p.is_file()]
    assert {"connections.json", "vault.bin", "termdeck.log"} <= {p.name for p in files}
    for path in files:
        data = path.read_bytes()
        for secret in secrets:
            for form in (secret, secret.encode("unicode_escape").decode()):
                assert form.encode() not in data, path.name


def test_no_secret_in_any_file(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    home = tmp_path / "yeni" / "klasör"
    caplog.set_level(logging.DEBUG)
    window = start(qtbot, monkeypatch, home)
    monkeypatch.setattr(
        ConnectionEditDialog,
        "exec",
        fill(name="Müşteri-ğ", host="h", username="admin", password=SECRET, enable_secret=SECRET),
    )
    tree = child(window, ConnectionTree)
    assert isinstance(tree, ConnectionTree)
    tree.new_connection_requested.emit("İstanbul")
    window.close()
    assert "Müşteri-ğ" in (home / "connections.json").read_text(encoding="utf-8")
    assert_no_secret(home, SECRET, MASTER)
    assert SECRET not in caplog.text
    assert MASTER not in caplog.text


def test_ssh_session(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asked: list[tuple[object, str, int, HostKey]] = []

    def ask(parent: object, host: str, port: int, key: HostKey) -> bool:
        # Asked by the worker thread, but only the GUI thread may show it.
        assert threading.current_thread() is threading.main_thread()
        asked.append((parent, host, port, key))
        return True

    monkeypatch.setattr(app, "ask_unknown_host_key", ask)
    server_key: paramiko.PKey = load_ed25519(ed25519_pem())
    window = start(qtbot, monkeypatch, tmp_path)
    tree = child(window, ConnectionTree)
    tabs = child(window, SessionTabs)
    assert isinstance(tree, ConnectionTree)
    assert isinstance(tabs, SessionTabs)
    with SshTestServer([server_key]) as server:
        monkeypatch.setattr(
            ConnectionEditDialog,
            "exec",
            fill(name="SW1", host=HOST, port=str(server.port), username=USER, password=PASSWORD),
        )
        tree.new_connection_requested.emit("")
        selected = tree.selected_connection_id()
        assert selected is not None
        tree.connect_requested.emit(selected)
        qtbot.waitUntil(lambda: tabs.connected_count() == 1, timeout=10000)
        [(parent, host, port, key)] = asked
        assert (parent, host, port) == (window, HOST, server.port)
        assert key.key_type == "ssh-ed25519"
        assert (tmp_path / "known_hosts").exists()
        terminal = tabs.currentWidget().findChild(TerminalWidget)
        assert terminal is not None
        qtbot.keyClicks(terminal, "show")
        qtbot.waitUntil(lambda: server.received == b"show", timeout=5000)
        tabs.close_all()
        assert server.client_disconnected
    window.close()
    assert_no_secret(tmp_path, PASSWORD, MASTER)


# --- the real program in its own process ---

PROLOGUE = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from termdeck.__main__ import main
qt = QApplication([])
seen = []
def step():
    modal = QApplication.activeModalWidget()
    if modal is not None:
        seen.append(modal.text() if isinstance(modal, QMessageBox) else modal.windowTitle())
        modal.reject()
        return
    for window in QApplication.topLevelWidgets():
        if window.isVisible() and window.windowTitle() == "TermDeck":
            seen.append("window")
            window.close()
timer = QTimer()
timer.timeout.connect(step)
timer.start(200)
"""


def run_program(home: Path, code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-c", PROLOGUE + code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "TERMDECK_HOME": str(home), "QT_QPA_PLATFORM": "offscreen"},
    )


def test_program_starts_and_ends(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
def fail():
    raise RuntimeError("-".join(["Sup3r", "Secret"]))
QTimer.singleShot(100, fail)
code = main([])
box = QDialogButtonBox(QDialogButtonBox.StandardButton.No)
print(code, seen, box.buttons()[0].text().replace("&", ""))
""",
    )
    assert result.returncode == 0, result.stderr
    # Qt's own buttons are Turkish, too.
    assert result.stdout.strip() == "0 ['Ana parola oluştur', 'window'] Hayır"
    log = (tmp_path / "termdeck.log").read_text(encoding="utf-8")
    assert "RuntimeError" in log  # nobody sees stderr of a desktop program
    assert "Sup3r-Secret" not in log


def test_second_instance_is_refused(tmp_path: Path) -> None:
    # Two programs would overwrite each other's connections and passwords.
    result = run_program(
        tmp_path,
        """
from pathlib import Path
from PySide6.QtCore import QLockFile
import os
lock = QLockFile(str(Path(os.environ["TERMDECK_HOME"]) / "termdeck.lock"))
assert lock.tryLock(0)
print(main([]), seen)
""",
    )
    assert result.stdout.strip() == "1 ['TermDeck zaten açık']", result.stderr


def test_unusable_data_folder(tmp_path: Path) -> None:
    home = tmp_path / "file"
    home.write_text("x")
    result = run_program(home, "print(main([]), len(seen), seen[0].splitlines()[0])\n")
    assert result.stdout.strip() == "1 1 TermDeck başlatılamadı", result.stderr


def test_version_does_not_need_qt() -> None:
    code = (
        "import sys\nfrom termdeck.__main__ import main\n"
        "try:\n    main(['--version'])\nexcept SystemExit:\n    print('PySide6' in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert result.stdout.split() == ["TermDeck", "0.1.0", "False"]
