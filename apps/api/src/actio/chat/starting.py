"""Beginning a turn: everything its start does between the pace that was counted and the
stream that is opened, written once for whoever begins turns, a route or a channel (ADR
0022, revision of 2026-12-17).

`begin` asks in one order, and everything that can refuse comes before anything is held:

1. the model, by its name, and those that stand in for it, by what is known of them
   (`Catalog.chain_as_known`): refused when none of them is ready, and when reasoning is
   asked of one that can't;
2. whether the turn has documents, and the words its search asks with, read holding
   nothing, and for a channel's turn the installation's knowledge base's `ready`
   documents (ADR 0080), and for a page's the account's instructions and its style,
   which its models are told (ADR 0098, ADR 0099); then the session's transaction is
   ended, its first read's, which wrote nothing, so that no database connection is held
   while the question is embedded (ADR 0058): refused when the installation has no model
   that embeds texts, or the question can't be embedded, never answered without its
   documents;
3. the turn itself (`turns.ask`, `turns.answer_again`), and the plan's answers at once
   with it; the passages found for its question, an outline of each of its documents,
   and where each passage its model is shown came from (`turns.show`, ADR 0059); the
   messages its models are sent, Actio's guess at the prompt, and the chat's tools
   where they are offered (ADR 0068);
4. the look at the providers' budgets, their own waits, the breakers, and the one rule
   of who is asked in which order (`Chain.asked_with`, ADR 0029, ADR 0030, ADR 0031):
   refused for now when no model with room has budget left for the request;
5. the credits held, for the asked model at its price, whoever answers (ADR 0020).

What it gives back (`Started`) is not committed: its caller opens whatever it streams the
turn to, commits, and gives the credits back when either fails, so that a refusal on the
way, or a failure before the commit, leaves nothing behind. Then it says in the log how
the turn is asked (`Started.say_how_asked`), and runs the turn (`Started.answer`), in a
task of its own (`actio.chat.running`).

A refusal is an exception. Those of the modules below pass through as they are: of
`turns`, `tree` and `attachments`, `LimitReachedError` and `UsageUnavailableError` of
`actio.usage.limits`, and `UnknownModelError`. Those of this order are its own
(`NoModelReadyError`, `CantReasonError`, `NotSearchedHereError`, `CantBeSearchedError`,
`NoBudgetError`), each with what a caller needs to say it. What a person is told of a
refusal, where it isn't about HTTP, is here too, for every caller to say alike
(`NOT_READY`, `NOT_SEARCHED_HERE`, `CANT_BE_SEARCHED`, `CANT_BE_LOOKED_UP`,
`too_many_answers`, `no_budget`, `limit_reached`).

Nothing here knows about HTTP, or about the format a browser reads, and nothing reads the
clock: `now` comes in.
"""

import asyncio
import logging
import math
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.catalog import Asked, Catalog, Chain, Embedder, OfferedModel, why_not_first
from actio.chat import answering, attachments, context, turns
from actio.chat.answering import Asking, Ended, Halt, Step, Tooled
from actio.chat.parts import TextPart
from actio.chat.tools import Toolbox
from actio.chat.turns import Begun
from actio.core.budget import Budgets, BudgetsUnavailableError
from actio.core.text import in_words
from actio.identity import accounts
from actio.knowledge import base, search
from actio.knowledge.models import VECTOR_LENGTH
from actio.usage.limits import Account, LimitReachedError, Reserved, UsageLimits
from actio_llm import ChatRequest, LLMError, prompt_tokens

logger = logging.getLogger(__name__)

SEARCHED_WITHIN = timedelta(seconds=15)
"""How long a turn's question is given to be embedded, before the turn is refused. Its
own, shorter than its provider's time for the model that embeds, 90 s unless the models
file says otherwise: a person waits for it. A question of 16 tokens took 48 ms on the
development machine (ADR 0057, "Measured"); a question that follows others is embedded
with its second text in the same request, which took 47 ms with a second text of 169
characters, and 122 ms with one of 1,600, the most (ADR 0058, revision "a question that
follows others is searched with them too")."""

NOT_READY = {
    "missing": "This model isn't on its server yet.",
    "unreachable": "This model's server can't be reached.",
}
"""What a person is told of a model that can't answer right now, by its status:
`missing` or `unreachable`. For a turn whose model, and every model asked in its place,
can't (`NoModelReadyError`), and for whatever else asks such a model."""

NOT_SEARCHED_HERE = (
    "This installation can't answer from documents: it has no model that embeds texts."
)
"""For a turn that has documents where the models file names no model that embeds
texts: its question can't be embedded, and the turn would answer without them
(`NotSearchedHereError`)."""

CANT_BE_SEARCHED = (
    "The documents of this conversation can't be searched right now. Try again in a moment."
)
"""For a turn that has documents and whose question couldn't be embedded: it is refused,
never answered without them (`CantBeSearchedError`)."""

CANT_BE_LOOKED_UP = "What you asked can't be looked up right now. Try again in a moment."
"""For a channel's turn, searched in the installation's knowledge base, whose question
couldn't be embedded (`CantBeSearchedError`): a chat has no documents of its own, which
`CANT_BE_SEARCHED` speaks of. It is refused, never answered without the knowledge
base."""


class NoModelReadyError(Exception):
    """Neither the model asked nor any model asked in its place can answer right now."""

    def __init__(self, model: str, state: str) -> None:
        super().__init__(model)
        self.model = model
        """The model asked, by its name."""
        self.state = state
        """What its own server last said of it: `missing` or `unreachable`."""


class CantReasonError(Exception):
    """Reasoning was asked for, and the model that would be asked first can't reason."""

    def __init__(self, model: str) -> None:
        super().__init__(model)
        self.model = model
        """The model asked, by its name."""


class NotSearchedHereError(Exception):
    """The turn has documents, and the models file names no model that embeds texts
    (`NOT_SEARCHED_HERE`)."""


class CantBeSearchedError(Exception):
    """The turn has documents, and its question couldn't be embedded, or wasn't
    (`CANT_BE_SEARCHED`): it is refused, never answered without them."""


class NoBudgetError(Exception):
    """No model that could answer has budget left for the request now (`Asked.refused`):
    some ready models of the asked model's chain have room for it, and none of those has
    budget left for it, by the look or by its provider's own wait; or none has room for
    it, and every ready one's provider said to wait. It is no usage limit of the
    account's: another model on offer may answer at once."""

    def __init__(self, model: str, title: str, seconds: int) -> None:
        super().__init__(model)
        self.model = model
        """The model asked, by its name."""
        self.title = title
        """The model asked, by its title, as a person is told of it."""
        self.seconds = seconds
        """How long until one has, by what refused it, in whole seconds."""


@dataclass(frozen=True, slots=True)
class NewQuestion:
    """A question to add to a conversation and answer. The first question creates the
    conversation, under the id it is asked in."""

    id: uuid.UUID
    """Chosen by whoever sends it: the same message sent again isn't asked twice."""
    parts: Sequence[TextPart]
    parent_id: uuid.UUID | None = None
    """The answer it follows: `None` for a conversation's first question. Rewording an
    earlier question is a new question that follows that question's parent."""
    documents: Sequence[uuid.UUID] = ()
    """The ids of documents of the account's that it brings, each once."""


@dataclass(frozen=True, slots=True)
class AnswerAgain:
    """A question that is already there, to answer once more."""

    question_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class Searching:
    """What a turn's search asks with, each text with its vector: the question's own
    (`search.asked_with`), and for a question that follows others on its branch, the
    question with those before it (`search.asked_after`), `None` for one that follows
    none."""

    asked: search.Sought
    after: search.Sought | None = None


@dataclass(frozen=True, slots=True)
class Started:
    """A turn begun, with its credits held, and nothing of it committed: what its caller
    needs to open what it streams the turn to, to commit it, and to run it."""

    begun: Begun
    """The turn, its conversation, its branch and its documents."""
    answer_id: uuid.UUID
    """The id its answer is stored under, unless a message has taken it by then
    (`turns.finish`)."""
    offered: OfferedModel
    """The model asked: the turn's, and its price's, whoever answers."""
    reserved: Reserved
    """The credits held for its first request, at that model's price: its caller gives
    them back when the turn never starts (`UsageLimits.release`)."""
    asking: tuple[Asking, ...]
    """The ready models of the chain, in the order they are asked, each with its
    request."""
    tokens: int
    """Actio's guess at the prompt: what the credits are held by, what each model's room
    is held against, and what a request is first counted as in a model's budget."""
    tooled: Tooled | None
    """What the turn needs to run the tools its model calls, and to ask it again: `None`
    when the chat's tools aren't offered."""
    account: Account
    """Who asked: whose answer it is at a model's gate, and whose credits it holds."""
    usage: UsageLimits
    budgets: Budgets
    ask_for_title: bool
    """Whether the conversation's first turn that completes asks the model named for
    titles for one (`turns.finish`): where the catalog names one, and the caller wants
    one (`begin`'s `with_title`)."""
    chain: Chain
    """The asked model's chain, each with its status, as it was known."""
    asked: Asked
    """Who is asked, in which order, and who is passed over for what."""
    unread: str | None
    """The kind of error by which the look at the budgets couldn't be had, or `None`."""

    def say_how_asked(self) -> None:
        """Say in the log how the turn is asked, by its id, once it is committed: each
        model passed over, not ready or too small, the look at the budgets that couldn't
        be had, and each model asked later than it would be, without budget or failing.
        Names and numbers alone, never a word of the question."""
        turn_id = self.begun.turn.id
        for passed, status in self.chain.passed_over:
            logger.warning(
                "turn %s: model %s is %s, and is passed over", turn_id, passed.name, status.state
            )
        for passed in self.asked.too_small:
            # Numbers alone: never a word of the question.
            logger.warning(
                "turn %s: model %s has room for %d tokens, and the request is about %d: it is"
                " passed over",
                turn_id,
                passed.name,
                passed.room,
                self.tokens,
            )
        if self.unread is not None:
            logger.warning(
                "turn %s: the models' budgets couldn't be read (%s), and by Actio's own count"
                " each is taken to have some left",
                turn_id,
                self.unread,
            )
        for passed, short in self.asked.spent:
            logger.warning(
                "turn %s: model %s has no budget left for the request for about %d s (%s): it"
                " is asked after those that have",
                turn_id,
                passed.name,
                short.seconds,
                short.limit,
            )
        for passed, said in self.asked.failing:
            if said.wait is None:
                logger.warning(
                    "turn %s: model %s is failing, and it is asked after models that aren't"
                    " while one request tries it",
                    turn_id,
                    passed.name,
                )
            else:
                logger.warning(
                    "turn %s: model %s is failing, and for about %d s more it is asked after"
                    " models that aren't",
                    turn_id,
                    passed.name,
                    said.seconds,
                )

    async def answer(
        self,
        *,
        emit: Callable[[Step], Awaitable[None]],
        halt: Halt,
        clock: Callable[[], datetime],
        open_session: async_sessionmaker[AsyncSession],
        on_beat: Callable[[], Awaitable[None]] | None = None,
    ) -> Ended:
        """Run the turn, once its caller has committed it: ask its models, hand what the
        one that answers writes to `emit`, step by step, run the tools it calls and ask
        it again, and record the turn at the end (`answering.answer`), told why the model
        asked isn't the first to be asked, where it isn't (`catalog.why_not_first`).

        At a model's gate the turn waits as the answer of the account that asked it. What
        each request to a model takes of its budget is counted from the guess at the
        prompt, by `clock`. Its outcome, and what each request used, is written in a
        transaction of its own, from `open_session`. `halt` ends it early; `on_beat` is
        called with every beat, for whatever else has to be kept while it runs. Neither
        it nor `emit` may raise."""
        turn = self.begun.turn
        return await answering.answer(
            self.asking,
            model=turn.model,
            account=self.account.user_id,
            conversation_id=turn.conversation_id,
            turn_id=turn.id,
            answer_id=self.answer_id,
            open_session=open_session,
            clock=clock,
            usage=self.usage,
            reserved=self.reserved,
            budgets=self.budgets,
            tokens=self.tokens,
            emit=emit,
            halt=halt,
            on_beat=on_beat,
            ask_for_title=self.ask_for_title,
            tooled=self.tooled,
            # Read off the rule's answer, as the list of models reads it of the shortest
            # question: what the turn's record says where another model answers.
            passed_over=why_not_first(self.chain, self.asked)[0],
        )


async def begin(
    db: AsyncSession,
    account: Account,
    conversation_id: uuid.UUID,
    question: NewQuestion | AnswerAgain,
    *,
    model: str | None,
    thinking: bool,
    tools: bool,
    now: datetime,
    catalog: Catalog,
    usage: UsageLimits,
    budgets: Budgets,
    toolbox: Toolbox,
    new_id: Callable[[], uuid.UUID],
    with_title: bool = True,
    knowledge: bool = False,
    chat: context.Chat | None = None,
) -> Started:
    """Begin a turn of `account`'s in the conversation `conversation_id`, which answers
    `question`, a new one or one answered again, by the model called `model`, or the
    default one, and those that stand in for it: in the order the module's text says,
    after the turn's pace was counted, and before anything is streamed.

    `thinking`: the model is asked to reason before it answers. `tools`: it may use the
    chat's tools, those of `toolbox`, where it can call them and the turn is shown no
    passages of documents. The turn's id, its answer's, and each later request's
    reservation's, come from `new_id`, in that order. `with_title`: the conversation's
    first turn that completes asks the catalog's model for titles for one, where it names
    one; a channel's chat has no list of conversations to show it in, and asks none.
    `knowledge`: the turn's documents are its branch's and the installation's knowledge
    base's `ready` ones (`base.searched`, ADR 0080), searched together, with no outline
    of the knowledge base's: a channel's turn, never a page's. `chat`: the turn is a
    channel's chat's, and its model is told so (`context.CHAT`, `CHAT_PASSAGES`, ADR
    0081), and, where the question speaks of a person, what to do when one is wanted
    (`CHAT_PERSON`, ADR 0090); a page's turn never. A page's turn, without `chat`, is told
    its account's instructions and its style as they are now (`context.PERSONAL`, ADR 0098;
    `context.IN_STYLE`, ADR 0099): the turn's row keeps nothing of them, and for a chat's
    turn none are read.

    Nothing of the turn is committed: its caller commits it, and gives `reserved` back
    when it can't. The one commit here ends the session's first transaction, of reads
    that wrote nothing, before the question is embedded, so that no database connection
    is held meanwhile.

    Raises this module's refusals, and as they are those of the turn's beginning
    (`turns.ask`, `turns.answer_again`), of the credits (`LimitReachedError`,
    `UsageUnavailableError`), and `UnknownModelError` for a model that isn't on offer."""
    offered = catalog.get(model)
    # The model, and those that stand in for it: one that isn't ready is passed over. By
    # what is known, without waiting while a model of the chain is ready by it: a person
    # waits for this, and the walk moves on when a `ready` that was old is wrong.
    chain = await catalog.chain_as_known(offered.name, now=now)
    if not chain.ready:
        raise NoModelReadyError(offered.name, chain.status.state)
    # Whether the turn can ask for reasoning is the first ready one's to say. It is asked
    # first, unless the request is larger than its room while another has room, when it
    # is passed over, or its budget has nothing left for the request while another's has,
    # when it is asked last (below). Neither changes what the turn may ask.
    if thinking and not chain.ready[0][1].thinking:
        raise CantReasonError(offered.name)

    plan = usage.plans.plan_for(is_guest=account.is_guest, own_plan=account.own_plan)
    # Whether the turn has documents, by what is known before it begins, holding nothing,
    # and the words its search asks with: for a channel's turn, the knowledge base's
    # `ready` documents among them (ADR 0080). Then the transaction is ended, so that no
    # database connection is held while they are embedded: the pool's connections are
    # every request's. A document of the knowledge base deleted meanwhile is one whose
    # passages the search doesn't find: nothing refuses the turn for it.
    known = await base.searched(db) if knowledge else []
    words = await _words_searched(
        db, question, conversation_id, account.user_id, searched_anyway=bool(known)
    )
    # What the account's owner wrote for every answer to go by (ADR 0098), and the style
    # they chose (ADR 0099), in one statement: a page's alone. A chat's guest has no
    # session to write or choose any in, and what its model is told is the installation's.
    own = (
        await accounts.instructions_of(db, account.user_id)
        if chat is None
        else accounts.Instructions()
    )
    await db.commit()
    searching = None
    if words is not None:
        if catalog.embedder is None:
            raise NotSearchedHereError
        searching = await _embedded(catalog.embedder, words, conversation_id)
    begun = await _begin(
        db,
        question,
        conversation_id,
        account.user_id,
        offered,
        thinking,
        new_id(),
        now,
        plan.answers_at_once,
    )
    found = await found_for(db, begun, searching, knowledge=known)
    # Before the passages, an outline of each of the turn's documents, its headings, in
    # the order they were attached: one statement, for a turn shown passages alone (ADR
    # 0058, revision "an outline of each document stands before its passages"). Read
    # before the turn's row is changed, below: after it, the session would write the row
    # for this statement, and once more when the transaction ends. The branch's alone:
    # the knowledge base has none, its headings costing more than they gave (ADR 0080).
    outlines = (
        await search.outlines(db, [document.id for document in begun.documents]) if found else []
    )
    # Where each passage its model is shown came from, on the turn's row, said from the
    # stream's first chunk on (ADR 0059).
    turns.show(begun.turn, found)
    messages = context.for_model(
        begun.history,
        now=now,
        found=found,
        outlines=outlines,
        chat=chat,
        personal=own.text,
        style=own.style,
    )
    # Actio's guess at the prompt: what the credits are held by, what each model's room
    # is held against, and what a request is first counted as in a model's budget.
    tokens = prompt_tokens(messages)
    # The chat's tools, offered to each ready model that can call them, when the request
    # asks and the turn is shown no passages (ADR 0068): those models are told so, and
    # the others are asked as without them. Where the chain has both, the guess is the
    # larger of the two readings.
    offering = tools and bool(toolbox) and not found
    told_of_tools = (
        context.for_model(
            begun.history, now=now, tools=True, chat=chat, personal=own.text, style=own.style
        )
        if offering
        else messages
    )
    if offering and any(status.tools for _, status in chain.ready):
        tokens = max(tokens, prompt_tokens(told_of_tools, toolbox.specs))
    # What the providers' plans have left for the request, for each ready model that has
    # a budget (ADR 0030). A look that can't be had refuses nothing by itself, and has
    # nobody asked last for a budget's count: the log says so, with the turn's id
    # (`Started.say_how_asked`), or with the conversation's when the turn is refused for
    # now all the same.
    try:
        spent = await chain.look(budgets, tokens, now=now)
        unread = None
    except BudgetsUnavailableError as error:
        spent, unread = {}, type(error.__cause__).__name__
    # And each ready model whose provider said to wait, until that is over: it has no
    # budget left meanwhile, whatever the look said, or whether it could be had.
    spent = chain.with_own_waits(spent, now)
    # Which ready models keep failing, by their breakers, now (ADR 0031): decided here
    # once, and never again while the turn runs.
    failing = chain.failing(now)
    # Who is asked, in which order: a ready model whose room is smaller than the guess is
    # passed over while another has room, and one that has no budget left for the
    # request, by the look or by its provider's word, is asked after those that have
    # some. When no model with room has budget, the turn is refused for now; when none
    # has room, a guess never refuses a turn: when none has budget either, only a
    # provider's word has a model asked last, or the turn refused when every one's
    # provider said to wait. Within each of those, one that keeps failing is asked after
    # those that don't, which refuses nothing.
    asked = chain.asked_with(tokens, spent, failing)
    if asked.refused is not None:
        # Before anything is committed or held: nothing of the turn is left behind, and
        # the credits are never touched. By the conversation's id: the turn's row is
        # rolled back. Names and numbers alone. A look that couldn't be had is said
        # first, as it is for a turn that runs.
        if unread is not None:
            logger.warning(
                "conversation %s: the models' budgets couldn't be read (%s), and by Actio's"
                " own count each is taken to have some left",
                conversation_id,
                unread,
            )
        logger.warning(
            "conversation %s: no model has budget left for the request, which is refused"
            " for about %d s: %s",
            conversation_id,
            asked.refused.seconds,
            asked.waits(),
        )
        raise NoBudgetError(offered.name, offered.title, asked.refused.seconds)
    # Before anything is committed: a turn that is refused here leaves nothing behind.
    # The credits are held for the asked model, at its price, whoever answers.
    reserved = await _reserve(usage, db, account, begun, offered, tokens, now)
    begun.turn.capped_by_usage = reserved.capped
    answer_id = new_id()
    asking = tuple(
        Asking(
            each,
            ChatRequest(
                model=each.model,
                messages=told_of_tools if offering and status.tools else messages,
                tools=toolbox.specs if offering and status.tools else (),
                # No more than was held for the asked model, whoever answers.
                max_output_tokens=min(each.max_output_tokens, reserved.max_output_tokens),
                context_window=each.context_window,
                # A model that reasons by default must be told not to. One that can't
                # reason must not be told anything: its server refuses the setting.
                thinking=thinking if status.thinking else None,
            ),
        )
        for each, status in asked.models
    )
    # What a later request of the turn needs, when its model calls a tool: the tools,
    # and whose credits it holds, for the asked model's longest answer, under an id of
    # the caller's maker; and what each of its calls is handed beside its request's
    # messages, the addresses the branch's earlier answers' tools gave (ADR 0074).
    tooled = (
        Tooled(
            toolbox,
            account,
            offered.max_output_tokens,
            new_id,
            context.earlier_addresses(begun.history),
        )
        if offering
        else None
    )
    return Started(
        begun=begun,
        answer_id=answer_id,
        offered=offered,
        reserved=reserved,
        asking=asking,
        tokens=tokens,
        tooled=tooled,
        account=account,
        usage=usage,
        budgets=budgets,
        ask_for_title=with_title and catalog.titles is not None,
        chain=chain,
        asked=asked,
        unread=unread,
    )


async def _begin(
    db: AsyncSession,
    question: NewQuestion | AnswerAgain,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    offered: OfferedModel,
    thinking: bool,
    turn_id: uuid.UUID,
    now: datetime,
    answers_at_once: int | None,
) -> Begun:
    """Start the turn: add the new question and the turn that answers it, or the turn that
    answers a question once more. Raises what `turns.ask` and `turns.answer_again` raise
    when it can't start."""
    if isinstance(question, NewQuestion):
        return await turns.ask(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            message_id=question.id,
            parent_id=question.parent_id,
            parts=list(question.parts),
            model=offered.name,
            thinking=thinking,
            turn_id=turn_id,
            now=now,
            answers_at_once=answers_at_once,
            documents=question.documents,
        )
    return await turns.answer_again(
        db,
        user_id=user_id,
        conversation_id=conversation_id,
        question_id=question.question_id,
        model=offered.name,
        thinking=thinking,
        turn_id=turn_id,
        now=now,
        answers_at_once=answers_at_once,
    )


async def _words_searched(
    db: AsyncSession,
    question: NewQuestion | AnswerAgain,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    searched_anyway: bool = False,
) -> list[str] | None:
    """The question's words, then those of the questions of its branch before it, newest
    first, `turns.QUESTIONS_BEFORE` at the most, when the turn has documents by what is
    known before it begins, holding nothing; else `None`. It has when the message brings
    some, or when the conversation, the account's own, has a document attached on any
    branch, one statement; or, `searched_anyway`, when the knowledge base has some for it,
    and that statement isn't sent. Then, for a new question that follows an answer, the
    questions up from that answer are read, two statements; for a question answered
    again, the question and those up from it, and a question that isn't there, or isn't a
    question, is `None`, and `_begin` says so. All by the account's id: of another
    account's conversation nothing is read."""
    # What is read here is what the branch holds when the turn begins: a message's
    # parent never changes, and a message is never changed once written. So nothing is
    # looked at again once the conversation is held.
    if isinstance(question, NewQuestion):
        if (
            not searched_anyway
            and not question.documents
            and not await attachments.attached_in(db, conversation_id, user_id=user_id)
        ):
            return None
        before = (
            []
            if question.parent_id is None
            else await turns.questions_up_from(
                db,
                conversation_id,
                question.parent_id,
                user_id=user_id,
                at_most=turns.QUESTIONS_BEFORE,
            )
        )
        return [context.asked_in(question.parts)] + [
            context.asked_in(earlier.parts) for earlier in before
        ]
    if not searched_anyway and not await attachments.attached_in(
        db, conversation_id, user_id=user_id
    ):
        return None
    up = await turns.questions_up_from(
        db,
        conversation_id,
        question.question_id,
        user_id=user_id,
        at_most=turns.QUESTIONS_BEFORE + 1,
    )
    if not up or up[0].id != question.question_id:
        return None
    return [context.asked_in(earlier.parts) for earlier in up]


async def _embedded(
    embedder: Embedder, words: Sequence[str], conversation_id: uuid.UUID
) -> Searching:
    """What a search asks with of `words`, the question's and those of the questions
    before it, newest first, each text with its vector, which `embedder` makes: the
    question's own (`search.asked_with`), and the question with those before it
    (`search.asked_after`) unless there is no such text, both in one request, given
    `SEARCHED_WITHIN` of its own. Its model's error, the time over, another number of
    vectors than texts, or a vector of another length than a passage's, refuses the turn
    (`CantBeSearchedError`), with one warning, the conversation's id and the error's
    kind or the two numbers: never the error's text, which a server may write the
    question into, nor a question."""
    question, *before = words
    texts = [search.asked_with(question)]
    after = search.asked_after(question, before)
    if after is not None:
        texts.append(after)
    try:
        async with asyncio.timeout(SEARCHED_WITHIN.total_seconds()):
            vectors = await embedder.embed(texts)
    except (LLMError, TimeoutError) as error:
        logger.warning(
            "conversation %s: its question couldn't be embedded (%s), and is refused",
            conversation_id,
            type(error).__name__,
        )
        raise CantBeSearchedError from None
    if len(vectors) != len(texts):
        logger.warning(
            "conversation %s: its question was embedded as %d vectors, where %d texts were"
            " sent, and is refused",
            conversation_id,
            len(vectors),
            len(texts),
        )
        raise CantBeSearchedError
    for vector in vectors:
        if len(vector) != VECTOR_LENGTH:
            logger.warning(
                "conversation %s: its question was embedded as %d numbers, where a"
                " passage's vector has %d, and is refused",
                conversation_id,
                len(vector),
                VECTOR_LENGTH,
            )
            raise CantBeSearchedError
    return Searching(
        search.Sought(texts[0], vectors[0]),
        None if after is None else search.Sought(after, vectors[1]),
    )


async def found_for(
    db: AsyncSession,
    begun: Begun,
    searching: Searching | None,
    *,
    knowledge: Sequence[uuid.UUID] = (),
) -> list[search.Found]:
    """The passages of the turn's documents found for its question, by what its search
    asks with, `searching`, the question's own text and for a question that follows
    others the second one too: none for a turn whose branch has no documents, and that
    is given no documents of the knowledge base's, `knowledge`, the ids its look read
    (ADR 0080). The branch's and the knowledge base's are searched together, in one
    search, the branch's first; one of the knowledge base's deleted since the look has
    no passage found. A turn that turns out to have documents and no vector, its look
    having found none before they were attached meanwhile, is refused
    (`CantBeSearchedError`): never searched by its words alone, and never embedded while
    its conversation is held."""
    if not begun.documents and not knowledge:
        return []
    if searching is None:
        logger.warning(
            "conversation %s: documents were attached before its turn began, its question"
            " wasn't embedded, and is refused",
            begun.conversation.id,
        )
        raise CantBeSearchedError
    return await search.find(
        db,
        [document.id for document in begun.documents] + list(knowledge),
        asked=searching.asked,
        after=searching.after,
    )


async def _reserve(
    usage: UsageLimits,
    db: AsyncSession,
    account: Account,
    begun: Begun,
    offered: OfferedModel,
    prompt: int,
    now: datetime,
) -> Reserved:
    """Hold the credits the turn may cost: for `offered`, the model the turn asks, at its
    price and up to its longest answer, for a prompt of about `prompt` tokens. Raises
    `LimitReachedError` when the turn doesn't fit, and `UsageUnavailableError` when the
    credits can't be counted.

    The hold lasts as long as a turn may stay `running`: one that outlives it is given
    up on, and gets nothing counted.
    """
    return await usage.reserve(
        db,
        account,
        begun.turn.id,
        key_id=None,  # a session asked: a turn names no API key
        model=offered.name,
        prompt_tokens=prompt,
        max_output_tokens=offered.max_output_tokens,
        hold_for=turns.STALE_AFTER,
        now=now,
    )


# --- What a person is told ------------------------------------------------------------

TOO_MANY_MESSAGES = "Too many messages in a short time."
"""Why a question is refused past its account's pace (`limit_turns_per_user`), which its
caller counts before the turn's start: the route's 429 says it with how long to wait, as
`too_fast` does."""


def too_fast(seconds: int) -> str:
    """What a person is told of a question past its account's pace, `seconds` before the
    next one is taken: `TOO_MANY_MESSAGES`, and the wait in words."""
    return f"{TOO_MANY_MESSAGES} Try again in {in_words(seconds)}."


def too_many_answers(running: int, at_once: int) -> str:
    """What a person is told of a turn that would be one more answer than the plan allows
    at once (`turns.TooManyAnswersError`), with `running` answers being written and the
    plan's limit `at_once`: no wait, since nobody knows when an answer ends."""
    if running == 1:
        return (
            "An answer is already being written for you, and your plan allows one at a "
            "time. Wait for it to finish, or stop it."
        )
    share = "as many as" if running == at_once else "more than"
    return (
        f"{running} answers are already being written for you, {share} your plan "
        "allows at once. Wait for one to finish, or stop one."
    )


def no_budget(title: str, seconds: int) -> str:
    """What a person is told of a turn that is refused for now (`NoBudgetError`): the
    model asked, by its `title`, and how long until one has budget, `seconds`, in words.
    No usage limit of the account's: the provider's limit stays in the log."""
    return (
        f"{title} can't take this message right now: this installation has reached"
        f" a limit of its models' providers. Try again in {in_words(seconds)}."
    )


def limit_reached(reached: LimitReachedError, now: datetime) -> str:
    """What a person is told of a turn that doesn't fit the usage limits of its account's
    plan: which window is full, and at `now` when it starts over, in words, or that this
    message alone needs more than the window allows."""
    window = reached.window  # `session` or `week`: the word reads as it is
    if reached.resets_at is None:
        return f"This message alone needs more than your plan allows in a {window}."
    seconds = resets_in(reached.resets_at, now)
    return f"You've reached your usage limit for this {window}. It resets in {in_words(seconds)}."


def resets_in(resets_at: datetime, now: datetime) -> int:
    """In how many seconds, at `now`, a window that starts over at `resets_at` does:
    rounded up, and 1 at the least."""
    return max(1, math.ceil((resets_at - now).total_seconds()))
