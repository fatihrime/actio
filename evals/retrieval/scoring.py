"""How the passages found for a question are scored, and the floors the product's search
is held to.

A question's rank is the place, from 1, of the first passage found that is right, among
those a way shows, or `None` when none is: a passage is right when its document and its
heading are one of the question's sections, in either language. Over some questions,
`recall@k` is the share whose rank is `k` at the most, and the MRR the mean of `1 /
rank`, 0 for a question with none.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from evals.retrieval.content import KINDS, Section

RECALLED_AT = (1, 3, 6)
"""The places recall is counted at: the first, the first three, and the six a model is
shown (`actio.knowledge.search.SHOWN_AT_MOST`)."""

ALL = "all"
"""The kind of a row over every kind of question."""


@dataclass(frozen=True, slots=True)
class Floor:
    """The least a figure of the product's search may be, for one language over all its
    kinds of question: its recall@6, and its MRR."""

    recall_at_6: float
    mrr: float


FLOORS: Mapping[str, Floor] = {
    "en": Floor(recall_at_6=0.90, mrr=0.85),
    "tr": Floor(recall_at_6=0.95, mrr=0.85),
}
"""What the product's search (`both`) must keep on the committed knowledge base, questions
and vectors, for each language over all its kinds of question: a run below one says
which, and by how much, and ends with status 1, and so does a test; and so does a run
that has no such row for a language of these. Each is the measured figure less 0.05,
rounded down to a multiple of 0.05, set again on 2026-12-12 once the search's fusion was
set on this eval, the vectors leading and the words re-ranking what they found (ADR 0058,
revision "the vectors lead, and the words re-rank what they found"): English measured
0.983 and 0.944, Turkish 1.000 and 0.929. They were set first from the vectors recorded
that day, with the rankings weighed alike: English 0.917 and 0.762, Turkish 0.983 and
0.813. A change to the reader, the cut, what is embedded or the search that costs more
than that fails."""


@dataclass(frozen=True, slots=True)
class Row:
    """The figures of one way, over the questions of one language and kind, or all of its
    kinds (`ALL`): how many questions, recall at each place of `RECALLED_AT`, and the
    MRR. A row of no questions has every figure 0."""

    language: str
    kind: str
    way: str
    questions: int
    recall_at_1: float
    recall_at_3: float
    recall_at_6: float
    mrr: float


def rank_of(found: Sequence[Section], gold: Collection[Section]) -> int | None:
    """The place, from 1, of the first section of `found` that is one of `gold`, or
    `None` when none is."""
    return next((place for place, section in enumerate(found, start=1) if section in gold), None)


def recall(ranks: Sequence[int | None], at: int) -> float:
    """The share of `ranks` that are `at` at the most: 0 for no ranks."""
    if not ranks:
        return 0.0
    return sum(1 for rank in ranks if rank is not None and rank <= at) / len(ranks)


def mrr(ranks: Sequence[int | None]) -> float:
    """The mean of `1 / rank`, a rank of `None` counted as 0: 0 for no ranks."""
    if not ranks:
        return 0.0
    return sum(1 / rank for rank in ranks if rank is not None) / len(ranks)


def row_of(language: str, kind: str, way: str, ranks: Sequence[int | None]) -> Row:
    """The row of these ranks."""
    at_1, at_3, at_6 = (recall(ranks, at) for at in RECALLED_AT)
    return Row(language, kind, way, len(ranks), at_1, at_3, at_6, mrr(ranks))


@dataclass(frozen=True, slots=True)
class Ranked:
    """A question asked in one language, by its kind, with its rank in each way."""

    language: str
    kind: str
    ranks: Mapping[str, int | None]


def rows_of(ranked: Sequence[Ranked], languages: Sequence[str], ways: Sequence[str]) -> list[Row]:
    """A row for each language, each kind, all kinds first, and each way, in that order."""
    rows = []
    for language in languages:
        for kind in (ALL, *KINDS):
            chosen = [
                each for each in ranked if each.language == language and kind in (ALL, each.kind)
            ]
            rows += [
                row_of(language, kind, way, [each.ranks[way] for each in chosen]) for way in ways
            ]
    return rows


def below_floors(rows: Sequence[Row], floors: Mapping[str, Floor], way: str) -> list[str]:
    """What misses its floor, each in a line: the row of `way` over all the kinds of a
    language of `floors`. A language of `floors` that has no such row, or one of no
    questions, misses both: nothing was searched that could hold them."""
    held = {row.language: row for row in rows if row.kind == ALL and row.way == way}
    missed = []
    for language, floor in floors.items():
        row = held.get(language)
        if row is None or not row.questions:
            missed.append(f"{language}: no question was searched, so its floors hold nothing")
            continue
        for name, figure, least in (
            ("recall@6", row.recall_at_6, floor.recall_at_6),
            ("MRR", row.mrr, floor.mrr),
        ):
            if figure < least:
                missed.append(
                    f"{row.language}: {name} is {figure:.3f}, {least - figure:.3f} below its"
                    f" floor of {least:.2f}"
                )
    return missed
