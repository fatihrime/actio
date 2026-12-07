"""The eval's runner, run whole against stand-ins: agents that are small Python scripts
the test writes, found on PATH and started by a recipe as the five real agents are, and
a gateway that is a small HTTP server on 127.0.0.1, in a thread of the test's process.

No agent, stack, model, Docker or network is needed. Each stand-in agent does one thing
by the name it is run under: copies the task's solution, changes nothing, says it fixed
everything and changes nothing, exits with status 3 after a right fix, never ends,
starts a process that never ends and ends itself, is told the key by a command its
recipe runs first, as Cline is, or writes down what it sees: the task's folder, its
environment, its arguments, and which Python `python3` and `python` run. Its version,
asked with `--version`, it says after writing a note of the test's, so that a test sees
whether an agent was started and how often its version was asked, and a file into its
home, as it does at each task, so that a test sees no file come into the person's home.
The gateway answers `GET /v1/models`, `POST /v1/chat/completions` and `GET /api/key`, and
counts each chat completion, at once or a moment after its answer, as the real gateway
writes a key's row once an answer is counted.

Each run is made with two of the tasks, copied from `tasks/` into the test's own folder,
the waits shortened but where a test is about them, and its temporary folders in a
scratch folder of the test's, which must be empty again after each run. Every process
the runner starts has its time limit; a test that waits for a process to be gone polls
with a deadline.
"""

import http.server
import io
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from evals.agents import recipes, results, runner
from evals.agents.recipes import Agent, Run, Setting

KEY = "eval-tests-made-up-key"
MARKER = "STANDIN_MARKER"
TASKS = ("cart-total", "slug")
OWN_BLOCKED = sorted(int(number) for number in signal.pthread_sigmask(signal.SIG_BLOCK, []))
"""The signals the tests' own process has blocked, none as a rule: what the eval starts
has these and no more."""
FAST = runner.Timing(
    settle_every_s=0.05,
    settle_within_s=2.0,
    grace_s=0.3,
    version_s=20.0,
    setup_s=20.0,
    hidden_s=30.0,
    question_s=5.0,
)
MODELS_FILE = """\
default = "tiny"

[providers.ollama]
kind = "ollama"

[models.tiny]
title = "A tiny stand-in"
provider = "ollama"
model = "tiny:1b"
context_window = 4096
max_output_tokens = 1024

[models.roomy]
title = "A roomy stand-in"
provider = "ollama"
model = "roomy:9b"
context_window = 65536
max_output_tokens = 4096
"""

STANDIN = """\
import json, os, shutil, signal, subprocess, sys, time, urllib.request
from pathlib import Path

NAME = Path(sys.argv[0]).name
SOLUTIONS = json.loads(SOLVED)
HOME = Path(os.environ["HOME"])
HANG = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"


def blocked():
    return json.dumps(sorted(int(number) for number in signal.pthread_sigmask(signal.SIG_BLOCK, [])))

if sys.argv[1:] == ["--version"]:
    (HOME / "version-was-here").write_text("a stand-in's own file")
    with (Path(NOTED) / f"version-{NAME}").open("a") as asked:
        asked.write("asked\\n")
    print("starting")
    print(NAME + " 1.0")
    print()
    sys.exit(0)

if NAME == "aider":
    # Run by the real recipe of Aider, which hands it nothing of the test's: it starts a
    # process that never ends, and never ends itself, deaf to SIGTERM, both.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    hung = subprocess.Popen([sys.executable, "-c", HANG])
    (Path(NOTED) / "child-aider-run").write_text(str(hung.pid))
    (Path(NOTED) / "pid-aider-run").write_text(str(os.getpid()))
    time.sleep(600)

NOTES = Path(os.environ["STANDIN_NOTES"])


def ask():
    request = urllib.request.Request(
        os.environ["STANDIN_BASE"] + "/v1/chat/completions",
        data=json.dumps({"model": "tiny", "messages": []}).encode(),
        headers={"Authorization": "Bearer " + os.environ["STANDIN_KEY"]},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    opener.open(request, timeout=10).read()


if sys.argv[1] == "auth":
    if NAME == "refused":
        print("refused " + sys.argv[2])
        sys.exit(1)
    (Path(NOTED) / f"blocked-auth-{NAME}").write_text(blocked())
    (HOME / ".authed").write_text(sys.argv[2])
    ask()
    sys.exit(0)

PROMPT = sys.argv[-1]
TASK = SOLUTIONS[PROMPT]["task"]
(HOME / "task-was-here").write_text("a stand-in's own file")
(NOTES / f"pid-{NAME}-{TASK}").write_text(str(os.getpid()))
(NOTES / f"began-{NAME}-{TASK}").write_text(repr(time.time()))


def solve():
    for name, text in SOLUTIONS[PROMPT]["files"].items():
        Path(name).write_text(text)


def child():
    process = subprocess.Popen([sys.executable, "-c", HANG])
    (NOTES / f"child-{NAME}-{TASK}").write_text(str(process.pid))


def python(name):
    said = subprocess.run(
        [name, "-c", "import sys; print(sys.executable)"], capture_output=True, text=True, timeout=30
    )
    return said.stdout.strip()


if NAME == "fixer":
    solve()
    ask()
    print("the key was " + os.environ["STANDIN_KEY"])
    Path("notes.txt").write_text(os.environ["STANDIN_KEY"])
elif NAME == "quitter":
    solve()
    sys.exit(3)
elif NAME == "boaster":
    Path(".standin-history").write_text("I said I fixed it.")
    print("Fixed: every test passes now.")
elif NAME == "sleeper":

    def told(number, frame):
        (NOTES / f"termed-{NAME}-{TASK}").write_text("SIGTERM came")
        os._exit(0)

    signal.signal(signal.SIGTERM, told)
    child()
    if TASK == "cart-total":
        solve()
    time.sleep(600)
elif NAME == "looper":
    if TASK == "cart-total":
        note = repr(str(NOTES / "pid-check-looper"))
        Path("cart.py").write_text(
            f"import os\\nopen({note}, 'w').write(str(os.getpid()))\\nwhile True:\\n    pass\\n"
        )
elif NAME == "linker":
    solve()
    if TASK == "cart-total":
        os.symlink(OUTSIDE, "test_hidden_cart.py")
elif NAME == "leaver":
    child()
elif NAME == "authed":
    if (HOME / ".authed").read_text() == os.environ["STANDIN_KEY"]:
        solve()
    ask()
elif NAME == "lister":
    folder = Path.cwd().parent
    seen = {
        "folder": str(folder),
        "listing": sorted(str(path.relative_to(folder)) for path in folder.rglob("*")),
        "files": {
            str(path.relative_to(Path.cwd())): path.read_bytes().decode(errors="replace")
            for path in Path.cwd().rglob("*")
            if path.is_file()
        },
        "env": dict(os.environ),
        "argv": sys.argv,
        "cwd": str(Path.cwd()),
        "python3": python("python3"),
        "python": python("python"),
        "wrappers": {name: Path(shutil.which(name)).read_text() for name in ("python3", "python")},
        "blocked": json.loads(blocked()),
    }
    (NOTES / f"seen-{TASK}.json").write_text(json.dumps(seen))
"""


@dataclass
class Gateway:
    """The stand-in gateway's state: what it offers, what it counted, what it was
    asked."""

    models: list[str] = field(default_factory=lambda: ["tiny", "roomy"])
    question_fails: bool = False
    question_held_s: float = 0.0
    """How long a chat completion is held before it is answered."""
    count_after_s: float = 0.0
    credits_each: int = 25
    credits: int = 0
    requests: int = 0
    asked: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    timers: list[threading.Timer] = field(default_factory=list)

    def count(self) -> None:
        with self.lock:
            self.credits += self.credits_each
            self.requests += 1

    def answer(self, handler: http.server.BaseHTTPRequestHandler) -> tuple[int, Any]:
        path = handler.path
        with self.lock:
            self.asked.append(f"{handler.command} {path}")
        if handler.headers.get("Authorization") != f"Bearer {KEY}":
            if path.startswith("/api/"):
                return 401, {"detail": "This API key isn't known: it may be mistyped, or revoked."}
            return 401, {
                "error": {
                    "message": "This API key isn't known: it may be mistyped, or revoked.",
                    "type": "invalid_request_error",
                    "param": None,
                    "code": "invalid_api_key",
                }
            }
        if handler.command == "GET" and path == "/v1/models":
            listed = [
                {"id": name, "object": "model", "created": 0, "owned_by": "actio"}
                for name in self.models
            ]
            return 200, {"object": "list", "data": listed}
        if handler.command == "GET" and path == "/api/key":
            with self.lock:
                return 200, {"spent": {"credits": self.credits, "requests": self.requests}}
        if handler.command == "POST" and path == "/v1/chat/completions":
            length = int(handler.headers.get("Content-Length", "0"))
            handler.rfile.read(length)
            time.sleep(self.question_held_s)
            if self.question_fails:
                return 503, {
                    "error": {
                        "message": "The model's server can't be reached, or is too busy.",
                        "type": "server_error",
                        "param": None,
                        "code": None,
                    }
                }
            if self.count_after_s:
                timer = threading.Timer(self.count_after_s, self.count)
                timer.daemon = True
                self.timers.append(timer)
                timer.start()
            else:
                self.count()
            return 200, {
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            }
        return 404, {"error": {"message": "No such path.", "type": "invalid_request_error"}}


@contextmanager
def served(gateway: Gateway) -> Iterator[str]:
    """The gateway, served on 127.0.0.1 at a port the system gives, by its address."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base's name
            pass

        def reply(self) -> None:
            status, body = gateway.answer(self)
            text = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

        def do_GET(self) -> None:
            self.reply()

        def do_POST(self) -> None:
            self.reply()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
        for timer in gateway.timers:
            timer.join(timeout=10)


@dataclass
class Bench:
    """Everything a run needs, in the test's own folder."""

    root: Path
    base: str
    gateway: Gateway
    tasks: Path
    bin: Path
    notes: Path
    home: Path
    scratch: Path
    models_file: Path
    settings: list[Setting] = field(default_factory=list)

    @property
    def results(self) -> Path:
        return self.root / "out" / "results"

    @property
    def table(self) -> Path:
        return self.root / "out" / "RESULTS.md"

    def environ(self, **changes: str | None) -> dict[str, str]:
        environ = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
            "HOME": str(self.home),
            runner.KEY_VARIABLE: KEY,
            MARKER: "a variable of the runner's own",
            "OTHER_SECRET": "another-made-up-secret",
        }
        for name, value in changes.items():
            if value is None:
                environ.pop(name, None)
            else:
                environ[name] = value
        return environ

    def agent(self, name: str, *, asks: bool = False, auth: bool = False) -> Agent:
        """A stand-in agent, by its recipe: its command with the prompt, and its own
        variables."""

        def recipe(setting: Setting) -> Run:
            self.settings.append(setting)
            env = {"STANDIN_NOTES": str(self.notes)}
            if asks:
                env |= {"STANDIN_BASE": setting.base, "STANDIN_KEY": setting.key}
            before = ((name, "auth", setting.key),) if auth else ()
            return Run(command=(name, setting.prompt), env=env, before=before)

        return Agent(name, name.title(), recipe)

    def run(
        self,
        *arguments: str,
        agents: list[Agent],
        environ: dict[str, str] | None = None,
        timing: runner.Timing = FAST,
    ) -> tuple[int, str]:
        out = io.StringIO()
        status = runner.run(
            [
                "--models-file",
                str(self.models_file),
                "--gateway",
                self.base,
                "--results",
                str(self.results),
                *arguments,
            ],
            self.environ() if environ is None else environ,
            out,
            tasks_folder=self.tasks,
            agents=agents,
            timing=timing,
            scratch=self.scratch,
        )
        assert list(self.scratch.iterdir()) == [], "a temporary folder was left"
        assert list(self.home.iterdir()) == [], "something came into the person's home"
        return status, out.getvalue()

    def block(self, agent: str, model: str = "tiny") -> dict[str, Any]:
        said: dict[str, Any] = json.loads((self.results / f"{model}.json").read_text())
        block: dict[str, Any] = said["agents"][agent]
        return block

    def runs(self, agent: str) -> dict[str, dict[str, Any]]:
        return {run["task"]: run for run in self.block(agent)["runs"]}

    def seen(self, task: str) -> dict[str, Any]:
        said: dict[str, Any] = json.loads((self.notes / f"seen-{task}.json").read_text())
        return said

    def pids(self, prefix: str) -> list[int]:
        return [int(path.read_text()) for path in sorted(self.notes.glob(f"{prefix}-*"))]


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Bench]:
    tasks = tmp_path / "tasks"
    solved: dict[str, Any] = {}
    for name in TASKS:
        shutil.copytree(runner.TASKS / name, tasks / name)
        task = runner.read_task(tasks / name)
        files = {path.name: path.read_text() for path in task.solution.iterdir()}
        solved[task.prompt] = {"task": name, "files": files}
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    script = (
        f"#!{sys.executable}\nSOLVED = {json.dumps(json.dumps(solved))}\n"
        f"NOTED = {json.dumps(str(tmp_path / 'notes'))}\n"
        f"OUTSIDE = {json.dumps(str(tmp_path / 'outside.py'))}\n{STANDIN}"
    )
    names = ("fixer", "idler", "boaster", "quitter", "sleeper", "leaver", "lister", "authed")
    for name in (*names, "refused", "linker", "looper", "aider"):
        (bin_folder / name).write_text(script)
        (bin_folder / name).chmod(0o755)
    for name in ("notes", "home", "scratch"):
        (tmp_path / name).mkdir()
    models_file = tmp_path / "models.toml"
    models_file.write_text(MODELS_FILE)
    gateway = Gateway()
    made = Bench(
        root=tmp_path,
        base="",
        gateway=gateway,
        tasks=tasks,
        bin=bin_folder,
        notes=tmp_path / "notes",
        home=tmp_path / "home",
        scratch=tmp_path / "scratch",
        models_file=models_file,
    )
    try:
        with served(gateway) as base:
            made.base = base
            yield made
    finally:
        # A stand-in a failed test left running is ended here, so that none outlives it.
        for pid in made.pids("pid") + made.pids("child"):
            if not ended(pid, within_s=2.0):
                os.kill(pid, signal.SIGKILL)


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def ended(pid: int, within_s: float = 10.0) -> bool:
    """Whether a process is gone, polled until it is or `within_s` has passed."""
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        if gone(pid):
            return True
        time.sleep(0.05)
    return gone(pid)


def strings_in(value: Any) -> Iterator[str]:
    """Every string a JSON value holds, its members' names too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, member in value.items():
            yield name
            yield from strings_in(member)
    elif isinstance(value, list):
        for member in value:
            yield from strings_in(member)


# --- What a task is scored by ------------------------------------------------------------


def test_a_task_is_scored_by_its_hidden_tests_alone(bench: Bench) -> None:
    agents = [bench.agent(name) for name in ("quitter", "boaster", "idler", "fixer")]
    status, said = bench.run(agents=agents)
    assert status == 0, said
    for task in TASKS:
        quitter = bench.runs("quitter")[task]
        assert quitter["passed"] is True
        assert quitter["ended"] == "exit 3"
        assert quitter["changed"] is True
        assert quitter["hidden"]["ran"] >= 1
        assert quitter["hidden"]["failed"] == 0
        # It says it fixed everything, and its own file, whose name begins with a dot, is
        # no change of the task's.
        boaster = bench.runs("boaster")[task]
        assert boaster["passed"] is False
        assert boaster["ended"] == "exit 0"
        assert boaster["changed"] is False
        assert boaster["hidden"]["failed"] >= 1
        idler = bench.runs("idler")[task]
        assert idler["passed"] is False
        assert idler["changed"] is False
        assert bench.runs("fixer")[task]["passed"] is True
    # Its last line that isn't empty, asked once, in a home of its own.
    assert bench.block("fixer")["version"] == "fixer 1.0"
    for agent in agents:
        assert (bench.notes / f"version-{agent.name}").read_text() == "asked\n"


def test_the_hidden_tests_are_nowhere_the_agent_can_find_them(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("lister")])
    assert status == 0, said
    for task in TASKS:
        seen = bench.seen(task)
        assert seen["listing"], "the stand-in listed nothing"
        assert seen["cwd"] == str(Path(seen["folder"]) / "work")
        assert not [path for path in seen["listing"] if "hidden" in path], seen["listing"]
        # What it is handed, and the work folder's files as it finds them, its git's too.
        assert seen["files"], "the stand-in read no file of its work folder"
        handed = [*seen["argv"], *seen["env"].values(), *seen["files"].values()]
        for root in (bench.tasks, runner.TASKS, runner.ROOT):
            assert not [text for text in handed if str(root.resolve()) in text], root
        # Scored all the same, once it had ended: it changed nothing.
        assert bench.runs("lister")[task]["hidden"]["ran"] >= 1
        assert bench.runs("lister")[task]["passed"] is False


def test_an_agent_has_the_clean_environment_alone(bench: Bench) -> None:
    # The runner's PATH begins with a folder of the repository, as `uv run` makes it.
    venv = runner.ROOT / ".venv" / "bin"
    environ = bench.environ(PATH=f"{venv}{os.pathsep}{bench.environ()['PATH']}")
    status, said = bench.run(agents=[bench.agent("lister")], environ=environ)
    assert status == 0, said
    for task in TASKS:
        env = dict(bench.seen(task)["env"])
        # Python sets LC_CTYPE itself in a process started without a locale (PEP 538),
        # and macOS may add its own text encoding: neither is the runner's.
        env.pop("LC_CTYPE", None)
        env.pop("__CF_USER_TEXT_ENCODING", None)
        assert sorted(env) == ["BROWSER", "HOME", "PATH", "STANDIN_NOTES", "TERM"]
        assert env["BROWSER"] == "echo"
        assert env["TERM"] == "xterm-256color"
        assert env["STANDIN_NOTES"] == str(bench.notes)
        home = Path(env["HOME"])
        assert home.parent == Path(bench.seen(task)["folder"])
        assert home != bench.home
        wrappers, _, rest = env["PATH"].partition(os.pathsep)
        assert Path(wrappers).parent == home.parent
        # The runner's own PATH, but for what lies under the repository.
        kept = [
            entry
            for entry in environ["PATH"].split(os.pathsep)
            if entry and not Path(entry).resolve().is_relative_to(runner.ROOT)
        ]
        assert rest.split(os.pathsep) == kept
        assert str(bench.bin) in kept
        # Nothing it is handed, nor what its `python3` and `python` are, names a path
        # under the repository's root.
        root = str(runner.ROOT)
        assert not [value for value in env.values() if root in value]
        for name in ("python3", "python"):
            assert root not in bench.seen(task)["wrappers"][name]
        assert KEY not in json.dumps(bench.seen(task))
        # No signal blocked that the tests' own process hasn't: a mask is inherited, and
        # an agent would never hear SIGTERM.
        assert bench.seen(task)["blocked"] == OWN_BLOCKED


def test_python3_and_python_are_the_runners_interpreter_itself(bench: Bench) -> None:
    # A PATH without the interpreter's own folder, which `uv run` puts first, so that
    # only the runner's wrappers can find it.
    environ = bench.environ(PATH=f"{bench.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
    status, said = bench.run(agents=[bench.agent("lister")], environ=environ)
    assert status == 0, said
    for task in TASKS:
        # The interpreter itself, outside the virtual environment of the repository.
        assert bench.seen(task)["python3"] == os.path.realpath(sys.executable)
        assert bench.seen(task)["python"] == os.path.realpath(sys.executable)


# --- Processes ------------------------------------------------------------------------


def test_the_time_limit_ends_the_agent_and_what_it_started(bench: Bench) -> None:
    # Long enough for the stand-in to start and fix the one task on a busy machine.
    status, said = bench.run("--limit", "3", agents=[bench.agent("sleeper")])
    assert status == 0, said
    pids = bench.pids("pid-sleeper") + bench.pids("child-sleeper")
    assert len(pids) == 4
    assert all(ended(pid) for pid in pids)
    runs = bench.runs("sleeper")
    for task in TASKS:
        assert runs[task]["ended"] == "timeout"
        assert runs[task]["seconds"] >= 3
        # The agent heard its SIGTERM; its child, deaf to it, was killed.
        assert (bench.notes / f"termed-sleeper-{task}").read_text() == "SIGTERM came"
    # Scored by the files all the same: it fixed the one task before it hung.
    assert runs["cart-total"]["passed"] is True
    assert runs["slug"]["passed"] is False
    table = bench.table.read_text()
    assert "| `cart-total` | pass (timeout) |" in table
    assert "| `slug` | timeout |" in table


def test_a_process_an_agent_left_behind_is_ended(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("leaver")])
    assert status == 0, said
    children = bench.pids("child-leaver")
    assert len(children) == 2
    assert all(ended(pid) for pid in children)
    for task in TASKS:
        assert bench.runs("leaver")[task]["ended"] == "exit 0"


# Starts the runner with SIGHUP ignored, as `nohup` does: an ignored signal stays so
# across exec.
IGNORING_HUP = (
    "import os, signal, sys; signal.signal(signal.SIGHUP, signal.SIG_IGN);"
    " os.execv(sys.executable, [sys.executable, '-m', 'evals.agents', *sys.argv[1:]])"
)


@dataclass
class Runner:
    """The runner run as `make eval-agents` runs it, a process of its own, on a stand-in
    named as Aider, which the real recipe runs: it starts a process that never ends, and
    never ends itself, both deaf to SIGTERM, so that only the group's SIGKILL ends them.
    The runner makes its temporary folders in `scratch`, its TMPDIR, as the system's
    tempfile does."""

    process: subprocess.Popen[bytes]
    said: Path
    scratch: Path
    pids: list[int]

    def wait(self, number: int) -> None:
        assert self.process.wait(timeout=60) == 128 + number, self.said.read_text()

    def ended_all(self, bench: Bench) -> None:
        assert all(ended(pid) for pid in self.pids)
        assert list(self.scratch.glob("actio-eval-*")) == []
        assert not bench.results.exists()
        assert list(bench.home.iterdir()) == []


@contextmanager
def runner_started(
    bench: Bench, *, hup_ignored: bool = False, piped: bool = False
) -> Iterator[Runner]:
    """The runner, once its agent has written its pid and its child's. Its output goes to
    a file, or with `piped` to a pipe, its errors to the file then."""
    scratch = bench.root / "tmp"
    scratch.mkdir()
    environ = bench.environ(TMPDIR=str(scratch))
    said = bench.root / "said.txt"
    arguments = [
        *("--models-file", str(bench.models_file), "--gateway", bench.base),
        *("--results", str(bench.results), "--agent", "aider"),
    ]
    start = ["-c", IGNORING_HUP] if hup_ignored else ["-m", "evals.agents"]
    with said.open("wb") as out:
        process = subprocess.Popen(  # noqa: S603 - the runner, with the test's arguments
            [sys.executable, *start, *arguments],
            cwd=runner.ROOT,
            env=environ,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if piped else out,
            stderr=out if piped else subprocess.STDOUT,
        )
    try:
        deadline = time.monotonic() + 60
        while not (bench.notes / "pid-aider-run").exists() and time.monotonic() < deadline:
            assert process.poll() is None, said.read_text()
            time.sleep(0.05)
        pids = bench.pids("pid-aider") + bench.pids("child-aider")
        assert len(pids) == 2, said.read_text()
        yield Runner(process, said, scratch, pids)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        if process.stdout is not None:
            process.stdout.close()


@pytest.mark.parametrize(
    ("name", "times"),
    [("SIGTERM", 1), ("SIGHUP", 1), ("SIGTERM", 2)],
    ids=["sigterm", "sighup", "sigterm-twice"],
)
def test_a_signal_to_the_runner_ends_its_agent(bench: Bench, name: str, times: int) -> None:
    """A signal ends the run, its agent's group and its folder, and a second one sent
    while the group is being ended doesn't cut that short."""
    number = signal.Signals[name]
    with runner_started(bench) as started:
        for _ in range(times):
            started.process.send_signal(number)
            time.sleep(0.5)
        started.wait(number)
    started.ended_all(bench)
    assert started.said.read_text().splitlines()[-1].startswith(f"Stopped by {name}:")


def test_a_sighup_ignored_when_the_run_began_stays_ignored(bench: Bench) -> None:
    with runner_started(bench, hup_ignored=True) as started:
        started.process.send_signal(signal.SIGHUP)
        time.sleep(1.0)
        assert started.process.poll() is None, started.said.read_text()
        assert not gone(started.pids[0])
        started.process.send_signal(signal.SIGTERM)
        started.wait(signal.SIGTERM)
    started.ended_all(bench)


def test_a_sighup_from_a_closed_terminal_ends_the_run_with_its_own_status(
    bench: Bench,
) -> None:
    # The line the runner says last can't be written: the pipe's reading end is closed.
    with runner_started(bench, piped=True) as started:
        assert started.process.stdout is not None
        started.process.stdout.close()
        started.process.send_signal(signal.SIGHUP)
        started.wait(signal.SIGHUP)
    started.ended_all(bench)
    assert "Exception" not in started.said.read_text()


@pytest.fixture
def stop(monkeypatch: pytest.MonkeyPatch) -> runner.Stop:
    """The handler's own record, fresh for one test, and the process's own again after."""
    fresh = runner.Stop()
    monkeypatch.setattr(runner, "STOP", fresh)
    return fresh


def test_the_first_signal_decides(stop: runner.Stop) -> None:
    with pytest.raises(runner.StoppedError) as raised:
        runner.stopped(signal.SIGTERM, None)
    assert raised.value.number == signal.SIGTERM
    # A later one neither raises again, which could cut short the ending the first one
    # began, nor takes the first one's place.
    runner.stopped(signal.SIGHUP, None)
    assert stop.number == signal.SIGTERM


def test_a_signal_during_an_ending_waits_for_its_end(stop: runner.Stop) -> None:
    done: list[str] = []

    def an_ending_with_a_signal_in_it() -> None:
        with runner.held_back():
            with runner.held_back():
                runner.stopped(signal.SIGHUP, None)
                done.append("the inner one went on")
            done.append("and the outer one")

    with pytest.raises(runner.StoppedError) as raised:
        an_ending_with_a_signal_in_it()
    assert done == ["the inner one went on", "and the outer one"]
    assert raised.value.number == signal.SIGHUP
    assert stop.held == 0
    # Raised once: an ending after it runs to its end too.
    with runner.held_back():
        done.append("a later one")
    assert done[-1] == "a later one"


def test_a_stop_that_was_lost_starts_nothing_more(stop: runner.Stop, tmp_path: Path) -> None:
    # As after a stop raised inside a finalizer, where Python drops it: the run is still
    # on its way, and must not start the next command as if none had come.
    stop.number, stop.raised = signal.SIGTERM, True
    started = tmp_path / "started"
    with (tmp_path / "out").open("ab") as out, pytest.raises(runner.StoppedError):
        runner.bounded(
            [sys.executable, "-c", f"open({str(started)!r}, 'w').close()"],
            cwd=tmp_path,
            env={},
            out=out,
            limit_s=10,
            grace_s=0.3,
        )
    assert not started.exists()


# --- What a task cost ------------------------------------------------------------------


def test_a_count_that_comes_late_is_its_own_tasks(bench: Bench) -> None:
    bench.gateway.count_after_s = 0.5
    timing = runner.Timing(settle_every_s=1.0, grace_s=0.3, question_s=5.0)
    status, said = bench.run(agents=[bench.agent("fixer", asks=True)], timing=timing)
    assert status == 0, said
    for task in TASKS:
        run = bench.runs("fixer")[task]
        assert (run["requests"], run["credits"]) == (1, 25)
    # The first question, counted late as well, is in no task's figures.
    assert bench.gateway.requests == 3


def test_what_a_recipe_runs_before_the_task_is_not_counted(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("authed", asks=True, auth=True)])
    assert status == 0, said
    for task in TASKS:
        run = bench.runs("authed")[task]
        assert run["passed"] is True
        assert (run["requests"], run["credits"]) == (1, 25)
    assert bench.gateway.requests == 5
    # Started with no signal blocked that the tests' own process hasn't, as the task's
    # agent is.
    assert json.loads((bench.notes / "blocked-auth-authed").read_text()) == OWN_BLOCKED


def test_what_a_recipe_runs_first_is_not_counted_when_its_count_comes_late(
    bench: Bench,
) -> None:
    bench.gateway.count_after_s = 0.5
    timing = runner.Timing(settle_every_s=1.0, grace_s=0.3, question_s=5.0)
    agent = bench.agent("authed", asks=True, auth=True)
    status, said = bench.run(agents=[agent], timing=timing)
    assert status == 0, said
    for task in TASKS:
        run = bench.runs("authed")[task]
        assert (run["requests"], run["credits"]) == (1, 25)
    assert bench.gateway.requests == 5


def test_a_command_a_recipe_runs_first_that_fails_stops_the_run(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("refused", asks=True, auth=True)])
    assert status == 1
    last = said.splitlines()[-1]
    assert "refused's `refused auth`" in last
    assert "exit 1" in last
    assert KEY not in said
    # It stopped at the first task, whose agent never started.
    assert not list(bench.notes.glob("pid-*"))
    assert not bench.results.exists()


# --- The hidden tests' run --------------------------------------------------------------


def test_a_link_at_a_hidden_tests_name_isnt_written_through(bench: Bench) -> None:
    outside = bench.root / "outside.py"
    outside.write_text("# a file outside the work folder\n")
    status, said = bench.run(agents=[bench.agent("linker")])
    assert status == 0, said
    assert outside.read_text() == "# a file outside the work folder\n"
    run = bench.runs("linker")["cart-total"]
    assert run["passed"] is True
    # The real hidden tests, three of them, and not the file the link led to.
    assert run["hidden"] == {"ran": 3, "failed": 0}


def test_hidden_tests_that_ran_none_fail_the_task(bench: Bench) -> None:
    # The stand-in leaves a `cart.py` that never ends once imported, so that the check
    # meets its time limit and says nothing.
    timing = runner.Timing(settle_every_s=0.05, grace_s=0.3, question_s=5.0, hidden_s=1.0)
    status, said = bench.run(agents=[bench.agent("looper")], timing=timing)
    assert status == 0, said
    run = bench.runs("looper")["cart-total"]
    assert run["passed"] is False
    assert run["hidden"] == {"ran": 0, "failed": 0}
    [check] = bench.pids("pid-check")
    assert ended(check)


# --- Keeping a task's folder -------------------------------------------------------------


def test_a_folder_that_cant_be_kept_is_removed_all_the_same(bench: Bench) -> None:
    kept = bench.root / "kept"
    kept.write_text("a file, where the folder to keep in would be")
    status, said = bench.run(
        "--keep", str(kept), "--task", "cart-total", agents=[bench.agent("fixer", asks=True)]
    )
    # `bench.run` holds that no temporary folder was left.
    assert status == 1
    last = said.splitlines()[-1]
    assert "fixer's work on cart-total couldn't be kept" in last
    assert KEY not in said
    assert kept.read_text() == "a file, where the folder to keep in would be"


# --- What stops a run before its first task -------------------------------------------


def nothing_started(bench: Bench, said: str) -> None:
    assert len(said.splitlines()) == 1, said
    assert not bench.results.exists()
    assert not bench.table.exists()
    assert list(bench.notes.iterdir()) == []
    assert bench.settings == []


def test_nothing_is_asked_without_a_key(bench: Bench) -> None:
    environ = bench.environ(**{runner.KEY_VARIABLE: None})
    status, said = bench.run(agents=[bench.agent("fixer")], environ=environ)
    assert status == 1
    assert runner.KEY_VARIABLE in said
    assert "docs/getting-started.md" in said
    assert bench.gateway.asked == []
    nothing_started(bench, said)


def test_nothing_more_is_asked_when_the_gateway_refuses_the_key(bench: Bench) -> None:
    environ = bench.environ(**{runner.KEY_VARIABLE: "a-key-the-gateway-doesnt-know"})
    status, said = bench.run(agents=[bench.agent("fixer")], environ=environ)
    assert status == 1
    assert "refused the key" in said
    assert "This API key isn't known" in said
    assert "a-key-the-gateway-doesnt-know" not in said
    assert bench.gateway.asked == ["GET /v1/models"]
    nothing_started(bench, said)


def test_nothing_is_asked_for_a_model_the_file_doesnt_have(bench: Bench) -> None:
    status, said = bench.run("--model", "absent", agents=[bench.agent("fixer")])
    assert status == 1
    assert "models file" in said
    assert "--models-file" in said
    assert bench.gateway.asked == []
    nothing_started(bench, said)


def test_nothing_more_is_asked_for_a_model_the_gateway_doesnt_offer(bench: Bench) -> None:
    bench.gateway.models = ["other"]
    status, said = bench.run(agents=[bench.agent("fixer")])
    assert status == 1
    assert "gateway doesn't offer tiny" in said
    assert "--models-file" in said
    assert bench.gateway.asked == ["GET /v1/models"]
    nothing_started(bench, said)


def test_no_task_is_run_when_the_first_question_isnt_answered(bench: Bench) -> None:
    bench.gateway.question_fails = True
    status, said = bench.run(agents=[bench.agent("fixer")])
    assert status == 1
    assert "The model's server can't be reached, or is too busy." in said
    assert bench.gateway.asked == ["GET /v1/models", "POST /v1/chat/completions"]
    nothing_started(bench, said)


def test_no_task_is_run_when_the_first_question_isnt_answered_in_time(bench: Bench) -> None:
    bench.gateway.question_held_s = 2.0
    timing = runner.Timing(settle_every_s=0.05, grace_s=0.3, question_s=0.5)
    status, said = bench.run(agents=[bench.agent("fixer")], timing=timing)
    assert status == 1
    assert "didn't answer POST /v1/chat/completions within 0.5 s" in said
    assert bench.gateway.asked == ["GET /v1/models", "POST /v1/chat/completions"]
    nothing_started(bench, said)


def test_an_agent_named_and_not_on_path_runs_nothing(bench: Bench) -> None:
    agents = [bench.agent("ghost"), bench.agent("fixer")]
    status, said = bench.run("--agent", "ghost", "--agent", "fixer", agents=agents)
    assert status == 1
    assert "ghost is not on PATH" in said
    assert bench.gateway.asked == []
    nothing_started(bench, said)


def test_an_agent_not_on_path_is_left_out(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("ghost"), bench.agent("fixer")])
    assert status == 0, said
    assert "left out: ghost" in said
    agents = json.loads((bench.results / "tiny.json").read_text())["agents"]
    assert list(agents) == ["fixer"]


# --- The key ---------------------------------------------------------------------------


def test_the_key_is_never_printed_nor_written(bench: Bench) -> None:
    kept = bench.root / "kept"
    status, said = bench.run("--keep", str(kept), agents=[bench.agent("fixer", asks=True)])
    assert status == 0, said
    assert KEY not in said
    assert KEY not in (bench.results / "tiny.json").read_text()
    assert KEY not in bench.table.read_text()
    files = [path for path in kept.rglob("*") if path.is_file()]
    assert files
    assert not [path for path in files if KEY.encode() in path.read_bytes()]
    [run_folder] = kept.iterdir()
    for task in TASKS:
        output = (run_folder / "fixer" / task / "output.txt").read_text()
        assert f"the key was {runner.KEY_SHOWN}" in output
        work = run_folder / "fixer" / task / "work"
        assert (work / "notes.txt").read_text() == runner.KEY_SHOWN
        assert (work / ".git").is_dir()


# --- Results ---------------------------------------------------------------------------


def test_a_run_of_every_task_writes_the_results_and_the_table(bench: Bench) -> None:
    status, said = bench.run("--note", "a test's own machine", agents=[bench.agent("fixer")])
    assert status == 0, said
    text = (bench.results / "tiny.json").read_text()
    data = json.loads(text)
    assert text == json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    assert data["model"] == {
        "name": "tiny",
        "title": "A tiny stand-in",
        "model": "tiny:1b",
        "context_window": 4096,
    }
    block = data["agents"]["fixer"]
    assert block["recipe"] == "small"
    assert block["note"] == "a test's own machine"
    assert block["limit_s"] == 300
    assert block["pause_s"] == 0
    assert [run["task"] for run in block["runs"]] == list(TASKS)
    assert bench.table.read_text() == results.table(bench.results, [bench.agent("fixer")])
    assert "| Fixer | fixer 1.0 | small | 2 of 2 |" in bench.table.read_text()


def test_a_run_of_some_tasks_writes_nothing(bench: Bench) -> None:
    status, said = bench.run("--task", "slug", agents=[bench.agent("fixer")])
    assert status == 0, said
    assert "slug" in said
    assert "cart-total" not in said
    assert "writes no results" in said
    assert not bench.results.exists()
    assert not bench.table.exists()


def test_the_pause_is_between_two_tasks(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("idler")])
    assert status == 0, said
    assert "waiting" not in said
    status, said = bench.run("--pause", "1.5", agents=[bench.agent("idler")])
    assert status == 0, said
    lines = said.splitlines()
    [waiting] = [at for at, line in enumerate(lines) if "(waiting 1.5 s)" in line]
    [first] = [at for at, line in enumerate(lines) if line.lstrip().startswith("cart-total ")]
    [second] = [at for at, line in enumerate(lines) if line.lstrip().startswith("slug ")]
    assert first < waiting < second
    # The second task's agent started a pause or more after the first one's.
    began = {task: float((bench.notes / f"began-idler-{task}").read_text()) for task in TASKS}
    assert began["slug"] - began["cart-total"] >= 1.5


def test_a_second_run_of_one_agent_keeps_the_others_block(bench: Bench) -> None:
    agents = [bench.agent("fixer"), bench.agent("idler")]
    status, said = bench.run("--note", "first", agents=agents)
    assert status == 0, said
    fixer = bench.block("fixer")
    status, said = bench.run("--note", "second", "--agent", "idler", agents=agents)
    assert status == 0, said
    assert bench.block("fixer") == fixer
    assert bench.block("idler")["note"] == "second"
    table = bench.table.read_text()
    assert "| Fixer |" in table
    assert "| Idler |" in table


def test_the_results_hold_nothing_of_the_machine(bench: Bench) -> None:
    status, said = bench.run(agents=[bench.agent("fixer"), bench.agent("lister")])
    assert status == 0, said
    data = json.loads((bench.results / "tiny.json").read_text())
    texts = list(strings_in(data))
    machine = [
        str(bench.root),
        str(Path.home()),
        str(Path.cwd()),
        sys.executable,
        socket.gethostname(),
    ]
    for text in texts:
        assert not text.startswith(os.sep), text
        for part in machine:
            assert part not in text, text
    for agent in ("fixer", "lister"):
        assert bench.block(agent)["system"] == platform.system()
        assert bench.block(agent)["machine"] == platform.machine()


def test_the_recipe_by_the_models_window(bench: Bench) -> None:
    fixer = bench.agent("fixer")
    for arguments, model, recipe in [
        ((), "tiny", "small"),
        (("--recipe", "whole"), "tiny", "whole"),
        (("--model", "roomy"), "roomy", "whole"),
        (("--model", "roomy", "--recipe", "small"), "roomy", "small"),
    ]:
        bench.settings.clear()
        status, said = bench.run(*arguments, agents=[fixer])
        assert status == 0, said
        assert bench.block("fixer", model)["recipe"] == recipe
        assert {setting.recipe for setting in bench.settings} == {recipe}
        assert {setting.model for setting in bench.settings} == {model}
        assert {setting.base for setting in bench.settings} == {bench.base}
        assert {setting.key for setting in bench.settings} == {KEY}
    windows = {setting.window for setting in bench.settings}
    assert windows == {65536}
    prompts = {setting.prompt: setting.files for setting in bench.settings}
    for name in TASKS:
        task = runner.read_task(bench.tasks / name)
        assert prompts[task.prompt] == task.files


def test_the_table_alone_needs_no_key_and_runs_nothing(bench: Bench) -> None:
    environ = bench.environ(**{runner.KEY_VARIABLE: None})
    status, said = bench.run("--table", agents=[bench.agent("fixer")], environ=environ)
    assert status == 0, said
    assert bench.table.read_text() == f"{results.HEADING}\n\n{results.NO_RESULTS}\n"
    assert bench.gateway.asked == []


def test_the_help_names_every_agent_and_task(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as ended:
        runner.run(["--help"], {}, io.StringIO())
    assert ended.value.code == 0
    printed = capsys.readouterr().out
    for agent in recipes.AGENTS:
        assert agent.name in printed
        assert agent.title in printed
    for task in runner.read_tasks(runner.TASKS):
        assert task.name in printed
