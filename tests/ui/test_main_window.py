from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
)
from pytestqt.qtbot import QtBot

import termdeck.ui.main_window as module
from termdeck.application.connection_service import ConnectionService
from termdeck.application.group_service import GroupService
from termdeck.application.vault_service import VaultService
from termdeck.domain.errors import StorageError, VaultLocked
from termdeck.domain.models import (
    Connection,
    Library,
    LoginProfile,
    Protocol,
    Secrets,
    SessionState,
    Settings,
)
from termdeck.ui.connection_tree import ConnectionTree
from termdeck.ui.dialogs.connection_edit import ConnectionEditDialog
from termdeck.ui.dialogs.settings import SettingsDialog
from termdeck.ui.dialogs.unlock import UnlockDialog
from termdeck.ui.main_window import MainWindow
from termdeck.ui.session_tab import SessionTab
from termdeck.ui.tabs import SessionTabs
from termdeck.ui.terminal_widget import TerminalWidget
from tests.fakes import (
    FakeClock,
    FakeEmulator,
    FakeRepository,
    FakeSettingsRepository,
    FakeVault,
)

S = SessionState
MASTER = "ana-parola-ğ"
MANUAL = LoginProfile(auto_login=False)
SSH = Connection("ssh", "SW1", Protocol.SSH, "A/B", host="10.0.0.1", username="admin")
TELNET = Connection("tel", "SW2", Protocol.TELNET, "A", host="10.0.0.2")
PLAIN = Connection("plain", "SW3", Protocol.TELNET, host="10.0.0.3", login=MANUAL)
PW = Secrets(password="pw-1")
Button = QMessageBox.StandardButton
Accepted = QDialog.DialogCode.Accepted


class FakeSession:
    last_error = None

    def __init__(
        self,
        connection: Connection,
        secrets: Secrets | None,
        on_state: Callable[[SessionState, str | None], None],
    ) -> None:
        self.connection = connection
        self.secrets = secrets
        self.on_state = on_state
        self.closed = 0

    def start(self, cols: int, rows: int) -> None: ...
    def write(self, data: bytes) -> None: ...
    def resize(self, cols: int, rows: int) -> None: ...

    def close(self) -> None:
        self.closed += 1


class Bench:
    """A window with fakes. Every dialog must be expected, see `script`."""

    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self.qtbot = qtbot
        self.monkeypatch = monkeypatch
        self.repo = FakeRepository(Library((SSH, TELNET, PLAIN), ("Boş",)))
        self.settings_repo = FakeSettingsRepository()
        self.store = FakeVault(MASTER, unlocked=True)
        self.store.data = {"ssh": PW, "tel": PW}
        self.clock = FakeClock()
        self.ini = tmp_path / "window.ini"
        self.sessions: list[FakeSession] = []
        self.histories: list[int] = []
        self.warnings: list[str] = []
        self.questions: list[str] = []
        self.answer = Button.Yes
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
            return self.answer

        monkeypatch.setattr(QMessageBox, "warning", warning)
        monkeypatch.setattr(QMessageBox, "question", question)
        for dialog in (UnlockDialog, ConnectionEditDialog, SettingsDialog):
            self.script(dialog)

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
        vault = VaultService(self.store, self.clock, 1)
        connections = ConnectionService(self.repo, self.store)
        self.vault = vault
        self.connections = connections

        def make_session(
            connection: Connection,
            secrets: Secrets | None,
            on_data: Callable[[bytes], None],
            on_state: Callable[[SessionState, str | None], None],
        ) -> FakeSession:
            self.sessions.append(FakeSession(connection, secrets, on_state))
            return self.sessions[-1]

        def make_emulator(cols: int, rows: int, history: int) -> FakeEmulator:
            self.histories.append(history)
            return FakeEmulator(cols, rows)

        window = MainWindow(
            connections,
            GroupService(connections),
            vault,
            self.settings_repo,
            make_session,  # type: ignore[arg-type]
            make_emulator,
            lambda: ["COM3"],
            lambda host, port: None,
            QSettings(str(self.ini), QSettings.Format.IniFormat),
        )
        self.windows.append(window)
        self.qtbot.addWidget(window)
        return window

    def start(self) -> Bench:
        self.window = self.build()
        with self.qtbot.waitExposed(self.window):
            self.window.show()
        self.window.start()
        return self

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
    def tab(self) -> SessionTab:
        found = self.tabs.currentWidget()
        assert isinstance(found, SessionTab)
        return found

    @property
    def status(self) -> str:
        label = self.window.findChild(QLabel, "status")
        assert label is not None
        return label.text()

    def action(self, name: str) -> QAction:
        found = self.window.findChild(QAction, name)
        assert found is not None, name
        return found

    def connect(self, id: str, state: SessionState | None = S.CONNECTED) -> FakeSession:
        self.tree.connect_requested.emit(id)
        session = self.sessions[-1]
        if state is not None:
            tab = self.tab
            session.on_state(state, None)
            self.qtbot.waitUntil(lambda: tab.state is state)
        return session

    def names(self) -> set[str]:
        return {c.name for c in self.repo.library.connections}

    def group_of(self, id: str) -> str:
        return next(c.group for c in self.repo.library.connections if c.id == id)


@pytest.fixture
def bench(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Bench]:
    bench = Bench(qtbot, monkeypatch, tmp_path)
    yield bench
    bench.answer = Button.Yes
    for window in bench.windows:
        window.close()


@pytest.fixture
def started(bench: Bench) -> Bench:
    return bench.start()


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


def cancel(dialog: QDialog) -> None:
    dialog.reject()


unlock = save(password=MASTER)


# --- window ---


def test_toolbar_and_status(started: Bench) -> None:
    texts = {
        "new_connection": "+ Bağlantı",
        "new_group": "+ Grup",
        "connect": "Bağlan",
        "lock": "Kilitle",
        "settings": "Ayarlar",
    }
    for name, text in texts.items():
        assert started.action(name).text() == text
        # The terminal needs every key, for example Ctrl+N and Ctrl+L.
        assert started.action(name).shortcut().isEmpty()
    assert started.window.windowTitle() == "TermDeck"
    assert started.status == "Kasa: açık · 0 oturum bağlı"
    started.tree.select_connection("ssh")
    assert started.tree.selected_connection_id() == "ssh"


def test_first_start_creates_the_vault(bench: Bench) -> None:
    bench.store.master = None
    bench.store.unlocked = False
    bench.script(UnlockDialog, save(password=MASTER, repeat=MASTER))
    bench.start()
    assert bench.store.master == MASTER
    assert bench.status.startswith("Kasa: açık")


def test_start_with_a_vault_does_not_ask(bench: Bench) -> None:
    bench.store.unlocked = False
    bench.start()  # an unexpected dialog would fail
    assert bench.status == "Kasa: kilitli · 0 oturum bağlı"
    assert bench.action("lock").text() == "Kilidi aç"


def test_geometry_is_restored(started: Bench) -> None:
    started.window.resize(731, 477)
    splitter = started.window.findChild(QSplitter)
    assert splitter is not None
    splitter.setSizes([301, 430])
    sizes = splitter.sizes()
    started.window.close()
    assert started.ini.exists()
    second = started.build()
    with started.qtbot.waitExposed(second):
        second.show()
    assert (second.width(), second.height()) == (731, 477)
    other = second.findChild(QSplitter)
    assert other is not None
    assert other.sizes() == sizes


# --- vault ---


def test_lock_and_unlock(started: Bench) -> None:
    started.connections.delete("plain")
    started.action("lock").trigger()
    assert not started.store.unlocked
    assert started.status == "Kasa: kilitli · 0 oturum bağlı"
    started.connections.delete("ssh")
    assert "ssh" in started.store.data
    started.script(UnlockDialog, unlock)
    started.action("lock").trigger()
    assert started.store.unlocked
    assert started.action("lock").text() == "Kilitle"
    assert "ssh" not in started.store.data  # waiting deletes are done now


def test_auto_lock(started: Bench) -> None:
    timer = started.window.findChild(QTimer, "auto_lock")
    assert timer is not None
    assert timer.isActive()
    assert timer.interval() == 30_000
    session = started.connect("plain")
    started.vault.set_auto_lock_minutes(1)
    started.clock.advance(61)
    timer.timeout.emit()  # type: ignore[attr-defined]
    assert started.status == "Kasa: kilitli · 1 oturum bağlı"
    assert session.closed == 0  # open sessions stay open


def test_settings_decide_about_auto_lock(bench: Bench) -> None:
    bench.settings_repo.settings = Settings(auto_lock_minutes=5)
    bench.start()
    bench.clock.advance(4 * 60)
    assert not bench.vault.check_idle()
    bench.clock.advance(61)
    assert bench.vault.check_idle()


@pytest.mark.parametrize("how", ["key", "mouse"])
def test_activity_delays_auto_lock(started: Bench, how: str) -> None:
    started.connect("plain")
    started.vault.set_auto_lock_minutes(1)
    terminal = started.tab.findChild(TerminalWidget)
    assert terminal is not None
    started.clock.advance(50)
    if how == "key":
        started.qtbot.keyClick(terminal, Qt.Key.Key_A)
    else:
        started.qtbot.mouseClick(terminal, Qt.MouseButton.LeftButton)
    started.clock.advance(50)
    assert not started.vault.check_idle()
    started.clock.advance(11)
    assert started.vault.check_idle()


# --- connect ---


def test_connect(started: Bench) -> None:
    session = started.connect("ssh")
    assert session.connection == SSH
    assert session.secrets == PW
    assert started.histories == [5000]
    assert started.tabs.tabText(0) == "SW1"
    assert started.status == "Kasa: açık · 1 oturum bağlı"
    session.on_state(S.CLOSED, None)
    started.qtbot.waitUntil(lambda: started.status == "Kasa: açık · 0 oturum bağlı")


def test_tree_shows_connected(started: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[set[str]] = []
    monkeypatch.setattr(started.tree, "set_connected", lambda ids: seen.append(set(ids)))
    started.connect("ssh")
    assert seen[-1] == {"ssh"}
    started.tabs.close_all()
    assert seen[-1] == set()


def test_connect_button(started: Bench) -> None:
    started.action("connect").trigger()
    assert started.sessions == []
    assert started.window.statusBar().currentMessage() == "Önce listeden bir bağlantı seçin"
    started.tree.select_connection("tel")
    started.action("connect").trigger()
    assert [s.connection for s in started.sessions] == [TELNET]


@pytest.mark.parametrize("id", ["ssh", "tel"])
def test_locked_vault_is_opened_first(started: Bench, id: str) -> None:
    started.vault.lock()
    started.script(UnlockDialog, unlock)
    assert started.connect(id, None).secrets == PW


def test_connect_without_unlocking(started: Bench) -> None:
    started.vault.lock()
    started.script(UnlockDialog, cancel)
    assert started.connect("tel", None).secrets is None


def test_manual_login_needs_no_vault(started: Bench) -> None:
    started.vault.lock()
    assert started.connect("plain", None).secrets is None


def test_ssh_always_needs_the_vault(bench: Bench) -> None:
    # Without auto login there is still a password or a key passphrase.
    bench.repo.library = Library((replace(SSH, login=MANUAL, ssh_key_path="/k"),))
    bench.store.unlocked = False
    bench.start()
    bench.script(UnlockDialog, unlock)
    assert bench.connect("ssh", None).secrets == PW


def test_without_a_vault_there_is_nothing_to_unlock(bench: Bench) -> None:
    bench.store.master = None
    bench.store.unlocked = False
    bench.script(UnlockDialog, cancel)
    bench.start()
    assert bench.connect("tel", None).secrets is None  # asks only once, at the start


def test_reconnect_uses_the_changed_connection(started: Bench) -> None:
    started.connect("ssh", S.FAILED)
    changed = replace(SSH, host="10.9.9.9")
    started.connections.update(changed, Secrets(password="pw-2"))
    button = started.tab.findChild(QPushButton, "reconnect")
    assert button is not None
    button.click()
    assert started.sessions[-1].connection == changed
    assert started.sessions[-1].secrets == Secrets(password="pw-2")
    started.connections.delete("ssh")
    started.sessions[-1].on_state(S.CLOSED, None)
    started.qtbot.waitUntil(lambda: started.tab.state is S.CLOSED)
    button.click()  # the tab still works
    assert started.sessions[-1].connection.id == "ssh"
    assert started.sessions[-1].secrets is None


# --- add and edit connections ---


def test_new_connection(started: Bench) -> None:
    started.script(
        ConnectionEditDialog, save(name="Yeni", host="h", username="u", password="gizli-ğ")
    )
    started.tree.new_connection_requested.emit("A/B")
    [new] = [c for c in started.repo.library.connections if c.name == "Yeni"]
    assert new.group == "A/B"
    assert started.store.data[new.id] == Secrets(password="gizli-ğ")
    assert started.tree.selected_connection_id() == new.id
    started.script(ConnectionEditDialog, save(name="Yeni 2", host="h", username="u"))
    started.action("new_connection").trigger()
    assert started.group_of(started.tree.selected_connection_id() or "") == "A/B"


def test_dialog_offers_all_groups(started: Bench) -> None:
    seen: list[list[str]] = []

    class Dialog(ConnectionEditDialog):
        def __init__(self, groups: list[str], *args: object, **kwargs: object) -> None:
            seen.append(list(groups))
            super().__init__(groups, *args, **kwargs)  # type: ignore[arg-type]

        def exec(self) -> int:
            return 0

    started.monkeypatch.setattr(module, "ConnectionEditDialog", Dialog)
    started.action("new_connection").trigger()
    assert seen == [["A", "A/B", "Boş"]]


def test_cancelled_edit_changes_nothing(started: Bench) -> None:
    started.script(ConnectionEditDialog, cancel, cancel)
    started.action("new_connection").trigger()
    started.tree.edit_requested.emit("ssh")
    assert started.repo.saves == 0


def test_edit(started: Bench) -> None:
    def step(dialog: QDialog) -> None:
        field = dialog.findChild(QLineEdit, "password")
        assert field is not None
        assert field.text() == "pw-1"
        save(name="SW1-yeni", password="pw-2")(dialog)

    started.script(ConnectionEditDialog, step)
    started.tree.edit_requested.emit("ssh")
    assert "SW1-yeni" in started.names()
    assert started.store.data["ssh"] == Secrets(password="pw-2")


def test_edit_while_locked_keeps_the_passwords(started: Bench) -> None:
    started.vault.lock()
    started.script(ConnectionEditDialog, save(name="SW1-yeni"))
    started.tree.edit_requested.emit("ssh")
    assert "SW1-yeni" in started.names()
    assert started.store.data["ssh"] == PW


def test_unlock_inside_the_dialog(started: Bench) -> None:
    started.vault.lock()
    started.script(UnlockDialog, cancel, unlock)
    parents: list[object] = []
    started.monkeypatch.setattr(QApplication, "activeModalWidget", lambda: started.dialogs[0])

    def step(dialog: QDialog) -> None:
        button = dialog.findChild(QPushButton, "unlock")
        field = dialog.findChild(QLineEdit, "password")
        assert button is not None
        assert field is not None
        button.click()
        assert not field.isEnabled()
        button.click()
        assert field.text() == "pw-1"
        parents.extend(d.parent() for d in started.dialogs[1:])
        dialog.reject()

    started.script(ConnectionEditDialog, step)
    started.tree.edit_requested.emit("ssh")
    assert parents == [started.dialogs[0]] * 2  # in front of the edit dialog


def test_auto_lock_during_the_dialog_loses_nothing(started: Bench) -> None:
    def step(dialog: QDialog) -> None:
        edit(dialog, name="Yeni", host="h", username="u", password="gizli")
        started.vault.lock()
        dialog.accept()

    started.script(ConnectionEditDialog, step)
    started.script(UnlockDialog, unlock)
    started.action("new_connection").trigger()
    assert started.warnings == []
    assert Secrets(password="gizli") in started.store.data.values()


@pytest.mark.parametrize("id", [None, "ssh"])
def test_auto_lock_and_no_unlock_keeps_the_connection(started: Bench, id: str | None) -> None:
    def step(dialog: QDialog) -> None:
        edit(dialog, name="Yeni", host="h", username="u", password="gizli")
        started.vault.lock()
        dialog.accept()

    started.script(ConnectionEditDialog, step)
    started.script(UnlockDialog, cancel)
    if id is None:
        started.action("new_connection").trigger()
    else:
        started.tree.edit_requested.emit(id)
    assert "Yeni" in started.names()
    assert started.warnings == ["Kasa kilitli olduğu için şifreler kaydedilmedi"]
    assert started.store.data["ssh"] == PW


def test_duplicate(started: Bench) -> None:
    started.vault.lock()
    started.script(UnlockDialog, unlock)  # otherwise the copy would have no password
    started.tree.duplicate_requested.emit("ssh")
    copy = started.tree.selected_connection_id()
    assert "SW1 (kopya)" in started.names()
    assert copy not in (None, "ssh")
    assert started.store.data[copy or ""] == PW


def test_delete(started: Bench) -> None:
    started.answer = Button.No
    started.tree.delete_requested.emit("ssh")
    assert started.questions == ["SW1 silinsin mi? Kayıtlı şifreleri de silinir."]
    assert "SW1" in started.names()
    started.answer = Button.Yes
    started.tree.delete_requested.emit("ssh")
    assert "SW1" not in started.names()
    assert "ssh" not in started.store.data
    started.tree.select_connection("ssh")
    assert started.tree.selected_connection_id() is None  # the tree is up to date


def test_move(started: Bench) -> None:
    started.tree.move_requested.emit("plain", "A/B")
    assert started.group_of("plain") == "A/B"


# --- groups ---


def answer_text(bench: Bench, text: str, ok: bool = True) -> list[tuple[object, ...]]:
    calls: list[tuple[object, ...]] = []

    def get_text(*args: object, **kwargs: object) -> tuple[str, bool]:
        calls.append((*args, *kwargs.values()))
        return text, ok

    bench.monkeypatch.setattr(QInputDialog, "getText", get_text)
    return calls


def test_new_group(started: Bench) -> None:
    answer_text(started, " İzmir ")
    started.tree.new_group_requested.emit("A")
    started.tree.new_group_requested.emit("")
    assert {"A/İzmir", "İzmir"} <= set(started.repo.library.empty_groups)
    started.tree.select_connection("tel")
    answer_text(started, "Depo")
    started.action("new_group").trigger()
    assert "A/Depo" in started.repo.library.empty_groups


def test_rename_group(started: Bench) -> None:
    calls = answer_text(started, "C")
    started.tree.rename_group_requested.emit("A/B")
    assert "B" in calls[0]  # only the last part can be edited
    assert started.group_of("ssh") == "A/C"
    started.tree.rename_group_requested.emit("A")
    assert started.group_of("ssh") == "C/C"
    assert started.group_of("tel") == "C"


@pytest.mark.parametrize("name", ["", "  ", "/"])
def test_empty_group_name(started: Bench, name: str) -> None:
    # An empty name would move all connections into the parent group.
    answer_text(started, name)
    started.tree.rename_group_requested.emit("A/B")
    started.tree.new_group_requested.emit("A")
    assert started.warnings == ["Grup adı boş olamaz"] * 2
    assert started.repo.saves == 0


def test_cancelled_group_name(started: Bench) -> None:
    answer_text(started, "X", ok=False)
    started.tree.rename_group_requested.emit("A")
    started.tree.new_group_requested.emit("")
    assert started.repo.saves == 0


def test_delete_group(started: Bench) -> None:
    started.tree.delete_group_requested.emit("A")
    assert started.warnings == ["Grup boş değil"]
    started.tree.delete_group_requested.emit("Boş")
    assert started.repo.library.empty_groups == ()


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
    assert started.vault.check_idle()


def test_settings_change_the_master_password(started: Bench) -> None:
    def step(dialog: QDialog) -> None:
        edit(dialog, old_master=MASTER, new_master="yeni-parola", repeat_master="yeni-parola")
        button = dialog.findChild(QPushButton, "change_master")
        assert button is not None
        button.click()
        dialog.reject()

    started.script(SettingsDialog, step)
    started.action("settings").trigger()
    assert started.store.master == "yeni-parola"


# --- errors ---


def fail(*args: object) -> None:
    raise StorageError("Dosya okunamadı")


def test_unreadable_connections(bench: Bench) -> None:
    bench.monkeypatch.setattr(bench.repo, "load", fail)
    bench.start()
    assert bench.warnings == ["Dosya okunamadı"]
    bench.action("new_connection").trigger()  # says so before the user types anything
    assert bench.warnings == ["Dosya okunamadı"] * 2
    assert bench.repo.saves == 0


def test_unreadable_settings_are_not_overwritten(bench: Bench) -> None:
    bench.monkeypatch.setattr(bench.settings_repo, "load", fail)
    bench.start()
    assert bench.warnings == ["Dosya okunamadı"]
    assert "SW1" in bench.names()
    bench.connect("plain")  # works with the default settings
    bench.action("settings").trigger()
    assert bench.warnings == ["Dosya okunamadı"] * 2
    assert bench.settings_repo.saves == 0


def test_error_while_saving(started: Bench) -> None:
    started.monkeypatch.setattr(started.repo, "save", fail)
    started.tree.move_requested.emit("plain", "A")
    assert started.warnings == ["Dosya okunamadı"]


def test_password_error_still_shows_the_new_connection(started: Bench) -> None:
    # The connection is saved before its passwords.
    started.monkeypatch.setattr(started.store, "put", fail)
    started.script(ConnectionEditDialog, save(name="Yeni", host="h", username="u", password="x"))
    started.action("new_connection").trigger()
    assert started.warnings == ["Dosya okunamadı"]
    [new] = [c for c in started.repo.library.connections if c.name == "Yeni"]
    started.tree.select_connection(new.id)
    assert started.tree.selected_connection_id() == new.id


def test_error_of_a_waiting_delete(started: Bench) -> None:
    started.vault.lock()
    started.tree.delete_requested.emit("ssh")
    started.monkeypatch.setattr(started.store, "delete", fail)
    started.script(UnlockDialog, unlock)
    started.action("lock").trigger()
    assert started.vault.is_unlocked()
    assert started.warnings == ["Dosya okunamadı"]


def test_locked_error_is_not_a_loop(started: Bench) -> None:
    def locked(*args: object) -> None:
        raise VaultLocked("Kasa kilitli")

    started.monkeypatch.setattr(started.store, "put", locked)
    started.script(UnlockDialog, unlock)
    started.script(ConnectionEditDialog, save(password="pw-2"))
    started.tree.edit_requested.emit("ssh")
    assert len(started.warnings) == 1


# --- close ---


def test_close_asks_when_connected(started: Bench) -> None:
    sessions = [started.connect("ssh"), started.connect("plain")]
    started.answer = Button.No
    assert not started.window.close()
    assert started.questions == ["2 oturum bağlı. Program kapatılsın mı?"]
    assert started.window.isVisible()
    assert [s.closed for s in sessions] == [0, 0]
    assert started.store.unlocked
    started.answer = Button.Yes
    assert started.window.close()
    assert [s.closed for s in sessions] == [1, 1]
    assert not started.store.unlocked


def test_close_without_sessions(started: Bench) -> None:
    session = started.connect("plain", None)  # still connecting
    assert started.window.close()
    assert started.questions == []
    assert session.closed == 1
    timer = started.window.findChild(QTimer, "auto_lock")
    assert timer is not None
    assert not timer.isActive()
