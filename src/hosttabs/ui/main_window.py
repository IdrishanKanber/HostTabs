from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast

from PySide6.QtCore import QByteArray, QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QWidget,
)

from hosttabs.application.memory_host_keys import MemoryHostKeys
from hosttabs.application.ports import HostKeyStore, SettingsRepository, TerminalEmulator
from hosttabs.application.session import Session
from hosttabs.application.workspace import OpenFile, Workspace
from hosttabs.domain.errors import HostTabsError, StorageError, VaultLocked
from hosttabs.domain.groups import GroupNode, normalize_group
from hosttabs.domain.models import Connection, LoginProfile, Secrets, SessionState, Settings
from hosttabs.ui.connection_tree import ConnectionTree, FileNode
from hosttabs.ui.dialogs.change_password import ChangePasswordDialog
from hosttabs.ui.dialogs.connection_edit import ConnectionEditDialog
from hosttabs.ui.dialogs.settings import SettingsDialog
from hosttabs.ui.dialogs.unlock import UnlockDialog
from hosttabs.ui.login_prompt import LoginPrompt
from hosttabs.ui.quick_connect import QuickConnectDialog, QuickConnectForm
from hosttabs.ui.session_tab import SessionTab
from hosttabs.ui.tabs import SessionTabs

_Data = Callable[[bytes], None]
_State = Callable[[SessionState, str | None], None]


def _paths(root: GroupNode) -> Iterator[str]:
    for child in root.children:
        yield child.path
        yield from _paths(child)


def _accepted(dialog: QDialog) -> bool:
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()


class MainWindow(QMainWindow):
    def __init__(
        self,
        workspace: Workspace,
        settings_repo: SettingsRepository,
        make_session: Callable[[HostKeyStore, Connection, Secrets | None, _Data, _State], Session],
        make_emulator: Callable[[int, int, int], TerminalEmulator],
        list_ports: Callable[[], list[str]],
        window_state: QSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._workspace = workspace
        self._restoring = False
        self._paths: list[str] = []
        self._folder = Path.home()
        self._repo = settings_repo
        self._settings = Settings()
        self._make_session = make_session
        self._make_emulator = make_emulator
        self._ports = list_ports
        self._ini = window_state
        self.setWindowTitle("HostTabs")
        self.resize(1100, 700)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._split = QSplitter()
        self._tree = tree = ConnectionTree()
        self._tabs = SessionTabs()
        self._split.addWidget(tree)
        self._quick_keys = MemoryHostKeys()
        self._quick = QuickConnectForm(self._ports)
        self._quick.connect_requested.connect(self._connect_quick)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._quick)
        self._stack.addWidget(self._tabs)
        self._tabs.currentChanged.connect(self._tab_changed)
        self._split.addWidget(self._stack)
        self._split.setStretchFactor(1, 1)
        self.setCentralWidget(self._split)
        geometry = window_state.value("geometry")
        splitter = window_state.value("splitter")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        if isinstance(splitter, QByteArray):
            self._split.restoreState(splitter)
        toolbar = self.addToolBar("Araçlar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)

        def action(name: str, text: str, fn: Callable[[], None]) -> QAction:
            item = QAction(text, self)
            item.setObjectName(name)
            item.triggered.connect(fn)
            toolbar.addAction(item)
            return item

        action("new_file", "Yeni dosya", self._new_file)
        action("open_file", "Dosya aç", self._open_file)
        action("new_connection", "+ Bağlantı", lambda: self._new_item(False))
        action("new_group", "+ Grup", lambda: self._new_item(True))
        action("connect", "Bağlan", self._connect_selected)
        action("quick_connect", "Hızlı bağlantı", self._quick_connect)
        self._lock = action("lock", "Kilitle", workspace.lock_all)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        action("settings", "Ayarlar", self._configure)
        self._status = QLabel()
        self._status.setObjectName("status")
        self.statusBar().addWidget(self._status)
        tree.connect_requested.connect(self._connect)
        tree.new_file_requested.connect(self._new_file)
        tree.open_file_requested.connect(self._open_file)
        tree.unlock_requested.connect(lambda key: self._file_action(key, self._unlock))
        tree.lock_requested.connect(lambda key: self._file_action(key, OpenFile.lock))
        tree.close_requested.connect(lambda key: self._file_action(key, workspace.close))
        tree.password_requested.connect(lambda key: self._file_action(key, self._password))
        tree.new_connection_requested.connect(self._edit)
        tree.edit_requested.connect(lambda file, key: self._edit(file, "", key))
        tree.duplicate_requested.connect(
            lambda file, key: self._change(file, lambda f: f.connections.duplicate(key))
        )
        tree.delete_requested.connect(self._delete)
        tree.move_requested.connect(
            lambda file, key, path: self._change(
                file, lambda f: f.groups.move_connection(key, path)
            )
        )
        tree.new_group_requested.connect(self._group)
        tree.rename_group_requested.connect(lambda file, path: self._group(file, path, True))
        tree.delete_group_requested.connect(
            lambda file, path: self._change(file, lambda f: f.groups.delete(path))
        )
        self._tabs.counts_changed.connect(self._refresh)
        self._tabs.save_requested.connect(self._save_quick)
        workspace.add_listener(self._rebuild)
        self._refresh()
        self._timer = QTimer(self)
        self._timer.setObjectName("auto_lock")
        self._timer.timeout.connect(self._idle)
        self._timer.start(30000)
        self._app = cast(QApplication, QApplication.instance())
        self._app.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress):
            self._workspace.touch()
        return False

    def _idle(self) -> None:
        with self._errors():
            self._workspace.check_idle()

    def _warn(self, text: str) -> None:
        QMessageBox.warning(QApplication.activeModalWidget() or self, "HostTabs", text)

    @contextmanager
    def _errors(self) -> Iterator[None]:
        try:
            yield
        except HostTabsError as error:
            self._warn(str(error))

    def _ask(self, text: str) -> bool:
        b = QMessageBox.StandardButton
        return QMessageBox.question(self, "HostTabs", text, b.Yes | b.No, b.No) == b.Yes

    def start(self) -> None:
        with self._errors():
            self._settings = self._repo.load()
        self._workspace.set_auto_lock_minutes(self._settings.auto_lock_minutes)

        try:
            paths = json.loads(str(self._ini.value("files", "[]")))
        except (ValueError, RecursionError):
            paths = []
        self._restoring = True
        try:
            if isinstance(paths, list):
                for path in paths:
                    if isinstance(path, str) and path:
                        self._workspace.open(Path(path))
                        self._folder = Path(path).parent
        finally:
            self._restoring = False
        self._rebuild()
        if len(self._workspace.files) == 1:
            file = self._workspace.files[0]
            self._unlock(file)
            self._tree.select_file(str(file.path))

    def _rebuild(self) -> None:
        files = self._workspace.files
        paths = [str(f.path) for f in files]
        if not self._restoring and paths != self._paths:
            self._paths = paths
            self._ini.setValue("files", json.dumps(paths))
            self._ini.sync()
        self._tree.set_files(
            [
                FileNode(str(f.path), f.name, f.groups.tree() if f.is_unlocked() else None)
                for f in files
            ]
        )
        self._refresh()

    def _refresh(self) -> None:
        files = self._workspace.files
        locked = sum(not f.is_unlocked() for f in files)
        self._lock.setEnabled(locked < len(files))
        suffix = f" ({locked} kilitli)" if locked else ""
        text = f"{len(files)} dosya{suffix} · {self._tabs.connected_count()} oturum bağlı"
        self._status.setText(
            text
            if files or self._tabs.connected_count()
            else "Başlamak için yeni bir dosya oluşturun veya bir dosya açın"
        )
        self._tree.set_connected(self._tabs.connected_ids())

    def _file(self, key: str) -> OpenFile:
        for file in self._workspace.files:
            if str(file.path) == key:
                return file
        raise StorageError("Dosya açık değil")

    def _file_action(self, key: str, fn: Callable[[OpenFile], object]) -> None:
        with self._errors():
            fn(self._file(key))

    def _unlock(self, file: OpenFile) -> bool:
        return file.is_unlocked() or _accepted(
            UnlockDialog(
                str(file.path), file.unlock, parent=QApplication.activeModalWidget() or self
            )
        )

    def _password(self, file: OpenFile) -> None:
        _accepted(ChangePasswordDialog(str(file.path), file.change_password, self))

    def _new_file(self) -> None:
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Yeni dosya",
            str(self._folder),
            "HostTabs (*.hosttabs)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            return
        path = Path(name if name.lower().endswith(".hosttabs") else name + ".hosttabs")
        self._folder = path.parent
        if path.exists():
            self._warn("Bu adda bir dosya zaten var")
            return

        def create(password: str) -> None:
            file = self._workspace.create(path, password)
            self._tree.select_file(str(file.path))

        _accepted(UnlockDialog(str(path), create, True, self))

    def _open_file(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, "Dosya aç", str(self._folder), "HostTabs (*.hosttabs *.termdeck)"
        )
        if not name:
            return
        self._folder = Path(name).parent
        before = self._workspace.files
        with self._errors():
            file = self._workspace.open(Path(name))
            if not self._unlock(file) and file not in before:
                self._workspace.close(file)
                return
            self._tree.select_file(str(file.path))

    def _new_item(self, group: bool) -> None:
        key = self._tree.selected_file()
        files = self._workspace.files
        if key is None:
            if len(files) != 1:
                self.statusBar().showMessage("Önce listeden bir dosya seçin", 5000)
                return
            key = str(files[0].path)
        with self._errors():
            if self._unlock(self._file(key)):
                if group:
                    self._group(key, self._tree.selected_group())
                else:
                    self._edit(key, self._tree.selected_group())

    def _connect_selected(self) -> None:
        selected = self._tree.selected_connection()
        if selected is None:
            self.statusBar().showMessage("Önce listeden bir bağlantı seçin", 5000)
        else:
            self._connect(*selected)

    def _connect(self, file: str, key: str) -> None:
        with self._errors():
            source = self._file(file)
            original = source.connections.get(key)

            def save(username: str, password: str) -> bool:
                with self._errors():
                    if source not in self._workspace.files or not self._unlock(source):
                        return False
                    service = source.connections
                    try:
                        current = service.get(key)
                    except KeyError:
                        return False
                    stored = service.secrets_for(key) or Secrets()
                    service.update(
                        replace(current, username=username),
                        replace(stored, password=password or None),
                    )
                    return True
                return False

            def resolve() -> tuple[HostKeyStore, Connection, Secrets | None]:
                nonlocal source
                source = self._workspace.open(Path(file))
                if not self._unlock(source):
                    raise VaultLocked("Dosya kilitli")
                try:
                    current = source.connections.get(key)
                except KeyError:
                    current = original
                return source.host_keys, current, source.connections.secrets_for(key)

            self._open_session(
                original,
                file,
                resolve,
                lambda host, port: source.host_keys.forget(host, port),
                save,
            )

    def _tab_changed(self, index: int) -> None:
        if index < 0:
            self._stack.setCurrentWidget(self._quick)

    def _quick_connect(self) -> None:
        if not self._tabs.count():
            self._quick.focus_address()
            return
        dialog = QuickConnectDialog(self._ports, self)
        if _accepted(dialog):
            self._connect_quick(dialog.result_connection())

    def _connect_quick(self, connection: Connection) -> None:
        self._open_session(
            connection,
            None,
            lambda: (self._quick_keys, connection, None),
            self._quick_keys.forget,
            None,
        )

    def _save_quick(self, tab: SessionTab) -> None:
        files = self._workspace.files
        if not files:
            self._warn("Önce bir dosya oluşturun veya açın")
            return
        path = str(files[0].path)
        if len(files) > 1:
            dialog = QInputDialog(self)
            dialog.setWindowTitle("Dosyaya kaydet")
            dialog.setLabelText("Dosya:")
            dialog.setComboBoxItems([str(file.path) for file in files])
            dialog.setComboBoxEditable(False)
            dialog.setTextValue(self._tree.selected_file() or path)
            dialog.resize(420, dialog.sizeHint().height())
            if not _accepted(dialog):
                return
            path = dialog.textValue()

        with self._errors():
            if not self._unlock(self._file(path)):
                return
            draft = replace(tab.connection, id=Connection.new_id(), login=LoginProfile())
            self._edit(path, "", draft=draft)

    def _open_session(
        self,
        original: Connection,
        file: str | None,
        resolve: Callable[[], tuple[HostKeyStore, Connection, Secrets | None]],
        forget: Callable[[str, int], None],
        save: Callable[[str, str], bool] | None,
    ) -> None:
        prompt = LoginPrompt(self, save)

        def session(data: _Data, state: _State) -> Session:
            keys, current, stored = resolve()
            current, credentials = prompt.complete(current, stored)
            tab.connection = current
            return self._make_session(keys, current, credentials, data, state)

        tab = SessionTab(
            original,
            session,
            lambda cols, rows: self._make_emulator(cols, rows, self._settings.scrollback_lines),
            self._settings,
            forget,
        )

        def retry() -> None:
            prompt.refused()
            tab.start()

        def state_changed(state: SessionState) -> None:
            if tab.is_connected():
                prompt.connected()

        tab.login_refused.connect(retry)
        tab.state_changed.connect(state_changed)
        self._stack.setCurrentWidget(self._tabs)
        self._tabs.open_tab(original, tab, file)
        tab.start()

    def _change(
        self,
        file: str,
        operation: Callable[[OpenFile], Connection | None],
        select: str | None = None,
    ) -> None:
        with self._errors():
            result = operation(self._file(file))
            if result is not None:
                select = result.id
        self._rebuild()
        if select is not None:
            self._tree.select_connection(file, select)

    def _edit(
        self, file: str, group: str, key: str | None = None, draft: Connection | None = None
    ) -> None:
        with self._errors():
            source = self._file(file)
            existing = source.connections.get(key) if key else None
            secrets = source.connections.secrets_for(key) if key else None
            dialog = ConnectionEditDialog(
                list(_paths(source.groups.tree())),
                self._ports,
                secrets or Secrets(),
                existing,
                group,
                self,
                draft=draft,
            )
            if not _accepted(dialog):
                return
            connection = dialog.result_connection()
            changes = dialog.result_secrets()
            while not self._unlock(source):
                if self._ask("Dosya kilitli. Yaptığınız değişiklikler silinsin mi?"):
                    return

            def save(f: OpenFile) -> None:
                if existing:
                    f.connections.update(connection, changes)
                else:
                    f.connections.add(connection, changes)

            self._change(file, save, connection.id)

    def _delete(self, file: str, key: str) -> None:
        with self._errors():
            name = self._file(file).connections.get(key).name
            if self._ask(f"{name} silinsin mi? Kayıtlı şifreleri de silinir."):
                self._change(file, lambda f: f.connections.delete(key))

    def _group(self, file: str, path: str, rename: bool = False) -> None:
        with self._errors():
            if not self._file(file).is_unlocked():
                raise VaultLocked("Dosya kilitli")
            self._prompt_group(file, path, rename)

    def _prompt_group(self, file: str, path: str, rename: bool) -> None:
        parent, _, name = path.rpartition("/") if rename else (path, "", "")
        title = "Grubu yeniden adlandır" if rename else "Yeni grup"
        dialog = QInputDialog(self)
        dialog.setWindowTitle(title)
        dialog.setLabelText("Grup adı:")
        dialog.setTextValue(name)
        dialog.resize(420, dialog.sizeHint().height())
        if not _accepted(dialog):
            return
        part = normalize_group(dialog.textValue())
        if not part:
            self._warn("Grup adı boş olamaz")
            return
        new = f"{parent}/{part}" if parent else part
        if rename:
            self._change(file, lambda f: f.groups.rename(path, new))
        else:
            self._change(file, lambda f: f.groups.create(new))

    def _configure(self) -> None:
        with self._errors():
            dialog = SettingsDialog(self._repo.load(), self)
            if _accepted(dialog):
                settings = dialog.result_settings()
                self._repo.save(settings)
                self._settings = settings
                self._workspace.set_auto_lock_minutes(settings.auto_lock_minutes)
                self._tabs.apply_settings(settings)

    def closeEvent(self, event: QCloseEvent) -> None:
        count = self._tabs.connected_count()
        if count and not self._ask(f"{count} oturum bağlı. Program kapatılsın mı?"):
            event.ignore()
            return
        self._ini.setValue("geometry", self.saveGeometry())
        self._ini.setValue("splitter", self._split.saveState())
        self._ini.sync()
        self._timer.stop()
        self._app.removeEventFilter(self)
        self._tabs.close_all()
        with self._errors():
            self._workspace.lock_all()
        event.accept()
