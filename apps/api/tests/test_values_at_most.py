"""How many values a request's body may hold (`Body` in `actio.api.body`; ADR 0023,
revision of 2026-12-24).

2 MB of JSON can hold a million values: each was copied on the thread that serves
everybody, and each could be a mistake of its own to list. The numbers are written here
as they are meant, never read from the code."""

import json
import tracemalloc
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from apps.api.tests.test_messages_api import Gateway, anthropics, bearer, openais
from apps.api.tests.test_unstorable import routes_of
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api.anthropic_format import AnthropicCountTokensRequest, AnthropicCreateMessageRequest
from actio.api.body import Body
from actio.api.conversations import ConversationSearch, GiveFeedback, Rename, ShowBranch
from actio.api.identity import InstructionsChange, LogIn, PasswordChange, SignUp
from actio.api.inbox import InboxAnswer
from actio.api.keys import MakeKey
from actio.api.openai_format import ChatCompletionRequest
from actio.api.responses_format import OpenAIResponseCreateRequest
from actio.api.turns import TurnRequest
from actio.app import create_app
from actio.core.ids import new_id
from actio.core.settings import Settings

ORDINARY = 1_000
GATEWAY = 50_000


def too_many(at_most: int) -> str:
    return f"Input holds too many values: {at_most:,} at the most, its objects and lists counted"


def mistakes(body: type[Body], sent: Any) -> list[tuple[Any, str]]:
    """What `body` finds wrong with `sent`: where, and in which words."""
    try:
        body.model_validate(sent)
    except ValidationError as refused:
        return [(issue["loc"], issue["msg"]) for issue in refused.errors()]
    return []


@contextmanager
def held_at_most(size: int) -> Iterator[None]:
    """What is done here holds at most `size` bytes more than was held before it."""
    tracemalloc.start()
    try:
        yield
        _, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert most < size


# --- What counts ----------------------------------------------------------------------


class Anything(Body):
    held: Any


def in_lists(inside: Any, *, levels: int) -> Any:
    for _ in range(levels):
        inside = [inside]
    return inside


SHAPES: dict[str, Callable[[int], Any]] = {
    "beside each other": lambda count: [0] * (count - 1),
    "each under a name": lambda count: {f"{number}": 0 for number in range(count - 1)},
    "in lists of one": lambda count: [[0]] * ((count - 1) // 2) + [0] * ((count - 1) % 2),
    # The body is the first level, and the fifteen lists around this one the next.
    "at the seventeenth level": lambda count: in_lists([0] * (count - 16), levels=15),
    # Deeper than a function that calls itself for each level can go.
    "inside each other": lambda count: in_lists([], levels=count - 1),
}
"""JSON of so many values in all, the outermost among them."""


@pytest.mark.parametrize("shape", SHAPES)
def test_every_value_counts_wherever_it_stands_and_one_too_many_is_the_one_mistake(
    shape: str,
) -> None:
    holding = SHAPES[shape]

    # The body itself is one more.
    assert mistakes(Anything, {"held": holding(ORDINARY - 1)}) == []
    assert mistakes(Anything, {"held": holding(ORDINARY)}) == [((), too_many(ORDINARY))]


@pytest.mark.parametrize("shape", [shape for shape in SHAPES if shape != "inside each other"])
def test_a_body_of_a_million_values_is_refused_before_any_of_it_is_copied(shape: str) -> None:
    """A member that no route reads among them, which a program's request may have."""
    sent = {"model": "standard", "MARKER": SHAPES[shape](1_000_000)}

    with held_at_most(1_000_000):
        found = mistakes(ChatCompletionRequest, sent)

    assert found == [((), too_many(GATEWAY))]


# --- Every request --------------------------------------------------------------------


def values_in(sent: Any) -> int:
    inside = sent.values() if isinstance(sent, dict) else sent if isinstance(sent, list) else ()
    return 1 + sum(values_in(value) for value in inside)


def talk(count: int) -> list[dict[str, Any]]:
    """`count` short messages, three values each."""
    return [{"role": "user", "content": "Hi"}] * count


LARGEST: dict[type[Body], tuple[dict[str, Any], int]] = {
    TurnRequest: (
        {
            "message": {
                "id": str(new_id()),
                "parts": [{"type": "text", "text": "How tight?"}] * 16,
                "documents": [str(new_id()) for _ in range(10)],
            },
            "parent_id": str(new_id()),
            "answer_to": None,
            "model": "standard",
            "thinking": True,
            "tools": True,
        },
        ORDINARY,
    ),
    SignUp: ({"email": "deniz@example.com", "password": "a long password"}, ORDINARY),
    LogIn: ({"email": "deniz@example.com", "password": "a long password"}, ORDINARY),
    PasswordChange: (
        {"current_password": "a long password", "new_password": "another long password"},
        ORDINARY,
    ),
    InstructionsChange: ({"text": "Always answer in Turkish.", "style": "concise"}, ORDINARY),
    ConversationSearch: ({"query": "saddle clamp", "limit": 100, "cursor": "MjAyNg"}, ORDINARY),
    Rename: ({"title": "Saddle clamp"}, ORDINARY),
    ShowBranch: ({"message_id": str(new_id())}, ORDINARY),
    GiveFeedback: ({"rating": "good"}, ORDINARY),
    MakeKey: ({"name": "Script", "password": "a long password"}, ORDINARY),
    InboxAnswer: ({"text": "Six Nm."}, ORDINARY),
    # As many short messages as fit: nothing else bounds a program's conversation.
    ChatCompletionRequest: ({"model": "standard", "messages": talk(16_665)}, GATEWAY),
    AnthropicCreateMessageRequest: ({"model": "standard", "messages": talk(16_665)}, GATEWAY),
    AnthropicCountTokensRequest: ({"model": "standard", "messages": talk(16_665)}, GATEWAY),
    OpenAIResponseCreateRequest: ({"model": "standard", "input": talk(16_665)}, GATEWAY),
}
"""The request of the most values each `Body` takes, and how many values it may hold."""


@pytest.mark.parametrize("body", LARGEST, ids=lambda body: body.__name__)
def test_the_largest_request_is_taken_and_one_value_past_the_bound_is_refused(
    body: type[Body],
) -> None:
    largest, at_most = LARGEST[body]
    left = at_most - values_in(largest)

    assert mistakes(body, largest) == []
    # At the bound, a member no route knows is passed over, or refused for itself.
    at_the_bound = mistakes(body, largest | {"MARKER": [0] * (left - 1)})
    assert too_many(at_most) not in [said for _, said in at_the_bound]
    assert mistakes(body, largest | {"MARKER": [0] * left}) == [((), too_many(at_most))]


def test_every_body_a_route_takes_has_its_largest_request_here(settings: Settings) -> None:
    taken = {
        route.body_field.field_info.annotation
        for route in routes_of(create_app(settings))
        if route.body_field is not None
    }

    assert taken == set(LARGEST)


# --- Over HTTP ------------------------------------------------------------------------


@pytest.mark.anyio
async def test_a_question_of_nothing_but_mistakes_is_refused_for_one(
    api: httpx.AsyncClient,
) -> None:
    """2 MB of members nobody knows: the list of them took 375 MB."""
    assert (await api.post("/api/session/guest")).status_code == 201
    sent = json.dumps({f"{number}": 0 for number in range(190_000)}, separators=(",", ":"))
    assert 1_900_000 < len(sent) < 2_000_000

    with held_at_most(60_000_000):
        response = await api.post(
            f"/api/conversations/{new_id()}/turns",
            content=sent,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 422
    assert response.json()["errors"] == [{"where": "body", "problem": too_many(ORDINARY)}]


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The messages' tests' apps (`test_messages_api.Gateway`), on this test's database."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("path", "member"),
    [
        ("/v1/chat/completions", "messages"),
        ("/v1/responses", "input"),
        ("/v1/messages", "messages"),
        ("/v1/messages/count_tokens", "messages"),
    ],
)
async def test_a_programs_million_wrong_messages_are_one_mistake_in_its_form(
    gateway: Gateway, lineup: Any, path: str, member: str
) -> None:
    """2 MB of them: the list of their mistakes took 1.6 GB."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent = f'{{"model":"standard","{member}":[{"0," * 990_000}0]}}'
    assert 1_900_000 < len(sent) < 2_000_000

    with held_at_most(60_000_000):
        response = await opened.program.post(
            path,
            content=sent,
            headers=bearer(opened.key) | {"Content-Type": "application/json"},
        )

    said = f"The request doesn't have the expected form: its body: {too_many(GATEWAY)}."
    assert response.status_code == 400
    assert response.json() == (
        anthropics(said, "invalid_request_error", of=response)
        if path.startswith("/v1/messages")
        else openais(said, kind="invalid_request_error", code=None)
    )
