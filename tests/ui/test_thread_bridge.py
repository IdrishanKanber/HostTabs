from __future__ import annotations

import threading
from collections.abc import Callable

import pytest
from pytestqt.qtbot import QtBot

from termdeck.ui.thread_bridge import MainThreadCaller


def in_worker(qtbot: QtBot, work: Callable[[], object]) -> object:
    """Runs `work` in another thread while the GUI thread handles events."""
    results: list[object] = []

    def run() -> None:
        try:
            results.append(work())
        except BaseException as error:
            results.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    qtbot.waitUntil(lambda: bool(results), timeout=5000)
    return results[0]


def on_gui_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def test_call_from_the_gui_thread(qtbot: QtBot) -> None:
    caller = MainThreadCaller()
    assert caller.call(on_gui_thread) is True  # directly; waiting would block forever


def test_call_from_a_worker_runs_on_the_gui_thread(qtbot: QtBot) -> None:
    caller = MainThreadCaller()
    assert in_worker(qtbot, on_gui_thread) is False
    assert in_worker(qtbot, lambda: caller.call(on_gui_thread)) is True


def test_worker_waits_for_the_result(qtbot: QtBot) -> None:
    caller = MainThreadCaller()
    order: list[str] = []

    def work() -> None:
        caller.call(lambda: order.append("gui"))
        order.append("worker")

    assert in_worker(qtbot, work) is None
    assert order == ["gui", "worker"]


@pytest.mark.parametrize("from_worker", [False, True])
def test_exception_reaches_the_caller(qtbot: QtBot, from_worker: bool) -> None:
    caller = MainThreadCaller()
    error = ValueError("no")

    def fail() -> None:
        raise error

    if from_worker:
        assert in_worker(qtbot, lambda: caller.call(fail)) is error
    else:
        with pytest.raises(ValueError) as info:
            caller.call(fail)
        assert info.value is error


def test_many_workers_get_their_own_results(qtbot: QtBot) -> None:
    caller = MainThreadCaller()
    results: dict[int, int] = {}

    def work(number: int) -> None:
        for _ in range(20):
            results[number] = caller.call(lambda: number * 10)

    threads = [threading.Thread(target=work, args=(n,), daemon=True) for n in range(5)]
    for thread in threads:
        thread.start()
    qtbot.waitUntil(lambda: not any(thread.is_alive() for thread in threads), timeout=5000)
    assert results == {n: n * 10 for n in range(5)}


def test_second_call_while_a_dialog_is_open(qtbot: QtBot) -> None:
    # Two tabs may ask about a host key at the same time.
    caller = MainThreadCaller()
    second: list[object] = []

    def dialog() -> str:
        second.append(in_worker(qtbot, lambda: caller.call(lambda: "second")))
        return "first"

    assert in_worker(qtbot, lambda: caller.call(dialog)) == "first"
    assert second == ["second"]
