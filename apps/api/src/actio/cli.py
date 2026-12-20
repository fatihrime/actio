"""Command-line entry point: ``python -m actio --role api``.

Actio is one application that runs as different processes, chosen with ``--role``:

- ``api`` serves HTTP;
- ``migrate`` brings the database schema up to date, then exits. It runs before the API
  starts, as its own step, so the API never changes the schema it is serving from;
- ``worker`` runs the background jobs, until it is told to stop;
- ``all`` serves HTTP as ``api`` does, with the worker inside the same process: for the
  smallest installations, and for ``make dev``. It doesn't migrate either.

Beside the roles, ``plan`` does a piece of an installer's work, and exits: ``actio plan
EMAIL`` says which plan of the plans file an account is on, ``actio plan EMAIL NAME``
puts it on the plan ``NAME`` of its own, and ``actio plan EMAIL --default`` takes its own
plan away, so that it has the one the file names for accounts again. It reads the plans
file alone, and connects to the database alone, and of the settings it reads those two's
alone (`PlanSettings`): it runs without Valkey's.

So does ``knowledge``, for the installation's knowledge base, which a channel's chats are
answered from (ADR 0080): ``actio knowledge FOLDER`` replaces it with the files of the
folder, ``actio knowledge`` says what it holds, and ``actio knowledge --none`` empties
it. It reads the folder here, and the models file, to refuse a load that no model would
embed; it connects to the database alone, and of the settings it reads those two's alone
(`KnowledgeSettings`).

A setting that is missing or wrong ends any role, `actio plan` and `actio knowledge`, with
one line and status 2, as a mistake in a file of `config/` does: each such setting named
by its environment variable, with what is wrong with it, and never the value it was
given, since the database's address holds a password.
"""

import argparse
import asyncio
import copy
import logging
import os
import stat
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from uvicorn.config import LOGGING_CONFIG

from actio import worker
from actio.catalog import CatalogError, read_file
from actio.core import ids, jobs, schema
from actio.core.database import create_engine, create_session_factory
from actio.core.settings import DatabaseSettings, KnowledgeSettings, PlanSettings, Settings
from actio.identity import accounts
from actio.knowledge import base, documents, search
from actio.usage.plans import Plan, Plans, PlansError
from actio.usage.plans import load as load_plans
from actio.usage.plans import read_file as read_plans

ROLES = ("api", "migrate", "worker", "all")

PLAN_USAGE = "actio plan EMAIL [NAME | --default]"

KNOWLEDGE_USAGE = "actio knowledge [FOLDER | --none]"

WAITS_FOR_REQUESTS_S = 25
"""How long the web server waits, when it is told to stop, for the requests it is
answering, before it cuts them off.

The ones that last are the readers of answers being written. Those answers end by
themselves: they are halted `GRACE` after the process was told to stop, and recorded
within `LAST_WORDS` (`actio.chat.running`), and their readers with them. So this wait
has to be the longer one, or a reader is cut off before being told how the answer
ended. And whatever stops the process has to wait longer still: `stop_grace_period` in
compose.yaml. Tests hold the three together."""

KEEPS_A_CONNECTION_S = 180
"""How long the web server keeps a connection that nothing is asked on, after its last
answer, before it closes it.

The proxy closes its side first, after `keepalive` in deploy/caddy/Caddyfile, 2 minutes,
and it must: a request sent on a kept connection in the instant its server closes that
connection gets no answer. One that may be repeated, as a GET, the proxy sends again by
itself; any other, as a POST, is a 502 of the proxy's own, with nothing in either log.
uvicorn's own 5 seconds closed first. A test in deploy/tests holds this a minute above
the proxy's."""

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
"""How the worker writes a record in its log: one line, with the time, the level, the
logger and the message."""

ACCESS_LINE_NAMED_BY = "actio.api.request_ids.InAccessLine"
"""The filter of uvicorn's access handler in the API's log, by its dotted path: it gives
each access line's record the field `request`, ` request <id>` or nothing. Named and not
imported, so that the roles that serve no HTTP don't load the web framework."""

QUERY_LEFT_OUT_BY = "actio.api.request_ids.QueryLeftOut"
"""The access handler's second filter, by its dotted path, as the first is named: it
writes the access line of a request at the WhatsApp webhook without its query, which
holds the installation's verify token (ADR 0083)."""


def main(argv: Sequence[str] | None = None) -> None:
    given = sys.argv[1:] if argv is None else argv
    if given and given[0] == "plan":
        _plan(given[1:])
        return
    if given and given[0] == "knowledge":
        _knowledge(given[1:])
        return
    parser = argparse.ArgumentParser(
        prog="actio",
        description="Run an Actio process.",
        epilog=(
            f"{PLAN_USAGE} says which plan an account is on, or puts it on another."
            f" {KNOWLEDGE_USAGE} loads the installation's knowledge base from a folder,"
            " says what it holds, or empties it."
        ),
    )
    parser.add_argument(
        "--role", choices=ROLES, default="api", help="process to run (default: %(default)s)"
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help=(
            "restart the API, and the worker inside it in the all role, when the code"
            " changes (development only)"
        ),
    )
    args = parser.parse_args(argv)
    if args.reload and args.role not in ("api", "all"):
        parser.error(f"--reload restarts the API's server; the {args.role} role has none")

    settings = _read(Settings, parser)
    if args.role == "migrate":
        revision = schema.upgrade(settings.database_url.get_secret_value())
        sys.stdout.write(f"The database schema is at migration {revision}.\n")
        return
    if args.role == "worker":
        # No web server sets the log up here. One line a record, on stderr.
        logging.basicConfig(level=settings.log_level.upper(), format=LOG_FORMAT)
        # Reading which migration the database is at makes Alembic say, at the info
        # level, how it would run migrations. The worker runs none.
        logging.getLogger("alembic").setLevel(logging.WARNING)
        # And the HTTP client writes a line for each request to a model's server: two
        # for every title. The `all` role leaves them out too.
        logging.getLogger("httpx2").setLevel(logging.WARNING)
        # Below the client, its transport's trace, at the debug level, names the host and
        # the address connected to, and writes an answer's headers: for a page read, what
        # a person or a model named (ADR 0067). The `all` role keeps the root at warning.
        logging.getLogger("httpcore2").setLevel(logging.WARNING)
        try:
            # The models file, as for the API: a mistake in it is one line, before the
            # worker starts. One that only shows when the models are built, such as a
            # key's variable that isn't set, comes out of the run. No plans file: no job
            # costs anything.
            read_file(settings.models_file)
            asyncio.run(worker.run(settings))
        except CatalogError as error:
            parser.exit(2, f"actio: {error}\n")
        except (jobs.DatabaseUnreachableError, worker.NotMigratedError) as error:
            parser.exit(1, f"actio: {error}\n")
        return

    try:
        # The app reads the two files again when it starts. Reading them here first
        # turns a mistake in one into one clear line, instead of a failed startup's trace.
        offered = read_file(settings.models_file).models
        load_plans(settings.plans_file, models=offered)
    except (CatalogError, PlansError) as error:
        parser.exit(2, f"actio: {error}\n")

    app = "actio.app:create_app"
    if args.role == "all":
        app = "actio.app:create_app_with_worker"
    uvicorn.run(
        app,
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        server_header=False,  # don't advertise the server software
        forwarded_allow_ips=settings.forwarded_allow_ips,
        timeout_graceful_shutdown=WAITS_FOR_REQUESTS_S,
        timeout_keep_alive=KEEPS_A_CONNECTION_S,
        reload=args.reload,
        # Watch only this package, not the whole repository.
        reload_dirs=[str(Path(__file__).parent)] if args.reload else None,
        # In either role: with uvicorn's own log, nothing Actio says below a warning
        # would be written, and its warnings bare.
        log_config=_log_config(settings),
    )


def _read[Read: DatabaseSettings](settings: type[Read], parser: argparse.ArgumentParser) -> Read:
    """The settings `settings` holds, from the environment; or, when one is missing or
    wrong, the end of the process, with one line on stderr and status 2: see
    `_what_is_wrong`."""
    try:
        return settings()
    except ValidationError as error:
        parser.exit(2, f"actio: {_what_is_wrong(error)}\n")


def _what_is_wrong(error: ValidationError) -> str:
    """Each setting that is missing or wrong, by its environment variable, such as
    `ACTIO_DATABASE_URL`, with what is wrong with it, in one line. Never what was given,
    which the error's own text and each fault's `input` hold: the database's address
    holds a password. A fault's message holds none of it."""
    prefix = str(PlanSettings.model_config.get("env_prefix", ""))
    said = []
    for fault in error.errors():
        variable = (prefix + "_".join(str(part) for part in fault["loc"])).upper()
        if fault["type"] == "missing":
            said.append(f"{variable} isn't set")
        else:
            said.append(f"{variable} is wrong: {fault['msg'].removeprefix('Value error, ')}")
    return "; ".join(said)


class PlanError(Exception):
    """What keeps `actio plan` from doing what it was asked, in one line: no account has
    the address."""


class DatabaseError(Exception):
    """What keeps a command beside the roles, `actio plan` or `actio knowledge`, from
    doing what it was asked, in one line: the database can't be reached, or isn't at this
    code's migration."""


def _plan(argv: Sequence[str]) -> None:
    """`actio plan`: say which plan an account is on, or put it on another. Success is
    one line on stdout; a failure is one line on stderr, and status 1 for the account or
    the database, 2 for the plans file or a plan it doesn't have."""
    parser = argparse.ArgumentParser(
        prog="actio",
        usage=PLAN_USAGE,
        description=(
            "Say which plan of the plans file an account is on, or put it on another. A"
            " change holds from the account's next request."
        ),
    )
    parser.add_argument("email", metavar="EMAIL", help="the account's email address")
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "name", metavar="NAME", nargs="?", help="put the account on the plan of this name"
    )
    which.add_argument(
        "--default",
        action="store_true",
        help="take the account's own plan away: it has the one the file names for accounts",
    )
    args = parser.parse_args(argv)

    # The database's address and the plans file alone: nothing here asks Valkey.
    settings = _read(PlanSettings, parser)
    try:
        # The plans file alone: no model is asked anything here.
        plans = Plans(read_plans(settings.plans_file))
    except PlansError as error:
        parser.exit(2, f"actio: {error}\n")
    if args.name is not None and plans.named(args.name) is None:
        names = [f'"{name}"' for name in plans.names()]
        listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        parser.exit(
            2, f'actio: {settings.plans_file} has no plan "{args.name}": its plans are {listed}\n'
        )
    try:
        said = asyncio.run(
            plan(
                settings.database_url.get_secret_value(),
                plans,
                args.email,
                to=args.name,
                change=args.name is not None or args.default,
            )
        )
    except (PlanError, DatabaseError) as error:
        parser.exit(1, f"actio: {error}\n")
    sys.stdout.write(f"{said}\n")


async def plan(database_url: str, plans: Plans, email: str, *, to: str | None, change: bool) -> str:
    """Say which plan the account with the address `email` is on. With `change`, put it on
    the plan `to` of `plans`, of its own, or with `None` take its own plan away, and
    commit that. Returns the line to say. Raises `PlanError`, and `DatabaseError`.

    The database's migration is read first: at another than this code's, the account's
    plan may have no column to be read from or written to."""
    address = accounts.normalize_email(email)
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as db:
            await _at_this_codes_migration(db)
            if not change:
                own = await accounts.own_plan(db, email=email)
                said = f"{address} is on the plan {_on(plans, own)}"
                if own is not None and plans.named(own) is None:
                    said += f": meanwhile it has {_on(plans, None)}"
                return f"{said}."
            before = await accounts.put_on_plan(db, email=email, plan=to)
            if before == to:
                return f"{address} is already on the plan {_on(plans, to)}: nothing was changed."
            await db.commit()
            return (
                f"{address} is now on the plan {_on(plans, to)}."
                f" Before, it was on {_on(plans, before)}."
            )
    except accounts.NoSuchAccountError:
        raise PlanError(f"no account has the address {address}") from None
    finally:
        await engine.dispose()


async def _at_this_codes_migration(db: AsyncSession) -> None:
    """Raise `DatabaseError` unless the database can be reached, and is at the migration
    this code expects."""
    try:
        revision = await schema.current(await db.connection())
    except (SQLAlchemyError, OSError) as error:
        # The driver's own words, in one line: SQLAlchemy adds a second one about itself.
        said = str(getattr(error, "orig", None) or error).splitlines()[0]
        raise DatabaseError(f"couldn't connect to the database: {said}") from error
    mismatch = schema.mismatch(revision, schema.head())
    if mismatch is not None:
        raise DatabaseError(mismatch)


def _on(plans: Plans, own: str | None) -> str:
    """The plan an account that is on `own` of its own has, or on none of its own, in
    words: its name, its title, and whether it is the account's own."""
    if own is None:
        accounts_plan = plans.plan_for(is_guest=False, own_plan=None)
        return f"{_named(accounts_plan)}, the one the plans file names for accounts"
    found = plans.named(own)
    if found is None:
        return f'"{own}", its own, which the plans file doesn\'t have'
    return f"{_named(found)}, its own"


def _named(found: Plan) -> str:
    return f'"{found.name}" ({found.title})'


class NotLoadedError(Exception):
    """Why `actio knowledge FOLDER` keeps nothing of the folder, in one line: the folder,
    or the first of its files that is wrong, and what is wrong with it."""


def _knowledge(argv: Sequence[str]) -> None:
    """`actio knowledge`: replace the installation's knowledge base with a folder's files,
    say what it holds, or empty it. Success is said on stdout; a failure is one line on
    stderr, and status 1 for the database, 2 for anything wrong with what it was given:
    the settings, the models file, the folder or one of its files. Nothing is changed
    then."""
    parser = argparse.ArgumentParser(
        prog="actio",
        usage=KNOWLEDGE_USAGE,
        description=(
            "Replace the installation's knowledge base, which the channels' chats are"
            " answered from, with the files of a folder; say what it holds; or empty it."
        ),
    )
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "folder",
        metavar="FOLDER",
        nargs="?",
        type=Path,
        help=(
            "keep every file under it, at any depth, whose name and folders' names don't"
            " begin with a dot, in the place of what the knowledge base holds"
        ),
    )
    which.add_argument("--none", action="store_true", help="empty the knowledge base")
    args = parser.parse_args(argv)

    # The database's address and the models file alone: nothing here asks Valkey.
    settings = _read(KnowledgeSettings, parser)
    files: list[base.File] | None = None
    if args.folder is not None:
        try:
            # The models file, as for the roles: a mistake in it is one line. No model is
            # asked anything here.
            offered = read_file(settings.models_file)
        except CatalogError as error:
            parser.exit(2, f"actio: {error}\n")
        if offered.embeddings is None:
            parser.exit(
                2,
                f"actio: {settings.models_file} names no model that embeds texts"
                " ([embeddings]): no document of the knowledge base would ever be ready\n",
            )
        try:
            files = _files_in(args.folder)
        except NotLoadedError as error:
            parser.exit(2, f"actio: {error}\n")
    elif args.none:
        files = []
    try:
        said = asyncio.run(
            knowledge(settings.database_url.get_secret_value(), files, now=datetime.now(UTC))
        )
    except DatabaseError as error:
        parser.exit(1, f"actio: {error}\n")
    sys.stdout.write(f"{said}\n")


def _files_in(folder: Path) -> list[base.File]:
    """The files the knowledge base is loaded from: every regular file under `folder`, at
    any depth, whose name doesn't begin with a dot and that lies in no folder whose name
    does, in the order of their paths under it, segment by segment. A symbolic link is
    passed over, never followed, and so is anything else that isn't a regular file. Each
    named by its file's name alone, made one line (`documents.cleaned`), its kind told
    by its bytes (`documents.kind_of`).

    Raises `NotLoadedError` for the folder that isn't one, holds no such file or more
    than `base.FILES_AT_MOST`, or can't be listed, and for the first file, in that order,
    whose name is nothing once made one line, that is empty or longer than
    `documents.MAX_BYTES`, by its size before any of it is read, or of no kind Actio
    reads, or that can't be read: by its path under the folder. And for the folder whose
    files, read in that order, are together more than `base.BYTES_AT_MOST`, as soon as
    they are: never more than that and one file is held."""
    if not folder.is_dir():
        raise NotLoadedError(f"{folder} is not a folder")
    found = sorted(_paths_under(folder))
    if not found:
        raise NotLoadedError(
            f"{folder} holds no file to read: none whose name, or a folder's above it,"
            " doesn't begin with a dot"
        )
    if len(found) > base.FILES_AT_MOST:
        raise NotLoadedError(
            f"{folder} holds {len(found)} files, and the knowledge base takes"
            f" {base.FILES_AT_MOST} at the most"
        )
    files: list[base.File] = []
    read = 0
    for under in found:
        file = _file(folder, under)
        read += len(file.content)
        if read > base.BYTES_AT_MOST:
            raise NotLoadedError(
                f"{folder} holds more than {base.BYTES_AT_MOST:,} bytes of files, which the"
                f" knowledge base takes at the most: {under} is the first past them"
            )
        files.append(file)
    return files


def _paths_under(folder: Path) -> list[Path]:
    """The paths under `folder` of its regular files, as `_files_in` takes them, in no
    order."""
    found: list[Path] = []

    def unlisted(error: OSError) -> None:
        raise error

    try:
        # Not following a link: one to a folder is among the names, as a link to a file.
        for at, folders, names in folder.walk(on_error=unlisted):
            folders[:] = [name for name in folders if not name.startswith(".")]
            for name in names:
                path = at / name
                if not name.startswith(".") and stat.S_ISREG(path.lstat().st_mode):
                    found.append(path.relative_to(folder))
    except OSError as error:
        raise NotLoadedError(
            f"{_named_by(folder, error)} can't be read: {error.strerror}"
        ) from None
    return found


def _file(folder: Path, under: Path) -> base.File:
    """The file at `under`, a path under `folder`, as the knowledge base keeps it, or
    `NotLoadedError` for what is wrong with it."""
    name = documents.cleaned(under.name)
    if name is None:
        raise NotLoadedError(
            f"{under}: its name is blank, or longer than {documents.NAME_MAX} characters,"
            " once it is made one line"
        )
    path = folder / under
    try:
        size = path.lstat().st_size
        if size > documents.MAX_BYTES:
            raise NotLoadedError(_too_long(under, size))
        # Never through a link put in its place since it was listed.
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as opened:
            # A byte more than is taken, for a file that grew since its size was read.
            content = opened.read(documents.MAX_BYTES + 1)
    except OSError as error:
        raise NotLoadedError(f"{under} can't be read: {error.strerror}") from None
    if not content:
        raise NotLoadedError(f"{under} is empty")
    if len(content) > documents.MAX_BYTES:
        raise NotLoadedError(_too_long(under, len(content)))
    kind = documents.kind_of(content)
    if kind is None:
        raise NotLoadedError(
            f"{under} is of no kind Actio reads: a PDF, a Word file (.docx), or text in UTF-8"
        )
    return base.File(name, kind, content)


def _too_long(under: Path, size: int) -> str:
    return f"{under} is {size:,} bytes, and a document is {documents.MAX_BYTES:,} bytes at the most"


def _named_by(folder: Path, error: OSError) -> Path:
    """The folder that `error`, of listing one, names, by its path under `folder` where it
    is one below it, else as it names it, or `folder` when it names none."""
    if error.filename is None:
        return folder
    named = Path(os.fsdecode(error.filename))
    return named.relative_to(folder) if named != folder and named.is_relative_to(folder) else named


async def knowledge(
    database_url: str,
    files: Sequence[base.File] | None,
    *,
    now: datetime,
    new_id: Callable[[], uuid.UUID] = ids.new_id,
) -> str:
    """Say what the knowledge base holds, with `files` `None`; else replace it with
    `files`, which none empties, at `now`, the documents' ids made by `new_id`, and
    commit that. Returns what to say. Raises `DatabaseError`.

    The database's migration is read first, as for `actio plan`: at another than this
    code's, a document of no account may have no column to be kept in."""
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as db:
            await _at_this_codes_migration(db)
            if files is None:
                return _held(await base.held(db))
            loaded = await base.put(db, files, new_id=new_id, now=now)
            await db.commit()
            return _loaded(loaded)
    finally:
        await engine.dispose()


def _held(held: Sequence[base.Held]) -> str:
    """What `actio knowledge` says the knowledge base holds."""
    if not held:
        return (
            "The knowledge base holds no documents: actio knowledge FOLDER loads the files"
            " of a folder into it."
        )
    passages = sum(document.passages for document in held)
    said = [
        f"The knowledge base holds {_many(len(held), 'document')},"
        f" with {_many(passages, 'passage')} in all:"
    ]
    for document in held:
        state = (
            document.state
            if document.failed_for is None
            else f"{document.state} ({document.failed_for})"
        )
        said.append(f"- {state}, {_many(document.passages, 'passage')}: {document.name}")
    if passages > search.PASSAGES_AT_MOST:
        said.append(
            f"A channel's question is searched among every one of its {passages:,}"
            f" passages, compared one by one, about 10 ms a thousand: more than the"
            f" {search.PASSAGES_AT_MOST:,} a conversation's own documents may have."
        )
    return "\n".join(said)


def _loaded(loaded: base.Loaded) -> str:
    """What `actio knowledge` says once it replaced the knowledge base, or emptied it."""
    if not loaded.kept:
        if not loaded.before:
            return "The knowledge base held no documents: nothing was deleted."
        return f"The knowledge base is empty now: {_many(loaded.before, 'document')} deleted."
    replaced = (
        "in the place of none"
        if not loaded.before
        else f"in the place of the {_many(loaded.before, 'document')} it held"
    )
    return (
        f"The knowledge base holds {_many(len(loaded.kept), 'document')} now, {replaced}.\n"
        "The worker reads and embeds them: actio knowledge says when each is ready, and"
        " until then the channels' chats are answered from those that are."
    )


def _many(count: int, thing: str) -> str:
    """`count` things, in words: `1 document`, `2 documents`."""
    return f"{count:,} {thing}" if count == 1 else f"{count:,} {thing}s"


def _log_config(settings: Settings) -> dict[str, Any]:
    """The log of the API, in the `api` role and in the `all` role: uvicorn's own, and
    Actio's beside it.

    uvicorn's sets up only its own loggers, so everyone else's records below a warning
    would be lost, and the rest written bare, with no time and no level: what the API
    says of a request, such as which key asked a chat completion, and in the `all` role
    the worker's lines. Here Actio's and the queue's are written from the settings'
    level, and everyone else's from warnings up, each in one line as the worker role
    writes it. Below a warning, the HTTP client
    writes a line for each request to a model's server, the reloader one for each change,
    and Alembic two each time the database's migration is read.

    And uvicorn's access line of a request under `/v1/` ends with the request's id, the
    one its answer's header says and Actio's own lines about it say, ` request <id>`: a
    filter on the access handler (`ACCESS_LINE_NAMED_BY`) gives each record that field,
    empty for a request that has no id, and the access formatter's `fmt` is uvicorn's own
    with the field at its end (ADR 0050). The access line of a request at the WhatsApp
    webhook is written without its query, which holds the installation's verify token, by
    a second filter (`QUERY_LEFT_OUT_BY`, ADR 0083). The access line of any other request
    that has no id, and every other line of uvicorn's, are as uvicorn writes them.

    A copy of uvicorn's, which uvicorn writes into, and given to uvicorn rather than set
    up here: with --reload, the server runs in a process of its own, which sets up its
    log from uvicorn's config alone. So the filters are named by their dotted paths, and
    imported there.
    """
    level = logging.getLevelNamesMapping()[settings.log_level.upper()]
    config = copy.deepcopy(LOGGING_CONFIG)
    config["filters"] = {
        "request": {"()": ACCESS_LINE_NAMED_BY},
        "query": {"()": QUERY_LEFT_OUT_BY},
    }
    config["handlers"]["access"]["filters"] = ["request", "query"]
    config["formatters"]["access"]["fmt"] += "%(request)s"
    config["formatters"]["actio"] = {"format": LOG_FORMAT}
    config["handlers"]["actio"] = {
        "class": "logging.StreamHandler",
        "formatter": "actio",
        "stream": "ext://sys.stderr",
    }
    config["loggers"] |= {"actio": {"level": level}, "procrastinate": {"level": level}}
    config["root"] = {"handlers": ["actio"], "level": max(level, logging.WARNING)}
    return config
