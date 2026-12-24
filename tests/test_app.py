"""The whole application with real files, real encryption and a local SSH server."""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import paramiko
import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPushButton,
)
from pytestqt.qtbot import QtBot

import hosttabs.app as app
from hosttabs.domain.models import HostKey, Secrets
from hosttabs.infrastructure.encrypted_file import EncryptedFile
from hosttabs.ui.connection_tree import ConnectionTree
from hosttabs.ui.dialogs.connection_edit import ConnectionEditDialog
from hosttabs.ui.dialogs.credentials import CredentialsDialog
from hosttabs.ui.dialogs.unlock import UnlockDialog
from hosttabs.ui.quick_connect import QuickConnectForm
from hosttabs.ui.tabs import SessionTabs
from hosttabs.ui.terminal_widget import TerminalWidget
from tests.ssh_server import HOST, PASSWORD, SshTestServer, ed25519_pem, load_ed25519

MASTER = "Ana-Parola-ş1"
NAME = "Omurga-Müşteri-ğ"
GROUP = "İstanbul-Şube"
USER = "ag-yonetici-7Kq"  # not "admin": folder names can contain that


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield
    for handler in [h for h in root.handlers if h not in before]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


@pytest.fixture(autouse=True)
def server_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tests.ssh_server.USER", USER)


def fill(**values: str) -> Callable[[QDialog], int]:
    def run(dialog: QDialog) -> int:
        for name, value in values.items():
            field = dialog.findChild(QLineEdit, name)
            if field is not None:  # `repeat` exists only for new files
                field.setText(value)
        dialog.accept()
        assert dialog.result() == QDialog.DialogCode.Accepted
        return dialog.result()

    return run


class Program:
    """Drives the window like a user."""

    def __init__(self, qtbot: QtBot, home: Path) -> None:
        self.window = app.build_main_window(home)
        qtbot.addWidget(self.window)
        with qtbot.waitExposed(self.window):
            self.window.show()
        self.window.start()
        tree = self.window.findChild(ConnectionTree)
        tabs = self.window.findChild(SessionTabs)
        assert tree is not None
        assert tabs is not None
        self.tree = tree
        self.tabs = tabs

    def click(self, name: str) -> None:
        action = self.window.findChild(QAction, name)
        assert action is not None
        action.trigger()


def plain_files(home: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in home.rglob("*") if p.is_file()}


def assert_hidden(data: bytes, where: str) -> None:
    for text in (HOST, NAME, GROUP, USER, PASSWORD, MASTER, "ssh-ed25519"):
        for form in (text, text.encode("unicode_escape").decode()):
            assert form.encode() not in data, (text, where)


def test_whole_program(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """New file, new device, SSH session, restart. No address may be readable anywhere."""
    asked: list[tuple[object, str, int, str]] = []

    def ask(parent: object, host: str, port: int, key: HostKey) -> bool:
        # Asked by the worker thread, but only the GUI thread may show it.
        assert threading.current_thread() is threading.main_thread()
        asked.append((parent, host, port, key.key_type))
        return True

    home = tmp_path / "veri" / "klasör"
    path = tmp_path / "belgeler" / "Cihazlar.hosttabs"
    path.parent.mkdir()
    monkeypatch.setattr(app, "ask_unknown_host_key", ask)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(UnlockDialog, "exec", fill(password=MASTER, repeat=MASTER))
    server_key: paramiko.PKey = load_ed25519(ed25519_pem())
    program = Program(qtbot, home)
    program.click("new_file")

    def connect(server: SshTestServer) -> None:
        program.tree.connect_requested.emit(*selected)
        qtbot.waitUntil(lambda: program.tabs.connected_count() == 1, timeout=10000)
        terminal = program.tabs.currentWidget().findChild(TerminalWidget)
        assert terminal is not None
        qtbot.keyClicks(terminal, "show")
        qtbot.waitUntil(lambda: server.received == b"show", timeout=5000)

    with SshTestServer([server_key]) as server:
        port = server.port
        monkeypatch.setattr(
            ConnectionEditDialog,
            "exec",
            fill(name=NAME, host=HOST, port=str(port), username=USER, password=PASSWORD),
        )
        program.tree.new_connection_requested.emit(str(path), GROUP)
        selected = program.tree.selected_connection()
        assert selected is not None
        connect(server)
        assert asked == [(program.window, HOST, port, "ssh-ed25519")]
    qtbot.waitUntil(lambda: program.tabs.connected_count() == 0, timeout=10000)
    reconnect = program.tabs.currentWidget().findChild(QPushButton, "reconnect")
    info = program.tabs.currentWidget().findChild(QLabel, "info")
    assert reconnect is not None
    assert info is not None
    reconnect.click()  # the server is gone: errors contain the address
    qtbot.waitUntil(lambda: HOST in info.text(), timeout=15000)
    program.window.close()

    files = plain_files(home)
    assert files.keys() == {"hosttabs.log", "window.ini"}
    for name, data in {**files, path.name: path.read_bytes()}.items():
        assert_hidden(data, name)
    assert_hidden(caplog.text.encode(), "log")

    # The next start asks for the password; device, password and host key are in the file.
    program = Program(qtbot, home)
    program.tree.select_connection(*selected)
    assert program.tree.selected_connection() == selected
    program.window.close()


def test_host_key_is_kept_in_the_file(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[int] = []
    path = tmp_path / "a.hosttabs"

    def ask(parent: object, host: str, port: int, key: HostKey) -> bool:
        asked.append(port)
        return True

    monkeypatch.setattr(app, "ask_unknown_host_key", ask)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(UnlockDialog, "exec", fill(password=MASTER, repeat=MASTER))
    with SshTestServer([load_ed25519(ed25519_pem())]) as server:
        program = Program(qtbot, tmp_path / "home")
        program.click("new_file")
        monkeypatch.setattr(
            ConnectionEditDialog,
            "exec",
            fill(name=NAME, host=HOST, port=str(server.port), username=USER, password=PASSWORD),
        )
        program.tree.new_connection_requested.emit(str(path), "")
        program.click("connect")
        qtbot.waitUntil(lambda: program.tabs.connected_count() == 1, timeout=10000)
        program.tabs.close_all()
        program.window.close()
        port = server.port
    store = EncryptedFile(path)
    store.unlock(MASTER)
    key = store.lookup(HOST, port)
    assert key is not None
    assert key.key_type == "ssh-ed25519"
    assert asked == [port]


def test_login_window(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The first password is wrong, the second one works and is stored in the encrypted file."""
    home, path = tmp_path / "home", tmp_path / "a.hosttabs"
    passwords = ["Yanlis-Parola-9x", PASSWORD]
    servers: list[SshTestServer] = []

    def answer(dialog: QDialog) -> int:
        box = dialog.findChild(QCheckBox, "save")
        assert box is not None
        box.setChecked(True)
        if servers:  # the test server accepts one client only
            servers[0].__exit__(None, None, None)
        servers.insert(0, SshTestServer([key]).__enter__())
        monkeypatch.setattr(
            "hosttabs.infrastructure.transports.ssh.socket.create_connection",
            lambda address, timeout: connect((HOST, servers[0].port), timeout),
        )
        return fill(username=USER, password=passwords.pop(0))(dialog)

    key = load_ed25519(ed25519_pem())
    connect = socket.create_connection
    monkeypatch.setattr(app, "ask_unknown_host_key", lambda *args: True)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(UnlockDialog, "exec", fill(password=MASTER, repeat=MASTER))
    monkeypatch.setattr(ConnectionEditDialog, "exec", fill(name=NAME, host=HOST))
    monkeypatch.setattr(CredentialsDialog, "exec", answer)
    program = Program(qtbot, home)
    program.click("new_file")
    program.tree.new_connection_requested.emit(str(path), GROUP)
    program.click("connect")
    qtbot.waitUntil(lambda: program.tabs.connected_count() == 1, timeout=15000)
    assert passwords == []
    program.tabs.close_all()
    program.window.close()
    servers[0].__exit__(None, None, None)

    for name, data in {**plain_files(home), path.name: path.read_bytes()}.items():
        assert_hidden(data, name)
        assert b"Yanlis-Parola-9x" not in data
    assert_hidden(caplog.text.encode(), "log")
    store = EncryptedFile(path)
    store.unlock(MASTER)
    [saved] = store.load().connections
    assert saved.username == USER
    assert store.get(saved.id) == Secrets(password=PASSWORD)


def test_quick_connect_writes_nothing(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Two SSH sessions without a file. Nothing about the device may reach the disk."""
    asked: list[tuple[str, int]] = []

    def ask(parent: object, host: str, port: int, key: HostKey) -> bool:
        asked.append((host, port))
        return True

    home, path = tmp_path / "home", tmp_path / "a.hosttabs"
    key = load_ed25519(ed25519_pem())
    connect = socket.create_connection
    monkeypatch.setattr(app, "ask_unknown_host_key", ask)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(UnlockDialog, "exec", fill(password=MASTER, repeat=MASTER))
    monkeypatch.setattr(CredentialsDialog, "exec", fill(username=USER, password=PASSWORD))
    program = Program(qtbot, home)
    program.click("new_file")  # open and unlocked, but not used
    before = path.read_bytes()
    for _ in range(2):
        with SshTestServer([key]) as server:
            port = server.port
            monkeypatch.setattr(
                "hosttabs.infrastructure.transports.ssh.socket.create_connection",
                lambda address, timeout, port=port: connect((HOST, port), timeout),
            )
            form = program.window.findChild(QuickConnectForm)
            assert form is not None
            protocol = form.findChild(QComboBox, "quick_protocol")
            address = form.findChild(QLineEdit, "quick_host")
            ok = form.findChild(QPushButton, "quick_ok")
            assert protocol is not None
            assert address is not None
            assert ok is not None
            assert protocol.currentText() == "SSH"
            address.setText(HOST)
            ok.click()
            qtbot.waitUntil(lambda: program.tabs.connected_count() == 1, timeout=10000)
            program.tabs.close_all()
    assert asked == [(HOST, 22)]  # remembered until the program ends
    program.window.close()

    assert path.read_bytes() == before
    files = plain_files(home)
    assert files.keys() == {"hosttabs.log", "window.ini"}
    for name, data in files.items():
        assert_hidden(data, name)
    assert_hidden(caplog.text.encode(), "log")


def test_quick_connection_is_saved_in_the_encrypted_file(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    home, path = tmp_path / "home", tmp_path / "a.hosttabs"
    monkeypatch.setattr(app, "ask_unknown_host_key", lambda *args: True)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(UnlockDialog, "exec", fill(password=MASTER, repeat=MASTER))
    monkeypatch.setattr(CredentialsDialog, "exec", fill(username=USER, password=PASSWORD))
    monkeypatch.setattr(ConnectionEditDialog, "exec", fill(name=NAME))
    program = Program(qtbot, home)
    program.click("new_file")
    with SshTestServer([load_ed25519(ed25519_pem())]) as server:
        form = program.window.findChild(QuickConnectForm)
        assert form is not None
        for name, text in (("quick_host", HOST), ("quick_port", str(server.port))):
            field = form.findChild(QLineEdit, name)
            assert field is not None
            field.setText(text)
        ok = form.findChild(QPushButton, "quick_ok")
        assert ok is not None
        ok.click()
        qtbot.waitUntil(lambda: program.tabs.connected_count() == 1, timeout=10000)
        program.tabs.save_requested.emit(program.tabs.currentWidget())
        assert program.tabs.connected_count() == 1
        port = server.port
        program.tabs.close_all()
    program.window.close()

    for name, data in {**plain_files(home), path.name: path.read_bytes()}.items():
        assert_hidden(data, name)
    assert_hidden(caplog.text.encode(), "log")
    store = EncryptedFile(path)
    store.unlock(MASTER)
    [saved] = store.load().connections
    assert (saved.name, saved.host, saved.port, saved.username) == (NAME, HOST, port, USER)
    assert store.get(saved.id) is None  # the password was not typed again
    assert store.lookup(HOST, port) is None


@pytest.mark.parametrize(
    "name",
    [
        "hosttabs.application.vault_service",
        "hosttabs.infrastructure.encrypted_vault",
        "hosttabs.infrastructure.known_hosts",
        "hosttabs.infrastructure.json_repository.JsonConnectionRepository",
    ],
)
def test_old_storage_is_gone(name: str) -> None:
    package, _, last = name.rpartition(".")
    assert importlib.util.find_spec(package) is not None
    assert not hasattr(importlib.import_module(package), last)
    if last.islower():
        assert importlib.util.find_spec(name) is None


# --- the real program in its own process ---

PROLOGUE = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from hosttabs.__main__ import main
qt = QApplication([])
seen = []
def step():
    modal = QApplication.activeModalWidget()
    if modal is not None:
        seen.append(modal.text() if isinstance(modal, QMessageBox) else modal.windowTitle())
        modal.reject()
        return
    for window in QApplication.topLevelWidgets():
        if window.isVisible() and window.windowTitle() == "HostTabs":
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
        env={**os.environ, "HOSTTABS_HOME": str(home), "QT_QPA_PLATFORM": "offscreen"},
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
    assert result.stdout.strip() == "0 ['window'] Hayır"
    log = (tmp_path / "hosttabs.log").read_text(encoding="utf-8")
    assert "RuntimeError" in log  # nobody sees stderr of a desktop program
    assert "Sup3r-Secret" not in log


def test_first_start_takes_over_the_old_settings(tmp_path: Path) -> None:
    old = tmp_path / "termdeck"
    old.mkdir()
    (old / "settings.json").write_text("{}", encoding="utf-8")
    result = run_program(tmp_path / "hosttabs", "print(main([]), seen)\n")
    assert result.stdout.strip() == "0 ['window']", result.stderr
    assert (tmp_path / "hosttabs" / "settings.json").is_file()


def test_program_icon(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
main([])
color = qt.windowIcon().pixmap(32, 32).toImage().pixelColor(16, 0).name()
print(qt.desktopFileName(), color)
""",
    )
    # On macOS the icon belongs to the .app; the desktop file has the same name on Linux.
    color = "#000000" if sys.platform == "darwin" else "#101211"
    assert result.stdout.split() == ["hosttabs", color], result.stderr


def test_second_instance_is_refused(tmp_path: Path) -> None:
    # Two programs would overwrite each other's connections and passwords.
    result = run_program(
        tmp_path,
        """
from pathlib import Path
from PySide6.QtCore import QLockFile
import os
lock = QLockFile(str(Path(os.environ["HOSTTABS_HOME"]) / "hosttabs.lock"))
assert lock.tryLock(0)
print(main([]), seen)
""",
    )
    assert result.stdout.strip() == "1 ['HostTabs zaten açık']", result.stderr


def test_unusable_data_folder(tmp_path: Path) -> None:
    home = tmp_path / "file"
    home.write_text("x")
    result = run_program(home, "print(main([]), len(seen), seen[0].splitlines()[0])\n")
    assert result.stdout.strip() == "1 1 HostTabs başlatılamadı", result.stderr


def test_version_does_not_need_qt() -> None:
    code = (
        "import sys\nfrom hosttabs.__main__ import main\n"
        "try:\n    main(['--version'])\nexcept SystemExit:\n    print('PySide6' in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert result.stdout.split() == ["HostTabs", "0.1.1", "False"]
