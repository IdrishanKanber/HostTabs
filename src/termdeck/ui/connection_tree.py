from __future__ import annotations

import json
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    Qt,
    QTimer,
    Signal,
    SignalInstance,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QKeyEvent,
    QPainter,
    QPixmap,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import QHeaderView, QLineEdit, QMenu, QTreeView, QVBoxLayout, QWidget

from termdeck.domain.groups import GroupNode
from termdeck.domain.models import Protocol

_ID = Qt.ItemDataRole.UserRole + 1
_GROUP = _ID + 1
_MIME = "application/x-termdeck-connection-id"

_FILE = _GROUP + 1
_LOCKED = _FILE + 1


@dataclass(frozen=True, slots=True)
class FileNode:
    key: str
    name: str
    root: GroupNode | None


_LABELS = {Protocol.SSH: "SSH", Protocol.TELNET: "TEL", Protocol.SERIAL: "SER"}


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).replace("İ", "i").replace("ı", "i").casefold()


def _mark(connected: bool) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor("#209951" if connected else "#888888")
        painter.setPen(color)
        if connected:
            painter.setBrush(color)
        painter.drawEllipse(3, 3, 10, 10)
    return QIcon(pixmap)


class _TreeModel(QStandardItemModel):
    move_requested = Signal(str, str, str)

    def __init__(self, parent: QObject) -> None:
        super().__init__(0, 2, parent)
        self.paths: dict[tuple[str, str], str] = {}

    def mimeTypes(self) -> list[str]:
        return [_MIME]

    def mimeData(self, indexes: Sequence[QModelIndex]) -> QMimeData:
        data = QMimeData()
        for index in indexes:
            connection_id = index.data(_ID)
            if connection_id is not None:
                data.setData(_MIME, json.dumps([index.data(_FILE), connection_id]).encode())
                break
        return data

    def dropMimeData(
        self,
        data: QMimeData,
        action: Qt.DropAction,
        row: int,
        column: int,
        parent: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        if action != Qt.DropAction.MoveAction or not data.hasFormat(_MIME):
            return False
        try:
            pair = json.loads(bytes(data.data(_MIME).data()))
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(isinstance(x, str) for x in pair)
            ):
                return False
            file, connection_id = pair
        except (ValueError, RecursionError):
            return False
        group = parent.data(_GROUP) or ""
        source = (file, connection_id)
        if file == parent.data(_FILE) and source in self.paths and self.paths[source] != group:
            QTimer.singleShot(0, self, lambda: self.move_requested.emit(file, connection_id, group))
        # Only the receiver may change the tree. Qt must not remove the source.
        return False


class ConnectionTree(QWidget):
    connect_requested = Signal(str, str)
    edit_requested = Signal(str, str)
    duplicate_requested = Signal(str, str)
    delete_requested = Signal(str, str)
    new_connection_requested = Signal(str, str)
    new_group_requested = Signal(str, str)
    rename_group_requested = Signal(str, str)
    delete_group_requested = Signal(str, str)
    move_requested = Signal(str, str, str)
    unlock_requested = Signal(str)
    lock_requested = Signal(str)
    password_requested = Signal(str)
    close_requested = Signal(str)
    new_file_requested = Signal()
    open_file_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._files: tuple[FileNode, ...] = ()
        self._roots: dict[str, QStandardItem] = {}
        self._collapsed: set[str] = set()
        self._groups: dict[tuple[str, str], QStandardItem] = {}
        self._connections: dict[tuple[str, str], QStandardItem] = {}
        self._expanded: set[tuple[str, str]] = set()
        self._connected: set[tuple[str, str]] = set()
        self._icons = (_mark(False), _mark(True))
        self._rebuilding = False
        self._query = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._search = QLineEdit()
        self._search.setObjectName("search")
        self._search.setPlaceholderText("Ara…")
        self._search.setClearButtonEnabled(True)
        layout.addWidget(self._search)
        self._view = QTreeView()
        self._view.setObjectName("tree")
        layout.addWidget(self._view)
        self._model = _TreeModel(self)
        self._model.move_requested.connect(self.move_requested)
        self._view.setModel(self._model)
        self._view.setHeaderHidden(True)
        header = self._view.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._view.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self._view.setDragDropMode(QTreeView.DragDropMode.InternalMove)
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._view.customContextMenuRequested.connect(self._show_menu)
        self._view.doubleClicked.connect(self._request_connection)
        self._view.installEventFilter(self)
        self._view.expanded.connect(lambda index: self._remember(index, True))
        self._view.collapsed.connect(lambda index: self._remember(index, False))
        self._search.textChanged.connect(self._rebuild)

    def _remember(self, index: QModelIndex, expanded: bool) -> None:
        if self._rebuilding or self._query or index.data(_ID) is not None:
            return
        file = index.data(_FILE)
        path = index.data(_GROUP)
        if not path:
            if not index.data(_LOCKED):
                (self._collapsed.discard if expanded else self._collapsed.add)(file)
        else:
            (self._expanded.add if expanded else self._expanded.discard)((file, path))

    def set_files(self, files: Sequence[FileNode]) -> None:
        self._files = tuple(files)
        self._rebuild()

    def _rebuild(self) -> None:
        selected = self.selected_connection()
        file = self.selected_file()
        self._roots.clear()
        path = self.selected_group()
        self._query = _fold(self._search.text().strip())
        self._rebuilding = True
        try:
            self._connections.clear()
            self._groups.clear()
            self._model.paths.clear()
            self._model.removeRows(0, self._model.rowCount())
            for entry in self._files:
                root = QStandardItem(entry.name)
                locked = entry.root is None
                if entry.root is not None:
                    self._populate(entry.key, root, entry.root)
                    if self._query and not root.rowCount():
                        continue
                self._roots[entry.key] = root
                self._append(
                    entry.key,
                    self._model.invisibleRootItem(),
                    root,
                    "kilitli" if locked else "",
                    "",
                    None,
                    locked,
                )
            item = None
            if file is not None:
                item = (
                    self._connections.get(selected) if selected else self._groups.get((file, path))
                )
                if item is None:
                    item = self._roots.get(file)
            self._view.setCurrentIndex(item.index() if item else QModelIndex())
            # Selecting a nested row can expand its ancestors.
            for group, node in self._groups.items():
                self._view.setExpanded(node.index(), bool(self._query) or group in self._expanded)
            for key, root in self._roots.items():
                self._view.setExpanded(
                    root.index(),
                    not root.data(_LOCKED) and (bool(self._query) or key not in self._collapsed),
                )
        finally:
            self._rebuilding = False

    def _populate(self, file: str, parent: QStandardItem, node: GroupNode) -> None:
        for child in node.children:
            group = QStandardItem(child.name)
            self._populate(file, group, child)
            if self._query and not group.rowCount():
                continue
            self._groups[file, child.path] = group
            self._append(file, parent, group, "", child.path, None)
        for c in node.connections:
            self._model.paths[file, c.id] = c.group
            if self._query and not any(
                self._query in _fold(v) for v in (c.name, c.host or "", c.group)
            ):
                continue
            item = QStandardItem(self._icons[(file, c.id) in self._connected], c.name)
            self._connections[file, c.id] = item
            self._append(file, parent, item, _LABELS[c.protocol], c.group, c.id)

    @staticmethod
    def _append(
        file: str,
        parent: QStandardItem,
        item: QStandardItem,
        label: str,
        path: str,
        connection_id: str | None,
        locked: bool = False,
    ) -> None:
        row = [item, QStandardItem(label)]
        for cell in row:
            cell.setData(file, _FILE)
            cell.setData(locked, _LOCKED)
            if not path and connection_id is None:
                cell.setToolTip(file)
            cell.setData(path, _GROUP)
            cell.setDragEnabled(connection_id is not None)
            cell.setDropEnabled(True)
            if connection_id is not None:
                cell.setData(connection_id, _ID)
        parent.appendRow(row)

    def selected_file(self) -> str | None:
        file: str | None = self._view.currentIndex().data(_FILE)
        return file

    def selected_connection(self) -> tuple[str, str] | None:
        index = self._view.currentIndex()
        return (index.data(_FILE), index.data(_ID)) if index.data(_ID) is not None else None

    def select_file(self, file: str) -> None:
        if file not in self._roots and any(f.key == file for f in self._files):
            self._search.clear()
        if file in self._roots:
            self._view.setCurrentIndex(self._roots[file].index())

    def selected_group(self) -> str:
        path: str | None = self._view.currentIndex().data(_GROUP)
        return path or ""

    def select_connection(self, file: str, id: str) -> None:
        key = (file, id)
        if key not in self._model.paths:
            return
        if key not in self._connections:
            self._search.clear()
        index = self._connections[key].index()
        parent = index.parent()
        while parent.isValid():
            self._view.expand(parent)
            parent = parent.parent()
        self._view.setCurrentIndex(index)
        self._view.scrollTo(index)

    def set_connected(self, ids: Collection[tuple[str, str]]) -> None:
        connected = set(ids)
        for key in self._connected ^ connected:
            item = self._connections.get(key)
            if item is not None:
                item.setIcon(self._icons[key in connected])
        self._connected = connected

    def _request_connection(self, index: QModelIndex) -> None:
        connection_id = index.data(_ID)
        if connection_id is not None:
            self.connect_requested.emit(index.data(_FILE), connection_id)
        elif index.data(_LOCKED):
            self.unlock_requested.emit(index.data(_FILE))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            watched is self._view
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self._request_connection(self._view.currentIndex())
            return True
        return super().eventFilter(watched, event)

    def menu_at(self, position: QPoint) -> QMenu:
        menu = QMenu(self)
        index = self._view.indexAt(position)
        key = index.data(_ID)
        path = index.data(_GROUP) or ""
        file = index.data(_FILE)

        def add(label: str, signal: SignalInstance, *args: str) -> None:
            menu.addAction(label).triggered.connect(lambda: signal.emit(*args))

        if key is not None:
            add("Bağlan", self.connect_requested, file, key)
            add("Düzenle", self.edit_requested, file, key)
            add("Çoğalt", self.duplicate_requested, file, key)
            add("Sil", self.delete_requested, file, key)
            menu.addSeparator()
            add("Bu gruba yeni bağlantı", self.new_connection_requested, file, path)
        elif path:
            add("Bu gruba yeni bağlantı", self.new_connection_requested, file, path)
            add("Yeni alt grup", self.new_group_requested, file, path)
            add("Grubu yeniden adlandır", self.rename_group_requested, file, path)
            add("Grubu sil", self.delete_group_requested, file, path)
        elif file is not None:
            if index.data(_LOCKED):
                add("Kilidi aç", self.unlock_requested, file)
            else:
                add("Yeni bağlantı", self.new_connection_requested, file, "")
                add("Yeni grup", self.new_group_requested, file, "")
                add("Kilitle", self.lock_requested, file)
                add("Parolayı değiştir", self.password_requested, file)
            add("Dosyayı kapat", self.close_requested, file)
        else:
            add("Yeni dosya", self.new_file_requested)
            add("Dosya aç", self.open_file_requested)

        return menu

    def _show_menu(self, position: QPoint) -> None:
        menu = self.menu_at(position)
        try:
            menu.exec(self._view.viewport().mapToGlobal(position))
        finally:
            menu.deleteLater()
