"""Anthropic's official Python SDK reads the gateway's messages' paths: proof that a count
of a request's tokens, and every error there, are in the form Anthropic's Messages API
has (ADR 0043). The SDK sends its requests straight to the app, in this process, and
tries nothing twice.

The SDK chooses its exception's class by the status alone, and reads the error's `type`
and `message` from the body's `error` member, and a request's id from the `request-id`
header, which Actio doesn't send. What the gateway answers, member by member, is
`test_messages_api.py`'s.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import os
import secrets
import string
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx2
import pytest
from anthropic import (
    APIStatusError,
    AsyncAnthropic,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    PermissionDeniedError,
    omit,
)
from anthropic.types import MessageParam, MessageTokensCount
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from actio.app import create_app
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.passwords import Passwords
from actio_llm import Assistant, System, User, prompt_tokens

pytestmark = pytest.mark.anyio

DENIZ = {"email": "deniz@example.com", "password": "a long password"}
DEV = {"dev": {"title": "Developer", "api_keys": 2}}
"""A plan beside the tests' two, `guest` and `member`, which allow no keys: two at once."""


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


@pytest.fixture(autouse=True)
def _no_settings_of_anthropics(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SDK reads its own variables, such as a key, an address or headers to send:
    none of the developer's reaches the app, and every client here says its own."""
    for name in list(os.environ):
        if name.startswith("ANTHROPIC_"):
            monkeypatch.delenv(name)


@dataclass(frozen=True)
class Gateway:
    """An app that offers two models, and an account on `dev` that has made `key`."""

    app: FastAPI
    settings: Settings
    key: str
    db: AsyncSession

    def sdk(self, key: str | None) -> AsyncAnthropic:
        """The SDK's async client, with `key`, or none at all, sending its requests
        straight to the app and trying nothing twice: to be used in `async with`, which
        closes it."""
        return AsyncAnthropic(
            api_key=key or "unused",
            # No key: the SDK is told to send no `Authorization`, as a program that has
            # none would ask.
            default_headers=None if key else {"Authorization": omit},  # type: ignore[dict-item]
            base_url=self.settings.public_url,
            http_client=httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.app)),
            max_retries=0,
        )

    async def take_the_plan_away(self) -> None:
        """Take the account's own plan away, as `actio plan` does: it is on the
        accounts' plan, `member`, which allows no keys."""
        await accounts.put_on_plan(self.db, email=DENIZ["email"], plan=None)
        await self.db.commit()


@pytest.fixture
async def gateway(
    settings: Settings,
    migrated: str,
    passwords: Passwords,
    plans_with: Any,
    lineup: Any,
    db: AsyncSession,
) -> AsyncIterator[Gateway]:
    assert migrated == settings.database_url.get_secret_value()
    lineup.add("standard")
    lineup.add("local")
    app = create_app(
        settings,
        passwords=passwords,
        catalog=lineup.catalog(),
        plans=plans_with(plans=DEV, models=lineup.names),
    )
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=settings.public_url
        ) as browser,
    ):
        signed_up = await browser.post("/api/account", json=DENIZ)
        assert signed_up.status_code == 201, signed_up.text
        await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
        await db.commit()
        made = await browser.post(
            "/api/keys", json={"name": "The SDK", "password": DENIZ["password"]}
        )
        assert made.status_code == 201, made.text
        yield Gateway(app, settings, made.json()["key"], db)


QUESTION: list[MessageParam] = [{"role": "user", "content": "Name a bike part."}]


def read(raised: APIStatusError) -> tuple[int, str | None, str | None, str | None]:
    """What the SDK read of a refusal: its status, the error's type and words, and the
    request's id."""
    return raised.status_code, raised.type, raised.api_message, raised.request_id


async def test_the_sdk_reads_a_count_as_its_tokens_count(gateway: Gateway) -> None:
    """Its instructions and an earlier answer among them, as Actio's guess has them."""
    async with gateway.sdk(gateway.key) as sdk:
        count = await sdk.messages.count_tokens(
            model="local",
            system="Answer in one word.",
            messages=[
                {"role": "user", "content": "Name a bike part."},
                {"role": "assistant", "content": [{"type": "text", "text": "A chain."}]},
                {"role": "user", "content": "And another?"},
            ],
        )

    assert isinstance(count, MessageTokensCount)
    assert count.input_tokens == prompt_tokens(
        [
            System("Answer in one word."),
            User("Name a bike part."),
            Assistant("A chain."),
            User("And another?"),
        ]
    )


@pytest.mark.parametrize(
    ("key", "said"),
    [
        (
            None,
            "This needs an API key, sent as Authorization: Bearer followed by the key, or in"
            " x-api-key. An account makes one with POST /api/keys.",
        ),
        ("a key no row has", "This API key isn't known: it may be mistyped, or revoked."),
    ],
    ids=["no key", "a key no row has"],
)
async def test_a_request_without_a_key_that_works_is_the_sdks_authentication_error(
    gateway: Gateway, key: str | None, said: str
) -> None:
    async with gateway.sdk(never_made() if key else None) as sdk:
        with pytest.raises(AuthenticationError) as raised:
            await sdk.messages.count_tokens(model="standard", messages=QUESTION)

    assert read(raised.value) == (401, "authentication_error", said, None)


async def test_a_key_whose_plan_allows_none_is_the_sdks_permission_error(
    gateway: Gateway,
) -> None:
    await gateway.take_the_plan_away()

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(PermissionDeniedError) as raised:
            await sdk.messages.count_tokens(model="standard", messages=QUESTION)

    assert read(raised.value) == (
        403,
        "permission_error",
        'Your plan, "Member", allows no API keys.',
        None,
    )


async def test_a_model_nobody_offers_is_the_sdks_not_found_error(gateway: Gateway) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(NotFoundError) as raised:
            await sdk.messages.count_tokens(model="zeppelin", messages=QUESTION)

    assert read(raised.value) == (
        404,
        "not_found_error",
        "No model is called that. GET /v1/models lists them.",
        None,
    )


@pytest.mark.parametrize(
    ("sent", "said"),
    [
        (
            {"messages": [{"role": "user", "content": 98765}]},
            "The request doesn't have the expected form: `messages[0].content`: Input should"
            " be a string, or a list of blocks.",
        ),
        (
            {
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": "UE5H",
                                },
                            }
                        ],
                    }
                ]
            },
            "`messages[0].content[0].type`: Only text is taken in a message here: send its"
            " `content` as a string, or as a list of blocks of type `text`.",
        ),
    ],
    ids=["of the wrong form", "with a block that isn't text"],
)
async def test_a_body_that_isnt_taken_is_the_sdks_bad_request_error(
    gateway: Gateway, sent: dict[str, Any], said: str
) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(BadRequestError) as raised:
            await sdk.messages.count_tokens(model="standard", **sent)

    assert read(raised.value) == (400, "invalid_request_error", said, None)
