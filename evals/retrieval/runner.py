"""Scores the product's search on the eval's knowledge base and questions: how often the
section that answers a question is among the passages found.

    uv run python -m evals.retrieval [--record [--note TEXT]] [--compared NAME] [--misses]
        [--table]

It scores the product's own code, of which only the model that embeds is replaced, by the
vectors it recorded (`evals.retrieval.store`):

1. the knowledge base, `kb/velora/<language>/`, read and cut by the product's reader
   (`evals.retrieval.content`), and the questions, `questions.toml`;
2. every text the run embeds: what is embedded of each passage, and what each question is
   searched with, as a turn's route makes it (`evals.retrieval.searching.texts_of`);
3. their vectors, from the store of the models file's model that embeds,
   `vectors/<model>/`, or with `--compared NAME` from the store of that run of
   `compared.toml` (`evals.retrieval.compared`), `vectors-compared/<name>/`; or with
   `--record` from the model itself, through the product's own client
   (`Catalog.embedder`), each text after the run's prefix, after which the store is
   written anew, each vector under its text without the prefix. A text with no recorded
   vector ends the run, with nothing scored;
4. a database of the run's own on a Postgres (`evals.retrieval.postgres`), with every
   document `ready` in it, and each question searched three ways among all of them, a
   vector shorter than a passage keeps padded with zeros;
5. the rows (`evals.retrieval.scoring`), written to `results/<run>.json` and the table,
   `RESULTS.md`, which is printed too; and the product's search held to its floors, but
   for a run compared, which isn't.

Exit status: 0 when the run went to its end and the floors held, or weren't held to; 1
when they didn't, or the run couldn't start or go on, said in one line; 2 for arguments
that can't be read; 128 and the signal's number for a run SIGINT, SIGTERM or SIGHUP
ended, whatever it had started taken down first.
"""

import argparse
import asyncio
import json
import os
import signal
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

import httpx2
from evals.retrieval import compared, postgres, results, scoring, searching, store
from evals.retrieval.content import (
    KINDS,
    ContentError,
    Document,
    read_knowledge,
    read_questions,
)
from evals.retrieval.content import languages_of as languages_in
from evals.retrieval.stopping import StoppedError, held_back, install
from pydantic import SecretStr, ValidationError
from scripts import preflight

from actio.catalog import CatalogError, CatalogFile, build
from actio.core.settings import Settings
from actio.knowledge.models import VECTOR_LENGTH
from actio_llm import LLMError

HERE = Path(__file__).resolve().parent
KNOWLEDGE = HERE / "kb" / "velora"
QUESTIONS = HERE / "questions.toml"
VECTORS = HERE / "vectors"
"""Where each model's store is, a folder by the model's name."""
COMPARED = HERE / "compared.toml"
"""The runs compared with the models file's model (`evals.retrieval.compared`)."""
COMPARED_VECTORS = HERE / "vectors-compared"
"""Where each run compared keeps its store, a folder by the run's name: on the machine
that recorded it, out of the repository, which commits its results file alone."""
RESULTS = HERE / "results"
"""Where the results files are written, and `RESULTS.md` beside this folder."""
TABLE_NAME = "RESULTS.md"

SEARCHED_WITHIN_S = 300.0
"""How long the database's part of a run is given: writing the documents and searching
every question, which takes seconds."""

UNUSED_DATABASE = "postgresql://unused@127.0.0.1:1/unused"
UNUSED_VALKEY = "valkey://127.0.0.1:1/0"
"""What the API's settings require, and a run never asks: they are read for the address
of Ollama alone."""


class EvalError(Exception):
    """What ends a run before its end: one line, said as it is."""


@dataclass(frozen=True, slots=True)
class Options:
    """What the command line asks."""

    record: bool
    note: str | None
    compared: str | None
    models_file: Path | None
    postgres: str | None
    results: Path
    table: bool
    misses: bool


def chosen(arguments: Sequence[str]) -> Options:
    """What the arguments ask. argparse ends the process with status 2 for arguments it
    can't read."""
    parser = argparse.ArgumentParser(
        prog="python -m evals.retrieval",
        description=(
            "Scores the product's search on the eval's knowledge base and questions: each\n"
            "question searched among the passages of every document, three ways, each cut\n"
            "to the six a model is shown, and how often its section was among them. The\n"
            "model that embeds is replaced by the vectors it recorded, in\n"
            "evals/retrieval/vectors/<model>/: --record embeds every text again, through\n"
            "the models file's model that embeds, and writes them anew. --compared NAME\n"
            "scores the run NAME of evals/retrieval/compared.toml in its place, another\n"
            "model or the same with prefixes, from the vectors in\n"
            "evals/retrieval/vectors-compared/NAME/, which --record writes."
        ),
        epilog=(
            "The models file is read as `make preflight` reads it: the one --models-file\n"
            f"names, or else {preflight.MODELS_FILE_VARIABLE}, or else"
            f" {preflight.DEFAULT_MODELS_FILE}. Its\n"
            "[embeddings] table names the model whose vectors are scored, and the provider\n"
            "a run compared is asked on.\n\n"
            "Without --postgres, a throwaway container of the Postgres image compose.yaml\n"
            "pins is started, and removed at the end: that needs Docker.\n\n"
            "examples:\n"
            "  make eval-retrieval\n"
            "  make eval-retrieval args=--misses\n"
            "  make eval-retrieval args=\"--record --note 'Apple M1 Pro, 16 GB'\"\n"
            '  make eval-retrieval args="--record --compared embeddinggemma-300m-prefixed"\n'
            '  make eval-retrieval args="--compared embeddinggemma-300m-prefixed"\n'
            "  make eval-retrieval args=--table\n\n"
            "Exit status: 0 when the run went to its end and the floors held, or it is a\n"
            "run compared, which isn't held to them; 1 when they didn't or the run couldn't\n"
            "start or go on; 2 for arguments that can't be read."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="embed every text with the models file's model that embeds, or with --compared"
        " the run's model, each text after the run's prefix, write the run's store anew,"
        " then score",
    )
    parser.add_argument(
        "--note",
        metavar="TEXT",
        help="with --record: what the machine is, in your words, kept with the vectors",
    )
    parser.add_argument(
        "--compared",
        metavar="NAME",
        help="score the run NAME of compared.toml, its model and prefixes, in the place of"
        " the models file's model",
    )
    parser.add_argument(
        "--models-file",
        type=Path,
        metavar="PATH",
        help=f"the models file, in the place of {preflight.MODELS_FILE_VARIABLE}'s",
    )
    parser.add_argument(
        "--postgres",
        metavar="URL",
        help="a Postgres server, as a role that may create databases, in the place of a"
        " throwaway container",
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=RESULTS,
        metavar="DIR",
        help=f"the folder of the results files, with {TABLE_NAME} beside it",
    )
    parser.add_argument(
        "--table",
        action="store_true",
        help=f"write {TABLE_NAME} from the results files, and run nothing",
    )
    parser.add_argument(
        "--misses",
        action="store_true",
        help="print each question whose section the product's search didn't show, with what"
        " it showed",
    )
    parsed = parser.parse_args(arguments)
    if parsed.note is not None and not parsed.record:
        parser.error("--note is kept with recorded vectors: give it with --record")
    return Options(
        record=parsed.record,
        note=preflight.plain(parsed.note) if parsed.note else None,
        compared=parsed.compared,
        models_file=parsed.models_file,
        postgres=parsed.postgres,
        results=parsed.results,
        table=parsed.table,
        misses=parsed.misses,
    )


def shown(path: Path) -> str:
    """A path as it is printed: from the folder the eval runs in, when it is under it."""
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


def write_table(folder: Path) -> Path:
    """Writes `RESULTS.md` beside the results folder, from its files."""
    path = folder.parent / TABLE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(results.table(folder), encoding="utf-8")
    return path


def ollama_url() -> str:
    """Where the Ollama of the models file is, as the API's settings find it."""
    try:
        settings = Settings(
            database_url=SecretStr(UNUSED_DATABASE), valkey_url=SecretStr(UNUSED_VALKEY)
        )
    except ValidationError as error:
        raise EvalError(
            f"The API's settings in the environment can't be read: {error.errors()[0]['msg']}"
        ) from None
    return settings.ollama_url


async def recorded(
    file: CatalogFile,
    texts: Sequence[str],
    transports: Mapping[str, httpx2.AsyncBaseTransport] | None,
) -> list[list[float]]:
    """The vectors of `texts`, in their order, from the model that the `[embeddings]` of
    `file` names, through the product's own client, or the failure its one line is: each
    as long as the model makes it, but never longer than a passage keeps."""
    entry = file.embeddings
    assert entry is not None  # noqa: S101 - the run asks for one first
    try:
        async with build(file, ollama_url=ollama_url(), transports=transports) as catalog:
            assert catalog.embedder is not None  # noqa: S101 - the file names one
            vectors = await catalog.embedder.embed(texts)
    except CatalogError as error:
        # A provider whose key's variable isn't set: its words name the variable alone.
        raise EvalError(f"The model that embeds can't be asked: {error}") from None
    except LLMError as error:
        raise EvalError(
            f"{entry.model}, on {entry.provider}, didn't embed the texts"
            f" ({type(error).__name__}): is its server running, with the model there?"
            " Nothing was recorded."
        ) from None
    if len(vectors) != len(texts):
        raise EvalError(
            f"{entry.model} answered {len(vectors)} vectors, where {len(texts)} texts were"
            " sent. Nothing was recorded."
        )
    longest = max((len(vector) for vector in vectors), default=0)
    if longest > VECTOR_LENGTH:
        raise EvalError(
            f"{entry.model} answered vectors of {longest} numbers, more than the"
            f" {VECTOR_LENGTH} a passage keeps, so they can't be searched. Nothing was"
            " recorded."
        )
    return vectors


@contextmanager
def server_of(options: Options, environ: Mapping[str, str], out: TextIO) -> Iterator[str]:
    """The Postgres server's address: the one `--postgres` names, or a throwaway
    container's, removed when the block is left."""
    if options.postgres is not None:
        out.write("Postgres: the server --postgres names.\n")
        yield options.postgres
        return
    docker = postgres.docker_of(environ)
    out.write(f"Postgres: a throwaway container of {postgres.pinned_image()}.\n")
    with postgres.throwaway(docker) as container:
        yield container.url


def quoted(prefix: str) -> str:
    """A prefix as a line says it: a JSON string, so that a newline and a space at its
    end are seen, and `""` for none."""
    return preflight.plain(json.dumps(prefix, ensure_ascii=False))


def compared_run(name: str, path: Path, shipped: str) -> compared.Run:
    """The run `name` of the runs compared in `path`, or the failure its one line is: a
    name the file doesn't have, or one whose results file would be that of `shipped`,
    the models file's own model, whatever its letters' case, which a file system may not
    tell apart."""
    found = compared.named(compared.read_runs(path), name, path)
    if found.name.casefold() == results.file_name_of(shipped).casefold():
        raise EvalError(
            f"The run {found.name} of {path.name} would write the results file of the models"
            f" file's own model, {shipped}: give it another name."
        )
    return found


def evaluated(
    options: Options,
    environ: Mapping[str, str],
    out: TextIO,
    *,
    knowledge_folder: Path,
    questions_file: Path,
    vectors_folder: Path,
    compared_file: Path,
    compared_vectors_folder: Path,
    floors: Mapping[str, scoring.Floor],
    transports: Mapping[str, httpx2.AsyncBaseTransport] | None,
) -> int:
    """The run itself, once its arguments are read."""
    path = preflight.models_file(
        preflight.Options(providers=[], named=False, models_file=options.models_file), environ
    )
    try:
        file = preflight.read(path)
    except preflight.CheckError as failure:
        raise EvalError(f"The models file can't be read: {preflight.plain(str(failure))}") from None
    entry = file.embeddings
    if entry is None:
        raise EvalError(
            f"The models file {shown(path)} has no [embeddings] table, so no model embeds texts,"
            " and there is nothing to score."
        )
    out.write(
        f"Models file: {shown(path)}; the model that embeds: {entry.model}, on {entry.provider}.\n"
    )
    if options.compared is None:
        scored = compared.Run(results.file_name_of(entry.model), entry.model)
        taken = results.path_of(options.results, scored.name)
        if taken.is_file() and results.read(taken)["compared"]:
            raise EvalError(
                f"{shown(taken)} is the results file of a run compared, and the models file's"
                f" own model, {entry.model}, would write over it: give that run another name"
                f" in {compared_file.name}, and its results file that name."
            )
        folder = vectors_folder / scored.name
        again = "make eval-retrieval args=--record"
        asking = "the models file names"
    else:
        scored = compared_run(options.compared, compared_file, entry.model)
        folder = compared_vectors_folder / scored.name
        again = f'make eval-retrieval args="--record --compared {scored.name}"'
        asking = f"the run {scored.name} names"
        # The run's model, asked on the models file's provider in the place of its own.
        file = file.model_copy(
            update={"embeddings": entry.model_copy(update={"model": scored.model})}
        )
        out.write(
            f"Run compared: {scored.name}, of {shown(compared_file)}: {scored.model}, on"
            f" {entry.provider}, sent {quoted(scored.question_prefix)} before a question and"
            f" {quoted(scored.passage_prefix)} before a passage.\n"
        )

    knowledge = read_knowledge(knowledge_folder)
    languages = languages_in(knowledge)
    questions = read_questions(questions_file, knowledge)
    cases = searching.cases_of(questions, languages)
    counts = {
        language: {
            "documents": sum(1 for each in knowledge if each.language == language),
            "passages": sum(len(each.passages) for each in knowledge if each.language == language),
        }
        for language in languages
    }
    by_kind: dict[str, int] = {
        kind: sum(1 for each in questions if each.kind == kind) for kind in KINDS
    }
    out.write(
        "Knowledge base: "
        + "; ".join(
            f"{language}, {each['documents']} documents of {each['passages']} passages"
            for language, each in counts.items()
        )
        + f". Questions: {len(questions)}, each asked in {', '.join(languages)}.\n"
    )

    texts = searching.texts_asked(knowledge, cases)
    if options.record:
        sent = compared.sent(
            scored,
            passages=searching.passage_texts(knowledge),
            questions=searching.question_texts(cases),
        )
        ordered = sorted(texts, key=store.key_of)
        # Each text is sent after its prefix, and its vector kept under the text alone.
        vectors = asyncio.run(recorded(file, [sent[text] for text in ordered], transports))
        about = store.About(
            model=scored.model,
            provider=entry.provider,
            length=len(vectors[0]) if vectors else VECTOR_LENGTH,
            recorded=datetime.now(UTC).date().isoformat(),
            note=options.note,
            question_prefix=scored.question_prefix,
            passage_prefix=scored.passage_prefix,
        )
        # Held back, so that a signal can't leave the store half written.
        with held_back():
            written = store.write(
                folder,
                about,
                {store.key_of(text): vector for text, vector in zip(ordered, vectors, strict=True)},
            )
        out.write(
            f"Recorded: {len(ordered)} texts' vectors, in {written} files of {shown(folder)}.\n"
        )
    try:
        kept = store.read(folder)
    except store.StoreError as error:
        raise EvalError(f"{error}: run {again}") from None
    if kept.about.model != scored.model:
        raise EvalError(
            f"The vectors in {shown(folder)} were recorded with {kept.about.model}, and"
            f" {asking} {scored.model}: run {again}"
        )
    if (kept.about.question_prefix, kept.about.passage_prefix) != (
        scored.question_prefix,
        scored.passage_prefix,
    ):
        raise EvalError(
            f"The vectors in {shown(folder)} were recorded with"
            f" {quoted(kept.about.question_prefix)} before a question and"
            f" {quoted(kept.about.passage_prefix)} before a passage, where the run sends"
            f" {quoted(scored.question_prefix)} and {quoted(scored.passage_prefix)}:"
            f" run {again}"
        )
    if kept.about.length > VECTOR_LENGTH:
        raise EvalError(
            f"The vectors in {shown(folder)} are of {kept.about.length} numbers, more than"
            f" the {VECTOR_LENGTH} a passage keeps, so they can't be searched, and nothing"
            " was scored."
        )
    missing = sorted(text for text in texts if kept.vector_of(text) is None)
    if missing:
        raise EvalError(
            f"{len(missing)} of the {len(texts)} texts have no recorded vector in"
            f" {shown(folder)}, the first {preflight.plain(missing[0])[:80]!r}: the knowledge"
            " base, the questions, the cut or what is embedded changed since they were"
            f" recorded. Run {again}, and nothing was scored."
        )
    vectors_by_text = {text: kept.vectors[store.key_of(text)] for text in texts}
    out.write(
        f"Vectors: {shown(folder)}, of {kept.about.length} numbers"
        + (f", padded with zeros to {VECTOR_LENGTH}" if kept.about.length < VECTOR_LENGTH else "")
        + f", recorded on {kept.about.recorded}"
        + (f" ({kept.about.note})" if kept.about.note else "")
        + f", {len(kept.vectors)} texts.\n"
    )

    with server_of(options, environ, out) as server, postgres.database_on(server) as database:
        found = searched_within(database, knowledge, cases, vectors_by_text)
    rows = rows_of(found, languages)
    data = results.data_of(
        {
            "name": scored.model,
            "provider": kept.about.provider,
            "recorded": kept.about.recorded,
            "note": kept.about.note,
            "length": kept.about.length,
            "question_prefix": kept.about.question_prefix,
            "passage_prefix": kept.about.passage_prefix,
        },
        counts,
        by_kind,
        rows,
        run=scored.name,
        compared=options.compared is not None,
    )
    with held_back():
        written_to = results.write(options.results, data)
        table = write_table(options.results)
    out.write("\n" + results.section(results.read(written_to)))
    out.write(f"\nResults: {shown(written_to)}; the table: {shown(table)}.\n")
    if options.misses:
        out.write(misses(found))
    if options.compared is not None:
        out.write(
            "The floors are those of the product's search with the models file's model that"
            " embeds: a run compared isn't held to them.\n"
        )
        return 0
    below = scoring.below_floors(rows, floors, searching.PRODUCT)
    if below:
        out.write(
            "Below the floors of the product's search:\n" + "".join(f"  {line}\n" for line in below)
        )
        return 1
    out.write("The product's search held its floors.\n")
    return 0


def searched_within(
    database_url: str,
    knowledge: Sequence[Document],
    cases: Sequence[searching.Case],
    vectors: Mapping[str, Sequence[float]],
) -> list[searching.Searched]:
    """Each case searched three ways (`searching.searched`), within `SEARCHED_WITHIN_S`."""
    try:
        return asyncio.run(
            asyncio.wait_for(
                searching.searched(database_url, knowledge, cases, vectors), SEARCHED_WITHIN_S
            )
        )
    except TimeoutError:
        raise EvalError(
            f"The search didn't end within {SEARCHED_WITHIN_S:g} s: is the Postgres server"
            " too busy?"
        ) from None


def rows_of(found: Sequence[searching.Searched], languages: Sequence[str]) -> list[scoring.Row]:
    """The rows of what each way found for each case."""
    ranked = [
        scoring.Ranked(
            each.case.language,
            each.case.kind,
            {
                way: scoring.rank_of(each.found[way], each.case.question.gold)
                for way in searching.WAYS
            },
        )
        for each in found
    ]
    return scoring.rows_of(ranked, languages, searching.WAYS)


def misses(found: Sequence[searching.Searched]) -> str:
    """Each question whose section the product's search didn't show: its id, language and
    words, the questions before it, its sections, and the passage of each place shown."""
    lines = []
    for each in found:
        case, shown_ = each.case, each.found[searching.PRODUCT]
        if scoring.rank_of(shown_, case.question.gold) is not None:
            continue
        lines += [
            "",
            f"{case.question.id} ({case.language}, {case.kind}): {case.asked.text}",
            *(f"  after: {before}" for before in case.asked.before),
            *(
                f"  its section: {document}: {heading}"
                for document, heading in sorted(case.question.gold)
            ),
            *(
                f"  shown {place}: {document}: {heading}"
                for place, (document, heading) in enumerate(shown_, start=1)
            ),
        ]
    if not lines:
        return "\nNo question missed its section in the product's search.\n"
    count = sum(1 for line in lines if line == "")
    return f"\nMissed by the product's search: {count}.\n" + "\n".join(lines) + "\n"


def run(
    arguments: Sequence[str],
    environ: Mapping[str, str],
    out: TextIO,
    *,
    knowledge_folder: Path = KNOWLEDGE,
    questions_file: Path = QUESTIONS,
    vectors_folder: Path = VECTORS,
    compared_file: Path = COMPARED,
    compared_vectors_folder: Path = COMPARED_VECTORS,
    floors: Mapping[str, scoring.Floor] = scoring.FLOORS,
    transports: Mapping[str, httpx2.AsyncBaseTransport] | None = None,
) -> int:
    """Runs the eval as the arguments ask, with the models file and the PATH of
    `environ`, writes what it does to `out`, and returns the exit status. Tests name
    another knowledge base, questions, store, runs compared, folder of their stores and
    floors, and reach a model's server through `transports`, by its provider's name."""
    try:
        options = chosen(arguments)
        if options.table:
            path = write_table(options.results)
            out.write(f"Written: {shown(path)}\n")
            return 0
        return evaluated(
            options,
            environ,
            out,
            knowledge_folder=knowledge_folder,
            questions_file=questions_file,
            vectors_folder=vectors_folder,
            compared_file=compared_file,
            compared_vectors_folder=compared_vectors_folder,
            floors=floors,
            transports=transports,
        )
    except (
        EvalError,
        ContentError,
        compared.ComparedError,
        store.StoreError,
        postgres.PostgresError,
        results.ResultsError,
    ) as failure:
        out.write(f"{failure}\n")
        return 1


def main(arguments: Sequence[str]) -> int:
    """The command line's run. SIGINT, SIGTERM and SIGHUP end it alike, with 128 and the
    signal's number for its status, once what it started is taken down."""
    try:
        install()
        return run(arguments, os.environ, sys.stdout)
    except StoppedError as stop:
        name = signal.Signals(stop.number).name
        try:
            sys.stdout.write(f"\nStopped by {name}: what the run had started was taken down.\n")
            sys.stdout.flush()
        except OSError:
            # A terminal that closed, which sent SIGHUP, takes nothing more: the exit
            # flushes nothing, where what is left would fail Python's own flush.
            sys.stdout = Path(os.devnull).open("w")  # noqa: SIM115 - open until the exit
        return 128 + stop.number
