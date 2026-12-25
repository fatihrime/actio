"""A channel's messages as they arrive, taken in the same way whatever the channel: each
kept, in a transaction of its own, and its chat woken (`Arrivals.kept`); a new chat
counted against the channels' own limit of new guests, under the channel's name, nothing
of it kept past that, and told once, while that lasts, that it was refused
(`Arrivals.tell`), when the channel is free to wait for its service; and the chats with a
waiting message taken up, once Postgres answers (`Arrivals.take_up`). How a channel's
messages come, a poll or a webhook, and when its service is told they were had, are the
channel's own.

Each line in the log begins with the channel's name, and is its own module's logger's,
`actio.channels.<channel>`: what a channel says, it says under one name.
"""

import logging
import math
import uuid
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.channels import inbox, replies
from actio.channels.inbox import Incoming
from actio.channels.models import Channel
from actio.channels.replies import DATABASE_AWAY, NotSentError, Replies, Sender
from actio.core.rate_limit import GUESTS_ADDRESS, LimiterUnavailableError, Rate, RateLimiter, Take

PAUSES_S = (1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
"""The pauses before a channel's service, or the database, is asked again after a
failure: growing, and the last for as long as it lasts."""

FOR_NOW = (*DATABASE_AWAY, LimiterUnavailableError)
"""What keeps a message from being taken in for now: Postgres or Valkey away."""


def pauses() -> Iterator[float]:
    """`PAUSES_S`, the last for as long as it is asked for."""
    yield from PAUSES_S
    while True:
        yield PAUSES_S[-1]


@dataclass(frozen=True, slots=True)
class Refused:
    """A new chat the new chats' limit refused, nothing of it kept, which is to be told
    so (`Arrivals.tell`)."""

    chat: str
    """The chat's id on the channel."""
    wait: timedelta
    """How long until the limit takes one again."""
    now: datetime
    """When it was refused."""


class Arrivals:
    """How the messages of the installation's `account` on `channel` are taken in, for
    `replies` to answer them, a new chat told through `sender` that it was refused. See
    the module."""

    def __init__(
        self,
        replies: Replies,
        sender: Sender,
        *,
        channel: Channel,
        account: str,
        database: async_sessionmaker[AsyncSession],
        limiter: RateLimiter,
        new_guests: Rate,
        clock: Callable[[], datetime],
        new_id: Callable[[], uuid.UUID],
    ) -> None:
        self._replies = replies
        self._sender = sender
        self._channel = channel
        self._account = account
        self._database = database
        self._limiter = limiter
        self._new_guests = new_guests
        self._clock = clock
        self._new_id = new_id
        self._logger = logging.getLogger(f"actio.channels.{channel}")
        self._told: dict[str, datetime] = {}
        """The new chats told of the new chats' limit, each until the wait it was told:
        told once."""

    async def take_up(self) -> None:
        """The chats with waiting messages, taken up once Postgres answers: asked again
        after a pause that grows while it doesn't."""
        pausing = pauses()
        while True:
            try:
                await self._replies.take_up()
            except FOR_NOW as error:
                self._logger.warning(
                    "%s: the waiting messages can't be read (%s): read again after a pause",
                    self._channel,
                    type(error).__name__,
                )
                await replies.pause(next(pausing))
            else:
                return

    async def kept(self, incoming: Incoming) -> Refused | None:
        """Keep the message in a transaction of its own, and wake its chat: `None`; or,
        for a new chat the new chats' limit refused, nothing of it kept, what it is to be
        told (`tell`), which the channel sends when it is free to wait for its service.
        Raises `FOR_NOW`'s errors, and any other a statement raises."""
        now = self._clock()
        try:
            async with self._database() as db:
                chat_id = await inbox.take_in(
                    db,
                    incoming,
                    channel=self._channel,
                    account=self._account,
                    now=now,
                    new_id=self._new_id,
                    admits=self._admits,
                )
                await db.commit()
        except inbox.TooManyNewError as refused:
            return Refused(incoming.chat, refused.wait, now)
        self._replies.wake(chat_id)
        return None

    async def _admits(self) -> None:
        """Count a new chat as a new guest, under the channel's name: raise
        `TooManyNewError` past the limit."""
        charged = await self._limiter.charge(
            Take(GUESTS_ADDRESS, self._channel, self._new_guests), now=self._clock()
        )
        if charged.wait:
            raise inbox.TooManyNewError(charged.wait)

    async def tell(self, refused: Refused) -> None:
        """Tell a new chat the new chats' limit refused it, once while that lasts: a
        failed send of it is let go."""
        now = refused.now
        self._told = {told: until for told, until in self._told.items() if until > now}
        seconds = max(1, math.ceil(refused.wait.total_seconds()))
        self._logger.info(
            "%s: a new chat was refused for the new chats' limit, for about %d s",
            self._channel,
            seconds,
        )
        if refused.chat in self._told:
            return
        self._told[refused.chat] = now + refused.wait
        with suppress(NotSentError):
            await self._sender.send(refused.chat, inbox.too_many_new(seconds))
