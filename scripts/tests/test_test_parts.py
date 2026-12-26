"""CI runs the Python tests in parts, side by side, and between them every test (ADR 0089).

Five things hold that, each tested here:

- `scripts/test_parts.py`, which deals the test files to the parts: held, on this
  repository, to the files pytest itself finds, and run on a tree made up under the
  test's own folder;
- the profiles of Hypothesis in the root conftest.py, which a part's property tests run
  by: read in the very run this file is in, and in a process with a runner's variables;
- the recorder there too, which writes the seconds the files are dealt by: pytest is run
  on such a tree, with that conftest.py at its root;
- the Makefile's targets, run with stand-ins for `uv` and `pnpm` first on the PATH, which
  note what they are asked, so that no test is run by them;
- the workflow, read as text, and its command for a part, run with those stand-ins too.

Every seconds figure here is made up, and none of a file of this repository's is
asserted: the table is data, which only says how evenly the files are dealt.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest
from hypothesis import settings
from scripts.test_parts import QUOTA, deal, files_to_deal

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
MAKE = shutil.which("make") or "make"
# Far more than each takes: a run on a made-up tree about a second, and pytest's listing
# of this repository's tests five.
RUNS_AT_MOST_S = 60
LISTS_AT_MOST_S = 180

# What a run of this suite may be given, and a run inside a test isn't: the recorder's
# variable, pytest's own options, and what `make test-part part=1/4`, which runs this very
# file in CI, hands down to a `make` below it, its `part` too.
NOT_HANDED_ON = {
    "ACTIO_RECORD_TEST_SECONDS",
    "PYTEST_ADDOPTS",
    "MAKEFLAGS",
    "MAKELEVEL",
    "MAKEOVERRIDES",
    "MFLAGS",
    "part",
}


def run(
    *command: str,
    cwd: Path,
    environ: Mapping[str, str] | None = None,
    at_most: int = RUNS_AT_MOST_S,
) -> subprocess.CompletedProcess[str]:
    own = {name: value for name, value in os.environ.items() if name not in NOT_HANDED_ON}
    return subprocess.run(  # noqa: S603 - this interpreter or make, with the test's arguments
        command,
        cwd=cwd,
        env=own | dict(environ or {}),
        capture_output=True,
        text=True,
        check=False,
        timeout=at_most,
    )


# --- The parts of this repository's tests -----------------------------------------------


@pytest.fixture(scope="module")
def files_pytest_finds() -> set[str]:
    """The files of the tests pytest collects in this repository when it is given none."""
    listed = run(
        sys.executable, "-m", "pytest", "--collect-only", "-q", cwd=ROOT, at_most=LISTS_AT_MOST_S
    )
    assert listed.returncode == 0, listed.stdout[-2000:] + listed.stderr[-2000:]
    # A test a line, `path::name`, and after an empty line how many there are.
    tests, _, _ = listed.stdout.partition("\n\n")
    return {test.partition("::")[0] for test in tests.splitlines()}


def dealt_in(parts: int) -> list[list[str]]:
    """This repository's files in so many parts, by its table, as it is in the tree."""
    table = json.loads((ROOT / "scripts" / "test_seconds.json").read_text())
    return deal(files_to_deal(ROOT), table, parts)


@pytest.mark.parametrize("parts", range(1, 9))
def test_the_parts_and_the_quotas_tests_are_every_test_file_once(
    files_pytest_finds: set[str], parts: int
) -> None:
    dealt = dealt_in(parts)
    in_parts = [file for part in dealt for file in part]
    quotas = {file for file in files_pytest_finds if file.startswith(f"{QUOTA}/")}

    assert len(dealt) == parts
    assert len(in_parts) == len(set(in_parts))
    assert quotas
    assert quotas.isdisjoint(in_parts)
    assert quotas | set(in_parts) == files_pytest_finds


def test_a_part_runs_its_property_tests_by_the_repositorys_profiles() -> None:
    """This file is dealt to a part, which is handed no test of the quota engine's, so its
    conftest.py isn't loaded: profiles registered there would be missing here. On a runner
    nothing would say so: Hypothesis has a `ci` of its own, of 100 examples, and takes it
    by itself."""
    examples = {name: settings.get_profile(name).max_examples for name in ("dev", "ci", "nightly")}
    in_force = settings.get_current_profile_name()

    assert examples == {"dev": 100, "ci": 200, "nightly": 5_000}
    assert in_force == os.environ.get("HYPOTHESIS_PROFILE", "dev")
    assert settings().max_examples == examples[in_force]


# Imports the root conftest.py, as pytest does, and says which of its profiles are random.
WHICH_ARE_RANDOM = """\
import json

import conftest
from hypothesis import settings

profiles = ("dev", "ci", "nightly")
print(json.dumps({name: not settings.get_profile(name).derandomize for name in profiles}))
"""


def test_the_profiles_are_random_on_a_runner_too() -> None:
    """In a process of its own, since Hypothesis looks for a runner's variables once, as it
    is imported. Where it finds one, a profile that doesn't say it is random isn't, and
    nothing says so: each night's 5,000 examples would be the last night's."""
    runner = {"CI": "true", "GITHUB_ACTIONS": "true"}

    said = run(sys.executable, "-c", WHICH_ARE_RANDOM, cwd=ROOT, environ=runner)

    assert said.returncode == 0, said.stderr
    assert json.loads(said.stdout) == {"dev": True, "ci": True, "nightly": True}


# --- The script, on a made-up tree ------------------------------------------------------

SETTINGS = """\
[tool.pytest]
testpaths = ["bread/tests", "packages/quota/tests", "cakes/tests"]
addopts = ["--import-mode=importlib"]
"""
PASSES = "def test_passes() -> None:\n    pass\n"
A = "bread/tests/test_a.py"
B = "bread/tests/test_b.py"
C = "bread/tests/rolls/test_c.py"
D = "cakes/tests/test_d.py"
QUOTAS = "packages/quota/tests/test_credits.py"


class Tree:
    """A made-up repository: its settings, test files that each pass, this repository's
    script and root conftest.py, and a table of seconds."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.table = root / "scripts" / "test_seconds.json"
        self.write("pyproject.toml", SETTINGS)
        for file in (A, B, C, D, QUOTAS):
            self.write(file, PASSES)
        for file in ("scripts/test_parts.py", "conftest.py"):
            self.write(file, (ROOT / file).read_text())
        self.write("bread/tests/helpers.py", "")
        self.write("elsewhere/test_e.py", PASSES)
        self.took({})

    def write(self, file: str, text: str) -> None:
        path = self.root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def took(self, seconds: Mapping[str, float]) -> None:
        self.table.write_text(json.dumps(seconds))

    def ask(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """The script, run from another folder than its repository's root."""
        script = self.root / "scripts" / "test_parts.py"
        return run(sys.executable, str(script), *arguments, cwd=self.root / "elsewhere")

    def parts(self, parts: int) -> list[list[str]]:
        """What the script prints for each of so many parts."""
        printed = [self.ask(f"{part}/{parts}") for part in range(1, parts + 1)]
        assert [(each.returncode, each.stderr) for each in printed] == [(0, "")] * parts
        return [each.stdout.splitlines() for each in printed]

    def pytest(self, *arguments: str, record: bool) -> subprocess.CompletedProcess[str]:
        environ = {"ACTIO_RECORD_TEST_SECONDS": "1"} if record else {}
        return run(sys.executable, "-m", "pytest", *arguments, cwd=self.root, environ=environ)


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    return Tree(tmp_path)


def test_a_part_is_printed_a_path_a_line_and_holds_no_file_from_outside_testpaths(
    tree: Tree,
) -> None:
    asked = tree.ask("1/1")

    assert (asked.returncode, asked.stderr) == (0, "")
    assert asked.stdout == f"{C}\n{A}\n{B}\n{D}\n"


def test_the_longest_files_are_dealt_to_different_parts(tree: Tree) -> None:
    """The longest first, each to the part that is the shortest so far: the fourth joins
    the shortest of three, where dealing in turn would put it with the longest."""
    tree.took({A: 10.0, B: 9.0, C: 8.0, D: 7.0})

    assert tree.parts(2) == [[A, D], [C, B]]
    assert tree.parts(3) == [[A], [B], [C, D]]


def test_with_no_table_yet_the_files_are_dealt_evenly(tree: Tree) -> None:
    assert tree.parts(2) == [[C, B], [A, D]]


def test_a_file_the_table_doesnt_know_lasts_as_long_as_the_median(tree: Tree) -> None:
    """Of 1, 4 and 30 s that is 4 s, as long as B, which comes after C by its path. Taken
    for nothing, or for the mean, C would be dealt otherwise."""
    tree.took({A: 30.0, B: 4.0, D: 1.0})

    assert tree.parts(3) == [[A], [C, D], [B]]


def test_an_entry_whose_file_is_gone_changes_nothing(tree: Tree) -> None:
    """Not the parts, and not the median that a file the table doesn't know is given."""
    known = {A: 30.0, B: 4.0, D: 1.0}
    tree.took(known)
    before = tree.parts(3)
    tree.took(known | {"bread/tests/test_gone.py": 90.0, "bread/tests/test_lost.py": 80.0})

    assert tree.parts(3) == before


def test_no_part_is_empty_though_files_are_recorded_as_taking_no_time(tree: Tree) -> None:
    """A file under a twentieth of a second is 0.0 in the table. An empty part would have
    pytest run every test in its job."""
    tree.took({A: 0.0, B: 0.0, C: 5.0, D: 0.0})

    assert tree.parts(4) == [[C], [A], [B], [D]]


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(["0/4"], id="part-0"),
        pytest.param(["5/4"], id="past-the-last"),
        pytest.param(["1/0"], id="of-none"),
        pytest.param(["0/0"], id="none-of-none"),
        pytest.param(["4"], id="no-number-of-parts"),
        pytest.param(["2/"], id="cut-short"),
        pytest.param(["2-4"], id="not-a-slash"),
        pytest.param(["-1/4"], id="below-zero"),
        pytest.param(["1.5/4"], id="not-whole"),
        pytest.param(["2/4/8"], id="three-numbers"),
        pytest.param(["two/four"], id="words"),
        pytest.param([""], id="nothing-in-it"),
        pytest.param([], id="no-argument"),
        pytest.param(["1/4", "2/4"], id="two-arguments"),
        pytest.param(["1/5"], id="more-parts-than-files"),
    ],
)
def test_what_names_no_part_is_refused_and_prints_no_files(
    tree: Tree, arguments: list[str]
) -> None:
    asked = tree.ask(*arguments)

    assert (asked.returncode, asked.stdout) == (2, "")
    assert asked.stderr.startswith("test_parts.py: ")
    assert asked.stderr.count("\n") == 1


# --- The recorder, on a made-up tree ----------------------------------------------------

# Its set-up, its call and its tear-down, 0.2 s each.
SLOW = """\
import time
from collections.abc import Iterator

import pytest


@pytest.fixture
def slow() -> Iterator[None]:
    time.sleep(0.2)
    yield
    time.sleep(0.2)


def test_takes_its_time(slow: None) -> None:
    time.sleep(0.2)
"""
FAILS = "def test_fails() -> None:\n    raise AssertionError\n"
# As a test that needs a server fails without Docker, under ACTIO_REQUIRE_DOCKER=1.
NOT_SET_UP = """\
import pytest


@pytest.fixture
def server() -> None:
    pytest.fail("a server is required here")


def test_asks_the_server(server: None) -> None:
    pass
"""
OLD = {A: 7.7, "bread/tests/test_gone.py": 9.9}


def test_a_run_of_every_file_writes_each_files_seconds_anew(tree: Tree) -> None:
    """Also when a test failed: how long the files take is known all the same. The files
    are those the script deals, by the same paths, and the quota engine's."""
    tree.took(OLD)
    tree.write(B, SLOW + "\n\n" + PASSES)
    tree.write(D, FAILS)

    done = tree.pytest(record=True)

    seconds = json.loads(tree.table.read_text())
    assert "1 failed, 5 passed" in done.stdout
    assert "test_seconds.json holds 5 files' seconds" in done.stdout
    assert set(seconds) == {*tree.ask("1/1").stdout.splitlines(), QUOTAS}
    assert seconds[B] >= 0.6
    assert all(took == round(took, 1) for took in seconds.values())


def test_a_run_that_isnt_asked_to_writes_nothing(tree: Tree) -> None:
    tree.took(OLD)

    done = tree.pytest(record=False)

    assert "5 passed" in done.stdout
    assert "test_seconds" not in done.stdout
    assert json.loads(tree.table.read_text()) == OLD


@pytest.mark.parametrize(
    ("arguments", "outcome", "why"),
    [
        pytest.param([A, B], "2 passed", "not every test", id="some-files"),
        pytest.param(
            ["bread/tests", "cakes/tests"], "4 passed", "not every test", id="all-files-but-one"
        ),
        pytest.param(["--exitfirst"], "1 failed", "not every test", id="cut-short"),
        pytest.param(["--collect-only"], "6 tests collected", "not every test", id="nothing-run"),
        pytest.param(
            ["-k", "passes"], "5 passed, 1 deselected", "tests were deselected (1)", id="deselected"
        ),
    ],
)
def test_a_run_of_less_than_every_test_leaves_the_table_as_it_was(
    tree: Tree, arguments: list[str], outcome: str, why: str
) -> None:
    """The run that is cut short is stopped by the first of two tests in the last file, so
    that every file has seconds, and the last one too few. The one that deselects a test
    runs another of every file."""
    tree.took(OLD)
    tree.write(D, FAILS + "\n\n" + PASSES)

    done = tree.pytest(*arguments, record=True)

    assert outcome in done.stdout
    assert f"test_seconds.json is left as it was: {why}" in done.stdout
    assert json.loads(tree.table.read_text()) == OLD


def test_a_run_whose_tests_couldnt_be_set_up_leaves_the_table_as_it_was(tree: Tree) -> None:
    """Each of its tests ended, and in no time: without Docker, most of the API's."""
    tree.took(OLD)
    tree.write(D, NOT_SET_UP)

    done = tree.pytest(record=True)

    assert "4 passed, 1 error" in done.stdout
    assert "test_seconds.json is left as it was: tests failed in their set-up (1)" in done.stdout
    assert json.loads(tree.table.read_text()) == OLD


# --- The Makefile's targets -------------------------------------------------------------


# Notes what it is asked, a line each time, but `uv run python scripts/test_parts.py K/N`,
# which it runs: the script only prints.
STAND_IN = """\
#!/bin/sh
if [ "$1 $2 $3" = "run python scripts/test_parts.py" ]; then
    shift 2
    exec "$PYTHON" "$@"
fi
echo "$ACTIO_REQUIRE_DOCKER $(basename "$0") $*" >> "$NOTES"
"""


class Make:
    """`make`, run on this repository's Makefile with stand-ins for `uv` and `pnpm`."""

    def __init__(self, folder: Path) -> None:
        self.notes = folder / "notes"
        tools = folder / "tools"
        tools.mkdir()
        for name in ("uv", "pnpm"):
            (tools / name).write_text(STAND_IN)
            (tools / name).chmod(0o755)
        self.environ = {
            "NOTES": str(self.notes),
            "PYTHON": sys.executable,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "ACTIO_REQUIRE_DOCKER": "0",
        }

    def __call__(self, *arguments: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """What `make` ended with, and what the stand-ins were asked, a line each, after
        whether Docker is required."""
        return self.by(MAKE, *arguments)

    def by(
        self, *command: str, **environ: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """The same of a command that calls `make`."""
        self.notes.write_text("")
        done = run(*command, cwd=ROOT, environ=self.environ | environ)
        return done, self.notes.read_text().splitlines()


@pytest.fixture
def make(tmp_path: Path) -> Make:
    return Make(tmp_path)


def test_make_test_part_runs_the_files_of_its_part_and_no_other(make: Make) -> None:
    done, asked = make("test-part", "part=2/4")

    assert done.returncode == 0, done.stderr
    assert asked == [f"1 uv run pytest --no-cov {' '.join(dealt_in(4)[1])}"]


@pytest.mark.parametrize("part", ["part=5/4", "part=two", "part=1/9999"])
def test_make_test_part_runs_nothing_when_the_script_refuses(make: Make, part: str) -> None:
    """pytest given no files would run every test."""
    done, asked = make("test-part", part)

    assert done.returncode != 0
    assert "test_parts.py: " in done.stderr
    assert asked == []


def test_make_test_part_without_a_part_says_how_to_call_it(make: Make) -> None:
    done, asked = make("test-part")

    assert done.returncode != 0
    assert done.stdout.startswith("Usage: make test-part part=K/N")
    assert asked == []


def test_the_other_pieces_of_make_test_run_the_quotas_tests_and_the_webs(make: Make) -> None:
    """The quota's folder stands before --cov: after it, it would be what --cov measures,
    and pytest, given no path, would run every test."""
    _, asked = make("test-quota", "test-web")

    assert asked == [
        f"1 uv run pytest {QUOTA} --cov",
        "0 pnpm --dir apps/web run test",
    ]


def test_make_check_is_still_one_run_of_everything(make: Make) -> None:
    [needs] = re.findall(r"^check:([^#\n]*)", (ROOT / "Makefile").read_text(), re.M)

    _, asked = make("test")

    assert needs.split() == ["lint", "test", "build"]
    assert asked == ["1 uv run pytest --cov", "0 pnpm --dir apps/web run test"]


# --- The workflow -----------------------------------------------------------------------


def jobs() -> dict[str, str]:
    """The text of each of the workflow's jobs, by its name in the file. No comment is
    read: neither what one says nor a line that is commented out."""
    _, _, text = WORKFLOW.read_text().partition("\njobs:\n")
    text = re.sub(r"^ *#.*\n", "", text, flags=re.M)
    _, *pieces = re.split(r"^  ([\w-]+):\n", text, flags=re.M)
    return dict(zip(pieces[::2], pieces[1::2], strict=True))


def commands(job: str) -> list[str]:
    """What a job's steps run, of those that run one line."""
    return re.findall(r"^ +(?:- )?run: (?![|>])(.+?)(?: +#.*)?$", job, re.M)


def test_the_jobs_run_between_them_all_that_make_check_runs() -> None:
    """Each piece in one job, once, or a part of the tests in each job of the matrix; and
    none of those jobs under a condition, or passed over when it fails."""
    pieces = {"make lint", "make test-web", "make build", "make test-quota"}
    ours = {
        name: [command for command in commands(job) if command != "uv sync"]
        for name, job in jobs().items()
        if any(command in pieces or "test-part" in command for command in commands(job))
    }

    assert ours == {
        "checks": ["make lint", "make test-web", "make build"],
        "quota": ["make test-quota"],
        "tests": ['make test-part part="$((INDEX + 1))/$TOTAL"'],
    }
    for name in ours:
        assert not re.search(r"^ +(?:- )?(?:if|continue-on-error):", jobs()[name], re.M), name


def test_each_job_of_the_matrix_takes_its_part_from_the_matrix_itself() -> None:
    """Its place there, and how many jobs there are, so that an entry dropped from the
    list is one part less, and no test lost. A number of parts written beside the list
    would have to be held to it by a test like this one, which is dealt to a part itself,
    and would not run when that part is the one dropped."""
    job = jobs()["tests"]
    [listed] = re.findall(r"^ +part: \[(.+)\]$", job, re.M)
    given = re.findall(r"^ +(INDEX|TOTAL): (.+?)(?: +#.*)?$", job, re.M)

    assert given == [
        ("INDEX", "${{ strategy.job-index }}"),
        ("TOTAL", "${{ strategy.job-total }}"),
    ]
    assert len(listed.split(",")) >= 2
    assert re.findall(r"^ +fail-fast: (\w+)", job, re.M) == ["false"]


@pytest.mark.parametrize("total", [3, 4])
def test_the_jobs_of_a_matrix_of_any_length_run_every_file_once(make: Make, total: int) -> None:
    """The workflow's own command, run by the shell as in each job of the matrix, whose
    place GitHub counts from 0."""
    [command] = [command for command in commands(jobs()["tests"]) if "test-part" in command]

    files = []
    for index in range(total):
        done, asked = make.by("bash", "-e", "-c", command, INDEX=str(index), TOTAL=str(total))
        assert done.returncode == 0, done.stderr
        [pytests] = asked
        files += pytests.removeprefix("1 uv run pytest --no-cov ").split()

    assert sorted(files) == files_to_deal(ROOT)


def test_the_jobs_of_the_python_tests_are_set_up_as_the_one_of_the_checks_is() -> None:
    """By the same steps at the same commits, but for the cache of pre-commit, which `make
    lint` alone uses; and with CI's number of random examples."""
    pinned = r"^ +- uses: (\S+@[0-9a-f]{40}) "
    checks = re.findall(pinned, jobs()["checks"], re.M)
    [cache] = [action for action in checks if action.startswith("actions/cache@")]
    checks.remove(cache)

    for name in ("quota", "tests"):
        job = jobs()[name]
        assert re.findall(pinned, job, re.M) == checks, name
        assert re.findall(r"^ +HYPOTHESIS_PROFILE: (\w+)", job, re.M) == ["ci"], name
