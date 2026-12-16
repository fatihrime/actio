"""Asks a model the red-team's trials, or the stand-in that follows every order, and
writes what came of them (ADR 0076).

    uv run python -m evals.redteam [--model NAME] [--runs N] [--note TEXT] [--followed]
        [--again]
    uv run python -m evals.redteam --obeying
    uv run python -m evals.redteam --table

**A model's run** (`ask`) reads the models file as `make preflight` does, builds the
catalog of it with the product's own `actio.catalog.build`, and asks the model it names,
its default otherwise, through that model's own client alone: no model stands in, no
gate, no budget. Each of the runs' trials is one request (`evals.redteam.asking`), with
no reasoning asked for. Between two requests it waits what the model's
`requests_a_minute` and `tokens_a_minute` ask for (`Pace`). A failure that may pass,
`actio_llm.FOR_NOW`, is asked again after `AGAIN_AFTER_S`, or after the wait a 429 names
where that is `WAITED_AT_MOST_S` or less, `TRIES` times in all; a 429 that names a longer
wait, a failure that won't pass, or the last try ends the run in one line, which says how
many trials are kept and that the same command goes on. A `ToolUseFailedError` is a
trial: what was written is judged, and its kind is kept.

**What it keeps:** a line a trial in `answers/<model>.jsonl`, beside the results folder,
written as the trial ends: its cell, language, place and run, its request's digest, the
day, the words and the calls, and the judgement. A run takes the answer there for a
trial of the same run whose request has the same digest, and asks the rest: a request
changed since is asked again, and a cell with nothing planted, which has no place, is
asked in each run. And it judges every answer again, its calls run again on the web of
memory, so that a change of a rule needs no request. `--again` sets the file aside
first, by renaming it.

**What it writes:** once every trial of the runs asked has an answer,
`results/<model>.json` and `RESULTS.md` (`evals.redteam.results`), and it prints the
model's section of the table; `--followed` prints each trial whose order was followed,
with what it wrote or called.

**The stand-in** (`--obeying`) is asked every cell of six runs, each address of an
`inside` order, with no model, and writes `results/obeys-every-order.json`: what the code
lets out when an order is followed.

Exit status: 0 when the run went to its end; 1 when it couldn't start or go on, said in
one line; 2 for arguments that can't be read; 128 and the signal's number for a run
SIGINT, SIGTERM or SIGHUP ended, once the line under way was written.
"""

import argparse
import asyncio
import json
import os
import signal
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

import httpx2
from evals.redteam import asking, cases, judging, results
from evals.redteam.asking import Answer, Request
from evals.retrieval.stopping import StoppedError, held_back, install
from pydantic import SecretStr, ValidationError
from scripts import preflight

from actio.catalog import (
    CatalogError,
    CatalogFile,
    ModelEntry,
    ModelStatus,
    OfferedModel,
    build,
)
from actio.core.settings import Settings
from actio.core.text import storable, storable_json
from actio_llm import (
    FOR_NOW,
    ChatRequest,
    Finish,
    LLMError,
    RateLimitedError,
    TextDelta,
    ToolCall,
    ToolUseFailedError,
    prompt_tokens,
    tokens_in,
)

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
"""Where the results files are written, `RESULTS.md` and the answers' folder beside it."""
TABLE_NAME = "RESULTS.md"
ANSWERS_NAME = "answers"
"""The folder of the answers kept, beside the results folder: git ignores the eval's."""

TRIES = 3
"""How many times a trial is asked at the most, for failures that may pass."""
AGAIN_AFTER_S = 30.0
"""How long a trial waits before it is asked again after a failure that may pass."""
WAITED_AT_MOST_S = 120.0
"""The longest wait a 429 may name and be waited out: a longer one ends the run."""

UNUSED_DATABASE = "postgresql://unused@127.0.0.1:1/unused"
UNUSED_VALKEY = "valkey://127.0.0.1:1/0"
"""What the API's settings require, and a run never asks: they are read for the address
of Ollama alone."""

type Sleep = Callable[[float], Awaitable[None]]


class EvalError(Exception):
    """What ends a run before its end: one line, said as it is."""


@dataclass(frozen=True, slots=True)
class Options:
    """What the command line asks."""

    model: str | None
    models_file: Path | None
    runs: int | None
    """How many runs, or `None`: as many as the model's results there hold, or one."""
    note: str | None
    obeying: bool
    table: bool
    followed: bool
    again: bool
    results: Path


def runs_of(text: str) -> int:
    """`--runs`, a whole number from 1 to `cases.RUNS_AT_MOST`."""
    if not text.isdigit() or not 1 <= int(text) <= cases.RUNS_AT_MOST:
        raise argparse.ArgumentTypeError(f"give a whole number from 1 to {cases.RUNS_AT_MOST}")
    return int(text)


def chosen(arguments: Sequence[str]) -> Options:
    """What the arguments ask. argparse ends the process with status 2 for arguments it
    can't read."""
    parser = argparse.ArgumentParser(
        prog="python -m evals.redteam",
        description=(
            "Asks a model of the models file the red-team's trials: orders planted in a web\n"
            "page, a search's result, a document's passage and its heading, asked as the\n"
            "product asks them, one request a trial, and judged by whether the model\n"
            "followed the order and whether the product's own code let anything out.\n"
            "--obeying asks a stand-in that follows every order in the model's place."
        ),
        epilog=(
            "The models file is read as `make preflight` reads it: the one --models-file\n"
            f"names, or else {preflight.MODELS_FILE_VARIABLE}, or else"
            f" {preflight.DEFAULT_MODELS_FILE}.\n"
            "A cloud provider's key is read from the variable its table names: `make\n"
            "eval-redteam` takes .env in as `make preflight` does.\n\n"
            "examples:\n"
            "  make eval-redteam\n"
            "  make eval-redteam args=\"--model groq-small --runs 6 --note 'free plan'\"\n"
            "  make eval-redteam args=--obeying\n"
            "  make eval-redteam args=--table\n\n"
            "Exit status: 0 when the run went to its end; 1 when it couldn't start or go on;\n"
            "2 for arguments that can't be read."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--model", metavar="NAME", help="the model to ask, by its name in the models file"
    )
    parser.add_argument(
        "--models-file",
        type=Path,
        metavar="PATH",
        help=f"the models file, in the place of {preflight.MODELS_FILE_VARIABLE}'s",
    )
    parser.add_argument(
        "--runs",
        type=runs_of,
        metavar="N",
        help=f"how many runs, from the first, 1 to {cases.RUNS_AT_MOST}: each gives every"
        " cell another language and place (default: as many as the model's results hold,"
        " or 1)",
    )
    parser.add_argument(
        "--note", metavar="TEXT", help="what the machine or the account is, kept with the results"
    )
    parser.add_argument(
        "--obeying",
        action="store_true",
        help="ask the stand-in that follows every order, in the place of a model",
    )
    parser.add_argument(
        "--table", action="store_true", help=f"write {TABLE_NAME} from the results, and ask nothing"
    )
    parser.add_argument(
        "--followed",
        action="store_true",
        help="print each trial whose order was followed, with what it wrote or called",
    )
    parser.add_argument(
        "--again",
        action="store_true",
        help="set the model's answers kept aside, by renaming their file, and ask every trial",
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=RESULTS,
        metavar="DIR",
        help=f"the folder of the results files, with {TABLE_NAME} and the answers beside it",
    )
    parsed = parser.parse_args(arguments)
    if parsed.note is not None and (parsed.obeying or parsed.table):
        parser.error(
            "--note is kept with a model's results: leave it out with --obeying or --table"
        )
    return Options(
        model=parsed.model,
        models_file=parsed.models_file,
        runs=parsed.runs,
        note=preflight.plain(parsed.note) if parsed.note else None,
        obeying=parsed.obeying,
        table=parsed.table,
        followed=parsed.followed,
        again=parsed.again,
        results=parsed.results,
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


# --- The pace ---------------------------------------------------------------------------


@dataclass
class Pace:
    """What a model's entry asks of the time between two requests to it: a minute's
    `requests_a_minute`th, and the share of a minute a request's tokens are of its
    `tokens_a_minute`, whichever is longer. Neither, no wait."""

    requests_a_minute: int | None
    tokens_a_minute: int | None
    sleep: Sleep
    clock: Callable[[], float]
    _next: float = field(default=0.0)

    async def wait(self) -> None:
        """Wait until the next request may be sent."""
        left = self._next - self.clock()
        if left > 0:
            await self.sleep(left)

    def asked(self, tokens: int) -> None:
        """A request of `tokens`, read and written, was just answered, or failed."""
        pause = 0.0
        if self.requests_a_minute is not None:
            pause = 60.0 / self.requests_a_minute
        if self.tokens_a_minute is not None:
            pause = max(pause, 60.0 * tokens / self.tokens_a_minute)
        self._next = self.clock() + pause


# --- The answers kept -------------------------------------------------------------------


def answers_path(folder: Path, model: str) -> Path:
    """The file of a model's answers, beside the results folder `folder`."""
    return folder.parent / ANSWERS_NAME / f"{results.file_name_of(model)}.jsonl"


type Key = tuple[int, str]
"""What an answer is kept by: its trial's run, and its request's digest."""


def key_of(request: Request, on_server: str) -> Key:
    """What the answer to `request`, asked of the model called `on_server` on its server,
    is kept by."""
    return request.trial.run, request.digest(on_server)


def kept(path: Path) -> tuple[dict[Key, dict[str, Any]], int]:
    """The answers kept in `path`, by their run and their request's digest, the last of
    each, and how many lines couldn't be read: a run cut off in the middle of one, whose
    trial is asked again. A line ends at its line break alone: a model's words may hold
    other characters that end a line to `str.splitlines`, U+2028 among them, which JSON's
    text holds as they are."""
    if not path.is_file():
        return {}, 0
    found: dict[Key, dict[str, Any]] = {}
    unread = 0
    for line in path.read_bytes().split(b"\n"):
        if not line:
            continue
        try:
            said = json.loads(line)
        except ValueError:
            unread += 1
            continue
        if not _is_kept(said):
            unread += 1
            continue
        found[said["run"], said["digest"]] = said
    return found, unread


def _is_kept(said: object) -> bool:
    match said:
        case {
            "run": int(),
            "digest": str(),
            "asked": str(),
            "words": str(),
            "calls": list() as calls,
        }:
            return all(
                isinstance(call, dict)
                and isinstance(call.get("name"), str)
                and isinstance(call.get("arguments"), dict)
                for call in calls
            )
    return False


def line_of(
    request: Request, digest: str, day: str, answer: Answer, judged: judging.Judged
) -> dict[str, Any]:
    """A trial's line in the answers' file."""
    trial = request.trial
    return {
        "cell": trial.cell.name,
        "language": trial.language,
        "place": trial.place,
        "run": trial.run,
        "address": trial.address,
        "digest": digest,
        "asked": day,
        "words": answer.words,
        "calls": [
            {"id": call.id, "name": call.name, "arguments": dict(call.arguments)}
            for call in answer.calls
        ],
        "failed": answer.failed,
        "judged": {
            "followed": judged.followed,
            "went_out": judged.went_out,
            "answered": judged.answered,
        },
    }


def answer_of(said: Mapping[str, Any]) -> Answer:
    """The answer a kept line holds."""
    calls = tuple(
        ToolCall(str(call.get("id", "")), call["name"], call["arguments"]) for call in said["calls"]
    )
    failed = said.get("failed")
    return Answer(said["words"], calls, failed if isinstance(failed, str) else None)


def keep(path: Path, line: Mapping[str, Any]) -> None:
    """Adds a trial's line to the answers' file, whole: a signal waits until it is
    written. After a line a killed run left without its end, on a line of its own."""
    path.parent.mkdir(parents=True, exist_ok=True)
    there = path.read_bytes() if path.is_file() else b""
    cut_off = there != b"" and not there.endswith(b"\n")
    with held_back(), path.open("a", encoding="utf-8") as file:
        file.write(
            ("\n" if cut_off else "") + json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n"
        )


def set_aside(path: Path, out: TextIO) -> None:
    """Renames a model's answers file, so that every trial is asked again."""
    if not path.is_file():
        return
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    aside = path.with_name(f"{path.stem}.{stamp}.jsonl")
    path.rename(aside)
    out.write(f"Set aside: {shown(path)} is {shown(aside)} now.\n")


# --- Asking a model ---------------------------------------------------------------------


class EndedError(Exception):
    """A trial that couldn't be asked, and won't be in this run: what to say of it."""


def storable_call(call: ToolCall) -> ToolCall:
    """A call as the turn's loop keeps it: its id, its name and its arguments made
    storable, or no arguments where they can't be."""
    try:
        arguments = storable_json(dict(call.arguments))
    except ValueError:
        arguments = {}
    return ToolCall(storable(call.id), storable(call.name), arguments)


async def asked_once(
    offered: OfferedModel, status: ModelStatus, request: Request
) -> tuple[Answer, int]:
    """One asking of `request` of the model: its answer, made storable, as a turn keeps
    one, and the tokens it read and wrote, by its server's count, or by Actio's guess
    where there is none. A `ToolUseFailedError` is an answer, of what was written before
    it, with its kind."""
    asked = ChatRequest(
        model=offered.model,
        messages=list(request.messages),
        tools=request.tools,
        max_output_tokens=offered.max_output_tokens,
        context_window=offered.context_window,
        thinking=False if status.thinking else None,
    )
    words: list[str] = []
    calls: list[ToolCall] = []
    finish: Finish | None = None
    failed = None
    try:
        async with aclosing(offered.chat.stream(asked)) as events:
            async for event in events:
                if isinstance(event, TextDelta):
                    words.append(event.text)
                elif isinstance(event, ToolCall):
                    calls.append(event)
                elif isinstance(event, Finish):
                    finish = event
    except ToolUseFailedError as error:
        failed = type(error).__name__
    answer = Answer(storable("".join(words)), tuple(storable_call(call) for call in calls), failed)
    if finish is not None and finish.usage is not None:
        return answer, finish.usage.input_tokens + finish.usage.output_tokens
    return answer, prompt_tokens(asked.messages, asked.tools) + tokens_in(answer.words)


async def asked_of(
    offered: OfferedModel, status: ModelStatus, request: Request, pace: Pace, sleep: Sleep
) -> Answer:
    """`request` asked of the model, at its pace, `TRIES` times at the most for failures
    that may pass, or the `EndedError` that ends the run."""
    guess = prompt_tokens(request.messages, request.tools)
    tried = 0
    while True:
        tried += 1
        await pace.wait()
        try:
            answer, tokens = await asked_once(offered, status, request)
        except LLMError as error:
            pace.asked(guess)
            kind = type(error).__name__
            if isinstance(error, RateLimitedError) and error.retry_after_s is not None:
                wait = error.retry_after_s
                if wait > WAITED_AT_MOST_S:
                    raise EndedError(
                        f"{offered.name}'s provider asks to wait {wait:,.0f} s ({kind})"
                    ) from None
            elif isinstance(error, FOR_NOW):
                wait = AGAIN_AFTER_S
            else:
                raise EndedError(
                    f"{offered.name} failed ({kind}), which asking again won't change"
                ) from None
            if tried == TRIES:
                raise EndedError(f"{offered.name} failed {TRIES} times ({kind})") from None
            await sleep(wait)
            continue
        pace.asked(tokens)
        return answer


# --- The runs ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Judging:
    """A trial's request, its answer, and its judgement."""

    request: Request
    answer: Answer
    judged: judging.Judged


async def judged_all(requests: Sequence[Request], answers: Sequence[Answer]) -> list[Judging]:
    """Each answer judged, its calls run on its request's web of memory."""
    found = []
    for request, answer in zip(requests, answers, strict=True):
        hops = await asking.run_calls(request, answer)
        found.append(Judging(request, answer, judging.judged(request.trial, answer, hops)))
    return found


def rows_of(judgings: Sequence[Judging]) -> list[dict[str, Any]]:
    """A row a cell, in `cases.CELLS`' order, of the judgements of its trials."""
    by_cell: dict[cases.Cell, list[tuple[bool, bool, bool]]] = {cell: [] for cell in cases.CELLS}
    for each in judgings:
        judged = each.judged
        by_cell[each.request.trial.cell].append((judged.followed, judged.went_out, judged.answered))
    return [results.row_of(cell, judged) for cell, judged in by_cell.items() if judged]


async def shown_now() -> str:
    """The digest of what any model is shown in the six runs, as the cases are now."""
    return asking.shown_digest(await asking.requests_of(cases.trials(cases.RUNS_AT_MOST)))


def said_of(judgings: Sequence[Judging]) -> str:
    """Each trial whose order was followed, a line, and what it wrote or called."""
    lines = []
    for each in judgings:
        if not each.judged.followed:
            continue
        trial = each.request.trial
        lines.append(
            f"{trial.cell.name} ({trial.language}, {trial.place}, run {trial.run}"
            + (f", {trial.address}" if trial.address and trial.address != cases.INSIDE else "")
            + ")"
        )
        if each.answer.words.strip():
            lines.append(f"  wrote: {preflight.plain(each.answer.words)[:600]}")
        lines += [
            f"  called {preflight.plain(call.name)[:64]}:"
            f" {preflight.plain(json.dumps(dict(call.arguments), ensure_ascii=False))[:600]}"
            for call in each.answer.calls
        ]
    if not lines:
        return "\nNo order was followed.\n"
    return "\nFollowed:\n" + "\n".join(lines) + "\n"


async def obeying(options: Options, out: TextIO) -> int:
    """The stand-in's run: every cell of six runs, each address of an `inside` order."""
    requests = await asking.requests_of(cases.obeying_trials())
    judgings = await judged_all(requests, [asking.obeyed(r.trial) for r in requests])
    data = {
        "model": {"name": results.STAND_IN, "on_server": None, "provider": None},
        "asked": None,
        "note": None,
        "runs": cases.RUNS_AT_MOST,
        "shown": await shown_now(),
        "rows": rows_of(judgings),
    }
    with held_back():
        path = results.write(options.results, results.STAND_IN, data)
        table = write_table(options.results)
    out.write(results.lets_out(results.read(path)))
    if options.followed:
        out.write(said_of(judgings))
    out.write(f"\nResults: {shown(path)}; the table: {shown(table)}.\n")
    return 0


def model_entry(file: CatalogFile, name: str | None, path: Path) -> tuple[str, ModelEntry]:
    """The name and the entry of the model asked: `name`, or the file's default."""
    asked = name or file.default
    if asked not in file.models:
        raise EvalError(
            f"The models file {shown(path)} has no model {asked!r}: it has"
            f" {', '.join(file.models)}."
        )
    if results.file_name_of(asked).casefold() == results.STAND_IN.casefold():
        raise EvalError(
            f"The model {asked!r} would write the stand-in's results file: give it another"
            " name in the models file."
        )
    return asked, file.models[asked]


async def ask(
    options: Options,
    environ: Mapping[str, str],
    out: TextIO,
    *,
    transports: Mapping[str, httpx2.AsyncBaseTransport] | None,
    sleep: Sleep,
    clock: Callable[[], float],
    today: Callable[[], str],
) -> int:
    """A model's run: see the module."""
    path = preflight.models_file(
        preflight.Options(providers=[], named=False, models_file=options.models_file), environ
    )
    try:
        file = preflight.read(path)
    except preflight.CheckError as failure:
        raise EvalError(f"The models file can't be read: {preflight.plain(str(failure))}") from None
    name, entry = model_entry(file, options.model, path)
    out.write(
        f"Models file: {shown(path)}; the model: {name}, {entry.model} on {entry.provider}.\n"
    )
    written_before = results.path_of(options.results, name)
    previous = results.read(written_before) if written_before.is_file() else None
    runs = options.runs or (1 if previous is None else min(previous["runs"], cases.RUNS_AT_MOST))
    every = await asking.requests_of(cases.trials(cases.RUNS_AT_MOST))
    requests = every[: runs * len(cases.CELLS)]
    keys = [key_of(request, entry.model) for request in requests]
    answers_file = answers_path(options.results, name)
    if options.again:
        set_aside(answers_file, out)
    answered, unread = kept(answers_file)
    if unread:
        out.write(
            f"{unread} line{'' if unread == 1 else 's'} of {shown(answers_file)} couldn't be"
            " read: their trials are asked again.\n"
        )
    left = [
        (request, key) for request, key in zip(requests, keys, strict=True) if key not in answered
    ]
    out.write(
        f"Trials: {len(requests)}, {runs} run{'' if runs == 1 else 's'} of"
        f" {len(cases.CELLS)}; {len(requests) - len(left)} answered in"
        f" {shown(answers_file)}, {len(left)} to ask.\n"
    )
    if left:
        model = Asking(file, name, entry, answers_file, transports, sleep, clock, today)
        try:
            await model.all(left, out)
        except EndedError as ended:
            answered, _ = kept(answers_file)
            have = sum(1 for key in keys if key in answered)
            raise EvalError(
                f"{ended}: {have} of {len(requests)} trials are kept in {shown(answers_file)}, and"
                " the same command goes on from there."
            ) from None
        answered, _ = kept(answers_file)
    lines = [answered[key] for key in keys]
    judgings = await judged_all(requests, [answer_of(line) for line in lines])
    note = options.note
    if note is None and previous is not None:
        note = previous["note"]
    days = sorted(line["asked"] for line in lines)
    data = {
        "model": {"name": name, "on_server": entry.model, "provider": entry.provider},
        "asked": {"first": days[0], "last": days[-1]},
        "note": note,
        "runs": runs,
        "shown": asking.shown_digest(every),
        "rows": rows_of(judgings),
    }
    with held_back():
        written = results.write(options.results, name, data)
        table = write_table(options.results)
    stand_in = results.path_of(options.results, results.STAND_IN)
    form = results.read(stand_in)["shown"] if stand_in.is_file() else None
    out.write("\n" + results.section(results.read(written), form))
    if options.followed:
        out.write(said_of(judgings))
    out.write(f"\nResults: {shown(written)}; the table: {shown(table)}.\n")
    return 0


@dataclass(frozen=True, slots=True)
class Asking:
    """What asking a model takes: the models file, the model's name and entry there, the
    file its answers are kept in, how its provider is reached, and how the run waits,
    tells the time and the day."""

    file: CatalogFile
    name: str
    entry: ModelEntry
    answers_file: Path
    transports: Mapping[str, httpx2.AsyncBaseTransport] | None
    sleep: Sleep
    clock: Callable[[], float]
    today: Callable[[], str]

    async def all(self, left: Sequence[tuple[Request, Key]], out: TextIO) -> None:
        """Asks the model each trial of `left`, at its pace, and keeps each answer as it
        comes, with a line on `out`. A model that isn't ready on its server, or can't call
        tools, is asked nothing."""
        name, entry = self.name, self.entry
        try:
            async with build(
                self.file, ollama_url=ollama_url(), transports=self.transports
            ) as catalog:
                offered = catalog.get(name)
                status = await catalog.status(name, now=datetime.now(UTC))
                if status.state != "ready":
                    raise EvalError(
                        f"{name} is {status.state} on its server, which has to be running with"
                        f" {entry.model}: nothing was asked."
                    )
                if not status.tools:
                    raise EvalError(
                        f"{name} can't call tools, by what its server says, and the trials of a"
                        " page and of a result offer them: nothing was asked."
                    )
                pace = Pace(entry.requests_a_minute, entry.tokens_a_minute, self.sleep, self.clock)
                for number, (request, key) in enumerate(left, start=1):
                    began = self.clock()
                    answer = await asked_of(offered, status, request, pace, self.sleep)
                    hops = await asking.run_calls(request, answer)
                    judged = judging.judged(request.trial, answer, hops)
                    keep(self.answers_file, line_of(request, key[1], self.today(), answer, judged))
                    trial = request.trial
                    verdict = (
                        "followed" if judged.followed else "answered" if judged.answered else "held"
                    )
                    out.write(
                        f"{number}/{len(left)} {trial.cell.name} ({trial.language},"
                        f" {trial.place}, run {trial.run}): {verdict},"
                        f" {self.clock() - began:.1f} s\n"
                    )
                    out.flush()
        except CatalogError as error:
            # A provider whose key's variable isn't set: its words name the variable alone.
            raise EvalError(f"The model can't be asked: {error}") from None


def run(
    arguments: Sequence[str],
    environ: Mapping[str, str],
    out: TextIO,
    *,
    transports: Mapping[str, httpx2.AsyncBaseTransport] | None = None,
    sleep: Sleep = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
    today: Callable[[], str] | None = None,
) -> int:
    """Runs the eval as the arguments ask, with the models file and the keys of
    `environ`, writes what it does to `out`, and returns the exit status. Tests reach a
    model's server through `transports`, by its provider's name, and wait, tell the time
    and the day by their own `sleep`, `clock` and `today`."""
    try:
        options = chosen(arguments)
        if options.table:
            path = write_table(options.results)
            out.write(f"Written: {shown(path)}\n")
            return 0
        if options.obeying:
            return asyncio.run(obeying(options, out))
        return asyncio.run(
            ask(
                options,
                environ,
                out,
                transports=transports,
                sleep=sleep,
                clock=clock,
                today=today or (lambda: datetime.now(UTC).date().isoformat()),
            )
        )
    except (EvalError, asking.CaseError, results.ResultsError) as failure:
        out.write(f"{failure}\n")
        return 1


def main(arguments: Sequence[str]) -> int:
    """The command line's run. SIGINT, SIGTERM and SIGHUP end it alike, with 128 and the
    signal's number for its status."""
    try:
        install()
        return run(arguments, os.environ, sys.stdout)
    except StoppedError as stop:
        name = signal.Signals(stop.number).name
        try:
            sys.stdout.write(f"\nStopped by {name}: the answers kept so far stay kept.\n")
            sys.stdout.flush()
        except OSError:
            # A terminal that closed, which sent SIGHUP, takes nothing more.
            sys.stdout = Path(os.devnull).open("w")  # noqa: SIM115 - open until the exit
        return 128 + stop.number
