"""Each task of the coding-agent eval is sound: it has its parts, its hidden tests fail
on the task as given and pass with its solution laid over it, and its visible tests
pass with the solution too.

The tests are run through the runner's own scoring, `runner.checked` and
`runner.hidden_checked`, in a copy of the task's files under the test's tmp_path, so
that what scores an agent's work is what is tested here, and the tasks' folders are
never written to.
"""

import os
import shutil
from pathlib import Path

import pytest
from evals.agents import runner

TASKS = runner.TASKS
NAMES = sorted(folder.name for folder in TASKS.iterdir() if folder.is_dir())
WITH_VISIBLE_TESTS = [name for name in NAMES if any((TASKS / name / "repo").glob("test_*.py"))]
README = Path(__file__).resolve().parents[1] / "README.md"
VISIBLE = "python3 -m unittest runs the folder's tests."


def task_of(name: str) -> runner.Task:
    return runner.read_task(TASKS / name)


def files_of(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def as_given(task: runner.Task, tmp_path: Path, *, solved: bool) -> Path:
    """The task's files in a folder of their own, with its solution laid over them."""
    work = tmp_path / "work"
    shutil.copytree(task.repo, work)
    if solved:
        shutil.copytree(task.solution, work, dirs_exist_ok=True)
    return work


def hidden_run(task: runner.Task, work: Path, tmp_path: Path) -> tuple[runner.Checked, str]:
    """What the task's hidden tests find in `work`, and what they printed."""
    said = tmp_path / "said.txt"
    env = {"HOME": str(tmp_path), "PATH": os.environ.get("PATH", os.defpath)}
    with said.open("ab") as out:
        found = runner.hidden_checked(task, work, env=env, out=out, timing=runner.TIMING)
    return found, said.read_text()


def test_there_are_eight_tasks_at_least() -> None:
    assert len(NAMES) >= 8


@pytest.mark.parametrize("name", NAMES)
def test_a_task_has_its_parts(name: str) -> None:
    task = task_of(name)
    assert task.about
    assert "\n" not in task.about
    assert task.prompt
    for part in ("repo", "hidden", "solution"):
        assert (TASKS / name / part).is_dir(), part
    repo = files_of(task.repo)
    assert task.files
    assert set(task.files) <= repo
    assert not [file for file in repo if Path(file).name.startswith(runner.HIDDEN_PREFIX)]
    # An agent's own files begin with a dot, and `changed` leaves them out: a task has none.
    assert not [file for file in repo if any(part.startswith(".") for part in Path(file).parts)]
    hidden = files_of(TASKS / name / "hidden")
    assert hidden
    assert all(file.startswith(runner.HIDDEN_PREFIX) and file.endswith(".py") for file in hidden)
    assert [test.name for test in task.hidden()] == sorted(hidden)
    solution = files_of(task.solution)
    assert solution
    assert solution <= repo
    for file in solution:
        assert (task.solution / file).read_bytes() != (task.repo / file).read_bytes(), file


@pytest.mark.parametrize("name", NAMES)
def test_the_prompt_names_the_visible_tests_when_there_are_some(name: str) -> None:
    task = task_of(name)
    assert task.prompt.endswith(VISIBLE) == (name in WITH_VISIBLE_TESTS)


@pytest.mark.parametrize("name", NAMES)
def test_the_hidden_tests_fail_on_the_task_as_given(name: str, tmp_path: Path) -> None:
    task = task_of(name)
    found, said = hidden_run(task, as_given(task, tmp_path, solved=False), tmp_path)
    assert not found.passed, said
    assert found.failed >= 1, said


@pytest.mark.parametrize("name", NAMES)
def test_the_hidden_tests_pass_with_the_solution(name: str, tmp_path: Path) -> None:
    task = task_of(name)
    found, said = hidden_run(task, as_given(task, tmp_path, solved=True), tmp_path)
    assert found.passed, said
    assert found.ran >= 1
    assert found.failed == 0


@pytest.mark.parametrize("name", WITH_VISIBLE_TESTS)
def test_the_visible_tests_pass_with_the_solution(name: str, tmp_path: Path) -> None:
    task = task_of(name)
    work = as_given(task, tmp_path, solved=True)
    visible = sorted(path.stem for path in task.repo.glob("test_*.py"))
    said = tmp_path / "said.txt"
    env = {"HOME": str(tmp_path), "PATH": os.environ.get("PATH", os.defpath)}
    with said.open("ab") as out:
        found = runner.checked(work, visible, env=env, out=out, timing=runner.TIMING)
    assert found.passed, said.read_text()


def test_the_readme_lists_every_task() -> None:
    listed = README.read_text()
    for name in NAMES:
        assert f"`{name}`" in listed, name
