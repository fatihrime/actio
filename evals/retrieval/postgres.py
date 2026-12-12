"""The Postgres a run is scored on: the server `--postgres` names, or else a throwaway
container of the image `compose.yaml` pins, as the tests' own (the root `conftest.py`),
published on 127.0.0.1 alone, its data in memory, and removed at the end whatever
happened. On either, a database of the run's own, migrated as the API's is
(`actio.core.schema.upgrade`), and dropped at the end.
"""

import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

import psycopg
from evals.retrieval.stopping import held_back
from psycopg import sql
from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

from actio.core import schema

COMPOSE = Path(__file__).resolve().parents[2] / "compose.yaml"
IMAGE = "pgvector/pgvector"
NAMED = "retrieval-eval-"
"""How a throwaway container's name begins: the rest is random, chosen before it is run,
so that it is removed by its name whatever happened to its start."""
ANSWERS_WITHIN_S = 30.0
"""How long a throwaway container is given to answer."""
DOCKER_S = 60.0
"""How long a command of Docker's is given, but the one that starts the container."""
STARTED_WITHIN_S = 600.0
"""How long the command that starts the container is given: it pulls the image first,
when this machine hasn't got it."""
CONNECT_S = 5


class PostgresError(Exception):
    """A Postgres that can't be had: one line that says why."""


@dataclass(frozen=True, slots=True)
class Throwaway:
    """A throwaway container's Postgres: its address, with a password of the run's own,
    and the container's name."""

    url: str
    container: str


def pinned_image() -> str:
    """The Postgres image `compose.yaml` pins, by its digest."""
    found = re.search(
        rf"image: ({re.escape(IMAGE)}:\S+@sha256:[0-9a-f]{{64}})", COMPOSE.read_text()
    )
    if found is None:
        raise PostgresError(f"compose.yaml pins no {IMAGE} image by its digest")
    return found.group(1)


def docker_of(environ: Mapping[str, str]) -> str:
    """Docker's command on the PATH of `environ`, once its daemon has answered."""
    docker = shutil.which("docker", path=environ.get("PATH", os.defpath))
    if docker is None:
        raise PostgresError(
            "No Postgres to score on: Docker isn't installed, and no --postgres URL names a server."
        )
    try:
        answered = subprocess.run(  # noqa: S603 - Docker's own command, with arguments of ours
            [docker, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            timeout=DOCKER_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        answered = None
    if answered is None or answered.returncode != 0:
        raise PostgresError(
            "No Postgres to score on: Docker doesn't answer, and no --postgres URL names a"
            " server. Start Docker, or name a server."
        )
    return docker


@contextmanager
def throwaway(docker: str) -> Iterator[Throwaway]:
    """A throwaway container of the pinned image, there until the block is left, however
    it is left: published on 127.0.0.1 alone, at a port Docker chooses, its data in
    memory, its password the run's own, and waited for until it answers,
    `ANSWERS_WITHIN_S` at the most."""
    name = f"{NAMED}{secrets.token_hex(6)}"
    password = secrets.token_hex(16)
    try:
        _docker(
            docker,
            "run",
            "--detach",
            "--rm",
            "--name",
            name,
            "--publish",
            "127.0.0.1::5432",
            "--tmpfs",
            "/var/lib/postgresql/data",
            "--env",
            "POSTGRES_USER=actio",
            "--env",
            f"POSTGRES_PASSWORD={password}",
            "--env",
            "POSTGRES_DB=actio",
            pinned_image(),
            "postgres",
            "-c",
            "fsync=off",
            "-c",
            "synchronous_commit=off",
            "-c",
            "full_page_writes=off",
            within_s=STARTED_WITHIN_S,
        )
        address = _docker(docker, "port", name, "5432/tcp").splitlines()[0]
        url = f"postgresql://actio:{password}@{address}/actio"
        deadline = time.monotonic() + ANSWERS_WITHIN_S
        while True:
            try:
                psycopg.connect(url, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise PostgresError(
                        f"The throwaway Postgres didn't answer within {ANSWERS_WITHIN_S:g} s."
                    ) from None
                time.sleep(0.1)
        yield Throwaway(url, name)
    finally:
        # Held back, so that a signal can't leave the container behind: removed by its
        # name, which is there whether or not its start was seen to end.
        with held_back(), suppress(subprocess.TimeoutExpired):
            subprocess.run(  # noqa: S603 - Docker's own command, with arguments of ours
                [docker, "rm", "--force", name], capture_output=True, timeout=DOCKER_S, check=False
            )


def _docker(docker: str, *arguments: str, within_s: float = DOCKER_S) -> str:
    """What a command of Docker's printed, or the failure its one line is."""
    try:
        done = subprocess.run(  # noqa: S603 - Docker's own command, with arguments of ours
            [docker, *arguments], capture_output=True, text=True, timeout=within_s, check=False
        )
    except subprocess.TimeoutExpired:
        raise PostgresError(f"docker {arguments[0]} didn't end within {within_s:g} s") from None
    if done.returncode != 0:
        said = " ".join(done.stderr.split()) or f"status {done.returncode}"
        raise PostgresError(f"docker {arguments[0]} failed: {said}")
    return done.stdout.strip()


@contextmanager
def database_on(server_url: str) -> Iterator[str]:
    """A new database on the server `server_url`, with every migration applied, there
    until the block is left: its address."""
    name = f"retrieval_eval_{uuid.uuid4().hex}"
    try:
        url = make_url(server_url).set(database=name).render_as_string(hide_password=False)
    except ArgumentError:
        # Not said: an address may hold a password.
        raise PostgresError("The Postgres address can't be read as one.") from None
    try:
        with psycopg.connect(server_url, autocommit=True, connect_timeout=CONNECT_S) as server:
            server.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    except psycopg.Error as error:
        raise PostgresError(
            f"No database could be made on the server: {_said(error, server_url)}"
        ) from None
    try:
        try:
            schema.upgrade(url)
        except SQLAlchemyError as error:
            raise PostgresError(f"The database couldn't be migrated: {_said(error, url)}") from None
        yield url
    except BaseException:
        # What ended the run is what is said: a drop that fails after it adds nothing,
        # and would be said in its place.
        with held_back(), suppress(psycopg.Error):
            _drop(server_url, name)
        raise
    with held_back():
        try:
            _drop(server_url, name)
        except psycopg.Error as error:
            raise PostgresError(
                f"The database {name} couldn't be dropped: {_said(error, server_url)}"
            ) from None


def _drop(server_url: str, name: str) -> None:
    """Drops the database `name` on the server, whoever is connected to it."""
    with psycopg.connect(server_url, autocommit=True, connect_timeout=CONNECT_S) as server:
        server.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def _said(error: Exception, address: str) -> str:
    """An error's first line, with its kind, and without the address it was raised for,
    nor that address's password: libpq quotes the whole of an address it can't read,
    `missing "=" after "postgresql+psycopg://user:password@…" in connection info string`."""
    said = str(error).strip().splitlines()
    if not said:
        return type(error).__name__
    line = said[0].replace(address, "the address")
    with suppress(ArgumentError):
        password = make_url(address).password
        if password:
            line = line.replace(password, "…")
    return f"{type(error).__name__}: {line}"
