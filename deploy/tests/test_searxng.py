"""What the web search, SearXNG, answers, run alone in its pinned image with the tree's
settings: beside `test_compose_policy.py`, which holds the config's text, what SearXNG
makes of it (ADR 0070).

It is run as `compose.yaml` runs it, from the service as Compose resolves it: its image,
its user, its read-only root, no capabilities, its tmpfs, its entrypoint, which makes a
secret and runs the image's own, and the mount of `deploy/searxng/settings.yml`. And cut
off from the web: `--dns 127.0.0.1`, where nothing answers, so that it resolves no name
and asks no search engine, and answers every search that none of them did. No test asks
a real engine: one asked too often answers the installation's address with a CAPTCHA,
and is left out for an hour. Every request has a time limit.

This is the test that fails when the image's digest is moved to a version that no longer
takes the settings, or whose own entrypoint is elsewhere."""

import asyncio
import http.client
import json
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from deploy.tests.test_compose_policy import SEARXNG_ENGINES, resolved_config

from actio.chat.given import Given
from actio.chat.tools import NOT_SEARCHED, SearchWeb, ToolError
from actio.core.searching import NotSearchedError, Searcher, Why
from actio_llm import User

PATIENCE_S = 10.0
"""How long a request is given. Cut off, SearXNG answers a search in a fraction of a
second; this only keeps a broken one from hanging the run."""

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
"""When the tool is run, which it doesn't read."""

GIVEN = Given.in_messages([User("Who sells Velora bicycles?")])
"""What the model that called the tool was given, which it doesn't read either."""


@dataclass(frozen=True)
class Answer:
    status: int
    body: bytes


def asked(address: str, path: str) -> Answer:
    """What SearXNG at `address` answers a `GET` of `path`, read whole. The connection is
    closed however it ended."""
    host, port = address.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return Answer(response.status, response.read())
    finally:
        connection.close()


def healthy(address: str) -> None:
    """Raise until SearXNG says that it is healthy, as its health check asks."""
    answer = asked(address, "/healthz")
    if answer.status != 200:
        raise ConnectionError(f"not healthy yet: {answer.status}")


def the_service() -> dict[str, Any]:
    """SearXNG's service in `compose.yaml`, as Compose resolves it."""
    service: dict[str, Any] = resolved_config("compose.yaml")["services"]["searxng"]
    return service


def run_as_compose_does(service: dict[str, Any]) -> list[str]:
    """The arguments of `docker run` that run `service` as Compose runs it, but for its
    networks: cut off from the web instead, by a name server where nothing answers."""
    arguments = ["--user", service["user"], "--memory", str(service["mem_limit"])]
    if service.get("read_only"):
        arguments.append("--read-only")
    for capability in service["cap_drop"]:
        arguments += ["--cap-drop", capability]
    for option in service["security_opt"]:
        arguments += ["--security-opt", option]
    for mount in service["tmpfs"]:
        arguments += ["--tmpfs", mount]
    for volume in service["volumes"]:
        kept = ":ro" if volume.get("read_only") else ""
        arguments += ["--volume", f"{volume['source']}:{volume['target']}{kept}"]
    entrypoint, *given = service["entrypoint"]
    # Compose writes a `$` it passes on as `$$`.
    given = [each.replace("$$", "$") for each in given]
    return [*arguments, "--dns", "127.0.0.1", "--entrypoint", entrypoint, service["image"], *given]


@pytest.fixture(scope="module")
def searxng(throwaway_container: Any) -> Iterator[str]:
    """The address of SearXNG, run as `compose.yaml` runs it, cut off from the web."""
    with throwaway_container(
        "SearXNG",
        8080,
        *run_as_compose_does(the_service()),
        answers=healthy,
        not_yet=(OSError, http.client.HTTPException),
    ) as address:
        yield address


def test_it_is_healthy(searxng: str) -> None:
    assert asked(searxng, "/healthz") == Answer(200, b"OK")


def test_a_search_in_json_says_that_none_of_its_engines_answered(searxng: str) -> None:
    """An object with a list of results, none, and a list of the engines that didn't
    answer, each a pair of its name and why: the three of the settings."""
    answer = asked(searxng, "/search?q=velora+cycles&format=json&categories=general")

    assert answer.status == 200
    found = json.loads(answer.body)
    assert found["results"] == []
    assert {name for name, _ in found["unresponsive_engines"]} == SEARXNG_ENGINES


@pytest.mark.parametrize("asked_as", [None, "html", "csv", "rss"])
def test_a_search_in_any_other_format_is_refused(searxng: str, asked_as: str | None) -> None:
    """JSON alone: nobody browses it."""
    path = "/search?q=velora+cycles" + ("" if asked_as is None else f"&format={asked_as}")

    assert asked(searxng, path).status == 403


def test_its_config_says_the_three_engines_alone_safe_search_and_no_limiter(searxng: str) -> None:
    answer = asked(searxng, "/config")

    assert answer.status == 200
    config = json.loads(answer.body)
    assert {engine["name"] for engine in config["engines"]} == SEARXNG_ENGINES
    assert all(engine["enabled"] for engine in config["engines"])
    assert config["safe_search"] == 1
    assert config["limiter"]["enabled"] is False


def test_actios_searcher_pointed_at_it_ends_in_no_engine(searxng: str) -> None:
    """And the tool says so in the words of that kind."""

    async def search() -> tuple[NotSearchedError, ToolError]:
        searcher = Searcher(f"http://{searxng}")
        with pytest.raises(NotSearchedError) as not_searched:
            await searcher.search("velora cycles")
        with pytest.raises(ToolError) as refused:
            await SearchWeb(searcher).run({"query": "velora cycles"}, now=NOW, given=GIVEN)
        return not_searched.value, refused.value

    not_searched, refused = asyncio.run(asyncio.wait_for(search(), PATIENCE_S))

    assert not_searched.why == Why.NO_ENGINE
    assert refused.said == NOT_SEARCHED[Why.NO_ENGINE]


def test_its_entrypoint_hands_over_to_the_images_own(searxng: str) -> None:
    """The script of `compose.yaml` ends in an `exec` of the path the image's own config
    names as its entrypoint, and nothing after it: the image runs as its project made
    it."""
    assert searxng
    service = the_service()
    image_config = subprocess.run(  # noqa: S603 - the docker CLI, with arguments fixed here
        ["docker", "image", "inspect", "--format", "{{json .Config}}", service["image"]],  # noqa: S607 - the docker CLI, found as the root conftest finds it
        capture_output=True,
        text=True,
        check=True,
        timeout=PATIENCE_S,
    )
    config = json.loads(image_config.stdout)
    [own] = config["Entrypoint"]
    [*_, script] = service["entrypoint"]

    assert script.endswith(f" exec {own}")
    assert not config.get("Cmd")
