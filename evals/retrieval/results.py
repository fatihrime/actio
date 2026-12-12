"""The eval's results: a JSON file for each model that embeds, and the table of them,
`RESULTS.md`.

A results file holds the model, by its name on its server and the provider it was asked
on, when its vectors were recorded and what that run noted of the machine; the knowledge
base's documents and passages by language; the questions, by kind, each asked in every
language; and the rows (`evals.retrieval.scoring.Row`). Written with its keys sorted, two
spaces a level and a final newline, so that two runs' files differ line by line, and
nothing that changes from run to run of the same vectors: a run that changed nothing
writes the same bytes.

The table is written from every file of the results folder, and from nothing else, so
that a test can hold the committed `RESULTS.md` to the committed results.
"""

import dataclasses
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evals.retrieval.scoring import Row

HEADING = "## Results"
NO_RESULTS = (
    "No run has written results yet. `make eval-retrieval` writes them, a file for each"
    " model that embeds, into `evals/retrieval/results/`, and this table from them."
)
ABOUT = (
    "Written by the eval's runner from its files in `evals/retrieval/results/`, a section"
    " for each model that embeds. Every question is searched among the passages of all the"
    " knowledge base's documents together, both languages', three ways, each cut to the six"
    " passages a model is shown: `both`, the product's search, its rankings by vectors and"
    " by words fused; `vectors`, its rankings by vectors alone, fused; `words`, its rankings"
    " by words alone, fused. A passage is right when it is under the question's section, in"
    " either language. A question's rank is the place of the first right passage;"
    " recall@k is the share of questions ranked k or better, and MRR the mean of 1 / rank,"
    " 0 for a question with none."
)
FIGURES = ("recall_at_1", "recall_at_3", "recall_at_6", "mrr")
"""A row's figures, in the table's order."""


class ResultsError(Exception):
    """A results file that can't be read: one line that says which, and why."""


def file_name_of(model: str) -> str:
    """A model's name as a file's or a folder's: each character but a letter, a digit, a
    dot, a dash and an underscore made a dash."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", model)


def path_of(folder: Path, model: str) -> Path:
    """The results file of a model."""
    return folder / f"{file_name_of(model)}.json"


def text_of(data: Mapping[str, Any]) -> str:
    """A results file's text: its keys sorted, two spaces a level, a final newline."""
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def data_of(
    model: Mapping[str, Any],
    knowledge: Mapping[str, Mapping[str, int]],
    questions: Mapping[str, int],
    rows: Sequence[Row],
) -> dict[str, Any]:
    """What a results file holds: `model`, `knowledge_base` by language, `questions` by
    kind, and `rows`, each figure rounded to four places."""
    return {
        "model": dict(model),
        "knowledge_base": {language: dict(counts) for language, counts in knowledge.items()},
        "questions": dict(questions),
        "rows": [
            {
                name: round(value, 4) if name in FIGURES else value
                for name, value in dataclasses.asdict(row).items()
            }
            for row in rows
        ],
    }


def write(folder: Path, data: Mapping[str, Any]) -> Path:
    """Writes a model's results file, in the place of the one there. Its path."""
    path = path_of(folder, data["model"]["name"])
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text_of(data), encoding="utf-8")
    return path


def read(path: Path) -> dict[str, Any]:
    """A results file, as JSON reads it, or the failure its one line is."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ResultsError(f"{path.name} can't be read: {error}") from None
    if not isinstance(data, dict) or not {"model", "knowledge_base", "questions", "rows"} <= set(
        data
    ):
        raise ResultsError(
            f"{path.name} isn't a results file: it needs `model`, `knowledge_base`,"
            " `questions` and `rows`"
        )
    if not _is_written(data):
        raise ResultsError(
            f"{path.name} isn't a results file as a run writes one: write it again with"
            " make eval-retrieval"
        )
    return data


def _is_written(data: Mapping[str, Any]) -> bool:
    """Whether a results file holds what the table reads of it, each of its kind: the
    model's name, provider and day, the counts, and each row's names and figures."""
    match data:
        case {
            "model": {"name": str(), "provider": str(), "recorded": str(), **rest},
            "knowledge_base": dict() as knowledge,
            "questions": dict() as questions,
            "rows": list() as rows,
        } if isinstance(rest.get("note"), str | None):
            pass
        case _:
            return False
    counted = all(
        isinstance(counts, dict)
        and all(_is_count(counts.get(name)) for name in ("documents", "passages"))
        for counts in knowledge.values()
    ) and all(_is_count(count) for count in questions.values())
    return counted and all(
        isinstance(row, dict)
        and all(isinstance(row.get(name), str) for name in ("language", "kind", "way"))
        and _is_count(row.get("questions"))
        and all(_is_figure(row.get(name)) for name in FIGURES)
        for row in rows
    )


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_figure(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def table(folder: Path) -> str:
    """`RESULTS.md`, from every results file in `folder`, in the order of their names."""
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    sections = [section(read(path)) for path in files]
    if not sections:
        return f"{HEADING}\n\n{NO_RESULTS}\n"
    return "\n".join([f"{HEADING}\n\n{ABOUT}\n", *sections])


def section(data: Mapping[str, Any]) -> str:
    """One model's section of the table: what it is and what was searched, then a row a
    language, kind and way."""
    model = data["model"]
    knowledge: Mapping[str, Mapping[str, int]] = data["knowledge_base"]
    questions: Mapping[str, int] = data["questions"]
    recorded = f"Its vectors were recorded on {model['recorded']}"
    if model.get("note"):
        recorded += f", on {cell(model['note'])}"
    searched = "; ".join(
        f"`{language}`, {counts['documents']:,} documents of {counts['passages']:,} passages"
        for language, counts in knowledge.items()
    )
    asked = ", ".join(f"{count:,} {kind}" for kind, count in questions.items())
    lines = [
        f"### `{cell(model['name'])}`, on `{cell(model['provider'])}`",
        "",
        f"{recorded}. The knowledge base: {searched}. {sum(questions.values()):,} questions,"
        f" each asked in every language: {asked}.",
        "",
        "| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in data["rows"]:
        figures = " | ".join(f"{row[name]:.3f}" for name in FIGURES)
        lines.append(
            f"| `{row['language']}` | {row['kind']} | `{row['way']}` | {row['questions']:,}"
            f" | {figures} |"
        )
    return "\n".join(lines) + "\n"


def cell(text: str) -> str:
    """Text as a table's cell, or a line, holds it: on one line, with its bars escaped."""
    return " ".join(str(text).split()).replace("|", "\\|")
