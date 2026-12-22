"""The tables behind the channels: a chat on a channel, with who has taken it over; each
message it sent; and what was written in it that no conversation of its holds, by the
person or by whoever answered them."""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from actio.chat.models import Conversation
from actio.core.database import Base
from actio.identity.models import User

Channel = Literal["telegram", "whatsapp"]
Kind = Literal["text", "unreadable"]
Writer = Literal["person", "staff"]


class ChannelChat(Base):
    """A chat on a channel, such as a private chat with the installation's Telegram bot,
    or with its WhatsApp number: a guest account of its own, the conversation its
    questions go to, when it asked for a person, and since when one has it, and who.

    A chat is taken over while `taken_at` is set, whatever `taken_by` holds: the bot
    answers nothing in it then (ADR 0087).

    It goes with its account, which the guests' sweep deletes once the chat has been
    silent for `inbox.KEPT_FOR`, with its conversations."""

    __tablename__ = "channel_chats"
    __table_args__ = (
        UniqueConstraint("channel", "account", "external_id"),
        CheckConstraint("channel IN ('telegram', 'whatsapp')", name="channel_is_known"),
        CheckConstraint("taken_by IS NULL OR taken_at IS NOT NULL", name="taken_by_when_taken"),
        # An account that is deleted is looked for here: the guests' sweep deletes many.
        Index(None, "taken_by", postgresql_where=text("taken_by IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    channel: Mapped[Channel] = mapped_column(String)
    """The service the chat is on."""
    account: Mapped[str]
    """Which of the installation's accounts on the channel it is held with: on Telegram,
    the bot's id, the part of its token before the colon, which is no secret; on
    WhatsApp, the number's id at Meta, no secret either."""
    external_id: Mapped[str]
    """The chat's id there, as text: on WhatsApp, the person's phone number where Meta
    gives one, the id a test number takes a text to, as seen on 2026-12-20, and else their
    business-scoped user id (ADR 0083, revision of 2026-12-20)."""
    # Named through their classes: loading this module loads the tables it points at.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"), index=True)
    """The guest the chat is."""
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(Conversation.id, ondelete="SET NULL"), index=True
    )
    """The conversation its next question goes to. Empty until its first question, after
    `/new`, and once whoever took the chat over has handed it back."""
    created_at: Mapped[datetime]
    person_asked_at: Mapped[datetime | None]
    """When the chat first asked for a person in the assistant's place, as
    `actio.channels.person` recognises a request, by when that message was taken in
    (ADR 0085): empty until it does, kept as it was at the next (ADR 0082), and emptied
    when the chat is handed back (ADR 0087). The inbox lists the chats that have one, the
    oldest first (`actio.channels.handover`)."""
    taken_at: Mapped[datetime | None]
    """When a person of the installation took the chat over: empty until one does, and
    again once it is handed back."""
    taken_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    """The account that took it over. Empty where nobody has, and where the account was
    deleted since: the chat stays taken then, for another to hand back."""


class ChannelMessage(Base):
    """A message a chat sent, kept from when it is taken in until it is answered.

    Its id is also the id of the question's message, where it is the first of a burst
    asked as one question (ADR 0085), or alone: a message taken in twice is one row, and
    one asked already is never asked again (`turns.AlreadyAskedError`)."""

    __tablename__ = "channel_messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "external_id"),
        CheckConstraint("kind IN ('text', 'unreadable')", name="kind_is_known"),
        # A question's text is its message's once it is answered: none is kept twice.
        CheckConstraint("settled_at IS NULL OR text IS NULL", name="settled_keeps_no_text"),
        # The waiting messages of a chat, in the order they came.
        Index(None, "chat_id", "arrival", postgresql_where=text("settled_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(ChannelChat.id, ondelete="CASCADE"))
    external_id: Mapped[str]
    """The message's id on the channel, as text: one in its chat."""
    arrival: Mapped[int] = mapped_column(BigInteger, Identity())
    """The order messages came in, the database's own count: a chat's are answered by
    it."""
    kind: Mapped[Kind] = mapped_column(String)
    """`text`, or `unreadable`: a photo, a voice note, anything but text."""
    text: Mapped[str | None]
    """What was written, made storable, while the message waits; emptied once it is
    settled."""
    received_at: Mapped[datetime]
    """When it was taken in: how long its chat has been quiet goes by it."""
    settled_at: Mapped[datetime | None]
    """When it was answered, or let go of, or became part of the question of a message
    before it, which holds its text (ADR 0085). Empty while it waits."""


class ChannelLine(Base):
    """A line of a chat that is no message of its conversations, kept for whoever reads
    the chat in the inbox (ADR 0086, ADR 0087), which no question holds and no model is
    shown: what the person wrote to ask for a person in the assistant's place, what they
    wrote while the chat was taken over, and what the installation's own people answered
    them then.

    It goes with its chat."""

    __tablename__ = "channel_lines"
    __table_args__ = (
        CheckConstraint("by IN ('person', 'staff')", name="by_is_known"),
        CheckConstraint("written_by IS NULL OR by = 'staff'", name="written_by_of_the_staff"),
        # A chat's lines by when they were written: its first one, and its newest.
        Index(None, "chat_id", "written_at"),
        # As `ChannelChat.taken_by`'s, and for its reason.
        Index(None, "written_by", postgresql_where=text("written_by IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    """Of a line of the person's, the id of the message it was, `ChannelMessage.id`: a
    line kept twice is one row. Of one of the staff's, an id of its own."""
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(ChannelChat.id, ondelete="CASCADE"))
    by: Mapped[Writer] = mapped_column(String)
    """Who wrote it: the `person` who writes to the installation, or one of its own
    people, its `staff`."""
    written_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    """Of a line of the staff's, the account that wrote it: empty once that is deleted,
    and always of a line of the person's."""
    text: Mapped[str]
    """What was written, whole, made storable where it came in."""
    written_at: Mapped[datetime]
    """When its message was taken in, `ChannelMessage.received_at`; of a line of the
    staff's, when it had been sent."""
