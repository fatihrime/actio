"""The eval's results: a JSON file for each model, and the table of them, `RESULTS.md`.

A results file holds the model, as the models file described it at the last run that
wrote the file, and a block for each agent run on it, by the agent's name: its version,
which recipe, when and on what it was run, with what time and memory each task had, and
a run for each task. A block written before the memory was kept has none, and reads all
the same: the table doesn't show it. A run of the eval
replaces the blocks of the agents it ran, and keeps the others, so that one agent can be
run again alone. Files are written with their keys sorted and a final newline, so that
the difference of two runs reads line by line.

The table is written from every file of the results folder, and from nothing else, so
that a test can hold the committed `RESULTS.md` to the committed results.
"""

import json
import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evals.agents.recipes import Agent

type Block = dict[str, Any]
"""What a results file holds of one agent, or of the model, as JSON reads it."""

HEADING = "## Results"
NO_RESULTS = (
    "No run has written results yet. `make eval-agents`, run on every task, writes them,"
    " a file for each model, into `evals/agents/results/`, and this table from them."
)
ABOUT = (
    "Written by the eval's runner from its files in `evals/agents/results/`, a section"
    " for each model. Each task was run once by each agent, and passed when its hidden"
    " tests passed on the files the agent left. Seconds, requests and credits are the"
    " median over an agent's tasks, and the credits in all are its tasks' together."
)


class ResultsError(Exception):
    """A results file that can't be read: one line that says which, and why."""


def path_of(folder: Path, model: str) -> Path:
    """The results file of a model."""
    return folder / f"{model}.json"


def text_of(data: Mapping[str, Any]) -> str:
    """A results file's text: its keys sorted, two spaces a level, a final newline."""
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def read(path: Path) -> dict[str, Any]:
    """A results file, as JSON reads it, or the failure its one line is."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ResultsError(f"{path.name} can't be read: {error}") from None
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("model"), dict)
        or not isinstance(data.get("agents"), dict)
    ):
        raise ResultsError(f"{path.name} isn't a results file: it needs `model` and `agents`")
    return data


def write(folder: Path, model: Block, agents: Mapping[str, Block]) -> Path:
    """Writes the blocks of `agents` into the model's results file, in the place of
    those of the same agents, and keeps the others. Returns the file's path."""
    path = path_of(folder, model["name"])
    kept: dict[str, Block] = read(path)["agents"] if path.exists() else {}
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text_of({"model": model, "agents": kept | dict(agents)}), encoding="utf-8")
    return path


def table(folder: Path, agents: Sequence[Agent]) -> str:
    """`RESULTS.md`, from every results file in `folder`, its models in the order of
    their names. An agent is named as the recipes page names it, when `agents` has it,
    and the agents stand in the order of `agents`, those it doesn't have after them."""
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    sections = [section(read(path), agents) for path in files]
    if not sections:
        return f"{HEADING}\n\n{NO_RESULTS}\n"
    return "\n".join([f"{HEADING}\n\n{ABOUT}\n", *sections])


def section(data: Mapping[str, Any], agents: Sequence[Agent]) -> str:
    """One model's section of the table."""
    model = data["model"]
    order = {agent.name: at for at, agent in enumerate(agents)}
    titles = {agent.name: agent.title for agent in agents}
    blocks: dict[str, Block] = data["agents"]
    names = sorted(blocks, key=lambda name: (order.get(name, len(order)), name))
    heading = (
        f"### `{model['name']}`: {cell(model['title'])} (`{model['model']}`, a window of"
        f" {model['context_window']:,} tokens)"
    )
    lines = [heading, "", when_and_on_what([blocks[name] for name in names], titles, names)]
    lines += [
        "",
        "| Agent | Version | Recipe | Passed | Seconds | Requests | Credits | Credits in all |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in names:
        block = blocks[name]
        runs: list[Block] = block["runs"]
        passed = sum(1 for run in runs if run["passed"])
        lines.append(
            "| "
            + " | ".join(
                [
                    cell(titles.get(name, name)),
                    cell(block["version"]),
                    block["recipe"],
                    f"{passed} of {len(runs)}",
                    f"{statistics.median(run['seconds'] for run in runs):.1f}",
                    figure(statistics.median(run["requests"] for run in runs)),
                    figure(statistics.median(run["credits"] for run in runs)),
                    figure(sum(run["credits"] for run in runs)),
                ]
            )
            + " |"
        )
    tasks = sorted({run["task"] for name in names for run in blocks[name]["runs"]})
    lines += [
        "",
        "| Task | " + " | ".join(cell(titles.get(name, name)) for name in names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for task in tasks:
        verdicts = [verdict(blocks[name]["runs"], task) for name in names]
        lines.append(f"| `{task}` | " + " | ".join(verdicts) + " |")
    return "\n".join(lines) + "\n"


def when_and_on_what(
    blocks: Sequence[Block], titles: Mapping[str, str], names: Sequence[str]
) -> str:
    """The line under a model's heading: the days its agents were run on, the systems,
    the time each task had, an agent's pause between two tasks, said once where every
    agent of several had the same, and the notes."""
    days = sorted({block["run_at"][:10] for block in blocks})
    when = f"on {days[0]}" if len(days) == 1 else f"from {days[0]} to {days[-1]}"
    systems = sorted({f"{block['system']} {block['machine']}" for block in blocks})
    limits = sorted({block["limit_s"] for block in blocks})
    line = (
        f"Run {when} (UTC), on {' and '.join(cell(system) for system in systems)}, with"
        f" {' or '.join(f'{limit:g} s' for limit in limits)} for each task."
    )
    pauses = {block["pause_s"] for block in blocks}
    if len(blocks) > 1 and len(pauses) == 1 and blocks[0]["pause_s"]:
        paused = [f"Each agent waited {blocks[0]['pause_s']:g} s between two tasks."]
    else:
        paused = [
            f"{cell(titles.get(name, name))} waited {block['pause_s']:g} s between two tasks."
            for name, block in zip(names, blocks, strict=True)
            if block["pause_s"]
        ]
    notes = sorted({block["note"] for block in blocks if block["note"]})
    said = [f"Noted: {cell(note)}." for note in notes]
    return " ".join([line, *paused, *said])


def verdict(runs: Sequence[Block], task: str) -> str:
    """A cell of the tasks' table: `pass`, `fail`, `timeout` or `memory`, an agent the
    runner ended at its time limit or for its memory, whose files passed `pass (timeout)`
    or `pass (memory)`, and `not run` for a task the agent's block has no run of."""
    run = next((run for run in runs if run["task"] == task), None)
    if run is None:
        return "not run"
    if run["ended"] in {"timeout", "memory"}:
        return f"pass ({run['ended']})" if run["passed"] else str(run["ended"])
    return "pass" if run["passed"] else "fail"


def figure(value: float) -> str:
    """A count or a median of counts, with thousands separators: a median of an even
    number of counts may end in a half."""
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"


def cell(text: str) -> str:
    """Text as a table's cell holds it: on one line, with its bars escaped."""
    return " ".join(str(text).split()).replace("|", "\\|")
