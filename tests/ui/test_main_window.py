from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QWidget,
)
from pytestqt.qtbot import QtBot

import hosttabs.ui.main_window as module
from hosttabs.application.memory_host_keys import MemoryHostKeys
from hosttabs.application.ports import HostKeyStore
from hosttabs.application.workspace import OpenFile, Workspace
from hosttabs.domain.errors import (
    AuthenticationFailed,
    HostKeyChanged,
    StorageError,
    TransportError,
)
from hosttabs.domain.models import (
    Connection,
    HostKey,
    Library,
    LoginProfile,
    Protocol,
    Secrets,
    SessionState,
    Settings,
)
from hosttabs.ui.connection_tree import ConnectionTree
from hosttabs.ui.dialogs.change_password import ChangePasswordDialog
from hosttabs.ui.dialogs.connection_edit import ConnectionEditDialog
from hosttabs.ui.dialogs.credentials import CredentialsDialog
from hosttabs.ui.dialogs.settings import SettingsDialog
from hosttabs.ui.dialogs.unlock import UnlockDialog
from hosttabs.ui.main_window import MainWindow
from hosttabs.ui.quick_connect import QuickConnectDialog, QuickConnectForm
from hosttabs.ui.session_tab import SessionTab
from hosttabs.ui.tabs import SessionTabs
from hosttabs.ui.terminal_widget import TerminalWidget
from tests.fakes import FakeClock, FakeEmulator, FakeFile, FakeSettingsRepository

S = SessionState
PASSWORD = "parola-ğ1"
MANUAL = LoginProfile(auto_login=False)
SSH = Connection("ssh", "SW1", Protocol.SSH, "A/B", host="10.0.0.1", username="admin")
TELNET = Connection("tel", "SW2", Protocol.TELNET, "A", host="10.0.0.2")
PLAIN = Connection("plain", "SW3", Protocol.TELNET, host="10.0.0.3", login=MANUAL)
MODEM = Connection("ssh", "Modem", Protocol.TELNET, host="192.168.1.1")  # same id as SW1
PW = Secrets(password="pw-1")
Button = QMessageBox.StandardButton
Accepted = QDialog.DialogCode.Accepted


class FakeSession:
    def __init__(
        self,
        host_keys: HostKeyStore,
        connection: Connection,
        secrets: Secrets | None,
        on_state: Callable[[SessionState, str | None], None],
    ) -> None:
        self.host_keys = host_keys
        self.connection = connection
        self.secrets = secrets
        self.on_state = on_state
        self.last_error: TransportError | None = None
        self.closed = 0

    def start(self, cols: int, rows: int) -> None: ...
    def write(self, data: bytes) -> None: ...
    def resize(self, cols: int, rows: int) -> None: ...

    def close(self) -> None:
        self.closed += 1


class Bench:
    """A window with fakes. Every dialog must be expected, see `script`."""

    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
        self.qtbot = qtbot
        self.monkeypatch = monkeypatch
        self.folder = folder
        self.disk: dict[Path, FakeFile] = {}
        self.work = self.existing("İşyeri", SSH, TELNET, PLAIN)
        self.disk[self.work].library = Library((SSH, TELNET, PLAIN), ("Boş",))
        self.disk[self.work].data = {"ssh": PW, "tel": PW}
        self.home = self.existing("Ev", MODEM)
        self.settings_repo = FakeSettingsRepository()
        self.clock = FakeClock()
        self.ini = folder / "window.ini"
        self.sessions: list[FakeSession] = []
        self.histories: list[int] = []
        self.warnings: list[str] = []
        self.questions: list[str] = []
        self.answers: list[QMessageBox.StandardButton] = []
        self.dialogs: list[QDialog] = []
        self.windows: list[MainWindow] = []

        def warning(
            parent: object, title: str, text: str, *rest: object
        ) -> QMessageBox.StandardButton:
            self.warnings.append(text)
            return Button.Ok

        def question(
            parent: object, title: str, text: str, buttons: object, default: object
        ) -> QMessageBox.StandardButton:
            assert default == Button.No
            self.questions.append(text)
            return self.answers.pop(0) if self.answers else Button.Yes

        monkeypatch.setattr(QMessageBox, "warning", warning)
        monkeypatch.setattr(QMessageBox, "question", question)
        for dialog in (
            UnlockDialog,
            ChangePasswordDialog,
            ConnectionEditDialog,
            CredentialsDialog,
            QuickConnectDialog,
            SettingsDialog,
        ):
            self.script(dialog)
        self.choose("")

    def existing(self, name: str, *connections: Connection) -> Path:
        path = self.folder / f"{name}.hosttabs"
        path.write_bytes(b"encrypted")
        self.disk[path] = FakeFile(PASSWORD)
        self.disk[path].library = Library(connections)
        return path

    def choose(self, path: Path | str) -> None:
        """What the user selects in the next file dialogs; empty means cancel."""

        def answer(*args: object, **kwargs: object) -> tuple[str, str]:
            return str(path), ""

        self.monkeypatch.setattr(QFileDialog, "getOpenFileName", answer)
        self.monkeypatch.setattr(QFileDialog, "getSaveFileName", answer)

    def script(self, dialog: type[QDialog], *steps: Callable[..., None]) -> None:
        """The next `exec` calls of this dialog run these steps instead of waiting for a user."""
        waiting = list(steps)

        def run(shown: QDialog) -> int:
            assert waiting, f"unexpected {dialog.__name__}"
            self.dialogs.append(shown)
            waiting.pop(0)(shown)
            return shown.result()

        self.monkeypatch.setattr(dialog, "exec", run)

    def build(self) -> MainWindow:
        def open_store(path: Path) -> FakeFile:
            return self.disk.setdefault(path, FakeFile())

        self.workspace = Workspace(open_store, self.clock, 1)

        def make_session(
            host_keys: HostKeyStore,
            connection: Connection,
            secrets: Secrets | None,
            on_data: Callable[[bytes], None],
            on_state: Callable[[SessionState, str | None], None],
        ) -> FakeSession:
            self.sessions.append(FakeSession(host_keys, connection, secrets, on_state))
            return self.sessions[-1]

        def make_emulator(cols: int, rows: int, history: int) -> FakeEmulator:
            self.histories.append(history)
            return FakeEmulator(cols, rows)

        window = MainWindow(
            self.workspace,
            self.settings_repo,
            make_session,  # type: ignore[arg-type]
            make_emulator,
            lambda: ["COM3"],
            QSettings(str(self.ini), QSettings.Format.IniFormat),
        )
        self.windows.append(window)
        self.window = window
        self.qtbot.addWidget(window)
        return window

    def start(self) -> Bench:
        self.build()
        with self.qtbot.waitExposed(self.window):
            self.window.show()
        self.window.start()
        return self

    def open(self, path: Path) -> OpenFile:
        """Opens a file like a user."""
        self.choose(path)
        self.script(UnlockDialog, unlock)
        self.action("open_file").trigger()
        self.script(UnlockDialog)
        return self.file(path)

    def file(self, path: Path) -> OpenFile:
        [file] = [f for f in self.workspace.files if f.path == path]
        return file

    @property
    def tree(self) -> ConnectionTree:
        found = self.window.findChild(ConnectionTree)
        assert found is not None
        return found

    @property
    def tabs(self) -> SessionTabs:
        found = self.window.findChild(SessionTabs)
        assert found is not None
        return found

    @property
    def form(self) -> QuickConnectForm:
        """The form in the empty area, not the one in the dialog."""
        [found] = [
            form
            for form in self.window.findChildren(QuickConnectForm)
            if form.window() is self.window
        ]
        return found

    def quick(self, host: str, protocol: str = "SSH", port: str = "") -> FakeSession:
        """Uses the form if it is visible, otherwise the button and its window."""
        count = len(self.sessions)
        if self.form.isVisible():
            enter(self.form, host, protocol, port)
        else:
            self.script(QuickConnectDialog, lambda dialog: enter(dialog, host, protocol, port))
            self.action("quick_connect").trigger()
        assert len(self.sessions) == count + 1
        return self.sessions[-1]

    @property
    def tab(self) -> SessionTab:
        found = self.tabs.currentWidget()
        assert isinstance(found, SessionTab)
        return found

    @property
    def status(self) -> str:
        label = self.window.findChild(QLabel, "status")
        assert label is not None
        return label.text()

    @property
    def message(self) -> str:
        return self.window.statusBar().currentMessage()

    def action(self, name: str) -> QAction:
        found = self.window.findChild(QAction, name)
        assert found is not None, name
        return found

    def connect(
        self, id: str, state: SessionState | None = S.CONNECTED, path: Path | None = None
    ) -> FakeSession:
        self.tree.connect_requested.emit(str(path or self.work), id)
        session = self.sessions[-1]
        if state is not None:
            self.set_state(state)
        return session

    def set_state(self, state: SessionState) -> None:
        tab = self.tab
        self.sessions[-1].on_state(state, None)
        self.qtbot.waitUntil(lambda: tab.state is state)

    def reconnect(self) -> None:
        button = self.tab.findChild(QPushButton, "reconnect")
        assert button is not None
        button.click()

    def info(self) -> str:
        label = self.tab.findChild(QLabel, "info")
        assert label is not None
        return label.text()

    @property
    def library(self) -> Library:
        return self.disk[self.work].library

    def names(self) -> set[str]:
        return {c.name for c in self.library.connections}

    def group_of(self, id: str) -> str:
        return next(c.group for c in self.library.connections if c.id == id)


@pytest.fixture
def bench(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Bench]:
    bench = Bench(qtbot, monkeypatch, tmp_path.resolve())
    yield bench
    bench.answers.clear()
    for window in bench.windows:
        window.close()


@pytest.fixture
def empty(bench: Bench) -> Bench:
    """The very first start."""
    return bench.start()


@pytest.fixture
def started(empty: Bench) -> Bench:
    """One file is open."""
    empty.open(empty.work)
    return empty


def edit(dialog: QDialog, **values: str) -> None:
    for name, value in values.items():
        field = dialog.findChild(QLineEdit, name)
        assert field is not None, name
        field.setText(value)


def save(**values: str) -> Callable[[QDialog], None]:
    def step(dialog: QDialog) -> None:
        edit(dialog, **values)
        dialog.accept()
        assert dialog.result() == Accepted

    return step


def enter(parent: QWidget, host: str, protocol: str = "SSH", port: str = "") -> None:
    box = parent.findChild(QComboBox, "quick_protocol")
    address = parent.findChild(QLineEdit, "quick_host")
    number = parent.findChild(QLineEdit, "quick_port")
    ok = parent.findChild(QPushButton, "quick_ok")
    assert box is not None
    assert address is not None
    assert number is not None
    assert ok is not None
    box.setCurrentText(protocol)
    address.setText(host)
    number.setText(port)
    ok.click()


def cancel(dialog: QDialog) -> None:
    dialog.reject()


unlock = save(password=PASSWORD)


# --- window ---


def test_first_start_asks_nothing(empty: Bench) -> None:
    assert empty.workspace.files == ()
    assert empty.status == "Başlamak için yeni bir dosya oluşturun veya bir dosya açın"
    assert empty.window.windowTitle() == "HostTabs"


def test_toolbar(started: Bench) -> None:
    texts = {
        "new_file": "Yeni dosya",
        "open_file": "Dosya aç",
        "new_connection": "+ Bağlantı",
        "new_group": "+ Grup",
        "connect": "Bağlan",
        "quick_connect": "Hızlı bağlantı",
        "lock": "Kilitle",
        "settings": "Ayarlar",
    }
    for name, text in texts.items():
        assert started.action(name).text() == text
        # The terminal needs every key, for example Ctrl+N and Ctrl+L.
        assert started.action(name).shortcut().isEmpty()


def test_geometry_is_restored(empty: Bench) -> None:
    empty.window.resize(731, 477)
    splitter = empty.window.findChild(QSplitter)
    assert splitter is not None
    splitter.setSizes([301, 430])
    sizes = splitter.sizes()
    empty.window.close()
    second = empty.build()
    with empty.qtbot.waitExposed(second):
        second.show()
    assert (second.width(), second.height()) == (731, 477)
    other = second.findChild(QSplitter)
    assert other is not None
    assert other.sizes() == sizes


# --- files ---


def test_new_file(empty: Bench) -> None:
    empty.choose(empty.folder / "Müşteri")  # the suffix is added
    empty.script(UnlockDialog, save(password="yeni-parola", repeat="yeni-parola"))
    empty.action("new_file").trigger()
    [file] = empty.workspace.files
    assert file.path == empty.folder / "Müşteri.hosttabs"
    assert file.is_unlocked()
    assert empty.disk[file.path].master == "yeni-parola"
    assert empty.status == "1 dosya · 0 oturum bağlı"
    assert empty.tree.selected_file() == str(file.path)  # ready for the first connection


@pytest.mark.parametrize("name", ["İşyeri.hosttabs", "İşyeri"])
def test_new_file_never_replaces_a_file(empty: Bench, name: str) -> None:
    empty.choose(empty.folder / name)
    empty.action("new_file").trigger()  # does not even ask for a password
    assert empty.warnings == ["Bu adda bir dosya zaten var"]
    assert empty.workspace.files == ()


@pytest.mark.parametrize("name", ["new_file", "open_file"])
def test_cancelled_file_dialog(empty: Bench, name: str) -> None:
    empty.action(name).trigger()
    assert empty.workspace.files == ()


def test_cancelled_password(empty: Bench) -> None:
    empty.script(UnlockDialog, cancel, cancel)
    empty.choose(empty.folder / "x.hosttabs")
    empty.action("new_file").trigger()
    empty.choose(empty.work)
    empty.action("open_file").trigger()
    assert empty.workspace.files == ()


def test_files_are_open_together(started: Bench) -> None:
    first = started.file(started.work)
    second = started.open(started.home)
    assert started.workspace.files == (first, second)
    assert first.is_unlocked()  # opening a file does not close or lock the others
    assert second.is_unlocked()
    assert started.status == "2 dosya · 0 oturum bağlı"
    for path, id in ((started.work, "tel"), (started.home, "ssh")):
        started.tree.select_connection(str(path), id)
        assert started.tree.selected_connection() == (str(path), id)
    assert started.connect("ssh", path=started.home).connection == MODEM
    assert started.connect("ssh").connection == SSH


def test_files_with_the_old_suffix_can_be_chosen(
    empty: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    filters: list[str] = []

    def choose(parent: object, title: str, folder: str, filter: str) -> tuple[str, str]:
        filters.append(filter)
        return "", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    empty.action("open_file").trigger()
    assert filters == ["HostTabs (*.hosttabs *.termdeck)"]


def test_opening_an_open_file_only_selects_it(started: Bench) -> None:
    started.open(started.home)
    started.choose(started.work)
    started.action("open_file").trigger()  # an unexpected dialog would fail
    assert len(started.workspace.files) == 2
    assert started.tree.selected_file() == str(started.work)


def test_cancel_keeps_a_file_that_was_already_listed(started: Bench) -> None:
    started.file(started.work).lock()
    started.choose(started.work)
    started.script(UnlockDialog, cancel)
    started.action("open_file").trigger()
    assert len(started.workspace.files) == 1


def test_files_are_listed_again_at_the_next_start(started: Bench) -> None:
    started.open(started.home)
    started.window.close()
    started.start()  # asks nothing: there are two
    assert [f.path for f in started.workspace.files] == [started.work, started.home]
    assert started.status == "2 dosya (2 kilitli) · 0 oturum bağlı"
    started.script(UnlockDialog, unlock)
    started.tree.unlock_requested.emit(str(started.home))
    assert started.file(started.home).is_unlocked()
    assert not started.file(started.work).is_unlocked()
    assert started.status == "2 dosya (1 kilitli) · 0 oturum bağlı"


@pytest.mark.parametrize("answer", ["unlock", "cancel"])
def test_a_single_file_asks_for_its_password_at_the_start(started: Bench, answer: str) -> None:
    started.window.close()
    started.script(UnlockDialog, unlock if answer == "unlock" else cancel)
    started.start()
    assert started.file(started.work).is_unlocked() is (answer == "unlock")


def test_open_files_are_remembered_at_once(started: Bench) -> None:
    # Not only when the window closes: the program could be killed.
    started.script(UnlockDialog, cancel)
    second = started.build()
    second.start()
    assert [f.path for f in started.workspace.files] == [started.work]


def test_close_file(started: Bench) -> None:
    started.open(started.home)
    session = started.connect("plain")
    started.tree.close_requested.emit(str(started.work))
    assert [f.path for f in started.workspace.files] == [started.home]
    assert session.closed == 0  # sessions go on
    started.answers = [Button.Yes]
    started.window.close()
    started.script(UnlockDialog, cancel)
    started.start()
    assert [f.path for f in started.workspace.files] == [started.home]


def test_change_password(started: Bench) -> None:
    started.script(
        ChangePasswordDialog, save(old=PASSWORD, new="yeni-parola", repeat="yeni-parola")
    )
    started.tree.password_requested.emit(str(started.work))
    assert started.disk[started.work].master == "yeni-parola"


def test_password_dialogs_name_the_file(started: Bench) -> None:
    started.file(started.work).lock()
    started.script(UnlockDialog, unlock)
    started.script(ChangePasswordDialog, cancel)
    started.dialogs.clear()
    started.tree.unlock_requested.emit(str(started.work))
    started.tree.password_requested.emit(str(started.work))
    for dialog in started.dialogs:
        label = dialog.findChild(QLabel, "file")
        assert label is not None
        assert label.text() == str(started.work)


# --- lock ---


def test_lock_button_locks_all_files(started: Bench) -> None:
    started.open(started.home)
    session = started.connect("plain")
    started.action("lock").trigger()
    assert not any(f.is_unlocked() for f in started.workspace.files)
    assert started.status == "2 dosya (2 kilitli) · 1 oturum bağlı"
    assert not started.action("lock").isEnabled()
    started.tree.select_connection(str(started.work), "plain")
    assert started.tree.selected_connection() is None  # the devices are hidden
    assert session.closed == 0


def test_lock_one_file(started: Bench) -> None:
    started.open(started.home)
    started.tree.lock_requested.emit(str(started.home))
    assert started.file(started.work).is_unlocked()
    assert not started.file(started.home).is_unlocked()
    assert started.action("lock").isEnabled()


def test_auto_lock(started: Bench) -> None:
    timer = started.window.findChild(QTimer, "auto_lock")
    assert timer is not None
    assert timer.isActive()
    assert timer.interval() == 30_000
    session = started.connect("plain")
    started.workspace.set_auto_lock_minutes(1)
    started.clock.advance(61)
    timer.timeout.emit()  # type: ignore[attr-defined]
    assert started.status == "1 dosya (1 kilitli) · 1 oturum bağlı"
    assert session.closed == 0


def test_settings_decide_about_auto_lock(bench: Bench) -> None:
    bench.settings_repo.settings = Settings(auto_lock_minutes=5)
    bench.start()
    bench.open(bench.work)
    bench.clock.advance(4 * 60)
    assert not bench.workspace.check_idle()
    bench.clock.advance(61)
    assert bench.workspace.check_idle()


@pytest.mark.parametrize("how", ["key", "mouse"])
def test_activity_delays_auto_lock(started: Bench, how: str) -> None:
    started.connect("plain")
    started.workspace.set_auto_lock_minutes(1)
    terminal = started.tab.findChild(TerminalWidget)
    assert terminal is not None
    started.clock.advance(50)
    if how == "key":
        started.qtbot.keyClick(terminal, Qt.Key.Key_A)
    else:
        started.qtbot.mouseClick(terminal, Qt.MouseButton.LeftButton)
    started.clock.advance(50)
    assert not started.workspace.check_idle()
    started.clock.advance(11)
    assert started.workspace.check_idle()


# --- connect ---


def test_connect(started: Bench) -> None:
    session = started.connect("ssh")
    assert session.connection == SSH
    assert session.secrets == PW
    assert session.host_keys is started.file(started.work).host_keys
    assert started.histories == [5000]
    assert started.tabs.tabText(0) == "SW1"
    assert started.status == "1 dosya · 1 oturum bağlı"
    assert started.connect("plain").secrets is None
    started.set_state(S.CLOSED)
    assert started.status == "1 dosya · 1 oturum bağlı"


def test_tree_shows_connected(started: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[set[tuple[str, str]]] = []
    monkeypatch.setattr(started.tree, "set_connected", lambda ids: seen.append(set(ids)))
    started.connect("ssh")
    assert seen[-1] == {(str(started.work), "ssh")}
    started.tabs.close_all()
    assert seen[-1] == set()


def test_connect_button(started: Bench) -> None:
    started.action("connect").trigger()  # only the file is selected
    assert started.sessions == []
    assert started.message == "Önce listeden bir bağlantı seçin"
    started.tree.select_connection(str(started.work), "tel")
    started.action("connect").trigger()
    assert [s.connection for s in started.sessions] == [TELNET]


def test_reconnect_uses_the_changed_connection(started: Bench) -> None:
    started.connect("ssh", S.FAILED)
    changed = replace(SSH, host="10.9.9.9")
    connections = started.file(started.work).connections
    connections.update(changed, Secrets(password="pw-2"))
    started.reconnect()
    assert started.sessions[-1].connection == changed
    assert started.sessions[-1].secrets == Secrets(password="pw-2")
    connections.delete("ssh")
    started.set_state(S.CLOSED)
    started.script(CredentialsDialog, save(password="typed"))
    started.reconnect()  # the tab still works
    assert started.sessions[-1].connection.id == "ssh"
    assert started.sessions[-1].secrets == Secrets(password="typed")


@pytest.mark.parametrize("closed", [False, True])
def test_reconnect_opens_the_file_again(started: Bench, closed: bool) -> None:
    # Password and host keys are in the file.
    started.connect("ssh", S.CLOSED)
    if closed:
        started.workspace.close(started.file(started.work))
    else:
        started.workspace.lock_all()
    started.script(UnlockDialog, cancel, unlock)
    started.reconnect()
    assert len(started.sessions) == 1
    assert started.tab.state is S.FAILED
    assert started.info() == "Hata: Dosya kilitli"
    started.reconnect()
    assert started.sessions[-1].secrets == PW
    assert started.sessions[-1].host_keys is started.file(started.work).host_keys


def test_changed_host_key_is_forgotten_in_its_file(started: Bench) -> None:
    key = HostKey("ssh-ed25519", "AAAA")
    started.open(started.home)
    for path in (started.work, started.home):
        started.disk[path].remember("10.0.0.1", 22, key)
    session = started.connect("ssh")
    session.last_error = HostKeyChanged("10.0.0.1", 22, "old", "new")
    started.monkeypatch.setattr(
        "hosttabs.ui.session_tab.show_host_key_changed", lambda parent, error: True
    )
    started.set_state(S.FAILED)
    assert started.disk[started.work].lookup("10.0.0.1", 22) is None
    assert started.disk[started.home].lookup("10.0.0.1", 22) == key


# --- missing or refused login ---


def login(password: str, username: str = "admin", store: bool = True) -> Callable[[QDialog], None]:
    def step(dialog: QDialog) -> None:
        box = dialog.findChild(QCheckBox, "save")
        assert box is not None
        box.setChecked(store)
        save(username=username, password=password)(dialog)

    return step


def refuse(bench: Bench) -> None:
    """The device does not accept the password. Returns after the next session has started."""
    count = len(bench.sessions)
    bench.sessions[-1].last_error = AuthenticationFailed("Kimlik doğrulama başarısız")
    bench.sessions[-1].on_state(S.FAILED, "Kimlik doğrulama başarısız")
    bench.qtbot.waitUntil(lambda: len(bench.sessions) > count)


def test_missing_password_is_asked(started: Bench) -> None:
    started.disk[started.work].data = {}
    parents: list[object] = []

    def step(dialog: QDialog) -> None:
        parents.append(dialog.parent())
        login("typed", store=False)(dialog)

    started.script(CredentialsDialog, step)
    session = started.connect("ssh")
    assert session.connection == SSH
    assert session.secrets == Secrets(password="typed")
    assert started.disk[started.work].data == {}
    assert parents == [started.window]


def test_cancelled_login(started: Bench) -> None:
    started.disk[started.work].data = {}
    started.script(CredentialsDialog, cancel)
    started.tree.connect_requested.emit(str(started.work), "ssh")
    assert started.sessions == []
    assert started.tab.state is S.CLOSED
    assert started.info() == "Bağlantıdan vazgeçildi"


def test_refused_login_is_corrected_and_saved(started: Bench) -> None:
    file = started.disk[started.work]
    file.data["ssh"] = Secrets("old", "enable", "key")
    started.connect("ssh", None)
    started.script(CredentialsDialog, login("wrong", "root"), login("right", "root"))
    refuse(started)
    refuse(started)
    assert started.sessions[-1].secrets == Secrets("right", "enable", "key")
    assert file.data["ssh"] == Secrets("old", "enable", "key")  # not yet
    started.set_state(S.AUTHENTICATING)
    started.set_state(S.CONNECTED)
    assert file.data["ssh"] == Secrets("right", "enable", "key")
    assert started.library.connections[0] == replace(SSH, username="root")
    assert started.tabs.count() == 1
    started.set_state(S.CLOSED)
    started.reconnect()  # asks nothing
    assert started.sessions[-1].secrets == Secrets("right", "enable", "key")


def test_empty_password_is_not_stored(started: Bench) -> None:
    started.connect("ssh", None)
    started.script(CredentialsDialog, login(""))
    refuse(started)
    started.set_state(S.CONNECTED)
    assert started.sessions[-1].secrets == Secrets(password="")
    # The old password is wrong, so it goes, too.
    assert started.disk[started.work].data == {"tel": PW}


def test_other_errors_do_not_ask_again(started: Bench) -> None:
    session = started.connect("ssh", None)
    session.last_error = TransportError("Sunucu anahtarı reddedildi")
    started.set_state(S.FAILED)
    assert len(started.sessions) == 1


@pytest.mark.parametrize("answer", ["unlock", "cancel"])
def test_save_while_the_file_is_locked(started: Bench, answer: str) -> None:
    started.connect("ssh", None)
    started.script(CredentialsDialog, login("new"))
    refuse(started)
    started.workspace.lock_all()
    started.script(UnlockDialog, unlock if answer == "unlock" else cancel)
    started.set_state(S.CONNECTED)
    expected = Secrets(password="new") if answer == "unlock" else PW
    assert started.disk[started.work].data["ssh"] == expected
    assert started.tab.is_connected()
    assert started.warnings == []


def test_save_after_the_connection_was_deleted(started: Bench) -> None:
    started.connect("ssh", None)
    started.script(CredentialsDialog, login("new"))
    refuse(started)
    started.file(started.work).connections.delete("ssh")
    started.set_state(S.CONNECTED)
    assert "SW1" not in started.names()
    assert "ssh" not in started.disk[started.work].data
    assert started.tab.is_connected()
    assert started.warnings == []


def test_save_error_is_shown(started: Bench) -> None:
    started.connect("ssh", None)
    started.script(CredentialsDialog, login("new"))
    refuse(started)
    started.monkeypatch.setattr(started.disk[started.work], "save", fail)
    started.set_state(S.CONNECTED)
    assert started.warnings == ["Dosya yazılamadı"]
    assert started.tab.is_connected()


def test_closed_tab_saves_nothing(started: Bench) -> None:
    started.connect("ssh", None)
    started.script(CredentialsDialog, login("new"))
    refuse(started)
    session = started.sessions[-1]
    started.tabs.close_all()
    session.on_state(S.CONNECTED, None)
    started.qtbot.wait(50)
    assert started.disk[started.work].data["ssh"] == PW


# --- quick connect ---

ROOT = save(username="root", password="typed")


def test_form_fills_the_empty_area(empty: Bench) -> None:
    assert empty.form.isVisible()
    assert not empty.tabs.isVisible()
    empty.quick("10.9.9.9", "Telnet")
    assert not empty.form.isVisible()
    assert empty.tabs.isVisible()
    assert empty.window.focusWidget() is empty.tab.findChild(TerminalWidget)  # ready to type
    empty.tabs.close_tab(0)
    assert empty.form.isVisible()
    assert not empty.tabs.isVisible()


def test_quick_ssh_without_a_file(empty: Bench) -> None:
    visible: list[bool] = []

    def step(dialog: QDialog) -> None:
        visible.append(empty.tabs.isVisible())
        assert dialog.findChild(QCheckBox, "save") is None  # there is no file
        ROOT(dialog)

    empty.script(CredentialsDialog, step)
    session = empty.quick("10.9.9.9", port="2222")
    assert visible == [True]  # the tab is already there
    connection = session.connection
    assert (connection.host, connection.port, connection.username) == ("10.9.9.9", 2222, "root")
    assert session.secrets == Secrets(password="typed")
    assert isinstance(session.host_keys, MemoryHostKeys)
    assert empty.tabs.tabText(0) == "10.9.9.9"
    empty.set_state(S.CONNECTED)
    assert empty.status == "0 dosya · 1 oturum bağlı"
    empty.set_state(S.CLOSED)
    assert empty.status == "Başlamak için yeni bir dosya oluşturun veya bir dosya açın"


@pytest.mark.parametrize("protocol", ["Telnet", "Seri"])
def test_other_protocols_ask_nothing(empty: Bench, protocol: str) -> None:
    session = empty.quick("10.9.9.9", protocol)
    assert session.secrets is None
    assert session.connection.login == MANUAL
    assert empty.tabs.tabText(0) == ("COM3" if protocol == "Seri" else "10.9.9.9")


def test_quick_connect_leaves_no_trace(started: Bench) -> None:
    file = started.disk[started.work]
    before = (file.library, dict(file.data))
    started.script(CredentialsDialog, ROOT)
    session = started.quick("10.9.9.9")
    session.host_keys.remember("10.9.9.9", 22, HostKey("ssh-ed25519", "AAAA"))
    started.set_state(S.CONNECTED)
    assert (file.library, file.data) == before
    assert file.lookup("10.9.9.9", 22) is None
    started.window.close()
    assert (file.library, file.data) == before
    for path in started.folder.iterdir():
        assert b"10.9.9.9" not in path.read_bytes(), path


def test_locked_files_do_not_matter(started: Bench) -> None:
    started.action("lock").trigger()
    session = started.quick("10.9.9.9", "Telnet")  # asks for no file password
    started.set_state(S.CONNECTED)
    assert started.status == "1 dosya (1 kilitli) · 1 oturum bağlı"
    started.workspace.close(started.file(started.work))
    assert session.closed == 0
    assert started.tab.is_connected()
    started.set_state(S.CLOSED)
    started.reconnect()
    assert started.sessions[-1].connection == session.connection


def test_quick_connections_share_their_host_keys(empty: Bench) -> None:
    empty.open(empty.work)
    first = empty.quick("10.9.9.9", "Telnet")
    second = empty.quick("10.9.9.8", "Telnet")
    assert first.host_keys is second.host_keys
    assert empty.connect("ssh", None).host_keys is empty.file(empty.work).host_keys


def test_changed_host_key_of_a_quick_connection(started: Bench) -> None:
    key = HostKey("ssh-ed25519", "AAAA")
    started.disk[started.work].remember("10.0.0.1", 22, key)
    started.script(CredentialsDialog, ROOT)
    session = started.quick("10.0.0.1")
    session.host_keys.remember("10.0.0.1", 22, key)
    session.last_error = HostKeyChanged("10.0.0.1", 22, "old", "new")
    started.monkeypatch.setattr(
        "hosttabs.ui.session_tab.show_host_key_changed", lambda parent, error: True
    )
    started.set_state(S.FAILED)
    assert session.host_keys.lookup("10.0.0.1", 22) is None
    assert started.disk[started.work].lookup("10.0.0.1", 22) == key


def test_quick_login_is_asked_again(empty: Bench) -> None:
    fields: list[list[str]] = []

    def step(dialog: QDialog) -> None:
        names = ("username", "password")
        fields.append([f.text() for n in names if (f := dialog.findChild(QLineEdit, n))])
        ROOT(dialog)

    empty.script(CredentialsDialog, step, step, step, cancel)
    empty.quick("10.9.9.9")
    refuse(empty)
    empty.set_state(S.CONNECTED)
    empty.set_state(S.CLOSED)
    empty.reconnect()
    assert fields == [["", ""], ["root", ""], ["root", ""]]
    empty.set_state(S.CLOSED)
    empty.reconnect()
    assert empty.info() == "Bağlantıdan vazgeçildi"
    assert len(empty.sessions) == 3
    assert empty.tabs.count() == 1


def test_quick_connect_button(empty: Bench) -> None:
    empty.tree.setFocus()
    empty.action("quick_connect").trigger()
    assert empty.window.focusWidget() is empty.form.findChild(QLineEdit, "quick_host")
    empty.quick("10.9.9.9", "Telnet")
    empty.quick("10.9.9.9", "Telnet")  # now through the window
    assert [empty.tabs.tabText(i) for i in range(2)] == ["10.9.9.9", "10.9.9.9 (2)"]
    empty.script(QuickConnectDialog, cancel)
    empty.action("quick_connect").trigger()
    assert empty.tabs.count() == 2


# --- save a quick connection ---


def values(*names: str, then: Callable[[QDialog], None]) -> tuple[list[str], Callable[..., None]]:
    seen: list[str] = []

    def step(dialog: QDialog) -> None:
        for name in names:
            field = dialog.findChild(QLineEdit, name)
            assert field is not None, name
            seen.append(field.text())
        then(dialog)

    return seen, step


def choose_file(bench: Bench, path: Path | None) -> list[tuple[str, str, list[str], str]]:
    """Answers the question for the file. Returns title, label, files and the first choice."""
    calls: list[tuple[str, str, list[str], str]] = []

    def run(dialog: QInputDialog) -> int:
        dialog.show()
        assert dialog.width() >= 420
        assert dialog.parent() is bench.window
        assert not dialog.isComboBoxEditable()
        calls.append(
            (dialog.windowTitle(), dialog.labelText(), dialog.comboBoxItems(), dialog.textValue())
        )
        if path is not None:
            dialog.setTextValue(str(path))
        dialog.done(QDialog.DialogCode.Rejected if path is None else Accepted)
        return dialog.result()

    def get_item(*args: object, **kwargs: object) -> tuple[str, bool]:
        raise AssertionError("getItem cannot be made wider, use a QInputDialog object")

    bench.monkeypatch.setattr(QInputDialog, "getItem", get_item)
    bench.monkeypatch.setattr(QInputDialog, "exec", run)
    return calls


def test_save_quick_connection(started: Bench) -> None:
    file = started.disk[started.work]
    before = dict(file.data)
    started.script(CredentialsDialog, ROOT)
    session = started.quick("10.9.9.9", port="2222")
    session.host_keys.remember("10.9.9.9", 2222, HostKey("ssh-ed25519", "AAAA"))
    started.set_state(S.CONNECTED)
    seen, step = values(
        "name", "host", "port", "username", "password", then=save(name="SW9", password="")
    )
    started.script(ConnectionEditDialog, step)
    started.tabs.save_requested.emit(started.tab)
    assert seen == ["10.9.9.9", "10.9.9.9", "2222", "root", ""]
    saved = started.library.connections[-1]
    assert saved == Connection(
        saved.id, "SW9", Protocol.SSH, host="10.9.9.9", port=2222, username="root"
    )
    assert saved.id != session.connection.id
    assert file.data == before  # the typed password was never kept
    assert file.lookup("10.9.9.9", 2222) is None
    assert started.tree.selected_connection() == (str(started.work), saved.id)
    # The session goes on and stays a quick connection.
    assert started.tab.is_connected()
    assert session.closed == 0
    assert started.tabs.tabText(0) == "10.9.9.9"
    assert started.tabs.connected_ids() == set()


def test_saved_password_only_if_typed(started: Bench) -> None:
    started.quick("10.9.9.9", "Telnet")
    started.script(ConnectionEditDialog, save(username="ops", password="new"))
    started.tabs.save_requested.emit(started.tab)
    saved = started.library.connections[-1]
    assert saved.login == LoginProfile()  # logs in by itself from now on
    assert (saved.username, saved.protocol) == ("ops", Protocol.TELNET)
    assert started.disk[started.work].data[saved.id] == Secrets(password="new")


def test_save_quick_serial_connection(started: Bench) -> None:
    session = started.quick("", "Seri")
    started.script(ConnectionEditDialog, save(name="Konsol"))
    started.tabs.save_requested.emit(started.tab)
    saved = started.library.connections[-1]
    assert (saved.name, saved.serial) == ("Konsol", session.connection.serial)


def test_last_user_name_is_offered(started: Bench) -> None:
    started.script(CredentialsDialog, cancel, ROOT, save(username="ops", password="x"))
    started.tree.setFocus()
    enter(started.form, "10.9.9.9")
    seen, step = values("username", then=cancel)
    started.script(ConnectionEditDialog, step, step, step)
    started.tabs.save_requested.emit(started.tab)  # nothing was typed yet
    started.reconnect()
    started.tabs.save_requested.emit(started.tab)
    refuse(started)
    started.tabs.save_requested.emit(started.tab)
    assert seen == ["", "root", "ops"]


def test_old_algorithms_are_saved(started: Bench) -> None:
    box = started.form.findChild(QCheckBox, "quick_legacy")
    assert box is not None
    box.setChecked(True)
    started.script(CredentialsDialog, ROOT)
    started.quick("10.9.9.9")
    started.script(ConnectionEditDialog, save())
    started.tabs.save_requested.emit(started.tab)
    assert started.library.connections[-1].legacy_ssh


def test_cancelled_save_changes_nothing(started: Bench) -> None:
    file = started.disk[started.work]
    before = (file.library, dict(file.data))
    started.quick("10.9.9.9", "Telnet")
    started.script(ConnectionEditDialog, cancel)
    started.tabs.save_requested.emit(started.tab)
    assert (file.library, file.data) == before


def test_save_needs_a_file(empty: Bench) -> None:
    empty.quick("10.9.9.9", "Telnet")
    empty.tabs.save_requested.emit(empty.tab)
    assert empty.warnings == ["Önce bir dosya oluşturun veya açın"]


@pytest.mark.parametrize("answer", ["home", "cancel"])
def test_save_asks_for_the_file(started: Bench, answer: str) -> None:
    started.open(started.home)
    started.tree.select_connection(str(started.home), "ssh")
    before = started.library
    calls = choose_file(started, started.home if answer == "home" else None)
    started.quick("10.9.9.9", "Telnet")
    if answer == "home":
        started.script(ConnectionEditDialog, save(name="Yeni"))
    started.tabs.save_requested.emit(started.tab)
    files = [str(started.work), str(started.home)]
    # The file that is selected in the list is offered first.
    assert calls == [("Dosyaya kaydet", "Dosya:", files, str(started.home))]
    assert started.library is before
    names = [c.name for c in started.disk[started.home].library.connections]
    assert names == (["Modem", "Yeni"] if answer == "home" else ["Modem"])


@pytest.mark.parametrize("answer", ["unlock", "cancel"])
def test_save_in_a_locked_file(started: Bench, answer: str) -> None:
    started.quick("10.9.9.9", "Telnet")
    started.workspace.lock_all()
    started.script(UnlockDialog, unlock if answer == "unlock" else cancel)
    if answer == "unlock":
        started.script(ConnectionEditDialog, save(name="Yeni"))
    started.tabs.save_requested.emit(started.tab)
    assert ("Yeni" in started.names()) == (answer == "unlock")
    assert started.warnings == []


def test_close_asks_for_quick_connections(empty: Bench) -> None:
    session = empty.quick("10.9.9.9", "Telnet")
    empty.set_state(S.CONNECTED)
    empty.answers = [Button.No]
    assert not empty.window.close()
    assert empty.questions == ["1 oturum bağlı. Program kapatılsın mı?"]
    assert session.closed == 0


# --- add and edit connections ---


def test_new_connection(started: Bench) -> None:
    started.open(started.home)
    started.script(
        ConnectionEditDialog, save(name="Yeni", host="h", username="u", password="gizli-ğ")
    )
    started.tree.new_connection_requested.emit(str(started.work), "A/B")
    [new] = [c for c in started.library.connections if c.name == "Yeni"]
    assert new.group == "A/B"
    assert started.disk[started.work].data[new.id] == Secrets(password="gizli-ğ")
    assert started.tree.selected_connection() == (str(started.work), new.id)
    assert len(started.disk[started.home].library.connections) == 1
    started.script(ConnectionEditDialog, save(name="Yeni 2", host="h", username="u"))
    started.action("new_connection").trigger()
    file, id = started.tree.selected_connection() or ("", "")
    assert file == str(started.work)
    assert started.group_of(id) == "A/B"


@pytest.mark.parametrize("name", ["new_connection", "new_group"])
def test_buttons_need_a_file(empty: Bench, name: str) -> None:
    empty.action(name).trigger()
    assert empty.message == "Önce listeden bir dosya seçin"


@pytest.mark.parametrize("answer", ["unlock", "cancel"])
def test_button_unlocks_the_selected_file(started: Bench, answer: str) -> None:
    started.file(started.work).lock()
    started.script(UnlockDialog, unlock if answer == "unlock" else cancel)
    if answer == "unlock":
        started.script(ConnectionEditDialog, save(name="Yeni", host="h", username="u"))
    started.action("new_connection").trigger()
    assert ("Yeni" in started.names()) is (answer == "unlock")
    assert started.warnings == []


def test_dialog_offers_the_groups_of_the_file(started: Bench) -> None:
    seen: list[list[str]] = []
    started.open(started.home)

    class Dialog(ConnectionEditDialog):
        def __init__(self, groups: list[str], *args: object, **kwargs: object) -> None:
            seen.append(list(groups))
            super().__init__(groups, *args, **kwargs)  # type: ignore[arg-type]

        def exec(self) -> int:
            return 0

    started.monkeypatch.setattr(module, "ConnectionEditDialog", Dialog)
    for path in (started.work, started.home):
        started.tree.new_connection_requested.emit(str(path), "")
    assert seen == [["A", "A/B", "Boş"], []]


def test_cancelled_edit_changes_nothing(started: Bench) -> None:
    before = started.library
    started.script(ConnectionEditDialog, cancel, cancel)
    started.action("new_connection").trigger()
    started.tree.edit_requested.emit(str(started.work), "ssh")
    assert started.library is before


def test_edit(started: Bench) -> None:
    def step(dialog: QDialog) -> None:
        field = dialog.findChild(QLineEdit, "password")
        assert field is not None
        assert field.text() == "pw-1"
        save(name="SW1-yeni", password="pw-2")(dialog)

    started.script(ConnectionEditDialog, step)
    started.tree.edit_requested.emit(str(started.work), "ssh")
    assert "SW1-yeni" in started.names()
    assert started.disk[started.work].data["ssh"] == Secrets(password="pw-2")


def lock_while_editing(bench: Bench, *answers: Callable[..., None]) -> None:
    def step(dialog: QDialog) -> None:
        edit(dialog, name="Yeni", host="h", username="u", password="gizli")
        bench.workspace.lock_all()
        dialog.accept()

    bench.script(ConnectionEditDialog, step)
    bench.script(UnlockDialog, *answers)
    bench.action("new_connection").trigger()


def test_auto_lock_during_the_dialog_loses_nothing(started: Bench) -> None:
    started.answers = [Button.No]  # do not throw it away
    lock_while_editing(started, cancel, unlock)
    assert started.questions == ["Dosya kilitli. Yaptığınız değişiklikler silinsin mi?"]
    assert started.warnings == []
    assert "Yeni" in started.names()
    assert Secrets(password="gizli") in started.disk[started.work].data.values()
    [new] = [c for c in started.library.connections if c.name == "Yeni"]
    assert started.tree.selected_connection() == (str(started.work), new.id)


def test_auto_lock_during_the_dialog_and_give_up(started: Bench) -> None:
    started.answers = [Button.Yes]
    lock_while_editing(started, cancel)
    assert started.warnings == []
    assert "Yeni" not in started.names()


def test_duplicate(started: Bench) -> None:
    started.tree.duplicate_requested.emit(str(started.work), "ssh")
    file, copy = started.tree.selected_connection() or ("", "")
    assert "SW1 (kopya)" in started.names()
    assert (file, copy) != (str(started.work), "ssh")
    assert started.disk[started.work].data[copy] == PW


def test_delete(started: Bench) -> None:
    started.answers = [Button.No]
    started.tree.delete_requested.emit(str(started.work), "ssh")
    assert started.questions == ["SW1 silinsin mi? Kayıtlı şifreleri de silinir."]
    assert "SW1" in started.names()
    started.tree.delete_requested.emit(str(started.work), "ssh")
    assert "SW1" not in started.names()
    assert "ssh" not in started.disk[started.work].data
    started.tree.select_connection(str(started.work), "ssh")
    assert started.tree.selected_connection() is None  # the tree is up to date


def test_move(started: Bench) -> None:
    started.tree.move_requested.emit(str(started.work), "plain", "A/B")
    assert started.group_of("plain") == "A/B"


# --- groups ---


def answer_text(bench: Bench, text: str, ok: bool = True) -> list[tuple[str, str, str]]:
    """Answers every group name window. Returns title, label and first text of each."""
    calls: list[tuple[str, str, str]] = []

    def run(dialog: QInputDialog) -> int:
        dialog.show()
        assert dialog.width() >= 420  # narrower windows cut their own title
        assert dialog.parent() is bench.window
        calls.append((dialog.windowTitle(), dialog.labelText(), dialog.textValue()))
        dialog.setTextValue(text)
        dialog.done(QDialog.DialogCode.Accepted if ok else QDialog.DialogCode.Rejected)
        return dialog.result()

    def get_text(*args: object, **kwargs: object) -> tuple[str, bool]:
        raise AssertionError("getText cannot be made wider, use a QInputDialog object")

    bench.monkeypatch.setattr(QInputDialog, "getText", get_text)
    bench.monkeypatch.setattr(QInputDialog, "exec", run)
    return calls


def test_new_group(started: Bench) -> None:
    calls = answer_text(started, " İzmir ")
    started.tree.new_group_requested.emit(str(started.work), "A")
    started.tree.new_group_requested.emit(str(started.work), "")
    assert {"A/İzmir", "İzmir"} <= set(started.library.empty_groups)
    assert calls == [("Yeni grup", "Grup adı:", "")] * 2
    started.tree.select_connection(str(started.work), "tel")
    answer_text(started, "Depo")
    started.action("new_group").trigger()
    assert "A/Depo" in started.library.empty_groups


def test_rename_group(started: Bench) -> None:
    calls = answer_text(started, "C")
    started.tree.rename_group_requested.emit(str(started.work), "A/B")
    # Only the last part can be edited.
    assert calls == [("Grubu yeniden adlandır", "Grup adı:", "B")]
    assert started.group_of("ssh") == "A/C"
    started.tree.rename_group_requested.emit(str(started.work), "A")
    assert started.group_of("ssh") == "C/C"
    assert started.group_of("tel") == "C"


@pytest.mark.parametrize("name", ["", "  ", "/"])
def test_empty_group_name(started: Bench, name: str) -> None:
    # An empty name would move all connections into the parent group.
    before = started.library
    answer_text(started, name)
    started.tree.rename_group_requested.emit(str(started.work), "A/B")
    started.tree.new_group_requested.emit(str(started.work), "A")
    assert started.warnings == ["Grup adı boş olamaz"] * 2
    assert started.library is before


def test_cancelled_group_name(started: Bench) -> None:
    before = started.library
    answer_text(started, "X", ok=False)
    started.tree.rename_group_requested.emit(str(started.work), "A")
    started.tree.new_group_requested.emit(str(started.work), "")
    assert started.library is before


def test_delete_group(started: Bench) -> None:
    started.tree.delete_group_requested.emit(str(started.work), "A")
    assert started.warnings == ["Grup boş değil"]
    started.tree.delete_group_requested.emit(str(started.work), "Boş")
    assert started.library.empty_groups == ()


# --- settings ---


def test_settings(started: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    started.connect("plain")
    applied: list[Settings] = []
    monkeypatch.setattr(started.tabs, "apply_settings", applied.append)
    new = Settings(font_size=20, auto_lock_minutes=3, scrollback_lines=77)

    def step(dialog: QDialog) -> None:
        dialog.result_settings = lambda: new  # type: ignore[attr-defined]
        dialog.accept()

    started.script(SettingsDialog, cancel, step)
    started.action("settings").trigger()
    assert started.settings_repo.saves == 0
    started.action("settings").trigger()
    assert started.settings_repo.settings == new
    assert applied == [new]
    started.connect("plain")
    assert started.histories == [5000, 77]
    started.clock.advance(3 * 60)
    assert started.workspace.check_idle()


# --- errors ---


def fail(*args: object) -> None:
    raise StorageError("Dosya yazılamadı")


def test_unreadable_settings_are_not_overwritten(bench: Bench) -> None:
    bench.monkeypatch.setattr(bench.settings_repo, "load", fail)
    bench.start()
    assert bench.warnings == ["Dosya yazılamadı"]
    bench.open(bench.work)
    bench.connect("plain")  # works with the default settings
    bench.action("settings").trigger()
    assert bench.warnings == ["Dosya yazılamadı"] * 2
    assert bench.settings_repo.saves == 0


def test_error_while_saving(started: Bench) -> None:
    started.monkeypatch.setattr(started.disk[started.work], "save", fail)
    started.tree.move_requested.emit(str(started.work), "plain", "A")
    assert started.warnings == ["Dosya yazılamadı"]


def test_password_error_still_shows_the_new_connection(started: Bench) -> None:
    # The connection is saved before its passwords.
    started.monkeypatch.setattr(started.disk[started.work], "put", fail)
    started.script(ConnectionEditDialog, save(name="Yeni", host="h", username="u", password="x"))
    started.action("new_connection").trigger()
    assert started.warnings == ["Dosya yazılamadı"]
    [new] = [c for c in started.library.connections if c.name == "Yeni"]
    started.tree.select_connection(str(started.work), new.id)
    assert started.tree.selected_connection() == (str(started.work), new.id)


def test_request_for_a_file_that_was_just_locked(started: Bench) -> None:
    # A menu can stay open while the file locks itself.
    started.file(started.work).lock()
    work = str(started.work)
    started.tree.edit_requested.emit(work, "ssh")
    started.tree.delete_requested.emit(work, "ssh")
    started.tree.duplicate_requested.emit(work, "ssh")
    started.tree.move_requested.emit(work, "ssh", "A")
    started.tree.delete_group_requested.emit(work, "Boş")
    assert started.warnings == ["Dosya kilitli"] * 5


def test_password_dialog_is_in_front_of_other_dialogs(started: Bench) -> None:
    started.file(started.work).lock()
    other = QDialog()
    started.qtbot.addWidget(other)
    started.monkeypatch.setattr(QApplication, "activeModalWidget", lambda: other)
    started.dialogs.clear()
    parents: list[object] = []

    def step(dialog: QDialog) -> None:
        parents.append(dialog.parent())
        dialog.reject()

    started.script(UnlockDialog, step)
    started.tree.unlock_requested.emit(str(started.work))
    assert parents == [other]


# --- close ---


def test_close_asks_when_connected(started: Bench) -> None:
    sessions = [started.connect("ssh"), started.connect("plain")]
    started.answers = [Button.No]
    assert not started.window.close()
    assert started.questions == ["2 oturum bağlı. Program kapatılsın mı?"]
    assert started.window.isVisible()
    assert [s.closed for s in sessions] == [0, 0]
    assert started.file(started.work).is_unlocked()
    assert started.window.close()
    assert [s.closed for s in sessions] == [1, 1]
    assert not started.file(started.work).is_unlocked()


def test_close_without_sessions(started: Bench) -> None:
    session = started.connect("plain", None)  # still connecting
    assert started.window.close()
    assert started.questions == []
    assert session.closed == 1
    timer = started.window.findChild(QTimer, "auto_lock")
    assert timer is not None
    assert not timer.isActive()
