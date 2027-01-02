"""Migrations, run against a real Postgres: each test gets its own empty database, and
runs them itself. Last, the databases the other tests are given."""

import asyncio
import gc
import importlib.resources
import json
import os
import socket
import struct
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from apps.api.tests.conftest import HELD_UP_AFTER_S, _database
from apps.api.tests.test_embedding_job import StandInEmbedder, as_kept, the_embedding_job
from apps.api.tests.test_reading_job import the_reading_job
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.core import jobs, schema
from actio.core.database import create_engine, create_session_factory
from actio.core.resources import open_resources
from actio.core.settings import Settings
from actio.identity import keys
from actio.knowledge import documents, embedding
from actio.knowledge.embedding import as_embedded
from actio_fakellm.app import vector_of

VALKEY = "valkey://127.0.0.1:1/0"  # required by the settings; a migrator never connects to it


def revisions_in(database_url: str) -> list[str]:
    """What the database itself records, read without Alembic or SQLAlchemy."""
    with psycopg.connect(database_url) as connection:
        if connection.execute("SELECT to_regclass('alembic_version')").fetchone() == (None,):
            return []
        return [row[0] for row in connection.execute("SELECT version_num FROM alembic_version")]


def test_the_code_knows_its_own_migrations_and_no_others() -> None:
    """A database at a migration this code doesn't have was migrated by newer code."""
    assert schema.knows(schema.head())
    assert schema.knows("0001")
    assert not schema.knows("9999")


def test_upgrade_brings_an_empty_database_to_the_head(database_url: str) -> None:
    assert revisions_in(database_url) == []

    assert schema.upgrade(database_url) == schema.head()

    assert revisions_in(database_url) == [schema.head()]


def test_upgrading_again_changes_nothing(database_url: str) -> None:
    schema.upgrade(database_url)
    schema.upgrade(database_url)

    assert revisions_in(database_url) == [schema.head()]


def test_migrators_started_together_take_turns(database_url: str) -> None:
    """Several replicas deploying at once: all succeed, and each migration runs once.

    They are separate processes, as in a real deployment. Without the lock in
    `migrations/env.py`, they race to create Alembic's version table and some fail.
    """
    environment = os.environ | {"ACTIO_DATABASE_URL": database_url, "ACTIO_VALKEY_URL": VALKEY}
    migrators = [
        subprocess.Popen(
            [sys.executable, "-m", "actio", "--role", "migrate"],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(6)
    ]
    outputs = [migrator.communicate(timeout=60) for migrator in migrators]

    assert [migrator.returncode for migrator in migrators] == [0] * 6, [e for _, e in outputs]
    assert revisions_in(database_url) == [schema.head()]


def test_every_migration_can_be_undone(database_url: str) -> None:
    schema.upgrade(database_url)
    schema.downgrade(database_url, "base")

    assert revisions_in(database_url) == []


def test_going_back_before_accounts_keeps_the_guests(database_url: str) -> None:
    """Migration 0003 added what an account needs. Undoing it can't keep accounts, and
    says so; guests, which need none of it, survive, and going forward again works."""
    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (gen_random_uuid(), true, now(), now())"
        )
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (gen_random_uuid(), false, now(), 'deniz@example.com', 'a hash')"
        )

    schema.downgrade(database_url, "0002")

    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT is_guest FROM users").fetchall() == [(True,)]
    assert schema.upgrade(database_url) == schema.head()


def test_the_conversations_there_were_are_taken_as_named_by_a_person(database_url: str) -> None:
    """Migration 0012 says who named a conversation. Nothing had recorded whether one
    was renamed, so the conversations that were there are taken as named by a person,
    and never asked for a title: no model writes over a title someone may have chosen.
    The default that filled them in is gone again, and no one else can name one. Undone
    and done again, it says the same."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0011")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES ('01900000-0000-7000-8000-000000000001', true, now(), now())"
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, created_at, last_active_at)"
            " VALUES ('01900000-0000-7000-8000-000000000002',"
            " '01900000-0000-7000-8000-000000000001', 'Bike repair', now(), now())"
        )

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        named = connection.execute("SELECT title, title_by, title_asked_at FROM conversations")
        assert named.fetchall() == [("Bike repair", "person", None)]
        default = connection.execute(
            "SELECT column_default FROM information_schema.columns"
            " WHERE table_name = 'conversations' AND column_name = 'title_by'"
        )
        assert default.fetchall() == [(None,)]
        with pytest.raises(psycopg.errors.CheckViolation, match="title_by_is_known"):
            connection.execute("UPDATE conversations SET title_by = 'robot'")
        connection.rollback()
    schema.downgrade(database_url, "0011")
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        named = connection.execute("SELECT title, title_by FROM conversations")
        assert named.fetchall() == [("Bike repair", "person")]


def test_going_back_before_a_plan_of_its_own_keeps_the_account_without_it(
    database_url: str,
) -> None:
    """Migration 0015 gave an account a plan of its own. Undoing it keeps the account,
    which then has the accounts' plan, as every account had before. Going forward again
    gives it none of its own, and the database refuses one for a guest again."""
    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash, plan)"
            " VALUES (gen_random_uuid(), false, now(), 'deniz@example.com', 'a hash', 'dev')"
        )

    schema.downgrade(database_url, "0014")

    with psycopg.connect(database_url) as connection:
        columns = connection.execute(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'users' AND column_name = 'plan'"
        )
        assert columns.fetchall() == []
        assert connection.execute("SELECT email FROM users").fetchall() == [("deniz@example.com",)]
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        kept = connection.execute("SELECT email, plan FROM users")
        assert kept.fetchall() == [("deniz@example.com", None)]
        with pytest.raises(psycopg.errors.CheckViolation, match="only_an_account_has_a_plan"):
            connection.execute(
                "INSERT INTO users (id, is_guest, created_at, expires_at, plan)"
                " VALUES (gen_random_uuid(), true, now(), now(), 'dev')"
            )
        connection.rollback()


SPENT_AND_ASKED_WITH = (
    "SELECT table_name, column_name FROM information_schema.columns"
    " WHERE (table_name = 'api_keys' AND column_name IN ('spent_credits', 'spent_requests'))"
    " OR (table_name = 'usage_ledger' AND column_name = 'key_id')"
)
"""The three columns of migration 0017, as the database lists them."""


def test_the_keys_there_were_have_spent_nothing_and_the_rows_there_were_name_no_key(
    database_url: str,
) -> None:
    """Migration 0017 gave a key what it has spent, and the ledger's row the key that
    asked. A key that was there has spent nothing, and a row that was there names no key,
    which nothing can fill in: the ledger still refuses to change or delete a row. Going
    back drops the three columns, and keeps the key and the row; going forward again
    gives them back."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0016")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES ('01900000-0000-7000-8000-000000000001', false, now(),"
            " 'deniz@example.com', 'a hash')"
        )
        connection.execute(
            "INSERT INTO api_keys (id, user_id, name, prefix, key_hash, created_at)"
            " VALUES ('01900000-0000-7000-8000-000000000002',"
            " '01900000-0000-7000-8000-000000000001', 'Script', 'act_abcdefgh',"
            " decode(repeat('ab', 32), 'hex'), now())"
        )
        connection.execute(
            "INSERT INTO usage_ledger (reservation_id, user_id, model, credits, input_tokens,"
            " cached_input_tokens, output_tokens, estimated, windows, occurred_at)"
            " VALUES ('01900000-0000-7000-8000-000000000003',"
            " '01900000-0000-7000-8000-000000000001', 'standard', 17, 12, 0, 5, false, '{}',"
            " now())"
        )

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        spent = connection.execute("SELECT name, spent_credits, spent_requests FROM api_keys")
        assert spent.fetchall() == [("Script", 0, 0)]
        asked_with = connection.execute("SELECT credits, key_id FROM usage_ledger")
        assert asked_with.fetchall() == [(17, None)]
        for refused in (
            "UPDATE usage_ledger SET key_id = '01900000-0000-7000-8000-000000000002'",
            "DELETE FROM usage_ledger",
        ):
            with pytest.raises(psycopg.errors.RestrictViolation, match="only takes new rows"):
                connection.execute(refused)
            connection.rollback()
        assert len(connection.execute(SPENT_AND_ASKED_WITH).fetchall()) == 3
    schema.downgrade(database_url, "0016")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(SPENT_AND_ASKED_WITH).fetchall() == []
        assert connection.execute("SELECT name FROM api_keys").fetchall() == [("Script",)]
        assert connection.execute("SELECT credits FROM usage_ledger").fetchall() == [(17,)]
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        spent = connection.execute("SELECT spent_credits, spent_requests FROM api_keys")
        assert spent.fetchall() == [(0, 0)]
        assert connection.execute("SELECT key_id FROM usage_ledger").fetchall() == [(None,)]


KEY_ROWS = "SELECT name, key_hash IS NOT NULL, revoked_at IS NOT NULL FROM api_keys ORDER BY name"
"""Each key's row: its name, whether it has its hash, and whether it is revoked."""

DENIZ_ID = uuid.UUID("01900000-0000-7000-8000-000000000001")
REVOKED_ID = uuid.UUID("01900000-0000-7000-8000-000000000003")


async def revoked_as_the_code_revokes(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as db:
            revoked = await keys.revoke(
                db,
                key_id=REVOKED_ID,
                user_id=DENIZ_ID,
                now=datetime(2026, 11, 29, 12, tzinfo=UTC),
            )
            await db.commit()
    finally:
        await engine.dispose()
    assert revoked


def test_a_revoked_keys_row_is_kept_and_going_back_deletes_it(database_url: str) -> None:
    """Migration 0018 keeps a revoked key's row, dated and without its hash. The keys
    that were there keep their hashes, and none is revoked. Of two, one is then revoked
    as the code revokes one: going back deletes its row, as revoking did before, and keeps
    the other, whose hash is required again. Going forward again holds the hash and the
    revoking together again."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0017")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'deniz@example.com', 'a hash')",
            (DENIZ_ID,),
        )
        for key_id, name, drawn in (
            ("01900000-0000-7000-8000-000000000002", "Kept", "ab"),
            (str(REVOKED_ID), "Revoked", "cd"),
        ):
            connection.execute(
                "INSERT INTO api_keys (id, user_id, name, prefix, key_hash, created_at)"
                " VALUES (%s, %s, %s, 'act_abcdefgh', decode(repeat(%s, 32), 'hex'), now())",
                (key_id, DENIZ_ID, name, drawn),
            )

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        assert connection.execute(KEY_ROWS).fetchall() == [
            ("Kept", True, False),
            ("Revoked", True, False),
        ]
    asyncio.run(revoked_as_the_code_revokes(database_url))
    with psycopg.connect(database_url) as connection:
        assert connection.execute(KEY_ROWS).fetchall() == [
            ("Kept", True, False),
            ("Revoked", False, True),
        ]
    schema.downgrade(database_url, "0017")
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT name FROM api_keys").fetchall() == [("Kept",)]
        columns = connection.execute(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'api_keys' AND column_name = 'revoked_at'"
        )
        assert columns.fetchall() == []
        with pytest.raises(psycopg.errors.NotNullViolation, match="key_hash"):
            connection.execute("UPDATE api_keys SET key_hash = NULL")
        connection.rollback()
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(KEY_ROWS).fetchall() == [("Kept", True, False)]
        with pytest.raises(psycopg.errors.CheckViolation, match="hash_until_revoked"):
            connection.execute("UPDATE api_keys SET key_hash = NULL")
        connection.rollback()


KEPT_BEFORE = {
    uuid.UUID("01900000-0000-7000-8000-000000000012"): (
        "chain.md",
        "2026-12-09T10:00:00Z",
        b"# Chain\n\nOil it monthly.",
    ),
    uuid.UUID("01900000-0000-7000-8000-000000000011"): (
        "saddle.txt",
        "2026-12-09T09:00:00Z",
        b"Velora Cycles: the saddle clamp takes 5 Nm.",
    ),
}
"""Two documents kept before anything read them, by their ids: each one's name, when it
was uploaded, and its bytes. The one with the larger id is the older."""

QUEUED = (
    "SELECT queue_name, task_name, priority, lock, queueing_lock, scheduled_at, status::text,"
    " attempts, args FROM procrastinate_jobs ORDER BY id"
)
"""Every job in the queue, oldest first: what was written of it, and its arguments last."""

STATE_AND_PASSAGES = (
    "SELECT to_regclass('passages') IS NOT NULL, count(*) FROM information_schema.columns"
    " WHERE table_name = 'documents' AND column_name IN ('state', 'failed_for', 'tries')"
)
"""Whether the passages' table is there, and how many of the documents' three columns."""


async def worked_through(settings: Settings) -> None:
    """Run a worker of the test over the jobs that read documents and embed their
    passages, as the worker lists them, the second with a stand-in for the model, until
    nothing is left."""
    async with open_resources(settings) as resources, asyncio.timeout(30):
        await jobs.work(
            [the_reading_job(resources), the_embedding_job(resources, StandInEmbedder())],
            database_url=settings.database_url.get_secret_value(),
            grace=1,
            until_idle=True,
            on_signals=False,
        )


async def read_by_a_worker(settings: Settings) -> list[tuple[object, ...]]:
    """Keep a third document, as the code keeps one, which defers its job through the
    queue's own code, and run a worker of the test over the jobs that read documents and
    embed their passages, until nothing is left. The queue as it was before the worker
    ran."""
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with create_session_factory(engine)() as db:
            await documents.keep(
                db,
                user_id=DENIZ_ID,
                name="bell.txt",
                kind="text",
                content=b"Ring the bell twice.",
                at_most=10,
                document_id=uuid.UUID("01900000-0000-7000-8000-000000000013"),
                now=datetime(2026, 12, 10, 12, tzinfo=UTC),
            )
            await db.commit()
    finally:
        await engine.dispose()
    with psycopg.connect(settings.database_url.get_secret_value()) as connection:
        before = connection.execute(QUEUED).fetchall()
    await worked_through(settings)
    return before


def test_the_documents_there_were_are_read_after_the_migration_that_reads_documents(
    database_url: str, settings: Settings
) -> None:
    """Migration 0021 makes each document `waiting`, and defers the job that reads it,
    oldest first, by SQL of its own: as the queue's own code defers it, as a document the
    code keeps shows. Going back deletes those jobs, that haven't run, and none other,
    and the table and the columns; going forward again defers them again, and a worker
    of the test reads every document, and embeds its passages."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0020")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'deniz@example.com', 'a hash')",
            (DENIZ_ID,),
        )
        for document_id, (name, uploaded_at, content) in KEPT_BEFORE.items():
            connection.execute(
                "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at)"
                " VALUES (%s, %s, %s, 'text', %s, %s)",
                (document_id, DENIZ_ID, name, len(content), uploaded_at),
            )
            connection.execute(
                "INSERT INTO document_contents (document_id, content) VALUES (%s, %s)",
                (document_id, content),
            )
        connection.execute(
            "INSERT INTO procrastinate_jobs (queue_name, task_name, args)"
            " VALUES ('default', 'write-title', '{}')"
        )
    oldest_first = [str(document_id) for document_id in reversed(KEPT_BEFORE)]

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        assert connection.execute(
            "SELECT name, state, failed_for, tries FROM documents ORDER BY uploaded_at"
        ).fetchall() == [("saddle.txt", "waiting", None, 0), ("chain.md", "waiting", None, 0)]
        assert [(row[1], row[-1]) for row in connection.execute(QUEUED).fetchall()] == [
            ("write-title", {})
        ] + [("read-document", {"document_id": document_id}) for document_id in oldest_first]
    schema.downgrade(database_url, "0020")
    with psycopg.connect(database_url) as connection:
        assert [row[1] for row in connection.execute(QUEUED).fetchall()] == ["write-title"]
        assert connection.execute(STATE_AND_PASSAGES).fetchone() == (False, 0)
        connection.execute("DELETE FROM procrastinate_jobs")
    assert schema.upgrade(database_url) == schema.head()

    before = asyncio.run(read_by_a_worker(settings))

    *migrated, kept = before
    assert [row[-1] for row in before] == [
        {"document_id": document_id}
        for document_id in [*oldest_first, "01900000-0000-7000-8000-000000000013"]
    ]
    assert [row[:-1] for row in migrated] == [kept[:-1]] * 2
    assert kept[:-1] == ("default", "read-document", 0, None, None, None, "todo", 0)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(
            "SELECT d.name, d.state, p.heading, p.text FROM documents d"
            " JOIN passages p ON p.document_id = d.id ORDER BY d.uploaded_at, p.position"
        ).fetchall() == [
            ("saddle.txt", "ready", None, "Velora Cycles: the saddle clamp takes 5 Nm."),
            ("chain.md", "ready", "Chain", "Oil it monthly."),
            ("bell.txt", "ready", None, "Ring the bell twice."),
        ]
        assert connection.execute(QUEUED).fetchall() == []


READ_BEFORE = {
    uuid.UUID("01900000-0000-7000-8000-000000000021"): ("ready", None, 1),
    uuid.UUID("01900000-0000-7000-8000-000000000022"): ("waiting", None, 2),
    uuid.UUID("01900000-0000-7000-8000-000000000023"): ("failed", "locked", 1),
}
"""Three documents at migration 0021, by their ids, oldest first: each one's state, why
it failed, and its tries. The first was read and cut: its passages are below."""

READ_BEFORE_PASSAGES = [(None, "Velora Cycles: the saddle clamp takes 5 Nm."), ("Chain", "Oil it.")]
"""The first document's passages, by position: each one's heading and text."""

DOCUMENTS_NOW = "SELECT id, state, failed_for, tries FROM documents ORDER BY uploaded_at"

EMBEDDING_AND_WORDS = (
    "SELECT count(*) FROM information_schema.columns"
    " WHERE table_name = 'passages' AND column_name IN ('embedding', 'words')"
)
"""How many of the passages' two columns of migration 0022 are there."""


def index_on_words(connection: psycopg.Connection[tuple[object, ...]]) -> object:
    return connection.execute("SELECT to_regclass('ix_passages_words') IS NOT NULL").fetchone()


NOBODYS = "01900000-0000-7000-8000-000000000099"
"""The id of a document nobody has."""


async def an_embedding_job_as_the_code_defers_one(settings: Settings) -> None:
    """The job that embeds a document's passages, deferred through the queue's own code,
    for a document nobody has: what the migration's jobs are held to."""
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with create_session_factory(engine)() as db:
            await jobs.defer(db, embedding.EMBED, document_id=NOBODYS)
            await db.commit()
    finally:
        await engine.dispose()


def test_the_documents_read_before_are_embedded_after_the_migration_that_embeds_them(
    database_url: str, settings: Settings
) -> None:
    """Migration 0022 makes a document `ready` at 0021, read and cut, `embedding`, its
    tries 0, and defers the job that embeds it, as the queue's own code defers one; a
    `waiting` and a `failed` one are left as they were. Going back deletes the jobs of
    that name that haven't run, and none other, makes `embedding` `ready` again, and
    drops the two columns and the index, and keeps pgvector's extension; going forward
    again works, and a worker of the test embeds every passage."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0021")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'deniz@example.com', 'a hash')",
            (DENIZ_ID,),
        )
        for hour, (document_id, (state, failed_for, tries)) in enumerate(READ_BEFORE.items()):
            connection.execute(
                "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at, state,"
                " failed_for, tries) VALUES (%s, %s, 'notes.md', 'text', 5, %s, %s, %s, %s)",
                (
                    document_id,
                    DENIZ_ID,
                    datetime(2026, 12, 10, 9 + hour, tzinfo=UTC),
                    state,
                    failed_for,
                    tries,
                ),
            )
        [read] = [each for each, (state, _, _) in READ_BEFORE.items() if state == "ready"]
        for position, (heading, said) in enumerate(READ_BEFORE_PASSAGES):
            connection.execute(
                "INSERT INTO passages (document_id, position, heading, text)"
                " VALUES (%s, %s, %s, %s)",
                (read, position, heading, said),
            )
        connection.execute(
            "INSERT INTO procrastinate_jobs (queue_name, task_name, args)"
            " VALUES ('default', 'write-title', '{}')"
        )

    schema.upgrade(database_url)

    asyncio.run(an_embedding_job_as_the_code_defers_one(settings))
    with psycopg.connect(database_url) as connection:
        assert connection.execute(DOCUMENTS_NOW).fetchall() == [
            (read, "embedding", None, 0),
            *[
                (document_id, *settled)
                for document_id, settled in READ_BEFORE.items()
                if document_id != read
            ],
        ]
        title, migrated, coded = connection.execute(QUEUED).fetchall()
        assert (title[1], title[-1]) == ("write-title", {})
        assert migrated[-1] == {"document_id": str(read)}
        assert (
            migrated[:-1]
            == coded[:-1]
            == (
                "default",
                "embed-document",
                0,
                None,
                None,
                None,
                "todo",
                0,
            )
        )
        connection.execute(
            "DELETE FROM procrastinate_jobs WHERE args ->> 'document_id' = %s", (NOBODYS,)
        )
    schema.downgrade(database_url, "0021")
    with psycopg.connect(database_url) as connection:
        assert [row[1] for row in connection.execute(QUEUED).fetchall()] == ["write-title"]
        assert connection.execute(DOCUMENTS_NOW).fetchall() == [
            (read, "ready", None, 0),
            *[
                (document_id, *settled)
                for document_id, settled in READ_BEFORE.items()
                if document_id != read
            ],
        ]
        assert connection.execute(EMBEDDING_AND_WORDS).fetchone() == (0,)
        assert index_on_words(connection) == (False,)
        assert connection.execute(
            "SELECT extname FROM pg_extension WHERE extname = 'vector'"
        ).fetchall() == [("vector",)]
        with pytest.raises(psycopg.errors.CheckViolation, match="state_is_known"):
            connection.execute("UPDATE documents SET state = 'embedding'")
        connection.rollback()
        connection.execute("DELETE FROM procrastinate_jobs")
    assert schema.upgrade(database_url) == schema.head()

    asyncio.run(worked_through(settings))

    with psycopg.connect(database_url) as connection:
        assert connection.execute(DOCUMENTS_NOW).fetchall()[0] == (read, "ready", None, 0)
        assert connection.execute(EMBEDDING_AND_WORDS).fetchone() == (2,)
        assert index_on_words(connection) == (True,)
        kept = connection.execute(
            "SELECT embedding::text FROM passages WHERE document_id = %s ORDER BY position",
            (read,),
        ).fetchall()
        assert [as_kept(json.loads(vector)) for (vector,) in kept] == [
            as_kept(vector_of(as_embedded(said, heading=heading)))
            for heading, said in READ_BEFORE_PASSAGES
        ]
        assert connection.execute(QUEUED).fetchall() == []


CONVERSATION_ID = "01900000-0000-7000-8000-000000000031"
QUESTION_ID = "01900000-0000-7000-8000-000000000032"
DOCUMENT_ID = "01900000-0000-7000-8000-000000000033"

ATTACH = (
    "INSERT INTO attachments (conversation_id, message_id, document_id, position)"
    " VALUES (%s, %s, %s, %s)"
)

KEPT_AT_0022 = (
    "SELECT (SELECT count(*) FROM documents), (SELECT count(*) FROM conversations),"
    " (SELECT count(*) FROM messages)"
)
"""How many documents, conversations and messages there are."""


def test_attachments_come_with_their_migration_and_go_with_it(database_url: str) -> None:
    """Migration 0023 makes `attachments`, empty: nothing was attached before. An
    attachment's question is a message of the conversation it names, and its position
    is from 0; it goes with its document and with its message. Going back drops the
    table, its rows with it, and keeps the documents, the conversations and their
    messages; going forward again makes it, empty."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0022")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'deniz@example.com', 'a hash')",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at, state)"
            " VALUES (%s, %s, 'handbook.md', 'text', 5, now(), 'ready')",
            (DOCUMENT_ID, DENIZ_ID),
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, title_by, created_at,"
            " last_active_at) VALUES (%s, %s, 'Chain', 'question', now(), now())",
            (CONVERSATION_ID, DENIZ_ID),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, parts, created_at)"
            """ VALUES (%s, %s, 'user', '[{"type": "text", "text": "Chain?"}]', now())""",
            (QUESTION_ID, CONVERSATION_ID),
        )

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT count(*) FROM attachments").fetchone() == (0,)
        with pytest.raises(psycopg.errors.CheckViolation, match="position_from_0"):
            connection.execute(ATTACH, (CONVERSATION_ID, QUESTION_ID, DOCUMENT_ID, -1))
        connection.rollback()
        with pytest.raises(psycopg.errors.ForeignKeyViolation, match="messages"):
            connection.execute(ATTACH, (str(uuid.uuid4()), QUESTION_ID, DOCUMENT_ID, 0))
        connection.rollback()
        connection.execute(ATTACH, (CONVERSATION_ID, QUESTION_ID, DOCUMENT_ID, 0))
        connection.commit()
        connection.execute("DELETE FROM documents")
        assert connection.execute("SELECT count(*) FROM attachments").fetchone() == (0,)
        connection.rollback()
        connection.execute("DELETE FROM messages")
        assert connection.execute("SELECT count(*) FROM attachments").fetchone() == (0,)
        connection.rollback()
    schema.downgrade(database_url, "0022")
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT to_regclass('attachments')").fetchone() == (None,)
        assert connection.execute(KEPT_AT_0022).fetchone() == (1, 1, 1)
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT count(*) FROM attachments").fetchone() == (0,)
        assert connection.execute(KEPT_AT_0022).fetchone() == (1, 1, 1)


TURN_ID = "01900000-0000-7000-8000-000000000034"

PASSAGES_OF_TURNS = (
    "SELECT id::text, passages IS NULL, jsonb_typeof(passages) FROM turns ORDER BY id"
)
"""Each turn, and whether its record of the passages shown is SQL's null, or what JSON
holds."""

SHOWN = (
    '[{"number": 1, "document_id": "01900000-0000-7000-8000-000000000033",'
    ' "document_name": "handbook.md", "document_kind": "text", "position": 0,'
    ' "page": null, "heading": "Chain"}]'
)


def test_a_turns_passages_come_with_their_migration_and_go_with_it(database_url: str) -> None:
    """Migration 0024 gives `turns` the passages a turn's model was shown, none for the
    turns there were: nothing had kept them. Going back drops the column and keeps the
    turns; going forward again gives it back, empty."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0023")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'deniz@example.com', 'a hash')",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, title_by, created_at,"
            " last_active_at) VALUES (%s, %s, 'Chain', 'question', now(), now())",
            (CONVERSATION_ID, DENIZ_ID),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, parts, created_at)"
            """ VALUES (%s, %s, 'user', '[{"type": "text", "text": "Chain?"}]', now())""",
            (QUESTION_ID, CONVERSATION_ID),
        )
        connection.execute(
            "INSERT INTO turns (id, conversation_id, question_id, model, thinking, status,"
            " created_at, alive_at, finished_at)"
            " VALUES (%s, %s, %s, 'standard', false, 'failed', now(), now(), now())",
            (TURN_ID, CONVERSATION_ID, QUESTION_ID),
        )

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        assert connection.execute(PASSAGES_OF_TURNS).fetchall() == [(TURN_ID, True, None)]
        connection.execute("UPDATE turns SET passages = %s::jsonb", (SHOWN,))
        assert connection.execute(PASSAGES_OF_TURNS).fetchall() == [(TURN_ID, False, "array")]
    schema.downgrade(database_url, "0023")
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT id::text FROM turns").fetchall() == [(TURN_ID,)]
        assert connection.execute(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'turns' AND column_name = 'passages'"
        ).fetchone() == (0,)
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(PASSAGES_OF_TURNS).fetchall() == [(TURN_ID, True, None)]


INSTALLATIONS_ID = "01900000-0000-7000-8000-000000000035"

KEEP_A_DOCUMENT = (
    "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at, state)"
    " VALUES (%s, %s, 'returns.md', 'text', 5, now(), 'waiting')"
)

DOCUMENTS_BY_ACCOUNT = "SELECT id::text, user_id::text FROM documents ORDER BY id"


def test_a_document_of_no_account_comes_with_its_migration_and_goes_with_it(
    database_url: str,
) -> None:
    """Migration 0027 lets a document have no account, the installation's knowledge
    base's (ADR 0080): migrated up from 0026, one is kept with no account, and one with an
    account as before, which goes with its account still. Going back deletes the one of
    no account, its bytes with it, keeps the account's, and makes an account required
    again; going forward again takes one of no account again."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0026")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'deniz@example.com', 'a hash')",
            (DENIZ_ID,),
        )
        connection.execute(KEEP_A_DOCUMENT, (DOCUMENT_ID, DENIZ_ID))
        connection.commit()
        with pytest.raises(psycopg.errors.NotNullViolation, match="user_id"):
            connection.execute(KEEP_A_DOCUMENT, (INSTALLATIONS_ID, None))
        connection.rollback()

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        connection.execute(KEEP_A_DOCUMENT, (INSTALLATIONS_ID, None))
        connection.execute(
            "INSERT INTO document_contents (document_id, content) VALUES (%s, 'abcde')",
            (INSTALLATIONS_ID,),
        )
        assert connection.execute(DOCUMENTS_BY_ACCOUNT).fetchall() == [
            (DOCUMENT_ID, str(DENIZ_ID)),
            (INSTALLATIONS_ID, None),
        ]
    schema.downgrade(database_url, "0026")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(DOCUMENTS_BY_ACCOUNT).fetchall() == [(DOCUMENT_ID, str(DENIZ_ID))]
        assert connection.execute("SELECT count(*) FROM document_contents").fetchone() == (0,)
        with pytest.raises(psycopg.errors.NotNullViolation, match="user_id"):
            connection.execute(KEEP_A_DOCUMENT, (INSTALLATIONS_ID, None))
        connection.rollback()
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        connection.execute(KEEP_A_DOCUMENT, (INSTALLATIONS_ID, None))
        connection.execute("DELETE FROM users")
        assert connection.execute(DOCUMENTS_BY_ACCOUNT).fetchall() == [(INSTALLATIONS_ID, None)]


KEEP_A_CHAT = (
    "INSERT INTO channel_chats (id, channel, account, external_id, user_id, created_at)"
    " VALUES (gen_random_uuid(), %s, '730042118865523', '15550142273', %s, now())"
)


def test_a_whatsapp_chat_comes_with_its_migration_and_going_back_needs_none_left(
    database_url: str,
) -> None:
    """Migration 0029 lets a chat be on WhatsApp (ADR 0083): at 0028 one is refused, a
    Telegram chat taken; migrated up, a WhatsApp chat is taken. Going back fails while one
    is left, as the migration says, and once it is deleted puts the old check back, which
    refuses one again; going forward again takes one again."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0028")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(KEEP_A_CHAT, ("telegram", DENIZ_ID))
        connection.commit()
        with pytest.raises(psycopg.errors.CheckViolation, match="channel_is_known"):
            connection.execute(KEEP_A_CHAT, ("whatsapp", DENIZ_ID))
        connection.rollback()

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        connection.execute(KEEP_A_CHAT, ("whatsapp", DENIZ_ID))
        connection.commit()
        with pytest.raises(psycopg.errors.CheckViolation, match="channel_is_known"):
            connection.execute(KEEP_A_CHAT, ("signal", DENIZ_ID))
        connection.rollback()
    with pytest.raises(IntegrityError, match="channel_is_known"):
        schema.downgrade(database_url, "0028")
    # The migrations after it, undone on the way, are there again: all of it, or nothing.
    assert revisions_in(database_url) == [schema.head()]

    with psycopg.connect(database_url) as connection:
        connection.execute("DELETE FROM channel_chats WHERE channel = 'whatsapp'")
    schema.downgrade(database_url, "0028")
    with psycopg.connect(database_url) as connection:
        with pytest.raises(psycopg.errors.CheckViolation, match="channel_is_known"):
            connection.execute(KEEP_A_CHAT, ("whatsapp", DENIZ_ID))
        connection.rollback()
        assert connection.execute("SELECT channel FROM channel_chats").fetchall() == [("telegram",)]
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        connection.execute(KEEP_A_CHAT, ("whatsapp", DENIZ_ID))


KEEP_A_LINE = (
    "INSERT INTO channel_lines (id, chat_id, by, text, written_at)"
    " SELECT gen_random_uuid(), id, 'person', 'Get me a human', now() FROM channel_chats"
)
"""A line of the person's of each chat, as the code keeps one."""


def test_the_lines_of_a_chat_come_with_their_migration_and_going_back_keeps_the_chats(
    database_url: str,
) -> None:
    """Migration 0030 keeps what a chat wrote to ask for a person (ADR 0086): at 0029
    there is no table for it; migrated up, a chat that had asked is there with no line,
    and one is kept, which goes with its chat. Going back drops the lines, and keeps the
    chat and when it asked; going forward again starts with none."""
    asked = "SELECT count(*) FROM channel_chats WHERE person_asked_at IS NOT NULL"
    lines = "SELECT count(*) FROM channel_lines"
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0029")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(KEEP_A_CHAT, ("telegram", DENIZ_ID))
        connection.execute("UPDATE channel_chats SET person_asked_at = now()")
        connection.commit()
        with pytest.raises(psycopg.errors.UndefinedTable, match="channel_lines"):
            connection.execute(KEEP_A_LINE)
        connection.rollback()

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(lines).fetchone() == (0,)
        connection.execute(KEEP_A_LINE)
        assert connection.execute(lines).fetchone() == (1,)

    schema.downgrade(database_url, "0029")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(asked).fetchone() == (1,)
        with pytest.raises(psycopg.errors.UndefinedTable, match="channel_lines"):
            connection.execute(lines)
        connection.rollback()

    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(asked).fetchone() == (1,)
        assert connection.execute(lines).fetchone() == (0,)
        connection.execute(KEEP_A_LINE)
        connection.execute("DELETE FROM channel_chats")
        assert connection.execute(lines).fetchone() == (0,)


KEEP_A_LINE_AT_0030 = (
    "INSERT INTO channel_lines (id, chat_id, text, written_at)"
    " SELECT gen_random_uuid(), id, 'Get me a human', now() FROM channel_chats"
)
"""A line of each chat, which doesn't say who wrote it."""

TAKE_THE_CHATS = "UPDATE channel_chats SET taken_at = now(), taken_by = %s"

ANSWER_THE_CHATS = (
    "INSERT INTO channel_lines (id, chat_id, by, written_by, text, written_at)"
    " SELECT gen_random_uuid(), id, %s, %s, 'Good morning', now() FROM channel_chats"
)

ACCOUNT_ID = "01900000-0000-7000-8000-000000000036"

HAS_THE_CHATS = "SELECT taken_at IS NOT NULL, taken_by::text FROM channel_chats"

WHO_WROTE = "SELECT by, written_by::text FROM channel_lines ORDER BY by"

KEYS_INDEXES = (
    "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()"
    " AND indexname IN ('ix_channel_chats_taken_by', 'ix_channel_lines_written_by')"
    " ORDER BY indexname"
)


def test_who_has_a_chat_and_wrote_a_line_come_with_their_migration_and_go_with_it(
    database_url: str,
) -> None:
    """Migration 0031 says who has taken a chat over, and who wrote a line (ADR 0087): the
    chats there were are nobody's, and the lines there were the person's, which a new line
    has to say itself. Each check refuses what it is there for, each key names an account
    that is there and has an index of its own, and an account that is deleted leaves the
    chat taken, by nobody, and its line the staff's. Going back deletes the staff's line,
    and keeps the person's, the chat and when it asked; going forward again starts with
    nobody."""
    asked = "SELECT count(*) FROM channel_chats WHERE person_asked_at IS NOT NULL"
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0030")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'emre@example.com', 'a hash')",
            (ACCOUNT_ID,),
        )
        connection.execute(KEEP_A_CHAT, ("telegram", DENIZ_ID))
        connection.execute("UPDATE channel_chats SET person_asked_at = now()")
        connection.execute(KEEP_A_LINE_AT_0030)
        connection.commit()
        with pytest.raises(psycopg.errors.UndefinedColumn, match="taken_at"):
            connection.execute(TAKE_THE_CHATS, (ACCOUNT_ID,))
        connection.rollback()

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(HAS_THE_CHATS).fetchall() == [(False, None)]
        assert connection.execute(WHO_WROTE).fetchall() == [("person", None)]
        refused: list[tuple[type[psycopg.Error], str, str, tuple[object, ...]]] = [
            (
                psycopg.errors.CheckViolation,
                "taken_by_when_taken",
                "UPDATE channel_chats SET taken_by = %s",
                (ACCOUNT_ID,),
            ),
            (psycopg.errors.CheckViolation, "by_is_known", ANSWER_THE_CHATS, ("assistant", None)),
            (
                psycopg.errors.CheckViolation,
                "written_by_of_the_staff",
                ANSWER_THE_CHATS,
                ("person", ACCOUNT_ID),
            ),
            (psycopg.errors.NotNullViolation, '"by"', KEEP_A_LINE_AT_0030, ()),
            (psycopg.errors.ForeignKeyViolation, "taken_by", TAKE_THE_CHATS, (TURN_ID,)),
            (
                psycopg.errors.ForeignKeyViolation,
                "written_by",
                ANSWER_THE_CHATS,
                ("staff", TURN_ID),
            ),
        ]
        for error, match, statement, given in refused:
            with pytest.raises(error, match=match):
                connection.execute(statement, given)
            connection.rollback()
        assert connection.execute(KEYS_INDEXES).fetchall() == [
            (
                "ix_channel_chats_taken_by",
                "CREATE INDEX ix_channel_chats_taken_by ON public.channel_chats"
                " USING btree (taken_by) WHERE (taken_by IS NOT NULL)",
            ),
            (
                "ix_channel_lines_written_by",
                "CREATE INDEX ix_channel_lines_written_by ON public.channel_lines"
                " USING btree (written_by) WHERE (written_by IS NOT NULL)",
            ),
        ]
        connection.execute(TAKE_THE_CHATS, (ACCOUNT_ID,))
        connection.execute(ANSWER_THE_CHATS, ("staff", ACCOUNT_ID))
        assert connection.execute(HAS_THE_CHATS).fetchall() == [(True, ACCOUNT_ID)]
        assert connection.execute(WHO_WROTE).fetchall() == [
            ("person", None),
            ("staff", ACCOUNT_ID),
        ]
        connection.execute("DELETE FROM users WHERE id = %s", (ACCOUNT_ID,))
        assert connection.execute(HAS_THE_CHATS).fetchall() == [(True, None)]
        assert connection.execute(WHO_WROTE).fetchall() == [("person", None), ("staff", None)]

    schema.downgrade(database_url, "0030")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(asked).fetchone() == (1,)
        assert connection.execute("SELECT text FROM channel_lines").fetchall() == [
            ("Get me a human",)
        ]
        assert connection.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema()"
            " AND table_name IN ('channel_chats', 'channel_lines')"
            " AND column_name IN ('taken_at', 'taken_by', 'by', 'written_by')"
        ).fetchone() == (0,)

    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(asked).fetchone() == (1,)
        assert connection.execute(HAS_THE_CHATS).fetchall() == [(False, None)]
        assert connection.execute(WHO_WROTE).fetchall() == [("person", None)]


KEPT_WORDS = "SELECT tsvector_to_array(words), words::text FROM messages"

MESSAGES_INDEXES = (
    "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
    " AND tablename = 'messages' ORDER BY indexname"
)


def test_the_messages_there_were_get_their_words_and_going_back_drops_them(
    database_url: str,
) -> None:
    """Migration 0032 keeps a message's words beside it (ADR 0097): one that was there has
    them as soon as it is done, those of its texts alone, without their positions, and no
    code can write others. No index is made. Going back drops them, and keeps the message
    as it was; going forward again makes the same."""
    parts = [
        {"type": "reasoning", "text": "Perhaps the bell."},
        {"type": "text", "text": "Isı pompası,\nISI!"},
        {"type": "text", "text": "List<Saddle>"},
    ]
    words = (["isi", "list", "pompasi", "saddle"], "'isi' 'list' 'pompasi' 'saddle'")
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0031")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, title_by, created_at,"
            " last_active_at) VALUES (%s, %s, 'Heat', 'question', now(), now())",
            (CONVERSATION_ID, DENIZ_ID),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, parts, created_at)"
            " VALUES (%s, %s, 'user', %s::jsonb, now())",
            (QUESTION_ID, CONVERSATION_ID, json.dumps(parts)),
        )
        connection.commit()
        indexes = connection.execute(MESSAGES_INDEXES).fetchall()
        with pytest.raises(psycopg.errors.UndefinedColumn, match="words"):
            connection.execute(KEPT_WORDS)
        connection.rollback()

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(KEPT_WORDS).fetchall() == [words]
        assert connection.execute(MESSAGES_INDEXES).fetchall() == indexes
        with pytest.raises(psycopg.errors.GeneratedAlways, match="words"):
            connection.execute("UPDATE messages SET words = 'bell'")
        connection.rollback()

    schema.downgrade(database_url, "0031")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema()"
            " AND table_name = 'messages' AND column_name = 'words'"
        ).fetchone() == (0,)
        assert connection.execute("SELECT parts FROM messages").fetchall() == [(parts,)]
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(KEPT_WORDS).fetchall() == [words]


def test_the_accounts_there_were_have_no_instructions_and_going_back_drops_them(
    database_url: str,
) -> None:
    """Migration 0033 keeps an account's instructions with it (ADR 0098): an account that
    was there has none, a guest's too, and the database refuses an empty text, so that
    there is one way to say none. Going back drops the column, and keeps the accounts;
    going forward again starts with none."""
    has_them = (
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema()"
        " AND table_name = 'users' AND column_name = 'instructions'"
    )
    kept = "SELECT id, instructions FROM users ORDER BY id"
    account_id = uuid.UUID(ACCOUNT_ID)
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0032")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(has_them).fetchone() == (0,)
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, email, password_hash)"
            " VALUES (%s, false, now(), 'ece@example.com', 'a hash')",
            (account_id,),
        )

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(kept).fetchall() == [(DENIZ_ID, None), (account_id, None)]
        connection.execute("UPDATE users SET instructions = 'Answer in Turkish.'")
        connection.commit()
        with pytest.raises(psycopg.errors.CheckViolation, match="instructions_are_never_empty"):
            connection.execute("UPDATE users SET instructions = ''")
        connection.rollback()
        assert connection.execute(kept).fetchall() == [
            (DENIZ_ID, "Answer in Turkish."),
            (account_id, "Answer in Turkish."),
        ]

    schema.downgrade(database_url, "0032")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(has_them).fetchone() == (0,)
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(kept).fetchall() == [(DENIZ_ID, None), (account_id, None)]


def test_the_accounts_there_were_have_no_style_and_going_back_drops_the_styles_alone(
    database_url: str,
) -> None:
    """Migration 0034 keeps an account's style with it (ADR 0099): an account that was
    there has none, and the database refuses an empty text, so that there is one way to
    say none. It refuses no name: which styles there are is the code's to say. Going back
    drops the column, and keeps the account with its instructions; going forward again
    starts with none."""
    has_them = (
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema()"
        " AND table_name = 'users' AND column_name = 'style'"
    )
    kept = "SELECT id, instructions, style FROM users"
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0033")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(has_them).fetchone() == (0,)
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at, instructions)"
            " VALUES (%s, true, now(), now(), 'Answer in Turkish.')",
            (DENIZ_ID,),
        )

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(kept).fetchall() == [(DENIZ_ID, "Answer in Turkish.", None)]
        for name in ("concise", "one the code has none of"):
            connection.execute("UPDATE users SET style = %s", (name,))
        connection.commit()
        with pytest.raises(psycopg.errors.CheckViolation, match="style_is_never_empty"):
            connection.execute("UPDATE users SET style = ''")

    schema.downgrade(database_url, "0033")
    with psycopg.connect(database_url) as connection:
        assert connection.execute(has_them).fetchone() == (0,)
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(kept).fetchall() == [(DENIZ_ID, "Answer in Turkish.", None)]


ANSWER_ID = "01900000-0000-7000-8000-000000000035"


def test_feedback_comes_with_its_migration_and_goes_with_it(database_url: str) -> None:
    """Migration 0035 makes `feedback`, empty (ADR 0100): nothing was said of any answer
    before. What is said is one of two words, of a message of the conversation it names,
    once a message; and it goes with its message, and with the conversation, by the
    database's own doing. Going back drops the table, its rows with it, and keeps the
    conversations and their messages; going forward again makes it, empty."""
    say = (
        "INSERT INTO feedback (conversation_id, message_id, rating, given_at)"
        " VALUES (%s, %s, %s, now())"
    )
    kept = (
        "SELECT (SELECT count(*) FROM feedback), (SELECT count(*) FROM conversations),"
        " (SELECT count(*) FROM messages)"
    )
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0034")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, title_by, created_at,"
            " last_active_at) VALUES (%s, %s, 'Chain', 'question', now(), now())",
            (CONVERSATION_ID, DENIZ_ID),
        )
        for message_id, parent_id, role in (
            (QUESTION_ID, None, "user"),
            (ANSWER_ID, QUESTION_ID, "assistant"),
        ):
            connection.execute(
                "INSERT INTO messages (id, conversation_id, parent_id, role, parts, created_at)"
                """ VALUES (%s, %s, %s, %s, '[{"type": "text", "text": "Oil."}]', now())""",
                (message_id, CONVERSATION_ID, parent_id, role),
            )

    schema.upgrade(database_url)
    with psycopg.connect(database_url) as connection:
        assert connection.execute(kept).fetchone() == (0, 1, 2)
        with pytest.raises(psycopg.errors.CheckViolation, match="rating_is_known"):
            connection.execute(say, (CONVERSATION_ID, ANSWER_ID, "great"))
        connection.rollback()
        with pytest.raises(psycopg.errors.ForeignKeyViolation, match="messages"):
            connection.execute(say, (str(uuid.uuid4()), ANSWER_ID, "good"))
        connection.rollback()
        connection.execute(say, (CONVERSATION_ID, ANSWER_ID, "good"))
        connection.commit()
        with pytest.raises(psycopg.errors.UniqueViolation, match="pk_feedback"):
            connection.execute(say, (CONVERSATION_ID, ANSWER_ID, "bad"))
        connection.rollback()
        for going in ("DELETE FROM messages WHERE role = 'assistant'", "DELETE FROM conversations"):
            assert connection.execute(kept).fetchone() == (1, 1, 2)
            connection.execute(going)
            assert connection.execute("SELECT count(*) FROM feedback").fetchone() == (0,)
            connection.rollback()

    schema.downgrade(database_url, "0034")
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT to_regclass('feedback')").fetchone() == (None,)
        assert connection.execute(KEPT_AT_0022).fetchone() == (0, 1, 2)
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(kept).fetchone() == (0, 1, 2)


WHO_ANSWERED = "SELECT id::text, model, answered_by, passed_over FROM turns ORDER BY id"
"""Each turn, the model it asked, the one that answered, and why that isn't the other."""


def test_why_a_turns_model_didnt_answer_comes_with_its_migration_and_goes_with_it(
    database_url: str,
) -> None:
    """Migration 0036 gives `turns` why the model asked didn't write the answer (ADR
    0028), none for the turns there were, one that another model answered among them: only
    the log said it. It is a code, of which the database holds no list. Going back drops
    the column and keeps the turns; going forward again gives it back, empty."""
    schema.upgrade(database_url)
    schema.downgrade(database_url, "0035")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "INSERT INTO users (id, is_guest, created_at, expires_at)"
            " VALUES (%s, true, now(), now())",
            (DENIZ_ID,),
        )
        connection.execute(
            "INSERT INTO conversations (id, user_id, title, title_by, created_at,"
            " last_active_at) VALUES (%s, %s, 'Chain', 'question', now(), now())",
            (CONVERSATION_ID, DENIZ_ID),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, parts, created_at)"
            """ VALUES (%s, %s, 'user', '[{"type": "text", "text": "Chain?"}]', now())""",
            (QUESTION_ID, CONVERSATION_ID),
        )
        connection.execute(
            "INSERT INTO turns (id, conversation_id, question_id, model, answered_by, thinking,"
            " status, created_at, alive_at, finished_at) VALUES"
            " (%s, %s, %s, 'standard', 'second', false, 'completed', now(), now(), now())",
            (TURN_ID, CONVERSATION_ID, QUESTION_ID),
        )

    schema.upgrade(database_url)

    with psycopg.connect(database_url) as connection:
        assert connection.execute(WHO_ANSWERED).fetchall() == [
            (TURN_ID, "standard", "second", None)
        ]
        connection.execute("UPDATE turns SET passed_over = 'a code of a later version'")
    schema.downgrade(database_url, "0035")
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT id::text, answered_by FROM turns").fetchall() == [
            (TURN_ID, "second")
        ]
        assert connection.execute(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'turns' AND column_name = 'passed_over'"
        ).fetchone() == (0,)
    assert schema.upgrade(database_url) == schema.head()
    with psycopg.connect(database_url) as connection:
        assert connection.execute(WHO_ANSWERED).fetchall() == [
            (TURN_ID, "standard", "second", None)
        ]


ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
"""The configuration `make migration` writes a new migration through."""


def test_a_new_migration_is_named_by_all_that_make_migration_was_given() -> None:
    """Alembic cuts a name longer than 40 characters at a word, and ends it with `_`,
    unless its configuration says a longer length. The file's name, as Alembic's own
    command makes it for the name given."""
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    name = "a revoked key's row is kept without its hash, with what it spent"

    path = script._rev_path(script.versions, "0099", name, datetime.now(UTC))

    assert path.name == "0099_a_revoked_key_s_row_is_kept_without_its_hash_with_what_it_spent.py"


def test_no_migrations_name_was_cut_short() -> None:
    """A name Alembic cut ends with `_`: none of the migrations' files does."""
    versions = importlib.resources.files("actio.migrations").joinpath("versions")
    names = [entry.name for entry in versions.iterdir() if entry.name.endswith(".py")]

    assert names
    assert [name for name in names if name.removesuffix(".py").endswith("_")] == []


def test_the_models_and_the_migrations_agree(database_url: str) -> None:
    """Fails when a table model changes and no migration was written for it. The job
    queue's tables are in the database too, and no model describes them: the
    comparison leaves them alone."""
    schema.upgrade(database_url)

    schema.check(database_url)


QUEUE_OBJECTS = r"""
    SELECT 'relation', relname, relkind::text FROM pg_class
    WHERE relnamespace = current_schema()::regnamespace AND relname LIKE '%procrastinate%'
    UNION ALL
    SELECT 'routine', proname, prokind::text FROM pg_proc
    WHERE pronamespace = current_schema()::regnamespace AND proname LIKE '%procrastinate%'
    UNION ALL
    SELECT 'type', typname, typtype::text FROM pg_type
    WHERE typnamespace = current_schema()::regnamespace AND typname LIKE '%procrastinate%'
"""
"""Everything of the job queue's: tables, indexes and sequences, functions and
procedures, and types. Procrastinate names them all after itself."""


def queue_objects(database_url: str) -> set[tuple[str, str, str]]:
    with psycopg.connect(database_url) as connection:
        return {(kind, name, which) for kind, name, which in connection.execute(QUEUE_OBJECTS)}


def test_the_job_queue_comes_with_its_migration_and_goes_with_it(database_url: str) -> None:
    schema.upgrade(database_url)
    built = queue_objects(database_url)

    schema.downgrade(database_url, "0008")

    assert {
        ("relation", "procrastinate_jobs", "r"),
        ("type", "procrastinate_job_status", "e"),
    } < built
    assert queue_objects(database_url) == set()
    assert revisions_in(database_url) == ["0008"]
    assert schema.upgrade(database_url) == schema.head()
    assert queue_objects(database_url) == built


QUEUE_CATALOG = {
    "columns": r"""
        SELECT table_name, column_name, data_type, udt_name, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name LIKE 'procrastinate\_%'
    """,
    "functions and procedures": r"""
        SELECT proname, pg_get_function_identity_arguments(oid), pg_get_functiondef(oid)
        FROM pg_proc
        WHERE pronamespace = current_schema()::regnamespace AND proname LIKE 'procrastinate\_%'
    """,
    "enum labels": r"""
        SELECT t.typname, array_agg(e.enumlabel ORDER BY e.enumsortorder)
        FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid
        WHERE t.typnamespace = current_schema()::regnamespace
          AND t.typname LIKE 'procrastinate\_%'
        GROUP BY t.typname
    """,
    "composite types": r"""
        SELECT t.typname, a.attname, format_type(a.atttypid, a.atttypmod)
        FROM pg_type t
        JOIN pg_class c ON c.oid = t.typrelid AND c.relkind = 'c'
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
        WHERE t.typnamespace = current_schema()::regnamespace
          AND t.typname LIKE 'procrastinate\_%'
    """,
    "indexes": r"""
        SELECT indexname, indexdef FROM pg_indexes
        WHERE schemaname = current_schema() AND tablename LIKE 'procrastinate\_%'
    """,
    "constraints": r"""
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE connamespace = current_schema()::regnamespace
          AND conrelid::regclass::text LIKE 'procrastinate\_%'
    """,
    "triggers": r"""
        SELECT tgrelid::regclass::text, tgname, pg_get_triggerdef(oid)
        FROM pg_trigger
        WHERE NOT tgisinternal AND tgrelid::regclass::text LIKE 'procrastinate\_%'
    """,
}
"""What the job queue is made of, as the database describes it."""


def queue_catalog(database_url: str) -> dict[str, list[tuple[object, ...]]]:
    with psycopg.connect(database_url) as connection:
        return {
            part: sorted(tuple(row) for row in connection.execute(query))
            for part, query in QUEUE_CATALOG.items()
        }


def test_the_job_queue_is_the_one_the_installed_procrastinate_describes(
    database_url: str, another_database_url: str
) -> None:
    """Our migrations apply Procrastinate's files up to a version they name. After an
    upgrade of the package, its `schema.sql` describes a newer queue, until a migration
    applies the files in between."""
    schema.upgrade(database_url)
    package = importlib.resources.files("procrastinate.sql")
    whole = package.joinpath("schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(another_database_url) as connection:
        connection.execute(whole)

    ours, the_packages = queue_catalog(database_url), queue_catalog(another_database_url)

    assert all(ours.values()), ours
    assert ours == the_packages, (
        "The job queue our migrations build isn't the one the installed Procrastinate "
        "describes. Was Procrastinate upgraded? Then write the next migration: one that "
        "applies its files after the version the last one names (ADR 0024)."
    )


@pytest.mark.anyio
async def test_current_reads_the_revision_through_the_apps_own_engine(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        async with engine.connect() as connection:
            assert await schema.current(connection) is None
        # Alembic's commands block, so this one runs beside the event loop.
        reached = await asyncio.to_thread(schema.upgrade, database_url)
        async with engine.connect() as connection:
            assert await schema.current(connection) == reached
    finally:
        await engine.dispose()


def test_an_unreachable_database_is_an_error_not_a_hang() -> None:
    with pytest.raises(OperationalError):
        schema.upgrade("postgresql://actio:pw@127.0.0.1:1/actio")


# --- The databases the tests are given (conftest.py) ------------------------------------
#
# The tests above take `database_url` alone, which is empty, and run the migrations from
# nothing. A test that names `migrated` is given a copy of a database migrated once in
# the run.


def connections_so_far(postgres_url: str, database_url: str) -> int:
    """How many connections the server has counted to the database, asked from another
    database: none for one that was made as a copy and left alone, and one or more for
    a database the migrations were run on."""
    with psycopg.connect(postgres_url) as server:
        counted = server.execute(
            "SELECT sessions FROM pg_stat_database WHERE datname = %s",
            [database_url.rsplit("/", 1)[1]],
        ).fetchone()
    assert counted is not None
    return int(counted[0])


def test_a_test_that_names_a_migrated_database_is_given_a_copy_of_one(
    migrated: str, postgres_url: str
) -> None:
    """Every migration is applied, and nothing connected to the database to apply them."""
    assert connections_so_far(postgres_url, migrated) == 0

    assert revisions_in(migrated) == [schema.head()]


@pytest.mark.anyio
async def test_a_test_that_names_one_through_another_fixture_is_given_a_copy_too(
    db: AsyncSession, database_url: str, postgres_url: str
) -> None:
    """`db` asks for the migrated database: this test's own signature doesn't name it."""
    assert connections_so_far(postgres_url, database_url) == 0

    revisions = await db.scalars(text("SELECT version_num FROM alembic_version"))

    assert revisions.all() == [schema.head()]


def test_a_migrated_database_asked_for_late_is_migrated_then(
    database_url: str, request: pytest.FixtureRequest
) -> None:
    """Nothing in a signature names `migrated` here, so the database was made empty.
    Asked for once the test runs, the fixture runs the migrations on it."""
    assert revisions_in(database_url) == []

    migrated = request.getfixturevalue("migrated")

    assert migrated == database_url
    assert revisions_in(database_url) == [schema.head()]


def test_the_database_the_tests_copy_takes_no_connection(
    migrated_once: str, postgres_url: str
) -> None:
    """A row written there would be in every database made after, and Postgres copies a
    database only while nobody is connected to it."""
    copied = f"{postgres_url.rsplit('/', 1)[0]}/{migrated_once}"

    with pytest.raises(psycopg.OperationalError, match="not currently accepting connections"):
        psycopg.connect(copied).close()


def test_no_database_of_an_earlier_test_is_left(
    database_url: str, migrated_once: str, postgres_url: str
) -> None:
    """A test's database is dropped when the test is over. The tests above have had
    theirs: what the run's own server holds is this test's and the one the tests copy."""
    if os.environ.get("ACTIO_TEST_POSTGRES_URL"):
        pytest.skip("a server given by its address may hold the databases of other runs")
    with psycopg.connect(postgres_url) as server:
        of_tests = server.execute(r"SELECT datname FROM pg_database WHERE datname LIKE 'test\_%'")
        names = {name for (name,) in of_tests}

    assert names == {database_url.rsplit("/", 1)[1], migrated_once}


class LeftSigningIn:
    """A connection to the server left in the middle of signing in, as a task leaves one
    that was cancelled while it made it: its startup packet sent, the server's request for
    the password's proof read, and nothing answered. It holds itself, so nothing closes it
    but the garbage collector."""

    def __init__(self, postgres_url: str) -> None:
        server = conninfo_to_dict(postgres_url)
        # An address may leave out its port, as one a developer brings may.
        at = (str(server.get("host", "localhost")), int(str(server.get("port", 5432))))
        self._socket = socket.create_connection(at)
        self._socket.settimeout(10)
        named = b"".join(
            key + b"\0" + str(server[name]).encode() + b"\0"
            for key, name in ((b"user", "user"), (b"database", "dbname"))
        )
        packet = struct.pack("!I", 3 << 16) + named + b"\0"  # the protocol's version 3.0
        self._socket.sendall(struct.pack("!I", len(packet) + 4) + packet)
        answered = b""
        while len(answered) < 9 and (more := self._socket.recv(9 - len(answered))):
            answered += more
        # An authentication request, 'R', its length, and what it asks for: 0 is nothing.
        self.asked_for_a_proof = answered[:1] == b"R" and answered[5:] != bytes(4)
        """Whether the server asked for one: a server that trusts its clients has taken
        the connection by now, and nobody is left signing in."""
        self._itself = self

    def __del__(self) -> None:
        self._socket.close()


def one_left_signing_in(postgres_url: str) -> None:
    """Leave a connection to the server in the middle of signing in, held by nothing but
    itself: the test is skipped where the server asks its clients for no proof."""
    if not LeftSigningIn(postgres_url).asked_for_a_proof:
        pytest.skip("this server asks its clients for no proof: none is left signing in")


@contextmanager
def nothing_else_collects() -> Iterator[None]:
    """The collector's own runs off for a while, so that a connection left signing in is
    closed by the fixture's collection, and by no other."""
    collects_by_itself = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if collects_by_itself:
            gc.enable()


DROPPED_WITHIN_S = 10
"""Far more than a held-up drop takes once the garbage is collected, a third of a second,
and far less than the server's minute for signing in."""


def test_a_database_is_dropped_though_a_connection_was_left_in_the_middle_of_signing_in(
    postgres_url: str,
) -> None:
    """Postgres holds a drop until every backend has accepted a barrier, and one whose
    client is in the middle of signing in accepts none for a minute. Once a drop is held
    up, the fixture collects the garbage, which closes such a connection of this process
    (`_drop` in conftest.py). Nothing else collects here meanwhile, so that it is the
    fixture's doing."""
    with nothing_else_collects():
        began = time.monotonic()
        with _database(postgres_url):
            one_left_signing_in(postgres_url)
        took = time.monotonic() - began

    assert took < DROPPED_WITHIN_S


def test_a_drop_held_up_past_its_bound_fails_its_test_and_says_what_to_look_for(
    postgres_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bound is half a minute, which only a drop held up for the server's whole
    minute passes. Made shorter here than the fixture waits before it collects: the
    database is dropped all the same, and then its test fails, in the fixture's words."""
    monkeypatch.setattr(sys.modules[_database.__module__], "STALLED_AFTER_S", HELD_UP_AFTER_S / 2)

    with (
        nothing_else_collects(),
        pytest.raises(pytest.fail.Exception, match=r"took \d+ s to drop.*signing"),
        _database(postgres_url) as url,
    ):
        one_left_signing_in(postgres_url)

    with psycopg.connect(postgres_url) as server:
        left = server.execute(
            "SELECT count(*) FROM pg_database WHERE datname = %s", [url.rsplit("/", 1)[1]]
        ).fetchone()
    assert left == (0,)
