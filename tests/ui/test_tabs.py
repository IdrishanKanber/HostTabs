from __future__ import annotations

from collections.abc import Callable

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QTabBar
from pytestqt.qtbot import QtBot

from hosttabs.domain.models import Connection, Protocol, SessionState, Settings
from hosttabs.ui.session_tab import SessionTab
from hosttabs.ui.tabs import SessionTabs
from hosttabs.ui.terminal_widget import TerminalWidget
from tests.fakes import FakeEmulator

S = SessionState
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
SW1 = Connection("1", "SW1", Protocol.SSH, host="sw1")
SW2 = Connection("2", "SW2", Protocol.SSH, host="sw2")


class FakeSession:
    last_error = None

    def __init__(self) -> None:
        self.closed = 0
        self.on_state: Callable[[SessionState, str | None], None] = lambda state, message: None

    def start(self, cols: int, rows: int) -> None: ...
    def write(self, data: bytes) -> None: ...
    def resize(self, cols: int, rows: int) -> None: ...

    def close(self) -> None:
        self.closed += 1


class Bench:
    def __init__(self, qtbot: QtBot) -> None:
        self.qtbot = qtbot
        self.tabs = SessionTabs()
        qtbot.addWidget(self.tabs)
        self.tabs.resize(700, 400)
        with qtbot.waitExposed(self.tabs):
            self.tabs.show()
        self.changes = 0
        self.tabs.counts_changed.connect(self._changed)

    def _changed(self) -> None:
        self.changes += 1

    def open(
        self,
        connection: Connection,
        state: SessionState | None = None,
        file: str | None = "a.hosttabs",
    ) -> tuple[SessionTab, FakeSession]:
        session = FakeSession()

        def make_session(
            on_data: object, on_state: Callable[[SessionState, str | None], None]
        ) -> FakeSession:
            session.on_state = on_state
            return session

        tab = SessionTab(
            connection,
            make_session,  # type: ignore[arg-type]
            FakeEmulator,
            Settings(),
            lambda host, port: None,
        )
        self.tabs.open_tab(connection, tab, file)
        tab.start()
        if state is not None:
            session.on_state(state, None)
            self.qtbot.waitUntil(lambda: tab.state is state)
        return tab, session

    @property
    def titles(self) -> list[str]:
        return [self.tabs.tabText(i) for i in range(self.tabs.count())]

    def point(self, tab: SessionTab) -> QPoint:
        return self.tabs.tabBar().tabRect(self.tabs.indexOf(tab)).center()

    def icon(self, tab: SessionTab) -> object:
        icon = self.tabs.tabIcon(self.tabs.indexOf(tab))
        assert not icon.isNull()
        return icon.pixmap(16, 16).toImage()


@pytest.fixture
def bench(qtbot: QtBot) -> Bench:
    return Bench(qtbot)


class Question:
    def __init__(self, answer: QMessageBox.StandardButton) -> None:
        self.answer = answer
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object) -> QMessageBox.StandardButton:
        self.calls.append(args)
        return self.answer


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch) -> Question:
    question = Question(QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "question", question)
    return question


def test_open_tab(bench: Bench) -> None:
    first, _ = bench.open(SW1)
    second, _ = bench.open(SW2)
    assert bench.titles == ["SW1", "SW2"]
    assert bench.tabs.currentWidget() is second
    assert bench.tabs.focusWidget() is second.findChild(TerminalWidget)
    assert bench.tabs.tabsClosable()
    assert bench.tabs.isMovable()
    bench.tabs.setCurrentWidget(first)
    assert bench.tabs.focusWidget() is first.findChild(TerminalWidget)


def test_titles_of_the_same_connection(bench: Bench) -> None:
    for _ in range(3):
        bench.open(SW1)
    assert bench.titles == ["SW1", "SW1 (2)", "SW1 (3)"]
    bench.tabs.close_tab(1)
    bench.open(SW1)
    assert bench.titles == ["SW1", "SW1 (3)", "SW1 (2)"]


def test_ampersand_in_the_name(bench: Bench) -> None:
    # A single & would be hidden and become a keyboard shortcut.
    bench.open(Connection("9", "R&D", Protocol.SSH, host="x"))
    assert bench.titles == ["R&&D"]


def test_icon_shows_the_state(bench: Bench) -> None:
    connecting = bench.icon(bench.open(SW1)[0])
    images = [bench.icon(bench.open(SW1, s)[0]) for s in (S.CONNECTED, S.CLOSED, S.FAILED)]
    images.append(connecting)
    for i, image in enumerate(images):
        assert all(image != other for other in images[i + 1 :])
    assert bench.icon(bench.open(SW1, S.AUTHENTICATING)[0]) == connecting


def test_icon_stays_with_a_moved_tab(bench: Bench) -> None:
    first, session = bench.open(SW1)
    second, _ = bench.open(SW2)
    before = bench.icon(second)
    bench.tabs.tabBar().moveTab(0, 1)
    session.on_state(S.CONNECTED, None)
    bench.qtbot.waitUntil(first.is_connected)
    assert bench.icon(second) == before
    assert bench.icon(first) != before


def test_counts(bench: Bench) -> None:
    assert bench.tabs.connected_count() == 0
    bench.open(SW1, S.CONNECTED)
    bench.open(SW1, S.CONNECTED)
    bench.open(SW2, S.FAILED)
    assert bench.tabs.connected_count() == 2
    assert bench.tabs.connected_ids() == {("a.hosttabs", "1")}
    bench.changes = 0
    _, session = bench.open(SW2, S.CONNECTED)
    assert bench.changes >= 1
    assert bench.tabs.connected_ids() == {("a.hosttabs", "1"), ("a.hosttabs", "2")}
    session.on_state(S.CLOSED, None)
    bench.qtbot.waitUntil(lambda: bench.tabs.connected_count() == 2)


def test_tab_without_a_file(bench: Bench) -> None:
    tab, _ = bench.open(SW1, S.CONNECTED, None)
    bench.open(SW2, S.CONNECTED)
    assert bench.tabs.connected_count() == 2
    assert bench.tabs.connected_ids() == {("a.hosttabs", "2")}  # nothing to mark in the list
    tab.close_session()
    bench.tabs.close_all()
    assert bench.tabs.connected_ids() == set()


# --- menu ---


def test_menu_of_a_tab_without_a_file(bench: Bench) -> None:
    requested: list[object] = []
    bench.tabs.save_requested.connect(requested.append)
    tab, _ = bench.open(SW1, None, None)
    bench.open(SW2)  # the current tab, but not the one under the mouse
    menu = bench.tabs.menu_at(bench.point(tab))
    assert menu is not None
    [action] = menu.actions()
    assert action.text() == "Dosyaya kaydet…"
    bench.tabs.tabBar().moveTab(0, 1)  # the menu belongs to the tab, not to its place
    action.trigger()
    assert requested == [tab]


def test_no_menu_for_other_places(bench: Bench) -> None:
    bench.open(SW1, None, None)
    tab, _ = bench.open(SW2)
    assert bench.tabs.menu_at(bench.point(tab)) is None  # already in a file
    assert bench.tabs.menu_at(QPoint(-5, -5)) is None


def test_right_click_opens_the_menu(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    positions: list[QPoint] = []
    shown: list[object] = []

    class Menu:
        def exec(self, *args: object) -> None:
            shown.append(args)

        popup = exec

        def setAttribute(self, *args: object) -> None: ...  # noqa: N802
        def deleteLater(self) -> None: ...  # noqa: N802

    def menu_at(position: QPoint) -> Menu | None:
        positions.append(position)
        return Menu() if len(positions) == 1 else None

    tab, _ = bench.open(SW1, None, None)
    monkeypatch.setattr(bench.tabs, "menu_at", menu_at)
    bar, position = bench.tabs.tabBar(), bench.point(tab)
    for _ in range(2):  # the second time there is no menu
        event = QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, position, bar.mapToGlobal(position)
        )
        QApplication.sendEvent(bar, event)
    assert positions == [position, position]
    assert len(shown) == 1


def test_close_connected_tab_asks(bench: Bench, ask: Question) -> None:
    _, session = bench.open(SW1, S.CONNECTED)
    ask.answer = QMessageBox.StandardButton.No
    bench.tabs.tabCloseRequested.emit(0)
    [(parent, title, text, *rest)] = ask.calls
    assert parent is bench.tabs
    assert title == "Sekmeyi kapat"
    assert text == "Bağlantı açık. Sekme kapatılsın mı?"
    assert rest[-1] == QMessageBox.StandardButton.No
    assert bench.tabs.count() == 1
    assert session.closed == 0
    ask.answer = QMessageBox.StandardButton.Yes
    bench.changes = 0
    bench.tabs.tabCloseRequested.emit(0)
    assert bench.tabs.count() == 0
    assert session.closed == 1
    assert bench.tabs.connected_count() == 0
    assert bench.changes >= 1


@pytest.mark.parametrize("state", [None, S.CLOSED, S.FAILED])
def test_close_other_tab_does_not_ask(
    bench: Bench, ask: Question, state: SessionState | None
) -> None:
    _, session = bench.open(SW1, state)
    bench.tabs.close_tab(0)
    assert ask.calls == []
    assert bench.tabs.count() == 0
    assert session.closed == 1  # also stops an attempt to connect


def test_closed_tab_is_deleted(bench: Bench) -> None:
    tab, _ = bench.open(SW1)
    deleted: list[bool] = []
    tab.destroyed.connect(lambda: deleted.append(True))
    bench.tabs.close_tab(0)
    bench.qtbot.waitUntil(lambda: deleted == [True])


def test_close_all(bench: Bench, ask: Question) -> None:
    sessions = [bench.open(c, S.CONNECTED)[1] for c in (SW1, SW2, SW1)]
    bench.tabs.close_all()  # the main window has already asked
    assert ask.calls == []
    assert bench.tabs.count() == 0
    assert [s.closed for s in sessions] == [1, 1, 1]


def test_ctrl_tab(bench: Bench) -> None:
    tabs = [bench.open(c)[0] for c in (SW1, SW2, SW1)]
    bench.tabs.setCurrentIndex(0)

    def press(key: Qt.Key, modifiers: Qt.KeyboardModifier) -> int:
        terminal = bench.tabs.currentWidget().findChild(TerminalWidget)
        assert terminal is not None
        bench.qtbot.keyClick(terminal, key, modifiers)
        assert bench.tabs.focusWidget() is bench.tabs.currentWidget().findChild(TerminalWidget)
        return tabs.index(bench.tabs.currentWidget())  # type: ignore[arg-type]

    assert [press(Qt.Key.Key_Tab, CTRL) for _ in range(3)] == [1, 2, 0]
    assert [press(Qt.Key.Key_Backtab, CTRL | SHIFT) for _ in range(3)] == [2, 1, 0]


def test_apply_settings(bench: Bench) -> None:
    tabs = [bench.open(c)[0] for c in (SW1, SW2)]
    widgets = [tab.findChild(TerminalWidget) for tab in tabs]
    before = [w.cell_rect(0, 0).width() for w in widgets if w]
    bench.tabs.apply_settings(Settings(font_size=30))
    after = [w.cell_rect(0, 0).width() for w in widgets if w]
    assert all(new > old for old, new in zip(before, after, strict=True))


def test_tab_bar_is_usable_with_many_tabs(bench: Bench) -> None:
    for _ in range(15):
        bench.open(SW1)
    assert bench.tabs.tabBar().findChildren(QTabBar) == []
    assert bench.tabs.minimumSizeHint().width() < 700
