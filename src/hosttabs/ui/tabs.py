from __future__ import annotations

from collections.abc import Iterator
from functools import partial

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QMessageBox, QTabWidget, QWidget

from hosttabs.domain.models import Connection, SessionState, Settings
from hosttabs.ui.session_tab import SessionTab


def _dot(color: str) -> QIcon:
    image = QPixmap(16, 16)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(3, 3, 10, 10)
    return QIcon(image)


class SessionTabs(QTabWidget):
    counts_changed = Signal()
    save_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._files: dict[SessionTab, str | None] = {}
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setUsesScrollButtons(True)
        waiting = _dot("#eab308")
        self._icons = {
            SessionState.CONNECTED: _dot("#209951"),
            SessionState.CLOSED: _dot("#888888"),
            SessionState.FAILED: _dot("#dc2626"),
            SessionState.CONNECTING: waiting,
            SessionState.AUTHENTICATING: waiting,
        }
        self.tabCloseRequested.connect(self.close_tab)
        self.currentChanged.connect(self._focus)

        bar = self.tabBar()
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(self._show_menu)

    def menu_at(self, position: QPoint) -> QMenu | None:
        tab = self.widget(self.tabBar().tabAt(position))
        if not isinstance(tab, SessionTab) or self._files[tab] is not None:
            return None
        menu = QMenu(self)
        action = menu.addAction("Dosyaya kaydet…")
        action.triggered.connect(lambda: self.save_requested.emit(tab))
        return menu

    def _show_menu(self, position: QPoint) -> None:
        menu = self.menu_at(position)
        if menu is not None:
            try:
                menu.exec(self.tabBar().mapToGlobal(position))
            finally:
                menu.deleteLater()

    def _focus(self, index: int) -> None:
        tab = self.widget(index)
        if tab is not None:
            tab.setFocus()

    def open_tab(self, connection: Connection, tab: SessionTab, file: str | None) -> None:
        self._files[tab] = file
        titles = {self.tabText(i) for i in range(self.count())}
        base = connection.name.replace("&", "&&")
        title = base
        number = 2
        while title in titles:
            title = f"{base} ({number})"
            number += 1
        self.addTab(tab, self._icons[tab.state], title)
        tab.state_changed.connect(partial(self._changed, tab))
        self.setCurrentWidget(tab)
        tab.setFocus()

    def _changed(self, tab: SessionTab, state: SessionState) -> None:
        index = self.indexOf(tab)
        if index >= 0:
            self.setTabIcon(index, self._icons[state])
            self.counts_changed.emit()

    def _tabs(self) -> Iterator[SessionTab]:
        for index in range(self.count()):
            tab = self.widget(index)
            if isinstance(tab, SessionTab):
                yield tab

    def connected_count(self) -> int:
        return sum(tab.is_connected() for tab in self._tabs())

    def connected_ids(self) -> set[tuple[str, str]]:
        return {
            (file, tab.connection.id)
            for tab in self._tabs()
            if tab.is_connected() and (file := self._files[tab]) is not None
        }

    def apply_settings(self, settings: Settings) -> None:
        for tab in self._tabs():
            tab.apply_settings(settings)

    def close_tab(self, index: int) -> None:
        tab = self.widget(index)
        if not isinstance(tab, SessionTab):
            return
        if tab.is_connected():
            button = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self,
                "Sekmeyi kapat",
                "Bağlantı açık. Sekme kapatılsın mı?",
                button.Yes | button.No,
                button.No,
            )
            if answer != button.Yes:
                return
        self._remove(tab)

    def _remove(self, tab: SessionTab) -> None:
        tab.close_session()
        self.removeTab(self.indexOf(tab))
        self._files.pop(tab, None)
        tab.deleteLater()
        self.counts_changed.emit()

    def close_all(self) -> None:
        for tab in list(self._tabs()):
            self._remove(tab)
