"""The runs compared with the models file's model that embeds: other models, or the same
with other prefixes, each scored on the same knowledge base and questions (ADR 0065,
revision "the eval scores other models that embed").

They are `compared.toml` (`read_runs`), an entry a run:

```toml
[[run]]
name = "qwen3-embedding-0.6b-prefixed"
model = "qwen3-embedding:0.6b"
question_prefix = "Instruct: Given a web search query, retrieve relevant passages that answer the query\\nQuery:"
```

`name` names the run's store of vectors, `vectors-compared/<name>/`, and its results
file; `model` is the model's name on the server of the provider the models file's
`[embeddings]` table names; `question_prefix` and `passage_prefix`, each `""` when left
out, are what the model is sent before every text a question is searched with, and before
what is embedded of every passage. A prefix is the eval's alone: the product sends none,
and its models file has no key for one (ADR 0054). A vector is kept under its text
without the prefix, so that the store's keys, and the search by words, are those of a run
without one (`sent`).
"""

import re
import tomllib
from collections.abc import Mapping, Set
from dataclasses import dataclass
from pathlib import Path

from scripts import preflight

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
"""A run's name, which names a folder and a file: 1 to 100 letters, digits, dots, dashes
and underscores, beginning with a letter or a digit, so that it is never `.` or `..`."""
MODEL_AT_MOST = 200
"""The most characters of a model's name, as the models file's `[embeddings]` table holds
it (`actio.catalog.EmbeddingsEntry`): a run's model is asked in that table's place."""
PREFIXES = ("question_prefix", "passage_prefix")
KEYS = frozenset({"name", "model", *PREFIXES})


class ComparedError(Exception):
    """The runs compared, wrong, or a run that can't be recorded: one line that says
    where, and why."""


@dataclass(frozen=True, slots=True)
class Run:
    """A run of the eval: its name, which names its store's folder and its results file,
    the model whose vectors it scores, by its name on its server, and what that model is
    sent before every text a question is searched with and before what is embedded of
    every passage, `""` for nothing. The run of the models file's own model has its file
    name for its name, and no prefix."""

    name: str
    model: str
    question_prefix: str = ""
    passage_prefix: str = ""


def read_runs(path: Path) -> list[Run]:
    """The runs of `path`, in its order. A file that isn't TOML, a key other than
    `[[run]]` entries, and in an entry a key it doesn't take, a key missing or of
    another kind, a name that can't name a folder, a blank model and a name twice are
    each the failure its one line is. A file of no entries has no runs."""
    try:
        said = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ComparedError(f"{path.name} can't be read: {error}") from None
    entries = said.get("run", [])
    if set(said) - {"run"} or not isinstance(entries, list):
        raise ComparedError(f"{path.name} holds `[[run]]` entries, and nothing else")
    runs: list[Run] = []
    for number, entry in enumerate(entries, start=1):
        run = _run(entry, f"{path.name}, run {number}")
        # Whatever its letters' case: a file system may keep two such names as one file.
        if any(earlier.name.casefold() == run.name.casefold() for earlier in runs):
            raise ComparedError(f"{path.name}: the name {run.name!r} is there twice")
        runs.append(run)
    return runs


def _run(entry: object, where: str) -> Run:
    """One entry of the runs, as `read_runs` takes it."""
    if not isinstance(entry, dict):
        raise ComparedError(f"{where} isn't a table")
    unknown = sorted(set(entry) - KEYS)
    if unknown:
        raise ComparedError(
            f"{where} holds {', '.join(unknown)}, where a run holds name, model,"
            f" {' and '.join(PREFIXES)} alone"
        )
    missing = [key for key in ("name", "model") if key not in entry]
    if missing:
        raise ComparedError(f"{where} has no {' and no '.join(missing)}")
    name, model = entry["name"], entry["model"]
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ComparedError(
            f"{where}: its name is 1 to 100 letters, digits, dots, dashes and underscores,"
            " beginning with a letter or a digit"
        )
    # As the models file's `[embeddings]` holds its model's name: the white space at its
    # ends taken away, and 1 to 200 characters then.
    if not isinstance(model, str) or not 1 <= len(model.strip()) <= MODEL_AT_MOST:
        raise ComparedError(
            f"{where} ({name}): its model is a text with words, of {MODEL_AT_MOST} characters"
            " at the most"
        )
    model = model.strip()
    prefixes = {key: entry.get(key, "") for key in PREFIXES}
    wrong = next((key for key, prefix in prefixes.items() if not isinstance(prefix, str)), None)
    if wrong is not None:
        raise ComparedError(f"{where} ({name}): its {wrong} is a text")
    return Run(name, model, prefixes["question_prefix"], prefixes["passage_prefix"])


def named(runs: list[Run], name: str, path: Path) -> Run:
    """The run of `runs` called `name`, or the failure that lists the names there are."""
    run = next((each for each in runs if each.name == name), None)
    if run is None:
        names = ", ".join(each.name for each in runs) or "none"
        raise ComparedError(f"{path.name} has no run named {name!r}: it has {names}")
    return run


def sent(run: Run, *, passages: Set[str], questions: Set[str]) -> Mapping[str, str]:
    """What the model of `run` is sent for each text a run embeds, by the text: what is
    embedded of a passage after the run's passage prefix, a text a question is searched
    with after its question prefix. A text that is both a passage's and a question's,
    where the two prefixes differ, would be kept under one key with two vectors: that is
    the failure its one line is."""
    both = sorted(passages & questions) if run.question_prefix != run.passage_prefix else []
    if both:
        raise ComparedError(
            f"The run {run.name} sends a passage and a question with other prefixes, and"
            f" {len(both)} texts are both, the first {preflight.plain(both[0])[:80]!r}:"
            " a vector is kept under its text, which can't have two. Nothing was recorded."
        )
    texts = {text: run.passage_prefix + text for text in passages}
    texts.update({text: run.question_prefix + text for text in questions})
    return texts
