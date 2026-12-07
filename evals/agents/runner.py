"""Runs the coding agents on the eval's tasks, each by its recipe, through the developer
gateway of a running stack, and reads each task's result from the files the agent left.

    uv run python -m evals.agents [--model NAME] [--agent NAME ...] [--task NAME ...]

For each agent and each task: a temporary folder, with a home of the agent's own for the
task, a folder of two wrappers, `python3` and `python`, that run the interpreter the
eval runs on, and the work folder, a fresh git repository with the task's files
committed. The agent is started there by its recipe (`evals.agents.recipes`), in a
session, and so a process group, of its own, with stdin closed, its output into a file,
and an environment of nothing but its home, PATH with the wrappers first and without
what lies under the repository, TERM, BROWSER=echo and its own variables: nothing it is
handed names a path under the repository's root. It has `--limit` seconds. At its end,
or at the limit, every process of its process group is ended; a process that changes
its group is out of reach. Then the task's hidden tests, which were nowhere under the
temporary folder until then, are copied into the work folder and run there, on the
eval's own interpreter: the task passed when every one of them ran and passed, and one
at least ran. The agent's exit status, its output and what its model said decide
nothing.

What a task cost is the gateway's own count: the difference of what `GET /api/key` says
the key spent before the agent started and after it ended, read again until two reads
a second apart agree, since the key's row is written a moment after an answer ends.

Before the first task, the gateway is asked for its models, and the model one short
question, so that a local model is loaded before the first task is timed: a key the
gateway refuses, a model it doesn't offer, and a model that doesn't answer each end the
run in one line, with nothing else asked and no agent started.

The key, from ACTIO_API_KEY, is never printed nor written: a kept output and a kept work
folder have `act_…` in its place.

SIGINT, SIGTERM and SIGHUP end a run alike: the agent's process group is ended, the
task's temporary folder removed, kept first under `--keep` as any task's is, and no more
results are written. An ending runs to its end
whatever arrives meanwhile, and no signal is blocked. One that was ignored when the run
began, as `nohup` ignores SIGHUP, stays ignored.

Exit status: 0 when the run went to its end, whatever the tasks' results; 1 when it
couldn't start or go on, as above, or an agent named isn't on PATH, or a command its
recipe runs before each task failed; 2 for arguments that can't be read; 128 and the
signal's number for a run a signal ended, 130 for Ctrl-C.
"""

import argparse
import json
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
from evals.agents import results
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
    """One of `STOPPING`, raised where the run is, so that every agent's process group is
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
    """From SIGTERM to SIGKILL, for an agent's processes."""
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
    """How a process ended: its status, or None at its time limit, and when."""

    status: int | None
    seconds: float

    @property
    def said(self) -> str:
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
) -> Ended:
    """Runs a command in a session of its own, and so a process group of its own, its
    stdin closed and its output into `out`, for `limit_s` at the most, or until a signal
    of `STOPPING` comes, and then ends every process of the group, whether it ended by
    itself or not, and however this ends. A process that leaves the group, by a new
    session or a group of its own, is out of reach.

    All of it under `held_back`, so that no signal is raised between the start and the
    ending: one that comes while the command runs ends the wait (`waited`), the group is
    ended, and the signal is raised then."""
    out.flush()
    began = time.monotonic()
    with held_back():
        if STOP.number is not None:
            # A stop that was raised and lost on its way out, as one raised inside a
            # finalizer is: nothing more is started, and it is raised again here.
            raise StoppedError(STOP.number)
        process = started(command, cwd=cwd, env=env, out=out)
        try:
            status = waited(process, limit_s)
        finally:
            seconds = time.monotonic() - began
            end_group(process, grace_s)
    return Ended(status, seconds)


def waited(process: subprocess.Popen[bytes], limit_s: float) -> int | None:
    """The process's status once it ends, or None at `limit_s`, or once a signal of
    `STOPPING` has come, which is looked for every `POLL_S`."""
    deadline = time.monotonic() + limit_s
    while STOP.number is None:
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        try:
            return process.wait(timeout=min(left, POLL_S))
        except subprocess.TimeoutExpired:
            continue
    return None


def started(
    command: Sequence[str], *, cwd: Path, env: Mapping[str, str], out: IO[bytes]
) -> subprocess.Popen[bytes]:
    """A command started in a session of its own, or the failure its one line is."""
    try:
        return subprocess.Popen(  # noqa: S603 - an agent's recipe, or the eval's own
            list(command),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as error:
        raise EvalError(f"{command[0]} can't be started: {error.strerror}") from None


def end_group(process: subprocess.Popen[bytes], grace_s: float) -> None:
    """Ends every process of the group `process` leads: SIGTERM, then SIGKILL to what is
    left after `grace_s`. A group outlives its leader as long as one of its processes
    does, and its id isn't given to another process meanwhile. Called under `held_back`,
    so that a signal can't cut it short and leave the group alive."""
    group = process.pid
    if not signalled(group, signal.SIGTERM):
        process.wait()
        return
    for _ in waits(grace_s):
        process.poll()
        if not signalled(group, 0):
            return
    signalled(group, signal.SIGKILL)
    process.wait()
    for _ in waits(grace_s):
        if not signalled(group, 0):
            return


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
) -> Checked:
    """Runs the test modules of a folder on the eval's interpreter, in the folder, and
    says what they found. Tests that didn't run to their end ran none. Under `held_back`,
    so that a signal raised once the check has ended leaves no scratch folder."""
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
        )
        try:
            said = json.loads(result.read_text(encoding="utf-8"))
            return Checked(int(said["ran"]), int(said["failed"]))
        except (OSError, ValueError, KeyError, TypeError):
            return Checked(0, 0)


def hidden_checked(
    task: Task, work: Path, *, env: Mapping[str, str], out: IO[bytes], timing: Timing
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
    return checked(work, [test.stem for test in hidden], env=env, out=out, timing=timing)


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
            "in a temporary folder, with the permissions each recipe gives its agent."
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
        env = clean(home, wrapped(folder / "bin"), self.path)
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
            )
            after = self.gateway.settled()
            changed = own_files(work) != own_files(task.repo)
            out.write(b"\n--- the hidden tests\n")
            hidden = hidden_checked(task, work, env=env, out=out, timing=self.timing)
        seconds_taken = round(ended.seconds, 1)
        requests = after.requests - before.requests
        credits = after.credits - before.credits
        word = "pass" if hidden.passed else "fail"
        if ended.status is None:
            word = "pass (timeout)" if hidden.passed else "timeout"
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
