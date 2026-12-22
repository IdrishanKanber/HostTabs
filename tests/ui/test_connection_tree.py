from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from PySide6.QtCore import QModelIndex, QPoint, Qt
from PySide6.QtGui import QAction, QContextMenuEvent, QIcon
from PySide6.QtWidgets import QApplication, QLineEdit, QTreeView
from pytestqt.qtbot import QtBot

from termdeck.domain.groups import build_tree
from termdeck.domain.models import Connection, Library, Protocol, SerialSettings
from termdeck.ui.connection_tree import ConnectionTree

LEFT = Qt.MouseButton.LeftButton
IST = "Müşteri A/İstanbul"
SW1 = Connection("1", "DC1-SW01", Protocol.SSH, IST, host="10.0.0.1")
SW2 = Connection("2", "DC1-SW02", Protocol.TELNET, IST, host="core.example")
ISP = Connection("3", "Isparta", Protocol.SSH, "Müşteri B", host="10.9.9.9")
CONSOLE = Connection("4", "Konsol", Protocol.SERIAL, serial=SerialSettings("COM3"))
CONNECTIONS = (SW1, SW2, ISP, CONSOLE)
EMPTY = "Boş grup"
ALL = [
    EMPTY,
    "Müşteri A",
    "  İstanbul",
    "    DC1-SW01 SSH",
    "    DC1-SW02 TEL",
    "Müşteri B",
    "  Isparta SSH",
    "Konsol SER",
]
SIGNALS = (
    "connect_requested",
    "edit_requested",
    "duplicate_requested",
    "delete_requested",
    "new_connection_requested",
    "new_group_requested",
    "rename_group_requested",
    "delete_group_requested",
    "move_requested",
)


@pytest.fixture
def tree(qtbot: QtBot) -> ConnectionTree:
    widget = ConnectionTree()
    qtbot.addWidget(widget)
    widget.resize(320, 500)
    show(widget, CONNECTIONS)
    with qtbot.waitExposed(widget):
        widget.show()
    return widget


@pytest.fixture
def emitted(tree: ConnectionTree) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    def record(name: str) -> Callable[..., None]:
        return lambda *args: calls.append((name, *args))

    for name in SIGNALS:
        getattr(tree, name).connect(record(name))
    return calls


def show(tree: ConnectionTree, connections: tuple[Connection, ...]) -> None:
    tree.set_tree(build_tree(Library(connections, (EMPTY,))))


def view(tree: ConnectionTree) -> QTreeView:
    found = tree.findChild(QTreeView, "tree")
    assert found is not None
    return found


def search(tree: ConnectionTree) -> QLineEdit:
    found = tree.findChild(QLineEdit, "search")
    assert found is not None
    return found


def indexes(tree: ConnectionTree) -> list[tuple[int, QModelIndex]]:
    """All rows from top to bottom with their depth, whether expanded or not."""
    v = view(tree)
    model = v.model()
    found: list[tuple[int, QModelIndex]] = []

    def visit(parent: QModelIndex, depth: int) -> None:
        for row in range(model.rowCount(parent)):
            if not v.isRowHidden(row, parent):
                index = model.index(row, 0, parent)
                found.append((depth, index))
                visit(index, depth + 1)

    visit(QModelIndex(), 0)
    return found


def rows(tree: ConnectionTree) -> list[str]:
    return [
        ("  " * depth + f"{index.data()} {index.siblingAtColumn(1).data() or ''}").rstrip()
        for depth, index in indexes(tree)
    ]


def item(tree: ConnectionTree, name: str) -> QModelIndex:
    [index] = [index for _, index in indexes(tree) if index.data() == name]
    return index


def expanded(tree: ConnectionTree) -> set[str]:
    return {index.data() for _, index in indexes(tree) if view(tree).isExpanded(index)}


def point(tree: ConnectionTree, name: str, column: int = 0) -> QPoint:
    """The middle of a row; opens its groups."""
    index = item(tree, name)
    parent = index.parent()
    while parent.isValid():
        view(tree).expand(parent)
        parent = parent.parent()
    rect = view(tree).visualRect(index.siblingAtColumn(column))
    assert not rect.isEmpty(), name
    return rect.center()


def select(tree: ConnectionTree, name: str) -> None:
    view(tree).setCurrentIndex(item(tree, name))


# --- content ---


def test_rows(tree: ConnectionTree) -> None:
    assert rows(tree) == ALL
    assert expanded(tree) == set()
    assert view(tree).isHeaderHidden()
    assert search(tree).placeholderText() == "Ara…"


def test_protocol_is_visible_in_a_narrow_window(tree: ConnectionTree) -> None:
    long = replace(CONSOLE, name="A very long connection name " * 10)
    show(tree, (long,))
    tree.resize(200, 300)
    rect = view(tree).visualRect(item(tree, long.name).siblingAtColumn(1))
    assert rect.width() > 0
    assert view(tree).viewport().rect().contains(rect)


def test_names_cannot_be_edited_in_place(tree: ConnectionTree) -> None:
    assert view(tree).editTriggers() == QTreeView.EditTrigger.NoEditTriggers


def test_set_tree_keeps_expanded_groups_and_selection(tree: ConnectionTree) -> None:
    view(tree).expand(item(tree, "Müşteri A"))
    view(tree).expand(item(tree, "İstanbul"))
    select(tree, "DC1-SW02")
    show(tree, (*CONNECTIONS, replace(SW1, id="9", name="AAA")))
    assert "    AAA SSH" in rows(tree)
    assert expanded(tree) == {"Müşteri A", "İstanbul"}
    assert tree.selected_connection_id() == "2"
    view(tree).collapse(item(tree, "İstanbul"))
    show(tree, CONNECTIONS)
    assert expanded(tree) == {"Müşteri A"}


def test_removed_selection(tree: ConnectionTree) -> None:
    select(tree, "Konsol")
    show(tree, (SW1, SW2, ISP))
    assert tree.selected_connection_id() is None
    assert tree.selected_group() == ""


# --- selection ---


@pytest.mark.parametrize(
    ("name", "connection", "group"),
    [
        ("DC1-SW01", "1", IST),
        ("Konsol", "4", ""),
        ("İstanbul", None, IST),
        ("Müşteri A", None, "Müşteri A"),
        (EMPTY, None, EMPTY),
    ],
)
def test_selected(tree: ConnectionTree, name: str, connection: str | None, group: str) -> None:
    select(tree, name)
    assert tree.selected_connection_id() == connection
    assert tree.selected_group() == group


def test_nothing_selected_at_first(tree: ConnectionTree) -> None:
    assert tree.selected_connection_id() is None
    assert tree.selected_group() == ""


def test_select_connection(tree: ConnectionTree) -> None:
    search(tree).setText("konsol")
    tree.select_connection("2")  # for example just created
    assert search(tree).text() == ""
    assert tree.selected_connection_id() == "2"
    assert expanded(tree) == {"Müşteri A", "İstanbul"}
    tree.select_connection("unknown")
    assert tree.selected_connection_id() == "2"


# --- search ---


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("dc1", {"DC1-SW01", "DC1-SW02"}),
        ("  sw01 ", {"DC1-SW01"}),
        ("CORE.EX", {"DC1-SW02"}),  # host
        ("müşteri a", {"DC1-SW01", "DC1-SW02"}),  # group
        ("A/İST", {"DC1-SW01", "DC1-SW02"}),
        # Turkish: İ/i and I/ı are found whatever the user types.
        ("istanbul", {"DC1-SW01", "DC1-SW02"}),
        ("İSTANBUL", {"DC1-SW01", "DC1-SW02"}),
        ("I\u0307stanbul", {"DC1-SW01", "DC1-SW02"}),
        ("ISTANBUL", {"DC1-SW01", "DC1-SW02"}),
        ("ısparta", {"Isparta"}),
        ("isparta", {"Isparta"}),
        ("nothing", set()),
        (EMPTY, set()),  # only connections are searched
        (".*", set()),  # not a pattern
    ],
)
def test_search(tree: ConnectionTree, text: str, names: set[str]) -> None:
    search(tree).setText(text)
    shown = [row for row in rows(tree) if row.split()[-1] in {"SSH", "TEL", "SER"}]
    assert {row.rsplit(" ", 1)[0].strip() for row in shown} == names


def test_search_shows_and_opens_the_groups(tree: ConnectionTree) -> None:
    search(tree).setText("sw01")
    assert rows(tree) == ["Müşteri A", "  İstanbul", "    DC1-SW01 SSH"]
    assert expanded(tree) >= {"Müşteri A", "İstanbul"}


def test_clearing_the_search_restores_the_expanded_groups(tree: ConnectionTree) -> None:
    view(tree).expand(item(tree, "Müşteri A"))
    view(tree).expand(item(tree, "Müşteri B"))
    search(tree).setText("dc1")
    show(tree, CONNECTIONS)  # a change during the search
    view(tree).collapse(item(tree, "Müşteri A"))
    search(tree).setText("  ")
    assert rows(tree) == ALL
    assert expanded(tree) == {"Müşteri A", "Müşteri B"}


def test_search_stays_active_for_a_new_tree(tree: ConnectionTree) -> None:
    search(tree).setText("sw01")
    show(tree, (*CONNECTIONS, replace(CONSOLE, id="9", name="other-SW01")))
    assert rows(tree) == ["Müşteri A", "  İstanbul", "    DC1-SW01 SSH", "other-SW01 SER"]


def test_hidden_connection_is_not_selected(tree: ConnectionTree) -> None:
    select(tree, "Konsol")
    search(tree).setText("dc1")
    assert tree.selected_connection_id() != "4"


# --- connect ---


@pytest.mark.parametrize("column", [0, 1])
def test_double_click_connects_once(
    qtbot: QtBot, tree: ConnectionTree, emitted: list[tuple[str, ...]], column: int
) -> None:
    position = point(tree, "DC1-SW01", column)
    qtbot.mouseClick(view(tree).viewport(), LEFT, pos=position)
    assert emitted == []
    qtbot.mouseDClick(view(tree).viewport(), LEFT, pos=position)
    assert emitted == [("connect_requested", "1")]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_connects_once(
    qtbot: QtBot, tree: ConnectionTree, emitted: list[tuple[str, ...]], key: Qt.Key
) -> None:
    select(tree, "DC1-SW02")
    qtbot.keyClick(view(tree), key)
    assert emitted == [("connect_requested", "2")]


def test_group_does_not_connect(
    qtbot: QtBot, tree: ConnectionTree, emitted: list[tuple[str, ...]]
) -> None:
    position = point(tree, "Müşteri A")
    qtbot.mouseClick(view(tree).viewport(), LEFT, pos=position)
    qtbot.mouseDClick(view(tree).viewport(), LEFT, pos=position)
    assert expanded(tree) == {"Müşteri A"}
    qtbot.keyClick(view(tree), Qt.Key.Key_Return)
    assert emitted == []


# --- context menu ---


def actions(tree: ConnectionTree, position: QPoint) -> dict[str, QAction]:
    menu = tree.menu_at(position)
    return {a.text().replace("&", ""): a for a in menu.actions() if not a.isSeparator()}


def test_connection_menu(tree: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    menu = actions(tree, point(tree, "DC1-SW01"))
    assert list(menu) == ["Bağlan", "Düzenle", "Çoğalt", "Sil", "Bu gruba yeni bağlantı"]
    select(tree, "Konsol")  # the menu belongs to the clicked row
    for action in menu.values():
        action.trigger()
    assert emitted == [
        ("connect_requested", "1"),
        ("edit_requested", "1"),
        ("duplicate_requested", "1"),
        ("delete_requested", "1"),
        ("new_connection_requested", IST),
    ]


def test_group_menu(tree: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    menu = actions(tree, point(tree, "İstanbul"))
    assert list(menu) == [
        "Bu gruba yeni bağlantı",
        "Yeni alt grup",
        "Grubu yeniden adlandır",
        "Grubu sil",
    ]
    for action in menu.values():
        action.trigger()
    assert emitted == [
        ("new_connection_requested", IST),
        ("new_group_requested", IST),
        ("rename_group_requested", IST),
        ("delete_group_requested", IST),
    ]


def test_menu_of_the_empty_area(tree: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    menu = actions(tree, QPoint(10, view(tree).viewport().height() - 2))
    assert list(menu) == ["Yeni bağlantı", "Yeni grup"]
    for action in menu.values():
        action.trigger()
    assert emitted == [("new_connection_requested", ""), ("new_group_requested", "")]


def test_right_click_opens_the_menu(
    qtbot: QtBot, tree: ConnectionTree, monkeypatch: pytest.MonkeyPatch
) -> None:
    positions: list[QPoint] = []

    class Menu:
        def exec(self, *args: object) -> None: ...
        def popup(self, *args: object) -> None: ...
        def setAttribute(self, *args: object) -> None: ...  # noqa: N802
        def deleteLater(self) -> None: ...  # noqa: N802

    def menu_at(position: QPoint) -> Menu:
        positions.append(position)
        return Menu()

    monkeypatch.setattr(tree, "menu_at", menu_at)
    position = point(tree, "Konsol")
    viewport = view(tree).viewport()
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, position, viewport.mapToGlobal(position)
    )
    QApplication.sendEvent(viewport, event)
    assert positions == [position]


# --- drag and drop ---


def drop(tree: ConnectionTree, source: str, target: str | None) -> None:
    model = view(tree).model()
    data = model.mimeData([item(tree, source), item(tree, source).siblingAtColumn(1)])
    parent = item(tree, target) if target else QModelIndex()
    before = rows(tree)
    move = Qt.DropAction.MoveAction
    # False: the view must not move or delete rows; set_tree does that later.
    assert model.dropMimeData(data, move, -1, -1, parent) is False
    assert rows(tree) == before


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("DC1-SW01", "Müşteri B", ("1", "Müşteri B")),
        ("DC1-SW01", None, ("1", "")),
        ("Konsol", "İstanbul", ("4", IST)),
        ("Konsol", "DC1-SW01", ("4", IST)),  # on a connection: into its group
    ],
)
def test_drop(
    qtbot: QtBot,
    tree: ConnectionTree,
    emitted: list[tuple[str, ...]],
    source: str,
    target: str | None,
    expected: tuple[str, str],
) -> None:
    drop(tree, source, target)
    # Later, because the receiver rebuilds the tree while Qt still handles the drop.
    assert emitted == []
    qtbot.waitUntil(lambda: bool(emitted), timeout=2000)
    assert emitted == [("move_requested", *expected)]


@pytest.mark.parametrize(
    ("source", "target"),
    [("DC1-SW01", "İstanbul"), ("DC1-SW01", "DC1-SW02"), ("Konsol", None)],
)
def test_drop_into_the_same_group(
    qtbot: QtBot,
    tree: ConnectionTree,
    emitted: list[tuple[str, ...]],
    source: str,
    target: str | None,
) -> None:
    drop(tree, source, target)
    qtbot.wait(50)
    assert emitted == []


def test_drag_is_enabled_for_connections_only(tree: ConnectionTree) -> None:
    v = view(tree)
    assert v.dragEnabled()
    assert v.viewport().acceptDrops()
    assert v.dragDropMode() == QTreeView.DragDropMode.InternalMove
    model = v.model()
    assert model.flags(QModelIndex()) & Qt.ItemFlag.ItemIsDropEnabled
    for name, drag in (("DC1-SW01", True), ("İstanbul", False)):
        flags = model.flags(item(tree, name))
        assert bool(flags & Qt.ItemFlag.ItemIsDragEnabled) is drag
        assert flags & Qt.ItemFlag.ItemIsDropEnabled


# --- connected marks ---


def icon_image(tree: ConnectionTree, name: str) -> object:
    icon = item(tree, name).data(Qt.ItemDataRole.DecorationRole)
    assert isinstance(icon, QIcon)
    return icon.pixmap(16, 16).toImage()


def test_connected_marks(tree: ConnectionTree) -> None:
    off = icon_image(tree, "DC1-SW01")
    view(tree).expand(item(tree, "Müşteri A"))
    select(tree, "DC1-SW01")
    tree.set_connected({"1"})
    assert icon_image(tree, "DC1-SW01") != off
    assert icon_image(tree, "DC1-SW02") == off
    assert tree.selected_connection_id() == "1"
    assert "Müşteri A" in expanded(tree)
    show(tree, CONNECTIONS)
    assert icon_image(tree, "DC1-SW01") != off
    tree.set_connected(set())
    assert icon_image(tree, "DC1-SW01") == off


def test_use_before_the_first_tree(qtbot: QtBot) -> None:
    tree = ConnectionTree()
    qtbot.addWidget(tree)
    tree.set_connected({"1"})
    search(tree).setText("dc1")
    tree.select_connection("1")
    assert rows(tree) == []
    show(tree, CONNECTIONS)
    connected = icon_image(tree, "DC1-SW01")
    assert connected != icon_image(tree, "DC1-SW02")
