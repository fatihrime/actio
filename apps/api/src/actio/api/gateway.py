"""The developer gateway: routes under `/v1`, in the form OpenAI's API has, for a program
that carries an API key (ADR 0034).

- `GET /v1/models`: every model on offer;
- `GET /v1/models/{model}`: one of them, by all that follows in the path: an id with a
  slash in it is one id, and a model nobody offers;
- `POST /v1/chat/completions`: a whole answer to the request's messages (ADR 0035).

Each takes a key, any key that works, and no session: a session's cookie is not looked
at (`CurrentKey`). A model is named by its name in the models file, and the list is the
catalog's alone: no model's server is asked, and nothing is waited for. Whether a model
can answer right now is `GET /api/models`'s to say. Every error here is OpenAI's, made
from the `Problem` raised, wherever it was raised (`actio.api.problems`). Nothing is
counted against a rate limit: a route that refuses whoever has no key that works is not
one that anyone can call (ADR 0033).

A chat completion is asked as a turn is (`actio.api.turns.start_turn`), in its order,
before a model is asked: the model's chain by what is known of it, the room, the
providers' budgets, a provider's own wait and the breakers, by the one rule
(`Chain.asked_with`); then the credits, held for the key's account at the asked model's
price, whoever answers. A refusal on the way leaves nothing behind. It runs in the
app's `TurnRunner`, as a `request`, so that a shutdown ends it as it ends a turn, and
the route waits for it: a program that hangs up stops its model, since nobody else can
read the answer. Nothing of it is stored but what it cost, its row of the usage ledger
(`actio.chat.relay`). Not passed, on purpose: the chat's rate limit, a person's pace,
and the plan's answers at once, counted from turns' rows.
"""

import asyncio
import logging
import math
import uuid
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import Receive

from actio.api import openai_format
from actio.api.catalog import not_ready
from actio.api.dependencies import (
    NO_KEY,
    AppResources,
    Clock,
    CurrentKey,
    Database,
    Models,
    NewId,
    Now,
    Runner,
    Usage,
)
from actio.api.openai_format import (
    ChatCompletion,
    ChatCompletionRequest,
    OpenAIModel,
    OpenAIModelList,
)
from actio.api.problems import Problem
from actio.api.rate_limits import in_words
from actio.api.usage import UNAVAILABLE
from actio.catalog import Asked, ModelStatus, OfferedModel, Spent
from actio.chat import answering, relay
from actio.chat.answering import Asking, Halt
from actio.chat.relay import Relayed
from actio.chat.running import TurnRunner
from actio.core.budget import Budgets, BudgetsUnavailableError
from actio.identity.keys import KeyHolder
from actio.usage.limits import (
    Account,
    LimitReachedError,
    Reserved,
    UsageLimits,
    UsageUnavailableError,
)
from actio_llm import ChatRequest, prompt_tokens

logger = logging.getLogger(__name__)
router = APIRouter(tags=["gateway"])

NO_SUCH_MODEL = "No model is called that. GET /v1/models lists them."

NOT_OFFERED: dict[int | str, dict[str, Any]] = {
    404: {"description": "No model is called that. `code` says `model_not_found`."}
}

CANT_REASON = (
    'This model can\'t reason before it answers: leave `reasoning_effort` out, or send "none".'
)

STOPPING = "This server is stopping, and the answer wasn't finished. Try again in a moment."
"""For the 503 of a request a shutdown ended before its model had finished."""

GONE = 499
"""The status of the response to a program that hung up, as some servers write it: no
status of HTTP's own says it."""


@dataclass(frozen=True, slots=True)
class _Failed:
    """How the route answers a request whose model failed."""

    status: int
    said: str | None = None
    """The words, where they aren't those a failed turn is told (`EXPLANATIONS`)."""
    code: str | None = None
    param: str | None = None


FAILED = {
    "model_unavailable": _Failed(503),
    "model_missing": _Failed(503),
    "model_too_slow": _Failed(504),
    "answer_interrupted": _Failed(502),
    "model_error": _Failed(502),
    "model_refused": _Failed(400),
    "context_overflow": _Failed(
        400,
        "These messages are too long for the model. Send fewer, or shorter ones.",
        code="context_length_exceeded",
        param="messages",
    ),
}
"""A model that failed, by the code its failure is stored under (`answering.code_for`),
as the route answers it."""


@router.get("/v1/models", responses=NO_KEY)
async def list_gateway_models(_: CurrentKey, catalog: Models) -> OpenAIModelList:
    """Every model on offer, in the form OpenAI's API lists its own, by the names to ask
    for them by, in the order `GET /api/models` lists them in. Whether each can answer
    right now isn't said here: `GET /api/models` says it."""
    return openai_format.model_list(offered.name for offered in catalog)


# The rest of the path, slashes and all: an SDK sends `openai/gpt-oss-20b` as one id, and
# a parameter that ended at a slash left it to the framework's own 404, which names no
# model and has no `code`.
@router.get("/v1/models/{model:path}", responses={**NO_KEY, **NOT_OFFERED})
async def get_gateway_model(model: str, _: CurrentKey, catalog: Models) -> OpenAIModel:
    """One model on offer, by the name to ask for it by, in the form OpenAI's API gives
    one. 404 for a model nobody offers."""
    # By its name as it is: `catalog.get` takes no name at all for the default model's,
    # and nothing comes after `/v1/models/` in a path that ends there.
    if model not in {offered.name for offered in catalog}:
        # Not repeated: a path's text has no bound.
        raise Problem(404, NO_SUCH_MODEL, code="model_not_found")
    return openai_format.model(model)


@router.post(
    "/v1/chat/completions",
    response_model=ChatCompletion,
    responses={
        400: {
            "description": "The body isn't of the expected form, or holds a member that "
            "isn't taken here, such as `stream: true`: `param` names where, as the "
            "request wrote it. Or reasoning is asked of a model that can't reason, or the "
            "model's server refused the request, or the messages are too long for the "
            "model, which `code` says as `context_length_exceeded`."
        },
        **NO_KEY,
        **NOT_OFFERED,
        429: {
            "description": "The usage limit of the key's account is reached: `code` says "
            "`insufficient_quota`, `x-should-retry` says `false`, and `Retry-After` how "
            "long until it starts over, unless the request alone needs more than the "
            "plan allows. Or no model that could answer can take the request right now, "
            "the installation having reached the limits of its models' providers: `code` "
            "says `rate_limit_exceeded`, and `Retry-After` how long to wait."
        },
        502: {"description": "The model's answer broke off, or its server failed."},
        503: {
            "description": "The model can't answer right now, nor can any model asked in "
            "its place. Or usage can't be counted right now, or this server is stopping, "
            "and the answer wasn't finished."
        },
        504: {"description": "The model took too long, and wrote no answer."},
    },
)
async def create_chat_completion(
    body: ChatCompletionRequest,
    key: CurrentKey,
    request: Request,
    db: Database,
    catalog: Models,
    usage: Usage,
    runner: Runner,
    resources: AppResources,
    clock: Clock,
    now: Now,
    new_id: NewId,
) -> ChatCompletion | Response:
    """A whole answer to the request's messages, in the form OpenAI's API gives a chat
    completion. Not streamed, and with no tools.

    When the model can't answer before its first word, a model asked in its place does,
    as `GET /api/models` lists them (`then`): the answer's `model` names the model that
    wrote it. The request costs what a request to the model named costs, whoever
    answers, and its credits are counted for the key's account, as the usage limits of
    its plan allow: `GET /api/usage` says how much is left. Its messages and its answer
    are kept nowhere.

    A program that closes the connection before the answer is whole stops the model:
    what it had written is counted all the same."""
    if (refused := openai_format.refused(body)) is not None:
        raise Problem(400, refused.message, param=refused.param)
    # By its name as it is, as `GET /v1/models/{model}`: never the default model's.
    if body.model not in {offered.name for offered in catalog}:
        raise Problem(404, NO_SUCH_MODEL, code="model_not_found")
    offered = catalog.get(body.model)
    # The model, and those that stand in for it, by what is known, as a turn's start:
    # a program waits for this too, and the walk moves on when an old `ready` was wrong.
    chain = await catalog.chain_as_known(offered.name, now=now)
    if not chain.ready:
        raise not_ready(offered.name, chain.status.state)
    # Whether reasoning can be asked for is the first ready one's to say, as for a turn.
    thinking = openai_format.thinks(body)
    if thinking and not chain.ready[0][1].thinking:
        raise Problem(400, CANT_REASON, param="reasoning_effort")
    messages = openai_format.messages_of(body)
    # Actio's guess at the prompt, made once: what the credits are held by, each model's
    # room is held against, and a request is first counted as in a model's budget.
    tokens = prompt_tokens(messages)
    request_id = new_id()
    # As a turn's start does, in its order: the look, a provider's own wait, the
    # breakers, and the one rule.
    try:
        spent = await chain.look(resources.budgets, tokens, now=now)
        unread = None
    except BudgetsUnavailableError as error:
        spent, unread = {}, type(error.__cause__).__name__
    spent = chain.with_own_waits(spent, now)
    failing = chain.failing(now)
    asked = chain.asked_with(tokens, spent, failing)
    if asked.refused is not None:
        # Before the credits are touched: nothing of the request is left behind.
        logger.warning(
            "request %s: no model has budget left for the request, which is refused for"
            " about %d s: %s",
            request_id,
            asked.refused.seconds,
            _waits(asked),
        )
        raise _no_budget(asked.refused)
    # The credits are held for the asked model, at its price, whoever answers, and for no
    # longer an answer than the request asks for.
    reserved = await _reserve(
        usage, db, key.holder, request_id, offered, tokens, openai_format.most_written(body), now
    )
    # Nothing was written, and the connection goes back: none is held while the model
    # writes.
    try:
        await db.commit()
    except Exception:
        await usage.release(reserved, now=now)  # the request never started
        raise
    _say_how_asked(request_id, chain.passed_over, asked, tokens, unread)
    stop = openai_format.stops(body)
    asking = [
        Asking(
            model,
            ChatRequest(
                model=model.model,
                messages=messages,
                # No more than was held for the asked model, whoever answers.
                max_output_tokens=min(model.max_output_tokens, reserved.max_output_tokens),
                context_window=model.context_window,
                # Each by its own status: one that can't reason must not be told anything.
                thinking=thinking if status.thinking else None,
                temperature=body.temperature,
                top_p=body.top_p,
                seed=body.seed,
                stop=stop,
            ),
        )
        for model, status in asked.models
    ]
    outcome: asyncio.Future[Relayed] = asyncio.get_running_loop().create_future()
    runner.start(
        request_id,
        _asked(
            outcome,
            asking,
            model=offered.name,
            account=key.holder.user_id,
            request_id=request_id,
            open_session=resources.database,
            clock=clock,
            usage=usage,
            reserved=reserved,
            budgets=resources.budgets,
            tokens=tokens,
        ),
        kind="request",
    )
    gone = await _answered_or_gone(outcome, request.receive, runner, request_id)
    relayed = _relayed(outcome)
    if gone:
        # Nobody reads this: the program has hung up, and the server sends nothing, nor
        # writes its access line, to a connection that is gone. Its model was stopped,
        # and what it had written is counted.
        return Response(status_code=GONE)
    ending = relayed.ending
    if ending.status == "failed":
        raise _failed(ending.error)
    if ending.status != "completed":
        raise Problem(503, STOPPING)
    counted = relayed.counted
    return openai_format.completion(
        request_id,
        created=now,
        model=ending.answered_by or offered.name,
        parts=ending.parts,
        finish_reason=ending.finish_reason,
        prompt_tokens=0 if counted is None else counted.input_tokens,
        # As the ledger's row has it: no more read from the cache than was read.
        cached_tokens=0
        if counted is None
        else min(counted.cached_input_tokens, counted.input_tokens),
        completion_tokens=0 if counted is None else counted.output_tokens,
    )


def _asked(
    outcome: asyncio.Future[Relayed],
    asking: Sequence[Asking],
    *,
    model: str,
    account: uuid.UUID,
    request_id: uuid.UUID,
    open_session: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime],
    usage: UsageLimits,
    reserved: Reserved,
    budgets: Budgets,
    tokens: int,
) -> Callable[[Halt], Coroutine[Any, Any, None]]:
    """The work the runner runs for the request: its models asked through `relay`, and
    how that ended handed to `outcome`, a mistake of Actio's own too, which the route
    raises, once. A cancellation from outside cancels `outcome`."""

    async def work(halt: Halt) -> None:
        try:
            relayed = await relay.relay(
                asking,
                model=model,
                account=account,
                request_id=request_id,
                open_session=open_session,
                clock=clock,
                usage=usage,
                reserved=reserved,
                budgets=budgets,
                tokens=tokens,
                halt=halt,
            )
        except Exception as error:  # noqa: BLE001 - handed to the route, which raises it
            # Raised by the route, and logged there with its trace: not by the runner too.
            outcome.set_exception(error)
        else:
            outcome.set_result(relayed)
        finally:
            if not outcome.done():
                outcome.cancel()

    return work


async def _answered_or_gone(
    outcome: asyncio.Future[Relayed], receive: Receive, runner: TurnRunner, request_id: uuid.UUID
) -> bool:
    """Wait for the first of two: the request's outcome, or its program's hang-up. After
    a hang-up, its model is stopped, and the request recorded, before this returns. Says
    whether the program hung up. Leaves no task behind, however it ends."""
    watching = asyncio.create_task(_hang_up(receive), name=f"hang-up-{request_id}")
    either: set[asyncio.Future[Any]] = {outcome, watching}
    try:
        await asyncio.wait(either, return_when=asyncio.FIRST_COMPLETED)
        if outcome.done():
            return False
        # Nobody else can read the answer: its model is stopped, and what it had written
        # is counted.
        await runner.stop(request_id)
        return True
    finally:
        watching.cancel()
        await asyncio.wait({watching})


async def _hang_up(receive: Receive) -> None:
    """Return once the program has hung up. The request's body has been read by then, so
    nothing else comes but that."""
    while (await receive())["type"] != "http.disconnect":
        pass


def _relayed(outcome: asyncio.Future[Relayed]) -> Relayed:
    """How the request ended, once it has: or as a problem when it couldn't be recorded,
    or was cancelled from outside, and a mistake of Actio's own as it came."""
    if outcome.cancelled():
        raise Problem(503, STOPPING)
    if isinstance(outcome.exception(), relay.NotRecordedError):
        raise Problem(503, UNAVAILABLE)
    return outcome.result()


def _failed(code: str | None) -> Problem:
    """The error a request whose model failed with `code` is answered with (`FAILED`)."""
    failed = FAILED.get(code or "", FAILED["model_error"])
    said = failed.said or answering.EXPLANATIONS[code or "model_error"]
    return Problem(failed.status, said, code=failed.code, param=failed.param)


def _no_budget(refused: Spent) -> Problem:
    """The 429 for a request that is refused for now (`Asked.refused`): some ready models
    have room for it, and none of those has budget left for it. `Retry-After` says how
    long until one has, and an SDK waits it out by itself. `code` is the status's,
    `rate_limit_exceeded`."""
    seconds = refused.seconds
    return Problem(
        429,
        "No model can take this request right now: this installation has reached the limits"
        f" of its models' providers. Try again in {in_words(seconds)}.",
        headers={"Retry-After": str(seconds)},
    )


def _waits(asked: Asked) -> str:
    """Each model without budget left for the request, in the chain's order, with its
    wait and its limit in words: names and numbers alone."""
    return ", ".join(
        f"{model.name} for about {short.seconds} s ({short.limit})" for model, short in asked.spent
    )


async def _reserve(
    usage: UsageLimits,
    db: AsyncSession,
    holder: KeyHolder,
    request_id: uuid.UUID,
    offered: OfferedModel,
    prompt: int,
    asked_at_most: int | None,
    now: datetime,
) -> Reserved:
    """Hold the credits the request may cost its key's account, or say as a problem why
    it can't run: for `offered`, the model the request asks, at its price, for a prompt
    of about `prompt` tokens and an answer of no more than its longest, nor than the
    request asked for. The hold lasts as long as a turn's, and is renewed while the
    request runs (`relay.HELD_FOR`)."""
    longest = offered.max_output_tokens
    try:
        return await usage.reserve(
            db,
            # Never a guest's: a key on a guest's row is nobody's (`keys.recognize`).
            Account(holder.user_id, is_guest=False, own_plan=holder.own_plan),
            request_id,
            model=offered.name,
            prompt_tokens=prompt,
            max_output_tokens=longest if asked_at_most is None else min(longest, asked_at_most),
            hold_for=relay.HELD_FOR,
            now=now,
        )
    except UsageUnavailableError:
        raise Problem(503, UNAVAILABLE) from None
    except LimitReachedError as reached:
        raise _limit_reached(reached, now) from None


def _limit_reached(reached: LimitReachedError, now: datetime) -> Problem:
    """The 429 for a request that doesn't fit the usage limits of its key's account:
    `insufficient_quota`, and `x-should-retry: false`, which OpenAI's SDKs heed: the
    account's allowance is its owner's to mind, and trying again before it starts over
    is refused again. `Retry-After` says when it does, unless the request alone needs
    more than the plan allows."""
    window = reached.window  # `session` or `week`: the word reads as it is
    headers = {"x-should-retry": "false"}
    if reached.resets_at is None:
        return Problem(
            429,
            f"This request alone needs more than the plan of this key's account allows in a"
            f" {window}.",
            headers=headers,
            code="insufficient_quota",
        )
    seconds = max(1, math.ceil((reached.resets_at - now).total_seconds()))
    return Problem(
        429,
        f"The usage limit of this key's account is reached for this {window}. It resets in"
        f" {in_words(seconds)}.",
        headers={**headers, "Retry-After": str(seconds)},
        code="insufficient_quota",
    )


def _say_how_asked(
    request_id: uuid.UUID,
    passed_over: Sequence[tuple[OfferedModel, ModelStatus]],
    asked: Asked,
    tokens: int,
    unread: str | None,
) -> None:
    """Say in the log, as a turn's start does, which models are passed over, and why,
    which are asked after the others, and a look at the budgets that couldn't be had:
    names and numbers alone, never a word of the messages."""
    for passed, status in passed_over:
        logger.warning(
            "request %s: model %s is %s, and is passed over", request_id, passed.name, status.state
        )
    for passed in asked.too_small:
        logger.warning(
            "request %s: model %s has room for %d tokens, and the request is about %d: it is"
            " passed over",
            request_id,
            passed.name,
            passed.room,
            tokens,
        )
    if unread is not None:
        logger.warning(
            "request %s: the models' budgets couldn't be read (%s), and each is taken to have"
            " some left",
            request_id,
            unread,
        )
    for passed, short in asked.spent:
        logger.warning(
            "request %s: model %s has no budget left for the request for about %d s (%s): it"
            " is asked after those that have",
            request_id,
            passed.name,
            short.seconds,
            short.limit,
        )
    for passed, said in asked.failing:
        if said.wait is None:
            logger.warning(
                "request %s: model %s is failing, and it is asked after models that aren't"
                " while one request tries it",
                request_id,
                passed.name,
            )
        else:
            logger.warning(
                "request %s: model %s is failing, and for about %d s more it is asked after"
                " models that aren't",
                request_id,
                passed.name,
                said.seconds,
            )
