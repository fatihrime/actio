"""The eval's results: a JSON file for each run, and the table of them, `RESULTS.md`.

A results file holds the run, by its name, and whether it is one of the runs compared
(`evals.retrieval.compared`) or the models file's own model's; the model, by its name on
its server and the provider it was asked on, when its vectors were recorded and what that
run noted of the machine, how many numbers its vectors have, and what it was sent before
a question and before a passage; the knowledge base's documents and passages by language;
the questions, by kind, each asked in every language; and the rows
(`evals.retrieval.scoring.Row`). Written with its keys sorted, two spaces a level and a
final newline, so that two runs' files differ line by line, and nothing that changes
from run to run of the same vectors: a run that changed nothing writes the same bytes.

The table is written from every file of the results folder, and from nothing else, so
that a test can hold the committed `RESULTS.md` to the committed results: the models
file's model's section first, then the runs compared, by their names, and with two files
or more a summary of them all before the sections.
"""

import dataclasses
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evals.retrieval.scoring import ALL, Row

from actio.knowledge.models import VECTOR_LENGTH

HEADING = "## Results"
NO_RESULTS = (
    "No run has written results yet. `make eval-retrieval` writes them, a file for each"
    " run, into `evals/retrieval/results/`, and this table from them."
)
ABOUT = (
    "Written by the eval's runner from its files in `evals/retrieval/results/`, a section"
    " for each run: the models file's model that embeds first, then the runs compared, of"
    " `evals/retrieval/compared.toml`, by their names. Every question is searched among the"
    " passages of all the knowledge base's documents together, both languages', three"
    " ways, each cut to the six passages a model is shown: `both`, the product's search,"
    " its rankings by vectors and by words fused; `vectors`, its rankings by vectors alone,"
    " fused; `words`, its rankings by words alone, fused. A passage is right when it is"
    " under the question's section, in either language. A question's rank is the place of"
    " the first right passage; recall@k is the share of questions ranked k or better, and"
    " MRR the mean of 1 / rank, 0 for a question with none."
)
SUMMARY_HEADING = "### Side by side"
SUMMARY = (
    "One row for each run and language, over all kinds of question: recall@1, recall@6"
    " and MRR by `vectors`, the rankings by vectors alone, then by `both`, the product's"
    " search. The models file's model that embeds comes first, then the runs compared, by"
    " their names."
)
FIGURES = ("recall_at_1", "recall_at_3", "recall_at_6", "mrr")
"""A row's figures, in the table's order."""
TITLES = {
    "recall_at_1": "Recall@1",
    "recall_at_3": "Recall@3",
    "recall_at_6": "Recall@6",
    "mrr": "MRR",
}
"""Each figure, as a column's title says it."""
SUMMED = ("recall_at_1", "recall_at_6", "mrr")
"""The figures of a row the summary says, in its order."""
SUMMED_WAYS = ("vectors", "both")
"""The ways the summary says, in its order: the rankings by vectors alone, then the
product's search."""
COMPARED_FILE = "evals/retrieval/compared.toml"
"""The file of the runs compared, as a section names it."""


class ResultsError(Exception):
    """A results file that can't be read: one line that says which, and why."""


def file_name_of(model: str) -> str:
    """A model's name as a file's or a folder's: each character but a letter, a digit, a
    dot, a dash and an underscore made a dash."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", model)


def path_of(folder: Path, run: str) -> Path:
    """The results file of a run, by its name: for the models file's model, the model's
    name as a file's (`file_name_of`)."""
    return folder / f"{file_name_of(run)}.json"


def text_of(data: Mapping[str, Any]) -> str:
    """A results file's text: its keys sorted, two spaces a level, a final newline."""
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def data_of(
    model: Mapping[str, Any],
    knowledge: Mapping[str, Mapping[str, int]],
    questions: Mapping[str, int],
    rows: Sequence[Row],
    *,
    run: str,
    compared: bool,
) -> dict[str, Any]:
    """What a results file holds: `run`, `compared`, `model`, `knowledge_base` by
    language, `questions` by kind, and `rows`, each figure rounded to four places."""
    return {
        "run": run,
        "compared": compared,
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
    """Writes a run's results file, in the place of the one there. Its path."""
    path = path_of(folder, data["run"])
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
    run's name and whether it is compared, the model's name, provider, day, length and
    prefixes, the counts, and each row's names and figures."""
    match data:
        case {
            "run": str() as run,
            "compared": bool(),
            "model": {
                "name": str(),
                "provider": str(),
                "recorded": str(),
                "length": length,
                "question_prefix": str(),
                "passage_prefix": str(),
                **rest,
            },
            "knowledge_base": dict() as knowledge,
            "questions": dict() as questions,
            "rows": list() as rows,
        } if run and _is_count(length) and length >= 1 and isinstance(rest.get("note"), str | None):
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
    """`RESULTS.md`, from every results file in `folder`: the models file's model's
    first, then the runs compared, each in the order of the runs' names, and with two
    files or more the summary before them."""
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    read_ = sorted(
        ((read(path), path.name) for path in files),
        key=lambda each: (each[0]["compared"], each[0]["run"], each[1]),
    )
    ordered = [data for data, _ in read_]
    if not ordered:
        return f"{HEADING}\n\n{NO_RESULTS}\n"
    summed = [summary(ordered)] if len(ordered) > 1 else []
    return "\n".join([f"{HEADING}\n\n{ABOUT}\n", *summed, *(section(data) for data in ordered)])


def summary(ordered: Sequence[Mapping[str, Any]]) -> str:
    """The summary of the results, in their order: a row for each run and language, over
    all kinds of question, of the figures `SUMMED` of each way of `SUMMED_WAYS`, a dash
    for a figure the file has no row of."""
    figures = " | ".join(f"{TITLES[name]}, `{way}`" for way in SUMMED_WAYS for name in SUMMED)
    lines = [
        SUMMARY_HEADING,
        "",
        SUMMARY,
        "",
        f"| Run | Model | Length | Language | {figures} |",
        "|---|---|---|---|" + "---|" * (len(SUMMED_WAYS) * len(SUMMED)),
    ]
    for data in ordered:
        model = data["model"]
        over_all = {
            (row["language"], row["way"]): row for row in data["rows"] if row["kind"] == ALL
        }
        for language in dict.fromkeys(language for language, _ in over_all):
            said = " | ".join(
                f"{over_all[language, way][name]:.3f}"
                if (language, way) in over_all
                else "\N{EN DASH}"
                for way in SUMMED_WAYS
                for name in SUMMED
            )
            lines.append(
                f"| `{cell(data['run'])}` | `{cell(model['name'])}` | {model['length']:,}"
                f" | `{cell(language)}` | {said} |"
            )
    return "\n".join(lines) + "\n"


def section(data: Mapping[str, Any]) -> str:
    """One run's section of the table: what it is, its vectors and what its model was
    sent, what was searched, then a row a language, kind and way."""
    model = data["model"]
    knowledge: Mapping[str, Mapping[str, int]] = data["knowledge_base"]
    questions: Mapping[str, int] = data["questions"]
    heading = f"`{cell(model['name'])}`, on `{cell(model['provider'])}`"
    said = []
    if data["compared"]:
        heading = f"`{cell(data['run'])}`: {heading}"
        said.append(f"The run `{cell(data['run'])}` of `{COMPARED_FILE}`.")
    length = model["length"]
    recorded = f"Its vectors, of {length:,} numbers,"
    if length < VECTOR_LENGTH:
        recorded += f" padded with zeros to the {VECTOR_LENGTH:,} a passage keeps,"
    recorded += f" were recorded on {model['recorded']}"
    if model.get("note"):
        recorded += f", on {cell(model['note'])}"
    said += [f"{recorded}.", sent_before(model["question_prefix"], model["passage_prefix"])]
    searched = "; ".join(
        f"`{language}`, {counts['documents']:,} documents of {counts['passages']:,} passages"
        for language, counts in knowledge.items()
    )
    asked = ", ".join(f"{count:,} {kind}" for kind, count in questions.items())
    said.append(
        f"The knowledge base: {searched}. {sum(questions.values()):,} questions, each asked"
        f" in every language: {asked}."
    )
    lines = [
        f"### {heading}",
        "",
        " ".join(said),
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


def sent_before(question_prefix: str, passage_prefix: str) -> str:
    """What a section says its model was sent before a question and before a passage:
    each prefix as a JSON string in code, so that a newline and a space at its end are
    seen, or that it was sent nothing."""
    if not question_prefix and not passage_prefix:
        return "The model was sent nothing before a question or a passage."
    question, passage = (
        code(json.dumps(prefix, ensure_ascii=False)) if prefix else "nothing"
        for prefix in (question_prefix, passage_prefix)
    )
    return f"The model was sent {question} before a question, and {passage} before a passage."


def code(text: str) -> str:
    """Text as Markdown's code shows it, on one line: between more backticks than any run
    of them in it."""
    longest = max((len(run) for run in re.findall("`+", text)), default=0)
    fence = "`" * (longest + 1)
    return f"{fence} {text} {fence}" if longest else f"{fence}{text}{fence}"


def cell(text: str) -> str:
    """Text as a table's cell, or a line, holds it: on one line, with its bars escaped."""
    return " ".join(str(text).split()).replace("|", "\\|")
