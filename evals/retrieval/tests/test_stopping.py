"""How a run is stopped (`evals.retrieval.stopping`): the first signal is raised where
the run is, a later one changes nothing, one that comes while an ending runs is kept
until the outermost ending is over, and a signal that was ignored when the run began
stays ignored. The handler is called as the interpreter calls it: no signal is sent, and
the process's own handlers are never changed."""

import signal
from collections.abc import Callable
from types import FrameType

import pytest
from evals.retrieval import stopping

type Handler = Callable[[int, FrameType | None], object] | int | None


@pytest.fixture(autouse=True)
def _a_stop_of_the_tests_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the handler knows, new for each test: the module's own is the process's."""
    monkeypatch.setattr(stopping, "STOP", stopping.Stop())


def test_the_first_signal_is_raised_where_the_run_is_and_a_later_one_changes_nothing() -> None:
    with pytest.raises(stopping.StoppedError) as stop:
        stopping.stopped(signal.SIGTERM, None)
    assert stop.value.number == signal.SIGTERM
    stopping.stopped(signal.SIGINT, None)
    assert stopping.STOP.number == signal.SIGTERM


def test_a_stop_is_no_exception_a_run_catches() -> None:
    assert not issubclass(stopping.StoppedError, Exception)


def test_a_signal_during_an_ending_is_kept_until_the_outermost_ending_is_over() -> None:
    ended = []

    def two_endings() -> None:
        with stopping.held_back():
            with stopping.held_back():
                stopping.stopped(signal.SIGINT, None)
                ended.append("the inner one, after the signal")
            ended.append("the outer one, after the inner one's end")

    with pytest.raises(stopping.StoppedError) as stop:
        two_endings()
    assert ended == ["the inner one, after the signal", "the outer one, after the inner one's end"]
    assert stop.value.number == signal.SIGINT


def test_an_ending_after_the_stop_was_raised_runs_whole_and_raises_nothing_more() -> None:
    with pytest.raises(stopping.StoppedError):
        stopping.stopped(signal.SIGTERM, None)
    ended = []
    with stopping.held_back():
        ended.append("the ending")
    assert ended == ["the ending"]


def test_an_ending_with_no_signal_raises_nothing() -> None:
    with stopping.held_back():
        pass
    assert stopping.Stop() == stopping.STOP


def test_a_signal_that_was_ignored_when_the_run_began_stays_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As `nohup` ignores SIGHUP: the run doesn't take it up again."""
    there: dict[int, Handler] = {
        signal.SIGINT: signal.default_int_handler,
        signal.SIGTERM: signal.SIG_DFL,
        signal.SIGHUP: signal.SIG_IGN,
    }
    installed: dict[int, Handler] = {}
    monkeypatch.setattr(signal, "getsignal", there.__getitem__)
    monkeypatch.setattr(signal, "signal", installed.__setitem__)
    stopping.install()
    assert installed == {signal.SIGINT: stopping.stopped, signal.SIGTERM: stopping.stopped}
