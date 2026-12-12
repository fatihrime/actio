"""What the retrieval eval's tests need: `scripts` importable, and what every test that
holds the committed figures shares, the knowledge base read once and one scored run.

The eval's runner reads the models file as `make preflight` does, with
`scripts.preflight`. `python -m evals.retrieval` runs from the repository's root, which is
then on the path, and pytest's is not: pytest makes `scripts` a package, a namespace one
of its folder, when it imports a test of `scripts/tests`, and these tests may run without
those. So it is made here the same way, when nothing has made it yet.

The scored run is one for the whole session: the committed knowledge base, questions and
vectors, searched on a database of its own on the session's Postgres (the root
`conftest.py`), as a run of the eval searches them.
"""

import importlib.machinery
import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from evals.retrieval.content import Document, Question
    from evals.retrieval.scoring import Row
    from evals.retrieval.searching import Searched
    from evals.retrieval.store import Store

ROOT = Path(__file__).resolve().parents[3]

if "scripts" not in sys.modules:
    spec = importlib.machinery.PathFinder.find_spec("scripts", [str(ROOT)])
    assert spec is not None, "the repository's scripts folder isn't there"
    sys.modules["scripts"] = importlib.util.module_from_spec(spec)


@dataclass(frozen=True)
class Committed:
    """A run of the eval on the committed content: what each way found for each case, the
    rows, every text the run asks for, and the store it was scored from."""

    found: "list[Searched]"
    rows: "list[Row]"
    texts: set[str]
    kept: "Store"


@pytest.fixture(scope="session")
def knowledge() -> "list[Document]":
    """The committed knowledge base, read by the product's reader."""
    from evals.retrieval.content import read_knowledge
    from evals.retrieval.runner import KNOWLEDGE

    return read_knowledge(KNOWLEDGE)


@pytest.fixture(scope="session")
def questions(knowledge: "list[Document]") -> "list[Question]":
    """The committed questions."""
    from evals.retrieval.content import read_questions
    from evals.retrieval.runner import QUESTIONS

    return read_questions(QUESTIONS, knowledge)


@pytest.fixture(scope="session")
def model() -> str:
    """The model the shipped models file embeds texts with, whose vectors are committed."""
    from scripts import preflight

    embeddings = preflight.read(preflight.DEFAULT_MODELS_FILE).embeddings
    assert embeddings is not None
    return embeddings.model


@pytest.fixture(scope="session")
def committed(
    postgres_url: str, knowledge: "list[Document]", questions: "list[Question]", model: str
) -> Committed:
    """One run of the eval on the committed content, as `make eval-retrieval` runs it,
    for every test that holds its figures."""
    from evals.retrieval import postgres, runner, searching, store
    from evals.retrieval.content import languages_of
    from evals.retrieval.results import file_name_of

    languages = languages_of(knowledge)
    cases = searching.cases_of(questions, languages)
    texts = searching.texts_asked(knowledge, cases)
    kept = store.read(runner.VECTORS / file_name_of(model))
    missing = [text for text in texts if kept.vector_of(text) is None]
    assert not missing, (
        f"{len(missing)} texts have no recorded vector: make eval-retrieval args=--record"
    )
    vectors = {text: kept.vectors[store.key_of(text)] for text in texts}
    with postgres.database_on(postgres_url) as database:
        found = runner.searched_within(database, knowledge, cases, vectors)
    return Committed(found, runner.rows_of(found, languages), texts, kept)
