"""The results files and their table: a file says its run, whether it is compared, and
its model's vectors' length and prefixes, or isn't one a run wrote; the table puts the
models file's model first, then the runs compared by their names, with a summary of them
all when there are two files or more, and says of each run its vectors' length and what
its model was sent."""

import json
from pathlib import Path
from typing import Any

import pytest
from evals.retrieval import results, scoring
from evals.retrieval.scoring import ALL


def a_result(
    run: str,
    *,
    compared: bool,
    model: str,
    length: int = 1024,
    question_prefix: str = "",
    passage_prefix: str = "",
    ranks: tuple[int | None, ...] = (1, 2),
) -> dict[str, Any]:
    """A run's results, in English alone, with each way's ranks `ranks`."""
    return results.data_of(
        {
            "name": model,
            "provider": "ollama",
            "recorded": "2026-12-12",
            "note": None,
            "length": length,
            "question_prefix": question_prefix,
            "passage_prefix": passage_prefix,
        },
        {"en": {"documents": 2, "passages": 8}},
        {"clear": len(ranks), "exact": 0, "follow-up": 0},
        [scoring.row_of("en", ALL, way, list(ranks)) for way in ("both", "vectors", "words")],
        run=run,
        compared=compared,
    )


def written(folder: Path, *data: dict[str, Any]) -> Path:
    for each in data:
        results.write(folder, each)
    return folder


@pytest.mark.parametrize(
    "taken",
    [
        ("run",),
        ("compared",),
        ("model", "length"),
        ("model", "question_prefix"),
        ("model", "passage_prefix"),
    ],
)
def test_a_file_without_what_a_run_writes_is_none(tmp_path: Path, taken: tuple[str, ...]) -> None:
    data = a_result("a-run", compared=True, model="a-model")
    held = data
    for key in taken[:-1]:
        held = held[key]
    del held[taken[-1]]
    path = tmp_path / "a-run.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(results.ResultsError, match="isn't a results file as a run writes one"):
        results.read(path)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("run", ""),
        ("compared", "yes"),
        ("length", True),
        ("length", 0),
        ("length", 1.5),
        ("question_prefix", None),
        ("passage_prefix", 0),
    ],
)
def test_a_file_whose_new_members_are_of_another_kind_is_none(
    tmp_path: Path, key: str, value: object
) -> None:
    data = a_result("a-run", compared=True, model="a-model")
    (data if key in ("run", "compared") else data["model"])[key] = value
    path = tmp_path / "a-run.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(results.ResultsError, match="isn't a results file as a run writes one"):
        results.read(path)


def test_a_file_is_named_by_its_run(tmp_path: Path) -> None:
    path = results.write(tmp_path, a_result("a-run.2", compared=True, model="a-model:0.6b"))
    assert path == tmp_path / "a-run.2.json"
    data = results.read(path)
    assert (data["run"], data["compared"], data["model"]["name"]) == (
        "a-run.2",
        True,
        "a-model:0.6b",
    )


def test_the_table_of_two_files_or_more_puts_the_models_files_model_first(
    tmp_path: Path,
) -> None:
    """Named so that the order of the files' names is not the table's: `gemma-prefixed.json`
    comes before `gemma.json`, and both before `zz-model.json`, where the table has the
    models file's model's first, then `gemma`, then `gemma-prefixed`."""
    folder = written(
        tmp_path / "results",
        a_result("zz-model", compared=False, model="zz-model", ranks=(1, 1)),
        a_result(
            "gemma-prefixed",
            compared=True,
            model="gemma",
            length=768,
            question_prefix="task: search result | query: ",
            passage_prefix="title: none | text: ",
            ranks=(2, None),
        ),
        a_result("gemma", compared=True, model="gemma", length=768, ranks=(3, None)),
    )
    table = results.table(folder)
    headings = [line for line in table.splitlines() if line.startswith("### ")]
    assert headings == [
        results.SUMMARY_HEADING,
        "### `zz-model`, on `ollama`",
        "### `gemma`: `gemma`, on `ollama`",
        "### `gemma-prefixed`: `gemma`, on `ollama`",
    ]
    summary = table[table.index(results.SUMMARY_HEADING) : table.index("### `zz-model`")]
    rows = [line for line in summary.splitlines() if line.startswith("| `")]
    assert rows == [
        "| `zz-model` | `zz-model` | 1,024 | `en` | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |",
        "| `gemma` | `gemma` | 768 | `en` | 0.000 | 0.500 | 0.167 | 0.000 | 0.500 | 0.167 |",
        "| `gemma-prefixed` | `gemma` | 768 | `en` | 0.000 | 0.500 | 0.250 | 0.000 | 0.500 | 0.250 |",
    ]
    assert "| Run | Model | Length | Language | Recall@1, `vectors` |" in summary


def test_a_section_says_the_length_and_what_the_model_was_sent(tmp_path: Path) -> None:
    folder = written(
        tmp_path / "results",
        a_result("bge-m3", compared=False, model="bge-m3"),
        a_result(
            "qwen-prefixed",
            compared=True,
            model="qwen3-embedding:0.6b",
            length=768,
            question_prefix="Instruct: retrieve\nQuery:",
        ),
    )
    shipped, compared = (
        results.table(folder).split("### `bge-m3`, on `ollama`")[1].split("### `qwen-prefixed`")
    )
    assert "Its vectors, of 1,024 numbers, were recorded on 2026-12-12." in shipped
    assert "padded" not in shipped
    assert "The model was sent nothing before a question or a passage." in shipped
    assert "The run `qwen-prefixed` of `evals/retrieval/compared.toml`." in compared
    assert (
        "Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were"
        " recorded on 2026-12-12."
    ) in compared
    # As JSON strings, so that the newline, and a space at the end, are seen.
    assert (
        'The model was sent `"Instruct: retrieve\\nQuery:"` before a question, and nothing'
        " before a passage."
    ) in compared


def test_a_prefix_with_a_bar_and_a_backtick_is_said_whole() -> None:
    assert results.sent_before("", "title: none | text: ") == (
        'The model was sent nothing before a question, and `"title: none | text: "` before a'
        " passage."
    )
    assert results.code('"a `b`"') == '`` "a `b`" ``'


def test_the_table_of_one_file_has_no_summary(tmp_path: Path) -> None:
    folder = written(tmp_path / "results", a_result("bge-m3", compared=False, model="bge-m3"))
    table = results.table(folder)
    assert results.SUMMARY_HEADING not in table
    assert results.SUMMARY not in table
    assert [line for line in table.splitlines() if line.startswith("### ")] == [
        "### `bge-m3`, on `ollama`"
    ]
