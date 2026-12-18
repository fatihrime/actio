"""The eval's runner: the committed figures hold their floors and are what the committed
results and table say; the mechanics, on a knowledge base of the test's own with the fake
model's vectors, made of a text's words alone, so that the test knows beforehand what each
way finds; the texts a question is searched with, held to a turn's route's; the command
line; the runs compared, their prefixes and their vectors' lengths; and the throwaway
Postgres a run starts.

Every test that starts a process or a container is bounded: the product's reader gives
its child process `READ_WITHIN_S`, a run's search `runner.SEARCHED_WITHIN_S`, and the
throwaway container its own waits, made short here."""

import asyncio
import io
import json
import math
import os
import signal
import subprocess
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import httpx2
import psycopg
import pytest
from evals.retrieval import postgres, results, runner, scoring, searching, stopping, store
from evals.retrieval.content import (
    Asked,
    Document,
    Kind,
    Question,
    languages_of,
    read_knowledge,
    read_questions,
)
from evals.retrieval.scoring import ALL
from evals.retrieval.tests.conftest import Committed
from psycopg import sql

from actio import catalog as catalogs
from actio.catalog import CatalogFile
from actio.chat.starting import _embedded
from actio.chat.turns import QUESTIONS_BEFORE
from actio_fakellm.app import create_app as create_fake_llm
from actio_fakellm.app import vector_of

HERE = Path(__file__).resolve().parents[1]

MODELS = """# Models

## Kestrel

### Brakes

The Kestrel stops with hydraulic discs.

### Bell

The Kestrel rings a brass bell.

## Osprey

### Brakes

The Osprey stops with rim pads.

### Bell

The Osprey rings a chrome bell.
"""
CODES = """# Codes

## E-77

E-77 means that the lamp is loose.

## Frames

Frames are covered for ten years.

## Tyres

Pump the tyres to four bar.

## Chain

Oil the chain every week.
"""
"""A knowledge base of the test's own, eight passages in two documents, in English alone,
every word of it made up for the test."""

OSPREY_BRAKES = ("en/a.md", "Models > Osprey > Brakes")
OSPREY_BELL = ("en/a.md", "Models > Osprey > Bell")
KESTREL_BELL = ("en/a.md", "Models > Kestrel > Bell")
E_77 = ("en/b.md", "Codes > E-77")

MODELS_FILE = """default = "standard"

[embeddings]
provider = "fake"
model = "fake-chat"

[providers.fake]
kind = "openai-compatible"
url = "{url}"

[models.standard]
title = "Standard"
provider = "fake"
model = "fake-chat"
context_window = 8192
max_output_tokens = 1024
"""
FAKE_URL = "http://fakellm/v1"
NOWHERE_URL = "http://127.0.0.1:1/v1"

QUESTIONS = """[[question]]
id = "osprey-brakes"
kind = "clear"
en.asked = "Which brakes stop the Osprey?"
en.document = "en/a.md"
en.heading = "Models > Osprey > Brakes"

[[question]]
id = "unfair"
kind = "clear"
en.asked = "What does E-77 mean?"
en.document = "en/a.md"
en.heading = "Models > Kestrel > Bell"
"""
"""Two questions: a fair one, and one whose section shares no word with it, which the six
shown don't hold."""
FOLLOW_UP = """
[[question]]
id = "osprey-bell-after"
kind = "follow-up"
en.before = ["Tell me about the Osprey."]
en.asked = "Which bell does it ring?"
en.document = "en/a.md"
en.heading = "Models > Osprey > Bell"
"""
"""A follow-up, after a question about the Osprey."""

QUESTION_PREFIX = "pump tyres: "
PASSAGE_PREFIX = "passage: "
COMPARED = f"""[[run]]
name = "fake-prefixed"
model = "fake-chat"
question_prefix = "{QUESTION_PREFIX}"
passage_prefix = "{PASSAGE_PREFIX}"

[[run]]
name = "fake-chat"
model = "fake-chat"
"""
"""Two runs compared, of the fake model: one with prefixes, whose question prefix is
words of the passage about the tyres alone, and one named as the models file's own
model."""
FLOORS_NOTHING_HOLDS = {"en": scoring.Floor(recall_at_6=1.01, mrr=1.01)}
"""Floors above any figure."""


@dataclass(frozen=True)
class Setup:
    """A run's files in a temporary folder: the knowledge base, the questions, the models
    file, the store's folder, the results' folder, the runs compared and the folder of
    their stores."""

    knowledge: Path
    questions: Path
    models: Path
    vectors: Path
    results: Path
    compared: Path
    compared_vectors: Path


def a_setup(
    tmp_path: Path, *, questions: str = QUESTIONS, url: str = FAKE_URL, compared: str = COMPARED
) -> Setup:
    knowledge = tmp_path / "kb"
    (knowledge / "en").mkdir(parents=True)
    (knowledge / "en" / "a.md").write_text(MODELS, encoding="utf-8")
    (knowledge / "en" / "b.md").write_text(CODES, encoding="utf-8")
    (tmp_path / "questions.toml").write_text(questions, encoding="utf-8")
    (tmp_path / "models.toml").write_text(MODELS_FILE.format(url=url), encoding="utf-8")
    (tmp_path / "compared.toml").write_text(compared, encoding="utf-8")
    return Setup(
        knowledge,
        tmp_path / "questions.toml",
        tmp_path / "models.toml",
        tmp_path / "vectors",
        tmp_path / "results",
        tmp_path / "compared.toml",
        tmp_path / "vectors-compared",
    )


def texts_of(setup: Setup) -> set[str]:
    """Every text a run of `setup` embeds."""
    knowledge = read_knowledge(setup.knowledge)
    cases = searching.cases_of(read_questions(setup.questions, knowledge), languages_of(knowledge))
    return searching.texts_asked(knowledge, cases)


def a_fake_store(
    setup: Setup,
    *,
    leave_out: str | None = None,
    length: int = 1024,
    folder: Path | None = None,
    model: str = "fake-chat",
    prefixes: tuple[str, str] = ("", ""),
) -> None:
    """The store of `setup`'s texts, each with the fake model's vector of `length` numbers,
    but `leave_out`: the models file's model's, or in `folder`, its index saying `model`
    and that it was recorded with `prefixes`, a question's and a passage's, none unless
    given."""
    about = store.About(model, "fake", length, "2026-12-12", "a test", *prefixes)
    vectors = {
        store.key_of(text): vector_of(text, length) for text in texts_of(setup) if text != leave_out
    }
    store.write(folder or setup.vectors / "fake-chat", about, vectors)


def a_model_answering(
    monkeypatch: pytest.MonkeyPatch, embed: Callable[[Sequence[str]], list[list[float]]]
) -> None:
    """The model that embeds, in the place of the models file's, answering `embed` of the
    texts it is sent."""

    class Answering:
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            return embed(texts)

    @asynccontextmanager
    async def built(_file: object, **_: object) -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(embedder=Answering())

    monkeypatch.setattr(runner, "build", built)


def caught(monkeypatch: pytest.MonkeyPatch) -> list[searching.Searched]:
    """What each way found for each case in the runs that follow, as the runner was
    given it."""
    found: list[searching.Searched] = []
    searched_within = runner.searched_within

    def keeping(
        database_url: str,
        knowledge: Sequence[Document],
        cases: Sequence[searching.Case],
        vectors: Mapping[str, Sequence[float]],
    ) -> list[searching.Searched]:
        each = searched_within(database_url, knowledge, cases, vectors)
        found.extend(each)
        return each

    monkeypatch.setattr(runner, "searched_within", keeping)
    return found


def run_eval(
    setup: Setup,
    *arguments: str,
    fake: bool = False,
    floors: Mapping[str, scoring.Floor] | None = None,
) -> tuple[int, str]:
    """A run of the eval on `setup`, with no floors unless `floors` gives some, and its
    status and output; `fake` reaches the fake model in this process."""
    out = io.StringIO()
    status = runner.run(
        [
            "--models-file",
            str(setup.models),
            "--results",
            str(setup.results),
            *arguments,
        ],
        {"PATH": os.environ.get("PATH", os.defpath)},
        out,
        knowledge_folder=setup.knowledge,
        questions_file=setup.questions,
        vectors_folder=setup.vectors,
        compared_file=setup.compared,
        compared_vectors_folder=setup.compared_vectors,
        floors=floors or {},
        transports={"fake": httpx2.ASGITransport(app=create_fake_llm())} if fake else None,
    )
    return status, out.getvalue()


def docker_or_skip() -> str:
    """Docker's command, for a test that starts a container: skipped without Docker, and
    a failure without it where `make test` requires it."""
    try:
        return postgres.docker_of(os.environ)
    except postgres.PostgresError as error:
        if os.environ.get("ACTIO_REQUIRE_DOCKER") == "1":
            pytest.fail(f"Docker is required here: {error}")
        pytest.skip(f"the throwaway Postgres needs Docker: {error}")


def containers_named(docker: str, name: str) -> str:
    """The ids of the containers called `name`, running or not: none once it is gone."""
    listed = subprocess.run(  # noqa: S603 - Docker's own command, with arguments of the test's
        [docker, "ps", "--all", "--quiet", "--filter", f"name=^{name}$"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return listed.stdout.strip()


# --- The committed figures --------------------------------------------------------------


def test_the_product_search_holds_its_floors(committed: Committed) -> None:
    assert set(scoring.FLOORS) == {"en", "tr"}
    assert scoring.below_floors(committed.rows, scoring.FLOORS, searching.PRODUCT) == []


def test_each_floor_is_the_committed_figure_less_a_twentieth_rounded_down(model: str) -> None:
    """The rule the floors are set by (ADR 0065, decision 9): the committed figure of
    the product's search, over all kinds of question, less 0.05, rounded down to a
    multiple of 0.05. A floor left where it was when the search got better, as one set
    by hand to another number, fails here. Reckoned in ten-thousandths, as the results
    file rounds its figures, so that no float decides a floor."""
    data = results.read(results.path_of(runner.RESULTS, model))
    figures = {
        row["language"]: row
        for row in data["rows"]
        if (row["kind"], row["way"]) == (ALL, searching.PRODUCT)
    }

    def floor_of(figure: float) -> float:
        return (round(figure * 10_000) - 500) // 500 * 500 / 10_000

    assert {
        language: scoring.Floor(recall_at_6=floor_of(row["recall_at_6"]), mrr=floor_of(row["mrr"]))
        for language, row in figures.items()
    } == scoring.FLOORS


def test_the_committed_results_are_true_of_the_code(
    committed: Committed, knowledge: list[Document], questions: list[Question], model: str
) -> None:
    data = results.read(results.path_of(runner.RESULTS, model))
    assert data["questions"] == {
        kind: sum(1 for question in questions if question.kind == kind)
        for kind in ("clear", "exact", "follow-up")
    }
    assert (data["run"], data["compared"]) == (results.file_name_of(model), False)
    assert data["model"] == {
        "name": model,
        "provider": committed.kept.about.provider,
        "recorded": committed.kept.about.recorded,
        "note": committed.kept.about.note,
        "length": committed.kept.about.length,
        "question_prefix": committed.kept.about.question_prefix,
        "passage_prefix": committed.kept.about.passage_prefix,
    }
    assert data["knowledge_base"] == {
        language: {
            "documents": sum(1 for each in knowledge if each.language == language),
            "passages": sum(len(each.passages) for each in knowledge if each.language == language),
        }
        for language in ("en", "tr")
    }
    fresh = {(row.language, row.kind, row.way): row for row in committed.rows}
    kept = {(row["language"], row["kind"], row["way"]): row for row in data["rows"]}
    assert set(kept) == set(fresh)
    for key, row in fresh.items():
        assert kept[key]["questions"] == row.questions, key
        # One question at the most, in any figure: a distance is a sum of floats that
        # Postgres makes, and another processor's may differ in its last bit. The figures
        # are kept to four places.
        one = 1 / row.questions if row.questions else 0
        for name in results.FIGURES:
            assert abs(kept[key][name] - getattr(row, name)) <= one + 0.00005, (key, name)


def test_the_committed_table_is_the_committed_results() -> None:
    assert (HERE / runner.TABLE_NAME).read_text(encoding="utf-8") == results.table(runner.RESULTS)


def test_a_table_without_results_says_so(tmp_path: Path) -> None:
    assert results.table(tmp_path / "absent") == f"{results.HEADING}\n\n{results.NO_RESULTS}\n"


# --- The mechanics, with the fake model's vectors ---------------------------------------


def a_question(
    question_id: str, kind: Kind, text: str, gold: tuple[str, str], before: tuple[str, ...] = ()
) -> Question:
    """A question in English alone, made here, whose section need be none of the
    knowledge base's."""
    return Question(question_id, kind, {"en": Asked(text, before, gold)})


def searched_twice(
    postgres_url: str, knowledge: list[Document], questions: list[Question]
) -> tuple[list[searching.Searched], list[dict[str, uuid.UUID]]]:
    """The questions searched on two databases of their own, with the fake model's vectors,
    and the documents' ids each run wrote, by their names."""
    cases = searching.cases_of(questions, ["en"])
    vectors = {text: vector_of(text) for text in searching.texts_asked(knowledge, cases)}
    found: list[searching.Searched] = []
    ids: list[dict[str, uuid.UUID]] = []
    for _ in range(2):
        with postgres.database_on(postgres_url) as database:
            found = runner.searched_within(database, knowledge, cases, vectors)
            with psycopg.connect(database) as db:
                ids.append(dict(db.execute("SELECT name, id FROM documents").fetchall()))
    return found, ids


def test_every_way_finds_what_it_must(postgres_url: str, tmp_path: Path) -> None:
    knowledge = read_knowledge(a_setup(tmp_path).knowledge)
    questions = [
        a_question("clear", "clear", "Which brakes stop the Osprey?", OSPREY_BRAKES),
        a_question("exact", "exact", "What does E-77 mean?", E_77),
        a_question(
            "follow",
            "follow-up",
            "Which bell does it ring?",
            OSPREY_BELL,
            ("Tell me about the Osprey.",),
        ),
        a_question("alone", "clear", "Which bell does it ring?", OSPREY_BELL),
        a_question(
            "wrong", "clear", "Which brakes stop the Osprey?", ("en/b.md", OSPREY_BRAKES[1])
        ),
    ]
    found, ids = searched_twice(postgres_url, knowledge, questions)
    ranks = {
        each.case.question.id: {
            way: scoring.rank_of(each.found[way], each.case.question.gold) for way in searching.WAYS
        }
        for each in found
    }
    assert ranks["clear"] == {"both": 1, "vectors": 1, "words": 1}
    assert ranks["exact"] == {"both": 1, "vectors": 1, "words": 1}
    # The words of the code are in one passage alone.
    assert found[1].found["words"] == (E_77,)
    # Asked after a question about the Osprey, the bell is the Osprey's; asked alone, the
    # Kestrel's comes first, which its document's order puts first.
    assert ranks["follow"] == {"both": 1, "vectors": 1, "words": 2}
    # The words of the question before, which name the Osprey, find its brakes too: the
    # second text's ranking by words is fused in that way, as its ranking by vectors is
    # in the way by vectors.
    assert OSPREY_BRAKES in found[2].found["words"]
    assert ranks["alone"] == {"both": 2, "vectors": 2, "words": 2}
    assert found[3].found["both"][0] == KESTREL_BELL
    # The right heading, in another document: no passage is under it.
    assert ranks["wrong"] == {"both": None, "vectors": None, "words": None}
    rows = {(row.kind, row.way): row for row in runner.rows_of(found[4:], ["en"])}
    assert rows["clear", "both"].recall_at_6 == rows["clear", "both"].mrr == 0
    # Each way shows six passages at the most, of the eight.
    assert all(len(each.found[way]) <= 6 for each in found for way in searching.WAYS)
    # Made of their paths, the same in both runs.
    assert ids[0] == ids[1]
    assert ids[0]["a.md"] == searching.document_id("en/a.md")


def test_the_eval_asks_as_a_turns_route_does() -> None:
    file = CatalogFile.model_validate(
        {
            "default": "standard",
            "providers": {"fake": {"kind": "openai-compatible", "url": FAKE_URL}},
            "models": {
                "standard": {
                    "title": "Standard",
                    "provider": "fake",
                    "model": "fake-chat",
                    "context_window": 8192,
                    "max_output_tokens": 1024,
                }
            },
            "embeddings": {"provider": "fake", "model": "fake-chat"},
        }
    )
    before = (
        "Do you deliver to Germany?",
        "What does the Osprey cost?",
        "And what does it weigh?",
        "  Which colours are there?  ",
    )

    async def both() -> None:
        async with catalogs.build(
            file,
            ollama_url="http://127.0.0.1:1",
            transports={"fake": httpx2.ASGITransport(app=create_fake_llm())},
        ) as built:
            embedder = built.embedder
            assert embedder is not None
            for asked in (
                Asked("  Which brakes stop the Osprey?", (), OSPREY_BRAKES),
                Asked("And which bell does it ring?", before, OSPREY_BELL),
            ):
                # The look of a turn's start gives the question, then those before it,
                # newest first, as many as it searches with.
                words = [asked.text, *reversed(asked.before)][: 1 + QUESTIONS_BEFORE]
                route = await _embedded(embedder, words, uuid.uuid4())
                own, second = searching.texts_of(asked)
                vectors = await embedder.embed([text for text in (own, second) if text])
                assert (route.asked.text, list(route.asked.vector)) == (own, vectors[0])
                if second is None:
                    assert route.after is None
                else:
                    assert route.after is not None
                    assert (route.after.text, list(route.after.vector)) == (second, vectors[1])
            follow_up = searching.texts_of(
                Asked("And which bell does it ring?", before, OSPREY_BELL)
            )
            assert follow_up[1] is not None
            assert before[0] not in follow_up[1]

    asyncio.run(asyncio.wait_for(both(), 30))


# --- The command line -------------------------------------------------------------------


A_MODEL = {
    "name": "a-model",
    "provider": "a-provider",
    "recorded": "2026-12-12",
    "note": None,
    "length": 1024,
    "question_prefix": "",
    "passage_prefix": "",
}


def test_table_writes_the_table_and_asks_no_database(tmp_path: Path) -> None:
    folder = tmp_path / "results"
    folder.mkdir()
    data = results.data_of(
        A_MODEL,
        {"en": {"documents": 2, "passages": 8}},
        {"clear": 1, "exact": 0, "follow-up": 0},
        [scoring.row_of("en", ALL, "both", [2])],
        run="a-model",
        compared=False,
    )
    results.write(folder, data)
    out = io.StringIO()
    status = runner.run(
        [
            "--table",
            "--results",
            str(folder),
            "--models-file",
            str(tmp_path / "no-such-file.toml"),
            "--postgres",
            "postgresql://nobody@127.0.0.1:1/nothing",
        ],
        {"PATH": ""},
        out,
        knowledge_folder=tmp_path / "no-knowledge-base",
    )
    assert status == 0
    table = (tmp_path / runner.TABLE_NAME).read_text(encoding="utf-8")
    assert table == results.table(folder)
    assert "| `en` | all | `both` | 1 | 0.000 | 1.000 | 1.000 | 0.500 |" in table


def test_a_models_file_that_cant_be_read_is_one_line(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    setup.models.write_text("default = \n", encoding="utf-8")
    status, said = run_eval(setup)
    assert status == 1
    assert said.startswith("The models file can't be read:")
    assert said.count("\n") == 1
    status, said = run_eval(setup, "--models-file", str(tmp_path / "absent.toml"))
    assert status == 1
    assert said.startswith("The models file can't be read:")


def test_a_models_file_without_embeddings_is_one_line(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    text = setup.models.read_text(encoding="utf-8")
    setup.models.write_text(
        text.replace('[embeddings]\nprovider = "fake"\nmodel = "fake-chat"\n', ""),
        encoding="utf-8",
    )
    status, said = run_eval(setup)
    assert status == 1
    assert said.count("\n") == 1
    assert "has no [embeddings] table" in said


def test_a_text_with_no_recorded_vector_ends_the_run(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    a_fake_store(setup, leave_out=searching.texts_of(Asked("What does E-77 mean?", (), E_77))[0])
    status, said = run_eval(setup, "--postgres", "postgresql://nobody@127.0.0.1:1/nothing")
    assert status == 1
    last = said.splitlines()[-1]
    assert last.startswith("1 of the 10 texts have no recorded vector in")
    assert "'What does E-77 mean?'" in last
    assert "Run make eval-retrieval args=--record, and nothing was scored." in last
    assert not setup.results.exists()


def test_misses_prints_a_missed_question_with_what_was_shown(
    postgres_url: str, tmp_path: Path
) -> None:
    setup = a_setup(tmp_path)
    a_fake_store(setup)
    status, said = run_eval(setup, "--misses", "--postgres", postgres_url)
    assert status == 0, said
    missed = said[said.index("Missed by the product's search: 1.") :]
    assert missed.splitlines()[2:6] == [
        "unfair (en, clear): What does E-77 mean?",
        "  its section: en/a.md: Models > Kestrel > Bell",
        "  shown 1: en/b.md: Codes > E-77",
        "  shown 2: en/b.md: Codes > Chain",
    ]
    assert "  shown 6: " in missed
    assert "osprey-brakes" not in missed
    assert results.path_of(setup.results, "fake-chat").is_file()


def test_record_writes_the_store_anew_and_scores_from_it(postgres_url: str, tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    old = store.About("fake-chat", "fake", 1024, "2026-01-01", None, "", "")
    store.write(
        setup.vectors / "fake-chat", old, {store.key_of("a text no run asks"): [0.5] * 1024}
    )
    status, said = run_eval(
        setup, "--record", "--note", "a test", "--postgres", postgres_url, fake=True
    )
    assert status == 0, said
    assert "Recorded: 10 texts' vectors" in said
    kept = store.read(setup.vectors / "fake-chat")
    assert set(kept.vectors) == {store.key_of(text) for text in texts_of(setup)}
    assert (kept.about.model, kept.about.provider, kept.about.note) == (
        "fake-chat",
        "fake",
        "a test",
    )
    question = searching.texts_of(Asked("Which brakes stop the Osprey?", (), OSPREY_BRAKES))[0]
    vector = kept.vector_of(question)
    assert vector is not None
    assert list(vector) == pytest.approx(vector_of(question), abs=1e-6)
    data = results.read(results.path_of(setup.results, "fake-chat"))
    assert data["model"]["note"] == "a test"
    assert (setup.results.parent / runner.TABLE_NAME).read_text(encoding="utf-8") == results.table(
        setup.results
    )


def test_a_model_that_cant_be_reached_records_nothing(tmp_path: Path) -> None:
    setup = a_setup(tmp_path, url=NOWHERE_URL)
    status, said = run_eval(setup, "--record")
    assert status == 1
    assert said.splitlines()[-1] == (
        "fake-chat, on fake, didn't embed the texts (ConnectionFailedError): is its server"
        " running, with the model there? Nothing was recorded."
    )
    assert not setup.vectors.exists()


def test_a_model_that_answers_too_few_vectors_records_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class OneShort:
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            return [vector_of(text) for text in texts][:-1]

    @asynccontextmanager
    async def built(_file: object, **_: object) -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(embedder=OneShort())

    monkeypatch.setattr(runner, "build", built)
    setup = a_setup(tmp_path)
    status, said = run_eval(setup, "--record")
    assert status == 1
    assert said.splitlines()[-1] == (
        "fake-chat answered 9 vectors, where 10 texts were sent. Nothing was recorded."
    )
    assert not setup.vectors.exists()


def test_a_store_of_longer_vectors_than_a_passage_keeps_is_one_line(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    a_fake_store(setup, length=1025)
    status, said = run_eval(setup, "--postgres", "postgresql://nobody@127.0.0.1:1/nothing")
    assert status == 1
    last = said.splitlines()[-1]
    assert last.startswith("The vectors in ")
    assert last.endswith(
        "are of 1025 numbers, more than the 1024 a passage keeps, so they can't be searched,"
        " and nothing was scored."
    )
    assert not setup.results.exists()


def test_a_recording_of_longer_vectors_than_a_passage_keeps_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_model_answering(monkeypatch, lambda texts: [vector_of(text, 1025) for text in texts])
    setup = a_setup(tmp_path)
    status, said = run_eval(setup, "--record")
    assert status == 1
    assert said.splitlines()[-1] == (
        "fake-chat answered vectors of 1025 numbers, more than the 1024 a passage keeps, so"
        " they can't be searched. Nothing was recorded."
    )
    assert not setup.vectors.exists()


def test_a_recording_of_shorter_vectors_keeps_them_as_the_model_gave_them(
    postgres_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_model_answering(monkeypatch, lambda texts: [vector_of(text, 256) for text in texts])
    setup = a_setup(tmp_path)
    status, said = run_eval(setup, "--record", "--postgres", postgres_url)
    assert status == 0, said
    kept = store.read(setup.vectors / "fake-chat")
    assert kept.about.length == 256
    assert {len(vector) for vector in kept.vectors.values()} == {256}
    question = searching.texts_of(Asked("Which brakes stop the Osprey?", (), OSPREY_BRAKES))[0]
    vector = kept.vector_of(question)
    assert vector is not None
    assert list(vector) == pytest.approx(vector_of(question, 256), abs=1e-6)
    assert results.read(results.path_of(setup.results, "fake-chat"))["model"]["length"] == 256


def cosine_distance(one: Sequence[float], other: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(one, other, strict=True))
    return 1 - dot / (math.sqrt(sum(a * a for a in one)) * math.sqrt(sum(b * b for b in other)))


def test_a_shorter_vector_is_searched_by_its_own_cosine_distance(
    postgres_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vectors of 256 numbers, as a smaller model than the shipped one gives, are padded
    with zeros where they are searched, a question's and a passage's: each question's
    ranking by vectors is then the ranking by cosine distance of the vectors as the model
    gave them, worked out here."""
    setup = a_setup(tmp_path)
    a_fake_store(setup, length=256)
    found = caught(monkeypatch)
    status, said = run_eval(setup, "--postgres", postgres_url)
    assert status == 0, said
    assert ", of 256 numbers, padded with zeros to 1024, " in said
    assert results.read(results.path_of(setup.results, "fake-chat"))["model"]["length"] == 256
    kept = store.read(setup.vectors / "fake-chat")
    assert kept.about.length == 256
    passages = {
        (document.path, passage.heading or ""): kept.vectors[store.key_of(text)]
        for document in read_knowledge(setup.knowledge)
        for passage, text in zip(document.passages, searching.embedded_of(document), strict=True)
    }
    assert len(found) == 2
    for each in found:
        own, second = searching.texts_of(each.case.asked)
        assert second is None
        asked = kept.vector_of(own)
        assert asked is not None
        assert len(asked) == 256
        distance = {section: cosine_distance(asked, vector) for section, vector in passages.items()}
        shown = each.found["vectors"]
        assert len(shown) == 6
        # Nearest first, and no passage left out nearer than the last shown: within the
        # last bits of a float, which Postgres sums otherwise.
        assert all(distance[one] <= distance[next_] + 1e-6 for one, next_ in pairwise(shown))
        assert all(
            distance[section] >= distance[shown[-1]] - 1e-6
            for section in passages
            if section not in shown
        )


def test_searched_vectors_are_padded_with_zeros_alone() -> None:
    assert searching.padded([0.5, -0.25]) == [0.5, -0.25] + [0.0] * 1022
    assert searching.padded([0.1] * 1024) == [0.1] * 1024
    with pytest.raises(ValueError, match="a vector of 1025 numbers"):
        searching.padded([0.1] * 1025)


def test_a_run_below_a_floor_says_so_and_ends_with_status_1(
    postgres_url: str, tmp_path: Path
) -> None:
    """Of the two questions the product's search finds one first and the other not at
    all: a recall@6 and an MRR of 0.5."""
    setup = a_setup(tmp_path)
    a_fake_store(setup)
    held = {"en": scoring.Floor(recall_at_6=0.5, mrr=0.5)}
    status, said = run_eval(setup, "--postgres", postgres_url, floors=held)
    assert status == 0, said
    assert said.splitlines()[-1] == "The product's search held its floors."
    above = {"en": scoring.Floor(recall_at_6=0.75, mrr=0.5)}
    status, said = run_eval(setup, "--postgres", postgres_url, floors=above)
    assert status == 1
    assert said.splitlines()[-2:] == [
        "Below the floors of the product's search:",
        "  en: recall@6 is 0.500, 0.250 below its floor of 0.75",
    ]
    # Its results are written all the same: they are what was measured.
    assert results.path_of(setup.results, "fake-chat").is_file()
    absent = {"en": held["en"], "tr": scoring.Floor(recall_at_6=0.0, mrr=0.0)}
    status, said = run_eval(setup, "--postgres", postgres_url, floors=absent)
    assert status == 1
    assert said.splitlines()[-1] == "  tr: no question was searched, so its floors hold nothing"


def test_a_results_file_no_run_wrote_is_one_line(tmp_path: Path) -> None:
    folder = tmp_path / "results"
    folder.mkdir()
    data = results.data_of(
        A_MODEL,
        {"en": {"documents": 2, "passages": 8}},
        {"clear": 1, "exact": 0, "follow-up": 0},
        [scoring.row_of("en", ALL, "both", [2])],
        run="a-model",
        compared=False,
    )
    del data["rows"][0]["mrr"]
    (folder / "a-model.json").write_text(json.dumps(data), encoding="utf-8")
    out = io.StringIO()
    status = runner.run(["--table", "--results", str(folder)], {"PATH": ""}, out)
    assert status == 1
    assert out.getvalue() == (
        "a-model.json isn't a results file as a run writes one: write it again with"
        " make eval-retrieval\n"
    )
    assert not (tmp_path / runner.TABLE_NAME).exists()


def test_no_docker_and_no_postgres_is_one_line(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    a_fake_store(setup)
    out = io.StringIO()
    status = runner.run(
        ["--models-file", str(setup.models), "--results", str(setup.results)],
        {"PATH": str(tmp_path / "nothing-here")},
        out,
        knowledge_folder=setup.knowledge,
        questions_file=setup.questions,
        vectors_folder=setup.vectors,
        floors={},
    )
    assert status == 1
    assert out.getvalue().splitlines()[-1] == (
        "No Postgres to score on: Docker isn't installed, and no --postgres URL names a server."
    )


# --- The runs compared ------------------------------------------------------------------


def test_a_prefix_reaches_the_model_and_nothing_else(
    postgres_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recorded through the fake model, each text's vector is the fake's of the text after
    its prefix, kept under the text alone, and the search by words is asked with the
    question's own words: the prefix's, which the passage about the tyres holds alone,
    find nothing."""
    setup = a_setup(tmp_path, questions=QUESTIONS + FOLLOW_UP)
    found = caught(monkeypatch)
    status, said = run_eval(
        setup, "--record", "--compared", "fake-prefixed", "--postgres", postgres_url, fake=True
    )
    assert status == 0, said
    said_of_the_run = said.splitlines()[1]
    assert said_of_the_run.startswith("Run compared: fake-prefixed, of ")
    assert said_of_the_run.endswith(
        'compared.toml: fake-chat, on fake, sent "pump tyres: " before a question and'
        ' "passage: " before a passage.'
    )
    kept = store.read(setup.compared_vectors / "fake-prefixed")
    assert (kept.about.question_prefix, kept.about.passage_prefix) == (
        QUESTION_PREFIX,
        PASSAGE_PREFIX,
    )
    assert set(kept.vectors) == {store.key_of(text) for text in texts_of(setup)}
    own = searching.texts_of(Asked("Which brakes stop the Osprey?", (), OSPREY_BRAKES))[0]
    follow_up, second = searching.texts_of(
        Asked("Which bell does it ring?", ("Tell me about the Osprey.",), OSPREY_BELL)
    )
    assert second is not None
    passage = searching.embedded_of(read_knowledge(setup.knowledge)[0])[0]
    for text, prefix in (
        (own, QUESTION_PREFIX),
        (follow_up, QUESTION_PREFIX),
        (second, QUESTION_PREFIX),
        (passage, PASSAGE_PREFIX),
    ):
        vector = kept.vector_of(text)
        assert vector is not None, text
        assert list(vector) == pytest.approx(vector_of(prefix + text), abs=1e-6), text
        assert list(vector) != pytest.approx(vector_of(text), abs=1e-6), text
    by_id = {each.case.question.id: each for each in found}
    assert set(by_id) == {"osprey-brakes", "unfair", "osprey-bell-after"}
    # "What does E-77 mean?": its words are in the passage about E-77 alone.
    assert by_id["unfair"].found["words"] == (E_77,)


def test_a_store_recorded_with_other_prefixes_is_one_line(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    a_fake_store(setup, folder=setup.compared_vectors / "fake-prefixed")
    status, said = run_eval(
        setup, "--compared", "fake-prefixed", "--postgres", "postgresql://nobody@127.0.0.1:1/no"
    )
    assert status == 1
    last = said.splitlines()[-1]
    assert last.startswith("The vectors in ")
    assert last.endswith(
        ' were recorded with "" before a question and "" before a passage, where the run sends'
        ' "pump tyres: " and "passage: ": run make eval-retrieval args="--record --compared'
        ' fake-prefixed"'
    )
    assert not setup.results.exists()


@pytest.mark.parametrize(
    "recorded_with",
    [(QUESTION_PREFIX, ""), ("", PASSAGE_PREFIX), (PASSAGE_PREFIX, QUESTION_PREFIX)],
)
def test_a_store_recorded_with_one_other_prefix_is_one_line(
    tmp_path: Path, recorded_with: tuple[str, str]
) -> None:
    """Either prefix alone, where the other is the run's, and the two the other way
    round."""
    setup = a_setup(tmp_path)
    a_fake_store(setup, folder=setup.compared_vectors / "fake-prefixed", prefixes=recorded_with)
    status, said = run_eval(
        setup, "--compared", "fake-prefixed", "--postgres", "postgresql://nobody@127.0.0.1:1/no"
    )
    assert status == 1
    last = said.splitlines()[-1]
    assert last.startswith("The vectors in ")
    assert " were recorded with " in last
    assert last.endswith('run make eval-retrieval args="--record --compared fake-prefixed"')
    assert not setup.results.exists()


def test_a_store_of_another_model_than_the_runs_is_one_line(tmp_path: Path) -> None:
    """As after a run's `model` was changed in the file, and not recorded again."""
    setup = a_setup(tmp_path)
    a_fake_store(
        setup,
        folder=setup.compared_vectors / "fake-prefixed",
        model="fake-before",
        prefixes=(QUESTION_PREFIX, PASSAGE_PREFIX),
    )
    status, said = run_eval(
        setup, "--compared", "fake-prefixed", "--postgres", "postgresql://nobody@127.0.0.1:1/no"
    )
    assert status == 1
    last = said.splitlines()[-1]
    assert last.startswith("The vectors in ")
    assert last.endswith(
        " were recorded with fake-before, and the run fake-prefixed names fake-chat: run make"
        ' eval-retrieval args="--record --compared fake-prefixed"'
    )
    assert not setup.results.exists()


def test_a_run_compared_asks_its_own_model_on_the_models_files_provider(
    postgres_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model asked is the run's, in the place of the models file's, on its provider:
    read from the models file the catalog is built of."""
    asked: list[tuple[str, str]] = []

    class Answering:
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            return [vector_of(text) for text in texts]

    @asynccontextmanager
    async def built(file: CatalogFile, **_: object) -> AsyncIterator[SimpleNamespace]:
        assert file.embeddings is not None
        asked.append((file.embeddings.provider, file.embeddings.model))
        yield SimpleNamespace(embedder=Answering())

    monkeypatch.setattr(runner, "build", built)
    setup = a_setup(tmp_path, compared='[[run]]\nname = "other"\nmodel = "  fake-other  "\n')
    status, said = run_eval(setup, "--record", "--compared", "other", "--postgres", postgres_url)
    assert status == 0, said
    assert asked == [("fake", "fake-other")]
    assert store.read(setup.compared_vectors / "other").about.model == "fake-other"
    assert results.read(setup.results / "other.json")["model"]["name"] == "fake-other"
    # And the models file's own model without `--compared`.
    status, said = run_eval(setup, "--record", "--postgres", postgres_url)
    assert status == 0, said
    assert asked == [("fake", "fake-other"), ("fake", "fake-chat")]


def test_a_text_that_is_a_passages_and_a_questions_records_nothing(tmp_path: Path) -> None:
    """A question worded as what is embedded of a passage is one text with two prefixes
    to send: one line, before anything is asked or written."""
    setup = a_setup(tmp_path)
    passage = searching.embedded_of(read_knowledge(setup.knowledge)[1])[0]
    assert passage == "Codes > E-77\n\nE-77 means that the lamp is loose."
    setup.questions.write_text(
        '[[question]]\nid = "a-passage-asked"\nkind = "clear"\n'
        f"en.asked = {json.dumps(passage)}\n"
        'en.document = "en/b.md"\nen.heading = "Codes > E-77"\n',
        encoding="utf-8",
    )
    status, said = run_eval(setup, "--record", "--compared", "fake-prefixed", fake=True)
    assert status == 1
    last = said.splitlines()[-1]
    assert last.startswith(
        "The run fake-prefixed sends a passage and a question with other prefixes, and 1"
        " texts are both, the first "
    )
    assert last.endswith("Nothing was recorded.")
    assert not setup.compared_vectors.exists()
    assert not setup.results.exists()


def test_a_run_compared_is_kept_apart_and_not_held_to_the_floors(
    postgres_url: str, tmp_path: Path
) -> None:
    setup = a_setup(tmp_path)
    status, said = run_eval(
        setup,
        "--record",
        "--compared",
        "fake-prefixed",
        "--postgres",
        postgres_url,
        fake=True,
        floors=FLOORS_NOTHING_HOLDS,
    )
    assert status == 0, said
    assert said.splitlines()[-1] == (
        "The floors are those of the product's search with the models file's model that"
        " embeds: a run compared isn't held to them."
    )
    assert store.read(setup.compared_vectors / "fake-prefixed").about.model == "fake-chat"
    assert not setup.vectors.exists()
    data = results.read(setup.results / "fake-prefixed.json")
    assert (data["run"], data["compared"]) == ("fake-prefixed", True)
    assert {
        key: data["model"][key]
        for key in ("name", "provider", "length", "question_prefix", "passage_prefix")
    } == {
        "name": "fake-chat",
        "provider": "fake",
        "length": 1024,
        "question_prefix": QUESTION_PREFIX,
        "passage_prefix": PASSAGE_PREFIX,
    }
    assert sorted(path.name for path in setup.results.iterdir()) == ["fake-prefixed.json"]
    # The same model as the models file's own is held to the floors, which it is below.
    a_fake_store(setup)
    status, said = run_eval(setup, "--postgres", postgres_url, floors=FLOORS_NOTHING_HOLDS)
    assert status == 1
    assert "Below the floors of the product's search:" in said.splitlines()
    shipped = results.read(results.path_of(setup.results, "fake-chat"))
    assert (shipped["run"], shipped["compared"]) == ("fake-chat", False)
    table = (setup.results.parent / runner.TABLE_NAME).read_text(encoding="utf-8")
    assert table.index("### `fake-chat`, on `fake`") < table.index(
        "### `fake-prefixed`: `fake-chat`, on `fake`"
    )


def test_a_run_compared_the_file_doesnt_have_is_one_line_that_lists_those_it_has(
    tmp_path: Path,
) -> None:
    setup = a_setup(tmp_path)
    status, said = run_eval(setup, "--record", "--compared", "fake-absent")
    assert status == 1
    assert said.splitlines()[-1] == (
        "compared.toml has no run named 'fake-absent': it has fake-prefixed, fake-chat"
    )
    assert not setup.compared_vectors.exists()
    assert not setup.vectors.exists()


def test_a_run_compared_named_as_the_models_files_model_is_refused(tmp_path: Path) -> None:
    setup = a_setup(tmp_path)
    status, said = run_eval(setup, "--record", "--compared", "fake-chat")
    assert status == 1
    assert said.splitlines()[-1] == (
        "The run fake-chat of compared.toml would write the results file of the models file's"
        " own model, fake-chat: give it another name."
    )
    assert not setup.compared_vectors.exists()
    assert not setup.vectors.exists()


def test_a_run_compared_named_as_the_models_files_model_in_other_case_is_refused(
    tmp_path: Path,
) -> None:
    """A file system that doesn't tell `Fake-Chat.json` from `fake-chat.json` would write
    the one over the other."""
    setup = a_setup(tmp_path, compared='[[run]]\nname = "Fake-Chat"\nmodel = "fake-chat"\n')
    status, said = run_eval(setup, "--record", "--compared", "Fake-Chat")
    assert status == 1
    assert said.splitlines()[-1] == (
        "The run Fake-Chat of compared.toml would write the results file of the models file's"
        " own model, fake-chat: give it another name."
    )
    assert not setup.compared_vectors.exists()


def test_the_models_files_model_doesnt_write_over_a_run_compareds_results(tmp_path: Path) -> None:
    """A models file whose own model has the name of a run compared that was scored: its
    results file is that run's, and stays."""
    setup = a_setup(tmp_path)
    a_fake_store(setup)
    theirs = results.write(
        setup.results,
        results.data_of(
            {
                "name": "fake-chat",
                "provider": "fake",
                "recorded": "2026-12-12",
                "note": None,
                "length": 1024,
                "question_prefix": QUESTION_PREFIX,
                "passage_prefix": "",
            },
            {},
            {},
            [],
            run="fake-chat",
            compared=True,
        ),
    )
    before = theirs.read_bytes()
    status, said = run_eval(setup, "--postgres", "postgresql://nobody@127.0.0.1:1/nothing")
    assert status == 1
    last = said.splitlines()[-1]
    assert " is the results file of a run compared, and the models file's own model," in last
    assert last.endswith(
        " fake-chat, would write over it: give that run another name in compared.toml, and its"
        " results file that name."
    )
    assert theirs.read_bytes() == before


def test_a_mistake_in_the_runs_compared_is_one_line(tmp_path: Path) -> None:
    setup = a_setup(tmp_path, compared='[[run]]\nname = "fake"\nmodel = "fake-chat"\nprefix = ""\n')
    status, said = run_eval(setup, "--compared", "fake")
    assert status == 1
    assert said.splitlines()[-1] == (
        "compared.toml, run 1 holds prefix, where a run holds name, model, question_prefix"
        " and passage_prefix alone"
    )


# --- The throwaway Postgres -------------------------------------------------------------


def test_the_throwaway_postgres_answers_with_pgvector_and_is_gone_afterwards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(postgres, "STARTED_WITHIN_S", 180.0)
    docker = docker_or_skip()
    with postgres.throwaway(docker) as server:
        assert "@127.0.0.1:" in server.url
        with psycopg.connect(server.url, connect_timeout=5) as db:
            available = db.execute(
                "SELECT count(*) FROM pg_available_extensions WHERE name = 'vector'"
            ).fetchone()
        assert available == (1,)
        name = server.container
        assert containers_named(docker, name) != ""
    assert containers_named(docker, name) == ""


def test_a_run_stopped_while_its_postgres_is_up_takes_it_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A signal that comes while the container is up is raised where the run is, as
    `stopping.stopped` raises it, and the container is removed on the way out."""
    monkeypatch.setattr(stopping, "STOP", stopping.Stop())
    monkeypatch.setattr(postgres, "STARTED_WITHIN_S", 180.0)
    docker = docker_or_skip()
    names: list[str] = []

    def stopped_while_up() -> None:
        with postgres.throwaway(docker) as server:
            names.append(server.container)
            assert containers_named(docker, server.container) != ""
            stopping.stopped(signal.SIGTERM, None)

    with pytest.raises(stopping.StoppedError) as stop:
        stopped_while_up()
    assert stop.value.number == signal.SIGTERM
    assert len(names) == 1
    assert containers_named(docker, names[0]) == ""


# --- The run's own database -------------------------------------------------------------


def dropped(postgres_url: str, database: str) -> None:
    """Drops a run's database behind its back, so that the run's own drop fails."""
    name = database.rsplit("/", 1)[1]
    with psycopg.connect(postgres_url, autocommit=True) as server:
        server.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_a_drop_that_fails_doesnt_hide_what_ended_the_run(postgres_url: str) -> None:
    def a_run_that_fails() -> None:
        with postgres.database_on(postgres_url) as database:
            dropped(postgres_url, database)
            raise ValueError("what ended the run")

    with pytest.raises(ValueError, match="what ended the run"):
        a_run_that_fails()


def test_a_drop_that_fails_after_a_run_that_ended_well_is_said(postgres_url: str) -> None:
    with (
        pytest.raises(postgres.PostgresError, match="couldn't be dropped: "),
        postgres.database_on(postgres_url) as database,
    ):
        dropped(postgres_url, database)


def test_an_address_that_cant_be_read_is_said_without_its_password() -> None:
    """libpq quotes the whole of an address it can't read, its password with it."""
    address = "postgresql+psycopg://someone:a-made-up-password@127.0.0.1:1/somewhere"
    with pytest.raises(postgres.PostgresError) as failure, postgres.database_on(address):
        pytest.fail("no database was to be made")
    said = str(failure.value)
    assert said.startswith("No database could be made on the server: ")
    assert "a-made-up-password" not in said
    assert address not in said
    assert "the address" in said


def test_a_password_quoted_alone_is_not_said() -> None:
    address = "postgresql://someone:a-made-up-password@127.0.0.1:1/somewhere"
    error = ValueError('the password "a-made-up-password" was refused\nand a second line')
    assert postgres._said(error, address) == 'ValueError: the password "…" was refused'
    assert postgres._said(ValueError(""), address) == "ValueError"
