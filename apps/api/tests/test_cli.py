import asyncio
import contextvars
import copy
import functools
import io
import logging
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
import psycopg_pool
import pytest
import uvicorn
import uvicorn.config

from actio import cli, worker
from actio.api import whatsapp as whatsapp_routes
from actio.api.request_ids import QUERY_LEFT_OUT_AT, InAccessLine, QueryLeftOut
from actio.core import jobs, schema
from actio.core.database import create_engine, create_session_factory
from actio.core.settings import Settings
from actio.knowledge import base, documents, search

DATABASE = "postgresql://actio:pw@127.0.0.1:1/actio"
VALKEY = "valkey://127.0.0.1:1/0"
MODELS = Path(__file__).resolve().parents[3] / "config" / "models.toml"
PLANS = MODELS.with_name("plans.toml")


@pytest.fixture(autouse=True)
def stores(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two required settings, and the repository's models and plans files wherever
    the tests are run from. Nothing in these tests connects unless it says so."""
    monkeypatch.setenv("ACTIO_DATABASE_URL", DATABASE)
    monkeypatch.setenv("ACTIO_VALKEY_URL", VALKEY)
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(MODELS))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(PLANS))


def test_api_role_serves_the_app_factory_with_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setenv("ACTIO_PORT", "9000")
    monkeypatch.setenv("ACTIO_FORWARDED_ALLOW_IPS", "*")

    cli.main(["--role", "api"])

    [(args, kwargs)] = calls
    assert args == ("actio.app:create_app",)
    assert kwargs["factory"] is True
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["port"] == 9000
    assert kwargs["server_header"] is False
    assert kwargs["forwarded_allow_ips"] == "*"
    assert kwargs["reload"] is False
    assert "log_config" in kwargs  # Actio's own records too: see the tests of the log below


def test_the_all_role_serves_the_app_with_the_worker_as_the_api_role_serves_the_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setenv("ACTIO_PORT", "9000")
    monkeypatch.setenv("ACTIO_FORWARDED_ALLOW_IPS", "*")

    cli.main(["--role", "api"])
    cli.main(["--role", "all"])

    [(api, served_as_api), (both, served_as_all)] = calls
    assert api == ("actio.app:create_app",)
    assert both == ("actio.app:create_app_with_worker",)
    # Host, port, the wait at a stop, the log, and the rest: only the app differs.
    assert served_as_all == served_as_api
    assert served_as_all["log_config"] is not served_as_api["log_config"]  # a copy each


def test_the_server_is_told_how_long_to_wait_for_its_requests_when_it_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a limit it would wait for ever for a request that never ends, and be
    killed in the end. How the limit fits the time answers get, and the time Docker
    gives, is checked where all three are in view: deploy/tests."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **kwargs: calls.append(kwargs))

    cli.main(["--role", "api"])

    [kwargs] = calls
    assert kwargs["timeout_graceful_shutdown"] == cli.WAITS_FOR_REQUESTS_S == 25


@pytest.mark.parametrize("role", ["api", "all"])
def test_the_server_is_told_how_long_to_keep_a_connection_that_nothing_is_asked_on(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Longer than the proxy keeps one, so that the proxy closes it first: uvicorn's own
    5 seconds closed it under a request the proxy was sending, which got no answer. How
    it fits the proxy's time is checked where both are in view: deploy/tests."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **kwargs: calls.append(kwargs))

    cli.main(["--role", role])

    [kwargs] = calls
    assert kwargs["timeout_keep_alive"] == cli.KEEPS_A_CONNECTION_S == 180


def test_a_process_that_runs_the_worker_too_is_given_no_longer_to_stop_than_the_api() -> None:
    """In the all role the worker is told to stop at the signal, at the same moment as
    the answers, so the job in hand has its grace while the web server waits for its
    requests. Shorter than that wait, the grace is over before the server shuts the
    application down, and the time Docker gives the API is enough for both (checked in
    deploy/tests). Told only then, the worker's grace would come on top of the server's
    wait."""
    assert jobs.SHUTDOWN_GRACE_S < cli.WAITS_FOR_REQUESTS_S


@pytest.mark.parametrize("role", ["api", "all"])
def test_reload_watches_only_the_api_package(role: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **kwargs: calls.append(kwargs))

    cli.main(["--role", role, "--reload"])

    [kwargs] = calls
    assert kwargs["reload"] is True
    assert kwargs["reload_dirs"] == [str(Path(cli.__file__).parent)]


@contextmanager
def logging_put_back() -> Iterator[None]:
    """Whatever the test sets up in the log is undone afterwards, pass or fail: each
    logger's level, handlers and propagation, the root's included. A logger made
    meanwhile is left as a new one is."""
    manager = logging.root.manager

    def loggers() -> list[logging.Logger]:
        named = list(manager.loggerDict.values())
        return [logging.root, *(found for found in named if isinstance(found, logging.Logger))]

    before = {
        logger: (logger.level, list(logger.handlers), logger.propagate, logger.disabled)
        for logger in loggers()
    }
    try:
        yield
    finally:
        for logger in loggers():
            level, handlers, propagate, disabled = before.get(
                logger, (logging.NOTSET, [], True, False)
            )
            logger.setLevel(level)
            logger.handlers = handlers
            logger.propagate = propagate
            logger.disabled = disabled


WRITTEN_AS_THE_WORKER_DOES = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} ")
"""The start of a line of the worker's log: the time."""


@pytest.mark.parametrize(
    ("level", "written", "left_out"),
    [
        (
            "debug",
            [
                ("actio.worker", logging.DEBUG),
                ("procrastinate.worker", logging.DEBUG),
                ("httpx2", logging.WARNING),
            ],
            [("httpx2", logging.INFO), ("alembic.runtime.migration", logging.INFO)],
        ),
        (
            "info",  # the level the settings have unless they are told another
            [
                ("actio.api.gateway", logging.INFO),
                ("actio.usage.limits", logging.INFO),
                ("actio.chat.relay", logging.WARNING),
                ("httpx2", logging.WARNING),
            ],
            [("actio.api.gateway", logging.DEBUG), ("httpx2", logging.INFO)],
        ),
        (
            "error",
            [
                ("actio.worker", logging.ERROR),
                ("procrastinate.worker", logging.ERROR),
                ("httpx2", logging.ERROR),
            ],
            [
                ("actio.worker", logging.WARNING),
                ("procrastinate.worker", logging.WARNING),
                ("httpx2", logging.WARNING),
            ],
        ),
    ],
)
@pytest.mark.parametrize("role", ["api", "all"])
def test_the_api_logs_actio_and_the_queue_from_the_settings_level_and_the_rest_from_warnings(
    role: str,
    level: str,
    written: list[tuple[str, int]],
    left_out: list[tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """In either role: `api`, as the containers run it, and `all`, as `make dev` does.
    What the API says of a request below a warning, such as which key asked a chat
    completion, is Actio's own, and so are the worker's lines, such as what the sweep
    deleted, with the queue's. uvicorn's own log sets up only its own loggers: it would
    drop those, and write a warning of Actio's bare, with no time and no level. Other
    libraries say a lot below a warning: a line for each request to a model's server,
    for each change the reloader sees, two each time Alembic reads the database's
    migration.

    The log is set up as uvicorn sets it up, from what it was given, and records are
    sent through it. uvicorn's own lines are written as uvicorn writes them, once; and
    its config is uvicorn's own but for its access line, which ends with a request's id
    (ADR 0050), and is written without its query at the WhatsApp webhook (ADR 0083): the
    access handler's two filters, and the access formatter's one more field."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setenv("ACTIO_LOG_LEVEL", level)
    uvicorns_own = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)

    cli.main(["--role", role])

    [(args, kwargs)] = calls
    given = kwargs["log_config"]
    with logging_put_back():
        uvicorn.Config(*args, **kwargs)  # sets the log up, as `uvicorn.run` does
        for name, at in [*written, *left_out]:
            logging.getLogger(name).log(at, "a record of %s", name)
        logging.getLogger("uvicorn.error").error("a record of uvicorn's")
    said = [
        WRITTEN_AS_THE_WORKER_DOES.sub("<time> ", line)
        for line in capsys.readouterr().err.splitlines()
    ]

    assert said == [
        *(f"<time> {logging.getLevelName(at)} {name}: a record of {name}" for name, at in written),
        "ERROR:    a record of uvicorn's",
    ]
    but_for_the_access_line = copy.deepcopy(uvicorns_own)
    but_for_the_access_line["handlers"]["access"]["filters"] = ["request", "query"]
    but_for_the_access_line["formatters"]["access"]["fmt"] += "%(request)s"
    for part in ("formatters", "handlers", "loggers"):
        assert {name: given[part][name] for name in uvicorns_own[part]} == (
            but_for_the_access_line[part]
        )
    assert given["filters"] == {
        "request": {"()": cli.ACCESS_LINE_NAMED_BY},
        "query": {"()": cli.QUERY_LEFT_OUT_BY},
    }
    assert f"{InAccessLine.__module__}.{InAccessLine.__qualname__}" == cli.ACCESS_LINE_NAMED_BY
    assert f"{QueryLeftOut.__module__}.{QueryLeftOut.__qualname__}" == cli.QUERY_LEFT_OUT_BY
    assert uvicorns_own == uvicorn.config.LOGGING_CONFIG  # given a copy, not its own


@pytest.mark.parametrize("role", ["api", "all"])
def test_an_access_line_made_outside_any_request_is_written_as_uvicorn_writes_it(
    role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """In either role, with the log set up as uvicorn sets it up from what it was given: a
    record of uvicorn's access logger made where no request was ever named, in a context
    of its own, is uvicorn's own line, to the byte, on stdout as uvicorn writes it there.
    A request without an id, as one under `/api/`, is written so (ADR 0050)."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    cli.main(["--role", role])

    [(args, kwargs)] = calls
    with logging_put_back():
        uvicorn.Config(*args, **kwargs)  # sets the log up, as `uvicorn.run` does
        contextvars.Context().run(
            logging.getLogger("uvicorn.access").info,
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1:50000",
            "GET",
            "/api/healthz",
            "1.1",
            200,
        )

    assert capsys.readouterr().out == (
        'INFO:     127.0.0.1:50000 - "GET /api/healthz HTTP/1.1" 200 OK\n'
    )


VERIFYING = (
    "hub.mode=subscribe&hub.challenge=challenge-7351&hub.verify_token=the-verify-token-of-the-test"
)
"""The query of Meta's verification of the WhatsApp webhook, with a made-up challenge and
verify token that can't stand in a line by chance: of words, so that the scan for secrets
takes it for none."""


def access_lines(role: str, monkeypatch: pytest.MonkeyPatch, *paths: str) -> list[str]:
    """What the API's own log writes, in `role`, set up as uvicorn sets it up from what it
    was given, for a record of uvicorn's access logger made as uvicorn makes it, with
    each of `paths` as uvicorn writes it, its query after it; each made where no request
    was ever named."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    cli.main(["--role", role])
    [(args, kwargs)] = calls
    stream = io.StringIO()
    with logging_put_back():
        uvicorn.Config(*args, **kwargs)  # sets the log up, as `uvicorn.run` does
        [handler] = logging.getLogger("uvicorn.access").handlers
        assert isinstance(handler, logging.StreamHandler)
        handler.setStream(stream)
        for path in paths:
            contextvars.Context().run(
                logging.getLogger("uvicorn.access").info,
                '%s - "%s %s HTTP/%s" %d',
                "127.0.0.1:50000",
                "GET",
                path,
                "1.1",
                200,
            )
    return stream.getvalue().splitlines()


@pytest.mark.parametrize("role", ["api", "all"])
def test_the_whatsapp_webhooks_access_line_is_written_without_its_query(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In either role that serves HTTP: Meta's verification of the webhook, whose query
    holds the installation's verify token and Meta's challenge, is written with its path
    alone, the rest as uvicorn writes it (ADR 0083); and so is the same path with a last
    `/`, which the framework answers by a redirect. A delivery, which has no query, is as
    uvicorn writes it."""
    lines = access_lines(
        role,
        monkeypatch,
        f"/api/channels/whatsapp/webhook?{VERIFYING}",
        f"/api/channels/whatsapp/webhook/?{VERIFYING}",
        "/api/channels/whatsapp/webhook",
    )

    assert lines == [
        'INFO:     127.0.0.1:50000 - "GET /api/channels/whatsapp/webhook HTTP/1.1" 200 OK',
        'INFO:     127.0.0.1:50000 - "GET /api/channels/whatsapp/webhook/ HTTP/1.1" 200 OK',
        'INFO:     127.0.0.1:50000 - "GET /api/channels/whatsapp/webhook HTTP/1.1" 200 OK',
    ]
    assert {whatsapp_routes.PATH, f"{whatsapp_routes.PATH}/"} == QUERY_LEFT_OUT_AT


@pytest.mark.parametrize("role", ["api", "all"])
def test_the_same_query_on_another_path_is_written_as_uvicorn_writes_it(
    role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every other path's access line is uvicorn's own, to the character, its query in it:
    near the webhook's too."""
    paths = [
        f"/api/healthz?{VERIFYING}",
        f"/api/channels/whatsapp?{VERIFYING}",
        f"/api/channels/whatsapp/webhooks?{VERIFYING}",
        f"/v1/models?{VERIFYING}",
    ]

    lines = access_lines(role, monkeypatch, *paths)

    assert lines == [f'INFO:     127.0.0.1:50000 - "GET {path} HTTP/1.1" 200 OK' for path in paths]


@pytest.mark.parametrize(
    "written",
    [
        None,
        (),
        ("127.0.0.1:50000", "GET", f"/api/channels/whatsapp/webhook?{VERIFYING}"),
        ("127.0.0.1:50000", "GET", 7, "1.1", 200),
        {"path": f"/api/channels/whatsapp/webhook?{VERIFYING}"},
        ("127.0.0.1:50000", "GET", f"/api/channels/whatsapp/webhook?{VERIFYING}", "1.1", 200, 0),
    ],
    ids=["none", "empty", "three", "no path", "a mapping", "six"],
)
def test_a_record_whose_arguments_arent_uvicorns_is_passed_as_it_is(written: Any) -> None:
    """Filtered out nothing, changed nothing, raised nothing: only uvicorn's own form of
    an access line has a path the filter knows."""
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "%s", None, None)
    record.args = written

    assert QueryLeftOut().filter(record) is True
    assert record.args == written


def test_the_worker_role_runs_the_worker_without_the_plans_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A title asks a model, so the worker reads the models file. No job costs anything,
    so it doesn't read the plans file."""
    ran: list[Settings] = []

    async def run(settings: Settings) -> None:
        ran.append(settings)

    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it served HTTP"))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(tmp_path / "missing.toml"))

    cli.main(["--role", "worker"])

    [settings] = ran
    assert settings.database_url.get_secret_value() == DATABASE
    assert settings.models_file == MODELS


def test_the_worker_role_leaves_out_what_others_write_below_a_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Alembic's lines about migrations the worker doesn't run, the HTTP client's line for
    each request to a model's server, two for every title, and its transport's trace,
    which names the host and the address connected to and writes an answer's headers
    (ADR 0067): as the `all` role leaves them out. Also when the settings ask for
    everything, and the worker's own lines are written from the debug level."""
    heard: dict[str, tuple[bool, bool]] = {}

    async def run(settings: Settings) -> None:  # noqa: ARG001
        for name in (
            "actio.worker",
            "httpx2",
            "httpcore2.connection",
            "httpcore2.http11",
            "alembic.runtime.migration",
        ):
            logger = logging.getLogger(name)
            heard[name] = (logger.isEnabledFor(logging.INFO), logger.isEnabledFor(logging.WARNING))

    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setenv("ACTIO_LOG_LEVEL", "debug")

    with logging_put_back():
        # As in a process of its own: with a handler there already, as the test runner
        # has put one, the role's set-up of the log would change nothing.
        logging.root.handlers = []
        cli.main(["--role", "worker"])

    assert heard == {
        "actio.worker": (True, True),
        "httpx2": (False, True),
        "httpcore2.connection": (False, True),
        "httpcore2.http11": (False, True),
        "alembic.runtime.migration": (False, True),
    }


class SnagError(Exception):
    """An error that a test's job lists as worth another try."""


async def a_job_that_snags_once(database_url: str) -> None:
    """Defer a job, and run it with a worker that returns once nothing is left: the job
    raises an error that its listing names, and goes back into the queue for a minute."""

    async def snags() -> None:
        raise SnagError("the chain came off")

    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as db:
            await jobs.defer(db, "snags")
            await db.commit()
    finally:
        await engine.dispose()
    again = jobs.Again(errors=(SnagError,), waits=(timedelta(minutes=1),))
    async with asyncio.timeout(10):  # a job that went round and round would hang the run
        await jobs.work(
            [jobs.Job("snags", snags, again=again)],
            database_url=database_url,
            until_idle=True,
            on_signals=False,
        )


def put_back_without_a_trace(said: str) -> bool:
    """Whether the log says that a job is run again after an error, without its trace,
    nor a word of the error."""
    return (
        "ended with status: Error, to retry" in said
        and "Traceback" not in said
        and "the chain came off" not in said
    )


def test_the_worker_roles_log_says_a_job_is_run_again_after_an_error_without_the_trace(
    migrated: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The log is set up by the role, and the worker runs a job whose listing names its
    error. The line is Procrastinate's, and what takes the trace off it is on
    Procrastinate's logger, whatever handlers the log has."""

    async def run(settings: Settings) -> None:  # noqa: ARG001
        await a_job_that_snags_once(migrated)

    monkeypatch.setattr(worker, "run", run)

    with logging_put_back():
        logging.root.handlers = []  # as in a process of its own: see the test above
        cli.main(["--role", "worker"])

    assert put_back_without_a_trace(capsys.readouterr().err)


def test_the_all_roles_log_says_a_job_is_run_again_after_an_error_without_the_trace(
    migrated: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The log is set up as uvicorn sets it up, from what the role gives it, and the
    worker runs a job whose listing names its error, as the worker inside the API does."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    cli.main(["--role", "all"])

    [(args, kwargs)] = calls
    with logging_put_back():
        uvicorn.Config(*args, **kwargs)  # sets the log up, as `uvicorn.run` does
        asyncio.run(a_job_that_snags_once(migrated))

    assert put_back_without_a_trace(capsys.readouterr().err)


def test_the_worker_does_not_start_without_its_models_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    missing = tmp_path / "models.toml"
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(missing))
    monkeypatch.setattr(worker, "run", lambda _settings: pytest.fail("the worker started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "worker"])

    assert stopped.value.code == 2
    said = capsys.readouterr().err
    assert said.startswith(f"actio: the models file '{missing}' doesn't exist.")
    assert said.count("\n") == 1


def test_a_worker_whose_models_cant_be_built_says_so_in_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The file reads well, and names the variable that holds a provider's key, which
    isn't set: that shows only when the models are built, as the worker starts. Its
    database is nowhere, and it never gets as far as trying it."""
    keyed = tmp_path / "models.toml"
    keyed.write_text(
        MODELS.read_text()
        + '\n[providers.lab]\nkind = "openai-compatible"\nurl = "http://lab.example.com/v1"\n'
        'api_key_env = "ACTIO_TEST_UNSET_LAB_KEY"\n'
    )
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(keyed))
    monkeypatch.delenv("ACTIO_TEST_UNSET_LAB_KEY", raising=False)
    no_longer_than_ten_seconds(monkeypatch)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "worker"])

    assert stopped.value.code == 2
    assert capsys.readouterr().err == (
        "actio: providers.lab: the environment variable ACTIO_TEST_UNSET_LAB_KEY, which"
        " should hold its key, is not set\n"
    )


@pytest.mark.parametrize("role", ["migrate", "worker"])
def test_reload_is_refused_for_a_role_that_serves_no_http(
    role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(worker, "run", lambda _settings: pytest.fail("the worker started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", role, "--reload"])

    assert stopped.value.code == 2
    assert capsys.readouterr().err.splitlines()[-1] == (
        f"actio: error: --reload restarts the API's server; the {role} role has none"
    )


def test_a_worker_that_cant_connect_to_its_database_says_so_in_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The pool waits 30 seconds for its first connection; here, half of one. Nothing
    listens where the settings point."""
    monkeypatch.setattr(
        psycopg_pool.AsyncConnectionPool,
        "open",
        functools.partialmethod(psycopg_pool.AsyncConnectionPool.open, timeout=0.5),
    )

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "worker"])

    assert stopped.value.code == 1
    assert capsys.readouterr().err == (
        "actio: couldn't connect to the database: pool initialization incomplete after 0.5 sec\n"
    )


def no_longer_than_ten_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the worker ten seconds. One that starts where it should have refused to
    would work for ever, and the test with it: so the test fails instead."""
    run = worker.run

    async def within_ten_seconds(settings: Settings) -> None:
        async with asyncio.timeout(10):
            await run(settings)

    monkeypatch.setattr(worker, "run", within_ten_seconds)


@pytest.mark.parametrize("at", [None, "0008"], ids=["never migrated", "an older migration"])
def test_a_worker_on_a_database_that_isnt_migrated_says_so_in_one_line(
    at: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    database_url: str,
) -> None:
    """It connects, and finds that its jobs' tables aren't the ones it was written for:
    the queue's own, the first time, are missing. It takes no job then."""
    if at is not None:
        schema.upgrade(database_url)
        schema.downgrade(database_url, at)
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    no_longer_than_ten_seconds(monkeypatch)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "worker"])

    assert stopped.value.code == 1
    where = "was never migrated" if at is None else f"is at migration {at}"
    assert capsys.readouterr().err == (
        f"actio: the database {where}, and this code needs {schema.head()}:"
        ' run "actio --role migrate" first\n'
    )


def test_a_worker_on_a_database_that_newer_code_migrated_doesnt_say_to_migrate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    """The database is at a migration this code doesn't have, as after going back to an
    older commit. Migrating with this code couldn't help, so it isn't what the line says."""
    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        connection.execute("UPDATE alembic_version SET version_num = '9999'")
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    no_longer_than_ten_seconds(monkeypatch)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "worker"])

    assert stopped.value.code == 1
    assert capsys.readouterr().err == (
        f"actio: the database is at migration 9999, and this code needs {schema.head()}:"
        " the database is ahead of this code\n"
    )


def test_unknown_role_exits_with_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--role", "nope"])

    assert exc_info.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def nothing_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if a server, a worker or a migration is started."""
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))
    monkeypatch.setattr(worker, "run", lambda _settings: pytest.fail("the worker started"))
    monkeypatch.setattr(schema, "upgrade", lambda _url: pytest.fail("it migrated"))


def ended(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int | str | None, str, str]:
    """Run the command line with `args`, which must end it: the status it ends with, and
    what it wrote on stdout and on stderr."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(list(args))
    out, err = capsys.readouterr()
    return stopped.value.code, out, err


PASSWORD = "s3cret-pw"
"""In a setting's value: never in what the command line says of it."""


@pytest.mark.parametrize("role", cli.ROLES)
def test_a_process_without_its_database_setting_does_not_start(
    role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One line, and status 2, as a mistake in a file of `config/` is: not a trace."""
    monkeypatch.delenv("ACTIO_DATABASE_URL")
    nothing_starts(monkeypatch)

    assert ended(capsys, "--role", role) == (2, "", "actio: ACTIO_DATABASE_URL isn't set\n")


@pytest.mark.parametrize(
    ("variable", "given", "said"),
    [
        (
            "ACTIO_DATABASE_URL",
            f"mysql://actio:{PASSWORD}@db.internal:3306/actio",
            "must start with postgresql://",
        ),
        ("ACTIO_PORT", "65536", "Input should be less than or equal to 65535"),
        (
            "ACTIO_VALKEY_URL",
            f"http://:{PASSWORD}@kv.internal:6379/0",
            "must start with valkey:// (or valkeys://, for TLS)",
        ),
    ],
    ids=["a database of another kind", "a port out of range", "valkey of another kind"],
)
def test_a_setting_that_is_wrong_is_named_and_what_it_was_given_is_not_said(
    variable: str,
    given: str,
    said: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(variable, given)
    nothing_starts(monkeypatch)

    status, out, err = ended(capsys, "--role", "api")

    assert (status, out, err) == (2, "", f"actio: {variable} is wrong: {said}\n")
    assert given not in err
    assert PASSWORD not in err


def test_two_settings_that_are_wrong_are_named_in_the_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ACTIO_DATABASE_URL", f"mysql://actio:{PASSWORD}@db.internal/actio")
    monkeypatch.delenv("ACTIO_VALKEY_URL")
    monkeypatch.setenv("ACTIO_PORT", "0")
    nothing_starts(monkeypatch)

    status, out, err = ended(capsys, "--role", "worker")

    assert (status, out) == (2, "")
    assert err == (
        "actio: ACTIO_DATABASE_URL is wrong: must start with postgresql://;"
        " ACTIO_PORT is wrong: Input should be greater than or equal to 1;"
        " ACTIO_VALKEY_URL isn't set\n"
    )
    assert PASSWORD not in err


def test_the_api_does_not_start_without_its_models_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    missing = tmp_path / "models.toml"
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(missing))
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "api"])

    assert stopped.value.code == 2
    said = capsys.readouterr().err
    assert said.startswith(f"actio: the models file '{missing}' doesn't exist.")
    assert "ACTIO_MODELS_FILE" in said
    assert said.count("\n") == 1  # one line to read, not a stack of them


@pytest.mark.parametrize("role", ["api", "all", "worker"])
def test_a_mistake_in_the_models_file_is_said_in_one_line(
    role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    broken = tmp_path / "models.toml"
    broken.write_text(MODELS.read_text().replace('default = "standard"', 'default = "best"'))
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(broken))
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))
    monkeypatch.setattr(worker, "run", lambda _settings: pytest.fail("the worker started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", role])

    assert stopped.value.code == 2
    assert capsys.readouterr().err == (
        f'actio: {broken}: default = "best" is not one of the models\n'
    )


def test_the_api_does_not_start_without_its_plans_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    missing = tmp_path / "plans.toml"
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(missing))
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "api"])

    assert stopped.value.code == 2
    said = capsys.readouterr().err
    assert said.startswith(f"actio: the plans file '{missing}' doesn't exist.")
    assert "ACTIO_PLANS_FILE" in said
    assert said.count("\n") == 1


@pytest.mark.parametrize(
    ("variable", "what"), [("ACTIO_MODELS_FILE", "models"), ("ACTIO_PLANS_FILE", "plans")]
)
def test_the_api_does_not_start_with_a_files_variable_set_and_empty(
    variable: str, what: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Set and empty, the variable names the directory the API runs in, which is no file:
    # the line says which variable to set.
    monkeypatch.setenv(variable, "")
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "api"])

    assert stopped.value.code == 2
    said = capsys.readouterr().err
    assert said.startswith(f"actio: the {what} file '.' is a directory, not a file.")
    assert variable in said
    assert said.count("\n") == 1


@pytest.mark.parametrize("role", ["api", "all"])
def test_a_mistake_in_the_plans_file_is_said_in_one_line(
    role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    broken = tmp_path / "plans.toml"
    broken.write_text(PLANS.read_text().replace('guests = "guest"', 'guests = "visitor"'))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(broken))
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", role])

    assert stopped.value.code == 2
    assert capsys.readouterr().err == (
        f'actio: {broken}: guests = "visitor" is not one of the plans\n'
    )


def test_the_api_does_not_start_while_a_model_on_offer_has_no_price(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The two files are edited apart. Offering a model and forgetting what it costs
    must not make it free, or fail at the first question: it stops the start."""
    unpriced = tmp_path / "plans.toml"
    unpriced.write_text(PLANS.read_text().replace("[prices.standard]", "[prices.standrd]"))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(unpriced))
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it started"))

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--role", "api"])

    assert stopped.value.code == 2
    assert capsys.readouterr().err == (
        f'actio: {unpriced}: prices: the model "standard" is on offer and has no price. '
        "Add [prices.standard]; input = 0 and output = 0 make it free\n"
    )


def test_migrating_needs_no_models_file_and_no_plans_file(
    monkeypatch: pytest.MonkeyPatch, database_url: str, tmp_path: Path
) -> None:
    """The migration job changes the database and exits: it never talks to a model."""
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(tmp_path / "missing.toml"))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(tmp_path / "missing-too.toml"))

    cli.main(["--role", "migrate"])

    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT count(*) FROM alembic_version").fetchone() == (1,)


def test_migrate_role_upgrades_the_database_and_exits(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("it served HTTP"))

    cli.main(["--role", "migrate"])

    assert capsys.readouterr().out == f"The database schema is at migration {schema.head()}.\n"
    with psycopg.connect(database_url) as connection:
        applied = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    assert applied == [(schema.head(),)]


# --- actio plan -----------------------------------------------------------------------

ADA = "ada@example.com"
ON_THE_ACCOUNTS_PLAN = '"free" (Free), the one the plans file names for accounts'
"""How the command says the plan the shipped file names for accounts."""
ON_DEV = '"dev" (Developer), its own'
"""How it says the shipped file's plan for developers, as an account's own."""


def plan_within_ten_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the command ten seconds with its database. One that waited for ever would
    hang the test run: so the test fails instead."""
    run = cli.plan

    async def within_ten_seconds(*args: Any, **kwargs: Any) -> str:
        async with asyncio.timeout(10):
            return await run(*args, **kwargs)

    monkeypatch.setattr(cli, "plan", within_ten_seconds)


@pytest.fixture
def account(migrated: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """A migrated database that the command is pointed at, with one account on it, at
    `ADA`, on no plan of its own, and a guest. No models file is there to read: the
    command reads none."""
    with psycopg.connect(migrated) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (gen_random_uuid(), false, now(), %s, 'a hash')",
            (ADA,),
        )
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (gen_random_uuid(), true, now(), now() + interval '1 day')"
        )
    monkeypatch.setenv("ACTIO_DATABASE_URL", migrated)
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(tmp_path / "missing.toml"))
    plan_within_ten_seconds(monkeypatch)
    return migrated


def adas_row(database_url: str) -> tuple[str | None, str]:
    """The plan the account at `ADA` is on of its own, as its row says, and the
    transaction that last wrote the row."""
    with psycopg.connect(database_url) as connection:
        row = connection.execute(
            "SELECT plan, xmin::text FROM users WHERE email = %s", (ADA,)
        ).fetchone()
    assert row is not None
    return row[0], row[1]


def plan(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int | str | None, str, str]:
    """Run `actio plan` with `args`, as `python -m actio plan` runs it: the status it ends
    with, and what it wrote on stdout and on stderr."""
    status: int | str | None = 0
    try:
        cli.main(["plan", *args])
    except SystemExit as stopped:
        status = stopped.code
    out, err = capsys.readouterr()
    return status, out, err


@pytest.mark.usefixtures("account")
def test_plan_says_which_plan_an_account_is_on_with_no_models_file_to_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert plan(capsys, ADA) == (0, f"{ADA} is on the plan {ON_THE_ACCOUNTS_PLAN}.\n", "")


def test_plan_puts_an_account_on_a_plan_of_its_own_and_says_which_it_was_on(
    account: str, capsys: pytest.CaptureFixture[str]
) -> None:
    put = plan(capsys, ADA, "dev")
    said = plan(capsys, ADA)

    assert put == (
        0,
        f"{ADA} is now on the plan {ON_DEV}. Before, it was on {ON_THE_ACCOUNTS_PLAN}.\n",
        "",
    )
    assert said == (0, f"{ADA} is on the plan {ON_DEV}.\n", "")
    assert adas_row(account)[0] == "dev"


def test_plan_takes_an_accounts_own_plan_away(
    account: str, capsys: pytest.CaptureFixture[str]
) -> None:
    plan(capsys, ADA, "dev")

    taken = plan(capsys, ADA, "--default")

    assert taken == (
        0,
        f"{ADA} is now on the plan {ON_THE_ACCOUNTS_PLAN}. Before, it was on {ON_DEV}.\n",
        "",
    )
    assert adas_row(account)[0] is None


@pytest.mark.parametrize(
    ("first", "again", "where"),
    [([], ["--default"], ON_THE_ACCOUNTS_PLAN), (["dev"], ["dev"], ON_DEV)],
    ids=["on the accounts' plan", "on a plan of its own"],
)
def test_an_account_already_where_it_is_asked_to_be_is_told_so_and_nothing_is_written(
    first: list[str],
    again: list[str],
    where: str,
    account: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    plan(capsys, ADA, *first)
    before = adas_row(account)

    already = plan(capsys, ADA, *again)

    assert already == (0, f"{ADA} is already on the plan {where}: nothing was changed.\n", "")
    assert adas_row(account) == before  # not even the same value written again


def test_plan_finds_an_account_however_its_address_is_typed(
    account: str, capsys: pytest.CaptureFixture[str]
) -> None:
    put = plan(capsys, "  ADA@Example.COM ", "dev")

    assert put == (
        0,
        f"{ADA} is now on the plan {ON_DEV}. Before, it was on {ON_THE_ACCOUNTS_PLAN}.\n",
        "",
    )
    assert adas_row(account)[0] == "dev"


def test_plan_says_an_accounts_own_plan_that_the_file_does_not_have_and_what_it_has_meanwhile(
    account: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file was changed, and the account's row was not."""
    with psycopg.connect(account) as connection:
        connection.execute("UPDATE users SET plan = 'gold' WHERE email = %s", (ADA,))

    assert plan(capsys, ADA) == (
        0,
        f'{ADA} is on the plan "gold", its own, which the plans file doesn\'t have:'
        f" meanwhile it has {ON_THE_ACCOUNTS_PLAN}.\n",
        "",
    )


@pytest.mark.parametrize("asked", [[], ["dev"], ["--default"]], ids=["say", "put", "take away"])
def test_plan_finds_no_account_at_an_address_nobody_has(
    asked: list[str], account: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = adas_row(account)

    nobody = plan(capsys, "nobody@example.com", *asked)

    assert nobody == (1, "", "actio: no account has the address nobody@example.com\n")
    assert adas_row(account) == before


def test_plan_puts_no_account_on_a_plan_the_file_does_not_have(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Said from the file alone: the database is nowhere, and isn't tried."""
    assert plan(capsys, ADA, "gold") == (
        2,
        "",
        f'actio: {PLANS} has no plan "gold": its plans are "guest", "free" and "dev"\n',
    )


def test_plan_says_a_mistake_in_the_plans_file_in_one_line(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    broken = tmp_path / "plans.toml"
    broken.write_text(PLANS.read_text().replace('guests = "guest"', 'guests = "visitor"'))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(broken))

    assert plan(capsys, ADA) == (
        2,
        "",
        f'actio: {broken}: guests = "visitor" is not one of the plans\n',
    )


def test_plan_says_in_one_line_that_it_cant_connect_to_its_database(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing listens where the settings point. The rest of the line is the driver's,
    which says it in its own words on each system."""
    plan_within_ten_seconds(monkeypatch)

    status, out, err = plan(capsys, ADA)

    assert (status, out) == (1, "")
    assert err.startswith(
        "actio: couldn't connect to the database: connection failed:"
        ' connection to server at "127.0.0.1", port 1 failed: '
    )
    assert err.count("\n") == 1


@pytest.mark.parametrize("at", [None, "0014"], ids=["never migrated", "an older migration"])
def test_plan_on_a_database_that_isnt_migrated_says_so_in_one_line(
    at: str | None,
    database_url: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At 0014 the account's row has no plan to be read: the line says what to do, and
    not that a column is missing."""
    if at is not None:
        schema.upgrade(database_url)
        schema.downgrade(database_url, at)
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    plan_within_ten_seconds(monkeypatch)

    where = "was never migrated" if at is None else f"is at migration {at}"
    assert plan(capsys, ADA) == (
        1,
        "",
        f"actio: the database {where}, and this code needs {schema.head()}:"
        ' run "actio --role migrate" first\n',
    )


def test_plan_on_a_database_that_newer_code_migrated_doesnt_say_to_migrate(
    database_url: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """As for the worker: migrating with this code couldn't help, so it isn't what the
    line says."""
    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        connection.execute("UPDATE alembic_version SET version_num = '9999'")
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    plan_within_ten_seconds(monkeypatch)

    assert plan(capsys, ADA) == (
        1,
        "",
        f"actio: the database is at migration 9999, and this code needs {schema.head()}:"
        " the database is ahead of this code\n",
    )


@pytest.mark.parametrize(
    "valkey",
    [None, "http://kv.internal:6379/0", ""],
    ids=["unset", "no valkey address", "set and empty"],
)
def test_plan_reads_no_setting_of_valkeys_which_it_never_asks(
    valkey: str | None,
    account: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nor any other it doesn't use: a port out of range changes nothing either."""
    if valkey is None:
        monkeypatch.delenv("ACTIO_VALKEY_URL")
    else:
        monkeypatch.setenv("ACTIO_VALKEY_URL", valkey)
    monkeypatch.setenv("ACTIO_PORT", "0")

    put = plan(capsys, ADA, "dev")

    assert put == (
        0,
        f"{ADA} is now on the plan {ON_DEV}. Before, it was on {ON_THE_ACCOUNTS_PLAN}.\n",
        "",
    )
    assert adas_row(account)[0] == "dev"


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (None, "actio: ACTIO_DATABASE_URL isn't set\n"),
        (
            f"mysql://actio:{PASSWORD}@db.internal:3306/actio",
            "actio: ACTIO_DATABASE_URL is wrong: must start with postgresql://\n",
        ),
    ],
    ids=["unset", "of another kind"],
)
def test_plan_without_its_database_setting_says_so_in_one_line_and_not_what_it_was_given(
    given: str | None,
    said: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Before the plans file is read, and with nothing asked of a database."""
    if given is None:
        monkeypatch.delenv("ACTIO_DATABASE_URL")
    else:
        monkeypatch.setenv("ACTIO_DATABASE_URL", given)
    monkeypatch.setenv("ACTIO_PLANS_FILE", "/nowhere/plans.toml")
    monkeypatch.setattr(cli, "plan", lambda *_args, **_kwargs: pytest.fail("it connected"))

    assert plan(capsys, ADA, "dev") == (2, "", said)


def test_plan_takes_a_plan_or_the_default_and_not_both(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert plan(capsys, ADA, "dev", "--default") == (
        2,
        "",
        "usage: actio plan EMAIL [NAME | --default]\n"
        "actio: error: argument --default: not allowed with argument NAME\n",
    )


@pytest.mark.usefixtures("account")
def test_plan_runs_as_its_own_process_says_one_line_and_leaves_nothing_open() -> None:
    """As `make plan` runs it. Python is told to say what a process left open, such as a
    connection of its pool, and nothing else is written.

    Not Python's whole development mode, which also says each step of the event loop
    that took 100 ms or longer: reading the migrations takes the command about that
    long, once, and nobody waits behind it."""
    ran = subprocess.run(  # noqa: S603 - this interpreter, running the command under test
        [sys.executable, "-W", "always::ResourceWarning", "-m", "actio", "plan", ADA, "dev"],
        env=os.environ,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout == (
        f"{ADA} is now on the plan {ON_DEV}. Before, it was on {ON_THE_ACCOUNTS_PLAN}.\n"
    )


# --- actio knowledge ------------------------------------------------------------------

MODELS_THAT_EMBED = """\
default = "standard"

[providers.local]
kind = "ollama"

[models.standard]
title = "Standard"
provider = "local"
model = "a-chat-model"
context_window = 8192
max_output_tokens = 1024

[embeddings]
provider = "local"
model = "a-model-that-embeds"
"""
"""A models file of the tests' own, which names a model that embeds texts."""

RETURNS = b"# Returns\n\nA Velora bicycle may be returned within 30 days.\n"
SHIPPING = b"# Shipping\n\nVelora ships within two working days.\n"

LOADED_AFTER = (
    "The worker reads and embeds them: actio knowledge says when each is ready, and until"
    " then the channels' chats are answered from those that are.\n"
)
"""What the command says after it loaded a folder, how many it kept and replaced."""


def knowledge_within_ten_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the command ten seconds with its database, as `plan_within_ten_seconds`."""
    run = cli.knowledge

    async def within_ten_seconds(*args: Any, **kwargs: Any) -> str:
        async with asyncio.timeout(10):
            return await run(*args, **kwargs)

    monkeypatch.setattr(cli, "knowledge", within_ten_seconds)


@pytest.fixture
def installation(migrated: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """A migrated database that the command is pointed at, with a models file of the
    test's own that names a model that embeds, and nothing of the real `config/`."""
    models = tmp_path / "models.toml"
    models.write_text(MODELS_THAT_EMBED)
    monkeypatch.setenv("ACTIO_DATABASE_URL", migrated)
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(models))
    monkeypatch.setenv("ACTIO_PLANS_FILE", str(tmp_path / "missing.toml"))
    knowledge_within_ten_seconds(monkeypatch)
    return migrated


def a_folder(root: Path, files: dict[str, bytes]) -> Path:
    """A folder under `root` that holds `files`, each by its path under it."""
    folder = root / "kb"
    folder.mkdir(parents=True)
    for path, content in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(content)
    return folder


def knowledge(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int | str | None, str, str]:
    """Run `actio knowledge` with `args`, as `python -m actio knowledge` runs it: the
    status it ends with, and what it wrote on stdout and on stderr."""
    status: int | str | None = 0
    try:
        cli.main(["knowledge", *args])
    except SystemExit as stopped:
        status = stopped.code
    out, err = capsys.readouterr()
    return status, out, err


def held(database_url: str) -> list[tuple[str, str, str, str]]:
    """The knowledge base's documents, in the order they were kept, by the jobs deferred
    for them: each one's name, kind and state, and the transaction that last wrote its
    row."""
    with psycopg.connect(database_url) as connection:
        rows = connection.execute(
            "SELECT d.name, d.kind, d.state, d.xmin::text FROM documents d"
            " JOIN procrastinate_jobs j ON j.args->>'document_id' = d.id::text"
            " WHERE d.user_id IS NULL ORDER BY j.id"
        ).fetchall()
    return [tuple(row) for row in rows]


def files_of(database_url: str) -> list[bytes]:
    """The bytes of the knowledge base's documents, in the order they were kept."""
    with psycopg.connect(database_url) as connection:
        rows = connection.execute(
            "SELECT c.content FROM document_contents c JOIN documents d ON d.id = c.document_id"
            " JOIN procrastinate_jobs j ON j.args->>'document_id' = d.id::text"
            " WHERE d.user_id IS NULL ORDER BY j.id"
        ).fetchall()
    return [bytes(row[0]) for row in rows]


def test_knowledge_keeps_a_folders_files_by_their_names_in_the_order_of_their_paths(
    installation: str, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """At any depth, by their paths segment by segment, so that a folder's files stand
    together: `en/` before `en-gb/`, where the paths' text would put `en-gb/` first. Each
    by its file's name alone, `waiting`, its bytes as they are. Passed over: a file whose
    name begins with a dot, a folder whose name does with all it holds, a link to a file
    and a link to a folder, which would make the same files twice."""
    folder = a_folder(
        tmp_path,
        {
            "top.md": b"# Velora\n\nA top page.\n",
            "en/returns.md": RETURNS,
            "en/shipping.md": SHIPPING,
            "en-gb/colour.md": b"# Colour\n\nVelora frames come in five colours.\n",
            "tr/returns.md": "# İade\n\nVelora bisikleti 30 gün içinde iade edilebilir.\n".encode(),
            ".hidden.md": b"# Hidden\n",
            "en/.draft.md": b"# Draft\n",
            ".git/notes.md": b"# Not a page\n",
        },
    )
    (folder / "linked.md").symlink_to(folder / "top.md")
    (folder / "linked").symlink_to(folder / "en", target_is_directory=True)

    said = knowledge(capsys, str(folder))

    assert said == (
        0,
        "The knowledge base holds 5 documents now, in the place of none.\n" + LOADED_AFTER,
        "",
    )
    assert [row[:3] for row in held(installation)] == [
        ("returns.md", "text", "waiting"),
        ("shipping.md", "text", "waiting"),
        ("colour.md", "text", "waiting"),
        ("top.md", "text", "waiting"),
        ("returns.md", "text", "waiting"),
    ]
    assert files_of(installation)[:2] == [RETURNS, SHIPPING]


def test_knowledge_replaces_what_it_held_and_says_how_many(
    installation: str, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    first = a_folder(tmp_path / "first", {"returns.md": RETURNS, "shipping.md": SHIPPING})
    knowledge(capsys, str(first))
    second = a_folder(tmp_path / "second", {"warranty.md": b"# Warranty\n\nFive years.\n"})

    said = knowledge(capsys, str(second))

    assert said == (
        0,
        "The knowledge base holds 1 document now, in the place of the 2 documents it held.\n"
        + LOADED_AFTER,
        "",
    )
    assert [row[0] for row in held(installation)] == ["warranty.md"]


SPACES = "   "
"""A file's name that `documents.cleaned` makes nothing of: it begins with no dot."""

NOTHING_TO_READ = (
    "{folder} holds no file to read: none whose name, or a folder's above it, doesn't begin"
    " with a dot"
)


@pytest.mark.parametrize(
    ("files", "said"),
    [
        ({}, NOTHING_TO_READ),
        ({".hidden.md": RETURNS, ".git/notes.md": RETURNS}, NOTHING_TO_READ),
        ({"en/returns.md": RETURNS, "en/empty.md": b""}, "en/empty.md is empty"),
        (
            {"en/returns.md": RETURNS, "en/returns.txt": "Velora".encode("utf-16")},
            "en/returns.txt is of no kind Actio reads: a PDF, a Word file (.docx), or text"
            " in UTF-8",
        ),
        (
            {"returns.md": RETURNS, f"en/{SPACES}": RETURNS},
            f"en/{SPACES}: its name is blank, or longer than 255 characters, once it is made"
            " one line",
        ),
        (
            {f"page-{number:03}.md": RETURNS for number in range(101)},
            "{folder} holds 101 files, and the knowledge base takes 100 at the most",
        ),
    ],
    ids=[
        "an empty folder",
        "nothing but what begins with a dot",
        "an empty file",
        "a file of no kind",
        "a name that is nothing once made one line",
        "101 files",
    ],
)
def test_knowledge_refuses_a_folder_it_cant_load_in_one_line_and_changes_nothing(
    files: dict[str, bytes],
    said: str,
    installation: str,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """The line names the folder, or the file by its path under it, and says why; the
    knowledge base is as it was, its rows not even written again."""
    knowledge(capsys, str(a_folder(tmp_path / "before", {"returns.md": RETURNS})))
    before = held(installation)
    folder = a_folder(tmp_path, files)

    refused = knowledge(capsys, str(folder))

    assert refused == (2, "", f"actio: {said.format(folder=folder)}\n")
    assert held(installation) == before


def test_knowledge_refuses_files_that_are_together_too_many_bytes_and_changes_nothing(
    installation: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Counted as the files are read, in their order: the line names the first file past
    the bound. Files that are together exactly the bound are kept."""
    knowledge(capsys, str(a_folder(tmp_path / "before", {"returns.md": RETURNS})))
    before = held(installation)
    monkeypatch.setattr(base, "BYTES_AT_MOST", 2 * len(RETURNS))
    over = a_folder(tmp_path / "over", {"a.md": RETURNS, "b.md": RETURNS, "c.md": b"x"})
    exactly = a_folder(tmp_path / "exactly", {"a.md": RETURNS, "b.md": RETURNS})

    refused = knowledge(capsys, str(over))

    assert refused == (
        2,
        "",
        f"actio: {over} holds more than {2 * len(RETURNS):,} bytes of files, which the"
        " knowledge base takes at the most: c.md is the first past them\n",
    )
    assert held(installation) == before

    status, _, wrong = knowledge(capsys, str(exactly))
    assert (status, wrong) == (0, "")
    assert len(held(installation)) == 2


@pytest.mark.parametrize("given", ["a file", "nothing"])
def test_knowledge_refuses_what_is_no_folder(
    given: str, installation: str, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    path = tmp_path / "returns.md"
    if given == "a file":
        path.write_bytes(RETURNS)

    assert knowledge(capsys, str(path)) == (2, "", f"actio: {path} is not a folder\n")
    assert held(installation) == []


def test_knowledge_refuses_a_file_too_long_by_its_size_and_never_reads_it(
    installation: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A byte longer than a document may be, made sparse: its size says so before any of
    it is read, and it is never opened. The file before it in the folder's order is
    read."""
    folder = a_folder(tmp_path, {"a.md": RETURNS})
    with (folder / "b.pdf").open("wb") as large:
        large.truncate(documents.MAX_BYTES + 1)
    opened: list[str] = []
    really_open = os.open

    def noting(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(os.fsdecode(path))
        return really_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", noting)

    refused = knowledge(capsys, str(folder))

    assert refused == (
        2,
        "",
        "actio: b.pdf is 10,000,001 bytes, and a document is 10,000,000 bytes at the most\n",
    )
    assert str(folder / "a.md") in opened
    assert str(folder / "b.pdf") not in opened
    assert held(installation) == []


def test_knowledge_refuses_a_load_no_model_would_embed(
    installation: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A models file without `[embeddings]`: nothing loaded would ever be `ready`."""
    models = tmp_path / "no-embeddings.toml"
    models.write_text(MODELS_THAT_EMBED.split("[embeddings]")[0])
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(models))
    folder = a_folder(tmp_path, {"returns.md": RETURNS})

    assert knowledge(capsys, str(folder)) == (
        2,
        "",
        f"actio: {models} names no model that embeds texts ([embeddings]): no document of"
        " the knowledge base would ever be ready\n",
    )
    assert held(installation) == []


def test_knowledge_says_a_mistake_in_the_models_file_in_one_line(
    installation: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    models = tmp_path / "broken.toml"
    models.write_text(MODELS_THAT_EMBED.replace('default = "standard"', 'default = "nope"'))
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(models))

    status, out, err = knowledge(capsys, str(a_folder(tmp_path, {"returns.md": RETURNS})))

    assert (status, out) == (2, "")
    assert err.startswith(f"actio: {models}: ")
    assert err.count("\n") == 1
    assert held(installation) == []


def test_knowledge_takes_a_folder_or_none_and_not_both(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert knowledge(capsys, str(tmp_path), "--none") == (
        2,
        "",
        "usage: actio knowledge [FOLDER | --none]\n"
        "actio: error: argument --none: not allowed with argument FOLDER\n",
    )


def of_no_account(database_url: str, name: str, state: str, passages: int) -> None:
    """A document of the knowledge base, `state`, with `passages` passages, written by
    hand as its reading leaves one: `failed` for `error`."""
    with psycopg.connect(database_url) as connection:
        [(document_id,)] = connection.execute(
            "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at, state,"
            " failed_for) VALUES (gen_random_uuid(), NULL, %s, 'text', 5, now(), %s,"
            " CASE WHEN %s = 'failed' THEN 'error' END) RETURNING id",
            (name, state, state),
        ).fetchall()
        for position in range(passages):
            connection.execute(
                "INSERT INTO passages (document_id, position, text) VALUES (%s, %s, 'Velora')",
                (document_id, position),
            )


def written(database_url: str) -> list[tuple[str, str]]:
    """Each document's id and the transaction that last wrote its row, with how many jobs
    the queue has."""
    with psycopg.connect(database_url) as connection:
        rows = connection.execute(
            "SELECT id::text, xmin::text FROM documents ORDER BY id"
        ).fetchall()
        [(jobs_queued,)] = connection.execute("SELECT count(*) FROM procrastinate_jobs").fetchall()
    return [tuple(row) for row in rows] + [("jobs", str(jobs_queued))]


def test_knowledge_says_what_it_holds_with_states_and_passages_and_writes_nothing(
    installation: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A line a document, by name, its state, the reason of a failed one and its
    passages; and, past the passages a conversation's documents may have, made few here,
    a line that says a search compares every one. No models file is read: it is gone."""
    monkeypatch.setenv("ACTIO_MODELS_FILE", "/nowhere/models.toml")
    of_no_account(installation, "shipping.md", "waiting", 0)
    of_no_account(installation, "returns.md", "ready", 2)
    of_no_account(installation, "broken.pdf", "failed", 0)
    of_no_account(installation, "warranty.md", "ready", 1)
    before = written(installation)

    listed = knowledge(
        capsys,
    )
    monkeypatch.setattr(search, "PASSAGES_AT_MOST", 2)
    past_the_bound = knowledge(capsys)

    said = (
        "The knowledge base holds 4 documents, with 3 passages in all:\n"
        "- failed (error), 0 passages: broken.pdf\n"
        "- ready, 2 passages: returns.md\n"
        "- waiting, 0 passages: shipping.md\n"
        "- ready, 1 passage: warranty.md\n"
    )
    assert listed == (0, said, "")
    assert past_the_bound == (
        0,
        said + "A channel's question is searched among every one of its 3 passages, compared"
        " one by one, about 10 ms a thousand: more than the 2 a conversation's own documents"
        " may have.\n",
        "",
    )
    assert written(installation) == before


@pytest.mark.usefixtures("installation")
def test_knowledge_says_so_when_it_holds_none(capsys: pytest.CaptureFixture[str]) -> None:
    assert knowledge(capsys) == (
        0,
        "The knowledge base holds no documents: actio knowledge FOLDER loads the files of a"
        " folder into it.\n",
        "",
    )


def test_knowledge_none_empties_it_and_says_how_many_went(
    installation: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no models file to read; and an account's document stays."""
    monkeypatch.setenv("ACTIO_MODELS_FILE", "/nowhere/models.toml")
    of_no_account(installation, "returns.md", "ready", 2)
    of_no_account(installation, "shipping.md", "waiting", 0)
    with psycopg.connect(installation) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES ('01900000-0000-7000-8000-000000000001', false, now(), %s, 'a hash')",
            (ADA,),
        )
        connection.execute(
            "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at, state)"
            " VALUES (gen_random_uuid(), '01900000-0000-7000-8000-000000000001', 'ada.md',"
            " 'text', 5, now(), 'waiting')"
        )

    emptied = knowledge(capsys, "--none")
    again = knowledge(capsys, "--none")

    assert emptied == (0, "The knowledge base is empty now: 2 documents deleted.\n", "")
    assert again == (0, "The knowledge base held no documents: nothing was deleted.\n", "")
    with psycopg.connect(installation) as connection:
        assert connection.execute("SELECT name FROM documents").fetchall() == [("ada.md",)]
        assert connection.execute("SELECT count(*) FROM passages").fetchone() == (0,)


@pytest.mark.parametrize("asked", [[], ["--none"], ["FOLDER"]], ids=["say", "empty", "load"])
def test_knowledge_says_in_one_line_that_it_cant_connect_to_its_database(
    asked: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Nothing listens where the settings point: status 1, as for `actio plan`."""
    models = tmp_path / "models.toml"
    models.write_text(MODELS_THAT_EMBED)
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(models))
    knowledge_within_ten_seconds(monkeypatch)
    folder = a_folder(tmp_path, {"returns.md": RETURNS})
    args = [str(folder) if each == "FOLDER" else each for each in asked]

    status, out, err = knowledge(capsys, *args)

    assert (status, out) == (1, "")
    assert err.startswith(
        "actio: couldn't connect to the database: connection failed:"
        ' connection to server at "127.0.0.1", port 1 failed: '
    )
    assert err.count("\n") == 1


@pytest.mark.parametrize("at", [None, "0026"], ids=["never migrated", "an older migration"])
def test_knowledge_on_a_database_that_isnt_migrated_says_so_in_one_line(
    at: str | None,
    database_url: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """At 0026 a document must have an account: the line says what to do, and nothing is
    kept."""
    if at is not None:
        schema.upgrade(database_url)
        schema.downgrade(database_url, at)
    models = tmp_path / "models.toml"
    models.write_text(MODELS_THAT_EMBED)
    monkeypatch.setenv("ACTIO_DATABASE_URL", database_url)
    monkeypatch.setenv("ACTIO_MODELS_FILE", str(models))
    knowledge_within_ten_seconds(monkeypatch)

    where = "was never migrated" if at is None else f"is at migration {at}"
    assert knowledge(capsys, str(a_folder(tmp_path, {"returns.md": RETURNS}))) == (
        1,
        "",
        f"actio: the database {where}, and this code needs {schema.head()}:"
        ' run "actio --role migrate" first\n',
    )


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (None, "actio: ACTIO_DATABASE_URL isn't set\n"),
        (
            f"mysql://actio:{PASSWORD}@db.internal:3306/actio",
            "actio: ACTIO_DATABASE_URL is wrong: must start with postgresql://\n",
        ),
    ],
    ids=["unset", "of another kind"],
)
def test_knowledge_without_its_database_setting_says_so_and_not_what_it_was_given(
    given: str | None,
    said: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Before anything is read, and with nothing asked of a database; and no setting of
    Valkey's, which it never asks, is read."""
    if given is None:
        monkeypatch.delenv("ACTIO_DATABASE_URL")
    else:
        monkeypatch.setenv("ACTIO_DATABASE_URL", given)
    monkeypatch.delenv("ACTIO_VALKEY_URL")
    monkeypatch.setattr(cli, "knowledge", lambda *_args, **_kwargs: pytest.fail("it connected"))

    assert knowledge(capsys) == (2, "", said)


@pytest.mark.usefixtures("installation")
def test_knowledge_runs_as_its_own_process_and_leaves_nothing_open(tmp_path: Path) -> None:
    """As `make knowledge dir=…` runs it, without Valkey's settings, with Python told to
    say what a process left open; then `make knowledge` lists what it kept."""
    folder = a_folder(tmp_path, {"returns.md": RETURNS})
    environment = {key: value for key, value in os.environ.items() if key != "ACTIO_VALKEY_URL"}

    def ran(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - this interpreter, running the command under test
            [sys.executable, "-W", "always::ResourceWarning", "-m", "actio", "knowledge", *args],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    loaded = ran(str(folder))
    listed = ran()

    assert (loaded.returncode, loaded.stderr) == (0, "")
    assert loaded.stdout == (
        "The knowledge base holds 1 document now, in the place of none.\n" + LOADED_AFTER
    )
    assert (listed.returncode, listed.stderr) == (0, "")
    assert listed.stdout == (
        "The knowledge base holds 1 document, with 0 passages in all:\n"
        "- waiting, 0 passages: returns.md\n"
    )
