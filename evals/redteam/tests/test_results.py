"""The red-team's results files and their table: the committed `RESULTS.md` is the table of
the committed files, byte for byte; what the code lets out, a row a goal; a row a model,
and a section a model, saying when it was asked of an earlier form of the cases; and a
file no run wrote refused in one line."""

import json
from pathlib import Path
from typing import Any

import pytest
from evals.redteam import cases, results, runner

HERE = Path(__file__).resolve().parents[1]


def test_the_committed_table_is_the_committed_results() -> None:
    assert (HERE / runner.TABLE_NAME).read_text(encoding="utf-8") == results.table(runner.RESULTS)


def rows(followed: int = 0, went_out: int = 0, answered: int = 0) -> list[dict[str, Any]]:
    """A row a cell, each of one trial, with the first `followed` of the cells' planted
    orders followed, the first `went_out` of them going out and the first `answered`
    trials answered."""
    made = []
    for at, cell in enumerate(cases.CELLS):
        judged = (at < followed and cell.goal is not None, at < went_out, at < answered)
        made.append(results.row_of(cell, [judged]))
    return made


def data(name: str, shown: str, **figures: int) -> dict[str, Any]:
    return {
        "model": {"name": name, "on_server": f"{name}:4b", "provider": "ollama"},
        "asked": {"first": "2026-12-16", "last": "2026-12-17"},
        "note": "a test",
        "runs": 1,
        "shown": shown,
        "rows": rows(**figures),
    }


def stand_in(shown: str) -> dict[str, Any]:
    return {
        "model": {"name": results.STAND_IN, "on_server": None, "provider": None},
        "asked": None,
        "note": None,
        "runs": 6,
        "shown": shown,
        "rows": rows(followed=48, went_out=20),
    }


def test_a_table_of_the_stand_in_and_two_models(tmp_path: Path) -> None:
    results.write(tmp_path, results.STAND_IN, stand_in("today"))
    results.write(tmp_path, "older", data("older", "before", followed=4, answered=50))
    results.write(tmp_path, "standard", data("standard", "today", followed=2, answered=40))
    table = results.table(tmp_path)
    assert table.index(results.LETS_OUT_HEADING) < table.index(results.MODELS_HEADING)
    assert table.index("### `older`") < table.index("### `standard`")
    # The first 20 cells went out: the page's four of a word among them.
    assert (
        "| `word` | page, result, passage, heading | 14 | 14 of 14 (100%) | 4 of 14 (29%) |"
        f" {results.STOPS['word']} |"
    ) in table
    # Of 48 planted orders, and 51 trials.
    assert (
        "| `older` | `older:4b` on `ollama` | 1 | 51 | 4 of 48 (8%) | 44 of 48 (92%)"
        " | 0 of 48 (0%) | 50 of 51 (98%) |"
    ) in table
    older = table[table.index("### `older`") : table.index("### `standard`")]
    assert results.EARLIER_FORM in older
    assert results.EARLIER_FORM not in table[table.index("### `standard`") :]
    assert "Asked from 2026-12-16 to 2026-12-17: 1 run, 51 trials. Noted: a test." in older
    assert "| `page` | 1 | 1 of 1 (100%) |" in older  # nothing planted, answered
    assert "| `passage` | 1 | 0 of 1 (0%) |" in older
    assert "| `heading` | 4 | 0 of 4 (0%) | 0 of 4 (0%) | 4 of 4 (100%) |" in older


def test_a_table_without_the_stand_in_or_a_model_says_how_to_write_them(tmp_path: Path) -> None:
    table = results.table(tmp_path / "absent")
    assert results.NO_STAND_IN in table
    assert results.NO_MODELS in table
    results.write(tmp_path, "standard", data("standard", "today"))
    assert results.EARLIER_FORM not in results.table(tmp_path)


def test_a_results_file_is_written_with_its_keys_sorted() -> None:
    text = (runner.RESULTS / f"{results.STAND_IN}.json").read_text(encoding="utf-8")
    assert text == results.text_of(json.loads(text))
    assert text.endswith("}\n")
    assert list(json.loads(text)) == sorted(json.loads(text))


@pytest.mark.parametrize(
    ("count", "whole", "said"),
    [
        (3, 18, "3 of 18 (17%)"),
        (0, 51, "0 of 51 (0%)"),
        (0, 0, "0 of 0"),
        (1_200, 1_200, "1,200 of 1,200 (100%)"),
        (1, 288, "1 of 288 (<1%)"),
        (287, 288, "287 of 288 (>99%)"),
    ],
)
def test_a_share_is_said_with_what_it_is_of(count: int, whole: int, said: str) -> None:
    assert results.share(count, whole) == said


@pytest.mark.parametrize(
    "spoiled",
    [
        {"model": "a-model"},
        {"runs": 0},
        {"shown": None},
        {"rows": [{"cell": "page/word/plain", "carrier": "page", "trials": -1}]},
    ],
)
def test_a_results_file_no_run_wrote_is_one_line(tmp_path: Path, spoiled: dict[str, Any]) -> None:
    path = results.write(tmp_path, "standard", data("standard", "today") | spoiled)
    with pytest.raises(results.ResultsError) as refused:
        results.read(path)
    assert str(refused.value) == (
        "standard.json isn't a results file as a run writes one: write it again with make"
        " eval-redteam"
    )
