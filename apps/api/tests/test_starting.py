"""A turn begun and answered through `actio.chat.starting` alone, with no HTTP in the
way: what the route's tests can't show, since each of them goes through the route. One
turn begun, committed by its caller and run, with a `lineup`'s model, recorded
`completed`; one that another model answers, which hands on which and why; a refusal,
which leaves nothing behind once its caller rolls back; and the guess at a prompt that
holds its account's instructions and its style, with the credits held by it.

The rest of the order, each refusal and what each turn is asked with, the route's tests
hold (`test_turns_*.py`), through the module."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.chat import answering, context, starting
from actio.chat.answering import Closed, Opened, StandsIn, Wrote
from actio.chat.models import Conversation, Message, Turn
from actio.chat.parts import TextPart
from actio.chat.tools import Toolbox
from actio.core.budget import Budgets
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.identity import accounts, sessions
from actio.usage.limits import Account, LimitReachedError, UsageLimits, held_for_prompt
from actio_llm import (
    Finish,
    FinishReason,
    System,
    TextDelta,
    Usage,
    User,
    prompt_tokens,
    tokens_in,
)
from actio_quota.engine import ValkeyQuota

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
STOP = Finish(FinishReason.STOP, Usage(input_tokens=3, output_tokens=2))
QUESTION = "Name a bike part."


async def a_guest(db: AsyncSession) -> Account:
    """A new guest's account, committed."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    await db.commit()
    return Account(guest.user_id, is_guest=True, own_plan=None)


async def held_now(usage: UsageLimits, db: AsyncSession, account: Account) -> int:
    """What the account's session holds of its credits now, for requests under way."""
    status = await usage.status(db, account, now=NOON)
    [session] = [window for window in status.windows if window.name == "session"]
    return session.reserved


async def count(db: AsyncSession, table: type) -> int:
    return await db.scalar(select(func.count()).select_from(table)) or 0


async def test_a_turn_is_begun_and_answered_without_http(
    db: AsyncSession, migrated: str, valkey_url: str, lineup: Any, plans_with: Any
) -> None:
    """Begun by the module, committed by its caller, and run: its model asked the
    question, what it wrote handed on step by step, and the turn recorded `completed`,
    its answer under the id it was begun with, what it used counted, a credit a token,
    and the hold on its credits given back."""
    model = lineup.add("standard", TextDelta("The saddle."), STOP)
    account = await a_guest(db)
    prefix = f"test-{uuid.uuid4().hex[:16]}"
    steps: list[answering.Step] = []

    async def noted(step: answering.Step) -> None:
        steps.append(step)

    engine = create_engine(migrated)
    try:
        async with Valkey.from_url(valkey_url) as valkey:
            usage = UsageLimits(ValkeyQuota(valkey, prefix=prefix), plans_with())
            started = await starting.begin(
                db,
                account,
                new_id(),
                starting.NewQuestion(new_id(), [TextPart(text=QUESTION)]),
                model=None,
                thinking=False,
                tools=False,
                now=NOON,
                catalog=lineup.catalog(),
                usage=usage,
                budgets=Budgets(valkey, prefix=f"{prefix}:b"),  # the model has none
                toolbox=Toolbox(),
                new_id=new_id,
            )
            held_while_begun = await held_now(usage, db, account)
            await db.commit()
            started.say_how_asked()
            ended = await started.answer(
                emit=noted,
                halt=answering.Halt(),
                clock=lambda: NOON,
                open_session=create_session_factory(engine),
            )
            held_after = await held_now(usage, db, account)
    finally:
        await engine.dispose()

    assert (ended.recorded, ended.ending.status, ended.credits) == ("recorded", "completed", 5)
    assert steps == [Opened("text", 0), Wrote("text", 0, "The saddle."), Closed("text", 0)]
    [request] = model.requests
    assert request.messages[-1] == User(QUESTION)
    turn = await db.scalar(
        select(Turn)
        .where(Turn.id == started.begun.turn.id)
        .execution_options(populate_existing=True)
    )
    assert turn is not None
    assert (turn.status, turn.model, turn.answer_id) == ("completed", "standard", started.answer_id)
    answer = await db.get(Message, started.answer_id)
    assert answer is not None
    assert [part["text"] for part in answer.parts] == ["The saddle."]
    assert held_while_begun > 0
    assert held_after == 0


async def test_a_turn_another_model_answers_hands_on_which_and_why_before_the_answer(
    db: AsyncSession, migrated: str, valkey_url: str, lineup: Any, plans_with: Any
) -> None:
    """Why the model asked isn't asked first is read off the order the turn was begun
    with, its server being away here, and comes as a step of its own, once, before the
    first of the answer's. The first word's moment is its piece's own all the same: read
    before that step is handed on, which takes its readers' stream a moment to write, here
    five seconds."""
    lineup.add("standard", state="unreachable", then=["second"])
    lineup.add("second", TextDelta("The saddle."), STOP)
    account = await a_guest(db)
    prefix = f"test-{uuid.uuid4().hex[:16]}"
    steps: list[answering.Step] = []
    now = [NOON]

    async def noted(step: answering.Step) -> None:
        if isinstance(step, StandsIn):
            now[0] = NOON + timedelta(seconds=5)
        steps.append(step)

    engine = create_engine(migrated)
    try:
        async with Valkey.from_url(valkey_url) as valkey:
            started = await starting.begin(
                db,
                account,
                new_id(),
                starting.NewQuestion(new_id(), [TextPart(text=QUESTION)]),
                model=None,
                thinking=False,
                tools=False,
                now=NOON,
                catalog=lineup.catalog(),
                usage=UsageLimits(ValkeyQuota(valkey, prefix=prefix), plans_with()),
                budgets=Budgets(valkey, prefix=f"{prefix}:b"),
                toolbox=Toolbox(),
                new_id=new_id,
            )
            await db.commit()
            ended = await started.answer(
                emit=noted,
                halt=answering.Halt(),
                clock=lambda: now[0],
                open_session=create_session_factory(engine),
            )
    finally:
        await engine.dispose()

    assert steps == [
        StandsIn("second", "unreachable"),
        Opened("text", 0),
        Wrote("text", 0, "The saddle."),
        Closed("text", 0),
    ]
    assert (ended.ending.answered_by, ended.ending.passed_over) == ("second", "unreachable")
    assert ended.ending.first_word_at == NOON


async def test_a_refusal_leaves_nothing_behind_once_its_caller_rolls_back(
    db: AsyncSession, valkey_url: str, lineup: Any, plans_with: Any
) -> None:
    """The last refusal of the order, the usage limit's, passed through as it is, once
    the conversation, the question and the turn are written: nothing of them was
    committed, so its caller's rollback leaves none of them, no model is asked, and
    nothing is held."""
    model = lineup.add("standard", TextDelta("Never."), STOP)
    account = await a_guest(db)
    prefix = f"test-{uuid.uuid4().hex[:16]}"

    async with Valkey.from_url(valkey_url) as valkey:
        usage = UsageLimits(ValkeyQuota(valkey, prefix=prefix), plans_with(guest=(1, 10)))
        with pytest.raises(LimitReachedError):
            await starting.begin(
                db,
                account,
                new_id(),
                starting.NewQuestion(new_id(), [TextPart(text=QUESTION)]),
                model=None,
                thinking=False,
                tools=False,
                now=NOON,
                catalog=lineup.catalog(),
                usage=usage,
                budgets=Budgets(valkey, prefix=f"{prefix}:b"),
                toolbox=Toolbox(),
                new_id=new_id,
            )
        await db.rollback()
        held = await held_now(usage, db, account)

    assert (await count(db, Conversation), await count(db, Message), await count(db, Turn)) == (
        0,
        0,
        0,
    )
    assert model.requests == []
    assert held == 0


OF_DENIZ = "Always answer in Turkish.\n\nMy name is Deniz."


@pytest.mark.parametrize(
    ("text", "style"),
    [(OF_DENIZ, None), ("", "explanatory"), (OF_DENIZ, "explanatory")],
    ids=["a text", "a style", "both"],
)
async def test_an_accounts_instructions_count_in_the_guess_and_in_the_credits_held(
    db: AsyncSession,
    valkey_url: str,
    lineup: Any,
    plans_with: Any,
    text: str,
    style: accounts.Style | None,
) -> None:
    """The same question begun twice, before the account has any and after (ADR 0098), its
    style alone or beside them too (ADR 0099): the guess grows by what they add to the
    turn's system text, by no count of their own, and the credits are held by that guess, a
    credit a token."""
    lineup.add("standard", TextDelta("Never."), STOP)
    account = await a_guest(db)
    prefix = f"test-{uuid.uuid4().hex[:16]}"

    async with Valkey.from_url(valkey_url) as valkey:
        usage = UsageLimits(ValkeyQuota(valkey, prefix=prefix), plans_with())

        async def begun() -> tuple[int, int]:
            """The guess at the turn's prompt, and the credits held for it: then the turn
            is given up, and nothing of it is kept."""
            started = await starting.begin(
                db,
                account,
                new_id(),
                starting.NewQuestion(new_id(), [TextPart(text=QUESTION)]),
                model=None,
                thinking=False,
                tools=False,
                now=NOON,
                catalog=lineup.catalog(),
                usage=usage,
                budgets=Budgets(valkey, prefix=f"{prefix}:b"),
                toolbox=Toolbox(),
                new_id=new_id,
            )
            held = await held_now(usage, db, account)
            await usage.release(started.reserved, now=NOON)
            await db.rollback()
            return started.tokens, held

        without, held_without = await begun()
        await accounts.keep_instructions(db, account.user_id, text, style)
        await db.commit()
        with_them, held_with_them = await begun()

    told = context.instructions(NOON, personal=text, style=style)
    assert with_them == prompt_tokens([System(told), User(QUESTION)])
    assert with_them - without == tokens_in(told) - tokens_in(context.instructions(NOON))
    assert with_them - without > tokens_in(text)
    longest = 512  # the longest answer of a `lineup`'s model
    assert held_without == held_for_prompt(without) + longest
    assert held_with_them == held_for_prompt(with_them) + longest
