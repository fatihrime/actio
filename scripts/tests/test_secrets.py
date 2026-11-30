"""Secrets: the repository's rule for a whole Actio API key, and the scan of what isn't
committed yet.

The rule is gitleaks', in `.gitleaks.toml`, read here with `tomllib`. Its pattern is run
with Python's `re`, told to take a word's characters as ASCII's alone, as gitleaks'
engine does: the pattern's boundaries go by them. It is held to the key's form as
`actio.identity.keys` writes it, with keys drawn as each test runs: no whole key is
written in this file.

`scripts/check-uncommitted.sh` runs in a throwaway repository under the test's own
folder, with a stand-in for gitleaks first on the PATH: a few lines of shell that note
their arguments, the index they were given and what it stages, and end with the status
the test chose. The real gitleaks isn't run. Git runs with an empty global config, no
system config, and a home of the test's own, so that nothing of the machine's own git,
nor its private denylist, is read.
"""

import os
import re
import secrets
import shlex
import shutil
import subprocess
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from actio.identity import keys

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / ".gitleaks.toml"
SCRIPT = ROOT / "scripts" / "check-uncommitted.sh"
GIT = shutil.which("git") or "git"
# Far more than a run takes, a fraction of a second.
RUNS_AT_MOST_S = 60


# --- The rule ---------------------------------------------------------------------------


def config() -> dict[str, Any]:
    return tomllib.loads(RULES.read_text())


def rule() -> dict[str, Any]:
    """The repository's rule for a whole key."""
    [ours] = [each for each in config()["rules"] if each["id"] == "actio-api-key"]
    assert isinstance(ours, dict)
    return ours


def found(text: str) -> list[str]:
    """What the rule finds in `text`."""
    return re.findall(rule()["regex"], text, flags=re.ASCII)


def drawn_key() -> str:
    """A key of the form `keys.make` gives one, drawn now."""

    def drawn(length: int) -> str:
        return "".join(secrets.choice(keys.ALPHABET) for _ in range(length))

    key = f"{keys.BEGINS}{drawn(keys.NAMED_BY)}_{drawn(keys.SECRET)}"
    assert keys.has_a_keys_form(key)
    return key


# Where a key may be written, with KEY in its place: where gitleaks' own rules didn't
# find it, and in the two headers it is sent in, where they found it only after `curl`.
PLACES = [
    pytest.param("KEY", id="alone"),
    pytest.param('api_key = "KEY"', id="an-assignment"),
    pytest.param('{"id": "0f1e", "name": "My script", "key": "KEY"}', id="json"),
    pytest.param("x-api-key: KEY", id="x-api-key"),
    pytest.param("Authorization: Bearer KEY", id="authorization"),
    # A letter outside ASCII is no character of a word to gitleaks: it found a key right
    # after one, and right before one (tried, 8.30.1).
    pytest.param("éKEYé", id="between-letters-outside-ascii"),
]


@pytest.mark.parametrize("place", PLACES)
def test_a_whole_key_is_found_in_each_place_it_is_written(place: str) -> None:
    for _ in range(20):
        key = drawn_key()

        assert found(place.replace("KEY", key)) == [key]


def test_what_is_no_whole_key_is_left_alone() -> None:
    for _ in range(20):
        key = drawn_key()
        not_keys = [
            key[: keys.PREFIX_LENGTH],  # the prefix a list shows
            f"{keys.BEGINS}…",  # as a document writes a key
            key[:-1],  # one character short
            f"x{key}",  # a letter right before it
            f"7{key}",  # or a digit
            f"token_{key}",  # or `_`
            f"{key}x",  # a letter right after it
            f"{key}_",  # or `_`
        ]

        assert [text for text in not_keys if found(text)] == []


def test_the_rule_is_looked_for_by_a_keys_beginning_beside_gitleaks_own_rules() -> None:
    """gitleaks tries a rule's pattern only on text that holds one of its keywords, and
    every key holds this one; and a file without `useDefault` would replace gitleaks' own
    rules by this one."""
    assert rule()["keywords"] == [keys.BEGINS]
    assert config()["extend"]["useDefault"] is True


# --- What isn't committed yet -----------------------------------------------------------

# The hook's own command, in gitleaks' `.pre-commit-hooks.yaml` (v8.30.1).
AS_THE_COMMIT_HOOK = ["git", "--pre-commit", "--redact", "--staged", "--verbose"]


class Repository:
    """A throwaway repository, the environment its git and the script run with, and the
    stand-in for gitleaks, whose notes are read after a run."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "repository"
        self.temporary = folder / "temporary"
        self.notes = folder / "notes"
        home = folder / "home"
        tools = folder / "tools"
        for each in (self.path, self.temporary, self.notes, home, tools):
            each.mkdir()
        (folder / "gitconfig").write_text("")
        stand_in = tools / "gitleaks"
        notes = shlex.quote(str(self.notes))
        stand_in.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$@\" > {notes}/arguments\n"
            f"printf '%s\\n' \"$GIT_INDEX_FILE\" > {notes}/index\n"
            f"git diff --staged --name-only > {notes}/staged\n"
            f"pwd > {notes}/folder\n"
            'exit "$GITLEAKS_SAYS"\n'
        )
        stand_in.chmod(0o755)
        self.environ = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith("GIT_") and name != "ACTIO_DENYLIST"
        } | {
            "GIT_CONFIG_GLOBAL": str(folder / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "TMPDIR": str(self.temporary),
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        }
        self.git("init", "--quiet")

    def git(self, *arguments: str) -> str:
        done = subprocess.run(  # noqa: S603 - git, with the test's own arguments
            [GIT, "-c", "user.name=Tester", "-c", "user.email=tester@example.com", *arguments],
            cwd=self.path,
            env=self.environ,
            capture_output=True,
            text=True,
            check=True,
            timeout=RUNS_AT_MOST_S,
        )
        return done.stdout

    def write(self, name: str, text: str) -> None:
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def index(self) -> tuple[str, str]:
        """What the real index says: of every file, and of what is staged."""
        return (
            self.git("status", "--porcelain", "--untracked-files=all"),
            self.git("diff", "--staged", "--name-only"),
        )

    def check(
        self,
        environ: Mapping[str, str] | None = None,
        *,
        gitleaks_says: int = 0,
        inside: str = "",
    ) -> subprocess.CompletedProcess[str]:
        """The script, run as pre-commit runs it, from the repository's root, or from
        the folder `inside` it, with `environ` added to the test's environment."""
        return subprocess.run(  # noqa: S603 - the script, with no argument
            [str(SCRIPT)],
            cwd=self.path / inside,
            env=self.environ | {"GITLEAKS_SAYS": str(gitleaks_says)} | dict(environ or {}),
            capture_output=True,
            text=True,
            check=False,
            timeout=RUNS_AT_MOST_S,
        )

    def noted(self, what: str) -> list[str]:
        """What the stand-in noted: `arguments`, `index`, `staged`, or the `folder` it was
        run in."""
        return (self.notes / what).read_text().splitlines()


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    return Repository(tmp_path)


@pytest.fixture
def lived_in(repository: Repository) -> Repository:
    """A repository with a commit, and every kind of change after it: a tracked file
    changed and not staged, a file changed and staged, a new file, a new file in a new
    folder, and a file `.gitignore` names."""
    repository.write(".gitignore", "ignored.txt\n")
    repository.write("tracked.txt", "first\n")
    repository.write("staged.txt", "first\n")
    repository.git("add", "--all")
    repository.git("commit", "--quiet", "--message", "first")
    repository.write("tracked.txt", "changed\n")
    repository.write("staged.txt", "changed\n")
    repository.git("add", "staged.txt")
    repository.write("new.txt", "new\n")
    repository.write("folder/new.txt", "new\n")
    repository.write("ignored.txt", "ignored\n")
    return repository


def test_gitleaks_is_shown_everything_that_isnt_committed_and_nothing_ignored(
    lived_in: Repository,
) -> None:
    done = lived_in.check()

    assert done.returncode == 0, done.stderr
    assert sorted(lived_in.noted("staged")) == [
        "folder/new.txt",
        "new.txt",
        "staged.txt",
        "tracked.txt",
    ]


def test_gitleaks_is_asked_as_the_commit_hook_asks(lived_in: Repository) -> None:
    lived_in.check()

    assert lived_in.noted("arguments") == AS_THE_COMMIT_HOOK


def test_the_real_index_is_left_as_it_was(lived_in: Repository) -> None:
    before = lived_in.index()

    done = lived_in.check()

    assert done.returncode == 0, done.stderr
    assert lived_in.index() == before


@pytest.mark.parametrize("says", [0, 1])
def test_the_scripts_status_is_gitleaks(lived_in: Repository, says: int) -> None:
    done = lived_in.check(gitleaks_says=says)

    assert done.returncode == says


def test_the_copy_of_the_index_is_temporary_and_gone_afterwards(lived_in: Repository) -> None:
    done = lived_in.check()

    assert done.returncode == 0, done.stderr
    [copy] = lived_in.noted("index")
    assert lived_in.temporary in Path(copy).parents
    assert list(lived_in.temporary.iterdir()) == []


@pytest.mark.parametrize("staged", [[], ["staged.txt"]], ids=["nothing-staged", "a-file-staged"])
def test_it_works_in_a_repository_with_no_commit_yet(
    repository: Repository, staged: list[str]
) -> None:
    """With nothing staged, the repository has no index at all."""
    for name in staged:
        repository.write(name, "staged\n")
        repository.git("add", name)
    repository.write("new.txt", "new\n")
    before = repository.index()

    done = repository.check()

    assert done.returncode == 0, done.stderr
    assert sorted(repository.noted("staged")) == sorted(["new.txt", *staged])
    assert repository.index() == before


# A term of a private denylist, made up.
TERM = "Quillmoor Widgets"


@pytest.fixture
def denylist(tmp_path: Path) -> dict[str, str]:
    """The environment that names a private denylist of one term."""
    listed = tmp_path / "denylist.txt"
    listed.write_text(f"# made up\n{TERM}\n")
    return {"ACTIO_DENYLIST": str(listed)}


def test_a_new_file_with_a_private_term_fails_the_script_and_is_named(
    repository: Repository, denylist: dict[str, str]
) -> None:
    repository.write("clean.txt", "nothing\n")
    repository.write("folder/notes.txt", f"about {TERM}\n")

    done = repository.check(denylist)

    assert done.returncode == 1
    assert "folder/notes.txt:1:" in done.stdout
    assert "clean.txt" not in done.stdout


def test_a_file_git_knows_is_not_handed_to_the_denylist(
    repository: Repository, denylist: dict[str, str]
) -> None:
    """The denylist's own hook reads every file git knows, as it is on disk."""
    repository.write("tracked.txt", f"about {TERM}\n")
    repository.git("add", "tracked.txt")
    repository.git("commit", "--quiet", "--message", "first")
    repository.write("staged.txt", f"about {TERM}\n")
    repository.git("add", "staged.txt")
    repository.write("clean.txt", "nothing\n")

    done = repository.check(denylist)

    assert done.returncode == 0, done.stdout
    assert TERM not in done.stdout


def test_without_a_new_file_or_without_a_list_nothing_fails(
    repository: Repository, denylist: dict[str, str], tmp_path: Path
) -> None:
    repository.write("tracked.txt", f"about {TERM}\n")
    repository.git("add", "tracked.txt")

    assert repository.check(denylist).returncode == 0

    repository.write("new.txt", f"about {TERM}\n")
    no_list = {"ACTIO_DENYLIST": str(tmp_path / "no-such-list.txt")}

    assert repository.check(no_list).returncode == 0


def test_a_file_git_ignores_is_not_handed_to_the_denylist(
    repository: Repository, denylist: dict[str, str]
) -> None:
    """As `.env` is here, and the installed packages: nothing of them is read."""
    repository.write(".gitignore", "ignored.txt\nkept-out/\n")
    repository.write("ignored.txt", f"about {TERM}\n")
    repository.write("kept-out/notes.txt", f"about {TERM}\n")
    repository.write("new.txt", "nothing\n")

    done = repository.check(denylist)

    assert done.returncode == 0, done.stdout
    assert TERM not in done.stdout


def test_run_from_a_folder_inside_it_reads_the_whole_repository(
    lived_in: Repository, denylist: dict[str, str]
) -> None:
    """pre-commit runs it from the repository's root. Run by hand from a folder inside, it
    goes to the root first: from the folder, gitleaks found no key staged at the root
    (tried, 8.30.1), and git lists the new files of that folder alone."""
    lived_in.write("notes.txt", f"about {TERM}\n")

    done = lived_in.check(denylist, inside="folder")

    [folder] = lived_in.noted("folder")
    assert Path(folder).samefile(lived_in.path)
    assert done.returncode == 1
    assert "notes.txt:1:" in done.stdout


def hooks_of(config: str) -> list[dict[str, str]]:
    """The hooks of `.pre-commit-config.yaml`, read as text: each `- id:` item with the
    `key: value` lines under it, and the repository it is listed under, as `repo`."""
    hooks = []
    item = re.compile(
        r"^(?P<indent> *)- id: (?P<id>\S+)\n(?P<body>(?:(?P=indent)  +\S.*\n)*)", re.MULTILINE
    )
    for listed in item.finditer(config):
        repos = re.findall(r"^ *- repo: (\S+)", config[: listed.start()], re.MULTILINE)
        hook = {"repo": repos[-1], "id": listed["id"]}
        for line in listed["body"].splitlines():
            key, _, value = line.strip().partition(":")
            hook[key] = value.split(" #")[0].strip()
        hooks.append(hook)
    return hooks


def recipe(makefile: str, target: str) -> list[str]:
    """The lines of a target's recipe in the Makefile."""
    lines = makefile.splitlines()
    start = next(at for at, line in enumerate(lines) if line.startswith(f"{target}:"))
    recipe = []
    for line in lines[start + 1 :]:
        if not line.startswith("\t"):
            break
        recipe.append(line.strip())
    return recipe


def test_make_lint_runs_the_script_after_the_hooks_as_a_hook_of_the_manual_stage() -> None:
    """In the gitleaks hook's environment, where `gitleaks` is on the PATH, and never at a
    commit. With --all-files: without it pre-commit stashes what isn't staged first, and
    with nothing staged says that there is nothing to check."""
    [hook] = [
        hook
        for hook in hooks_of((ROOT / ".pre-commit-config.yaml").read_text())
        if hook.get("alias") == "gitleaks-uncommitted"
    ]
    lint = recipe((ROOT / "Makefile").read_text(), "lint")
    [every_hook] = [at for at, line in enumerate(lint) if "pre-commit run --all-files" in line]
    [this_one] = [at for at, line in enumerate(lint) if "gitleaks-uncommitted" in line]
    words = lint[this_one].split()

    assert hook["repo"] == "https://github.com/gitleaks/gitleaks"
    assert hook["id"] == "gitleaks"
    assert hook["entry"] == "scripts/check-uncommitted.sh"
    assert hook["stages"] == "[manual]"
    assert SCRIPT.is_file()
    assert os.access(SCRIPT, os.X_OK)
    assert every_hook < this_one
    assert words[:4] == ["uv", "run", "pre-commit", "run"]
    assert words[words.index("--hook-stage") + 1] == "manual"
    assert "--all-files" in words
    assert words[-1] == "gitleaks-uncommitted"
