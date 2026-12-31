"""Who may ask what (ADR 0102): one list, `LISTED`, with a line for every operation the
API's app holds, a method and a path, which says by one of a few words who may ask it.

The list is held in two ways. It is compared with the routes the app itself holds, of
every kind and however deep, so that a route nobody listed fails here (`operations_of`).
And every operation on it is asked for real, as each of nine askers, by a request that
whoever may ask is answered a success for, and each answer is compared with what the
line's word says, a refusal by its form and its words. `docs/architecture.md` shows the
list to people, "Who may ask what", in a table that is held to it too.

A new route needs its line in `LISTED`, its request in `request_for`, where it names or
is sent anything, and its row in that table. What a route does for whoever may ask it is
for its own tests.

No key is written in this file: each is made when the test runs, through the routes."""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from http import HTTPStatus
from pathlib import Path
from typing import Any, Literal, assert_never, get_args

import httpx
import pytest
from apps.api.tests.test_channels_api import DESK as DESKS_PLAN
from apps.api.tests.test_conversations_api import BikeParts, started
from apps.api.tests.test_documents_api import MANUAL, named
from apps.api.tests.test_gateway_api import asked as a_completion
from apps.api.tests.test_gateway_api import bearer, openais
from apps.api.tests.test_handover import a_chat, asked, taken
from apps.api.tests.test_inbox_api import sign_up
from apps.api.tests.test_keys_api import DEV, NO_KEY, PROBLEM
from apps.api.tests.test_messages_api import QUESTION, anthropics, counting
from apps.api.tests.test_messages_api import asked_for as a_message
from apps.api.tests.test_responses_api import asked_for as a_response
from apps.api.tests.test_search import a_document
from apps.api.tests.test_turns_api import asking
from apps.api.tests.test_turns_running_api import Chat, held, until
from apps.api.tests.test_whatsapp import FOUR, NUMBER, PHONE, client_of, delivery, signature
from apps.api.tests.test_whatsapp import StandIn as Meta
from apps.api.tests.test_whatsapp_api import VERIFIED, body_of
from fastapi import APIRouter, FastAPI
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from actio.api.dependencies import (
    NEEDS_A_SESSION,
    NO_INBOX_FOR_A_GUEST,
    UNKNOWN_KEY,
    no_inbox_on,
    no_keys_on,
)
from actio.api.whatsapp import NOT_SIGNED, NOT_VERIFIED
from actio.channels.whatsapp import SIGNATURE
from actio.chat.events import TurnEvents
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.usage.plans import Plan, Plans
from actio_llm import Finish, FinishReason, TextDelta, Usage

pytestmark = pytest.mark.anyio

JSON = "application/json"
PATIENCE_S = 5.0
"""How long an answer is waited for. It takes milliseconds; this only keeps a broken app,
as one that lets a stranger read an answer that is being written, from hanging the run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
ARCHITECTURE = Path(__file__).resolve().parents[3] / "docs" / "architecture.md"


# --- The list -------------------------------------------------------------------------


class Asker(StrEnum):
    """Whoever asks. A ninth, a page of another site, asks as the one who may."""

    NOBODY = "nobody"
    """No cookie and no key."""
    ENDED = "a session that was ended"
    """The cookie of a session after its log-out, of the account that may ask, whose
    other session goes on."""
    REVOKED = "a revoked key"
    """The owner's, alone."""
    KEY = "a key"
    """The owner's, alone: a program that has no cookie."""
    GUEST = "a guest"
    ACCOUNT = "an account"
    """On the accounts' own plan, which has neither keys nor the inbox."""
    DESK = "an account of the inbox"
    """On a plan that has the inbox, and no keys."""
    OWNER = "the owner"
    """An account on a plan that allows keys, and has no inbox. What a request names is
    its own: the others own nothing the request names."""


type Word = Literal["anyone", "signed", "session", "account", "keys", "owner", "inbox", "program"]
"""Who may ask an operation:

- `anyone`: whoever asks;
- `signed`: Meta's servers, by the installation's verify token or a delivery's signature;
- `session`: whoever has a session, a guest's too;
- `account`: a session of an account, and no guest's;
- `keys`: an account whose plan allows API keys;
- `owner`: the session whose row the path names;
- `inbox`: an account whose plan has the inbox;
- `program`: whoever sends an API key, and no session."""

WORDS: tuple[Word, ...] = get_args(Word.__value__)

MAY: dict[Word, Asker] = {
    "anyone": Asker.OWNER,
    "signed": Asker.NOBODY,
    "session": Asker.OWNER,
    "account": Asker.OWNER,
    "keys": Asker.OWNER,
    "owner": Asker.OWNER,
    "inbox": Asker.DESK,
    "program": Asker.KEY,
}
"""One who may ask, for each word: whose request a page of another site sends. For
`signed`, nobody, with what Meta proves itself by beside it."""


@dataclass(frozen=True)
class Refused:
    status: int
    says: str | None = None
    """In which words. `None` for a row that isn't the asker's: in the words, and with the
    very body, that the same asker is answered for an id nobody has."""


type Answer = Refused | int | None
"""What an asker is answered: a refusal, or a status of the route's own, or, `None`, the
success of the route's request (`Request.answered`)."""


@dataclass(frozen=True)
class Line:
    operation: str
    """A method, and the path as the route writes it."""
    who: Word
    but: Mapping[Asker, Refused | int] = field(default_factory=dict)
    """What the route answers some askers of itself, in the place of what its word says."""
    described: bool = True
    """Whether the API's description of itself has it."""


SESSIONS = (Asker.GUEST, Asker.ACCOUNT, Asker.DESK, Asker.OWNER)
ACCOUNTS = (Asker.ACCOUNT, Asker.DESK, Asker.OWNER)

LISTED: tuple[Line, ...] = (
    Line("GET /api/healthz", "anyone"),
    Line("GET /api/readyz", "anyone"),
    Line("GET /metrics", "anyone", described=False),
    Line("GET /api/docs", "anyone", described=False),
    Line("HEAD /api/docs", "anyone", described=False),
    Line("GET /api/openapi.json", "anyone", described=False),
    Line("HEAD /api/openapi.json", "anyone", described=False),
    # A first visit makes a guest, 201, and a session that is there is kept.
    Line("POST /api/session/guest", "anyone", but=dict.fromkeys(SESSIONS, 200)),
    Line("POST /api/session", "anyone"),
    Line("DELETE /api/session", "anyone"),
    Line("DELETE /api/sessions", "session"),
    Line(
        "POST /api/account",
        "anyone",
        but=dict.fromkeys(
            ACCOUNTS, Refused(409, "You already have an account. Log out to create another.")
        ),
    ),
    Line(
        "PUT /api/account/password",
        "account",
        but={Asker.GUEST: Refused(409, "A guest has no password. Sign up with POST /api/account.")},
    ),
    Line("GET /api/me", "session"),
    Line("GET /api/instructions", "session"),
    Line("PUT /api/instructions", "session"),
    Line("GET /api/usage", "session"),
    Line("GET /api/keys", "session"),
    Line("POST /api/keys", "keys"),
    Line("DELETE /api/keys/{key_id}", "owner"),
    Line("GET /api/key", "program"),
    Line("GET /api/conversations", "session"),
    Line("POST /api/conversations/search", "session"),
    Line("GET /api/conversations/{conversation_id}", "owner"),
    Line("PATCH /api/conversations/{conversation_id}", "owner"),
    Line("DELETE /api/conversations/{conversation_id}", "owner"),
    Line("PUT /api/conversations/{conversation_id}/branch", "owner"),
    Line("PUT /api/conversations/{conversation_id}/messages/{message_id}/feedback", "owner"),
    Line("POST /api/conversations/{conversation_id}/turns", "owner"),
    Line("GET /api/conversations/{conversation_id}/turns/{turn_id}/stream", "owner"),
    Line("POST /api/conversations/{conversation_id}/turns/{turn_id}/cancel", "owner"),
    Line("GET /api/documents", "session"),
    Line("POST /api/documents", "session"),
    Line("GET /api/documents/{document_id}", "owner"),
    Line("DELETE /api/documents/{document_id}", "owner"),
    Line("GET /api/documents/{document_id}/passages/{position}", "owner"),
    Line("GET /api/models", "session"),
    Line("POST /api/models/{model_id}/warm-up", "session"),
    Line("GET /api/inbox", "inbox"),
    Line("GET /api/inbox/{chat_id}", "inbox"),
    Line("POST /api/inbox/{chat_id}/take-over", "inbox"),
    Line("POST /api/inbox/{chat_id}/lines", "inbox"),
    Line("POST /api/inbox/{chat_id}/hand-back", "inbox"),
    Line("GET /api/channels/whatsapp/webhook", "signed"),
    Line("POST /api/channels/whatsapp/webhook", "signed"),
    Line("GET /v1/models", "program"),
    Line("GET /v1/models/{model}", "program"),
    Line("POST /v1/chat/completions", "program"),
    Line("POST /v1/messages", "program"),
    Line("POST /v1/messages/count_tokens", "program"),
    Line("POST /v1/responses", "program"),
)
"""Every operation the app holds, and who may ask it."""

UNSIGNED = {
    "GET /api/channels/whatsapp/webhook": NOT_VERIFIED,
    "POST /api/channels/whatsapp/webhook": NOT_SIGNED,
}
"""What each of the webhook's two says to whoever isn't Meta."""

NO_KEYS_FOR_A_GUEST = "A guest can't make API keys. Sign up first, with POST /api/account."

FROM_ANOTHER_SITE = "This request was sent by a page on another site, so it was refused."


def answer_to(asker: Asker, line: Line, plans: Plans) -> Answer:
    """What the line says the asker is answered: the route's own where it has one for
    them, else its word's."""
    own = line.but.get(asker)
    if own is not None:
        return own
    if line.who == "anyone":
        return None
    if line.who == "signed":
        return Refused(403, UNSIGNED[line.operation])
    if line.who == "program":
        if asker is Asker.KEY:
            return None
        return Refused(401, UNKNOWN_KEY if asker is Asker.REVOKED else NO_KEY)
    # Every other word is a session's, and none of them looks at a key.
    if asker not in SESSIONS:
        return Refused(401, NEEDS_A_SESSION)
    match line.who:
        case "session":
            return None
        case "account":
            assert asker is not Asker.GUEST, "what a guest is told is the route's: its line says it"
            return None
        case "keys":
            if asker is Asker.GUEST:
                return Refused(403, NO_KEYS_FOR_A_GUEST)
            return None if asker is Asker.OWNER else Refused(403, no_keys_on(plan_of(asker, plans)))
        case "owner":
            return None if asker is Asker.OWNER else Refused(404)
        case "inbox":
            if asker is Asker.GUEST:
                return Refused(403, NO_INBOX_FOR_A_GUEST)
            return None if asker is Asker.DESK else Refused(403, no_inbox_on(plan_of(asker, plans)))
        case _:
            assert_never(line.who)


# --- The askers, and what they ask of ---------------------------------------------------


OWN_PLAN: dict[Asker, str | None] = {Asker.ACCOUNT: None, Asker.OWNER: "dev", Asker.DESK: "desk"}
"""The plan each account is on of its own, or `None` for the accounts'."""
PLANS = {"dev": DEV["dev"] | {"documents": 3}, "desk": DESKS_PLAN["desk"] | {"documents": 3}}
"""The two, each of which keeps documents as the guests' and the accounts' do here."""

PASSWORD = "a long password"
"""Every account's here."""


def plan_of(asker: Asker, plans: Plans) -> Plan:
    """The plan an account among the askers is on."""
    return plans.plan_for(is_guest=False, own_plan=OWN_PLAN[asker])


def login(asker: Asker) -> dict[str, str]:
    """The address and the password of an account among the askers."""
    return {"email": f"{asker.name.lower()}@example.com", "password": PASSWORD}


async def nothing() -> None:
    """Nothing is done while the request is answered."""


@dataclass(frozen=True)
class Request:
    """A request for one operation, right in everything but maybe who asks it."""

    names: Mapping[str, Any] = field(default_factory=dict)
    """What the path names, by its parameters: rows of the owner's, or a chat's."""
    sent: Mapping[str, Any] = field(default_factory=dict)
    """What is sent with it, as `httpx` takes it: `json`, `content`, `headers`."""
    proof: Mapping[str, Any] = field(default_factory=dict)
    """What Meta sends beside it, or in its place, to be known by."""
    answered: int = 200
    """The status whoever may ask is answered."""
    meanwhile: Callable[[], Awaitable[None]] = nothing
    """What is done while it is answered to whoever may ask."""

    def of_nobodys(self, *, but: str | None = None) -> "Request":
        """The same request with ids that nobody has, but for the one called `but`. A
        request that names its row by anything but such an id says here how one that
        nobody has is made: it is never compared with itself."""
        ids = {
            name: new_id()
            for name, value in self.names.items()
            if isinstance(value, uuid.UUID) and name != but
        }
        assert ids, f"nothing of {dict(self.names)} is an id to make up"
        return replace(self, names={**self.names, **ids})


class World:
    """An installation with everything on, so that no answer here is that of something
    switched off: documents kept, a plan with API keys and one with the inbox, and a
    WhatsApp number, which a stand-in for Meta answers. In it the askers, and what the
    requests name, each made when a request first names it."""

    def __init__(
        self, browser: httpx.AsyncClient, db: AsyncSession, clock: Any, plans: Plans, model: Any
    ) -> None:
        self.browser = browser
        self.db = db
        self.clock = clock
        self.plans = plans
        self.model = model
        self.followed: list[uuid.UUID] = []
        """The turns whose streams were begun to be read, one for each reader."""
        self.ids: dict[Asker, uuid.UUID] = {}
        self._carries: dict[Asker, dict[str, dict[str, str]]] = {Asker.NOBODY: {}}
        """What each asker's requests carry, its cookie or its key, as `httpx` takes it."""
        self._key_id: uuid.UUID | None = None
        self._bike: BikeParts | None = None
        self._document: uuid.UUID | None = None
        self._chat: uuid.UUID | None = None
        self._turn: tuple[uuid.UUID, uuid.UUID] | None = None
        self._goes_on = asyncio.Event()
        self._asking: list[asyncio.Task[httpx.Response]] = []

    def client(self, **carries: Any) -> httpx.AsyncClient:
        """A client of the app's that has nothing but what it is given."""
        return httpx.AsyncClient(
            transport=self.browser._transport, base_url=self.browser.base_url, **carries
        )

    async def everyone(self) -> None:
        """Make the askers, but the session that ended (`a_session_ends`)."""
        guest = self.client()
        assert (await guest.post("/api/session/guest")).status_code == 201
        self._carries[Asker.GUEST] = {"cookies": dict(guest.cookies)}
        for asker, own_plan in OWN_PLAN.items():
            account = self.client()
            self.ids[asker] = await sign_up(account, self.db, plan=own_plan, who=login(asker))
            self._carries[asker] = {"cookies": dict(account.cookies)}
        owner = self.client(**self._carries[Asker.OWNER])
        for asker in (Asker.REVOKED, Asker.KEY):
            made = await owner.post("/api/keys", json={"name": "Script", "password": PASSWORD})
            assert made.status_code == 201, made.text
            self._carries[asker] = {"headers": bearer(made.json()["key"])}
            if asker is Asker.REVOKED:
                revoked = await owner.delete(f"/api/keys/{made.json()['id']}")
                assert revoked.status_code == 204, revoked.text
            else:
                self._key_id = uuid.UUID(made.json()["id"])

    async def a_session_ends(self, account: Asker) -> None:
        """Log in to the account once more, and out again: what `ENDED` carries. The cookie
        is seen to be the account's before the log-out: an empty one would be answered
        as nobody is on every line, which is what an ended session is answered too."""
        browser = self.client()
        assert (await browser.post("/api/session", json=login(account))).status_code == 200
        self._carries[Asker.ENDED] = {"cookies": dict(browser.cookies)}
        still = await self.client(**self._carries[Asker.ENDED]).get("/api/me")
        assert (still.status_code, still.json()["email"]) == (200, login(account)["email"])
        assert (await browser.delete("/api/session")).status_code == 204

    async def ask(
        self,
        asker: Asker,
        operation: str,
        request: Request,
        *,
        may: bool = False,
        another_site: bool = False,
    ) -> httpx.Response:
        """What the asker is answered. As who `may` ask, it carries Meta's proof where the
        request has one, and does what the request has done meanwhile. From `another_site`,
        it is the same request, cookie or key and all, sent by a page of that site."""
        method, path = operation.split(" ")
        carries = self._carries[asker]
        if another_site:
            headers = {**carries.get("headers", {}), "Sec-Fetch-Site": "cross-site"}
            carries = {**carries, "headers": headers}
        sent = {**request.sent, **(request.proof if may else {})}
        asking = self.client(**carries).request(method, path.format(**request.names), **sent)
        try:
            async with asyncio.timeout(PATIENCE_S):
                response, _ = await asyncio.gather(
                    asking, request.meanwhile() if may else nothing()
                )
        except TimeoutError:
            pytest.fail(f"{asker} has no whole answer yet, as one who reads along with a turn")
        return response

    # What the requests name.

    @property
    def key_id(self) -> uuid.UUID:
        """The owner's key that works."""
        assert self._key_id is not None
        return self._key_id

    async def bike(self) -> BikeParts:
        """The owner's conversation, with its questions and their answers."""
        if self._bike is None:
            self._bike = await BikeParts.of(self.db, self.ids[Asker.OWNER])
        return self._bike

    async def document(self) -> uuid.UUID:
        """The owner's document, read, of one passage."""
        if self._document is None:
            self._document = await a_document(
                self.db, self.ids[Asker.OWNER], (None, "The saddle clamp takes 5 Nm.")
            )
        return self._document

    async def chat(self, *, taken_over: bool = False) -> uuid.UUID:
        """A chat of the installation's WhatsApp number's that asked for a person, taken
        over by the account of the inbox where a request needs it so."""
        if self._chat is None:
            self._chat = await a_chat(self.db, PHONE, channel="whatsapp", account=NUMBER)
            await asked(self.db, self._chat, self.clock.now, "Get me a human")
            if taken_over:
                await taken(self.db, self._chat, self.ids[Asker.DESK], self.clock.now)
        return self._chat

    async def turn(self) -> tuple[uuid.UUID, uuid.UUID]:
        """A conversation of the owner's and its turn, whose answer is being written: the
        model holds it half-way, and nothing asked before has stopped it. Another of each
        once that answer went on."""
        if self._turn is None or self._goes_on.is_set():
            self._goes_on = asyncio.Event()
            self.model.script = [TextDelta("Half an "), self._goes_on, TextDelta("answer."), DONE]
            chat = Chat(self.client(**self._carries[Asker.OWNER]))
            self._asking.append(chat.asking())
            await held(self.model)
            self._turn = chat.id, uuid.UUID(await chat.running_turn())
        assert self.model.waiting.is_set(), "the answer was stopped"
        return self._turn

    async def read_along(self) -> None:
        """Let the answer go on once another reads it beside the one who asked for it."""
        _, turn_id = await self.turn()
        await until(lambda: self.followed.count(turn_id) == 2)
        self._goes_on.set()

    async def over(self) -> None:
        """Let what is still under way end while the test's database is there: the answer
        that is being written, and the look a take-over has the chat's own task take."""
        self._goes_on.set()
        chats = [task for task in asyncio.all_tasks() if task.get_name().startswith("chat-")]
        if self._asking or chats:
            await asyncio.wait([*self._asking, *chats], timeout=PATIENCE_S)


async def request_for(operation: str, world: World) -> Request:
    """A request for the operation that whoever may ask is answered a success for, made
    anew each time it is asked. One that isn't here names nothing, is sent nothing, and is
    answered 200."""
    match operation:
        case "POST /api/session/guest":
            return Request(answered=201)
        case "POST /api/session":
            return Request(sent={"json": login(Asker.OWNER)})
        case "DELETE /api/session" | "DELETE /api/sessions":
            return Request(answered=204)
        case "POST /api/account":
            # An address of its own at each ask: one that is taken is refused for that.
            address = f"rider-{new_id()}@example.com"
            return Request(sent={"json": {"email": address, "password": PASSWORD}}, answered=201)
        case "PUT /api/account/password":
            change = {"current_password": PASSWORD, "new_password": "another long password"}
            return Request(sent={"json": change}, answered=204)
        case "PUT /api/instructions":
            return Request(sent={"json": {"text": "Answer in Turkish."}})
        case "POST /api/keys":
            return Request(sent={"json": {"name": "Export", "password": PASSWORD}}, answered=201)
        case "DELETE /api/keys/{key_id}":
            return Request({"key_id": world.key_id}, answered=204)
        case "POST /api/conversations/search":
            return Request(sent={"json": {"query": "saddle"}})
        case "GET /api/conversations/{conversation_id}":
            return Request({"conversation_id": (await world.bike()).conversation.id})
        case "PATCH /api/conversations/{conversation_id}":
            names = {"conversation_id": (await world.bike()).conversation.id}
            return Request(names, {"json": {"title": "Bike parts"}})
        case "DELETE /api/conversations/{conversation_id}":
            return Request({"conversation_id": (await world.bike()).conversation.id}, answered=204)
        case "PUT /api/conversations/{conversation_id}/branch":
            bike = await world.bike()
            shown = {"message_id": str(bike.saddle.id)}
            return Request({"conversation_id": bike.conversation.id}, {"json": shown})
        case "PUT /api/conversations/{conversation_id}/messages/{message_id}/feedback":
            bike = await world.bike()
            names = {"conversation_id": bike.conversation.id, "message_id": bike.chain.id}
            return Request(names, {"json": {"rating": "good"}})
        case "POST /api/conversations/{conversation_id}/turns":
            # A question that follows an answer: a first one, under an id nobody has,
            # begins a conversation of the asker's own.
            bike = await world.bike()
            question = asking("Why that one?", after=str(bike.chain.id))
            return Request({"conversation_id": bike.conversation.id}, {"json": question})
        case "GET /api/conversations/{conversation_id}/turns/{turn_id}/stream":
            conversation_id, turn_id = await world.turn()
            names = {"conversation_id": conversation_id, "turn_id": turn_id}
            return Request(names, meanwhile=world.read_along)
        case "POST /api/conversations/{conversation_id}/turns/{turn_id}/cancel":
            conversation_id, turn_id = await world.turn()
            return Request({"conversation_id": conversation_id, "turn_id": turn_id})
        case "POST /api/documents":
            headers = named("Velora manual.md")
            return Request(sent={"content": MANUAL, "headers": headers}, answered=201)
        case "GET /api/documents/{document_id}":
            return Request({"document_id": await world.document()})
        case "DELETE /api/documents/{document_id}":
            return Request({"document_id": await world.document()}, answered=204)
        case "GET /api/documents/{document_id}/passages/{position}":
            return Request({"document_id": await world.document(), "position": 0})
        case "POST /api/models/{model_id}/warm-up":
            # 204: a server that speaks OpenAI's API is asked to load nothing.
            return Request({"model_id": "standard"}, answered=204)
        case "GET /api/inbox/{chat_id}" | "POST /api/inbox/{chat_id}/take-over":
            return Request({"chat_id": await world.chat()})
        case "POST /api/inbox/{chat_id}/lines":
            chat_id = await world.chat(taken_over=True)
            return Request({"chat_id": chat_id}, {"json": {"text": "Good morning"}}, answered=201)
        case "POST /api/inbox/{chat_id}/hand-back":
            return Request({"chat_id": await world.chat(taken_over=True)})
        case "GET /api/channels/whatsapp/webhook":
            unproven = {name: said for name, said in VERIFIED.items() if name != "hub.verify_token"}
            return Request(sent={"params": unproven}, proof={"params": VERIFIED})
        case "POST /api/channels/whatsapp/webhook":
            body = body_of(delivery(statuses=[]))
            return Request(sent={"content": body}, proof={"headers": {SIGNATURE: signature(body)}})
        case "GET /v1/models/{model}":
            return Request({"model": "standard"})
        case "POST /v1/chat/completions":
            return Request(sent={"json": a_completion()})
        case "POST /v1/messages":
            return Request(sent={"json": a_message(QUESTION)})
        case "POST /v1/messages/count_tokens":
            return Request(sent={"json": counting(QUESTION)})
        case "POST /v1/responses":
            return Request(sent={"json": a_response()})
        case _:
            return Request()


@pytest.fixture
async def world(
    start_app: Any,
    settings: Settings,
    db: AsyncSession,
    clock: Any,
    lineup: Any,
    catalog: Any,
    plans_with: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[World]:
    """An app of the test's own with everyone who asks it. Its limits on sign-ups and on
    password attempts are out of reach, which nine askers would meet."""
    many = Rate.parse("1000/hour")
    everything_on = settings.model_copy(
        update={**FOUR, "limit_signups_per_address": many, "limit_logins_per_email": many}
    )
    plans = plans_with(plans=PLANS, documents=3)
    model = lineup.add("standard", TextDelta("The saddle."), DONE)
    browser = await start_app(
        everything_on,
        plans=plans,
        catalog=lineup.catalog(embedder=catalog.embedder),
        whatsapp=client_of(Meta()),
    )
    # The number reads what waited for it once, at its start, in a task of its own: that
    # ends before anything here can fail. An app shut down in that task's first moments,
    # as after askers that couldn't be made, leaves a connection half made, which holds
    # the drop of the test's database up for a minute, in every test of this file.
    taking_up = [task for task in asyncio.all_tasks() if task.get_name() == "whatsapp"]
    assert taking_up, "the number's task at its start has another name"
    await asyncio.wait(taking_up, timeout=PATIENCE_S)
    made = World(browser, db, clock, plans, model)
    follow = TurnEvents.follow

    def noted(events: TurnEvents, turn_id: uuid.UUID) -> Any:
        made.followed.append(turn_id)
        return follow(events, turn_id)

    monkeypatch.setattr(TurnEvents, "follow", noted)
    await made.everyone()
    yield made
    await made.over()


# --- A route nobody listed --------------------------------------------------------------


class UnknownRouteError(Exception):
    """The app holds a route of a kind the walk doesn't know."""


def operations_of(router: Any, prefix: str = "") -> Iterator[str]:
    """Every operation a router holds, a method and the path as its route writes it, those
    of the routers it includes too, however deep.

    A route of any other kind raises: a mount, a websocket, a host, an endpoint that takes
    every method, and the files of a page (`APIRouter.frontend`), which the framework keeps
    apart from the rest. None is passed over: whoever adds the first of a kind says here
    how it is listed."""
    for route in [*router.routes, *router._low_priority_routes]:
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from operations_of(included, prefix + route.include_context.prefix)
        elif isinstance(route, Route) and route.methods:
            for method in sorted(route.methods):
                yield f"{method} {prefix}{route.path_format}"
        else:
            raise UnknownRouteError(f"no line of the list can say who may ask {route!r}")


def app_behind(client: httpx.AsyncClient) -> FastAPI:
    transport = client._transport
    assert isinstance(transport, httpx.ASGITransport)
    app: Any = transport.app
    assert isinstance(app, FastAPI)
    return app


async def test_every_operation_the_app_holds_is_on_the_list_and_no_other(
    client: httpx.AsyncClient,
) -> None:
    """By the app's own routes, and never by its description, which leaves some out."""
    held_by_the_app = set(operations_of(app_behind(client).router))
    listed = [line.operation for line in LISTED]

    assert held_by_the_app - set(listed) == set(), "on no line of the list: who may ask it?"
    assert set(listed) - held_by_the_app == set(), "on the list, and the app no longer holds it"
    assert len(listed) == len(set(listed)), "an operation has more than one line"


async def test_the_app_holds_what_its_description_says_and_beyond_it_what_the_list_says(
    client: httpx.AsyncClient,
) -> None:
    """How an app holds the routers it includes is the framework's own business, and may
    change: a walk that no longer found their routes would find none unlisted."""
    found = set(operations_of(app_behind(client).router))
    description = (await client.get("/api/openapi.json")).json()
    described = {
        f"{method.upper()} {path}"
        for path, operations in description["paths"].items()
        for method in operations
    }

    assert len(described) >= 40
    assert described - found == set(), "described, and not found among the app's routes"
    assert found - described == {line.operation for line in LISTED if not line.described}


async def endpoint(_: Any) -> PlainTextResponse:
    return PlainTextResponse("Here.")


def test_the_routes_of_a_router_are_found_under_each_prefix_it_is_included_with() -> None:
    """However deep, and those that are left out of the description among them."""
    inner, outer, app = APIRouter(prefix="/inner"), APIRouter(prefix="/outer"), FastAPI()
    inner.add_api_route("/{thing}", endpoint, methods=["PUT"])
    inner.add_api_route("/hidden", endpoint, include_in_schema=False)
    outer.include_router(inner, prefix="/between")
    app.include_router(outer, prefix="/first")
    bare = set(operations_of(FastAPI().router))

    assert set(operations_of(app.router)) - bare == {
        "PUT /first/outer/between/inner/{thing}",
        "GET /first/outer/between/inner/hidden",
    }


@pytest.mark.parametrize(
    "add",
    [
        lambda router, _: router.mount("/files", FastAPI()),
        lambda router, _: router.add_api_websocket_route("/ws", endpoint),
        lambda router, _: router.host("files.example.org", FastAPI()),
        lambda router, folder: router.frontend("/", directory=folder),
        lambda router, _: router.routes.append(Route("/any", FastAPI())),
    ],
    ids=["a mount", "a websocket", "a host", "a page's files", "an endpoint of every method"],
)
def test_a_route_of_a_kind_the_walk_doesnt_know_is_never_passed_over(
    add: Callable[[Any, Path], Any], tmp_path: Path
) -> None:
    """Added to the app itself, or to a router it includes."""
    app, including, router = FastAPI(), FastAPI(), APIRouter()
    add(app.router, tmp_path)
    add(router, tmp_path)
    including.include_router(router)

    for holding in (app, including):
        with pytest.raises(UnknownRouteError):
            list(operations_of(holding.router))


async def test_the_docs_page_has_no_page_for_a_sign_in_by_oauth_to_come_back_to(
    client: httpx.AsyncClient,
) -> None:
    """The framework adds one unless it is told not to, outside `/api`: nobody listed it.
    The docs page itself is there, and names none."""
    path = "/docs/oauth2-redirect"
    got, head = await client.get(path), await client.head(path)
    page = await client.get("/api/docs")

    for response in (got, head):
        assert (response.status_code, response.headers["content-type"]) == (404, PROBLEM)
    assert got.json() == problem(404, "Not Found")
    assert page.status_code == 200
    assert "swagger-ui" in page.text
    assert "oauth2" not in page.text


# --- Every route, asked as each asker ---------------------------------------------------


def problem(status: int, says: str) -> dict[str, Any]:
    """A problem document that says nothing more."""
    title = HTTPStatus(status).phrase
    return {"type": "about:blank", "title": title, "status": status, "detail": says}


def as_answered(response: httpx.Response) -> tuple[Any, ...]:
    """An answer as it is compared: its status, and of a refusal its media type, what it
    says it takes, and its whole body."""
    if response.is_success:
        return (response.status_code,)
    challenge = response.headers.get("www-authenticate")
    media_type = response.headers["content-type"]
    return (response.status_code, media_type, challenge, response.json())


def refusal(line: Line, refused: Refused, response: httpx.Response) -> tuple[Any, ...]:
    """The refusal, in the form of the surface the operation is on, as `as_answered` has
    it: a problem document, or under `/v1/` OpenAI's error, or Anthropic's on the messages'
    paths, which says the id of the request that `response` answers."""
    status, says = refused.status, refused.says
    assert says is not None
    challenge = "Bearer" if line.who == "program" and status == 401 else None
    _, path = line.operation.split(" ")
    if path.startswith("/v1/messages"):
        said = anthropics(says, "authentication_error", of=response)
        return (status, JSON, challenge, said)
    if path.startswith("/v1/"):
        return (status, JSON, challenge, openais(says, code="invalid_api_key"))
    return (status, PROBLEM, challenge, problem(status, says))


def refused_from_another_site(operation: str) -> bool:
    """Whether a page of another site is refused it, whatever its line says: what may
    change something, under `/api/`."""
    method, path = operation.split(" ")
    return path.startswith("/api/") and method not in ("GET", "HEAD", "OPTIONS")


@pytest.mark.parametrize("line", LISTED, ids=[line.operation for line in LISTED])
async def test_every_asker_is_answered_as_the_list_says(line: Line, world: World) -> None:
    """The refused ask first, each by a request that is right in everything else, and
    whoever may ask it last: that success says that the request was right, and that no
    refusal before it took away what it names, as a delete, a revoke or a stop that a
    stranger got done would. A change that leaves that request a success, a stranger's
    rename answered 404, isn't seen here: what a route does is for its own tests."""
    may = MAY[line.who]
    answers = {asker: answer_to(asker, line, world.plans) for asker in Asker}
    refused = [asker for asker in Asker if isinstance(answers[asker], Refused)]
    let_in = [asker for asker in Asker if asker not in refused and asker is not may]
    await world.a_session_ends(Asker.DESK if may is Asker.DESK else Asker.OWNER)
    found: dict[str, Any] = {}
    expected: dict[str, Any] = {}

    async def look(name: str, asker: Asker, answer: Answer, **how: bool) -> None:
        request = await request_for(line.operation, world)
        response = await world.ask(asker, line.operation, request, **how)
        found[name] = as_answered(response)
        if answer is None:
            expected[name] = (request.answered,)
        elif isinstance(answer, int):
            expected[name] = (answer,)
        elif answer.says is not None:
            expected[name] = refusal(line, answer, response)
        else:
            nobodys = await world.ask(asker, line.operation, request.of_nobodys(), **how)
            expected[name] = (404, PROBLEM, None, as_answered(nobodys)[-1])

    for asker in refused:
        await look(asker, asker, answers[asker])
    of_another_site: Answer = None if line.who == "signed" else answers[may]
    if refused_from_another_site(line.operation):
        of_another_site = Refused(403, FROM_ANOTHER_SITE)
    await look("a page of another site", may, of_another_site, may=True, another_site=True)
    for asker in let_in:
        await look(asker, asker, answers[asker], may=True)
    if line.who == "signed":
        await look("Meta", may, None, may=True)
    elif may not in refused:
        await look(may, may, answers[may], may=True)

    assert found == expected


WITH_TWO_IDS = [
    line for line in LISTED if line.who == "owner" and line.operation.count("_id}") == 2
]


@pytest.mark.parametrize("line", WITH_TWO_IDS, ids=[line.operation for line in WITH_TWO_IDS])
async def test_a_message_or_a_turn_isnt_found_in_another_accounts_conversation(
    line: Line, world: World
) -> None:
    """The other account names a conversation of its own, and then the owner's message or
    turn: it is answered as for one nobody has, and not as for a conversation that isn't
    its own. The owner, who names both of its own, is let in after it."""
    request = await request_for(line.operation, world)
    own = await started(world.db, world.ids[Asker.ACCOUNT])
    in_its_own = replace(request, names={**request.names, "conversation_id": own.id})
    nobodys = in_its_own.of_nobodys(but="conversation_id")

    the_owners, no_ones, in_the_owners = [
        await world.ask(Asker.ACCOUNT, line.operation, asked_with)
        for asked_with in (in_its_own, nobodys, request)
    ]
    let_in = await world.ask(Asker.OWNER, line.operation, request, may=True)

    assert the_owners.status_code == 404
    assert as_answered(the_owners) == as_answered(no_ones)
    assert the_owners.json()["detail"] != in_the_owners.json()["detail"]
    assert as_answered(let_in) == (request.answered,)


# --- The list, as people read it --------------------------------------------------------


WORDS_HEAD = "| Word | Who may ask | What the others are answered |"
LIST_HEAD = "| Operation | Who may ask |"
"""The first lines of the page's two tables."""


def test_the_docs_table_is_the_list_in_its_order() -> None:
    """`docs/architecture.md`, "Who may ask what": the words, each once with what it means,
    and every operation with its word."""
    lines = ARCHITECTURE.read_text().splitlines()

    def rows(head: str) -> list[str]:
        """The rows of the table under `head`, its first line."""
        below = lines[lines.index(head) + 2 :]
        return below[: next(n for n, line in enumerate(below) if not line.startswith("|"))]

    words = [re.fullmatch(r"\| `(\w+)` \| .+ \| .+ \|", row) for row in rows(WORDS_HEAD)]
    operations = [re.fullmatch(r"\| `(\w+ /\S+)` \| `(\w+)` \|", row) for row in rows(LIST_HEAD)]

    assert [found and found.group(1) for found in words] == list(WORDS)
    assert [found and found.groups() for found in operations] == [
        (line.operation, line.who) for line in LISTED
    ]
