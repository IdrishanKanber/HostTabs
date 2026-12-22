from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import cast

from PySide6.QtCore import QByteArray, QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QWidget,
)

from termdeck.application.connection_service import ConnectionService
from termdeck.application.group_service import GroupService
from termdeck.application.ports import SettingsRepository, TerminalEmulator
from termdeck.application.session import Session
from termdeck.application.vault_service import VaultService
from termdeck.domain.errors import TermDeckError, VaultLocked
from termdeck.domain.groups import GroupNode, normalize_group
from termdeck.domain.models import Connection, Protocol, Secrets, SessionState, Settings
from termdeck.ui.connection_tree import ConnectionTree
from termdeck.ui.dialogs.connection_edit import ConnectionEditDialog
from termdeck.ui.dialogs.settings import SettingsDialog
from termdeck.ui.dialogs.unlock import UnlockDialog
from termdeck.ui.session_tab import SessionTab
from termdeck.ui.tabs import SessionTabs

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
        connections: ConnectionService,
        groups: GroupService,
        vault: VaultService,
        settings_repo: SettingsRepository,
        make_session: Callable[[Connection, Secrets | None, _Data, _State], Session],
        make_emulator: Callable[[int, int, int], TerminalEmulator],
        list_ports: Callable[[], list[str]],
        forget_host_key: Callable[[str, int], None],
        window_state: QSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._connections = connections
        self._groups = groups
        self._vault = vault
        self._repo = settings_repo
        self._settings = Settings()
        self._make_session = make_session
        self._make_emulator = make_emulator
        self._ports = list_ports
        self._forget = forget_host_key
        self._ini = window_state
        self.setWindowTitle("TermDeck")
        self.resize(1100, 700)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._split = QSplitter()
        self._tree = tree = ConnectionTree()
        self._tabs = SessionTabs()
        self._split.addWidget(tree)
        self._split.addWidget(self._tabs)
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

        action("new_connection", "+ Bağlantı", lambda: self._edit(tree.selected_group()))
        action("new_group", "+ Grup", lambda: self._group(tree.selected_group()))
        action("connect", "Bağlan", self._connect_selected)
        self._lock = action("lock", "Kilitle", self._toggle)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        action("settings", "Ayarlar", self._configure)
        self._status = QLabel()
        self._status.setObjectName("status")
        self.statusBar().addWidget(self._status)
        tree.connect_requested.connect(self._connect)
        tree.new_connection_requested.connect(self._edit)
        tree.edit_requested.connect(lambda key: self._edit("", key))
        tree.duplicate_requested.connect(self._duplicate)
        tree.delete_requested.connect(self._delete)
        tree.move_requested.connect(
            lambda key, path: self._change(lambda: groups.move_connection(key, path))
        )
        tree.new_group_requested.connect(self._group)
        tree.rename_group_requested.connect(lambda path: self._group(path, True))
        tree.delete_group_requested.connect(lambda path: self._change(lambda: groups.delete(path)))
        self._tabs.counts_changed.connect(self._refresh)
        vault.add_listener(lambda _: self._refresh())
        self._refresh()
        self._timer = QTimer(self)
        self._timer.setObjectName("auto_lock")
        self._timer.timeout.connect(self._idle)
        self._timer.start(30000)
        self._app = cast(QApplication, QApplication.instance())
        self._app.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress):
            self._vault.touch()
        return False

    def _idle(self) -> None:
        with self._errors():
            self._vault.check_idle()

    def _warn(self, text: str) -> None:
        QMessageBox.warning(QApplication.activeModalWidget() or self, "TermDeck", text)

    @contextmanager
    def _errors(self) -> Iterator[None]:
        try:
            yield
        except TermDeckError as error:
            self._warn(str(error))

    def _ask(self, text: str) -> bool:
        b = QMessageBox.StandardButton
        return QMessageBox.question(self, "TermDeck", text, b.Yes | b.No, b.No) == b.Yes

    def start(self) -> None:
        with self._errors():
            self._settings = self._repo.load()
        self._vault.set_auto_lock_minutes(self._settings.auto_lock_minutes)
        with self._errors():
            self._tree.set_tree(self._groups.tree())
        with self._errors():
            if self._vault.needs_setup():
                self._unlock()

    def _refresh(self) -> None:
        opened = self._vault.is_unlocked()
        self._lock.setText("Kilitle" if opened else "Kilidi aç")
        label = "açık" if opened else "kilitli"
        self._status.setText(f"Kasa: {label} · {self._tabs.connected_count()} oturum bağlı")
        self._tree.set_connected(self._tabs.connected_ids())

    def _unlock(self) -> bool:
        if self._vault.is_unlocked():
            return True
        if not _accepted(UnlockDialog(self._vault, QApplication.activeModalWidget() or self)):
            return False
        with self._errors():
            self._connections.flush_pending_deletes()
        return True

    def _toggle(self) -> None:
        with self._errors():
            if self._vault.is_unlocked():
                self._vault.lock()
            else:
                self._unlock()

    def _connect_selected(self) -> None:
        key = self._tree.selected_connection_id()
        if key is None:
            self.statusBar().showMessage("Önce listeden bir bağlantı seçin", 5000)
        else:
            self._connect(key)

    def _connect(self, key: str) -> None:
        with self._errors():
            original = self._connections.get(key)

            def session(data: _Data, state: _State) -> Session:
                try:
                    current = self._connections.get(key)
                except KeyError:
                    current = original
                if (
                    current.protocol is Protocol.SSH or current.login.auto_login
                ) and not self._vault.needs_setup():
                    self._unlock()
                secrets = self._connections.secrets_for(key) if self._vault.is_unlocked() else None
                return self._make_session(current, secrets, data, state)

            tab = SessionTab(
                original,
                session,
                lambda cols, rows: self._make_emulator(cols, rows, self._settings.scrollback_lines),
                self._settings,
                self._forget,
            )
            self._tabs.open_tab(original, tab)
            tab.start()

    def _change(
        self, operation: Callable[[], Connection | None], select: str | None = None
    ) -> None:
        # The library can be committed even if the vault write fails.
        with self._errors():
            result = operation()
            if result is not None:
                select = result.id
        with self._errors():
            self._tree.set_tree(self._groups.tree())
            if select is not None:
                self._tree.select_connection(select)

    def _edit(self, group: str, key: str | None = None) -> None:
        def credentials(unlock: bool = False) -> Secrets | None:
            with self._errors():
                if unlock:
                    self._unlock()
                if self._vault.is_unlocked():
                    return (self._connections.secrets_for(key) if key else None) or Secrets()
            return None

        with self._errors():
            existing = self._connections.get(key) if key else None
            dialog = ConnectionEditDialog(
                list(_paths(self._groups.tree())),
                self._ports,
                credentials(),
                lambda: credentials(True),
                existing,
                group,
                self,
            )
            if not _accepted(dialog):
                return
            connection = dialog.result_connection()
            secrets = dialog.result_secrets()
            save = self._connections.update if existing else self._connections.add

            def commit() -> None:
                try:
                    save(connection, secrets)
                except VaultLocked:
                    if self._unlock():
                        save(connection, secrets)
                    else:
                        save(connection, None)
                        self._warn("Kasa kilitli olduğu için şifreler kaydedilmedi")

            self._change(commit, connection.id)

    def _duplicate(self, key: str) -> None:
        with self._errors():
            if not self._vault.needs_setup():
                self._unlock()
            self._change(lambda: self._connections.duplicate(key))

    def _delete(self, key: str) -> None:
        with self._errors():
            name = self._connections.get(key).name
            if self._ask(f"{name} silinsin mi? Kayıtlı şifreleri de silinir."):
                self._change(lambda: self._connections.delete(key))

    def _group(self, path: str, rename: bool = False) -> None:
        parent, _, name = path.rpartition("/") if rename else (path, "", "")
        title = "Grubu yeniden adlandır" if rename else "Yeni grup"
        text, ok = QInputDialog.getText(self, title, "Grup adı:", text=name)
        if not ok:
            return
        part = normalize_group(text)
        if not part:
            self._warn("Grup adı boş olamaz")
            return
        new = f"{parent}/{part}" if parent else part
        if rename:
            self._change(lambda: self._groups.rename(path, new))
        else:
            self._change(lambda: self._groups.create(new))

    def _configure(self) -> None:
        with self._errors():
            dialog = SettingsDialog(self._repo.load(), self._vault.change_master_password, self)
            if _accepted(dialog):
                settings = dialog.result_settings()
                self._repo.save(settings)
                self._settings = settings
                self._vault.set_auto_lock_minutes(settings.auto_lock_minutes)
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
            self._vault.lock()
        event.accept()
