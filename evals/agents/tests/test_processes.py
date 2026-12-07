"""What the eval knows of processes (`evals.agents.processes`), apart from the runner.

The two listings, `ps`'s and `/proc`'s, are read from made-up text, and `/proc`'s from a
made-up folder in its place, so that each is tested on every system; the system's own
listing is held to what the tests' process knows of itself and of a child it starts;
the rule that says which processes are a command's family is a pure function, held to
made-up listings, and so is which groups an ending signals, through a family of a real
command too; and what a process holds is read from made-up text and from processes of
the test's own. Every process a test starts has its time limit, and is ended after it.
"""

import os
import subprocess
import sys
import time
from collections.abc import Iterable
from pathlib import Path

import pytest
from evals.agents import processes
from evals.agents.processes import Process

RUNNER, RUNNER_GROUP = 500, 490
"""The made-up runner's pid and group: the family's leader, 100, was started in a
session of its own."""

# Three real lines of macOS's `ps` under LC_ALL=C, a zombie's, and an empty one. A day of
# the month with one digit has two spaces before it, and each line is padded at its end.
PS_TEXT = (
    "    1     0     1 Ss   Mon Dec  7 22:18:04 2026    \n"
    "  402     1   402 SNs  Mon Dec  7 22:23:32 2026    \n"
    "14324 14323 14316 S+   Tue Dec 15 00:23:42 2026    \n"
    "14325 14324 14316 Z    Tue Dec 15 00:23:43 2026    \n"
    "\n"
)

# A line of Linux's `/proc/<pid>/stat`, of a process whose name is `a b) (c`: the name
# holds spaces and brackets, and the fields are read from the last `)`.
STAT = (
    "4242 (a b) (c) S 4100 4100 4100 34816 4242 4194304 1234 0 2 0 15 3 0 0 20 0 1 0"
    " 987654 23013376 3166 18446744073709551615 1 1 0 0 0 0 0 4096 1260 0 0 0 17 3 0 0"
    " 0 0 0\n"
)


def test_a_ps_listing_is_read_by_its_columns() -> None:
    assert processes.read_ps(PS_TEXT) == {
        1: Process(1, 0, 1, False, "Mon Dec  7 22:18:04 2026"),
        402: Process(402, 1, 402, False, "Mon Dec  7 22:23:32 2026"),
        14324: Process(14324, 14323, 14316, False, "Tue Dec 15 00:23:42 2026"),
        14325: Process(14325, 14324, 14316, True, "Tue Dec 15 00:23:43 2026"),
    }


@pytest.mark.parametrize(
    "line",
    ["  12     1    12 Ss\n", "  12     1\n", "  x     1    12 Ss   Mon Dec  7 22:18:04 2026\n"],
    ids=["no-start", "two-columns", "no-pid"],
)
def test_a_ps_line_that_is_no_process_is_no_listing(line: str) -> None:
    with pytest.raises(processes.ListingError):
        processes.read_ps(PS_TEXT + line)


def test_a_proc_stat_is_read_from_its_last_bracket() -> None:
    assert processes.read_stat(STAT) == Process(4242, 4100, 4100, False, "987654")
    zombie = STAT.replace(") S 4100", ") Z 4100")
    assert processes.read_stat(zombie) == Process(4242, 4100, 4100, True, "987654")


@pytest.mark.parametrize(
    "text",
    ["4242 (a b", "4242 (python3) S 1 4242 4242", "x (python3)" + STAT.partition(")")[2]],
    ids=["no-bracket", "too-few", "no-pid"],
)
def test_a_proc_stat_that_is_no_process_is_no_listing(text: str) -> None:
    with pytest.raises(processes.ListingError):
        processes.read_stat(text)


def test_a_proc_folder_that_cant_be_read_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As another user's process is under `hidepid`: listed, and its `stat` not to be
    read. A made-up folder stands in `/proc`'s place, so that this runs on every
    system."""
    if os.geteuid() == 0:
        pytest.skip("as root, a file of any mode can be read")
    for name in ("4242", "4243", "4244", "self"):
        (tmp_path / name).mkdir()
    (tmp_path / "4242" / "stat").write_text(STAT)
    unreadable = tmp_path / "4243" / "stat"
    unreadable.write_text(STAT.replace("4242", "4243", 1))
    (tmp_path / "self" / "stat").write_text(STAT.replace("4242", "4245", 1))
    monkeypatch.setattr(processes, "PROC", tmp_path)
    unreadable.chmod(0)
    try:
        # Ended between the folder's listing and its file's read, as 4244 is: left out
        # too; and a folder whose name is no number is no process.
        assert processes.in_proc() == {4242: Process(4242, 4100, 4100, False, "987654")}
    finally:
        unreadable.chmod(0o644)


def test_what_a_process_holds_on_linux_is_its_resident_size_and_its_swap() -> None:
    status = "Name:\tpython3\nVmPeak:\t  99999 kB\nVmRSS:\t   2048 kB\nVmSwap:\t    512 kB\n"
    assert processes.read_status(status) == (2048 + 512) * 1024
    # A kernel's thread has neither line.
    assert processes.read_status("Name:\tkthreadd\nState:\tS (sleeping)\n") == 0


def test_the_systems_listing_holds_this_process_and_a_child() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        listing = processes.listed()
        again = processes.listed()
    finally:
        child.kill()
        child.wait(timeout=10)
    own = listing[os.getpid()]
    assert (own.parent, own.group, own.zombie) == (os.getppid(), os.getpgrp(), False)
    assert (listing[child.pid].parent, listing[child.pid].group) == (os.getpid(), os.getpgrp())
    # Each is known by its pid and when it started, which a second listing says alike.
    assert again[os.getpid()].start == own.start
    assert again[child.pid].start == listing[child.pid].start
    assert listing[child.pid].start


# Takes 64 MB, every page of it written, says so, and holds it a minute at the most.
HOLDING = """\
import sys, time
held = b"x" * (64 << 20)
open(sys.argv[1], "w").write("held")
time.sleep(60)
"""


def test_what_a_process_holds_is_counted_and_a_gone_one_holds_nothing(tmp_path: Path) -> None:
    said = tmp_path / "held"
    child = subprocess.Popen(  # noqa: S603 - the test's own interpreter and code
        [sys.executable, "-c", HOLDING, str(said)]
    )
    try:
        deadline = time.monotonic() + 30
        while not said.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert processes.holds(child.pid) >= 64 << 20
        assert processes.holds(os.getpid()) > 0
    finally:
        child.kill()
        child.wait(timeout=10)
    assert processes.holds(child.pid) == 0


# --- The rule -----------------------------------------------------------------------------


def a(
    pid: int, parent: int, group: int, *, start: str | None = None, zombie: bool = False
) -> Process:
    """A made-up process, which started at `start`, or at a moment of its own."""
    return Process(pid, parent, group, zombie, f"the start of {pid}" if start is None else start)


def family(
    listing: Iterable[Process], known: Iterable[Process] = (), *, leader: int | None = 100
) -> set[int]:
    """The pids of the family `processes.followed` finds in a made-up listing."""
    return set(
        processes.followed(
            {process.pid: process for process in listing},
            {process.pid: process for process in known},
            leader=leader,
            runner=RUNNER,
            runner_group=RUNNER_GROUP,
        )
    )


def test_a_listing_without_the_process_that_made_it_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A listing that doesn't hold the process that asked for it has left out more than
    # it: nothing is concluded from it.
    others = {1: a(1, 0, 1)}
    monkeypatch.setattr(processes, "by_ps", lambda: others)
    monkeypatch.setattr(processes, "in_proc", lambda: others)
    with pytest.raises(processes.ListingError):
        processes.listed()
    own = a(os.getpid(), os.getppid(), os.getpgrp())
    with_own = others | {own.pid: own}
    monkeypatch.setattr(processes, "by_ps", lambda: with_own)
    monkeypatch.setattr(processes, "in_proc", lambda: with_own)
    assert processes.listed() == with_own


def test_a_family_is_followed_by_parent_whatever_the_order_listed() -> None:
    listing = [
        a(102, 101, 102),  # the grandchild, in a session of its own, listed first
        a(101, 100, 101),  # the child, in a session of its own
        a(100, RUNNER, 100),  # the command's own process, the leader
        a(200, 1, 200),  # another of the system's
        a(RUNNER, 1, RUNNER_GROUP),
    ]
    assert family(listing) == {100, 101, 102}


def test_a_process_whose_parent_is_gone_joins_by_its_group() -> None:
    # In the leader's group, its parent ended before any look.
    assert family([a(100, RUNNER, 100), a(103, 1, 100), a(200, 1, 200)]) == {100, 103}
    # In the group a member was in at the look before, that member gone now.
    known = [a(100, RUNNER, 100), a(101, 100, 101)]
    listing = [a(100, RUNNER, 100), a(105, 1, 101), a(106, 1, 106)]
    assert family(listing, known) == {100, 105}
    # And once the leader is reaped, its pid no longer its own.
    assert family([a(105, 1, 101)], [a(101, 100, 101)], leader=None) == {105}


def test_a_pid_listed_with_another_start_is_another_process() -> None:
    known = [a(100, RUNNER, 100), a(106, 100, 106, start="first")]
    # Another process at the member's pid, in a group of its own, with a child.
    listing = [a(100, RUNNER, 100), a(106, 1, 300, start="second"), a(107, 106, 300)]
    assert family(listing, known) == {100}
    # The same, leading a group of the number the member's group had.
    listing = [a(100, RUNNER, 100), a(106, 1, 106, start="second"), a(107, 106, 106)]
    assert family(listing, known) == {100}
    # The member's own start: a member still.
    assert family([a(100, RUNNER, 100), a(106, 1, 106, start="first")], known) == {100, 106}


def test_the_runner_and_its_group_never_join() -> None:
    listing = [
        a(100, RUNNER, 100),
        a(110, 100, RUNNER_GROUP),  # the runner's group, whatever its parent
        a(RUNNER, 100, 100),  # the runner itself, whatever the listing says of it
        a(111, 100, 1),  # init's group
        a(112, 100, 0),  # the kernel's
        a(1, 100, 100),
        a(113, 110, 113),  # what one of those started
    ]
    assert family(listing) == {100}
    # Nor the leader, were its group the runner's.
    assert family([a(100, RUNNER, RUNNER_GROUP)]) == set()


def test_the_commands_own_group_is_known_before_any_look_found_it() -> None:
    # The leader as a family begins with it: its group's number is its pid, and its start
    # isn't known. The first look failed, and the runner has reaped it since.
    seed = [a(100, RUNNER, 100, start="")]
    assert family([a(103, 1, 100), a(200, 1, 200)], seed, leader=None) == {103}
    # Its pid given to another process, which leads a group of that number: the leader's
    # group is gone, since a pid isn't given away while a group of its number is there.
    listing = [a(100, 1, 100, start="another"), a(103, 100, 100)]
    assert family(listing, seed, leader=None) == set()
    # While the runner hasn't reaped it, the leader is itself, whatever its start.
    assert family([a(100, RUNNER, 100), a(101, 100, 101)], seed) == {100, 101}


def test_the_leaders_group_is_signalled_while_there_is_reason_to() -> None:
    members = {101: a(101, 100, 101), 103: a(103, 1, 100)}
    assert processes.groups_of(members, leader=None, runner_group=RUNNER_GROUP) == {100, 101}
    del members[103]
    assert processes.groups_of(members, leader=None, runner_group=RUNNER_GROUP) == {101}
    assert processes.groups_of(members, leader=100, runner_group=RUNNER_GROUP) == {100, 101}
    # The same through a family of a real command, which ends at once.
    leader = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    try:
        made = processes.Family(leader)
        made.trusted = True
        made.members = {101: a(101, 1, 101)}
        # Not reaped yet, whether it ended or not: its pid, and its group's, is its own.
        assert made.groups() == {leader.pid, 101}
    finally:
        leader.wait(timeout=10)
    # Reaped, and no member in its group.
    assert made.groups() == {101}
    # Reaped, and a member in its group.
    made.members[103] = a(103, 1, leader.pid)
    assert made.groups() == {leader.pid, 101}
    # No listing may be trusted: its group alone, as before the family was followed.
    made.trusted = False
    assert made.groups() == {leader.pid}


def test_a_reaped_leaders_pid_is_another_process(monkeypatch: pytest.MonkeyPatch) -> None:
    # Once the runner has reaped the command, its pid is no longer its own: a process
    # listed there is another one, which is no member, nor is what it started.
    leader = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    made = processes.Family(leader)
    leader.wait(timeout=10)
    own = a(os.getpid(), os.getppid(), os.getpgrp())
    another = a(leader.pid, 1, leader.pid, start="another start")
    started_by_it = a(leader.pid + 1, leader.pid, leader.pid + 1)
    listing = {process.pid: process for process in (own, another, started_by_it)}
    monkeypatch.setattr(processes, "listed", lambda: listing)
    assert made.look() is True
    assert made.members == {}
    assert made.groups() == set()


def test_a_zombie_counts_as_gone_and_its_group_isnt_signalled() -> None:
    members = {
        100: a(100, RUNNER, 100, zombie=True),
        101: a(101, 100, 101),
        102: a(102, 100, 102, zombie=True),
    }
    assert processes.left(members) == [members[101]]
    assert processes.groups_of(members, leader=100, runner_group=RUNNER_GROUP) == {100, 101}
    assert processes.left({102: members[102]}) == []


def test_an_ending_signals_no_group_it_must_not() -> None:
    members = {
        101: a(101, 100, 101),
        110: a(110, 100, RUNNER_GROUP),
        111: a(111, 100, 1),
        112: a(112, 100, 0),
    }
    assert processes.groups_of(members, leader=100, runner_group=RUNNER_GROUP) == {100, 101}
    assert processes.groups_of({}, leader=100, runner_group=RUNNER_GROUP) == {100}
