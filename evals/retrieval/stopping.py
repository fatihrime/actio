"""How a run is stopped: SIGINT, SIGTERM and SIGHUP end it alike, as Ctrl-C does, and
whatever it started is taken down on the way out, the throwaway Postgres above all.

`main` installs `stopped` for each of `STOPPING`, but one that was ignored when the run
began, as `nohup` ignores SIGHUP. The first signal raises `StoppedError` where the run
is, so that every `finally` runs; a later one changes nothing. While an ending runs, as
the removal of the container, `held_back` keeps the signal until the ending is over, so
that it is never cut short. No signal is blocked: a blocked one would be inherited by
every process the run starts.
"""

import signal
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from types import FrameType

STOPPING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class StoppedError(BaseException):
    """One of `STOPPING`, raised where the run is. Not an `Exception`, so that nothing
    that catches those takes it."""

    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


@dataclass
class Stop:
    """What the handler knows: how deep `held_back` is, and the signal that stops the
    run, once one came."""

    held: int = 0
    number: int | None = None
    raised: bool = False


STOP = Stop()
"""The process's own: signals are handled in its main thread, where the run is."""


def stopped(number: int, _frame: FrameType | None) -> None:
    """The handler of `STOPPING`: the first signal raises `StoppedError`, or, while
    `held_back` holds, is kept until the outermost one ends."""
    if STOP.number is not None:
        return
    STOP.number = number
    if STOP.held == 0:
        STOP.raised = True
        raise StoppedError(number)


@contextmanager
def held_back() -> Iterator[None]:
    """Keeps a signal of `STOPPING` from being raised while an ending runs, and raises it
    once the outermost of these ends."""
    STOP.held += 1
    try:
        yield
    finally:
        STOP.held -= 1
        if STOP.held == 0 and STOP.number is not None and not STOP.raised:
            STOP.raised = True
            raise StoppedError(STOP.number)


def install() -> None:
    """Installs `stopped` for each of `STOPPING` but one that is ignored."""
    for number in STOPPING:
        if signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, stopped)
