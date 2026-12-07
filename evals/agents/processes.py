"""What the coding-agent eval knows of the processes a command starts, and how it ends
them: a listing of the system's processes, which of them are a command's family, what
they hold in memory, and the family's ending. Nothing of the eval itself, and the
standard library alone, so that it runs, and is tested, wherever Python runs on macOS
or on Linux.

A listing is `ps` on macOS and `/proc` on Linux: no one way holds on both, since
BusyBox's `ps` has no time a process started and a slim Linux image has no `ps` at all.
A process is known by its pid and when it started, so that a pid given to another
process later is another process.

A command's family is its own process, and every process that joins it at a look: one
whose parent is a member, or whose process group a member is in, or was in at the look
before, so that a process whose parent ended between two looks is still found, by its
group; until nothing more joins. By parent, since three of the agents give every command
a session, and so a group, of its own; by group too, since an orphan keeps its group.
Never the process that follows the family, nor one of its process group, nor pid 0 or 1.
A process whose parent ended before any look saw it, in a group no look saw a process
of, is out of reach.

What a process holds is macOS's physical footprint, which counts what was compressed or
swapped, and on Linux its resident size and its swap: a bound on the resident size alone
would stop growing under pressure, and never be met.
"""

import ctypes
import functools
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Set
from dataclasses import dataclass, field
from pathlib import Path

PS = ("/bin/ps", "-A", "-o", "pid=,ppid=,pgid=,stat=,lstart=")
PS_ENV = {"LC_ALL": "C", "TZ": "UTC0"}
"""`ps` writes when a process started in the locale's words and the time zone's hours:
the same for every listing, so that a start compares with itself."""
LIST_S = 5.0
"""How long a listing by `ps` may take. Some 30 ms for 600 processes."""
PROC = Path("/proc")
LIBPROC = "/usr/lib/libproc.dylib"
RUSAGE_INFO_V0 = 0
"""The flavour of `proc_pid_rusage` that `RUsageInfoV0` is."""
ENDING_EVERY_S = 0.1
"""How often an ending looks whether what it signalled is gone."""
NEVER = frozenset({0, 1})
"""The pids and process groups that are never a family's: the kernel's, and init's or
launchd's. A signal to group 0 is a signal to the sender's own group."""


class ListingError(Exception):
    """A listing that failed, timed out or can't be read: no listing, from which nothing
    is concluded."""


@dataclass(frozen=True)
class Process:
    """A process as a listing shows it."""

    pid: int
    parent: int
    group: int
    zombie: bool
    """Ended, and not yet reaped by its parent: it holds nothing, and can't be ended."""
    start: str
    """When it started, as the system says it: compared, never read as a time. Empty
    while no listing has said it: the command's own process's, before a look found it,
    which no listed process matches."""


def read_ps(text: str) -> dict[int, Process]:
    """The processes of what `PS` wrote, by their pids: on each line the pid, the parent,
    the group, the state, which begins with `Z` for a zombie, and the rest, stripped, as
    the start."""
    found: dict[int, Process] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split(None, 4)
        try:
            pid, parent, group = (int(part) for part in parts[:3])
            state, start = parts[3], parts[4].strip()
        except (ValueError, IndexError):
            raise ListingError(f"ps wrote a line that is no process: {line.strip()!r}") from None
        found[pid] = Process(pid, parent, group, state.startswith("Z"), start)
    return found


def read_stat(text: str) -> Process:
    """A process, from what `/proc/<pid>/stat` holds: its name, in brackets, may hold
    spaces and brackets itself, so its fields are read from the last `)`: the state, `Z`
    for a zombie, the parent, the group, and as the line's twenty-second field the start,
    in clock ticks since the system started."""
    pid, _, _ = text.partition(" ")
    _, bracket, rest = text.rpartition(")")
    fields = rest.split()
    try:
        process = Process(int(pid), int(fields[1]), int(fields[2]), fields[0] == "Z", fields[19])
    except (ValueError, IndexError):
        process = None
    if process is None or not bracket or not process.start.isdigit():
        raise ListingError(f"a process's stat is no process: {text.strip()!r}")
    return process


def by_ps() -> dict[int, Process]:
    """The system's processes, as `ps` lists them: macOS's way. In a session of its own,
    so that a terminal's Ctrl-C doesn't end it."""
    try:
        done = subprocess.run(  # noqa: S603 - the system's own ps, with fixed arguments
            PS,
            env=PS_ENV,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=LIST_S,
            start_new_session=True,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ListingError(f"ps didn't list the processes within {LIST_S:g} s") from None
    except OSError as error:
        raise ListingError(f"ps can't be started: {error.strerror}") from None
    if done.returncode != 0:
        raise ListingError(f"ps ended with status {done.returncode}")
    return read_ps(done.stdout.decode("ascii", errors="replace"))


def in_proc() -> dict[int, Process]:
    """The system's processes, as `/proc` holds them: Linux's way. A process that ended
    between the folder's listing and its file's read is left out, and so is one whose
    file this process may not read, as another user's under `hidepid`: one it couldn't
    signal either."""
    try:
        names = [path.name for path in PROC.iterdir()]
    except OSError as error:
        raise ListingError(f"{PROC} can't be read: {error.strerror}") from None
    found: dict[int, Process] = {}
    for name in names:
        if not name.isdigit():
            continue
        try:
            text = (PROC / name / "stat").read_bytes().decode(errors="replace")
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        except OSError as error:
            raise ListingError(f"{PROC / name / 'stat'} can't be read: {error.strerror}") from None
        process = read_stat(text)
        found[process.pid] = process
    return found


def listed() -> dict[int, Process]:
    """Every process of the system, by its pid, or the `ListingError` that says why
    there is no listing. One that doesn't hold the process that made it is none."""
    found = by_ps() if sys.platform == "darwin" else in_proc()
    if os.getpid() not in found:
        raise ListingError("the listing doesn't hold the process that made it")
    return found


def followed(
    listing: Mapping[int, Process],
    known: Mapping[int, Process],
    *,
    leader: int | None,
    runner: int,
    runner_group: int,
) -> dict[int, Process]:
    """The family as `listing` shows it, from what the look before knew of it, `known`.

    - `leader`, the command's own process, while the runner hasn't reaped it, by its pid
      alone: until then its pid is its own;
    - each member known that the listing has at its pid with the same start: a pid with
      another start is another process, which is no member, and whose number as a group
      is no longer the group the member led;
    - and every listed process whose parent is a member, or whose group a member is in,
      or was in at the look before, until nothing more joins.

    Never `runner`, nor a process of `runner_group`, nor pid 0 or 1, nor one in group 0
    or 1."""

    def barred(process: Process) -> bool:
        return (
            process.pid in NEVER
            or process.pid == runner
            or process.group in NEVER
            or process.group == runner_group
        )

    family: dict[int, Process] = {}
    others: set[int] = set()
    for pid, was in known.items():
        now = listing.get(pid)
        if now is None:
            continue
        if now.start != was.start:
            others.add(pid)
        elif not barred(now):
            family[pid] = now
    if leader is not None and leader in listing and not barred(listing[leader]):
        others.discard(leader)
        family[leader] = listing[leader]
    before = {was.group for was in known.values()} - others
    grew = True
    while grew:
        grew = False
        groups = before | {member.group for member in family.values()}
        for pid, process in listing.items():
            if pid in family or pid in others or barred(process):
                continue
            if process.parent in family or process.group in groups:
                family[pid] = process
                grew = True
    return family


def left(members: Mapping[int, Process]) -> list[Process]:
    """The members that are still there: a zombie holds nothing, and counts as gone."""
    return [member for member in members.values() if not member.zombie]


def groups_of(members: Mapping[int, Process], *, leader: int | None, runner_group: int) -> set[int]:
    """The process groups an ending signals: every group a member that is still there is
    in, and the leader's own, `leader`, when it is given: while the runner hasn't reaped
    the leader, its pid, and so its group's number, is its own. Never group 0 or 1, nor
    the runner's own."""
    groups = {member.group for member in left(members)}
    if leader is not None:
        groups.add(leader)
    return groups - NEVER - {runner_group}


def read_status(text: str) -> int:
    """What a process holds, in bytes, from what `/proc/<pid>/status` holds: its
    `VmRSS` and its `VmSwap`, each in kB, a line that is missing 0."""
    held = 0
    for line in text.splitlines():
        name, _, value = line.partition(":")
        if name in {"VmRSS", "VmSwap"}:
            number, _, unit = value.strip().partition(" ")
            if number.isdigit() and unit.strip() == "kB":
                held += int(number) * 1024
    return held


class RUsageInfoV0(ctypes.Structure):
    """`struct rusage_info_v0` of macOS's `<sys/resource.h>`."""

    _fields_ = [
        ("ri_uuid", ctypes.c_uint8 * 16),
        ("ri_user_time", ctypes.c_uint64),
        ("ri_system_time", ctypes.c_uint64),
        ("ri_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_interrupt_wkups", ctypes.c_uint64),
        ("ri_pageins", ctypes.c_uint64),
        ("ri_wired_size", ctypes.c_uint64),
        ("ri_resident_size", ctypes.c_uint64),
        ("ri_phys_footprint", ctypes.c_uint64),
        ("ri_proc_start_abstime", ctypes.c_uint64),
        ("ri_proc_exit_abstime", ctypes.c_uint64),
    ]


@functools.cache
def rusage() -> Callable[..., int]:
    """libproc's `proc_pid_rusage`, loaded the first time it is asked for, and only on
    macOS: Linux has no libproc."""
    function = ctypes.CDLL(LIBPROC, use_errno=True).proc_pid_rusage
    function.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(RUsageInfoV0)]
    function.restype = ctypes.c_int
    return function


def footprint(pid: int) -> int:
    """What a process holds on macOS, in bytes: its physical footprint. 0 for one that
    can't be read: gone, or another user's."""
    usage = RUsageInfoV0()
    try:
        if rusage()(pid, RUSAGE_INFO_V0, ctypes.byref(usage)) != 0:
            return 0
    except OSError:
        return 0
    return int(usage.ri_phys_footprint)


def resident(pid: int) -> int:
    """What a process holds on Linux, in bytes: its resident size and its swap. 0 for
    one that can't be read."""
    try:
        text = (PROC / str(pid) / "status").read_bytes().decode(errors="replace")
    except OSError:
        return 0
    return read_status(text)


def holds(pid: int) -> int:
    """What a process holds in memory, in bytes, as the system counts it."""
    return footprint(pid) if sys.platform == "darwin" else resident(pid)


def signalled(group: int, number: int) -> bool:
    """Sends a signal to a process group, 0 to only ask whether it is there. False when
    no process of it is left."""
    try:
        os.killpg(group, number)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # a process of it that this one may not signal is still there
    return True


def waits(within_s: float, every_s: float = 0.05) -> Iterator[None]:
    """Yields at once, and then every `every_s`, until `within_s` has passed."""
    deadline = time.monotonic() + within_s
    while True:
        yield
        if time.monotonic() >= deadline:
            return
        time.sleep(every_s)


@dataclass
class Family:
    """The processes a command started, its own among them, as the looks found them,
    and their ending. The command was started in a session of its own, so that its group
    is never the runner's."""

    process: subprocess.Popen[bytes]
    members: dict[int, Process] = field(init=False)
    """As the last listing that worked showed them; before one did, the command's own
    process, with its group, whose number is its pid, and no start: so that a look that
    works finds what is in its group even when the runner has reaped it by then."""
    seen: bool = False
    """Whether the last look's listing worked."""
    trusted: bool = False
    """Whether the ending may signal the members' groups: a listing of this ending's, or
    of the look just before it, found them. A group number is given to another process
    in time, so none remembered from long ago is signalled."""
    runner: int = field(default_factory=os.getpid)
    runner_group: int = field(default_factory=os.getpgrp)

    def __post_init__(self) -> None:
        pid = self.process.pid
        self.members = {pid: Process(pid, self.runner, pid, zombie=False, start="")}

    def look(self) -> bool:
        """Lists the system's processes and follows the family, and says whether the
        listing worked: when it didn't, the family is as the last one that did found
        it."""
        # Asked before the listing: while the runner hasn't reaped the command, its pid
        # is its own, whatever the listing shows there.
        held = self.process.returncode is None
        try:
            listing = listed()
        except ListingError:
            self.seen = False
            return False
        self.members = followed(
            listing,
            self.members,
            leader=self.process.pid if held else None,
            runner=self.runner,
            runner_group=self.runner_group,
        )
        self.seen = self.trusted = True
        return True

    def holds(self) -> int:
        """What the members hold together, in bytes."""
        return sum(holds(member.pid) for member in left(self.members))

    def groups(self) -> set[int]:
        """The groups the ending signals. When a listing may be trusted, the members'
        groups, and the leader's own while the runner hasn't reaped it: once it has, its
        group only when a member is in it. When none may be, the leader's own alone, as
        before the family was followed."""
        if not self.trusted:
            return groups_of({}, leader=self.process.pid, runner_group=self.runner_group)
        leader = self.process.pid if self.process.returncode is None else None
        return groups_of(self.members, leader=leader, runner_group=self.runner_group)

    def end(self, grace_s: float) -> None:
        """Ends every process of the family: a last look, SIGTERM to every group a member
        is in, then, `grace_s` later, SIGKILL to every group a member is still in, found
        by a look made then; the leader reaped, and a wait, `grace_s` at the most, until
        no member is left (`groups`). When the ending's listing fails, the groups the
        look before found are signalled, if it worked, and else the leader's alone; and
        the wait is for those groups to be empty."""
        self.trusted = self.seen
        self.look()
        groups = self.groups()
        for group in groups:
            signalled(group, signal.SIGTERM)
        if self.gone_within(grace_s, groups):
            self.process.wait()
            return
        self.look()
        groups = self.groups()
        for group in groups:
            signalled(group, signal.SIGKILL)
        self.process.wait()
        self.gone_within(grace_s, groups)

    def gone_within(self, within_s: float, groups: Set[int]) -> bool:
        """Whether no member is left within `within_s`, looked for every
        `ENDING_EVERY_S`; by the groups signalled, `groups`, when the listing fails."""
        for _ in waits(within_s, ENDING_EVERY_S):
            self.process.poll()
            if self.look():
                if not left(self.members):
                    return True
            elif not any(signalled(group, 0) for group in groups):
                return True
        return False
