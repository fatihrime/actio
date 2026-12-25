"""Routes for API keys.

- `POST /api/keys`: make a key, with the account's password, shown whole in this answer
  alone;
- `GET /api/keys`: the account's keys, how many its plan allows, and the keys it
  revoked last;
- `DELETE /api/keys/{key_id}`: revoke one, whose row is kept, without its hash;
- `GET /api/key`: what the key a request carries is, whose, on which plan, and what that
  plan lets it ask of the developer gateway.

The first three take a session, never a key: a key can't make, list or revoke keys. The
first takes the account's password too, so that a session alone can't make a key, and
counts the attempt as a login's (ADR 0033, revision of 2026-12-03). The fourth takes a
key, and ignores a session's cookie (`CurrentKey`). How many keys an
account may have is its plan's to say, asked when a key is made and at every use of
one: a guest has none, whatever its plan says (ADR 0033). Each key says what the
requests asked with it have cost, and how many were counted, as its row has them
(ADR 0041), a revoked one too, which the list says apart (ADR 0042).
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field, StringConstraints

from actio.api.body import Body
from actio.api.dependencies import (
    NO_KEY,
    NO_SESSION,
    CurrentKey,
    CurrentPrincipal,
    Database,
    NewId,
    Now,
    PasswordHashing,
    Usage,
    keys_allowed,
    no_keys_on,
)
from actio.api.described import Described
from actio.api.identity import TOO_MANY_PASSWORDS, too_many_waiting
from actio.api.problems import Problem
from actio.api.rate_limits import Limits
from actio.api.usage import PlanOut
from actio.identity import accounts, keys
from actio.identity.models import ApiKey
from actio.identity.passwords import MAX_LENGTH, TooManyWaitingError

router = APIRouter(tags=["keys"])

NAME_MAX = 64
"""The longest name a key may have, in characters."""

REVOKED_LISTED = 50
"""How many of an account's revoked keys `GET /api/keys` lists at the most, the one
revoked last first. Those revoked before them are kept, and not listed."""

WRONG_PASSWORD = "The password is wrong."  # noqa: S105 - words for people, no password
"""Why a key isn't made, when the password sent with it isn't the account's: said as the
403's `detail`, and as the problem of the member it names in `errors`."""


class KeySpent(Described):
    """What the requests asked with a key have cost, added up as each was counted. The sum
    begins with the key's first request, or, for a key made before these sums were kept,
    where they began."""

    credits: int
    """In credits, as the usage limits count them: what each of those requests cost,
    added up. It never starts over, as a session's and a week's usage do: `GET /api/usage`
    says what the account has used of each of those, by its own chats and all of its keys
    together."""
    requests: int
    """How many requests are in that sum. One that was refused, or whose model failed,
    cost nothing and isn't among them, but for the three failures that are counted for
    what the model wrote: a call of a tool that was required and not made, an answer
    refused for the model's use of tools, and a call of a tool by a model that was
    offered none. One that a model answered for nothing is."""


class KeyOut(Described):
    """An API key, as its account sees it in a list: never the key itself."""

    id: uuid.UUID
    """The key's id, which `DELETE /api/keys/{key_id}` revokes it by, unless it is
    revoked already."""
    name: str
    """What its account called it when it was made."""
    prefix: str
    """The key's first twelve characters, such as `act_7Qm2xZp9`: enough for whoever
    holds the key to tell which one it is, and not enough to use it."""
    created_at: datetime
    last_used_at: datetime | None
    """When a request last carried the key while it worked, written at most once a
    minute: used again within the minute, it keeps the time of the use before. Empty
    if no request has."""
    spent: KeySpent
    """What the key's requests have cost so far, and how many were counted."""

    @classmethod
    def of(cls, key: ApiKey) -> "KeyOut":
        return cls(
            id=key.id,
            name=key.name,
            prefix=key.prefix,
            created_at=key.created_at,
            last_used_at=key.last_used_at,
            spent=KeySpent(credits=key.spent_credits, requests=key.spent_requests),
        )


class NewKey(KeyOut):
    """A key that was just made, with the key itself."""

    key: str
    """The whole key, to send as `Authorization: Bearer …` or in `x-api-key`. This
    answer is the only one that ever holds it: Actio keeps only what recognizes it, and
    can't show it again. Keep it as a password is kept."""


class RevokedKey(KeyOut):
    """A key you revoked: a request that carries it is refused from then on, as a key
    that never was, and it can't be brought back. `spent` is what its requests cost: a
    request that was under way when it was revoked is added once it ends."""

    revoked_at: datetime
    """When it was revoked."""

    @classmethod
    def of(cls, key: ApiKey) -> "RevokedKey":
        assert key.revoked_at is not None  # noqa: S101 - the list's split is by it, fresh
        return cls(**KeyOut.of(key).model_dump(), revoked_at=key.revoked_at)


class KeyList(Described):
    keys: list[KeyOut]
    """Your keys that aren't revoked, oldest first: those that count against
    `at_most`."""
    at_most: int
    """How many keys your plan lets you have at once: 0 for a guest, and for a plan that
    allows none. A key of an account whose plan allows none stops working, and is
    still listed, to be revoked."""
    revoked: list[RevokedKey]
    """The keys you revoked, the one revoked last first, 50 at the most, each with what
    it had spent. None of them works, and none can be brought back."""
    more_revoked: bool
    """Whether you have revoked more keys than `revoked` lists: the ones revoked before
    them are kept all the same, and aren't listed here."""


class KeyAccount(Described):
    """The account a key belongs to."""

    id: uuid.UUID
    email: str
    """Its email address."""


class KeyLimits(Described):
    """How often, and how many requests at once, the plan of the key's account lets one
    key ask the developer gateway. Each key of the account has the whole of each, and a
    key's chat completions, its messages and its responses are counted together."""

    requests_a_minute: int | None
    """How many chat completions, messages and responses the key may ask for in a minute:
    that many at once, and then one more each time that share of the minute passes, one a
    second for 60. One counts whether it is answered or not, unless it is refused for its
    form, for something it asks that isn't taken here, or for naming no model on offer.
    Nothing else the key asks counts. Empty when the plan sets no such limit."""
    answers_at_once: int | None
    """How many requests the key may have under way at once, each from when its pace
    lets it in until it is answered. Empty when the plan sets no such limit."""


class KeyInUse(KeyOut):
    """The key a request carries: what it is, whose it is, the plan that lets it be
    used, and what that plan lets it ask."""

    account: KeyAccount
    plan: PlanOut
    """The plan of the key's account, as `GET /api/usage` names it."""
    limits: KeyLimits
    """What the plan lets the key ask of the developer gateway, as it says now: a change
    of plan holds from the key's next request."""


class MakeKey(Body):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_MAX)
    ]
    """What to call the key, so that you can tell it from your others: 1 to 64
    characters, without the spaces around them. Two keys may have the same name."""
    password: str = Field(max_length=MAX_LENGTH)
    """Your account's password, asked again: a session alone, as a browser left logged
    in or a cookie that was stolen, can't make a key. Each try counts against the
    password attempts of your account, as a login does, whether the password is right or
    wrong."""


@router.post(
    "/api/keys",
    status_code=201,
    responses={
        **NO_SESSION,
        403: {
            "description": "A guest can't make API keys, nor an account whose plan allows"
            " none; or the password is wrong, and `errors` names `body.password`."
        },
        409: {"description": "You have as many API keys as your plan allows, or more."},
        **TOO_MANY_PASSWORDS,
    },
)
async def make_key(
    body: MakeKey,
    principal: CurrentPrincipal,
    db: Database,
    usage: Usage,
    passwords: PasswordHashing,
    limits: Limits,
    now: Now,
    new_id: NewId,
) -> NewKey:
    """Make an API key, with your account's password. The answer holds the whole key,
    `key`, and no other answer ever will: keep it.

    403 for a guest, and for an account whose plan allows no keys, which cost no
    password attempt; then the attempt is counted, and 429 after too many password
    attempts for this account, logins and changes of the password included: every
    attempt counts, right or wrong, and a refused one isn't checked, so the right
    password gets a 429 too. 403 for a wrong password, whose `errors` names
    `body.password`; 409 when the account has as many keys as its plan allows, or more.
    Nothing is made then."""
    # An account always has an address, and a guest never has one.
    if principal.is_guest or principal.email is None:
        raise Problem(403, "A guest can't make API keys. Sign up first, with POST /api/account.")
    plan, at_most = keys_allowed(
        usage.plans, is_guest=principal.is_guest, own_plan=principal.own_plan
    )
    if at_most == 0:
        raise Problem(403, no_keys_on(plan))
    # Counted before the work, right or wrong, as a login is; refused, it is never
    # checked (ADR 0033, revision of 2026-12-03).
    await limits.make_key(principal.email)
    try:
        right = await accounts.has_password(
            db, passwords, user_id=principal.user_id, password=body.password
        )
    except TooManyWaitingError:
        raise too_many_waiting() from None
    if not right:
        raise Problem(
            403,
            WRONG_PASSWORD,
            errors=[{"where": "body.password", "problem": WRONG_PASSWORD}],
        )
    try:
        text, made = await keys.make(
            db,
            user_id=principal.user_id,
            name=body.name,
            at_most=at_most,
            key_id=new_id(),
            now=now,
        )
    except keys.TooManyKeysError as error:
        raise Problem(409, _too_many(error.held, error.at_most, plan.title)) from None
    await db.commit()
    return NewKey(**KeyOut.of(made).model_dump(), key=text)


@router.get("/api/keys", responses=NO_SESSION)
async def list_keys(principal: CurrentPrincipal, db: Database, usage: Usage) -> KeyList:
    """Your API keys that aren't revoked, oldest first, each by its prefix and never
    whole, and how many your plan lets you have; and apart from them the keys you
    revoked, the one revoked last first, each with what it had spent."""
    _, at_most = keys_allowed(usage.plans, is_guest=principal.is_guest, own_plan=principal.own_plan)
    found = await keys.listed(db, principal.user_id, revoked_at_most=REVOKED_LISTED)
    return KeyList(
        keys=[KeyOut.of(key) for key in found.not_revoked],
        at_most=at_most,
        revoked=[RevokedKey.of(key) for key in found.revoked],
        more_revoked=found.more_revoked,
    )


@router.delete(
    "/api/keys/{key_id}",
    status_code=204,
    responses={
        **NO_SESSION,
        404: {"description": "You have no API key with this id, or it is revoked already."},
    },
)
async def revoke_key(
    key_id: uuid.UUID, principal: CurrentPrincipal, db: Database, now: Now
) -> None:
    """Revoke an API key: from the next request it is answered as one that never was,
    and `GET /api/keys` lists it under `revoked`, with what it had spent. There is no
    way back."""
    if not await keys.revoke(db, key_id=key_id, user_id=principal.user_id, now=now):
        raise Problem(404, "You have no API key with this id, or it is revoked already.")
    await db.commit()


@router.get("/api/key", responses=NO_KEY)
async def get_key(used: CurrentKey) -> KeyInUse:
    """What the API key this request carries is, whose it is, the plan that lets it be
    used, and how often and how many at once that plan lets it ask the developer gateway.
    It takes a key, in `Authorization: Bearer …` or in `x-api-key`, and no session: a
    session's cookie is not looked at. It takes nothing of the key's pace."""
    holder = used.holder
    return KeyInUse(
        id=holder.key_id,
        name=holder.name,
        prefix=holder.prefix,
        created_at=holder.created_at,
        last_used_at=holder.last_used_at,
        spent=KeySpent(credits=holder.spent_credits, requests=holder.spent_requests),
        account=KeyAccount(id=holder.user_id, email=holder.email),
        plan=PlanOut(id=used.plan.name, title=used.plan.title),
        limits=KeyLimits(
            requests_a_minute=used.plan.key_requests_a_minute,
            answers_at_once=used.plan.key_answers_at_once,
        ),
    )


def _too_many(held: int, at_most: int, title: str) -> str:
    """Why a key isn't made: the account has as many keys as its plan allows, or more,
    since a plan can be changed under keys that were made before."""
    if held == at_most:
        return (
            f'You have {_keys(held)}, as many as your plan, "{title}", allows. Revoke one to'
            " make another."
        )
    to_revoke = held - at_most + 1
    return (
        f'You have {_keys(held)}, and your plan, "{title}", allows {at_most}. Revoke'
        f" {to_revoke} to make another."
    )


def _keys(count: int) -> str:
    return "1 API key" if count == 1 else f"{count} API keys"
