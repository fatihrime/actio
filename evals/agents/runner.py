"""Runs the coding agents on the eval's tasks, each by its recipe, through the developer
gateway of a running stack, and reads each task's result from the files the agent left.

    uv run python -m evals.agents [--model NAME] [--agent NAME ...] [--task NAME ...]

For each agent and each task: a temporary folder, with a home of the agent's own for the
task, a folder of two wrappers, `python3` and `python`, that run the interpreter the
eval runs on, and the work folder, a fresh git repository with the task's files
committed. The home has a `.zprofile` and a `.profile` that put the wrappers first again
for a login shell, whose system profile puts the system's folders first. The agent is
started there by its recipe (`evals.agents.recipes`), in a session, and so a process
group, of its own, with stdin closed, its output into a file, and an environment of
nothing but its home, PATH with the wrappers first and without what lies under the
repository, TERM, BROWSER=echo and its own variables: nothing it is handed names a path
under the repository's root. Then the task's hidden tests, which were nowhere under the
temporary folder until then, are copied into the work folder and run there, on the
eval's own interpreter: the task passed when every one of them ran and passed, and one
at least ran. The agent's exit status, its output and what its model said decide
nothing.

Every command the runner starts so, an agent, a command its recipe runs first, an
agent's `--version` and the hidden tests' run, is bounded three ways. Its family is
ended at its end: every half second the system's processes are listed, and those the
command started are followed, by parent and by process group, whatever session or group
they are in (`evals.agents.processes`), and when the command ends by itself, at its
time limit, `--limit` for an agent, or at a signal, every one of them is ended, SIGTERM
and then SIGKILL to what is left. A process whose parent ended before any look saw it,
in a group no look saw a process of, is out of reach. Its processes may hold `--memory`
megabytes together: over that, at a look, the command is ended as at its time limit,
and recorded as ended by `memory`; macOS takes no limit on a process's memory, so the
runner watches it itself. And every process it starts has the CPU time of its time
limit, by the kernel's own limit, which the eval's own interpreter sets before it
becomes the command, and which each process inherits, whatever its group, and can't
raise: the bound for a process no look saw. On macOS it ends a process by SIGXCPU,
which a process may ignore.

What a task cost is the gateway's own count: the difference of what `GET /api/key` says
the key spent before the agent started and after it ended, read again until two reads
a second apart agree, since the key's row is written a moment after an answer ends.

Before the first task, the system's processes are listed once, the gateway is asked for
its models, and the model one short question, so that a local model is loaded before
the first task is timed: a listing that fails, a key the gateway refuses, a model it
doesn't offer, and a model that doesn't answer each end the run in one line, with
nothing else asked and no agent started.

The key, from ACTIO_API_KEY, is never printed nor written: a kept output and a kept work
folder have `act_…` in its place.

SIGINT, SIGTERM and SIGHUP end a run alike: the agent's family is ended, the task's
temporary folder removed, kept first under `--keep` as any task's is, and no more
results are written. An ending runs to its end
whatever arrives meanwhile, and no signal is blocked. One that was ignored when the run
began, as `nohup` ignores SIGHUP, stays ignored.

Exit status: 0 when the run went to its end, whatever the tasks' results; 1 when it
couldn't start or go on, as above, or an agent named isn't on PATH, or a command its
recipe runs before each task failed; 2 for arguments that can't be read; 128 and the
signal's number for a run a signal ended, 130 for Ctrl-C.
"""

import argparse
import errno
import json
import math
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import IO, Any, TextIO
from urllib.parse import urlsplit

import httpx2
from evals.agents import processes, results
from evals.agents.recipes import AGENTS, Agent, Recipe, Run, Setting
from scripts import preflight

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
"""The repository's root: nothing an agent is handed names a path under it, from which
the hidden tests would be a step away."""
INTERPRETER = os.path.realpath(sys.executable)
"""The interpreter the eval runs on, itself, outside the virtual environment `uv run`
starts it from, which lies in the repository: the tasks and their tests need the
standard library alone. Where even its real path is under the repository, as in a
virtual environment made with copies, there is nothing to do about it, and it stays."""
TASKS = HERE / "tasks"
RESULTS = HERE / "results"
"""Where the results files are written, and `RESULTS.md` beside this folder."""
TABLE_NAME = "RESULTS.md"

KEY_VARIABLE = "ACTIO_API_KEY"
KEY_SHOWN = "act_…"
"""What stands in a kept output, and in a kept work folder, in the key's place."""
GATEWAY = "http://localhost:8080"
"""The stack's one entry point, as `make up` and `make dev` serve it."""
LIMIT_S = 300.0
MEMORY_MB = 2048
"""What a task's processes may hold together, unless `--memory` says otherwise. The
agents with what they started held 110 to 330 MB on the shipped model, and the tasks
are a few small files: a machine of 8 GB that runs the stack and a model too survives
it."""
MEGABYTE = 1_048_576
WHOLE_FROM = 32_768
"""The smallest window the whole recipes are chosen for. Claude Code's whole first
request was some 18,500 tokens: in a smaller window, less than half of it would be left
for the task."""

QUESTION = "Reply with the word OK."
QUESTION_TOKENS = 16
CONNECT_S = 5.0
REQUEST_S = 30.0
QUESTION_S = 120.0
"""How long the model has for the first question, which may load it first."""

TERM = "xterm-256color"
GIT_NAME = "Actio eval"
GIT_EMAIL = "eval@example.com"
VERSION_SHOWN_AT_MOST = 60
HIDDEN_PREFIX = "test_hidden_"
POLL_S = 0.1
"""How often a wait for a process looks whether a signal of `STOPPING` has come."""
FOLLOW_EVERY_S = 0.5
# Run by the eval's own interpreter, isolated and without `site`, with the CPU seconds,
# the pipe's end for a failure, the names of the environment's variables joined by `=`,
# which no name holds, the value of LC_CTYPE when it is among them, the command's path
# and the command. Sets the limit, which every process the command starts inherits, and
# becomes the command, `execve` keeping the pid. A limit it can't set, under a lower one
# the runner has, is said in the output, and the command runs all the same, under that
# one. The values come by inheritance, never as arguments, a key among them, and only
# what was given is handed on: Python sets LC_CTYPE for itself in a process without a
# locale, and over one that names the C locale. The signals Python ignores for itself,
# which an ignored signal stays across `execve`, are set back first, as `subprocess` sets
# them back for what it starts. A failed `execve` is written to the pipe, whose end an
# `execve` that works closes, as `subprocess` does it.
LIMITED = """\
import os, resource, signal, sys
seconds, said, names, ctype, path, *command = sys.argv[1:]
try:
    resource.setrlimit(resource.RLIMIT_CPU, (int(seconds), int(seconds)))
except (ValueError, OSError) as error:
    sys.stderr.write(f"The CPU time couldn't be limited to {seconds} s: {error}\\n")
    sys.stderr.flush()
for name in ("SIGPIPE", "SIGXFZ", "SIGXFSZ"):
    if hasattr(signal, name):
        signal.signal(getattr(signal, name), signal.SIG_DFL)
kept = set(names.split("="))
env = {name: value for name, value in os.environ.items() if name in kept}
if "LC_CTYPE" in kept:
    env["LC_CTYPE"] = ctype
os.set_inheritable(int(said), False)
try:
    os.execve(path, command, env)
except OSError as error:
    os.write(int(said), (error.strerror or str(error)).encode())
    os._exit(127)
"""
PROFILES = (".zprofile", ".profile")
"""What a login zsh reads after `/etc/zprofile`, and a login bash or sh after
`/etc/profile`, in a task's home."""

# Runs a task's tests in the work folder, on the eval's interpreter, isolated (`-I`), so
# that nothing of the folder is imported before the folder is put first on the path, the
# test runner itself and what it reads above all, and with its bytecode kept elsewhere
# (`-X pycache_prefix`), so that none an agent's run left in `__pycache__` is read in the
# place of a file it rewrote. Writes how many ran, and how many of those didn't pass, a
# test with several failed parts once, into the file it is named.
CHECK = """\
import json, os, sys, unittest
result, *names = sys.argv[1:]
sys.path.insert(0, os.getcwd())
suite = unittest.defaultTestLoader.loadTestsFromNames(names)
outcome = unittest.TextTestRunner(stream=sys.stderr, verbosity=2).run(suite)
tests = [test for test, _ in outcome.failures + outcome.errors + outcome.skipped]
tests += [test for test, _ in outcome.expectedFailures] + outcome.unexpectedSuccesses
failed = {getattr(test, "test_case", test).id() for test in tests}
with open(result, "w", encoding="utf-8") as file:
    json.dump({"ran": outcome.testsRun, "failed": len(failed)}, file)
"""


class EvalError(Exception):
    """What ends a run before its end: one line, said as it is."""


STOPPING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
"""The signals that end a run as Ctrl-C does: a closed terminal sends SIGHUP, `kill`
SIGTERM."""


class StoppedError(BaseException):
    """One of `STOPPING`, raised where the run is, so that every command's family is
    ended and every temporary folder removed on the way out. Not an `Exception`, so that
    nothing that catches those takes it."""

    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


@dataclass
class Stop:
    """What the handler of `STOPPING` knows: how deep `held_back` is, and the signal that
    stops the run, once one came."""

    held: int = 0
    number: int | None = None
    raised: bool = False


STOP = Stop()
"""The process's own: signals are handled in its main thread, where the run is."""


def stopped(number: int, _frame: FrameType | None) -> None:
    """The handler of `STOPPING`, which `main` installs. The first signal decides: it
    raises `StoppedError` where the run is, or, while `held_back` holds, is kept until
    the outermost one ends. A later one changes nothing, so that it can't cut short an
    ending the first one began. No signal is ever blocked: a mask would be inherited by
    every process the eval starts, and an agent would never hear its SIGTERM."""
    if STOP.number is not None:
        return
    STOP.number = number
    if STOP.held == 0:
        STOP.raised = True
        raise StoppedError(number)


@contextmanager
def held_back() -> Iterator[None]:
    """Keeps a signal of `STOPPING` from being raised while an ending runs, so that it
    runs to its end, and raises it once the outermost of these ends. Python waits on
    after a signal that was handled, so the ending's waits are kept whole."""
    STOP.held += 1
    try:
        yield
    finally:
        STOP.held -= 1
        if STOP.held == 0 and STOP.number is not None and not STOP.raised:
            STOP.raised = True
            raise StoppedError(STOP.number)


@dataclass(frozen=True)
class Timing:
    """How long each wait of a run is. The tests shorten them."""

    settle_every_s: float = 1.0
    """Two reads of what the key spent this far apart that agree end the reading."""
    settle_within_s: float = 10.0
    """... and so does this, after the first read."""
    grace_s: float = 3.0
    """From SIGTERM to SIGKILL, for a command's processes."""
    follow_every_s: float = FOLLOW_EVERY_S
    """How often the processes of a command that runs are listed, those it started
    followed, and what they hold added up. A listing costs some 30 ms."""
    version_s: float = 30.0
    setup_s: float = 60.0
    """For git's commands in the work folder, and a recipe's commands before a task."""
    hidden_s: float = 60.0
    question_s: float = QUESTION_S


TIMING = Timing()


@dataclass(frozen=True)
class Task:
    """A task: a folder of `tasks/`, with `task.toml`, `repo/`, `hidden/` and
    `solution/`."""

    name: str
    about: str
    prompt: str
    files: tuple[str, ...]
    folder: Path

    @property
    def repo(self) -> Path:
        return self.folder / "repo"

    @property
    def solution(self) -> Path:
        return self.folder / "solution"

    def hidden(self) -> list[Path]:
        """Its hidden tests, in the order of their names."""
        return sorted((self.folder / "hidden").glob(f"{HIDDEN_PREFIX}*.py"))


def read_task(folder: Path) -> Task:
    """A task, from its folder, or the failure its one line is."""
    try:
        with (folder / "task.toml").open("rb") as file:
            said = tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise EvalError(f"tasks/{folder.name}/task.toml can't be read: {error}") from None
    about, prompt, files = said.get("about"), said.get("prompt"), said.get("files")
    if (
        not isinstance(about, str)
        or not isinstance(prompt, str)
        or not isinstance(files, list)
        or not all(isinstance(name, str) for name in files)
    ):
        raise EvalError(
            f"tasks/{folder.name}/task.toml needs `about` and `prompt`, each a text, and"
            " `files`, a list of texts"
        )
    return Task(folder.name, about.strip(), prompt.strip(), tuple(files), folder)


def read_tasks(folder: Path) -> list[Task]:
    """Every task of the folder, in the order of their names."""
    found = [read_task(each) for each in sorted(folder.iterdir()) if each.is_dir()]
    if not found:
        raise EvalError(f"{folder} holds no task")
    return found


@dataclass(frozen=True)
class Checked:
    """What a run of tests found: how many ran, and how many of those didn't pass."""

    ran: int
    failed: int

    @property
    def passed(self) -> bool:
        return self.ran > 0 and self.failed == 0


@dataclass(frozen=True)
class Ended:
    """How a process ended: its status, or None when the runner ended it, at its time
    limit or for what its processes held, and when."""

    status: int | None
    seconds: float
    memory: bool = False
    """Whether the runner ended it for what its processes held, over `--memory`."""

    @property
    def said(self) -> str:
        if self.memory:
            return "memory"
        if self.status is None:
            return "timeout"
        if self.status < 0:
            return f"signal {-self.status}"
        return f"exit {self.status}"


@dataclass(frozen=True)
class Spent:
    """What `GET /api/key` says the key has spent so far."""

    credits: int
    requests: int


# --- Processes -------------------------------------------------------------------------


def bounded(
    command: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    out: IO[bytes],
    limit_s: float,
    grace_s: float,
    follow_every_s: float = FOLLOW_EVERY_S,
    memory_mb: int = MEMORY_MB,
    cpu_s: int | None = None,
) -> Ended:
    """Runs a command in a session of its own, and so a process group of its own, its
    stdin closed and its output into `out`, for `limit_s` at the most, or until a signal
    of `STOPPING` comes, or until the processes it started hold more than `memory_mb`
    megabytes together, and then ends its family, every process it started whatever its
    group, whether it ended by itself or not, and however this ends. Every process it
    starts has `cpu_s` seconds of CPU time, `limit_s` rounded up unless given.

    All of it under `held_back`, so that no signal is raised between the start and the
    ending: one that comes while the command runs ends the wait (`waited`), the family
    is ended, and the signal is raised then."""
    out.flush()
    began = time.monotonic()
    with held_back():
        if STOP.number is not None:
            # A stop that was raised and lost on its way out, as one raised inside a
            # finalizer is: nothing more is started, and it is raised again here.
            raise StoppedError(STOP.number)
        cpu = cpu_seconds(limit_s) if cpu_s is None else cpu_s
        process = started(command, cwd=cwd, env=env, out=out, cpu_s=cpu)
        family = processes.Family(process)
        try:
            status, memory = waited(
                process,
                limit_s,
                family,
                every_s=follow_every_s,
                memory_bytes=memory_mb * MEGABYTE,
            )
        finally:
            seconds = time.monotonic() - began
            family.end(grace_s)
    return Ended(status, seconds, memory)


def cpu_seconds(limit_s: float) -> int:
    """A time limit as the limit on CPU time takes it: whole seconds, rounded up, one at
    least."""
    return max(1, math.ceil(limit_s))


STANDARD_BELOW = 3
"""The numbers of a process's standard input, output and errors are below this."""


def failure_pipe() -> tuple[int, int]:
    """A pipe for what a launcher couldn't execute: its reading end, and its writing end,
    which is never one of the standard three. Under a runner started with one of those
    closed, a pipe's end is given its number, and `Popen` puts the command's own output
    there in the launcher: the failure would be written into the output, and the command
    would run without its errors' stream. `subprocess` keeps its own such pipe's end
    above them the same way."""
    reading, writing = os.pipe()
    low: list[int] = []
    try:
        while writing < STANDARD_BELOW:
            low.append(writing)
            writing = os.dup(writing)
    except OSError:
        # No number left: nothing of the pipe stays open.
        for number in (reading, *low):
            os.close(number)
        raise
    for number in low:
        os.close(number)
    return reading, writing


def waited(
    process: subprocess.Popen[bytes],
    limit_s: float,
    family: processes.Family,
    *,
    every_s: float,
    memory_bytes: int,
) -> tuple[int | None, bool]:
    """The process's status once it ends, or None at `limit_s`, once a signal of
    `STOPPING` has come, which is looked for every `POLL_S`, or once its family holds
    more than `memory_bytes`, which is looked for at once and then every `every_s`; and
    whether it was the memory. A look whose listing failed concludes nothing."""
    deadline = time.monotonic() + limit_s
    look_at = time.monotonic()
    while STOP.number is None:
        if time.monotonic() >= look_at:
            if family.look() and family.holds() > memory_bytes:
                return None, True
            look_at = time.monotonic() + every_s
        now = time.monotonic()
        if now >= deadline:
            return None, False
        try:
            wait_s = max(0.0, min(deadline - now, look_at - now, POLL_S))
            return process.wait(timeout=wait_s), False
        except subprocess.TimeoutExpired:
            continue
    return None, False


def started(
    command: Sequence[str], *, cwd: Path, env: Mapping[str, str], out: IO[bytes], cpu_s: int
) -> subprocess.Popen[bytes]:
    """A command started in a session of its own, with `cpu_s` seconds of CPU time for it
    and for every process it starts, and the environment `env`, nothing more, or the
    failure its one line is. The limit is set by the eval's own interpreter, which then
    becomes the command (`LIMITED`): not by `preexec_fn`, which Python's documentation
    calls unsafe in a process with threads, and the tests' process has the stand-in
    gateway's; and not by a shell, which adds to the environment, and whose `ulimit` is
    the shell's own. The command is looked up first on the PATH it is given, as
    `subprocess` looks it up; one that isn't there is refused before anything is
    started, and one that can't be executed is said through a pipe, which reads to its
    end once the command runs or the launcher has ended."""
    found = shutil.which(command[0], path=env.get("PATH", os.defpath))
    if found is None:
        raise EvalError(f"{command[0]} can't be started: {os.strerror(errno.ENOENT)}")
    try:
        reading, writing = failure_pipe()
    except OSError as error:
        raise EvalError(f"{command[0]} can't be started: {error.strerror}") from None
    try:
        try:
            process = subprocess.Popen(  # noqa: S603 - an agent's recipe, or the eval's own
                [
                    *(INTERPRETER, "-I", "-S", "-c", LIMITED, str(cpu_s), str(writing)),
                    *("=".join(env), env.get("LC_CTYPE", ""), str(Path(found).absolute())),
                    *command,
                ],
                cwd=cwd,
                env=dict(env),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                pass_fds=(writing,),
            )
        except OSError as error:
            raise EvalError(f"{command[0]} can't be started: {error.strerror}") from None
        finally:
            os.close(writing)
        said = b""
        while chunk := os.read(reading, 4096):
            said += chunk
    finally:
        os.close(reading)
    if said:
        process.wait()
        words = preflight.plain(said.decode(errors="replace"))
        raise EvalError(f"{command[0]} can't be started: {words}")
    return process


# --- The gateway -----------------------------------------------------------------------


class Gateway:
    """The developer gateway, asked with the key."""

    def __init__(self, base: str, key: str, timing: Timing) -> None:
        self.base = base
        self.key = key
        self.timing = timing
        # Never through a proxy the environment names: the key goes to the gateway alone.
        self.client = httpx2.Client(
            base_url=base,
            headers={"Authorization": f"Bearer {key}"},
            timeout=httpx2.Timeout(REQUEST_S, connect=CONNECT_S),
            follow_redirects=False,
            trust_env=False,
        )

    def close(self) -> None:
        self.client.close()

    def call(
        self, method: str, path: str, *, body: Any = None, timeout_s: float = REQUEST_S
    ) -> httpx2.Response:
        """One request, whatever it is answered with, or the failure its one line is."""
        try:
            return self.client.request(
                method,
                path,
                json=body,
                timeout=httpx2.Timeout(timeout_s, connect=CONNECT_S),
            )
        except httpx2.ConnectError:
            raise EvalError(
                f"Nothing answers at {self.base}: start the stack with `make up` or"
                " `make dev`, or name its address with --gateway."
            ) from None
        except httpx2.TimeoutException:
            raise EvalError(
                f"The gateway didn't answer {method} {path} within {timeout_s:g} s."
            ) from None
        except httpx2.HTTPError as error:
            raise EvalError(
                f"The gateway's answer to {method} {path} can't be read ({type(error).__name__})."
            ) from None

    def said(self, response: httpx2.Response) -> str:
        """An answer's status and the gateway's words, in one line."""
        status = (
            f"HTTP {response.status_code} {httpx2.codes.get_reason_phrase(response.status_code)}"
        )
        try:
            body = response.json()
        except ValueError:
            body = None
        words: Any = None
        if isinstance(body, dict):
            error = body.get("error")
            words = error.get("message") if isinstance(error, dict) else body.get("detail")
        if isinstance(words, str) and (shown := preflight.printable(words, self.key)):
            return f"{status.rstrip()}: {shown}"
        return status.rstrip()

    def models(self) -> list[str]:
        """The names of the models the gateway offers the key."""
        response = self.call("GET", "/v1/models")
        if response.status_code == 401:
            raise EvalError(f"The gateway refused the key in {KEY_VARIABLE}: {self.said(response)}")
        if response.status_code != 200:
            raise EvalError(f"The gateway didn't list its models: {self.said(response)}")
        try:
            listed = response.json()["data"]
            return [str(model["id"]) for model in listed]
        except (ValueError, KeyError, TypeError):
            raise EvalError("The gateway's list of models can't be read.") from None

    def ask(self, model: str) -> float:
        """Asks the model one short question, and says how long the answer took."""
        began = time.monotonic()
        response = self.call(
            "POST",
            "/v1/chat/completions",
            body={
                "model": model,
                "messages": [{"role": "user", "content": QUESTION}],
                "max_tokens": QUESTION_TOKENS,
            },
            timeout_s=self.timing.question_s,
        )
        if response.status_code != 200:
            raise EvalError(f"{model} didn't answer the first question: {self.said(response)}")
        return time.monotonic() - began

    def spent(self) -> Spent:
        """What the key has spent so far, as the gateway counted it."""
        response = self.call("GET", "/api/key")
        if response.status_code != 200:
            raise EvalError(f"The gateway didn't say what the key spent: {self.said(response)}")
        try:
            said = response.json()["spent"]
            credits, requests = said["credits"], said["requests"]
        except (ValueError, KeyError, TypeError):
            raise EvalError("What the gateway said the key spent can't be read.") from None
        if type(credits) is not int or type(requests) is not int:
            raise EvalError("What the gateway said the key spent can't be read.")
        return Spent(credits, requests)

    def settled(self) -> Spent:
        """What the key has spent, read again until two reads `settle_every_s` apart
        agree, or `settle_within_s` has passed: the key's row is written when an answer
        is counted, a moment after the answer ends."""
        last = self.spent()
        deadline = time.monotonic() + self.timing.settle_within_s
        while time.monotonic() < deadline:
            time.sleep(self.timing.settle_every_s)
            now = self.spent()
            if now == last:
                break
            last = now
        return last


# --- A task's folder -------------------------------------------------------------------


def outside_repository(path: str) -> str:
    """The runner's PATH as the agents get it, and find their commands on: without the
    entries that lie under the repository's root, resolved, such as the virtual
    environment's `bin` that `uv run` puts first, and without empty ones."""
    return os.pathsep.join(
        entry
        for entry in path.split(os.pathsep)
        if entry and not Path(entry).resolve().is_relative_to(ROOT)
    )


def clean(home: Path, wrappers: Path, path: str) -> dict[str, str]:
    """The environment every agent gets, and nothing else of the runner's own: its
    home, PATH with the wrappers first, then `path`, a terminal's type, and a browser
    that only prints an address."""
    return {
        "HOME": str(home),
        "PATH": os.pathsep.join([str(wrappers), path]) if path else str(wrappers),
        "TERM": TERM,
        "BROWSER": "echo",
    }


def wrapped(folder: Path) -> Path:
    """A folder of `python3` and `python`, each running the interpreter the eval runs
    on, `INTERPRETER`, so that a model's own check and the eval's run on the same
    Python."""
    folder.mkdir()
    for name in ("python3", "python"):
        wrapper = folder / name
        wrapper.write_text(f'#!/bin/sh\nexec {shlex.quote(INTERPRETER)} "$@"\n')
        wrapper.chmod(0o755)
    return folder


def profiled(home: Path, wrappers: Path) -> None:
    """Writes `PROFILES` into a task's home, each putting the wrappers first on PATH
    again. A login shell's system profile rebuilds PATH with the system's folders first,
    `path_helper` on macOS and Debian's `/etc/profile` too, and Codex runs a model's
    command in a login zsh, Continue's `cn` in a login bash: without these, `python3`
    there is the machine's own."""
    for name in PROFILES:
        (home / name).write_text(
            f'PATH={shlex.quote(str(wrappers))}:"$PATH"\nexport PATH\n', encoding="utf-8"
        )


def committed(work: Path, env: Mapping[str, str], timing: Timing) -> None:
    """Makes the work folder a git repository with its files committed, its author
    set in the repository's own config."""
    steps = (
        ("init", "--quiet", "--initial-branch=main"),
        ("config", "user.name", GIT_NAME),
        ("config", "user.email", GIT_EMAIL),
        ("add", "--all"),
        ("commit", "--quiet", "--message", "The task as given"),
    )
    for step in steps:
        try:
            done = subprocess.run(  # noqa: S603 - git, with the eval's own arguments
                ["git", *step],  # noqa: S607 - git as the PATH finds it
                cwd=work,
                env=dict(env),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timing.setup_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise EvalError(f"git {step[0]} failed in a work folder: {error}") from None
        if done.returncode != 0:
            said = preflight.plain(done.stderr.decode(errors="replace"))
            raise EvalError(f"git {step[0]} failed in a work folder: {said}")


def own_files(folder: Path) -> dict[str, bytes]:
    """The files of a folder, by their paths from it, with what they hold: but for
    files and folders whose names begin with a dot, an agent's own and git's, and
    Python's caches."""
    found: dict[str, bytes] = {}
    for root, folders, files in os.walk(folder):
        folders[:] = [
            name for name in folders if not name.startswith(".") and name != "__pycache__"
        ]
        for name in files:
            if name.startswith(".") or name.endswith(".pyc"):
                continue
            path = Path(root) / name
            if not path.is_file():
                # A named pipe or the like, whose reading would wait for ever.
                found[path.relative_to(folder).as_posix()] = b"\0not a file"
                continue
            try:
                found[path.relative_to(folder).as_posix()] = path.read_bytes()
            except OSError:
                found[path.relative_to(folder).as_posix()] = b"\0unreadable"
    return found


def checked(
    folder: Path,
    modules: Sequence[str],
    *,
    env: Mapping[str, str],
    out: IO[bytes],
    timing: Timing,
    memory_mb: int = MEMORY_MB,
) -> Checked:
    """Runs the test modules of a folder on the eval's interpreter, in the folder, and
    says what they found. Tests that didn't run to their end, at their time limit or
    over `memory_mb`, ran none. Under `held_back`, so that a signal raised once the check
    has ended leaves no scratch folder."""
    with held_back(), tempfile.TemporaryDirectory(prefix="actio-eval-check-") as scratch:
        result = Path(scratch) / "checked.json"
        cache = Path(scratch) / "pycache"
        bounded(
            [
                INTERPRETER,
                "-I",
                "-X",
                f"pycache_prefix={cache}",
                "-c",
                CHECK,
                str(result),
                *modules,
            ],
            cwd=folder,
            env=env,
            out=out,
            limit_s=timing.hidden_s,
            grace_s=timing.grace_s,
            follow_every_s=timing.follow_every_s,
            memory_mb=memory_mb,
        )
        try:
            said = json.loads(result.read_text(encoding="utf-8"))
            return Checked(int(said["ran"]), int(said["failed"]))
        except (OSError, ValueError, KeyError, TypeError):
            return Checked(0, 0)


def hidden_checked(
    task: Task,
    work: Path,
    *,
    env: Mapping[str, str],
    out: IO[bytes],
    timing: Timing,
    memory_mb: int = MEMORY_MB,
) -> Checked:
    """Copies a task's hidden tests into the work folder, and runs them there: the
    task's result. Whatever the agent left at a hidden test's name is taken away first,
    so that a link there isn't written through, and a work folder the agent took away is
    made again, empty."""
    hidden = task.hidden()
    work.mkdir(parents=True, exist_ok=True)
    for test in hidden:
        there = work / test.name
        if there.is_dir() and not there.is_symlink():
            shutil.rmtree(there)
        else:
            there.unlink(missing_ok=True)
        shutil.copyfile(test, there)
    return checked(
        work, [test.stem for test in hidden], env=env, out=out, timing=timing, memory_mb=memory_mb
    )


# --- A run -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Options:
    """What the command line asks."""

    model: str | None
    models_file: Path | None
    recipe: Recipe | None
    agents: list[str]
    tasks: list[str]
    limit_s: float
    memory_mb: int
    pause_s: float
    keep: Path | None
    note: str | None
    results: Path
    gateway: str
    table: bool


def seconds(text: str, *, least: float) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is no number of seconds") from None
    if not value >= least or value == float("inf"):
        raise argparse.ArgumentTypeError(f"{text!r} is less than {least:g} seconds")
    return value


def megabytes(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is no whole number of megabytes") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is less than 1 megabyte")
    return value


def address(text: str) -> str:
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.path not in {"", "/"}:
        raise argparse.ArgumentTypeError(
            f"{text!r} is no address of a stack: write it as http://localhost:8080"
        )
    if parts.query or parts.fragment:
        raise argparse.ArgumentTypeError(f"{text!r} has more than a scheme, a host and a port")
    return text.rstrip("/")


def chosen(arguments: Sequence[str], agents: Sequence[Agent], tasks: Sequence[Task]) -> Options:
    """What the arguments ask. argparse ends the process with status 2 for arguments it
    can't read."""
    parser = argparse.ArgumentParser(
        prog="python -m evals.agents",
        description=(
            "Runs each coding agent on PATH by its recipe in docs/guides/coding-agents.md,\n"
            "through the developer gateway of the running stack, on the eval's tasks, one\n"
            "attempt a task, and reads each task's result from the files the agent left, by\n"
            "the task's hidden tests. What a task cost is the gateway's own count.\n\n"
            "The agents run without a question: commands a model writes run on this machine,\n"
            "in a temporary folder, with the permissions each recipe gives its agent. Every\n"
            "process a task starts is ended at the task's end, whatever its group, and\n"
            "bounded in memory (--memory) and in CPU time, its --limit."
        ),
        epilog=(
            f"The key is read from {KEY_VARIABLE}: an API key of an account on the plan dev,\n"
            'made as docs/getting-started.md says under "API keys". Every answer counts\n'
            "against its account's usage limits.\n\n"
            "The models file is read as `make preflight` reads it: the one --models-file\n"
            f"names, or else {preflight.MODELS_FILE_VARIABLE}, or else"
            f" {preflight.DEFAULT_MODELS_FILE}. A model whose\n"
            f"window is under {WHOLE_FROM:,} tokens is run by the small-window recipes, any"
            " other by\nthe whole ones.\n\n"
            "A run of every task writes the model's results file, in the place of the blocks\n"
            "of the agents it ran, and the table, RESULTS.md beside the results folder. A run\n"
            "of some tasks only prints.\n\n"
            "agents, in the recipes page's order:\n"
            + "".join(f"  {agent.name:<8} {agent.title}\n" for agent in agents)
            + "\ntasks:\n"
            + "".join(f"  {task.name:<18} {task.about}\n" for task in tasks)
            + "\nexamples:\n"
            "  make eval-agents\n"
            '  make eval-agents args="--agent aider --agent codex"\n'
            '  make eval-agents args="--model gemini-lite --agent codex --pause 60"\n'
            '  make eval-agents args="--task slug --keep /tmp/eval-look"\n'
            "  make eval-agents args=--table\n\n"
            "Exit status: 0 when the run went to its end, whatever the tasks' results, 1 when\n"
            "it couldn't start or go on, 2 for arguments that can't be read."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--model",
        metavar="NAME",
        help="the model to run on: the models file's default unless given",
    )
    parser.add_argument(
        "--models-file",
        type=Path,
        metavar="PATH",
        help=f"the models file the stack reads, in the place of {preflight.MODELS_FILE_VARIABLE}'s",
    )
    parser.add_argument(
        "--recipe",
        choices=("small", "whole"),
        help="the small-window recipes or the whole ones, whatever the model's window",
    )
    parser.add_argument(
        "--agent",
        action="append",
        default=[],
        choices=[agent.name for agent in agents],
        metavar="NAME",
        help="an agent to run, again for another: every one on PATH unless given",
    )
    parser.add_argument(
        "--task",
        action="append",
        default=[],
        choices=[task.name for task in tasks],
        metavar="NAME",
        help="a task to run, again for another: every task unless given, and then no"
        " results are written",
    )
    parser.add_argument(
        "--limit",
        type=lambda text: seconds(text, least=1e-3),
        default=LIMIT_S,
        metavar="SECONDS",
        help=f"how long an agent has for a task (default: {LIMIT_S:g})",
    )
    parser.add_argument(
        "--memory",
        type=megabytes,
        default=MEMORY_MB,
        metavar="MEGABYTES",
        help="how much memory the processes of a task may hold together; over it, the task"
        f" is ended (default: {MEMORY_MB})",
    )
    parser.add_argument(
        "--pause",
        type=lambda text: seconds(text, least=0),
        default=0.0,
        metavar="SECONDS",
        help="how long to wait between two tasks, for a provider's limit of a minute (default: 0)",
    )
    parser.add_argument(
        "--keep",
        type=Path,
        metavar="DIR",
        help="keep each task's work folder and the agent's output under DIR, the key replaced",
    )
    parser.add_argument(
        "--note", metavar="TEXT", help="what the machine is, in your words, kept with the results"
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=RESULTS,
        metavar="DIR",
        help=f"the folder of the results files, with {TABLE_NAME} beside it",
    )
    parser.add_argument(
        "--gateway",
        type=address,
        default=GATEWAY,
        metavar="URL",
        help=f"the stack's address (default: {GATEWAY})",
    )
    parser.add_argument(
        "--table",
        action="store_true",
        help=f"write {TABLE_NAME} from the results files, and run nothing",
    )
    parsed = parser.parse_args(arguments)
    return Options(
        model=parsed.model,
        models_file=parsed.models_file,
        recipe=parsed.recipe,
        agents=list(dict.fromkeys(parsed.agent)),
        tasks=list(dict.fromkeys(parsed.task)),
        limit_s=parsed.limit,
        memory_mb=parsed.memory,
        pause_s=parsed.pause,
        keep=parsed.keep,
        note=preflight.plain(parsed.note) if parsed.note else None,
        results=parsed.results,
        gateway=parsed.gateway,
        table=parsed.table,
    )


def recipe_for(window: int) -> Recipe:
    """The recipes a model is run by, by its window."""
    return "small" if window < WHOLE_FROM else "whole"


def shown(path: Path) -> str:
    """A path as it is printed: from the folder the eval runs in, when it is under it."""
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


def number(value: float) -> int | float:
    """Seconds as a results file keeps them: whole ones without a fraction."""
    return int(value) if float(value).is_integer() else value


def now_utc() -> datetime:
    return datetime.now(UTC)


def kept_without(folder: Path, key: str) -> None:
    """Puts `KEY_SHOWN` in the key's place in every file under `folder`."""
    secret, stand_in = key.encode(), KEY_SHOWN.encode()
    for root, _, files in os.walk(folder):
        for name in files:
            path = Path(root) / name
            if path.is_symlink() or not path.is_file():
                continue
            held = path.read_bytes()
            if secret in held:
                path.write_bytes(held.replace(secret, stand_in))


@dataclass
class Eval:
    """One run of the eval: its model, its agents and tasks, and where it reports."""

    out: TextIO
    gateway: Gateway
    key: str = field(repr=False)
    model: str
    window: int
    recipe: Recipe
    tasks: list[Task]
    options: Options
    timing: Timing
    path: str
    """The runner's PATH, which the agents get after the wrappers."""
    scratch: Path | None
    stamp: str
    began: bool = False
    """Whether a task has been run, so that the next one waits `--pause` first."""
    folders: list[Path] = field(default_factory=list)
    """The tasks' temporary folders that aren't removed yet."""

    def say(self, line: str = "") -> None:
        self.out.write(f"{line}\n")
        self.out.flush()

    def version_of(self, agent: Agent) -> str:
        """The agent's version, as `--version` prints it in the clean environment, with
        a home of its own: the last line it printed, or `unknown`. Under `held_back`, so
        that a signal raised once it has ended leaves no folder."""
        with (
            held_back(),
            tempfile.TemporaryDirectory(
                prefix="actio-eval-version-", dir=self.scratch, ignore_cleanup_errors=True
            ) as folder,
        ):
            home = Path(folder) / "home"
            home.mkdir()
            env = clean(home, wrapped(Path(folder) / "bin"), self.path)
            said = Path(folder) / "version.txt"
            with said.open("ab") as out:
                ended = bounded(
                    [agent.name, "--version"],
                    cwd=home,
                    env=env,
                    out=out,
                    limit_s=self.timing.version_s,
                    grace_s=self.timing.grace_s,
                    follow_every_s=self.timing.follow_every_s,
                    memory_mb=self.options.memory_mb,
                )
            lines = [
                preflight.plain(line)
                for line in said.read_text(encoding="utf-8", errors="replace").splitlines()
            ]
            lines = [line for line in lines if line]
        if ended.status != 0 or not lines:
            return "unknown"
        # No key can be in it: the question is asked without the agent's own variables.
        version = lines[-1]
        if len(version) > VERSION_SHOWN_AT_MOST:
            return version[: VERSION_SHOWN_AT_MOST - 1] + "…"
        return version

    def run_agent(self, agent: Agent) -> results.Block:
        """Runs one agent on every task of the run, and says how each went."""
        version = self.version_of(agent)
        self.say(f"\n{agent.name}: {version}")
        run_at = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = []
        for task in self.tasks:
            if self.began and self.options.pause_s:
                self.say(f"  (waiting {self.options.pause_s:g} s)")
                time.sleep(self.options.pause_s)
            self.began = True
            runs.append(self.run_task(agent, task))
        passed = sum(1 for run in runs if run["passed"])
        self.say(f"  {passed} of {len(runs)} passed.")
        return {
            "version": version,
            "recipe": self.recipe,
            "run_at": run_at,
            "limit_s": number(self.options.limit_s),
            "memory_mb": self.options.memory_mb,
            "pause_s": number(self.options.pause_s),
            "note": self.options.note,
            "system": platform.system(),
            "machine": platform.machine(),
            "runs": runs,
        }

    def run_task(self, agent: Agent, task: Task) -> results.Block:
        """Runs one agent on one task, in a temporary folder of its own, and scores it
        by the files it left. The folder is removed however the task ends, kept or not:
        its agent's home may hold the key, as Cline's does. A folder `--keep` couldn't
        keep ends the run, once the folder is removed."""
        folder: Path | None = None
        unkept: str | None = None
        try:
            # Held back, so that a signal can't come between the folder and its name.
            with held_back():
                folder = Path(tempfile.mkdtemp(prefix="actio-eval-", dir=self.scratch))
                self.folders.append(folder)
            outcome = self.run_task_in(agent, task, folder)
        finally:
            with held_back():
                if folder is not None:
                    unkept = self.removed(agent, task, folder)
        if unkept is not None:
            raise EvalError(unkept)
        return outcome

    def removed(self, agent: Agent, task: Task, folder: Path) -> str | None:
        """Keeps a task's folder under `--keep`, when it asks, and removes it, whatever the
        keeping did: what couldn't be kept is said in the line it returns."""
        try:
            if self.options.keep is not None:
                self.keep(agent, task, folder)
        except OSError as error:
            return (
                f"{agent.name}'s work on {task.name} couldn't be kept under"
                f" {shown(self.options.keep or Path())}: {preflight.plain(str(error))}"
            )
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            self.folders.remove(folder)
        return None

    def run_task_in(self, agent: Agent, task: Task, folder: Path) -> results.Block:
        home, work = folder / "home", folder / "work"
        home.mkdir()
        shutil.copytree(task.repo, work, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        wrappers = wrapped(folder / "bin")
        profiled(home, wrappers)
        env = clean(home, wrappers, self.path)
        committed(work, env, self.timing)
        run: Run = agent.recipe(
            Setting(
                base=self.gateway.base,
                key=self.key,
                model=self.model,
                window=self.window,
                recipe=self.recipe,
                prompt=task.prompt,
                files=task.files,
                home=home,
            )
        )
        for relative, text in run.files.items():
            (home / relative).parent.mkdir(parents=True, exist_ok=True)
            (home / relative).write_text(text, encoding="utf-8")
        agent_env = env | dict(run.env)
        with (folder / "output.txt").open("ab") as out:
            for command in run.before:
                out.write(f"$ {shlex.join(command)}\n".encode())
                done = bounded(
                    command,
                    cwd=work,
                    env=agent_env,
                    out=out,
                    limit_s=self.timing.setup_s,
                    grace_s=self.timing.grace_s,
                    follow_every_s=self.timing.follow_every_s,
                    memory_mb=self.options.memory_mb,
                )
                if done.status != 0:
                    # Its first two words alone: the key may be among its arguments.
                    raise EvalError(
                        f"{agent.name}'s `{shlex.join(command[:2])}`, which its recipe runs"
                        f" before each task, ended with {done.said}, so the run stops: every"
                        f" task of {agent.name} would fail for it, and not for its model."
                    )
            # What a command run first asked is counted a moment late too.
            before = self.gateway.settled() if run.before else self.gateway.spent()
            out.write(f"$ {shlex.join(run.command)}\n".encode())
            ended = bounded(
                run.command,
                cwd=work,
                env=agent_env,
                out=out,
                limit_s=self.options.limit_s,
                grace_s=self.timing.grace_s,
                follow_every_s=self.timing.follow_every_s,
                memory_mb=self.options.memory_mb,
            )
            after = self.gateway.settled()
            changed = own_files(work) != own_files(task.repo)
            out.write(b"\n--- the hidden tests\n")
            hidden = hidden_checked(
                task, work, env=env, out=out, timing=self.timing, memory_mb=self.options.memory_mb
            )
        seconds_taken = round(ended.seconds, 1)
        requests = after.requests - before.requests
        credits = after.credits - before.credits
        word = "pass" if hidden.passed else "fail"
        if ended.status is None:
            # Ended by the runner, at the time limit or for its memory.
            word = f"pass ({ended.said})" if hidden.passed else ended.said
        self.say(
            f"  {task.name:<18} {word:<15} {ended.said:<10} {seconds_taken:>6.1f} s"
            f" {requests:>4} requests {credits:>9,} credits"
        )
        return {
            "task": task.name,
            "passed": hidden.passed,
            "ended": ended.said,
            "seconds": seconds_taken,
            "requests": requests,
            "credits": credits,
            "changed": changed,
            "hidden": {"ran": hidden.ran, "failed": hidden.failed},
        }

    def keep(self, agent: Agent, task: Task, folder: Path) -> None:
        """Keeps a task's work folder and the agent's output under `--keep`, the key
        replaced."""
        assert self.options.keep is not None  # noqa: S101 - called only with one
        kept = self.options.keep / f"{self.model}-{self.stamp}" / agent.name / task.name
        kept.mkdir(parents=True, exist_ok=True)
        try:
            if (folder / "work").is_dir():
                shutil.copytree(folder / "work", kept / "work", symlinks=True)
            if (folder / "output.txt").is_file():
                shutil.copyfile(folder / "output.txt", kept / "output.txt")
        finally:
            # What was kept before a failure, too.
            kept_without(kept, self.key)


def found_agents(
    agents: Sequence[Agent], named: Sequence[str], path: str
) -> tuple[list[Agent], list[str]]:
    """The agents to run, in the table's order, and the names of those left out: the
    agents named, each of which must be on PATH, or else every one on PATH."""
    on_path = {agent.name for agent in agents if shutil.which(agent.name, path=path)}
    if named:
        missing = [name for name in named if name not in on_path]
        if missing:
            raise EvalError(
                f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not on PATH,"
                " so nothing was run: install it as its recipe says, or leave out its --agent."
            )
        return [agent for agent in agents if agent.name in named], []
    chosen_agents = [agent for agent in agents if agent.name in on_path]
    if not chosen_agents:
        raise EvalError("No agent of the recipes page is on PATH, so nothing was run.")
    return chosen_agents, [agent.name for agent in agents if agent.name not in on_path]


def write_table(folder: Path, agents: Sequence[Agent]) -> Path:
    """Writes `RESULTS.md` beside the results folder, from its files."""
    path = folder.parent / TABLE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(results.table(folder, agents), encoding="utf-8")
    return path


def run(
    arguments: Sequence[str],
    environ: Mapping[str, str],
    out: TextIO,
    *,
    tasks_folder: Path = TASKS,
    agents: Sequence[Agent] = AGENTS,
    timing: Timing = TIMING,
    scratch: Path | None = None,
) -> int:
    """Runs the eval as the arguments ask, with the key and PATH of `environ`, writes
    what it does to `out`, and returns the exit status. Temporary folders are made in
    `scratch`, or the system's own place for them."""
    try:
        tasks = read_tasks(tasks_folder)
        options = chosen(arguments, agents, tasks)
        if options.table:
            path = write_table(options.results, agents)
            out.write(f"Written: {shown(path)}\n")
            return 0
        return evaluated(options, environ, out, tasks, agents, timing, scratch)
    except (EvalError, results.ResultsError) as failure:
        out.write(f"{failure}\n")
        return 1


def evaluated(
    options: Options,
    environ: Mapping[str, str],
    out: TextIO,
    tasks: Sequence[Task],
    agents: Sequence[Agent],
    timing: Timing,
    scratch: Path | None,
) -> int:
    """The run itself, once its arguments are read."""
    key = environ.get(KEY_VARIABLE, "").strip()
    if not key:
        raise EvalError(
            f"Set {KEY_VARIABLE} to an API key of an account on the plan dev, made as"
            ' docs/getting-started.md says under "API keys". Nothing was asked.'
        )
    if not preflight.usable(key):
        raise EvalError(
            f"{KEY_VARIABLE} holds what can't be a key: a space, a quote, or a character"
            " outside visible ASCII. Nothing was asked."
        )
    path = preflight.models_file(
        preflight.Options(providers=[], named=False, models_file=options.models_file), environ
    )
    try:
        file = preflight.read(path)
    except preflight.CheckError as failure:
        raise EvalError(f"The models file can't be read: {preflight.plain(str(failure))}") from None
    name = options.model or file.default
    entry = file.models.get(name)
    if entry is None:
        raise EvalError(
            f"The models file {shown(path)} has no model {preflight.plain(name)!r}: name"
            " the file the stack reads with --models-file. Nothing was asked."
        )
    recipe = options.recipe or recipe_for(entry.context_window)
    runner_path = outside_repository(environ.get("PATH", os.defpath))
    chosen_agents, left_out = found_agents(agents, options.agents, runner_path)
    chosen_tasks = [task for task in tasks if not options.tasks or task.name in options.tasks]
    # The eval doesn't run a model's commands that it can't follow.
    try:
        processes.listed()
    except processes.ListingError as failure:
        raise EvalError(
            f"The system's processes can't be listed ({preflight.plain(str(failure))}), so"
            " nothing was run: the eval follows every process a task starts, to end it."
            " Nothing was asked."
        ) from None
    folders: list[Path] = []
    gateway = Gateway(options.gateway, key, timing)
    try:
        if name not in gateway.models():
            raise EvalError(
                f"The gateway doesn't offer {name}, which the models file {shown(path)}"
                " has: name the file the stack reads with --models-file. Nothing more was"
                " asked."
            )
        took = gateway.ask(name)
        recipes_word = "small-window" if recipe == "small" else "whole"
        out.write(
            f"Model: {name}, {preflight.plain(entry.title)} ({preflight.plain(entry.model)},"
            f" a window of {entry.context_window:,} tokens), by the {recipes_word} recipes.\n"
            f"Models file: {shown(path)}\nGateway: {options.gateway}\n"
            f"{name} answered a first question in {took:.1f} s, before any task is timed.\n"
        )
        if left_out:
            out.write(f"Not on PATH, so left out: {', '.join(left_out)}.\n")
        out.write(
            "Each agent runs without a question: commands its model writes run on this"
            " machine, in a temporary folder.\n"
        )
        gateway.settled()
        run = Eval(
            out=out,
            gateway=gateway,
            key=key,
            model=name,
            window=entry.context_window,
            recipe=recipe,
            tasks=chosen_tasks,
            options=options,
            timing=timing,
            path=runner_path,
            scratch=scratch,
            stamp=now_utc().strftime("%Y%m%dT%H%M%SZ"),
            folders=folders,
        )
        model = {
            "name": name,
            "title": entry.title,
            "model": entry.model,
            "context_window": entry.context_window,
        }
        written: Path | None = None
        for agent in chosen_agents:
            block = run.run_agent(agent)
            if not options.tasks:
                # Held back, so that a signal can't leave a file half written.
                with held_back():
                    written = results.write(options.results, model, {agent.name: block})
                    write_table(options.results, agents)
    finally:
        # A task's folder that a signal left, as it came just before the folder's ending
        # began: once one is raised, no later signal is.
        try:
            with held_back():
                for folder in folders:
                    shutil.rmtree(folder, ignore_errors=True)
        finally:
            gateway.close()
    if written is not None:
        out.write(
            f"\nResults: {shown(written)}; the table: "
            f"{shown(options.results.parent / TABLE_NAME)}.\n"
        )
    else:
        out.write("\nA run of some tasks writes no results: run every task to write them.\n")
    if options.keep is not None:
        out.write(f"Kept: {shown(options.keep / f'{name}-{run.stamp}')}\n")
    return 0


def main(arguments: Sequence[str]) -> int:
    """The command line's run. Each signal of `STOPPING` ends it as Ctrl-C does, with
    128 and the signal's number for its status, but one that was ignored when the run
    began, as `nohup` ignores SIGHUP, which stays ignored. The handlers are installed
    here, and not in `run`, so that a test that calls `run` keeps its own."""
    try:
        # Inside the `try`: a signal that comes once the first handler is in is one too.
        for number in STOPPING:
            if signal.getsignal(number) is not signal.SIG_IGN:
                signal.signal(number, stopped)
        return run(arguments, os.environ, sys.stdout)
    except StoppedError as stop:
        name = signal.Signals(stop.number).name
        try:
            sys.stdout.write(
                f"\nStopped by {name}: what was running was ended, and no more results are"
                " written.\n"
            )
            sys.stdout.flush()
        except OSError:
            # A terminal that closed, which sent SIGHUP, takes nothing more. What is left
            # in the buffer would fail Python's own flush at the exit, and make the status
            # 120: the exit flushes nothing instead.
            sys.stdout = Path(os.devnull).open("w")  # noqa: SIM115 - open until the exit
        return 128 + stop.number
