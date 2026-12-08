"""The table of the eval's results, `RESULTS.md`, from its results files.

The committed table is held to what the committed results give, so that the page's
figures can't drift from the files. The rest reads a results file written here by hand,
whose figures and versions are all made up, for what each cell of the table says.
"""

import json
from pathlib import Path
from typing import Any

from evals.agents import recipes, results, runner

HERE = Path(__file__).resolve().parents[1]


def a_run(
    task: str, *, passed: bool, ended: str = "exit 0", seconds: float, requests: int, credits: int
) -> dict[str, Any]:
    return {
        "task": task,
        "passed": passed,
        "ended": ended,
        "seconds": seconds,
        "requests": requests,
        "credits": credits,
        "changed": True,
        "hidden": {"ran": 3, "failed": 0 if passed else 1},
    }


def a_block(runs: list[dict[str, Any]], **changes: Any) -> dict[str, Any]:
    block = {
        "version": "1.2.3",
        "recipe": "small",
        "run_at": "2026-12-07T10:00:00Z",
        "limit_s": 300,
        "pause_s": 0,
        "note": "a made-up machine",
        "system": "Darwin",
        "machine": "arm64",
        "runs": runs,
    }
    return block | changes


MODEL = {
    "name": "standard",
    "title": "Qwen 3.5 4B",
    "model": "qwen3.5:4b-q4_K_M",
    "context_window": 8192,
}


def test_the_committed_table_is_the_committed_results() -> None:
    assert (HERE / runner.TABLE_NAME).read_text() == results.table(runner.RESULTS, recipes.AGENTS)


def test_a_table_without_results_says_so(tmp_path: Path) -> None:
    assert results.table(tmp_path / "absent", recipes.AGENTS) == (
        f"{results.HEADING}\n\n{results.NO_RESULTS}\n"
    )


def test_a_models_table(tmp_path: Path) -> None:
    # Every figure and version here is made up.
    codex = a_block(
        [
            a_run("cart-total", passed=True, seconds=11.0, requests=4, credits=1_000),
            a_run("slug", passed=True, ended="timeout", seconds=300.0, requests=9, credits=7_000),
            a_run(
                "split-row", passed=False, ended="timeout", seconds=300.0, requests=5, credits=3_000
            ),
        ],
        version="codex-cli 9.1.0",
        pause_s=45,
        run_at="2026-12-08T01:00:00Z",
    )
    aider = a_block(
        [
            a_run("cart-total", passed=True, seconds=8.0, requests=1, credits=200),
            a_run("slug", passed=False, ended="exit 1", seconds=13.0, requests=2, credits=600),
        ],
        version="aider 9.2.0",
        note="a | made-up machine",
    )
    path = tmp_path / "standard.json"
    path.write_text(json.dumps({"model": MODEL, "agents": {"codex": codex, "aider": aider}}))
    table = results.table(tmp_path, recipes.AGENTS)
    assert table == (
        f"{results.HEADING}\n\n{results.ABOUT}\n\n"
        "### `standard`: Qwen 3.5 4B (`qwen3.5:4b-q4_K_M`, a window of 8,192 tokens)\n"
        "\n"
        "Run from 2026-12-07 to 2026-12-08 (UTC), on Darwin arm64, with 300 s for each task."
        " Codex waited 45 s between two tasks."
        " Noted: a made-up machine. Noted: a \\| made-up machine.\n"
        "\n"
        "| Agent | Version | Recipe | Passed | Seconds | Requests | Credits | Credits in all |\n"
        "|---|---|---|---|---|---|---|---|\n"
        "| Aider | aider 9.2.0 | small | 1 of 2 | 10.5 | 1.5 | 400 | 800 |\n"
        "| Codex | codex-cli 9.1.0 | small | 2 of 3 | 300.0 | 5 | 3,000 | 11,000 |\n"
        "\n"
        "| Task | Aider | Codex |\n"
        "|---|---|---|\n"
        "| `cart-total` | pass | pass |\n"
        "| `slug` | fail | pass (timeout) |\n"
        "| `split-row` | not run | timeout |\n"
    )


def test_a_pause_every_agent_had_is_said_once(tmp_path: Path) -> None:
    runs = [a_run("cart-total", passed=True, seconds=8.0, requests=1, credits=200)]

    def line_of(pauses: dict[str, int]) -> str:
        agents = {name: a_block(runs, pause_s=pause) for name, pause in pauses.items()}
        folder = tmp_path / "-".join(f"{name}{pause}" for name, pause in pauses.items())
        folder.mkdir()
        (folder / "standard.json").write_text(json.dumps({"model": MODEL, "agents": agents}))
        [line] = [
            line
            for line in results.table(folder, recipes.AGENTS).splitlines()
            if line.startswith("Run on ")
        ]
        return line.removeprefix(
            "Run on 2026-12-07 (UTC), on Darwin arm64, with 300 s for each task."
        ).removesuffix(" Noted: a made-up machine.")

    assert line_of({"aider": 60, "codex": 60, "cn": 60}) == (
        " Each agent waited 60 s between two tasks."
    )
    assert line_of({"aider": 60, "codex": 45}) == (
        " Aider waited 60 s between two tasks. Codex waited 45 s between two tasks."
    )
    assert line_of({"aider": 60, "codex": 0}) == " Aider waited 60 s between two tasks."
    assert line_of({"codex": 60}) == " Codex waited 60 s between two tasks."
    assert line_of({"aider": 0, "codex": 0}) == ""


def test_a_task_ended_for_its_memory_says_so(tmp_path: Path) -> None:
    # One block says the memory its tasks had, and the other, written before it was kept,
    # doesn't: both read, and the table says the memory of neither.
    cline = a_block(
        [
            a_run("cart-total", passed=True, ended="memory", seconds=40.0, requests=3, credits=900),
            a_run("slug", passed=False, ended="memory", seconds=12.0, requests=1, credits=300),
        ],
        memory_mb=512,
    )
    aider = a_block([a_run("slug", passed=True, seconds=8.0, requests=1, credits=200)])
    path = tmp_path / "standard.json"
    path.write_text(json.dumps({"model": MODEL, "agents": {"cline": cline, "aider": aider}}))
    table = results.table(tmp_path, recipes.AGENTS)
    assert table.endswith(
        "| Task | Aider | Cline |\n"
        "|---|---|---|\n"
        "| `cart-total` | not run | pass (memory) |\n"
        "| `slug` | pass | memory |\n"
    )
    assert "512" not in table


def test_a_second_runs_blocks_take_their_agents_place(tmp_path: Path) -> None:
    first = a_block([a_run("slug", passed=False, seconds=1.0, requests=1, credits=1)])
    second = a_block([a_run("slug", passed=True, seconds=2.0, requests=2, credits=2)])
    results.write(tmp_path, MODEL, {"aider": first, "cn": first})
    path = results.write(tmp_path, MODEL, {"cn": second})
    said = json.loads(path.read_text())
    assert said["agents"] == {"aider": first, "cn": second}
    assert path.read_text() == results.text_of(said)
