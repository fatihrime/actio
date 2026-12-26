"""Answering a channel's chats: a chat's waiting messages put to the models as its
questions, and what is sent back (ADR 0077).

A chat's messages are answered in the order they came in, a burst at a time; different
chats beside each other, each in a task of its own that ends when its chat has nothing
waiting (`Replies.wake`). At the start, every chat with a waiting message is taken up
(`Replies.take_up`).

A person often writes one thought as several messages, so a chat's task first waits until
its chat has fallen quiet (`quiet_left`, `quiet`): until the newest waiting message has
waited `QUIET_S`, and the oldest `HELD_AT_MOST_S` at the most. A message kept meanwhile
ends that wait, and what is left of it is worked out anew. Then the first waiting message
and those straight after it of its kind, `BURST_AT_MOST` at the most and a command always
alone (`burst_of`), are answered as one, once (ADR 0085). Questions make one question:
their texts, in their order, a line's end between, under the first one's id. The others
are settled in the transaction that begins its turn, since the question holds their text
from then on.

A text is a question, but for two commands, `/start`, which is greeted, and `/new`, which
lets go of the chat's conversation, and but for a request for a person in the assistant's
place, in English or in Turkish, as the rules of `actio.channels.person` recognise one:
it is answered with a sentence of Actio's own, in its language, that someone may take
the chat over, where an account may open the inbox (`PERSON_MAY`), or that nobody can,
where none may (`NO_PERSON`), which is asked at every request
(`inbox.somebody_may_take_over`, ADR 0090); and the chat keeps when it first asked, and
each request whole, as a line of the chat for the inbox to show (`inbox.person_asked`,
ADR 0082, ADR 0086). None of the three asks a model or is counted against the pace, and
the chat's next messages are answered as before, until a person of the installation takes
the chat over (`actio.channels.handover`, ADR 0087). While one has it, every text that
waits, a command and a request for a person among them, is kept as a line of the chat for
them, and settled, with no answer and no wait for the chat to fall quiet
(`inbox.keep_if_taken`), which is asked at each read of the chat, and before a question
that is looked at again is asked (`_asked`): a turn that was begun before ends as it
would have, and its answer is sent. A message that can't be read is
answered so, whoever has the chat. What the person answers, and the two sentences that
tell the chat who does (`TAKEN_OVER`, `HANDED_BACK`), are sent once each, as they are
(`Replies.say`), by the inbox's routes. A question is counted against
its guest's pace, as the page's are (`TURNS_USER`), and begun as the page's are, through
`actio.chat.starting`: the default model, no thinking, no tools, and no title, and
answered from the installation's knowledge base, where it has one (ADR 0080). Its model
is told that it is the AI assistant of whom the installation answers for, and what the
knowledge base's passages are, in a chat's words (`context.Chat`, ADR 0081); and, where
the question speaks of a person (`speaks_of_a_person`), that it can't bring one into the
chat, with the message that asks for one (ADR 0090). Its parent is the answer its chat's
conversation ends at. It runs in the app's `TurnRunner`, so that
a stop halts it and the shutdown waits for it, and nothing of it goes to the stream of
events the page reads along with: nobody follows it there. While it runs, the channel
shows that an answer is being written (`Sender.typing`), and, where it shows drafts, what
its text holds so far, never the reasoning, about once a second, as a draft of the
message that follows (`Sender.send_draft`, ADR 0079). The draft has a Stop, which the
channel hands back by the chat and the draft's number (`StopAsked`): it stops that answer
alone, as the page's Stop does (`Replies.stop_answer`), and the turn is answered with
what it wrote. What a channel can do, draw, and how long a part at the most, show drafts,
and how often it is told that an answer is being written, it is told where its `Replies`
is made: nothing here asks which channel it is.

What is sent back is the text of what was recorded, never the reasoning, as the words a
model wrote (`Words`), drawn from their Markdown a part a message (`actio.channels.drawing`,
ADR 0078), or as they are where the channel doesn't draw; a refusal's sentence, the very
one the page shows (`actio.chat.starting`),
but for a question that couldn't be looked up in the knowledge base, which has a sentence
of its own there (`CANT_BE_LOOKED_UP`); a failed turn's explanation, a message of its own
after what it wrote; and for a turn stopped before it wrote any words, that it was
(`STOPPED`). Actio's own sentences
are sent as they are, cut into parts the channel takes (`cut`), and so is a part of the
words too long to draw, or one the channel can't draw. Only once the last part was sent is
the message settled, and with it the rest of its burst where no turn was begun for it: a
crash between the two sends the answer again, which is the price of losing none, since a
channel such as Telegram has no key against a message sent twice.

A waiting message that was asked already, by a process that stopped or died, is answered
from its record (`_asked`): a turn that ended is sent as it was recorded; one interrupted
is asked again once, and sent as it is when that was interrupted too; one still running,
its process gone, is waited for until it is given up on. That answer is the message's
alone: those that wait behind it were no part of its question, and are answered next.

Valkey or Postgres away: the message waits, and is tried again after a pause, a few
times, then at the chat's next message, one that came meanwhile included, or when its
channel takes the waiting chats up again (`Replies.take_up`), at the next start at the
latest. A send that fails for now is the same; one the channel refuses, a blocked bot's,
settles the message with a line in the log. The log says ids of ours, kinds and numbers:
never a text, a person's name, the chat's id on the channel or an error's text.
"""

import asyncio
import logging
import math
import re
import uuid
from collections.abc import Callable, Coroutine, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import takewhile
from pathlib import Path
from typing import Any, Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as NoConnectionError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.catalog import Catalog
from actio.channels import drawing, inbox, person
from actio.channels.inbox import Waiting
from actio.channels.models import Channel
from actio.chat import answering, context, starting, tree, turns
from actio.chat.answering import COUNTED, EXPLANATIONS, Ended, Halt, Wrote
from actio.chat.models import Message, Turn
from actio.chat.parts import Part, TextPart
from actio.chat.running import TurnRunner
from actio.chat.tools import Toolbox
from actio.core.budget import Budgets
from actio.core.rate_limit import TURNS_USER, LimiterUnavailableError, Rate, RateLimiter, Take
from actio.usage.limits import Account, LimitReachedError, UsageLimits, UsageUnavailableError

logger = logging.getLogger(__name__)

PART_AT_MOST = 4096
"""The longest part of a text sent as one plain message, in UTF-16 code units: Telegram's
bound, which it counts in characters, as measured, and WhatsApp's, 4,096 characters as
read in Meta's documentation on 2026-12-18, which doesn't say how they are counted: each
taken on the safe side, since a part of this many code units has this many characters at
the most."""

TYPING_EVERY_S = 4.0
"""How often Telegram is told that an answer is being written: it shows it for 5 seconds
or less. Another channel's `Replies` is told its own."""

DRAFT_EVERY_S = 1.0
"""How long after a draft the text is looked at again for the next: Telegram took one
draft a second for 184 s, and refused two a second after 19.7 s, measured (ADR 0079)."""

DRAFT_PACED_FROM = 4_000
"""How long an answer's text may be, in characters, before the wait after its draft grows
in proportion to it (`DRAFT_EVERY_S` for each `DRAFT_PACED_FROM`): each draft draws the
whole text again, which took 25 ms of 30,000 ordinary characters, and 243 ms of 30,000
open brackets, measured."""

QUIET_S = 2.5
"""How long a chat's newest waiting message must have waited before its messages are
answered: a person who writes one thought as several messages is given that long for the
next. A choice, measured on nobody's chats (ADR 0085)."""

HELD_AT_MOST_S = 8.0
"""The longest a chat's oldest waiting message is held back for the others, however many
come. A choice, as `QUIET_S` is."""

BURST_AT_MOST = 10
"""How many waiting messages are answered as one, at the most: those behind them are
answered next."""

JOINED_BY = "\n"
"""What stands between the texts of the messages that make one question."""

PERSON_READ_AT_MOST = 4_096
"""How much of a message the rules for a person are given, in characters from its start:
as much as Telegram's longest message, of which the costliest took them 12 to 13 ms. They
run in the API's process, once for each message of a burst and once more for the first,
and their time grows with the text: 2,000,000 characters, as much as a WhatsApp delivery
may hold, took them 6.3 s, measured (ADR 0085). A request for a person that begins after
that many characters is a question's part. A question is looked through as far too, for a
word that speaks of one (`speaks_of_a_person`)."""

AGAIN_AFTER_S = (1.0, 2.0, 5.0, 15.0, 30.0, 60.0)
"""The pauses before a message is tried again, when a send failed for now or Valkey or
Postgres was away; after the last, it waits for its chat's next message or the next
start."""

LOOKED_AGAIN_AFTER = turns.STALE_AFTER
"""How long a question that is still being answered by a process that is gone is waited
for, before it is looked at again: by then it has been given up on."""

LOOKS_AT_MOST = 5
"""How many times a message is looked at again before it is settled with Actio's own
error: a conversation that changed under it, or a turn given up on meanwhile."""

LAST_SENDS_S = 2.0
"""How long the chats' tasks are given to end at the shutdown, once the turns are
recorded: one cut short leaves its message waiting, and the next start sends it."""

GREETING = (
    "Hello! I answer your messages with the models of this Actio installation: write a"
    " question, and I'll reply. Send /new to start a new conversation. Your messages are"
    f" kept for up to {inbox.KEPT_FOR.days} days after the last one."
)
"""What `/start` is answered with where the installation names nobody its channels
answer for (`greeting`)."""

GREETING_FOR = (
    "Hello! I'm the AI assistant of {name}: write a question, and I'll reply. Send /new"
    " to start a new conversation. Your messages are kept for up to"
    f" {inbox.KEPT_FOR.days} days after the last one."
)
"""What `/start` is answered with where the installation names whom its channels answer
for, the name in the place of `{name}` (`greeting`)."""

NEW_CONVERSATION = "Your next message starts a new conversation."
"""What `/new` is answered with."""

NO_PERSON: dict[person.Language, str] = {
    "en": (
        "I can't pass this chat on to a person: I'm an AI assistant, and nobody else answers"
        " here. I'll go on answering your questions as well as I can."
    ),
    "tr": (
        "Bu sohbeti bir kişiye aktaramıyorum: ben bir yapay zekâ asistanıyım ve burada benden"
        " başka kimse yanıt vermiyor. Sorularınızı elimden geldiğince yanıtlamaya devam"
        " edeceğim."
    ),
}
"""What a message that asks for a person in the assistant's place is answered with, in
the language it asked in (`person.asked_for`, ADR 0082), where no account may open the
inbox: that nobody can take the chat over, and that the bot goes on answering. It
promises nothing more. Where an account may, it is answered `PERSON_MAY`."""

PERSON_MAY: dict[person.Language, str] = {
    "en": (
        "I've noted that you'd like a person. Someone may take over this chat, and you'll"
        " be told here if they do; I can't say when, or promise that anyone will. Until"
        " then, I'll go on answering your questions as well as I can."
    ),
    "tr": (
        "Bir kişiyle görüşmek istediğinizi not ettim. Birisi bu sohbeti devralabilir;"
        " devralırsa size buradan haber verilecek. Bunun ne zaman olacağını söyleyemem,"
        " birinin devralacağına da söz veremem. O zamana kadar sorularınızı elimden"
        " geldiğince yanıtlamaya devam edeceğim."
    ),
}
"""What such a message is answered with, in its language, where an account may open the
inbox, and so may take the chat over (`inbox.somebody_may_take_over`, ADR 0090): that the
request was noted, that someone may take the chat over, that the chat is told if they do
(`TAKEN_OVER`), and that the bot goes on answering until then. It promises no person and
no time, and says so: nothing tells the bot whether anybody looks at the inbox."""

TAKEN_OVER: dict[person.Language, str] = {
    "en": (
        "A person has taken over this chat and answers you from here on. The AI"
        " assistant doesn't answer until they hand the chat back."
    ),
    "tr": (
        "Bu sohbeti bir kişi devraldı; bundan sonra size o yanıt verecek. Sohbeti geri"
        " verene kadar yapay zekâ asistanı yanıt vermeyecek."
    ),
}
"""What a chat is told when a person of the installation takes it over, in the language
it asked for one in (ADR 0087): who answers from here on, and who doesn't."""

HANDED_BACK: dict[person.Language, str] = {
    "en": (
        "The person has handed this chat back: the AI assistant answers again from here"
        " on. It wasn't shown what you and the person wrote, so your next message starts"
        " a new conversation."
    ),
    "tr": (
        "Kişi bu sohbeti geri verdi: bundan sonra yine yapay zekâ asistanı yanıt verecek."
        " Asistan, o kişiyle yazdıklarınızı görmedi; bu yüzden bir sonraki mesajınız yeni"
        " bir konuşma başlatır."
    ),
}
"""What a chat is told when it is handed back, in the language it had asked for a person
in (ADR 0087): that the AI answers again, and what it doesn't know."""

UNREADABLE = "Only text can be read for now: write your question as a message."
"""What a photo, a voice note, or anything but text is answered with."""

NO_WORDS = "The model answered with no words."
"""What a completed turn that wrote no text is answered with."""

BROKE_OFF = "The answer broke off before it was finished."
"""Said after what was written of a turn that was interrupted twice."""

STOPPED = "Stopped before anything was written."
"""What a turn its Stop stopped before it wrote any words is answered with."""

START_ANEW = "Send /new to start a new conversation."
"""Said after the explanation of a conversation too long for its model."""

_COMMAND = re.compile(r"\s*/(start|new)(?:@[A-Za-z0-9_]+)?(?:\s|$)")
"""A command: `/start` or `/new`, also as `/new@botname`, with or without what follows."""

_EMPTY_LINE = re.compile(r"\n[^\S\n]*\n")

DATABASE_AWAY = (OperationalError, InterfaceError, NoConnectionError, OSError)
"""What is raised while Postgres is away: never every error of a statement, since one it
refused comes back each time, and would hold up its chat, or every chat, for good."""

_FOR_NOW = (*DATABASE_AWAY, LimiterUnavailableError, UsageUnavailableError)
"""What keeps a message from being answered for now: Postgres or Valkey away."""


async def pause(seconds: float) -> None:
    """How the channels wait, whatever they wait for but a chat to fall quiet (`quiet`):
    a test hands in its own, and no test sleeps through a wait."""
    await asyncio.sleep(seconds)


async def quiet(arrived: asyncio.Event, seconds: float) -> bool:
    """Wait `seconds`, or until `arrived` is set: whether it was. How a chat's task waits
    for its chat to fall quiet, and the one wait a message ends: a test hands in its own,
    as for `pause`."""
    with suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            await arrived.wait()
    return arrived.is_set()


class NotSentError(Exception):
    """A text the channel didn't take: `wait`, it said to wait that long (`after`);
    `for_now`, it couldn't be reached or failed; `refused`, it won't take it, as from a
    bot a person blocked; `undrawable`, it won't draw what a model wrote, which may be sent
    as its text. Its text is the kind alone."""

    def __init__(
        self,
        why: Literal["wait", "for_now", "refused", "undrawable"],
        *,
        after: timedelta | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(why)
        self.why = why
        self.after = after
        self.status = status
        """The channel's status, where it answered one: for the log."""


class Sender(Protocol):
    """How a channel is sent a text, as it is or drawn, and told that an answer is being
    written, and shown what it holds so far. What it is handed is in no channel's form: a
    model's words in their Markdown."""

    async def send(self, chat: str, text: str) -> None:
        """Send `text` to the chat `chat`, by its id on the channel, as it is. Raises
        `NotSentError`."""
        ...

    async def send_drawn(self, chat: str, markdown: str) -> None:
        """Send `markdown`, what a model wrote, to the chat `chat`, drawn as the channel
        draws it, in one message: a part of `drawing.parts`, which isn't too long. Asked
        only of a channel whose `Replies` is told it draws. Raises `NotSentError`,
        `undrawable` where the channel won't draw it."""
        ...

    async def typing(self, chat: str, message: str) -> None:
        """Show in the chat that an answer is being written to its message `message`, the
        newest of those answered as one, or the first where their question is asked once
        more, by that message's id on the channel, which a channel that needs none passes
        over. Raises `NotSentError`."""
        ...

    async def send_draft(self, chat: str, number: int, markdown: str) -> None:
        """Show `markdown`, what a model has written so far, in the chat `chat` as a draft
        of the message that follows, drawn as `send_drawn` draws it, with a Stop the
        channel hands back with the chat and `number` (`StopAsked`): `number` is the
        draft's, one for each question, every draft of one answer shown as one text that
        grows. Asked only of a channel whose `Replies` is told it shows drafts. Raises
        `NotSentError`, `undrawable` where the channel won't draw it."""
        ...


@dataclass(frozen=True, slots=True)
class StopAsked:
    """A person pressed the Stop of an answer's draft, as a channel delivered it, in no
    channel's own form. Of the moment: kept nowhere."""

    chat: str
    """The chat's id on the channel."""
    number: int
    """The draft's number, as it was sent (`draft_number`)."""


@dataclass(frozen=True, slots=True)
class Words:
    """What a model wrote, its Markdown, as it is answered with: sent drawn, where Actio's
    own sentences, each a plain `str`, are sent as they are."""

    text: str


type Said = Words | str
"""One thing a message is answered with: a model's words, or a sentence of Actio's own."""

type Sent = Literal["sent", "not_now"] | NotSentError
"""How a send ended: sent; not now, once `AGAIN_AFTER_S` were waited out; or the channel's
refusal, `refused` or `undrawable`."""


@dataclass(frozen=True, slots=True)
class _Asked:
    """What a question asked already left: its last turn, and how many it had."""

    conversation_id: uuid.UUID
    status: str
    error: str | None
    credits: int | None
    parts: list[Part]
    turns: int


class _Writing:
    """An answer being written for a chat, from when its turn is handed to the runner
    until it is recorded: what its text parts hold so far, by their number, never its
    reasoning, noted as the turn writes it (`note`); the task that shows it as drafts;
    and whether its Stop was asked for."""

    def __init__(self, message_id: uuid.UUID, turn_id: uuid.UUID) -> None:
        self.message_id = message_id
        """The message it answers, by which the log names it."""
        self.turn_id = turn_id
        self.texts: dict[int, list[str]] = {}
        """The pieces of each text part, by the part's number in the answer."""
        self.changed = asyncio.Event()
        """Set when a piece of text is noted, and cleared by whoever looks at it."""
        self.stopped = False
        """Whether its Stop was asked for: no draft is sent after it."""
        self.drafts: asyncio.Task[None] | None = None

    def note(self, step: answering.Step) -> None:
        """Note what `step` writes of a text part. Awaits nothing, and raises nothing."""
        if isinstance(step, Wrote) and step.kind == "text":
            self.texts.setdefault(step.number, []).append(step.text)
            self.changed.set()

    def markdown(self) -> str:
        """The text so far, as the message that follows will be made of it
        (`words_of`)."""
        return words_of("".join(pieces) for _, pieces in sorted(self.texts.items()))


_AGAIN: Literal["again"] = "again"
"""The message is looked at again: the conversation changed under its turn's start."""


class Replies:
    """Answers the chats of the installation's `account` on `channel`, through
    `sender`, as the assistant of `answers_for`, or of nobody named. See the module.

    What the channel can do it is told here: whether it `draws` a model's words
    (`Sender.send_drawn`), else sent as they are, by the plain texts' rule; the longest
    part of them it is sent drawn as one message (`drawn_at_most`, in characters of their
    Markdown, `drawing.parts`); whether it shows `drafts` of an answer being written
    (`Sender.send_draft`), else none is asked and a Stop finds nothing to stop; and every
    how many seconds it is told that an answer is being written (`typing_every_s`,
    `Sender.typing`)."""

    def __init__(
        self,
        sender: Sender,
        *,
        channel: Channel,
        account: str,
        answers_for: str | None,
        draws: bool,
        drawn_at_most: int,
        drafts: bool,
        typing_every_s: float,
        database: async_sessionmaker[AsyncSession],
        catalog: Catalog,
        usage: UsageLimits,
        budgets: Budgets,
        limiter: RateLimiter,
        pace: Rate,
        runner: TurnRunner,
        clock: Callable[[], datetime],
        new_id: Callable[[], uuid.UUID],
    ) -> None:
        self._sender = sender
        self._draws = draws
        self._drawn_at_most = drawn_at_most
        self._shows_drafts = drafts
        self._typing_every_s = typing_every_s
        self.channel = channel
        self.account = account
        """The installation's account on the channel, whose chats these are (`Connected`)."""
        self._answers_for = answers_for
        self._database = database
        self._catalog = catalog
        self._usage = usage
        self._budgets = budgets
        self._limiter = limiter
        self._pace = pace
        self._runner = runner
        self._clock = clock
        self._new_id = new_id
        self._chats: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._arrived: dict[uuid.UUID, asyncio.Event] = {}
        """For each chat that has a task, whether a message of it was kept, or a person
        took it over, since its task last began to read it: set by `wake`, and by `stop`,
        so that a task that waits for its chat to fall quiet goes on at once."""
        self._stopping = False
        self._writing: dict[tuple[str, int], _Writing] = {}
        """The answers being written, by their chat's id on the channel and their draft's
        number."""
        self._stops: set[asyncio.Task[bool]] = set()
        """The Stops whose turns are being stopped: kept until each is done."""

    def wake(self, chat_id: uuid.UUID) -> None:
        """A message of the chat waits: answer it, after those before it, or with them;
        or a person of the installation took the chat over, and what waits is theirs. A
        task of the chat that waits for it to fall quiet reads it again."""
        if self._stopping:
            return
        if chat_id not in self._chats:
            self._arrived[chat_id] = asyncio.Event()
            self._chats[chat_id] = asyncio.create_task(self._chat(chat_id), name=f"chat-{chat_id}")
        self._arrived[chat_id].set()

    async def take_up(self) -> None:
        """Wake every chat that has a message waiting. Raises what Postgres raises."""
        async with self._database() as db:
            chats = await inbox.waiting_chats(db, channel=self.channel, account=self.account)
            await db.commit()
        for chat_id in chats:
            self.wake(chat_id)

    async def say(self, chat: str, text: str) -> None:
        """Send `text` to the chat `chat`, by its id on the channel, as it is and once,
        for a person of the installation who answers in it, or to tell it who does:
        neither waited for nor tried again, so that whoever sends it hears at once what
        became of it, and never cut, so that `PART_AT_MOST` is its caller's to hold.
        Raises `NotSentError`, as the channel's sender does."""
        await self._sender.send(chat, text)

    def stop(self) -> None:
        """No new turn is begun: the process is stopping. A task that waits for its chat
        to fall quiet ends at once, its messages left waiting for the next start."""
        self._stopping = True
        for arrived in self._arrived.values():
            arrived.set()

    def _told_to_stop(self) -> bool:
        """Asked anew each time: the process may be told while a turn is begun, or runs."""
        return self._stopping

    def stop_answer(self, chat: str, number: int) -> None:
        """A person pressed the Stop of the draft `number` in the chat `chat`, by its id
        on the channel: the answer being written there under that number is shown no
        more, and its turn is stopped by the runner, as the page's Stop stops one, in a
        task of its own, so that this holds up nothing. Another chat's number, an answer
        that has ended and a number nobody wrote stop nothing."""
        writing = self._writing.get((chat, number))
        if writing is None or writing.stopped:
            return
        writing.stopped = True
        # Ended now, so that no draft whose HTML is being drawn is asked after the Stop.
        if writing.drafts is not None:
            writing.drafts.cancel()
        logger.info("message %s: the Stop of its answer was taken", writing.message_id)
        stopping = asyncio.create_task(
            self._runner.stop(writing.turn_id), name=f"stop-{writing.turn_id}"
        )
        self._stops.add(stopping)
        stopping.add_done_callback(self._stops.discard)

    async def ended(self) -> None:
        """At the shutdown, once the turns are recorded: give the chats' tasks, and the
        Stops being taken, `LAST_SENDS_S` to end, and end the others."""
        self.stop()
        tasks = {*self._chats.values(), *self._stops}
        if not tasks:
            return
        _, left = await asyncio.wait(tasks, timeout=LAST_SENDS_S)
        for task in left:
            task.cancel()
        await asyncio.gather(*left, return_exceptions=True)

    async def _chat(self, chat_id: uuid.UUID) -> None:
        """Answer the chat's waiting messages, in their order, a burst at a time
        (`burst_of`), each once the chat has fallen quiet, until none is left; or, while a
        person of the installation has the chat, keep its texts for them."""
        pauses = iter(AGAIN_AFTER_S)
        arrived = self._arrived[chat_id]
        try:
            while not self._stopping:
                # Before the read, never between it and the wait: a message kept from here
                # on ends the wait at once, however early it came.
                arrived.clear()
                try:
                    async with self._database() as db:
                        waiting = await inbox.waiting_messages(db, chat_id, at_most=BURST_AT_MOST)
                        await db.commit()
                    if not waiting:
                        # Woken while it looked: a message came in meanwhile.
                        if arrived.is_set():
                            continue
                        return
                    if await self._kept_if_taken(waiting):
                        continue
                    if await self._more_came(waiting, arrived):
                        continue
                    if not await self._answer(burst_of(waiting)):
                        # A message that came while this one was tried is its chat's next,
                        # whose wake started no task: both are taken up now.
                        if arrived.is_set():
                            continue
                        return
                except _FOR_NOW as error:
                    wait = next(pauses, None)
                    logger.warning(
                        "chat %s: its messages can't be answered for now (%s): %s",
                        chat_id,
                        type(error).__name__,
                        "tried again after a pause" if wait is not None else "they wait",
                    )
                    if wait is not None:
                        await pause(wait)
                    elif arrived.is_set():  # as above: a message came meanwhile
                        pauses = iter(AGAIN_AFTER_S)
                    else:
                        return
                else:
                    pauses = iter(AGAIN_AFTER_S)
        # What `_answer` can't answer with Actio's own error: a statement refused where the
        # chat is read, or a message settled. Its kind and its line, never its text, which
        # asyncio would write with its trace.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.error(
                "chat %s: answering it ended on an error nobody expected: %s: its messages wait",
                chat_id,
                raised(error),
            )
        finally:
            self._chats.pop(chat_id, None)
            self._arrived.pop(chat_id, None)

    async def _kept_if_taken(self, waiting: Sequence[Waiting]) -> bool:
        """Whether a person of the installation has the chat, of which `waiting` wait, and
        the texts that wait first were kept for them as lines of the chat, and settled,
        with nothing answered (`inbox.keep_if_taken`): the chat is to be read again then.
        A command and a request for a person are texts as any other. Where a message that
        can't be read waits first, nothing is asked: it is answered so, whoever has the
        chat."""
        texts = list(takewhile(lambda message: message.text is not None, waiting))
        if not texts:
            return False
        async with self._database() as db:
            kept = await inbox.keep_if_taken(db, texts, now=self._clock())
            await db.commit()
        if kept:
            logger.info(
                "chat %s: a person has taken it over: %d of its messages kept for them",
                texts[0].chat_id,
                len(texts),
            )
        return kept

    async def _more_came(self, waiting: Sequence[Waiting], arrived: asyncio.Event) -> bool:
        """Wait until the chat, of which `waiting` wait, has fallen quiet: whether `arrived`
        was set meanwhile, by a message of the chat, by a take-over of it or by the
        process's stop, and the chat is to be read again. A wait nothing ended is over: the
        clock isn't read again for it. There is none where nothing is left of it
        (`quiet_left`), nor for a command, which is answered alone, nor for as many
        messages as are answered as one."""
        if len(waiting) >= BURST_AT_MOST or _is_command(waiting[0]):
            return False
        left = quiet_left(waiting[0].received_at, waiting[-1].received_at, self._clock())
        return left > 0 and await quiet(arrived, left)

    async def _answer(self, burst: list[Waiting]) -> bool:
        """Answer the messages of `burst` as one, and settle them once the answer was
        sent: whether to go on with the chat's next ones. `burst` is left holding what the
        answer settles: `_turn` takes the messages after the first out of it once they are
        settled with its turn, and `_asked` where the first was asked without them. Raises
        the errors of a Postgres or a Valkey away."""
        try:
            said = await self._said_to(burst)
        except _FOR_NOW:
            raise
        # Actio's own: the messages are settled with its error, so that ones that keep
        # failing don't hold up the chat. Its kind and its line, never its text.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning(
                "message %s: it failed on an error nobody expected: %s", burst[0].id, raised(error)
            )
            said = [EXPLANATIONS["internal_error"]]
        if said is None:
            return False
        return await self._reply(burst, said)

    async def _said_to(self, burst: list[Waiting]) -> list[Said] | None:
        """What the messages of `burst`, all of the first one's kind, are answered with:
        `None` while they wait, the process stopping. A command first, then a request for
        a person, then a question, as `_kind_of` tells them."""
        first = burst[0]
        if first.text is None:
            return [UNREADABLE]
        command = _COMMAND.match(first.text)
        if command is not None and command[1] == "start":
            return [greeting(self._answers_for)]
        if command is not None:
            async with self._database() as db:
                await inbox.let_go(db, first.chat_id)
                await db.commit()
            return [NEW_CONVERSATION]
        language = asks_for_a_person(first.text)
        if language is not None:
            # No model, no turn and no pace: the chat keeps when it first asked, which is
            # when the message came, not when it is answered, and what was written, all of
            # the burst being requests, as lines of its own, and its conversation is left
            # as it was (ADR 0082, ADR 0086). Whether an account may take it over is asked
            # at each request, so that the answer follows the accounts and their plans
            # (ADR 0090).
            async with self._database() as db:
                somebody_may = await inbox.somebody_may_take_over(db, self._usage.plans)
                await inbox.person_asked(db, burst)
                await db.commit()
            logger.info("chat %s: a person was asked for", first.chat_id)
            return [(PERSON_MAY if somebody_may else NO_PERSON)[language]]
        return await self._asked(burst)

    async def _asked(self, burst: list[Waiting]) -> list[Said] | None:
        """The answer to the one question the messages of `burst` make, asked now, or from
        its record when the first was asked already: `None` when the process is stopping,
        or its turn was interrupted by it, and the first message waits; and when a person
        of the installation took the chat over while it was looked at again, and the
        messages were kept for them, unanswered (`_kept_if_taken`)."""
        for look in range(LOOKS_AT_MOST):
            if self._stopping:
                return None
            if look and await self._kept_if_taken(burst):
                # Taken over since the chat was read, as in the minute a turn of a process
                # that is gone is waited for: no turn is begun for it now, and what waited
                # is whoever took the chat's (ADR 0087).
                return None
            async with self._database() as db:
                before = await _asked_before(db, burst[0].id)
                await db.commit()
            if before is not None:
                # What was asked with the first was settled with its turn: those that wait
                # behind it still were no part of its question. Its answer settles it
                # alone, and they are the chat's next burst.
                del burst[1:]
            if before is None:
                said = await self._turn(burst, None, counted=look > 0)
            elif before.status == "running":
                # Its process is gone, or the turn would be this process's: it is given
                # up on once it has been silent for long enough.
                await pause(LOOKED_AGAIN_AFTER.total_seconds())
                async with self._database() as db:
                    await turns.give_up_on_stale(db, before.conversation_id, now=self._clock())
                    await db.commit()
                continue
            elif before.status == "interrupted" and before.turns == 1:
                said = await self._turn(burst, before, counted=True)
            else:
                return said_of(before.status, before.error, before.credits, before.parts)
            if said != _AGAIN:
                return said
        return [EXPLANATIONS["internal_error"]]

    async def _turn(
        self, burst: list[Waiting], before: _Asked | None, *, counted: bool
    ) -> list[Said] | Literal["again"] | None:
        """Ask the one question the messages of `burst` make now, under the first one's
        id: a new one, or, `before`, once more. Its pace is counted first, once however
        many messages it is made of, unless it was `counted` already: however often it is
        looked at. The messages after the first are settled in the transaction that begins
        its turn, and taken out of `burst`. What it is answered with, `_AGAIN` when the
        conversation changed under the turn's start, or `None` when the process is
        stopping, before the turn began or while it ran."""
        first, newest = burst[0], burst[-1]
        now = self._clock()
        if not counted:
            charged = await self._limiter.charge(
                Take(TURNS_USER, str(first.user_id), self._pace), now=now
            )
            if charged.wait:
                return [starting.too_fast(math.ceil(charged.wait.total_seconds()))]
        account = Account(first.user_id, is_guest=True, own_plan=None)
        async with self._database() as db:
            question: starting.NewQuestion | starting.AnswerAgain
            held: uuid.UUID | None = None
            if before is None:
                held = await inbox.conversation_of(db, first.chat_id)
                parent = None if held is None else await inbox.follows(db, held)
                conversation_id = held if held is not None else self._new_id()
                question = starting.NewQuestion(first.id, [_question_of(burst)], parent)
            else:
                conversation_id = before.conversation_id
                question = starting.AnswerAgain(first.id)
            try:
                started = await starting.begin(
                    db,
                    account,
                    conversation_id,
                    question,
                    model=None,
                    thinking=False,
                    tools=False,
                    now=now,
                    catalog=self._catalog,
                    usage=self._usage,
                    budgets=self._budgets,
                    toolbox=Toolbox(),
                    new_id=self._new_id,
                    with_title=False,
                    # Answered from the installation's knowledge base, where it has one
                    # (ADR 0080), as the assistant of whom the installation answers for
                    # (ADR 0081), told of a person where its question speaks of one (ADR
                    # 0090).
                    knowledge=True,
                    chat=context.Chat(self._answers_for, speaks_of_a_person),
                )
            except turns.StillAnsweringError:
                # A turn of a process that is gone: given up on once silent long enough.
                await db.rollback()
                await pause(LOOKED_AGAIN_AFTER.total_seconds())
                return _AGAIN
            except (
                turns.AlreadyAskedError,
                turns.NoSuchConversationError,
                tree.NoSuchMessageError,
                tree.OutOfTurnError,
            ):
                return _AGAIN
            except starting.NoModelReadyError as error:
                return [starting.NOT_READY.get(error.state, EXPLANATIONS["model_unavailable"])]
            except starting.NotSearchedHereError:
                return [starting.NOT_SEARCHED_HERE]
            except starting.CantBeSearchedError:
                # A chat has no documents of its own: the knowledge base couldn't be.
                return [starting.CANT_BE_LOOKED_UP]
            except turns.TooManyAnswersError as error:
                return [starting.too_many_answers(error.running, error.at_once)]
            except starting.NoBudgetError as error:
                return [starting.no_budget(error.title, error.seconds)]
            except LimitReachedError as reached:
                return [starting.limit_reached(reached, now)]
            if self._told_to_stop():
                # Told to stop while it was begun: nothing of it is kept, and it waits.
                await self._usage.release(started.reserved, now=now)
                return None
            try:
                if before is None:
                    # Only where the chat still holds what was read above: handed back
                    # while its question was begun, it keeps none (ADR 0087).
                    await inbox.hold_on_to(
                        db, first.chat_id, started.begun.conversation.id, held=held
                    )
                if len(burst) > 1:
                    # The question holds their text from now on, and the first message, which
                    # waits until the answer was sent, leads to it by its id.
                    await inbox.settle(db, [message.id for message in burst[1:]], now=now)
                await db.commit()
            except BaseException:
                await self._usage.release(started.reserved, now=now)  # it never started
                raise
        _say_answered_as_one(burst)
        del burst[1:]
        started.say_how_asked()
        ended = await self._run(started, first, newest)
        if ended.recorded != "recorded" or ended.ending.status == "interrupted":
            # Interrupted by the process's stop, the message waits for the next start.
            # Given up on meanwhile, or gone with its conversation, it is looked at again.
            return None if self._told_to_stop() else _AGAIN
        return said_of(ended.ending.status, ended.ending.error, ended.credits, ended.ending.parts)

    async def _run(self, started: starting.Started, first: Waiting, newest: Waiting) -> Ended:
        """Run the turn in the app's runner, saying all the while that an answer is being
        written to `newest`, the last of the messages its question is made of, or, of a
        question asked once more, the first, the only one of them that still waits, and,
        where the channel shows drafts, showing what it has written as drafts, under the number
        the `first` makes, whose id is the question's (`draft_number`), whose Stop stops it
        (`stop_answer`); and wait until it is recorded. Both end before anything of the
        answer is sent."""
        outcome: asyncio.Future[Ended] = asyncio.get_running_loop().create_future()
        turn_id = started.begun.turn.id
        number = draft_number(first.id)
        writing = _Writing(first.id, turn_id)
        self._runner.start(
            turn_id, _answered(started, outcome, writing, self._database, self._clock)
        )
        shown = [asyncio.create_task(self._typing(newest, outcome))]
        if self._shows_drafts:
            writing.drafts = asyncio.create_task(self._drafts(first.chat, number, writing))
            shown.append(writing.drafts)
            self._writing[first.chat, number] = writing
        try:
            return await outcome
        finally:
            self._writing.pop((first.chat, number), None)
            for task in shown:
                task.cancel()
            await asyncio.gather(*shown, return_exceptions=True)

    async def _typing(self, waiting: Waiting, outcome: asyncio.Future[Ended]) -> None:
        """Every `typing_every_s` the channel was given, until the turn is recorded: a
        failure of it is nothing."""
        while not outcome.done():
            with suppress(NotSentError):
                await self._sender.typing(waiting.chat, waiting.message)
            await asyncio.wait({outcome}, timeout=self._typing_every_s)

    async def _drafts(self, chat: str, number: int, writing: _Writing) -> None:
        """Until it is cancelled, as the turn is recorded: once the text has changed, its
        whole as a draft under `number`, and after it a pause of `DRAFT_EVERY_S`, longer
        in proportion past `DRAFT_PACED_FROM` characters, before the text is looked at
        again. No draft of a blank text; none of one longer than a message is drawn of,
        from where on its typing line alone goes on; none once its Stop was asked for.

        A draft that fails changes nothing of the turn or of the message that follows.
        Told to wait, nothing is sent until the wait is over, and that draft isn't sent
        again: the next is of the newer text. Refused, or words the channel's writer won't
        write (`undrawable` with no status), no more drafts are sent for the answer;
        anything else, a draft the channel won't draw among them, that draft is let go,
        and the next tried at its time. An error nobody expected ends the answer's drafts,
        with one line."""
        shown = ""
        try:
            while True:
                await writing.changed.wait()
                writing.changed.clear()
                markdown = writing.markdown()
                if writing.stopped or len(markdown) > drawing.DRAWN_AT_MOST:
                    return
                if not markdown or markdown == shown:
                    continue
                shown = markdown
                try:
                    await self._sender.send_draft(chat, number, markdown)
                except NotSentError as error:
                    # Refused by the channel, or words its writer won't write, which the
                    # same text, longer, seldom makes drawable: no draw of each a second.
                    if error.why == "refused" or (
                        error.why == "undrawable" and error.status is None
                    ):
                        return
                    if error.why == "wait" and error.after is not None:
                        await pause(error.after.total_seconds())
                        continue
                await pause(DRAFT_EVERY_S * max(1.0, len(markdown) / DRAFT_PACED_FROM))
        # A mistake of Actio's own: the answer is no longer shown while it is written, and
        # nothing else changes. Its kind and its line, never its text.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning(
                "message %s: its answer's drafts ended on an error nobody expected: %s",
                writing.message_id,
                raised(error),
            )

    async def _reply(self, burst: Sequence[Waiting], said: Sequence[Said]) -> bool:
        """Send `said` to the chat, in its order, each a message or more of its own: what
        a model wrote drawn (`_drawn`), where the channel draws, and Actio's own sentences
        as they are, cut into parts (`_plain`), as a model's words are where it doesn't;
        and settle the messages of `burst`, which it answers, together, once the last part
        was sent, or refused: whether to go on with the chat's next message."""
        waiting = burst[0]
        for one in said:
            if isinstance(one, Words) and self._draws:
                sent = await self._drawn(waiting, one.text)
            elif isinstance(one, Words):
                sent = await self._plain(waiting.chat, one.text)
            else:
                sent = await self._plain(waiting.chat, one)
            if sent == "not_now":
                logger.warning(
                    "message %s: its answer couldn't be sent for now: it waits for its"
                    " chat's next message, or the next start",
                    waiting.id,
                )
                return False
            if isinstance(sent, NotSentError):
                logger.warning(
                    "message %s: the channel refused its answer (status %s): it is settled",
                    waiting.id,
                    sent.status,
                )
                break
        async with self._database() as db:
            await inbox.settle(db, [message.id for message in burst], now=self._clock())
            await db.commit()
        _say_answered_as_one(burst)
        return True

    async def _drawn(self, waiting: Waiting, markdown: str) -> Sent:
        """Send what a model wrote, drawn, a part a message (`drawing.parts`), each as long
        as the channel draws at the most (`drawn_at_most`): a part too long to draw, or one
        the channel won't draw, is sent as its text instead, with a line in the log, and so
        are the words whole when they can't be cut. How the first part that wasn't sent
        ended, or `sent`."""
        try:
            # In a thread: reading a long answer can take a quarter of a second, measured.
            found = await asyncio.to_thread(drawing.parts, markdown, self._drawn_at_most)
        except drawing.NotDrawnError as not_drawn:
            # `long`, its tables too large to read; `unread`, a mistake of the parser's.
            logger.info(
                "message %s: its answer isn't read to be drawn (%s): it is sent as its text",
                waiting.id,
                not_drawn.why,
            )
            return await self._plain(waiting.chat, markdown)
        # A mistake of the reader's: the words go as their text, so that an answer that
        # can't be read doesn't hold up its chat for good. Its kind and its line.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning(
                "message %s: its answer couldn't be cut to be drawn, on an error nobody"
                " expected: %s: it is sent as its text",
                waiting.id,
                raised(error),
            )
            return await self._plain(waiting.chat, markdown)
        for part in found:
            if part.too_long:
                logger.info(
                    "message %s: a part of its answer is too long to draw: it is sent as its text",
                    waiting.id,
                )
                sent = await self._plain(waiting.chat, part.markdown)
            else:
                sent = await self._send(waiting.chat, part.markdown, drawn=True)
                if isinstance(sent, NotSentError) and sent.why == "undrawable":
                    logger.warning(
                        "message %s: the channel won't draw a part of its answer (%s): it is"
                        " sent as its text",
                        waiting.id,
                        f"status {sent.status}" if sent.status else "not written",
                    )
                    sent = await self._plain(waiting.chat, part.markdown)
            if sent != "sent":
                return sent
        return "sent"

    async def _plain(self, chat: str, text: str) -> Sent:
        """Send `text` as it is, cut into parts: how the first part that wasn't sent
        ended, or `sent`."""
        for part in cut(text):
            sent = await self._send(chat, part)
            if sent != "sent":
                return sent
        return "sent"

    async def _send(self, chat: str, text: str, *, drawn: bool = False) -> Sent:
        """Send one part, as it is, or `drawn`. A channel that says to wait is waited for,
        and sent the part again; one that fails for now is tried again after each of
        `AGAIN_AFTER_S`."""
        pauses = iter(AGAIN_AFTER_S)
        while True:
            try:
                if drawn:
                    await self._sender.send_drawn(chat, text)
                else:
                    await self._sender.send(chat, text)
            except NotSentError as error:
                if error.why == "wait" and error.after is not None:
                    await pause(error.after.total_seconds())
                    continue
                if error.why in ("refused", "undrawable"):
                    return error
                wait = next(pauses, None)
                if wait is None:
                    return "not_now"
                await pause(wait)
            else:
                return "sent"


type Connected = Mapping[tuple[Channel, str], Replies]
"""The channels that run in this process, each by its name and the installation's account
on it, as a chat's row names the two: how whoever answers in a chat by hand sends to it
(`Replies.say`) and has it read again (`Replies.wake`). A chat of a channel that is off,
or of another account of it, as another bot's, has none."""


def quiet_left(oldest: datetime, newest: datetime, now: datetime) -> float:
    """How many seconds more a chat's messages are held back at `now`, the first of them
    taken in at `oldest` and the last at `newest`, for another to be answered with them:
    until `newest` has waited `QUIET_S`, or `oldest` `HELD_AT_MOST_S`, whichever is first.
    Never negative, and never longer than `QUIET_S`, also for a clock that was set back
    since."""
    until = min(
        newest + timedelta(seconds=QUIET_S),
        oldest + timedelta(seconds=HELD_AT_MOST_S),
    )
    return max(0.0, min(QUIET_S, (until - now).total_seconds()))


type _Kind = Literal["unreadable", "command", "person", "question"]


def _is_command(message: Waiting) -> bool:
    return message.text is not None and _COMMAND.match(message.text) is not None


def asks_for_a_person(text: str) -> person.Language | None:
    """The language `text` asks for a person in, by the rules (`person.asked_for`), which
    are given its first `PERSON_READ_AT_MOST` characters alone: `None` where they find no
    request there. The one place the rules are asked, so that what a message is told to
    be, what it is answered by, and the language its chat is told in who answers from
    then on (`actio.channels.handover`) never differ."""
    return person.asked_for(text[:PERSON_READ_AT_MOST])


def speaks_of_a_person(text: str) -> bool:
    """Whether `text`, a question as its model is shown it, holds a word that may mean a
    person to talk to (`person.spoken_of`), in its first `PERSON_READ_AT_MOST` characters,
    since the time that takes grows with the text too: what a chat's turn is told of a
    person goes by it (`context.Chat`, ADR 0090), and nothing else. The texts of a burst
    are one question's, and the bound is on them together."""
    return person.spoken_of(text[:PERSON_READ_AT_MOST])


def _kind_of(message: Waiting) -> _Kind:
    """What kind of message it is, told by itself alone, which is what it is answered by
    (`Replies._said_to`)."""
    if message.text is None:
        return "unreadable"
    if _is_command(message):
        return "command"
    return "question" if asks_for_a_person(message.text) is None else "person"


def burst_of(waiting: Sequence[Waiting]) -> list[Waiting]:
    """Which of a chat's waiting messages, `waiting` in the order they came in, are
    answered as one: the first and those straight after it of its kind, `BURST_AT_MOST`
    at the most, and a command always alone. None where none waits."""
    if not waiting:
        return []
    kind = _kind_of(waiting[0])
    at_most = 1 if kind == "command" else BURST_AT_MOST
    return [
        waiting[0],
        *takewhile(lambda message: _kind_of(message) == kind, waiting[1:at_most]),
    ]


def _question_of(burst: Sequence[Waiting]) -> TextPart:
    """The one question the messages of `burst`, each a text, make: their texts as they
    were kept, in their order, a line's end between (`JOINED_BY`). One part, since a model
    is shown a message's parts with nothing between them."""
    return TextPart(
        text=JOINED_BY.join(message.text for message in burst if message.text is not None)
    )


def _say_answered_as_one(burst: Sequence[Waiting]) -> None:
    """One line for a burst of more than one message, once it is settled but for the
    message that carries its question: the first one's id and how many, never a text."""
    if len(burst) > 1:
        logger.info(
            "message %s: the first of %d messages of its chat that are answered as one",
            burst[0].id,
            len(burst),
        )


def _answered(
    started: starting.Started,
    outcome: asyncio.Future[Ended],
    writing: _Writing,
    database: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime],
) -> Callable[[Halt], Coroutine[Any, Any, None]]:
    """The work the runner runs: the turn answered, what it writes noted in `writing`
    for its drafts, and how it ended handed to `outcome`, a mistake of Actio's own too,
    which the chat's task says. A cancellation from outside cancels `outcome`."""

    async def noted(step: answering.Step) -> None:
        """Nobody reads along with a channel's turn: what it writes is noted, for its
        drafts, and nothing is awaited or raised."""
        writing.note(step)

    async def work(halt: Halt) -> None:
        try:
            ended = await started.answer(emit=noted, halt=halt, clock=clock, open_session=database)
        except Exception as error:  # noqa: BLE001 - handed to the chat's task, which says it
            if not outcome.done():
                outcome.set_exception(error)
        else:
            if not outcome.done():
                outcome.set_result(ended)
        finally:
            if not outcome.done():
                outcome.cancel()

    return work


async def _asked_before(db: AsyncSession, question_id: uuid.UUID) -> _Asked | None:
    """What the question `question_id` left when it was asked already: `None` when it
    wasn't, or its conversation is gone."""
    conversation_id = await db.scalar(
        select(Message.conversation_id).where(Message.id == question_id)
    )
    if conversation_id is None:
        return None
    last = await db.scalar(
        select(Turn)
        .where(Turn.conversation_id == conversation_id, Turn.question_id == question_id)
        .order_by(Turn.created_at.desc(), Turn.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if last is None:
        return None
    asked = await db.scalar(
        select(func.count())
        .select_from(Turn)
        .where(Turn.conversation_id == conversation_id, Turn.question_id == question_id)
    )
    parts = await turns.answer_of(db, last)
    return _Asked(conversation_id, last.status, last.error, last.credits, parts or [], asked or 0)


def said_of(
    status: str, error: str | None, credits: int | None, parts: Sequence[Part]
) -> list[Said]:
    """What a turn that ended is answered with, as the page says it: what it wrote, its
    text alone, as the model's `Words`, and for a turn that failed its explanation, with
    `COUNTED` where it cost something, and for a conversation too long for its model, that
    `/new` starts another. A completed turn that wrote no text says so; one stopped, by
    its Stop, is what it wrote alone, or that it was stopped before it wrote anything
    (`STOPPED`); one interrupted, that it broke off. What Actio says is a plain `str`."""
    words = words_of(part.text for part in parts if isinstance(part, TextPart))
    if status == "completed":
        return [Words(words) if words else NO_WORDS]
    if status == "failed":
        explanation = EXPLANATIONS.get(error or "internal_error", EXPLANATIONS["internal_error"])
        if credits:
            explanation = f"{explanation} {COUNTED}"
        if error == "context_overflow":
            explanation = f"{explanation} {START_ANEW}"
        return [Words(words), explanation]
    if status == "stopped":
        return [Words(words) if words else STOPPED]
    return [Words(words), BROKE_OFF]


def greeting(answers_for: str | None) -> str:
    """What `/start` is answered with: `GREETING_FOR` with `answers_for`, whom the
    installation's channels answer for, in the place of `{name}`, as it is, a brace in it
    a brace; or `GREETING`, where it names nobody."""
    if not answers_for:
        return GREETING
    return GREETING_FOR.replace("{name}", answers_for)


def words_of(texts: Iterable[str]) -> str:
    """The words of an answer's text parts, `texts`, in their order, as it is answered
    with: those that aren't blank, an empty line between each. The one join for what was
    recorded and for a draft of what is being written, so that the last draft is the
    beginning of the message that follows."""
    return "\n\n".join(text for text in texts if text.strip())


def draft_number(message_id: uuid.UUID) -> int:
    """The number of the drafts of the answer to the message `message_id`, made of its
    id: never 0, which Telegram refuses, the same after a restart, and a whole number
    that JSON carries exactly, of 2**53 - 1 at the most."""
    return message_id.int % (2**53 - 1) + 1


def units(text: str) -> int:
    """How long `text` is in UTF-16 code units, as the channel counts it: a character
    outside the Basic Multilingual Plane, an emoji's, is two."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def cut(text: str, at_most: int = PART_AT_MOST) -> list[str]:
    """`text` cut into parts of at most `at_most` UTF-16 code units each: at the last
    empty line, else at the last line's end, else at the last white space, each only
    where it leaves a part at least half full, so that no line is sent alone before a
    long word, else between two characters, never inside a surrogate pair. The white space
    at a cut is left out, and so is that at either end: nothing else is lost, and no part
    is empty or blank."""
    parts: list[str] = []
    rest = text.strip()
    while rest:
        if units(rest) <= at_most:
            parts.append(rest)
            break
        window = rest[: _fits(rest, at_most)]
        at = _cut_at(window, at_most // 2)
        parts.append(rest[:at].rstrip())
        rest = rest[at:].lstrip()
    return parts


def _fits(text: str, at_most: int) -> int:
    """How many characters of `text`, from its start, are `at_most` code units or fewer."""
    counted = 0
    for at, character in enumerate(text):
        counted += 2 if ord(character) > 0xFFFF else 1
        if counted > at_most:
            return at
    return len(text)


def _cut_at(window: str, half: int) -> int:
    """Where `window`, the most of a text that fits a part, is cut: the last empty line,
    line's end or white space of it that leaves a part of `half` code units or more, in
    that order, and else its end."""
    found = [match.start() for match in _EMPTY_LINE.finditer(window)]
    candidates = [
        found[-1] if found else -1,
        window.rfind("\n"),
        max((at for at, character in enumerate(window) if character.isspace()), default=-1),
    ]
    for at in candidates:
        if at > 0 and units(window[:at].rstrip()) >= half:
            return at
    return len(window)


def raised(error: BaseException) -> str:
    """The kind of `error` and the line that raised it, as `KeyError at replies.py:200`:
    what the code says of it, and nothing of its text."""
    kind, trace = type(error).__qualname__, error.__traceback__
    if trace is None:
        return kind
    while trace.tb_next is not None:
        trace = trace.tb_next
    return f"{kind} at {Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}"
