from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from PySide6.QtCore import QModelIndex, QPoint, Qt
from PySide6.QtGui import QAction, QContextMenuEvent, QIcon
from PySide6.QtWidgets import QApplication, QLineEdit, QTreeView
from pytestqt.qtbot import QtBot

from hosttabs.domain.groups import build_tree
from hosttabs.domain.models import Connection, Library, Protocol, SerialSettings
from hosttabs.ui.connection_tree import ConnectionTree, FileNode

LEFT = Qt.MouseButton.LeftButton
FILE = "/veri/İşyeri.hosttabs"
OTHER = "/veri/Ev.hosttabs"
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
    "unlock_requested",
    "lock_requested",
    "password_requested",
    "close_requested",
    "new_file_requested",
    "open_file_requested",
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
    tree.set_files([work(connections)])


def work(connections: tuple[Connection, ...]) -> FileNode:
    return FileNode(FILE, "İşyeri", build_tree(Library(connections, (EMPTY,))))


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
    """The content of the files, without the rows of the files."""
    return [row[2:] for row in all_rows(tree) if row.startswith("  ")]


def all_rows(tree: ConnectionTree) -> list[str]:
    return [
        ("  " * depth + f"{index.data()} {index.siblingAtColumn(1).data() or ''}").rstrip()
        for depth, index in indexes(tree)
    ]


def item(tree: ConnectionTree, name: str) -> QModelIndex:
    [index] = [index for _, index in indexes(tree) if index.data() == name]
    return index


def expanded(tree: ConnectionTree) -> set[str]:
    return {
        index.data() for depth, index in indexes(tree) if depth and view(tree).isExpanded(index)
    }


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
    assert all_rows(tree)[0] == "İşyeri"
    assert view(tree).isExpanded(item(tree, "İşyeri"))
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
    assert tree.selected_connection() == (FILE, "2")
    view(tree).collapse(item(tree, "İstanbul"))
    show(tree, CONNECTIONS)
    assert expanded(tree) == {"Müşteri A"}


def test_removed_selection(tree: ConnectionTree) -> None:
    select(tree, "Konsol")
    show(tree, (SW1, SW2, ISP))
    assert tree.selected_connection() is None
    assert tree.selected_group() == ""
    assert tree.selected_file() == FILE


# --- selection ---


@pytest.mark.parametrize(
    ("name", "connection", "group"),
    [
        ("DC1-SW01", "1", IST),
        ("Konsol", "4", ""),
        ("İstanbul", None, IST),
        ("Müşteri A", None, "Müşteri A"),
        (EMPTY, None, EMPTY),
        ("İşyeri", None, ""),
    ],
)
def test_selected(tree: ConnectionTree, name: str, connection: str | None, group: str) -> None:
    select(tree, name)
    assert tree.selected_connection() == ((FILE, connection) if connection else None)
    assert tree.selected_group() == group
    assert tree.selected_file() == FILE


def test_nothing_selected_at_first(tree: ConnectionTree) -> None:
    assert tree.selected_connection() is None
    assert tree.selected_file() is None
    assert tree.selected_group() == ""


def test_select_connection(tree: ConnectionTree) -> None:
    search(tree).setText("konsol")
    tree.select_connection(FILE, "2")  # for example just created
    assert search(tree).text() == ""
    assert tree.selected_connection() == (FILE, "2")
    assert expanded(tree) == {"Müşteri A", "İstanbul"}
    tree.select_connection(FILE, "unknown")
    tree.select_connection(OTHER, "1")
    assert tree.selected_connection() == (FILE, "2")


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
    assert tree.selected_connection() is None


# --- connect ---


@pytest.mark.parametrize("column", [0, 1])
def test_double_click_connects_once(
    qtbot: QtBot, tree: ConnectionTree, emitted: list[tuple[str, ...]], column: int
) -> None:
    position = point(tree, "DC1-SW01", column)
    qtbot.mouseClick(view(tree).viewport(), LEFT, pos=position)
    assert emitted == []
    qtbot.mouseDClick(view(tree).viewport(), LEFT, pos=position)
    assert emitted == [("connect_requested", FILE, "1")]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_connects_once(
    qtbot: QtBot, tree: ConnectionTree, emitted: list[tuple[str, ...]], key: Qt.Key
) -> None:
    select(tree, "DC1-SW02")
    qtbot.keyClick(view(tree), key)
    assert emitted == [("connect_requested", FILE, "2")]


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
        ("connect_requested", FILE, "1"),
        ("edit_requested", FILE, "1"),
        ("duplicate_requested", FILE, "1"),
        ("delete_requested", FILE, "1"),
        ("new_connection_requested", FILE, IST),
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
        ("new_connection_requested", FILE, IST),
        ("new_group_requested", FILE, IST),
        ("rename_group_requested", FILE, IST),
        ("delete_group_requested", FILE, IST),
    ]


def test_menu_of_the_empty_area(tree: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    menu = actions(tree, QPoint(10, view(tree).viewport().height() - 2))
    assert list(menu) == ["Yeni dosya", "Dosya aç"]
    for action in menu.values():
        action.trigger()
    assert emitted == [("new_file_requested",), ("open_file_requested",)]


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


def drop(tree: ConnectionTree, source: str, target: str) -> None:
    model = view(tree).model()
    data = model.mimeData([item(tree, source), item(tree, source).siblingAtColumn(1)])
    parent = item(tree, target)
    before = rows(tree)
    move = Qt.DropAction.MoveAction
    # False: the view must not move or delete rows; set_tree does that later.
    assert model.dropMimeData(data, move, -1, -1, parent) is False
    assert rows(tree) == before


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("DC1-SW01", "Müşteri B", ("1", "Müşteri B")),
        ("DC1-SW01", "İşyeri", ("1", "")),
        ("Konsol", "İstanbul", ("4", IST)),
        ("Konsol", "DC1-SW01", ("4", IST)),  # on a connection: into its group
    ],
)
def test_drop(
    qtbot: QtBot,
    tree: ConnectionTree,
    emitted: list[tuple[str, ...]],
    source: str,
    target: str,
    expected: tuple[str, str],
) -> None:
    drop(tree, source, target)
    # Later, because the receiver rebuilds the tree while Qt still handles the drop.
    assert emitted == []
    qtbot.waitUntil(lambda: bool(emitted), timeout=2000)
    assert emitted == [("move_requested", FILE, *expected)]


@pytest.mark.parametrize(
    ("source", "target"),
    [("DC1-SW01", "İstanbul"), ("DC1-SW01", "DC1-SW02"), ("Konsol", "İşyeri")],
)
def test_drop_into_the_same_group(
    qtbot: QtBot,
    tree: ConnectionTree,
    emitted: list[tuple[str, ...]],
    source: str,
    target: str,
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
    for name, drag in (("DC1-SW01", True), ("İstanbul", False), ("İşyeri", False)):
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
    tree.set_connected({(FILE, "1")})
    assert icon_image(tree, "DC1-SW01") != off
    assert icon_image(tree, "DC1-SW02") == off
    assert tree.selected_connection() == (FILE, "1")
    assert "Müşteri A" in expanded(tree)
    show(tree, CONNECTIONS)
    assert icon_image(tree, "DC1-SW01") != off
    tree.set_connected(set())
    assert icon_image(tree, "DC1-SW01") == off


def test_use_before_the_first_tree(qtbot: QtBot) -> None:
    tree = ConnectionTree()
    qtbot.addWidget(tree)
    tree.set_connected({(FILE, "1")})
    search(tree).setText("dc1")
    tree.select_connection(FILE, "1")
    assert rows(tree) == []
    show(tree, CONNECTIONS)
    connected = icon_image(tree, "DC1-SW01")
    assert connected != icon_image(tree, "DC1-SW02")


# --- several files ---

HOME = replace(CONSOLE, id="1", name="Modem", group="Müşteri A")  # same id as in the other file


@pytest.fixture
def two(tree: ConnectionTree) -> ConnectionTree:
    tree.set_files([work((SW1,)), FileNode(OTHER, "Ev", build_tree(Library((HOME,))))])
    return tree


def test_every_file_shows_its_own_devices(two: ConnectionTree) -> None:
    assert all_rows(two) == [
        "İşyeri",
        "  Boş grup",
        "  Müşteri A",
        "    İstanbul",
        "      DC1-SW01 SSH",
        "Ev",
        "  Müşteri A",
        "    Modem SER",
    ]
    assert item(two, "Ev").data(Qt.ItemDataRole.ToolTipRole) == OTHER
    assert view(two).isExpanded(item(two, "Ev"))


def test_same_ids_and_groups_in_two_files(
    two: ConnectionTree, emitted: list[tuple[str, ...]]
) -> None:
    # Somebody can copy a file, so ids are only unique inside one file.
    off = icon_image(two, "DC1-SW01")
    two.set_connected({(OTHER, "1")})
    assert icon_image(two, "DC1-SW01") == off
    assert icon_image(two, "Modem") != off
    two.select_connection(OTHER, "1")
    assert two.selected_connection() == (OTHER, "1")
    assert expanded(two) == {"Müşteri A"}  # only the one of this file
    assert len([1 for _, i in indexes(two) if view(two).isExpanded(i)]) == 3
    two.set_files([work((SW1,)), FileNode(OTHER, "Ev", build_tree(Library((HOME,))))])
    assert two.selected_connection() == (OTHER, "1")
    actions(two, point(two, "Modem"))["Bağlan"].trigger()
    assert emitted == [("connect_requested", OTHER, "1")]


def test_drop_into_another_file_is_ignored(
    qtbot: QtBot, two: ConnectionTree, emitted: list[tuple[str, ...]]
) -> None:
    drop(two, "DC1-SW01", "Ev")
    drop(two, "Modem", "İstanbul")
    model = view(two).model()
    data = model.mimeData([item(two, "Modem")])
    assert not model.dropMimeData(data, Qt.DropAction.MoveAction, -1, -1, QModelIndex())
    qtbot.wait(50)
    assert emitted == []


def test_locked_file(qtbot: QtBot, two: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    select(two, "DC1-SW01")
    view(two).collapse(item(two, "Ev"))
    two.set_files(
        [FileNode(FILE, "İşyeri", None), FileNode(OTHER, "Ev", build_tree(Library((HOME,))))]
    )
    assert all_rows(two)[:2] == ["İşyeri kilitli", "Ev"]
    assert two.selected_connection() is None
    assert two.selected_file() == FILE
    assert not view(two).isExpanded(item(two, "Ev"))
    qtbot.keyClick(view(two), Qt.Key.Key_Return)
    position = point(two, "İşyeri")
    qtbot.mouseClick(view(two).viewport(), LEFT, pos=position)
    qtbot.mouseDClick(view(two).viewport(), LEFT, pos=position)
    assert emitted == [("unlock_requested", FILE)] * 2
    two.set_files([work((SW1,))])
    assert view(two).isExpanded(item(two, "İşyeri"))


def test_locked_files_stay_visible_during_a_search(two: ConnectionTree) -> None:
    two.set_files([work((SW1,)), FileNode(OTHER, "Ev", None)])
    search(two).setText("modem")
    # The device may be in the locked file.
    assert all_rows(two) == ["Ev kilitli"]


def test_file_menu(two: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    menu = actions(two, point(two, "Ev"))
    assert list(menu) == [
        "Yeni bağlantı",
        "Yeni grup",
        "Kilitle",
        "Parolayı değiştir",
        "Dosyayı kapat",
    ]
    for action in menu.values():
        action.trigger()
    assert emitted == [
        ("new_connection_requested", OTHER, ""),
        ("new_group_requested", OTHER, ""),
        ("lock_requested", OTHER),
        ("password_requested", OTHER),
        ("close_requested", OTHER),
    ]


def test_menu_of_a_locked_file(two: ConnectionTree, emitted: list[tuple[str, ...]]) -> None:
    two.set_files([FileNode(FILE, "İşyeri", None)])
    menu = actions(two, point(two, "İşyeri"))
    assert list(menu) == ["Kilidi aç", "Dosyayı kapat"]
    for action in menu.values():
        action.trigger()
    assert emitted == [("unlock_requested", FILE), ("close_requested", FILE)]
