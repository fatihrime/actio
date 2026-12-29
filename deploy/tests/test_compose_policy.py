"""Security rules for the containers, checked on the configuration Compose resolves.

compose.yaml is the production-shaped stack behind `make up`, and must follow every
rule. compose.dev.yaml, the overlay behind `make dev`, publishes the data services'
ports, and the web search's, for the native processes, so it is held to the rule that
matters there: those ports listen on 127.0.0.1 only. compose.e2e.yaml, the overlay
behind `make e2e`, adds a fake model as one more container: the stack it makes is held
to every rule again, so what the end-to-end tests drive is locked down like what people
run. compose.demo.yaml, the overlay of a public installation, changes the restart policies
and the limits of `LOWERED` alone, so what it makes follows every other rule as
compose.yaml does.
"""

import fnmatch
import json
import os
import re
import subprocess
from collections.abc import Iterable, Mapping
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi.routing import APIRoute

from actio import catalog
from actio.api import (
    anthropic_format,
    documents,
    openai_format,
    problems,
    turns,
    ui_stream,
    whatsapp,
)
from actio.api import body as bodies
from actio.api.turns import MAX_QUESTION_CHARS
from actio.channels.replies import LAST_SENDS_S, PART_AT_MOST
from actio.channels.whatsapp import BODY_AT_MOST
from actio.chat.running import GRACE, LAST_WORDS
from actio.cli import KEEPS_A_CONNECTION_S, WAITS_FOR_REQUESTS_S
from actio.core import alive, jobs
from actio.knowledge.documents import MAX_BYTES

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILES = [
    "apps/api/Dockerfile",
    "apps/web/Dockerfile",
    "deploy/caddy/Dockerfile",
    "packages/fakellm/Dockerfile",
]
DATA_SERVICES = ["postgres", "valkey"]
# Containers that do one thing and exit. Listed by name on purpose: adding one here is
# a decision, because a job is exempt from the health check rule.
ONE_SHOT_JOBS = {"migrate"}


def resolved_config(*files: str) -> dict[str, Any]:
    """`docker compose config` for these files, with placeholder passwords."""
    command = ["docker", "compose", "--env-file", ".env.example"]
    for name in files:
        command += ["--file", name]
    env = os.environ | {"POSTGRES_PASSWORD": "placeholder", "VALKEY_PASSWORD": "placeholder"}
    # The docker CLI, with arguments fixed by this file.
    result = subprocess.run(  # noqa: S603
        [*command, "config", "--format", "json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    config: dict[str, Any] = json.loads(result.stdout)
    return config


@pytest.fixture(scope="module")
def stack() -> dict[str, Any]:
    return resolved_config("compose.yaml")


def test_only_caddy_publishes_ports_and_only_on_localhost(stack: dict[str, Any]) -> None:
    published = {name: svc["ports"] for name, svc in stack["services"].items() if svc.get("ports")}

    assert list(published) == ["caddy"]
    assert {port["host_ip"] for port in published["caddy"]} == {"127.0.0.1"}


def test_pulled_images_are_pinned_by_digest(stack: dict[str, Any]) -> None:
    unpinned = [
        name
        for name, svc in stack["services"].items()
        if "build" not in svc and "@sha256:" not in svc["image"]
    ]

    assert unpinned == []


@pytest.mark.parametrize("dockerfile", DOCKERFILES)
def test_built_images_start_from_bases_pinned_by_digest(dockerfile: str) -> None:
    bases = re.findall(r"^FROM\s+(\S+)", (ROOT / dockerfile).read_text(), flags=re.MULTILINE)

    assert bases
    assert [image for image in bases if "@sha256:" not in image] == []


@pytest.mark.parametrize("service", DATA_SERVICES)
def test_data_services_sit_only_on_internal_networks(stack: dict[str, Any], service: str) -> None:
    internal = {name for name, network in stack["networks"].items() if network.get("internal")}

    assert set(stack["services"][service]["networks"]) <= internal


def test_every_container_is_locked_down(stack: dict[str, Any]) -> None:
    problems = [
        f"{name}: {problem}"
        for name, svc in stack["services"].items()
        for problem in hardening_problems(svc, is_job=name in ONE_SHOT_JOBS)
    ]

    assert problems == []


def hardening_problems(svc: dict[str, Any], *, is_job: bool = False) -> list[str]:
    failed = {
        "runs as root": svc.get("user", "root") in {"", "root", "0", "0:0"},
        "has a writable root filesystem": svc.get("read_only") is not True,
        "keeps Linux capabilities": svc.get("cap_drop") != ["ALL"],
        "can gain new privileges": "no-new-privileges:true" not in svc.get("security_opt", []),
        "has no memory limit": not svc.get("mem_limit"),
        # A job exits when it is done, so there is nothing to probe: see ADR 0008.
        "has no health check": not is_job and "test" not in svc.get("healthcheck", {}),
    }
    return [problem for problem, is_failed in failed.items() if is_failed]


@pytest.mark.parametrize("job", sorted(ONE_SHOT_JOBS))
def test_a_job_runs_once_and_something_waits_for_it_to_succeed(
    stack: dict[str, Any], job: str
) -> None:
    """The exemption from health checks is only for containers that are really jobs."""
    assert stack["services"][job]["restart"] == "no"
    waiting = [
        name
        for name, svc in stack["services"].items()
        if svc.get("depends_on", {}).get(job, {}).get("condition")
        == "service_completed_successfully"
    ]
    assert waiting, f"nothing waits for {job} to succeed"


def test_the_api_starts_only_after_the_schema_is_migrated(stack: dict[str, Any]) -> None:
    depends_on = stack["services"]["api"]["depends_on"]

    assert depends_on["migrate"]["condition"] == "service_completed_successfully"
    assert stack["services"]["migrate"]["depends_on"]["postgres"]["condition"] == "service_healthy"


def test_the_migration_job_cannot_be_reached_or_reach_out(stack: dict[str, Any]) -> None:
    internal = {name for name, network in stack["networks"].items() if network.get("internal")}

    assert set(stack["services"]["migrate"]["networks"]) <= internal


def test_the_worker_starts_only_after_the_schema_is_migrated(stack: dict[str, Any]) -> None:
    """It checks the schema itself too, and ends with one line when it isn't the one it
    expects. Waiting for the migration means it never has to."""
    depends_on = stack["services"]["worker"]["depends_on"]

    assert depends_on["migrate"]["condition"] == "service_completed_successfully"


def test_the_worker_cannot_be_reached_and_its_one_way_out_is_to_the_models_servers(
    stack: dict[str, Any],
) -> None:
    """It serves nothing: it publishes no port, the rule for every container above, and
    it isn't on `edge`, beside Caddy and the web app. It needs the data services, on
    `backend`, which has no route out, and, for a conversation's title, the models'
    servers, such as Ollama on the machine itself: `models` is its one way out, and one
    of the API's two. See ADR 0024, revisions of 2026-11-20 and of 2026-12-29."""
    networks = stack["networks"]
    worker = stack["services"]["worker"]
    on_the_way_out = {
        name for name, svc in stack["services"].items() if "models" in svc["networks"]
    }

    assert set(worker["networks"]) == {"backend", "models"}
    assert not worker.get("ports")
    assert networks["backend"].get("internal") is True
    assert not networks["models"].get("internal")
    assert on_the_way_out == {"api", "worker"}


def test_the_worker_reads_the_models_file_where_the_api_does(stack: dict[str, Any]) -> None:
    """One job asks a model for a conversation's title. The worker finds the models on
    offer in the same folder as the API, mounted the same way, read-only: the two can't
    offer different models. Where that folder lands, and that it is read-only, is held
    for the API below."""
    assert stack["services"]["worker"]["volumes"] == stack["services"]["api"]["volumes"]


def test_only_the_worker_is_started_again_and_only_when_it_failed(stack: dict[str, Any]) -> None:
    """The worker ends when it can't go on, such as 30 seconds after it lost its
    database, with a status that says so. Docker then starts it again, and only then:
    not after it ended well because it was told to stop.

    `on-failure`, and not `always` or `unless-stopped`: those two bring a container
    back whenever Docker itself starts again. Nothing else of the stack comes back
    then, and a worker alone would wait for a database that isn't there. With
    `on-failure` Docker brings back only a container whose last end was a failure, and
    the worker ends well when Docker stops it (both measured: ADR 0024).

    Every other service has no policy: the API is built to stay up without its database,
    and to say so at `/api/readyz`; a job runs once. See ADR 0024."""
    restarting = {
        name: svc["restart"]
        for name, svc in stack["services"].items()
        if svc.get("restart", "no") != "no"
    }

    assert restarting == {"worker": "on-failure"}


def test_the_worker_is_given_the_time_it_takes_to_finish_the_job_in_hand(
    stack: dict[str, Any],
) -> None:
    """Told to stop, the worker gives the job in hand `jobs.SHUTDOWN_GRACE_S` to finish,
    then cuts it off, takes itself off the queue's list of workers and closes its
    connections. Docker kills the container after `stop_grace_period`, ten seconds
    unless the file says otherwise: longer than the grace, with room for what follows
    it, which takes a fraction of a second while the database answers.

    And an init process stands in front of it: a stop that comes before Python listens
    for it, in its first half second, still ends it at once. See ADR 0024."""
    worker = stack["services"]["worker"]
    room_after_the_grace = timedelta(seconds=5)

    assert timedelta(seconds=jobs.SHUTDOWN_GRACE_S) + room_after_the_grace <= docker_waits(worker)
    assert worker["init"] is True


def test_the_worker_is_healthy_while_it_touches_a_file_on_its_tmpfs(
    stack: dict[str, Any],
) -> None:
    """It has no port to probe. While it works it touches the file it is told of, and
    its health check says whether it did so lately (`actio.core.alive`). Its root
    filesystem is read-only, so the file is on a tmpfs of its own."""
    worker = stack["services"]["worker"]
    alive_file = PurePosixPath(worker["environment"][alive.VARIABLE])
    in_memory = [PurePosixPath(mount.split(":")[0]) for mount in worker["tmpfs"]]

    assert worker["healthcheck"]["test"] == ["CMD", "python", "-m", "actio.core.alive"]
    assert any(mount in alive_file.parents for mount in in_memory)


def test_a_client_cannot_choose_the_address_it_is_counted_under(stack: dict[str, Any]) -> None:
    """Rate limits count per client address, which the API reads from `X-Forwarded-For`.

    Here the API trusts that header from whoever reaches it, and takes the first address
    in it. That is sound only because of two other facts, so all three are held together:

    - no client reaches the API but through Caddy: it publishes no port (checked above),
      and shares the network clients come in by, `edge`, with Caddy and the web app
      alone. Its other networks hold the stack's own containers: the data services and
      the worker, and SearXNG, another project's program with a way out of its own,
      which could ask the API directly and name any address if it were taken over (ADR
      0070, "Known, and left");
    - Caddy writes the header itself, as one address, `{client_ip}`, and never hands on the
      list it was sent, whose first address a client may have written.

    That one address is the connection's, unless it comes from a proxy that
    `ACTIO_TRUSTED_PROXIES` names, in `.env`: empty by default, so nobody's word is taken.
    With a proxy named, Caddy reads the header it was sent `strict`, from its end, where
    that proxy wrote the client's address, and not from its start. What the API is told is
    held in `test_proxy.py`. See ADR 0011, revision of 2026-12-24.
    """
    api = stack["services"]["api"]
    caddyfile = without_comments((ROOT / "deploy/caddy/Caddyfile").read_text())
    options = caddy_block(caddyfile, "{")  # the file's first block, the global options
    to_the_api = caddy_block(caddyfile, "reverse_proxy {$ACTIO_API_UPSTREAM} {")
    sharing_a_network = {
        name
        for name, svc in stack["services"].items()
        if name not in ONE_SHOT_JOBS and set(svc["networks"]) & {"edge"}
    }

    def trusted(given: dict[str, str]) -> str:
        config = shell_config("compose.yaml", names=["ACTIO_TRUSTED_PROXIES"], given=given)
        value: str = config["services"]["caddy"]["environment"]["ACTIO_TRUSTED_PROXIES"]
        return value

    assert api["environment"]["ACTIO_FORWARDED_ALLOW_IPS"] == "*"
    assert caddy_directives(caddy_block(options, "servers {")) == [
        ["trusted_proxies", "static", "{$ACTIO_TRUSTED_PROXIES}"],
        ["trusted_proxies_strict"],
        ["timeouts"],
    ]
    assert [said for said in caddy_directives(to_the_api) if said[0] == "header_up"] == [
        ["header_up", "X-Forwarded-For", "{client_ip}"]
    ]
    assert trusted({}) == ""
    assert trusted({"ACTIO_TRUSTED_PROXIES": "private_ranges"}) == "private_ranges"
    assert sharing_a_network == {"caddy", "web", "api"}


@pytest.mark.parametrize(
    "limit",
    [
        "ACTIO_LIMIT_GUESTS_PER_ADDRESS",
        "ACTIO_LIMIT_GUESTS_PER_CHANNEL",
        "ACTIO_LIMIT_SIGNUPS_PER_ADDRESS",
        "ACTIO_LIMIT_LOGINS_PER_ADDRESS",
        "ACTIO_LIMIT_LOGINS_PER_EMAIL",
        "ACTIO_LIMIT_TURNS_PER_USER",
        "ACTIO_LIMIT_WARM_UPS_PER_USER",
        "ACTIO_LIMIT_UPLOADS_PER_USER",
    ],
)
def test_a_rate_limit_set_in_env_reaches_the_api(limit: str) -> None:
    """compose.yaml names each setting it passes on, so a new one is easy to forget."""
    env = os.environ | {"POSTGRES_PASSWORD": "placeholder", "VALKEY_PASSWORD": "placeholder"}
    command = ["docker", "compose", "--env-file", ".env.example", "--file", "compose.yaml"]

    def api_environment(**extra: str) -> dict[str, str | None]:
        result = subprocess.run(  # noqa: S603 - the docker CLI, with arguments fixed here
            [*command, "config", "--format", "json"],
            cwd=ROOT,
            env=env | extra,
            capture_output=True,
            text=True,
            check=True,
        )
        environment: dict[str, str | None] = json.loads(result.stdout)["services"]["api"][
            "environment"
        ]
        return environment

    assert api_environment(**{limit: "3/day"})[limit] == "3/day"
    assert api_environment()[limit] is None  # left out: the API's own default applies


CLOUD_KEYS = ["GROQ_API_KEY", "GEMINI_API_KEY"]


@pytest.mark.parametrize("key", CLOUD_KEYS)
@pytest.mark.parametrize("service", ["api", "worker"])
def test_a_cloud_providers_key_set_in_env_reaches_the_api_and_the_worker(
    service: str, key: str
) -> None:
    """A models file names the variable a provider's key is in, and the API and the
    worker each build the providers' clients from it: the worker asks a model for a
    conversation's title. One that isn't set is left out, and a models file that needs
    it stops the two from starting, with a line that says so."""
    env = os.environ | {"POSTGRES_PASSWORD": "placeholder", "VALKEY_PASSWORD": "placeholder"}
    for name in CLOUD_KEYS:  # a developer's shell may export them
        env.pop(name, None)
    command = ["docker", "compose", "--env-file", ".env.example", "--file", "compose.yaml"]

    def environment(**extra: str) -> dict[str, str | None]:
        result = subprocess.run(  # noqa: S603 - the docker CLI, with arguments fixed here
            [*command, "config", "--format", "json"],
            cwd=ROOT,
            env=env | extra,
            capture_output=True,
            text=True,
            check=True,
        )
        found: dict[str, str | None] = json.loads(result.stdout)["services"][service]["environment"]
        return found

    assert environment(**{key: "a-made-up-key"})[key] == "a-made-up-key"
    assert environment()[key] is None  # left out


def shell_config(
    *files: str, names: Iterable[str], given: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """`docker compose config` for these files, with the variables `names` in the shell
    as `given` gives them, and never otherwise: a developer's shell may export them."""
    env = os.environ | {"POSTGRES_PASSWORD": "placeholder", "VALKEY_PASSWORD": "placeholder"}
    for name in names:
        env.pop(name, None)
    env |= given or {}
    command = ["docker", "compose", "--env-file", ".env.example"]
    for name in files:
        command += ["--file", name]
    result = subprocess.run(  # noqa: S603 - the docker CLI, with arguments fixed here
        [*command, "config", "--format", "json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    config: dict[str, Any] = json.loads(result.stdout)
    return config


def test_the_telegram_bots_token_reaches_the_api_alone_and_never_the_e2e_stacks() -> None:
    """Whoever has the token is the bot: the API's process alone polls with it, and the
    worker, the web app and the migration job are not given it, by any name. The end-to-
    end stack sets it empty whatever the shell holds: a stack that polled with a real
    token would take the real bot's messages. And `make dev` gives the native API the
    same, from `.env`."""
    token = "1234567:a-made-up-token"
    names, shell = ["TELEGRAM_BOT_TOKEN"], {"TELEGRAM_BOT_TOKEN": token}
    given = shell_config("compose.yaml", names=names, given=shell)
    none = shell_config("compose.yaml", names=names)
    e2e = shell_config("compose.yaml", "compose.e2e.yaml", names=names, given=shell)
    script = (ROOT / "scripts" / "with-dev-env.sh").read_text()

    assert given["services"]["api"]["environment"]["ACTIO_TELEGRAM_BOT_TOKEN"] == token
    assert none["services"]["api"]["environment"]["ACTIO_TELEGRAM_BOT_TOKEN"] == ""
    assert e2e["services"]["api"]["environment"]["ACTIO_TELEGRAM_BOT_TOKEN"] == ""
    for config in (given, e2e):
        for name, service in config["services"].items():
            if name == "api":
                continue
            environment = service.get("environment") or {}
            assert not [key for key in environment if "TELEGRAM" in key], name
            assert token not in json.dumps(service), name
    assert token not in json.dumps(e2e["services"]["api"])
    assert re.findall(r"^export ACTIO_TELEGRAM_BOT_TOKEN=.*$", script, re.M) == [
        'export ACTIO_TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN:-}"'
    ]


WHATSAPP = {
    "WHATSAPP_ACCESS_TOKEN": "a-made-up-access-token",
    "WHATSAPP_PHONE_NUMBER_ID": "123456789012345",
    "WHATSAPP_APP_SECRET": "a-made-up-app-secret",
    "WHATSAPP_VERIFY_TOKEN": "a-made-up-verify-token",
    "WHATSAPP_API_URL": "http://host.docker.internal:8098",
}
"""The WhatsApp number's four settings, and the address its texts are sent to in the place
of Meta's, by their names in `.env`, with made-up values."""


def test_the_whatsapp_numbers_settings_reach_the_api_alone_and_never_the_e2e_stacks() -> None:
    """Whoever has the access token writes as the number, and the app's secret signs what
    Meta delivers: the API's process alone is given the four, and the worker, the web app
    and the migration job none of them, by any name; and so is the fifth, the address the
    number's texts and the token go to in the place of Meta's. The end-to-end stack sets
    the five empty whatever the shell holds, which turns the channel off: a stack with the
    real number's token would send it messages. And `make dev` gives the native API the
    same, from `.env`."""
    given = shell_config("compose.yaml", names=WHATSAPP, given=WHATSAPP)
    none = shell_config("compose.yaml", names=WHATSAPP)
    e2e = shell_config("compose.yaml", "compose.e2e.yaml", names=WHATSAPP, given=WHATSAPP)
    script = (ROOT / "scripts" / "with-dev-env.sh").read_text()

    def api(config: dict[str, Any]) -> dict[str, str]:
        found: dict[str, str] = config["services"]["api"]["environment"]
        return {name: value for name, value in found.items() if "WHATSAPP" in name}

    assert api(given) == {f"ACTIO_{name}": value for name, value in WHATSAPP.items()}
    assert api(none) == api(e2e) == {f"ACTIO_{name}": "" for name in WHATSAPP}
    for config in (given, e2e):
        for name, service in config["services"].items():
            if name == "api":
                continue
            environment = service.get("environment") or {}
            assert not [key for key in environment if "WHATSAPP" in key], name
            for value in WHATSAPP.values():
                assert value not in json.dumps(service), name
    for value in WHATSAPP.values():
        assert value not in json.dumps(e2e["services"]["api"])
    assert re.findall(r"^export ACTIO_WHATSAPP_.*$", script, re.M) == [
        f'export ACTIO_{name}="${{{name}:-}}"' for name in WHATSAPP
    ]


def test_the_api_is_given_the_time_it_takes_to_end_its_answers(stack: dict[str, Any]) -> None:
    """Told to stop, the API doesn't drop the answers that are being written. It gives
    them a moment to finish, then halts what is left and records it as interrupted,
    while their readers are still connected. Three waits have to fit inside each other
    for that:

    - the answers' own: `GRACE`, and `LAST_WORDS` to record them;
    - the web server's, for the requests it is answering, readers among them. Longer
      than the first, or a reader is cut off before the answer has ended;
    - Docker's, `stop_grace_period`, after which it kills the container: ten seconds
      unless the file says otherwise. Longer than the second, one more recording and the
      channels' last sends, `LAST_SENDS_S`, or a turn is left `running` with what it had
      written lost.

    See ADR 0022, and ADR 0077 for the last sends."""
    answers_take = GRACE + LAST_WORDS
    server_waits = timedelta(seconds=WAITS_FOR_REQUESTS_S)
    last_sends = timedelta(seconds=LAST_SENDS_S)

    assert answers_take < server_waits
    assert server_waits + LAST_WORDS + last_sends < docker_waits(stack["services"]["api"])


def docker_waits(svc: dict[str, Any]) -> timedelta:
    """How long Docker waits for a container it told to stop, before it kills it."""
    written = re.fullmatch(r"(?:(\d+)m)?(?:(\d+)s)?", svc["stop_grace_period"])
    assert written is not None, "written as minutes and seconds, such as 35s or 1m5s"
    return timedelta(minutes=int(written[1] or 0), seconds=int(written[2] or 0))


CADDY_SIZES = {"B": 1, "KB": 1000, "KiB": 1024, "MB": 1000**2, "MiB": 1024**2}
"""What a size in the Caddyfile means, in bytes: Caddy reads `MB` as a million."""


def caddy_block(caddyfile: str, opening: str) -> str:
    """What is inside the block of the Caddyfile that starts with `opening`, up to the
    brace that closes it."""
    start = caddyfile.index(opening) + len(opening)
    depth = 1
    for at in range(start, len(caddyfile)):
        depth += {"{": 1, "}": -1}.get(caddyfile[at], 0)
        if depth == 0:
            return caddyfile[start:at]
    raise AssertionError(f"{opening!r} is never closed")


def without_comments(caddyfile: str) -> str:
    """The Caddyfile without its comments. Caddy takes a `#` that begins a word for the
    start of one, which lasts to the end of its line."""
    return "\n".join(re.sub(r"(?:^|\s)#.*", "", line) for line in caddyfile.splitlines())


def caddy_directives(block: str) -> list[list[str]]:
    """The directives in a block that `caddy_block` gave, each as its words, without
    the brace that opens a block of its own, nor what is inside that. One directive a
    line, as the Caddyfile is written."""
    directives: list[list[str]] = []
    depth = 0
    for line in block.splitlines():
        if depth == 0 and line.split():
            directives.append([word for word in line.split() if word != "{"])
        depth += line.count("{") - line.count("}")
    return directives


def caddy_handles(block: str) -> dict[str, str]:
    """The `handle` blocks at the top of a block that `caddy_block` gave, in their order,
    each by its matcher, `""` for none, with what is inside it."""
    handles: dict[str, str] = {}
    depth = 0
    at = 0
    for line in block.splitlines(keepends=True):
        words = line.split()
        if depth == 0 and words[:1] == ["handle"]:
            matcher = "" if words[1] == "{" else words[1]
            assert matcher not in handles, f"two handle blocks of {matcher or 'no matcher'}"
            handles[matcher] = caddy_block(block[at:], line.strip())
        depth += line.count("{") - line.count("}")
        at += len(line)
    return handles


def caddy_duration(written: str) -> timedelta:
    """A duration as the Caddyfile writes one here: a whole number with `ms`, `s`, `m` or
    `h`, such as `2m`. Caddy reads other forms too, which this file doesn't use: anything
    else fails here, rather than be guessed at. So does a time of nothing, such as `0s`,
    which a server's time can't be held above: to the HTTP client the proxy is built on,
    it is no limit at all."""
    units = {
        "ms": timedelta(milliseconds=1),
        "s": timedelta(seconds=1),
        "m": timedelta(minutes=1),
        "h": timedelta(hours=1),
    }
    found = re.fullmatch(r"(\d+)(ms|s|m|h)", written)
    assert found is not None, f"{written!r}: a whole number with ms, s, m or h, such as 2m"
    assert int(found[1]) > 0, f"{written!r}: a time of nothing is no time said"
    return int(found[1]) * units[found[2]]


def gateway_matcher(caddyfile: str) -> tuple[str, str]:
    """What the proxy's matcher of the developer gateway's paths tests, a placeholder's
    name, and the text it tests the start of that against: its one definition, in the
    site's block, which the error routes inside the block use, an expression of the form
    `{placeholder}.startsWith("text")`."""
    site = without_comments(caddy_block(caddyfile, ":8080 {"))
    [expression] = re.findall(
        r"^\s*@gateway\s+expression\s+`([^`]*)`\s*$", site, flags=re.MULTILINE
    )
    found = re.fullmatch(r'\{([\w.]+)\}\.startsWith\(("(?:[^"\\]|\\.)*")\)', expression)
    assert found is not None, f'{expression!r}: of the form {{placeholder}}.startsWith("text")'
    return found[1], json.loads(found[2])


def messages_matcher(caddyfile: str) -> tuple[str, str]:
    """What the proxy's matcher of the gateway's messages' paths tests, a placeholder's
    name, and the path it holds that against: its one definition, in the site's block, an
    expression of the form `{placeholder} == "path" || {placeholder}.startsWith("path/")`,
    the same placeholder and the same path on both sides, so that it takes the path
    itself and every path below it, and nothing else."""
    site = without_comments(caddy_block(caddyfile, ":8080 {"))
    [expression] = re.findall(
        r"^\s*@messages\s+expression\s+`([^`]*)`\s*$", site, flags=re.MULTILINE
    )
    text = r'("(?:[^"\\]|\\.)*")'
    found = re.fullmatch(
        rf"\{{([\w.]+)\}} == {text} \|\| \{{([\w.]+)\}}\.startsWith\({text}\)", expression
    )
    assert found is not None, (
        f'{expression!r}: of the form {{placeholder}} == "path" ||'
        ' {placeholder}.startsWith("path/")'
    )
    placeholder, path = found[1], json.loads(found[2])
    assert (found[3], json.loads(found[4])) == (placeholder, f"{path}/")
    return placeholder, path


def body_matchers(caddyfile: str) -> dict[str, str]:
    """The proxy's three matchers a body's bound goes by, each by its name with its
    expression: `@upload`, `@long` and `@short`, their one definition each, in the site's
    block."""
    site = without_comments(caddy_block(caddyfile, ":8080 {"))
    found = re.findall(
        r"^\s*(@upload|@long|@short)\s+expression\s+`([^`]*)`\s*$", site, flags=re.MULTILINE
    )
    assert len(found) == len(dict(found)), "two definitions of one matcher"
    return dict(found)


def request_bodies(caddyfile: str) -> dict[str, int]:
    """The bounds the proxy holds a request's body to, by the matcher each is given, in
    bytes: every `request_body` of the Caddyfile, each inside the block that sends the
    API its routes, `handle @api`, and of the form `request_body @matcher { max_size N }`.
    """
    api_routes = without_comments(caddy_block(caddyfile, "handle @api {"))
    bounds = re.findall(r"request_body\s+(@\w+)\s*\{\s*max_size\s+(\d+)([KM]?i?B)\s*\}", api_routes)
    assert len(bounds) == without_comments(caddyfile).count("request_body")
    found = {matcher: int(number) * CADDY_SIZES[unit] for matcher, number, unit in bounds}
    assert len(found) == len(bounds), "two bounds for one matcher"
    return found


def test_the_proxy_takes_every_request_the_api_would_and_refuses_much_larger_ones() -> None:
    """The API reads a request's body whole before it can say that it is too large.
    So the proxy refuses a body over a size of its own, for the API's routes, first: a
    long one where the API takes long ones, and a short one everywhere else, but at a
    document's upload, which has a limit of its own (below).

    Each limit must let through every request the API takes there. The long one: the
    longest question, `MAX_QUESTION_CHARS` characters, and the rest of the request around
    it. A character takes at most twelve bytes in JSON: one beyond the first 65,536,
    written as two `\\u` escapes, as a client that escapes everything outside ASCII writes
    it (Python's `json.dumps` does). The API counts it as one character. And the
    WhatsApp webhook's longest delivery, `whatsapp.BODY_AT_MOST`. The short one: the
    inbox's longest answer, `PART_AT_MOST` UTF-16 code units, of at most six bytes each,
    one such escape; and the API counts no request of it among the large ones it takes in
    only so many of at once (`body.SMALL`).

    And the refusal is in the API's own form: a problem document, as every error of the
    API is, so that the page has words to show; on the developer gateway OpenAI's error,
    as every error there is, so that an SDK reads it, and on its messages' paths
    Anthropic's, chosen inside the gateway's, both with the same sentence but for the
    chat's advice; and where the short limit is, a problem document that says that one.
    The gateway's paths are told by the API's own rule, by an expression on the request's
    path: its text starts with `problems.GATEWAY`, read as the API's
    server reads it, percent-decoded and nothing else tidied; and its messages' paths so
    too, by `problems.MESSAGES` and the paths below it. Caddy's path matcher ignores the
    letters' case, merges doubled slashes and resolves dots before it matches, and took
    paths for the gateway's that the API doesn't. What the proxy answers, path by path,
    is `test_proxy.py`'s. See ADR 0023, with its revision of 2026-12-24, ADR 0034, with
    its revision of 2026-12-03, and ADR 0043."""
    room_for_the_rest = 64 * 1024  # ids, a model's name, a flag, 16 parts' keys: far less
    room_around_an_answer = 4 * 1024  # its one member's name, and white space: far less
    longest_character = len(json.dumps("\U0001f6b2")) - 2  # a bicycle: two escapes
    longest_unit = len(json.dumps("\u011f")) - 2  # a code unit of UTF-16: one escape
    caddyfile = (ROOT / "deploy/caddy/Caddyfile").read_text()
    bounds = request_bodies(caddyfile)
    refusal = without_comments(caddy_block(caddyfile, "handle_errors 413 {"))
    handled = caddy_handles(refusal)
    on_the_gateway = caddy_handles(handled["@gateway"])
    elsewhere = handled[""]
    [body] = re.findall(r"respond `(.+)` 413", elsewhere)
    problem = json.loads(body)
    [body_on_the_gateway] = re.findall(r"respond `(.+)` 413", on_the_gateway[""])
    error = json.loads(body_on_the_gateway)
    [body_on_the_messages] = re.findall(r"respond `(.+)` 413", on_the_gateway["@messages"])
    anthropics = json.loads(body_on_the_messages)
    [body_on_the_short] = re.findall(r"respond `(.+)` 413", handled["@short"])

    assert longest_character == 12
    assert bounds["@long"] >= longest_character * MAX_QUESTION_CHARS + room_for_the_rest
    assert bounds["@long"] >= BODY_AT_MOST
    assert longest_unit == 6
    assert bounds["@short"] >= longest_unit * PART_AT_MOST + room_around_an_answer
    assert bounds["@short"] <= bodies.SMALL
    # All on the API's routes: the web app's own routes are its own.
    assert set(bounds) == {"@upload", "@long", "@short"}
    assert len(re.findall(r"respond `", refusal)) == 5
    # A document's upload, then the gateway's paths, then the short ones, then every
    # other; and of the gateway's, its messages' first, then every other, nested so that
    # the order Caddy sorts them in is moot. No path is two of the first three.
    assert [" ".join(words) for words in caddy_directives(refusal)] == [
        "handle @upload",
        "handle @gateway",
        "handle @short",
        "handle",
    ]
    assert "header Content-Type application/problem+json" in handled["@short"]
    assert json.loads(body_on_the_short) == problem | {
        "detail": "This is too much to send at once: Actio takes at most"
        f" {bounds['@short'] // CADDY_SIZES['KB']} KB in this request."
    }
    assert [" ".join(words) for words in caddy_directives(handled["@gateway"])] == [
        "handle @messages",
        "handle",
    ]
    assert "header Content-Type application/problem+json" in elsewhere
    assert set(problem) == {"type", "title", "status", "detail"}
    assert (problem["type"], problem["status"]) == ("about:blank", 413)
    # The request's path, percent-decoded and nothing else tidied: `test_proxy.py` holds
    # that it is read as the API's server reads it.
    assert gateway_matcher(caddyfile) == ("http.request.uri.path", problems.GATEWAY)
    assert messages_matcher(caddyfile) == ("http.request.uri.path", problems.MESSAGES)
    assert "header Content-Type application/json" in on_the_gateway[""]
    assert error == {
        "error": {
            "message": error["error"]["message"],
            "type": openai_format.error_type(413),
            "param": None,
            "code": None,
        }
    }
    assert "header Content-Type application/json" in on_the_gateway["@messages"]
    assert anthropics == {
        "type": "error",
        "error": {"type": anthropic_format.error_type(413), "message": error["error"]["message"]},
    }
    assert (
        problem["detail"] == f"{error['error']['message']} Shorten the message, and send it again."
    )


def test_the_proxy_takes_a_document_as_large_as_the_api_does_at_the_uploads_path_alone() -> None:
    """A document's upload sends the file itself as its body, of `MAX_BYTES` at the most,
    which is more than any other request's 2 MB (above). So the proxy's bound on that
    path is the API's own, byte for byte, and its refusal there says the API's own words
    for it, as a problem document: neither can change without the other.

    The path is told by the API's own rule, by an expression on the request's path, read
    as the API's server reads it, percent-decoded and nothing else tidied, as the gateway's
    paths are: the route's own path, exactly. Caddy's path matcher ignores the letters'
    case, merges doubled slashes and resolves dots before it matches, and would give the
    larger bound to paths the API answers otherwise. The paths that take a long body are
    told so too: the gateway's, the WhatsApp webhook's, and a question's, by the very
    pattern the framework matches it by. Every other path the API is sent takes a short
    one, by the very opposite of the two: no path is two of the three, and none is none.
    What the proxy answers, spelling by spelling, is `test_proxy.py`'s. See ADR 0055, and
    ADR 0023, revision of 2026-12-24."""
    path = "{http.request.uri.path}"
    [question] = [
        re.sub(r"\(\?P<\w+>(.+?)\)", r"\1", route.path_regex.pattern)
        for route in turns.router.routes
        if isinstance(route, APIRoute) and route.name == "start_turn"
    ]
    upload_is = f'{path} == "{documents.PATH}"'
    long_is = (
        f'{path}.startsWith("{problems.GATEWAY}") || {path} == "{whatsapp.PATH}"'
        f' || {path}.matches("{question}")'
    )
    caddyfile = (ROOT / "deploy/caddy/Caddyfile").read_text()
    bounds = request_bodies(caddyfile)
    refusal = without_comments(caddy_block(caddyfile, "handle_errors 413 {"))
    upload = caddy_handles(refusal)["@upload"]
    [body] = re.findall(r"^\s*respond `(.+)` 413\s*$", upload, flags=re.MULTILINE)
    problem = json.loads(body)
    others = [words for words in caddy_directives(upload) if words[0] != "respond"]

    assert question == "^/api/conversations/[^/]+/turns$"
    assert body_matchers(caddyfile) == {
        "@upload": upload_is,
        "@long": long_is,
        "@short": f"!({upload_is} || {long_is})",
    }
    assert bounds["@upload"] == MAX_BYTES
    assert bounds["@short"] < bounds["@long"] < MAX_BYTES
    assert others == [["header", "Content-Type", problems.MEDIA_TYPE]]
    assert problem == {
        "type": "about:blank",
        "title": HTTPStatus(413).phrase,
        "status": 413,
        "detail": documents.TOO_LARGE,
    }
    # The words say the number: 10 MB, as Caddy reads `10MB`, a million bytes a MB.
    assert MAX_BYTES % CADDY_SIZES["MB"] == 0
    assert f"at most {MAX_BYTES // CADDY_SIZES['MB']} MB." in documents.TOO_LARGE


@pytest.mark.parametrize("status", [502, 504])
def test_the_proxys_own_502_and_504_are_in_the_form_of_the_surface_on_the_apis_routes_alone(
    status: int,
) -> None:
    """When the API doesn't answer, nothing listening at its port, its container gone, or
    a connection closed without a word, the proxy answers 502 itself, and 504 when a
    request's body takes too long to arrive. On the API's routes it does so in the API's
    own forms, so that an SDK and the page have words to read: on the gateway's paths
    OpenAI's error, and on its messages' paths Anthropic's, each with `type` by the API's
    own table, by the matchers the refusal of a body too large goes by (above), and on the
    other paths the API is sent a problem document, all three with the same sentence. All
    are chosen inside `@api`, the matcher that sends the API its routes, and nothing else
    is handled: so a page's path gets the status alone, with no body, whatever its text.
    By `@gateway` alone, a path the web app is sent whose text starts with `/v1/`, as
    `/v1/../chat` does, got OpenAI's error. And no header but the body's type: an SDK
    tries either twice more by itself, which is right while a server restarts. What the
    proxy answers is `test_proxy.py`'s. See ADR 0034, revision of 2026-12-03, ADR 0043,
    and for the 504 ADR 0005, revision of 2026-12-24."""
    caddyfile = (ROOT / "deploy/caddy/Caddyfile").read_text()
    site = without_comments(caddy_block(caddyfile, ":8080 {"))
    away = without_comments(caddy_block(caddyfile, f"handle_errors {status} {{"))
    to_the_api = caddy_handles(caddy_handles(away)["@api"])
    on_the_gateway = caddy_handles(to_the_api["@gateway"])

    def said(handled: str) -> tuple[list[list[str]], Any]:
        """A `handle`'s directives but its answer, and the body it answers with."""
        [body] = re.findall(rf"^\s*respond `(.+)` {status}\s*$", handled, flags=re.MULTILINE)
        others = [words for words in caddy_directives(handled) if words[0] != "respond"]
        return others, json.loads(body)

    messages_headers, anthropics = said(on_the_gateway["@messages"])
    gateways_headers, error = said(on_the_gateway[""])
    others_headers, problem = said(to_the_api[""])

    # What goes to the API, and nothing else: a page's path meets no `handle`.
    assert [" ".join(words) for words in caddy_directives(away)] == ["handle @api"]
    # Of that, the gateway's paths first, then every other; and of the gateway's, its
    # messages' first, then every other.
    assert [" ".join(words) for words in caddy_directives(caddy_handles(away)["@api"])] == [
        "handle @gateway",
        "handle",
    ]
    assert [" ".join(words) for words in caddy_directives(to_the_api["@gateway"])] == [
        "handle @messages",
        "handle",
    ]
    assert gateway_matcher(caddyfile) == ("http.request.uri.path", problems.GATEWAY)
    assert messages_matcher(caddyfile) == ("http.request.uri.path", problems.MESSAGES)
    # The one that sends the API its routes: Caddy takes no second definition of it.
    assert re.findall(r"^\s*@api\s+(.+?)\s*$", site, flags=re.MULTILINE) == ["path /api/* /v1/*"]
    assert messages_headers == [["header", "Content-Type", "application/json"]]
    assert gateways_headers == [["header", "Content-Type", "application/json"]]
    assert others_headers == [["header", "Content-Type", problems.MEDIA_TYPE]]
    assert anthropics == {
        "type": "error",
        "error": {
            "type": anthropic_format.error_type(status),
            "message": error["error"]["message"],
        },
    }
    assert error == {
        "error": {
            "message": error["error"]["message"],
            "type": openai_format.error_type(status),
            "param": None,
            "code": None,
        }
    }
    assert set(problem) == {"type", "title", "status", "detail"}
    assert (problem["type"], problem["title"], problem["status"]) == (
        "about:blank",
        HTTPStatus(status).phrase,
        status,
    )
    assert problem["detail"] == error["error"]["message"]


A_SLOW_LINE = 700_000
"""Bits a second: the slowest line a document of the largest size has to come through."""


def test_the_proxy_gives_a_request_two_minutes_to_arrive_and_a_document_fits_in_them() -> None:
    """A client that never finishes a request holds a connection of the proxy's for as long
    as the proxy lets it: 10 seconds for a header, and 2 minutes for all of a request.
    A document of `MAX_BYTES`, the largest there is, arrives in that on `A_SLOW_LINE`. What
    the proxy does at the end of each is `test_proxy.py`'s, which waits for shorter ones.
    See ADR 0005, revision of 2026-12-24."""
    caddyfile = without_comments((ROOT / "deploy/caddy/Caddyfile").read_text())
    options = caddy_block(caddyfile, "{")  # the file's first block, the global options
    limits = caddy_directives(caddy_block(caddy_block(options, "servers {"), "timeouts {"))
    said = {name: caddy_duration(limit) for name, limit in limits}

    assert said == {"read_header": timedelta(seconds=10), "read_body": timedelta(minutes=2)}
    assert timedelta(seconds=MAX_BYTES * 8 / A_SLOW_LINE) < said["read_body"]


A_REQUEST_COSTS = 430_000
"""Bytes: the most one request that is passed on was seen to take of the proxy's container,
one with nearly 500 header lines. It holds two open files, the client's connection and the
one to the API; one of ordinary headers and a long body took 110,000."""


def test_the_proxys_open_files_run_out_before_its_memory_does(stack: dict[str, Any]) -> None:
    """Nothing in the proxy bounds how many connections it takes, and each takes memory: a
    few thousand requests that are never finished had the kernel end it, and the whole site
    with it. Its container's open files bound them: out of files, it takes no new
    connection until one is closed. So that many requests have to fit in its memory, and a
    change to either number is a change to the other. The soft limit is the hard one, which
    Caddy would raise it to by itself. See ADR 0005, revision of 2026-12-24."""
    caddy = stack["services"]["caddy"]
    files = caddy["ulimits"]["nofile"]

    assert isinstance(files, int), "one number, the soft limit and the hard one"
    assert files // 2 * A_REQUEST_COSTS < int(caddy["mem_limit"])


def test_the_proxy_compresses_the_apis_json_and_never_an_answers_stream() -> None:
    """What the API answers as JSON goes out compressed, with gzip, to a client that
    takes it: a conversation, which the page reads whole, is about three times smaller.

    An answer's stream must stay as it is. Compressed, every event the proxy passes on
    at once costs gzip a few bytes, so a stream came out larger than it was, to a client
    that takes gzip alone; and each stream holds a compressor for as long as its answer
    is written, which took the proxy's memory to its limit with 80 answers at once
    (with zstd). Caddy's `encode` without a `match` of its own takes `text/*`, and so
    the stream. So the match takes a response by its `Content-Type`, takes JSON, and
    leaves out the stream's media type, bare and as the API sends it. It leaves out the
    API's errors too, problem documents, which are small and stay as they were.

    gzip alone: zstd made the JSON 5 to 6 % smaller, and held more of the proxy's memory.
    And on the API's routes alone: the web app's files are compressed by Next itself.
    See ADR 0004, revision of 2026-11-22."""
    caddyfile = without_comments((ROOT / "deploy/caddy/Caddyfile").read_text())
    api_routes = caddy_block(caddyfile, "handle @api {")
    openings = [
        line.rstrip() for line in re.findall(r"^[ \t]*encode\b.*", api_routes, flags=re.MULTILINE)
    ]

    # One, on the API's routes: the web app's own routes are its own.
    assert len(re.findall(r"(?<![\w-])encode(?![\w-])", caddyfile)) == 1
    assert len(openings) == 1, "the API's routes compress"
    [opening] = openings
    assert opening.endswith("{"), "with a match of its own: Caddy's own list takes text/*"
    encode = caddy_block(api_routes, opening)
    directives = caddy_directives(encode)
    formats = opening.split()[1:-1] + [
        words[0] for words in directives if words[0] not in {"match", "minimum_length"}
    ]
    assert formats == ["gzip"]
    assert [words for words in directives if words[0] == "match"] == [["match"]]
    conditions = caddy_directives(caddy_block(encode, "match {"))
    assert conditions
    assert all(
        len(words) == 3 and [words[0], words[1].lower()] == ["header", "content-type"]
        for words in conditions
    )
    types = [words[2] for words in conditions]

    def compressed(content_type: str) -> bool:
        # Caddy's header matcher takes a `*` at a value's start or end for anything, and
        # `fnmatch` reads such a pattern the same way: enough for these.
        return any(fnmatch.fnmatchcase(content_type, pattern) for pattern in types)

    assert compressed("application/json")  # what the API's JSON answers carry
    assert not compressed(ui_stream.MEDIA_TYPE)
    # As the API sends it: Starlette adds the charset to a text type.
    assert not compressed(f"{ui_stream.MEDIA_TYPE}; charset=utf-8")
    assert not compressed(problems.MEDIA_TYPE)


SERVERS_KEEP_LONGER_BY = timedelta(minutes=1)
"""How much longer, at the least, each server keeps a connection that nothing is asked on
than the proxy keeps one to it. A server counts from the moment its application wrote an
answer's last byte, the proxy from the moment it read it: so this is how late the proxy
may be in reading an answer's end, and a minute is far more than that takes."""


def test_the_proxy_closes_a_kept_connection_a_minute_before_its_server_would(
    stack: dict[str, Any], e2e: dict[str, Any]
) -> None:
    """The proxy keeps a connection to the API and to the web app for the next request,
    and closes one that nothing was asked on after its `keepalive`. Each server closes one
    after a time of its own. A request the proxy sends on a kept connection in the instant
    its server closes that connection gets no answer: one that may be repeated, as a GET,
    the proxy sends again by itself, on a new connection, and any other, as a POST, is a
    502 of the proxy's own, with nothing in either log. uvicorn's own time, 5 seconds, and
    Node's, 6, were the shorter ones, and a POST met it now and then.

    So the proxy, the side that sends, closes first, and each server keeps a connection
    `SERVERS_KEEP_LONGER_BY` longer at the least. Every `reverse_proxy` says its
    `keepalive`, a duration: Caddy's own default, 2 minutes, written where it can be held.
    The API's server is told its time by `actio.cli`, and the web app's, in milliseconds,
    by the web container's `KEEP_ALIVE_TIMEOUT`, which Next's standalone server reads, in
    the stack of `make up` and in the end-to-end stack. See ADR 0004, revision of
    2026-12-02."""
    caddyfile = without_comments((ROOT / "deploy/caddy/Caddyfile").read_text())
    kept: dict[str, list[timedelta]] = {}
    for found in re.finditer(r"^[ \t]*(reverse_proxy\b.*?)[ \t]*$", caddyfile, flags=re.MULTILINE):
        opening = found[1]
        words = opening.split()
        upstream = " ".join(words[1:-1])
        assert words[-1] == "{", f"{opening}: with a block of its own, which says its transport"
        # Sliced at its own line: two blocks may open with the same words.
        proxy = caddy_block(caddyfile[found.start() :], opening)
        transports = [said for said in caddy_directives(proxy) if said[0] == "transport"]
        assert transports == [["transport", "http"]], f"{upstream}: one transport, http"
        assert "transport http {" in proxy, f"{upstream}: transport http, with a block"
        settings = caddy_directives(caddy_block(proxy, "transport http {"))
        keepalives = [said[1:] for said in settings if said[0] == "keepalive"]
        assert [len(said) for said in keepalives] == [1], f"{upstream}: one keepalive, a time"
        kept.setdefault(upstream, []).append(caddy_duration(keepalives[0][0]))
    api, web = "{$ACTIO_API_UPSTREAM}", "{$ACTIO_WEB_UPSTREAM}"

    assert api in kept, "the proxy leads to the API"
    assert web in kept, "the proxy leads to the web app"
    assert timedelta(seconds=KEEPS_A_CONNECTION_S) >= max(kept[api]) + SERVERS_KEEP_LONGER_BY
    for name, config in [("stack", stack), ("e2e", e2e)]:
        told = config["services"]["web"].get("environment", {}).get("KEEP_ALIVE_TIMEOUT")
        assert told is not None, f"{name}: the web app's server is told no KEEP_ALIVE_TIMEOUT"
        assert re.fullmatch(r"\d+", told), f"{name}: KEEP_ALIVE_TIMEOUT in whole milliseconds"
        web_server_keeps = timedelta(milliseconds=int(told))
        assert web_server_keeps >= max(kept[web]) + SERVERS_KEEP_LONGER_BY, name


def test_the_proxy_runs_the_config_it_was_built_with(stack: dict[str, Any]) -> None:
    """The proxy's config holds a limit that protects the API: the size of a request. A
    limit that isn't applied protects nothing, and nothing says that it isn't.

    A stack that is updated in place keeps a container running unless its image or its
    settings changed: a file mounted into it may change, or be replaced and lost to it,
    without Compose doing anything. So the config is part of the proxy's image, as code
    is part of the API's. A change to it is a new image, which Compose starts the proxy
    from; nothing is mounted, and nothing watches the file. The build checks the config,
    so a mistake in it stops the build, and the proxy that runs keeps serving. Its base
    image is pinned like every other: see `test_built_images_start_from_bases_pinned_by_digest`.
    See ADR 0023."""
    caddy = stack["services"]["caddy"]
    dockerfile = (ROOT / "deploy/caddy/Dockerfile").read_text()
    lines = [" ".join(line.split()) for line in dockerfile.replace("\\\n", " ").splitlines()]

    assert Path(caddy["build"]["context"]).resolve() == (ROOT / "deploy" / "caddy").resolve()
    assert caddy["build"]["dockerfile"] == "Dockerfile"
    assert caddy.get("image") is None  # what runs is what was built here
    assert not caddy.get("volumes")
    assert caddy.get("command") is None  # the image's own: `caddy run` on its Caddyfile
    # And the base image's own, too: nothing here starts Caddy otherwise, watching the
    # file or reading another.
    assert [line for line in lines if line.startswith(("CMD", "ENTRYPOINT"))] == []
    assert "COPY Caddyfile /etc/caddy/Caddyfile" in lines
    [validate] = [line for line in lines if line.startswith("RUN ")]
    assert validate.endswith("caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile")


def test_the_proxys_two_folders_are_in_memory_and_its_users_own(stack: dict[str, Any]) -> None:
    """Caddy keeps its instance's id and its storage's locks in /data, and a copy of its
    config in /config. Its root filesystem is read-only, so the two are in memory. A
    tmpfs is root's, mode 755, unless it is told otherwise, and it hides the image's own
    folders there: the proxy, which doesn't run as root, could write in neither, and said
    so at every start. So each is its user's own, and nobody else's. See ADR 0005,
    revision of 2026-11-30."""
    caddy = stack["services"]["caddy"]
    [uid, gid] = caddy["user"].split(":")
    mounted: dict[str, list[dict[str, str]]] = {}
    for mount in caddy["tmpfs"]:
        path, _, written = mount.partition(":")
        options = {}
        for option in filter(None, written.split(",")):
            name, _, value = option.partition("=")
            options[name] = value
        mounted.setdefault(path, []).append(options)

    for folder in ("/config", "/data"):
        assert len(mounted.get(folder, [])) == 1, f"{folder}: one tmpfs"
        [options] = mounted[folder]
        assert (options.get("uid"), options.get("gid")) == (uid, gid), folder
        assert options.get("mode") == "700", folder


def test_valkey_keeps_nothing_on_disk(stack: dict[str, Any]) -> None:
    """The usage limits' counters are rebuilt from the ledger when they are missing. A
    Valkey that restarted with a file from before would hold counters that are there,
    and stale: nothing would rebuild them. So it has no file to come back with: no
    snapshots, no append-only file, and no volume to keep either in. See ADR 0020."""
    valkey = stack["services"]["valkey"]
    command = valkey["command"]

    assert command[command.index("--save") + 1] == ""
    assert command[command.index("--appendonly") + 1] == "no"
    assert not valkey.get("volumes")
    assert valkey["tmpfs"] == ["/data"]  # or Docker would make a volume of its own there
    assert set(stack["volumes"]) == {"postgres-data"}


@pytest.mark.parametrize(
    "setting", ["ACTIO_MODELS_FILE", "ACTIO_PLANS_FILE"], ids=["models.toml", "plans.toml"]
)
def test_the_api_reads_its_two_files_from_a_read_only_mount(
    stack: dict[str, Any], setting: str
) -> None:
    """config/models.toml and config/plans.toml are edited on the host and read in the
    container. The mount must land where the image expects each file, and the container
    must not be able to write them."""
    [mount] = stack["services"]["api"]["volumes"]
    dockerfile = (ROOT / "apps/api/Dockerfile").read_text()
    expected = re.search(rf"{setting}=(\S+)", dockerfile)

    assert expected is not None
    assert mount["type"] == "bind"
    assert Path(mount["source"]) == ROOT / "config"
    assert mount["read_only"] is True
    assert Path(expected[1]).parent == Path(mount["target"])
    assert (ROOT / "config" / Path(expected[1]).name).is_file()
    assert "COPY config /app/config" in dockerfile  # so the image also starts on its own


@pytest.mark.parametrize(
    "files", [["compose.yaml"], ["compose.yaml", "compose.e2e.yaml"]], ids=["stack", "e2e"]
)
@pytest.mark.parametrize("service", ["api", "worker"])
def test_ollama_is_found_on_the_host_unless_told_otherwise(service: str, files: list[str]) -> None:
    """Ollama runs on the machine itself. A container's own 127.0.0.1 is the container.
    The worker looks where the API looks, in both stacks: it asks a model for a
    conversation's title."""
    env = os.environ | {"POSTGRES_PASSWORD": "placeholder", "VALKEY_PASSWORD": "placeholder"}
    env.pop("ACTIO_OLLAMA_URL", None)
    command = ["docker", "compose", "--env-file", ".env.example"]
    for name in files:
        command += ["--file", name]

    def resolved(**extra: str) -> dict[str, Any]:
        result = subprocess.run(  # noqa: S603 - the docker CLI, with arguments fixed here
            [*command, "config", "--format", "json"],
            cwd=ROOT,
            env=env | extra,
            capture_output=True,
            text=True,
            check=True,
        )
        found: dict[str, Any] = json.loads(result.stdout)["services"][service]
        return found

    by_default = resolved()
    elsewhere = resolved(ACTIO_OLLAMA_URL="http://192.168.1.50:11434")

    assert by_default["environment"]["ACTIO_OLLAMA_URL"] == "http://host.docker.internal:11434"
    assert any(host.startswith("host.docker.internal") for host in by_default["extra_hosts"])
    assert elsewhere["environment"]["ACTIO_OLLAMA_URL"] == "http://192.168.1.50:11434"


def test_dev_overlay_publishes_ports_only_on_localhost() -> None:
    dev = resolved_config("compose.yaml", "compose.dev.yaml")
    host_ips = {
        port["host_ip"] for svc in dev["services"].values() for port in svc.get("ports", [])
    }

    assert host_ips == {"127.0.0.1"}


# --- A public installation's stack: compose.yaml with compose.demo.yaml ---------------


@pytest.fixture(scope="module")
def demo() -> dict[str, Any]:
    return resolved_config("compose.yaml", "compose.demo.yaml")


def test_a_public_installations_services_are_all_started_again(demo: dict[str, Any]) -> None:
    """Whatever ended them, and when Docker itself starts again, as after a reboot, but
    not after somebody stopped them. A service added to compose.yaml is added to the
    overlay too. See ADR 0024, revision of 2026-12-24."""
    left_down = [
        name
        for name, svc in demo["services"].items()
        if name not in ONE_SHOT_JOBS and svc.get("restart") != "unless-stopped"
    ]

    assert left_down == []


LOWERED = {
    "ACTIO_LIMIT_GUESTS_PER_ADDRESS": "3/day",
    "ACTIO_LIMIT_SIGNUPS_PER_ADDRESS": "3/day",
    "ACTIO_LIMIT_GUESTS_PER_CHANNEL": "30/day",
}
"""The limits a public installation lowers, and to what: whoever is at the first could
sign up in the place of starting another guest, and an account has more credits than a
guest. A channel's new chats are many people's, where an address is one visitor's."""


def test_a_public_installations_stack_is_the_usual_one_but_for_its_policies_and_limits(
    stack: dict[str, Any], demo: dict[str, Any]
) -> None:
    """So every other rule above holds for it too. A job's policy is compared as well: it
    still runs once."""

    def without_what_it_changes(config: dict[str, Any]) -> dict[str, Any]:
        services = {
            name: {key: value for key, value in svc.items() if key != "restart"}
            for name, svc in config["services"].items()
            if name not in ONE_SHOT_JOBS
        }
        api = services["api"]
        environment = {
            name: value for name, value in api["environment"].items() if name not in LOWERED
        }
        services["api"] = api | {"environment": environment}
        return config | {"services": config["services"] | services}

    assert without_what_it_changes(demo) == without_what_it_changes(stack)


@pytest.mark.parametrize(("name", "lowered"), LOWERED.items())
def test_a_public_installation_lowers_a_limit_unless_told_otherwise(
    name: str, lowered: str
) -> None:
    """compose.yaml alone passes on what `.env` says, and nothing otherwise: the API's own
    default, for a classroom or one's own machine. See ADR 0020, its last two revisions,
    and ADR 0077's of 2026-12-25."""

    def limit(*files: str, given: Mapping[str, str] | None = None) -> str | None:
        config = shell_config(*files, names=[name], given=given)
        value: str | None = config["services"]["api"]["environment"][name]
        return value

    demo = ("compose.yaml", "compose.demo.yaml")

    assert limit(*demo) == lowered
    assert limit(*demo, given={name: "10/day"}) == "10/day"
    assert limit("compose.yaml") is None


def test_the_line_in_env_example_makes_a_public_installations_stack(demo: dict[str, Any]) -> None:
    """Compose reads `COMPOSE_FILE` itself where a command names no file, as `make up`
    names none: one that did would leave the line without effect, and without a word."""
    example = (ROOT / ".env.example").read_text()
    [files] = re.findall(r"^# COMPOSE_FILE=(\S+)$", example, re.MULTILINE)

    makefile = (ROOT / "Makefile").read_text()
    [up] = re.findall(r"^up:.*\n((?:\t.*\n)+)", makefile, re.MULTILINE)

    assert shell_config(names=[], given={"COMPOSE_FILE": files}) == demo
    assert "docker compose up " in up


# --- The stack the end-to-end tests drive: compose.yaml with compose.e2e.yaml ---------


@pytest.fixture(scope="module")
def e2e() -> dict[str, Any]:
    return resolved_config("compose.yaml", "compose.e2e.yaml")


def test_the_e2e_stack_is_the_real_one_with_a_fake_model_added(
    stack: dict[str, Any], e2e: dict[str, Any]
) -> None:
    """Tests that pass on another stack than the one people run would prove little. The
    worker is the real one too, but for the folder its models file is read from, as the
    API's is (see `test_the_e2e_stack_reads_its_own_files_where_the_api_and_worker_expect_them`),
    and that it waits for the fake (see
    `test_the_fake_model_is_reached_by_the_api_and_the_worker_alone_and_has_no_way_out`)."""
    assert set(e2e["services"]) == set(stack["services"]) | {"fakellm"}
    for name in ("caddy", "web", "migrate", "postgres", "valkey", "searxng"):
        assert e2e["services"][name] == stack["services"][name]
    without_its_folder_or_the_fake = [
        {key: value for key, value in svc["worker"].items() if key != "volumes"}
        | {
            "depends_on": {
                name: waits
                for name, waits in svc["worker"]["depends_on"].items()
                if name != "fakellm"
            }
        }
        for svc in (e2e["services"], stack["services"])
    ]
    assert without_its_folder_or_the_fake[0] == without_its_folder_or_the_fake[1]


def test_the_e2e_stack_follows_the_same_rules(e2e: dict[str, Any]) -> None:
    published = {name: svc["ports"] for name, svc in e2e["services"].items() if svc.get("ports")}
    unpinned = [
        name
        for name, svc in e2e["services"].items()
        if "build" not in svc and "@sha256:" not in svc["image"]
    ]
    problems = [
        f"{name}: {problem}"
        for name, svc in e2e["services"].items()
        for problem in hardening_problems(svc, is_job=name in ONE_SHOT_JOBS)
    ]
    on_the_edge = {
        name
        for name, svc in e2e["services"].items()
        if name not in ONE_SHOT_JOBS and set(svc["networks"]) & {"edge"}
    }

    assert list(published) == ["caddy"]
    assert {port["host_ip"] for port in published["caddy"]} == {"127.0.0.1"}
    assert unpinned == []
    assert problems == []
    # The API still trusts the address that only Caddy can have written (see above).
    assert on_the_edge == {"caddy", "web", "api"}


def test_the_fake_model_is_reached_by_the_api_and_the_worker_alone_and_has_no_way_out(
    e2e: dict[str, Any],
) -> None:
    """Here the models' network is internal, like `backend`: the worker, which reaches
    out through it alone, reaches the fake and nothing else. Both wait for it: the API
    answers with it, and the worker asks it for titles."""
    internal = {name for name, network in e2e["networks"].items() if network.get("internal")}
    its_networks = set(e2e["services"]["fakellm"]["networks"])
    sharing_one = {
        name for name, svc in e2e["services"].items() if set(svc["networks"]) & its_networks
    }

    assert its_networks <= internal
    assert sharing_one == {"api", "worker", "fakellm"}
    assert set(e2e["services"]["worker"]["networks"]) <= internal
    assert e2e["services"]["api"]["depends_on"]["fakellm"]["condition"] == "service_healthy"
    assert e2e["services"]["worker"]["depends_on"]["fakellm"]["condition"] == "service_healthy"


def test_the_e2e_stack_reads_its_own_files_where_the_api_and_worker_expect_them(
    stack: dict[str, Any], e2e: dict[str, Any]
) -> None:
    """The overlay swaps the folder that is mounted, not the place it is mounted at, and
    for the worker as for the API. What the files say is checked by the API's own tests,
    which can read them."""
    [usual] = stack["services"]["api"]["volumes"]
    [mount] = e2e["services"]["api"]["volumes"]

    assert Path(mount["source"]) == ROOT / "deploy" / "e2e" / "config"
    assert (Path(mount["source"]) / "models.toml").is_file()
    assert (Path(mount["source"]) / "plans.toml").is_file()
    assert mount["target"] == usual["target"]
    assert mount["read_only"] is True
    assert e2e["services"]["worker"]["volumes"] == [mount]


def test_the_e2e_stacks_fake_serves_every_name_its_models_file_asks_it_for(
    e2e: dict[str, Any],
) -> None:
    """A model of the stack's models file is asked for on the fake's server by its name
    there, and a name the fake isn't started to serve is one its server says it hasn't
    got: that model is never asked itself, and a test of it sees only the model that
    stands in for it. The fake serves the names its command gives it, `--model`. So
    does the model that embeds texts: under a name the fake isn't started to serve,
    every document of the stack would be `failed`.

    The command is the image's own with those names after it: listening for the stack's
    other containers, at the port the file's providers name. A provider is the fake's by
    its address's host and port, however the rest of the address is written."""
    command: list[str] = e2e["services"]["fakellm"]["command"]
    dockerfile = (ROOT / "packages" / "fakellm" / "Dockerfile").read_text()
    [written] = re.findall(r"^CMD (\[.*\])$", dockerfile, flags=re.MULTILINE)
    own: list[str] = json.loads(written)
    names = command[len(own) :]
    served = set(names[1::2])
    port = int(own[own.index("--port") + 1])
    file = catalog.read_file(ROOT / "deploy" / "e2e" / "config" / "models.toml")

    def at_the_fake(provider: str) -> bool:
        address = urlsplit(file.providers[provider].url or "")
        return (address.hostname, address.port) == ("fakellm", port)

    asked = {entry.model for entry in file.models.values() if at_the_fake(entry.provider)}
    assert file.embeddings is not None
    assert at_the_fake(file.embeddings.provider)
    asked.add(file.embeddings.model)

    assert command[: len(own)] == own
    assert names[::2] == ["--model"] * len(served)
    assert len(names) == 2 * len(served)
    # The default model is on the fake's server: the set below isn't an empty one.
    assert file.models[file.default].model in asked
    assert asked <= served


def test_no_test_meets_a_rate_limit_made_for_people(e2e: dict[str, Any]) -> None:
    """Every end-to-end test is a new guest, and all of them come from one address.
    Some sign up and log in, from that address too."""
    environment = e2e["services"]["api"]["environment"]

    assert environment["ACTIO_LIMIT_GUESTS_PER_ADDRESS"] == "100000/hour"
    assert environment["ACTIO_LIMIT_SIGNUPS_PER_ADDRESS"] == "100000/hour"
    assert environment["ACTIO_LIMIT_LOGINS_PER_ADDRESS"] == "100000/hour"
    assert environment["ACTIO_LIMIT_TURNS_PER_USER"] == "100000/hour"
    # The one limit that guards an account's password is the one people get. A test
    # makes up its own address, so it has that address's attempts to itself.
    assert environment["ACTIO_LIMIT_LOGINS_PER_EMAIL"] is None
    # So is the one on loading a model ahead, per account: the page asks once a minute
    # at most, and no test keeps a page open for long.
    assert environment["ACTIO_LIMIT_WARM_UPS_PER_USER"] is None


def test_the_e2e_tests_ask_their_stack_by_the_number_its_port_is_published_on(
    e2e: dict[str, Any],
) -> None:
    """A test's own process looks a name up before every new connection it makes to it,
    and some tests make many at once. On macOS that lookup was seen to take five seconds
    now and then when a process asks several at once, and in a probe that asked the burst
    of the test of a key's pace, a request that came that late was answered, 21 answers
    where the test requires 20 (ADR 0017, revision "the tests ask the stack by its
    number").

    So `scripts/e2e.sh` names the stack by the address its port is published on, a number,
    which nothing looks up. It has that address once, gives it to the tests wherever it
    runs them or says how to, and tells it to the stack as its own, once, before the
    stack is started: a stack's own address is where its pages are opened. The tests'
    config falls back on the same address at the script's own port, for a run without the
    script against a stack kept at that port. And no file of the tests names the machine
    itself, by `localhost` or by one of its own numbers: a client of a test's takes the
    stack's address from `baseURL`. A name of the machine's other than `localhost` isn't
    looked for here."""
    [published] = e2e["services"]["caddy"]["ports"]
    host = published.get("host_ip")
    script = (ROOT / "scripts" / "e2e.sh").read_text()
    config = (ROOT / "apps" / "web" / "playwright.config.ts").read_text()
    commands = [line.strip() for line in script.splitlines() if not line.lstrip().startswith("#")]
    [port] = re.findall(r'^port="\$\{ACTIO_E2E_PORT:-(\d+)\}"$', script, flags=re.MULTILINE)
    [fallback] = re.findall(r'process\.env\.ACTIO_E2E_URL \?\? "([^"]*)"', config)
    told = 'export ACTIO_PUBLIC_URL="$address"'
    started = [number for number, line in enumerate(commands) if '"${compose[@]}" up ' in line]
    files = sorted(file for file in (ROOT / "apps" / "web" / "e2e").rglob("*") if file.is_file())
    the_machine = re.compile(r"https?://(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[[0:]*:1\])")
    named_in_a_test = [
        f"{file.relative_to(ROOT)}:{number}"
        for file in files
        for number, line in enumerate(file.read_text(errors="replace").splitlines(), start=1)
        if the_machine.search(line)
    ]

    assert [line for line in commands if line.startswith("address=")] == [
        f'address="http://{host}:$port"'
    ]
    assert [line for line in commands if "ACTIO_PUBLIC_URL" in line] == [told]
    assert len(started) == 1
    assert commands.index(told) < started[0]
    assert 'ACTIO_E2E_URL="$address" pnpm --dir apps/web exec playwright test "$@"' in commands
    given = re.findall(r"ACTIO_E2E_URL=(\S+)", "\n".join(commands))
    assert {address.strip('"') for address in given} == {"$address"}
    assert [line for line in commands if "localhost" in line] == []
    assert fallback == f"http://{host}:{port}"
    assert files
    assert named_in_a_test == []


# --- The web search: SearXNG ------------------------------------------------------------


SEARXNG_SETTINGS = ROOT / "deploy" / "searxng" / "settings.yml"
"""Actio's settings for SearXNG: the one file of the repository its container reads."""

SEARXNG_ENGINES = {"duckduckgo", "google cse", "yahoo"}
"""The engines the settings keep, and no other."""


def test_the_web_search_is_its_projects_own_image_never_built(stack: dict[str, Any]) -> None:
    """SearXNG is under the AGPL, and runs beside Actio as its project publishes it:
    pulled from its project's registry, unmodified, never built into an image of Actio's,
    nor built here at all (ADR 0070). Its digest, its hardening and that it publishes no
    port are held with every container's, above."""
    searxng = stack["services"]["searxng"]
    built = " ".join((ROOT / dockerfile).read_text() for dockerfile in DOCKERFILES)

    assert "build" not in searxng
    assert re.fullmatch(r"searxng/searxng:\S+@sha256:[0-9a-f]{64}", searxng["image"])
    assert "searxng" not in built.lower()
    assert not searxng.get("ports")


def test_the_web_search_is_reached_by_the_api_alone_and_reaches_out_on_a_network_of_its_own(
    stack: dict[str, Any],
) -> None:
    """`search` is internal and holds the API and SearXNG alone; `outward`, SearXNG's way
    out to the search engines, holds SearXNG alone: the worker and every other service are
    on neither. And nothing waits for it: the API starts and is ready without it."""

    def on(network: str) -> set[str]:
        return {name for name, svc in stack["services"].items() if network in svc["networks"]}

    assert stack["networks"]["search"].get("internal") is True
    assert not stack["networks"]["outward"].get("internal")
    assert on("search") == {"api", "searxng"}
    assert on("outward") == {"searxng"}
    assert set(stack["services"]["searxng"]["networks"]) == {"search", "outward"}
    assert [
        name for name, svc in stack["services"].items() if "searxng" in svc.get("depends_on", {})
    ] == []


def test_the_api_is_told_where_the_web_search_is_and_the_worker_isnt(stack: dict[str, Any]) -> None:
    """By its name on `search`, at the port its health check asks inside it. The worker
    makes no search."""
    told = urlsplit(stack["services"]["api"]["environment"]["ACTIO_SEARXNG_URL"])
    asked = urlsplit(stack["services"]["searxng"]["healthcheck"]["test"][-1])

    assert (told.scheme, told.hostname, told.port, told.path) == ("http", "searxng", 8080, "")
    assert (asked.hostname, asked.port, asked.path) == ("127.0.0.1", told.port, "/healthz")
    assert "ACTIO_SEARXNG_URL" not in stack["services"]["worker"]["environment"]


def test_the_web_search_reads_actios_settings_read_only_and_nothing_else_of_the_repository(
    stack: dict[str, Any],
) -> None:
    """Its settings, mounted read-only where the image reads them, are the one file of the
    repository it is given. The image declares its folders of settings and of cache
    volumes: each is in memory, and its user's own, so that its user can write there under
    a read-only root, and Docker makes no volume of its own (`test_valkey_keeps_nothing_on_disk`
    holds the stack's volumes)."""
    searxng = stack["services"]["searxng"]
    [mount] = searxng["volumes"]
    uid, gid = searxng["user"].split(":")
    in_memory = dict(each.partition(":")[::2] for each in searxng["tmpfs"])

    assert mount["type"] == "bind"
    assert Path(mount["source"]) == SEARXNG_SETTINGS
    assert mount["target"] == "/etc/searxng/settings.yml"
    assert mount["read_only"] is True
    assert in_memory == {
        "/etc/searxng": f"uid={uid},gid={gid},mode=700",
        "/var/cache/searxng": f"uid={uid},gid={gid},mode=700",
        "/tmp": "",  # noqa: S108 - a container's own folder, in memory
    }
    assert (uid, gid) != ("0", "0")


def test_the_web_search_makes_its_secret_and_then_runs_the_images_own_entrypoint(
    stack: dict[str, Any],
) -> None:
    """SearXNG refuses the secret its defaults hold: a shell makes one at each start, and
    then hands the process over to the image's own entrypoint, unchanged, with nothing
    after it. Which path that is, the image's own config says: `test_searxng.py` holds
    the two alike. No secret is written in the file or in .env."""
    searxng = stack["services"]["searxng"]
    [shell, flag, script] = searxng["entrypoint"]
    command = script.replace("$$", "$")  # as Compose writes a `$` it passes on

    assert (shell, flag) == ("/bin/sh", "-c")
    assert re.fullmatch(
        r'SEARXNG_SECRET="\$\(head -c 32 /dev/urandom \| base64 \| tr -dc a-zA-Z0-9\)"'
        r" exec /usr/local/searxng/entrypoint\.sh",
        command,
    )
    assert searxng.get("command") is None
    assert "SEARXNG_SECRET" not in searxng.get("environment", {})


def read_as_searxng_does(image: str, path: Path) -> Any:
    """`path`, read by the YAML reader SearXNG reads its settings with, in its own pinned
    image, as its user, cut off from every network. No package of Actio's declares a YAML
    reader: PyYAML is in the lock only as what uvicorn's `standard` extra and two dev
    tools bring, and a test that imported it would rest on theirs."""
    docker = ["docker"]
    running = subprocess.run([*docker, "info"], capture_output=True, check=False)  # noqa: S603 - the docker CLI, with arguments fixed here
    if running.returncode != 0:
        if os.environ.get("ACTIO_REQUIRE_DOCKER") == "1":
            pytest.fail("SearXNG's settings are read in its image, and Docker isn't running")
        pytest.skip("SearXNG's settings are read in its image, which needs Docker")
    read = "import json, sys, yaml; json.dump(yaml.safe_load(open('/settings.yml')), sys.stdout)"
    offline = ["--rm", "--network", "none", "--read-only", "--cap-drop", "ALL"]
    as_its_user = ["--security-opt", "no-new-privileges:true", "--user", "977:977"]
    python = "/usr/local/searxng/.venv/bin/python"
    result = subprocess.run(  # noqa: S603 - the docker CLI, with arguments fixed here
        [
            *docker,
            "run",
            *offline,
            *as_its_user,
            "--volume",
            f"{path}:/settings.yml:ro",
            "--entrypoint",
            python,
            image,
            "-c",
            read,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=300,  # the image is pulled the first time
    )
    return json.loads(result.stdout)


def test_the_web_searchs_settings_answer_json_alone_without_a_limiter(
    stack: dict[str, Any],
) -> None:
    """JSON, which the API reads, and no other format: nobody browses it. No limit on how
    often it is asked, which only the API does. The three engines kept, SafeSearch's
    moderate setting. What SearXNG makes of them, running, is `test_searxng.py`'s."""
    settings = read_as_searxng_does(stack["services"]["searxng"]["image"], SEARXNG_SETTINGS)

    assert settings["search"]["formats"] == ["json"]
    assert settings["server"]["limiter"] is False
    assert settings["search"]["safe_search"] == 1
    assert set(settings["use_default_settings"]["engines"]["keep_only"]) == SEARXNG_ENGINES


def test_the_e2e_stacks_web_search_has_no_way_out(e2e: dict[str, Any]) -> None:
    """Its way out is internal there, as the models' is: the stack's SearXNG asks no
    search engine, and answers every search that none of them did. It is the same service
    as `make up`'s otherwise (`test_the_e2e_stack_is_the_real_one_with_a_fake_model_added`)."""
    internal = {name for name, network in e2e["networks"].items() if network.get("internal")}

    assert set(e2e["services"]["searxng"]["networks"]) <= internal
    assert e2e["networks"]["outward"].get("internal") is True


def test_make_dev_runs_the_web_search_on_localhost_where_the_native_api_asks_it() -> None:
    """The overlay publishes its port on 127.0.0.1 alone, by the port the script that
    gives the native API its settings tells it, both by the same default; and `make dev`
    starts it with the data services, on no network of theirs: its port is published
    through its own way out, which isn't internal."""
    dev = resolved_config("compose.yaml", "compose.dev.yaml")
    [published] = dev["services"]["searxng"]["ports"]
    its_networks = set(dev["services"]["searxng"]["networks"])
    assert its_networks == {"search", "outward"}
    assert not dev["networks"]["outward"].get("internal", False)
    for service in DATA_SERVICES:
        assert not its_networks & set(dev["services"][service]["networks"]), service
    overlay = (ROOT / "compose.dev.yaml").read_text()
    script = (ROOT / "scripts" / "with-dev-env.sh").read_text()
    makefile = (ROOT / "Makefile").read_text()
    default = r"\$\{ACTIO_SEARXNG_PORT:-(\d+)\}"
    [port] = re.findall(default, overlay)
    [started] = re.findall(
        r"^\t\$\(DEV_COMPOSE\) up --detach --wait --build (.+?) #", makefile, re.M
    )

    assert (published["host_ip"], published["target"]) == ("127.0.0.1", 8080)
    assert published["published"] == os.environ.get("ACTIO_SEARXNG_PORT", port)
    assert re.findall(
        rf'^export ACTIO_SEARXNG_URL="http://127\.0\.0\.1:{default}"$', script, re.M
    ) == [port]
    assert "searxng" in started.split()
