"""The routes of the models on offer.

`GET /api/models` says what can be chosen, which one is the default, whether each is
ready to answer right now, by itself or through a model that stands in for it (ADR
0028), whether its server is outside this installation (ADR 0104), whether a question to
each can ask for the chat's tools (ADR 0072), what the shortest question to each would
meet right now, and why it wouldn't be given to the model itself first (ADR 0032), and
what each costs. Which models there are, and whether one runs outside, comes from the
models file (`actio.catalog`); whether one is ready, and can call tools, is asked from
its provider, and whether there are tools to offer is the app's toolbox's to say; what a
question would meet is the rule a turn is decided by, with the reads a turn makes; what
it costs is the plans file's (`actio.usage`, ADR 0020), joined to it here.

`POST /api/models/{model_id}/warm-up` has a model's server load it into memory before
the first question to it, so that the question doesn't wait for the load (ADR 0026).
Only the model itself: never one that stands in for it.

This module isn't called `models`: in this application that name is kept for modules
that define database tables.
"""

from typing import Literal

from fastapi import APIRouter, Response

from actio.api.dependencies import (
    NO_SESSION,
    AppResources,
    CurrentPrincipal,
    Models,
    Now,
    Tools,
    Usage,
)
from actio.api.described import Described
from actio.api.problems import Problem
from actio.api.rate_limits import Limits
from actio.catalog import Asked, Chain, Spent, UnknownModelError, look_at_chains
from actio.chat.starting import NOT_READY
from actio.core.budget import BudgetsUnavailableError

router = APIRouter(tags=["models"], responses=NO_SESSION)

SHORTEST_QUESTION = 1
"""The tokens of the shortest question, by Actio's guess at a prompt: what the list says
a question to each model would meet now is said of a request this size, the smallest
there is. Every model has room for it. A longer one may meet something else: it may
wait longer, be given to another model, or be refused where this one isn't; and one
longer than every model's room is asked all the same, where this one may be refused,
since a guess at a request's size never refuses it (ADR 0029), unless every ready
model's provider said to wait (ADR 0030, revision of 2026-12-07)."""

PassedOver = Literal["unreachable", "missing", "limit", "failing"]
"""Why the shortest question to a model wouldn't be given to the model itself first. No
`type` statement: the API's description would have a schema of this name for it."""


def not_ready(model: str, state: str) -> Problem:
    """The 503 for a model that can't answer right now, by its name and its status:
    `missing` or `unreachable`. The words are for a person, the same wherever a turn is
    begun (`actio.chat.starting.NOT_READY`), and `model_status` is for a page that says
    what to do about it."""
    return Problem(503, NOT_READY[state], model=model, model_status=state)


class PriceOut(Described):
    """What a model costs, in credits per million tokens."""

    input: int
    """For what it reads: all that it is sent for an answer, the instructions as well as
    the conversation so far."""
    output: int
    """For what it writes: its answer, and its reasoning."""
    cached_input: int
    """For what its server says it read again from its cache. The same as `input` where
    no other price is stated for it."""


class ModelOut(Described):
    id: str
    """The name to ask for it by, such as `standard`."""
    title: str
    provider: Literal["ollama", "openai-compatible"]
    """What kind of server runs it."""
    model: str
    """Its name on that server: for Ollama, what `ollama pull` takes."""
    outside: bool
    """Whether its server is outside this installation, as a cloud provider's is, so that
    what is asked of it is sent there: by what the models file says of the server, or
    else by the server's address. Of the model itself: a model asked in its place has its
    own."""
    context_window: int
    """How many tokens of a conversation the model takes here: its context window, which
    holds the conversation and its answer, or what its server takes from this
    installation's account in a minute, when that is less. A request larger than that, by
    an estimate of its tokens, isn't sent to it while another model that may answer the
    same question can take it."""
    max_output_tokens: int
    then: list[str]
    """The `id`s of the models asked in its place, in this order, when it can't answer
    before the first word of an answer: its server is away, too busy, or refuses. Empty
    for a model that has none."""
    status: Literal["ready", "missing", "unreachable"]
    """`ready`: its server has it, or one of the models asked in its place can answer.
    Otherwise its own: `missing`, the server answers, but hasn't got this model;
    `unreachable`, the server doesn't answer."""
    thinking: bool
    """Whether a question to it can ask for reasoning: whether, of itself and the models
    asked in its place, the first in that order that can answer right now can reason
    before it answers. That one says it also when another would be given the question
    first (`asked_first`). While none of them can answer, whether it can itself: false
    while its server can't be asked."""
    tools: bool
    """Whether a question to it can ask for the chat's tools: whether this installation
    has any, and, of itself and the models asked in its place, the first in that order
    that can answer right now can call tools. That one says it also when another would be
    given the question first (`asked_first`). While none of them can answer, whether it
    can itself: false while its server can't be asked. A question that asks for tools of
    a model that says false is asked without them, and never refused for it; and a
    question whose model is shown passages of documents, as in a conversation that has
    some, is asked without them, whatever this says."""
    asked_first: str | None
    """The `id` of the model the shortest question to it would be given to first, right
    now: itself, or one of `then`, which is given it while this model can't answer, has
    nothing left of what its provider lets this installation send it, or keeps failing
    while that one doesn't. `null` when nobody would be asked: none of them can answer,
    which `status` says, or the question would be refused for now, which `retry_after`
    says. A longer question may be given to another."""
    failing: bool
    """Whether the model `asked_first` names keeps failing: enough of the latest
    requests to it failed that, for a while, it is asked after models that don't. It is
    given the question first all the same: no model that would do better is there to
    ask before it. False when `asked_first` is `null`."""
    retry_after: int | None
    """For how long the shortest question to it would be refused for now, in whole
    seconds, as the refusal of a question asked now would say: every model that could
    take it has reached what its provider lets this installation send it. `null` when
    the question would be asked, and when none of them can answer. A longer question
    may be refused for longer, or where this one isn't."""
    passed_over: PassedOver | None
    """Why the shortest question to it wouldn't be given to the model itself first, right
    now, also when nobody would be asked. `unreachable`: its own server doesn't answer.
    `missing`: its own server answers, but hasn't got it. Either is said also while
    `status` is `ready`, through a model asked in its place. `limit`: it has nothing left
    of what its provider lets this installation send it. `failing`: it keeps failing, and
    a model asked in its place doesn't. `null` exactly when `asked_first` is its own `id`.
    A longer question may be passed over for its size too (`context_window`)."""
    passed_over_for: int | None
    """With `limit`, for how long, in whole seconds: until the model itself has something
    left for the shortest question. It may be longer than `retry_after`, the shortest such
    wait of it and the models asked in its place. `null` with every other value of
    `passed_over`."""
    price: PriceOut
    """What a question to it is counted at: its own price, also when a model asked in
    its place answers. All three are 0 for a model that costs nothing."""


class ModelList(Described):
    default: str
    """The `id` of the model that is used when a request names none."""
    models: list[ModelOut]


def passed_over(chain: Chain, asked: Asked) -> tuple[PassedOver | None, int | None]:
    """Why the shortest question to the chain's model isn't given to the model itself
    first, and with `limit` for how many whole seconds: both read off what its server
    said and what the rule answered for that question (`Chain.asked_with`), and never
    worked out beside the rule. Nothing exactly when the model is asked first."""
    offered, status = chain.models[0]
    if asked.models and asked.models[0][0].name == offered.name:
        return None, None
    if status.state != "ready":
        return status.state, None
    for model, short in asked.spent:
        if model.name == offered.name:
            return "limit", short.seconds
    # Every model has room for the shortest question, so there is one reason left: its
    # breaker moved it after a model that isn't failing (`Asked.failing` names it).
    return "failing", None


@router.get("/api/models")
async def list_models(
    _: CurrentPrincipal,
    catalog: Models,
    usage: Usage,
    resources: AppResources,
    now: Now,
    toolbox: Tools,
) -> ModelList:
    """The models you can choose from, whether each can answer right now, by itself or
    through a model asked in its place, what a question to each can ask for, what the
    shortest question to each would meet right now, and what each costs.

    Each provider is asked at most every 15 seconds, so this can be fetched often.
    """
    chains = await catalog.chains(now=now)
    # What the providers' plans have left for the shortest question, read for every
    # chain at once: one question to Valkey, and none when no ready model has a budget.
    looked: dict[str, dict[str, Spent]]
    try:
        looked = await look_at_chains(chains, resources.budgets, SHORTEST_QUESTION, now=now)
    except BudgetsUnavailableError:
        # As if nothing were spent, as a turn takes it, and nothing in the log: the page
        # reads this every 5 s while its model can't answer, and a turn says it where it
        # matters.
        looked = {}
    listed = []
    for offered in catalog:
        chain = chains[offered.name]
        first = chain.ready[0][1] if chain.ready else None
        # What the shortest question to it would meet now: the reads a turn's start
        # makes, in its order, and the one rule it is decided by (`starting.begin`). None of
        # them writes anything, or counts as a try of a model.
        spent = chain.with_own_waits(looked.get(offered.name, {}), now)
        failing = chain.failing(now)
        asked = chain.asked_with(SHORTEST_QUESTION, spent, failing)
        asked_first = asked.models[0][0].name if asked.models else None
        why, for_s = passed_over(chain, asked)
        # By its own name: a question to it costs this, whichever of its chain answers.
        # Every model on offer has a price, which the app checked when it started.
        price = usage.plans.price_of(offered.name)
        listed.append(
            ModelOut(
                id=offered.name,
                title=offered.title,
                provider=offered.kind,
                model=offered.model,
                outside=offered.outside,
                # Its room: what the page divides a conversation's tokens by.
                context_window=offered.room,
                max_output_tokens=offered.max_output_tokens,
                then=list(offered.then),
                status="ready" if first is not None else chain.status.state,
                # None ready: its own word, as for a model that has no stand-in.
                thinking=(first or chain.status).thinking,
                # By the same model's word, and only where there are tools to offer: a
                # turn that asks for them offers none from an empty toolbox (ADR 0068).
                tools=bool(toolbox) and (first or chain.status).tools,
                asked_first=asked_first,
                failing=asked_first in failing,
                retry_after=None if asked.refused is None else asked.refused.seconds,
                passed_over=why,
                passed_over_for=for_s,
                price=PriceOut(
                    input=price.input,
                    output=price.output,
                    # Left out of the file: the price of what it reads, as it is counted.
                    cached_input=price.input if price.cached_input is None else price.cached_input,
                ),
            )
        )
    return ModelList(default=catalog.default, models=listed)


@router.post(
    "/api/models/{model_id}/warm-up",
    status_code=202,
    response_class=Response,
    responses={
        202: {
            "description": "The model is being loaded: a load was started, or one is "
            "under way already."
        },
        204: {
            "description": "Nothing was started: the model's kind of server can't be "
            "asked to load a model ahead, or its server is writing as many answers as "
            "it takes, or the model can't answer and a model asked in its place would, "
            "which is never loaded ahead."
        },
        404: {"description": "No model is called that."},
        429: {
            "description": "Too many requests to load a model in a short time. "
            "`Retry-After` says how long to wait."
        },
        503: {
            "description": "The model can't answer right now, nor can any model asked "
            "in its place: `model_status` says why the model itself can't. Or requests "
            "can't be counted right now."
        },
    },
)
async def warm_up(
    model_id: str, principal: CurrentPrincipal, catalog: Models, limits: Limits, now: Now
) -> Response:
    """Have a model loaded into its server's memory now, so that the first question to
    it doesn't wait for the load. A local server keeps a model loaded for a few minutes
    after it was last asked anything; this moves that time too.

    Answers at once, without waiting for the load, and with no body. It costs no
    credits. What becomes of the load isn't said: a question asked meanwhile waits for
    it at the server, as it would have waited for its own."""
    try:
        offered = catalog.get(model_id)
    except UnknownModelError:
        raise Problem(404, "No model is called that. GET /api/models lists them.") from None
    await limits.warm_up(principal.user_id)
    # Refused as a question to it is: when neither it nor a stand-in can answer.
    chain = await catalog.chain_status(offered.name, now=now)
    if not chain.ready:
        raise not_ready(offered.name, chain.status.state)
    if chain.status.state != "ready":
        return Response(status_code=204)  # a stand-in would answer: none is loaded ahead
    return Response(status_code=202 if catalog.load_ahead(offered.name) else 204)
