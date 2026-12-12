"""The scoring's arithmetic, as pure functions on hand-made rankings: a question's rank,
recall at each place, the MRR, the rows by language, kind and way, and the floors."""

import pytest
from evals.retrieval.scoring import (
    ALL,
    Floor,
    Ranked,
    below_floors,
    mrr,
    rank_of,
    recall,
    row_of,
    rows_of,
)

RIGHT = ("en/1-models.md", "Models > Lumo > Frame and sizes")
TWIN = ("tr/1-modeller.md", "Modeller > Lumo > Kadro ve bedenler")
GOLD = frozenset({RIGHT, TWIN})


def other(number: int) -> tuple[str, str]:
    return ("en/2-warranty.md", f"Warranty > Section {number}")


def test_a_right_passage_first_third_and_sixth() -> None:
    assert rank_of([RIGHT, other(1), other(2)], GOLD) == 1
    assert rank_of([other(1), other(2), RIGHT, other(3)], GOLD) == 3
    assert rank_of([other(1), other(2), other(3), other(4), other(5), TWIN], GOLD) == 6


def test_no_right_passage_is_no_rank() -> None:
    assert rank_of([other(number) for number in range(6)], GOLD) is None
    assert rank_of([], GOLD) is None


def test_a_section_is_its_document_and_heading_both() -> None:
    elsewhere = ("en/3-service.md", RIGHT[1])
    assert rank_of([elsewhere, other(1)], GOLD) is None


def test_of_several_right_passages_the_first_counts() -> None:
    assert rank_of([other(1), TWIN, RIGHT, RIGHT], GOLD) == 2


def test_recall_at_each_place() -> None:
    ranks = [1, 2, 3, 6, None]
    assert recall(ranks, 1) == pytest.approx(1 / 5)
    assert recall(ranks, 3) == pytest.approx(3 / 5)
    assert recall(ranks, 6) == pytest.approx(4 / 5)


def test_mrr_is_the_mean_of_one_over_the_rank() -> None:
    assert mrr([1, 2, 4, None]) == pytest.approx((1 + 1 / 2 + 1 / 4 + 0) / 4)
    assert mrr([None, None]) == 0


def test_a_row_of_no_questions_is_all_zero() -> None:
    row = row_of("en", "exact", "both", [])
    assert (row.questions, row.recall_at_1, row.recall_at_3, row.recall_at_6, row.mrr) == (
        0,
        0,
        0,
        0,
        0,
    )


def test_a_row_says_its_figures() -> None:
    row = row_of("tr", "clear", "words", [1, 3, None, 5])
    assert row.questions == 4
    assert row.recall_at_1 == pytest.approx(1 / 4)
    assert row.recall_at_3 == pytest.approx(2 / 4)
    assert row.recall_at_6 == pytest.approx(3 / 4)
    assert row.mrr == pytest.approx((1 + 1 / 3 + 1 / 5) / 4)


def test_rows_by_language_kind_and_way() -> None:
    ranked = [
        Ranked("en", "clear", {"both": 1, "words": None}),
        Ranked("en", "exact", {"both": 2, "words": 1}),
        Ranked("tr", "clear", {"both": None, "words": 4}),
    ]
    rows = rows_of(ranked, ["en", "tr"], ["both", "words"])
    assert [(row.language, row.kind, row.way) for row in rows[:4]] == [
        ("en", ALL, "both"),
        ("en", ALL, "words"),
        ("en", "clear", "both"),
        ("en", "clear", "words"),
    ]
    assert len(rows) == 2 * 4 * 2
    by = {(row.language, row.kind, row.way): row for row in rows}
    assert by["en", ALL, "both"].questions == 2
    assert by["en", ALL, "both"].mrr == pytest.approx((1 + 1 / 2) / 2)
    assert by["en", "exact", "words"].recall_at_1 == 1
    assert by["en", "follow-up", "both"].questions == 0
    assert by["tr", ALL, "words"].recall_at_3 == 0
    assert by["tr", ALL, "words"].recall_at_6 == 1


def test_below_the_floors_says_which_and_by_how_much() -> None:
    rows = [
        row_of("en", ALL, "both", [1, None]),
        row_of("en", ALL, "words", [None, None]),
        row_of("en", "clear", "both", [None, None]),
        row_of("tr", ALL, "both", [1, 1]),
    ]
    floors = {"en": Floor(recall_at_6=0.6, mrr=0.5), "tr": Floor(recall_at_6=1.0, mrr=1.0)}
    assert below_floors(rows, floors, "both") == [
        "en: recall@6 is 0.500, 0.100 below its floor of 0.60",
    ]
    assert below_floors(rows, {"en": Floor(recall_at_6=0.5, mrr=0.5)}, "both") == []


def test_a_language_with_floors_and_no_question_searched_holds_none() -> None:
    """A run on a knowledge base that lost a language's folder must not say its floors
    held: neither with no row for the language, nor with a row of no questions."""
    rows = [row_of("en", ALL, "both", [1, 1]), row_of("tr", ALL, "both", [])]
    lowest = Floor(recall_at_6=0.0, mrr=0.0)
    assert below_floors(rows, {"en": lowest}, "both") == []
    assert below_floors(rows, {"fr": lowest}, "both") == [
        "fr: no question was searched, so its floors hold nothing"
    ]
    assert below_floors(rows, {"en": lowest, "tr": lowest}, "both") == [
        "tr: no question was searched, so its floors hold nothing"
    ]
    # The row of another way, or of one kind, is none of the product's over all kinds.
    assert below_floors([row_of("en", ALL, "words", [1])], {"en": lowest}, "both") == [
        "en: no question was searched, so its floors hold nothing"
    ]
