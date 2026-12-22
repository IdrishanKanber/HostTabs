from __future__ import annotations

import unicodedata
from collections.abc import Collection, Sequence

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
    move_requested = Signal(str, str)

    def __init__(self, parent: QObject) -> None:
        super().__init__(0, 2, parent)
        self.paths: dict[str, str] = {}

    def mimeTypes(self) -> list[str]:
        return [_MIME]

    def mimeData(self, indexes: Sequence[QModelIndex]) -> QMimeData:
        data = QMimeData()
        for index in indexes:
            connection_id = index.data(_ID)
            if connection_id is not None:
                data.setData(_MIME, connection_id.encode())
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
            connection_id = bytes(data.data(_MIME).data()).decode()
        except UnicodeDecodeError:
            return False
        group = parent.data(_GROUP) or ""
        if connection_id in self.paths and self.paths[connection_id] != group:
            QTimer.singleShot(0, self, lambda: self.move_requested.emit(connection_id, group))
        # Only the receiver may change the tree. Qt must not remove the source.
        return False


class ConnectionTree(QWidget):
    connect_requested = Signal(str)
    edit_requested = Signal(str)
    duplicate_requested = Signal(str)
    delete_requested = Signal(str)
    new_connection_requested = Signal(str)
    new_group_requested = Signal(str)
    rename_group_requested = Signal(str)
    delete_group_requested = Signal(str)
    move_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._root = GroupNode("", "", (), ())
        self._groups: dict[str, QStandardItem] = {}
        self._connections: dict[str, QStandardItem] = {}
        self._expanded: set[str] = set()
        self._connected: set[str] = set()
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
        path = index.data(_GROUP)
        if expanded:
            self._expanded.add(path)
        else:
            self._expanded.discard(path)

    def set_tree(self, root: GroupNode) -> None:
        self._root = root
        self._rebuild()

    def _rebuild(self) -> None:
        selected = self.selected_connection_id()
        path = self.selected_group()
        self._query = _fold(self._search.text().strip())
        self._rebuilding = True
        try:
            self._connections.clear()
            self._groups.clear()
            self._model.paths.clear()
            self._model.removeRows(0, self._model.rowCount())
            self._populate(self._model.invisibleRootItem(), self._root)
            item = (
                self._connections.get(selected) if selected is not None else self._groups.get(path)
            )
            self._view.setCurrentIndex(item.index() if item else QModelIndex())
            # Selecting a nested row can expand its ancestors.
            for group, node in self._groups.items():
                self._view.setExpanded(node.index(), bool(self._query) or group in self._expanded)
        finally:
            self._rebuilding = False

    def _populate(self, parent: QStandardItem, node: GroupNode) -> None:
        for child in node.children:
            group = QStandardItem(child.name)
            self._populate(group, child)
            if self._query and not group.rowCount():
                continue
            self._groups[child.path] = group
            self._append(parent, group, "", child.path, None)
        for c in node.connections:
            self._model.paths[c.id] = c.group
            if self._query and not any(
                self._query in _fold(v) for v in (c.name, c.host or "", c.group)
            ):
                continue
            item = QStandardItem(self._icons[c.id in self._connected], c.name)
            self._connections[c.id] = item
            self._append(parent, item, _LABELS[c.protocol], c.group, c.id)

    @staticmethod
    def _append(
        parent: QStandardItem, item: QStandardItem, label: str, path: str, connection_id: str | None
    ) -> None:
        row = [item, QStandardItem(label)]
        for cell in row:
            cell.setData(path, _GROUP)
            cell.setDragEnabled(connection_id is not None)
            cell.setDropEnabled(True)
            if connection_id is not None:
                cell.setData(connection_id, _ID)
        parent.appendRow(row)

    def selected_connection_id(self) -> str | None:
        value: str | None = self._view.currentIndex().data(_ID)
        return value

    def selected_group(self) -> str:
        path: str | None = self._view.currentIndex().data(_GROUP)
        return path or ""

    def select_connection(self, id: str) -> None:
        if id not in self._model.paths:
            return
        if id not in self._connections:
            self._search.clear()
        index = self._connections[id].index()
        parent = index.parent()
        while parent.isValid():
            self._view.expand(parent)
            parent = parent.parent()
        self._view.setCurrentIndex(index)
        self._view.scrollTo(index)

    def set_connected(self, ids: Collection[str]) -> None:
        connected = set(ids)
        for key in self._connected ^ connected:
            item = self._connections.get(key)
            if item is not None:
                item.setIcon(self._icons[key in connected])
        self._connected = connected

    def _request_connection(self, index: QModelIndex) -> None:
        connection_id = index.data(_ID)
        if connection_id is not None:
            self.connect_requested.emit(connection_id)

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

        def add(label: str, signal: SignalInstance, value: str) -> None:
            menu.addAction(label).triggered.connect(lambda: signal.emit(value))

        if key is not None:
            add("Bağlan", self.connect_requested, key)
            add("Düzenle", self.edit_requested, key)
            add("Çoğalt", self.duplicate_requested, key)
            add("Sil", self.delete_requested, key)
            menu.addSeparator()
            add("Bu gruba yeni bağlantı", self.new_connection_requested, path)
        elif index.isValid():
            add("Bu gruba yeni bağlantı", self.new_connection_requested, path)
            add("Yeni alt grup", self.new_group_requested, path)
            add("Grubu yeniden adlandır", self.rename_group_requested, path)
            add("Grubu sil", self.delete_group_requested, path)
        else:
            add("Yeni bağlantı", self.new_connection_requested, "")
            add("Yeni grup", self.new_group_requested, "")
        return menu

    def _show_menu(self, position: QPoint) -> None:
        menu = self.menu_at(position)
        try:
            menu.exec(self._view.viewport().mapToGlobal(position))
        finally:
            menu.deleteLater()
