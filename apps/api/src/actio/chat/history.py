"""The search of an account's conversations, by the words of their messages and of their
titles (ADR 0097).

- **What is searched** is the text of the `text` parts of every message of the account's
  conversations, on every branch, shown or not, and each conversation's title. Never a
  model's reasoning, a call of a tool, or a name of the stored JSON (`models.TEXTS`).
- **How it matches:** Postgres makes the words, of what is searched and of what is asked
  alike, never code here. A word is letters and digits, and every sign parts words. Every
  word asked for has to begin a word of one text, one message's or the title's: `ref pol`
  finds "refund policy", and `array` finds `np.array`.
- **What it finds** is conversations, in the list's order and its pages
  (`conversations.list_page`), each with the newest message that holds every word.
- **An excerpt** of that message, and the title, come in pieces, those that were asked for
  told from the rest (`excerpt`, `whole`), made here from what the statement read.

It is one statement (`find`), which starts from the account's conversations: whose they
are is in the statement itself. These functions never commit, and read no clock.
"""

import re
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    CTE,
    ColumnElement,
    Text,
    bindparam,
    cast,
    func,
    literal,
    literal_column,
    or_,
    select,
    true,
    tuple_,
)
from sqlalchemy.dialects.postgresql import TSQUERY, TSVECTOR, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from actio.chat.conversations import Cursor
from actio.chat.models import FOLDED, FOLDED_TO, TEXTS, Conversation, Message, Role

QUERY_MAX = 200
"""The longest search, in characters: as long as a title may be."""

EXCERPT_FROM = 20_000
"""How much of a message's text a search reads to make its excerpt, in characters, from
its beginning. A question may have 100,000, and a page 100 messages: what is read is
looked through on the one thread that serves everybody."""

EXCERPT_CHARS = 200
"""The longest excerpt of a message, in characters, its `…` among them."""

EXCERPT_BEFORE = 40
"""How far before the first word that was found an excerpt begins, at the most."""

CUT = "…"
"""What stands at an end of an excerpt where the text goes on."""

MARKED_AT_MOST = 12
"""How many words of a search are looked for in a text, to be marked: its longest, and of
those as long as each other the first by their letters. Postgres finds a message by every
word, however many; the look for the marks tries each of its words at every word's start
of a text, on the one thread that serves everybody, and what a page's excerpts cost grew
with how many it tried: for 100 messages of 20,000 characters with nothing to mark, 47 ms
with one word, up to 322 ms with some fifty that begin alike, and up to 111 ms with the
twelve longest of them (ADR 0097, "Measured")."""

_LOOKED_AT = str.maketrans(FOLDED, FOLDED_TO)


@dataclass(frozen=True, slots=True)
class Piece:
    """A piece of a text, as it was written, and whether it was asked for: the letters of
    a word that a word of the search is."""

    text: str
    found: bool


@dataclass(frozen=True, slots=True)
class FoundMessage:
    """The newest message of a conversation that holds every word of a search, on
    whatever branch, and an excerpt of it."""

    id: uuid.UUID
    role: Role
    created_at: datetime
    excerpt: list[Piece]


@dataclass(frozen=True, slots=True)
class Found:
    """A conversation a search found: by its title, whose pieces are none when it doesn't
    hold every word; by a message; or by both."""

    conversation: Conversation
    title_found: list[Piece]
    message: FoundMessage | None


async def find(
    db: AsyncSession, *, user_id: uuid.UUID, asked: str, limit: int, after: Cursor | None = None
) -> tuple[list[Found], Cursor | None]:
    """One page of the account's conversations that hold every word of `asked` in one
    message, or in their title, most recently active first, and the cursor to pass as
    `after` for the next one: `None` when this was the last. A text of no word, as `?!`,
    finds nothing.

    One statement. It walks the account's conversations in the list's order, by the list's
    index, and looks through each one's messages, until the page is full: so a search for
    a word nobody wrote reads the words of every message of the account, 20 ms for 10,000
    and 76 ms for 50,000 (ADR 0097, "Measured"). The query of the words asked for is made
    once a statement, in `asked`, and never again for a message, which is what lets the
    plan that Postgres keeps for the statement be as good as one made for its values."""
    words = _asked_for(asked)
    newest = (
        select(Message.id)
        .where(
            Message.conversation_id == Conversation.id,
            Message.words.bool_op("@@")(words.c.query),
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
        .correlate(Conversation, words)
        .lateral("newest")
    )
    # Of a search of no word the query is null, and so is this: no row comes of it.
    title_holds = _words_of(func.coalesce(Conversation.title, "")).bool_op("@@")(words.c.query)
    found = (
        select(
            Conversation,
            newest.c.id.label("message_id"),
            title_holds.label("title_holds"),
            words.c.words,
        )
        .select_from(Conversation)
        .join(words, true())
        .outerjoin(newest, true())
        .where(Conversation.user_id == user_id, or_(newest.c.id.is_not(None), title_holds))
    )
    if after is not None:
        found = found.where(
            tuple_(Conversation.last_active_at, Conversation.id)
            < tuple_(after.last_active_at, after.id)
        )
    page = (
        found.order_by(Conversation.last_active_at.desc(), Conversation.id.desc())
        .limit(limit + 1)
        .subquery("page")
    )
    # The texts are read for the page's messages alone, and for the one after them, which
    # says that more follow: out here, once the page is cut.
    conversation = aliased(Conversation, page)
    read = await db.execute(
        select(
            conversation,
            page.c.title_holds,
            page.c.words,
            Message.id,
            Message.role,
            Message.created_at,
            func.left(_said(), EXCERPT_FROM, type_=Text()),
        )
        .select_from(page)
        .outerjoin(Message, Message.id == page.c.message_id)
        .order_by(conversation.last_active_at.desc(), conversation.id.desc())
    )
    rows = read.all()
    shown = [
        Found(
            conversation=each,
            title_found=whole(each.title or "", asked_for) if in_title else [],
            message=None
            if message_id is None
            else FoundMessage(message_id, role, created_at, excerpt(said or "", asked_for)),
        )
        for each, in_title, asked_for, message_id, role, created_at, said in rows[:limit]
    ]
    if len(rows) <= limit:
        return shown, None
    last = shown[-1].conversation
    return shown, Cursor(last.last_active_at, last.id)


def _words_of(said: ColumnElement[Any]) -> ColumnElement[Any]:
    """The words of a text, as Postgres makes a message's (`models.WORDS`)."""
    folded = func.translate(said, FOLDED, FOLDED_TO)
    return func.to_tsvector(literal_column("'simple'::regconfig"), folded, type_=TSVECTOR())


def _asked_for(asked: str) -> CTE:
    """The words of `asked`, `words`, and Postgres's query for texts in which each of them
    begins a word, `query`: one row, made once whatever reads it. Both are null for a text
    of no word, and a null query finds nothing.

    Postgres makes the words, so that quotes, `&`, `|`, `!`, `:*`, `<->`, parentheses and
    backslashes in a search only part words, and are never the query's own operators. Each
    word is then written into the query between quotes, a quote and a backslash in it
    doubled: no word holds either, since every sign parts words (`models.FOLDED`), and this
    way none is ever syntax, whatever is folded later."""
    word = func.unnest(
        func.tsvector_to_array(_words_of(bindparam("asked", asked, type_=Text()))), type_=Text()
    ).column_valued("word")
    doubled = func.replace(func.replace(word, "\\", "\\\\"), "'", "''", type_=Text())
    begins_with_it = literal("'", Text()).concat(doubled).concat("':*")
    return (
        select(
            cast(func.string_agg(begins_with_it, " & "), TSQUERY()).label("query"),
            func.array_agg(word, type_=ARRAY(Text())).label("words"),
        )
        .cte("asked")
        .prefix_with("MATERIALIZED")
    )


def _said() -> ColumnElement[Any]:
    """The text of the message in hand, of the statement around it: its texts in their
    order, a blank line between two."""
    texts = (
        func.jsonb_array_elements_text(literal_column(TEXTS))
        .table_valued("text", with_ordinality="place")
        .render_derived(name="part")
    )
    joined = func.string_agg(texts.c.text, aggregate_order_by(literal("\n\n"), texts.c.place))
    return select(joined).scalar_subquery()


# --- What is shown of a text ------------------------------------------------------------
# Pure: no database, and nothing here raises for any text or any words. Postgres said that
# the words are there, and where a word starts is read again here. The two were asked of
# every character there is (ADR 0097, "Measured"): they agree of every ASCII one, and make
# the same lower case of each letter by itself. A mark can stand where Postgres found
# nothing, behind a character that is inside a word to Postgres alone: a combining mark, one
# that isn't drawn, such as the soft hyphen, or a circled letter. And what was found can be
# unmarked: behind a character that is inside a word to Python alone, a number such as `²`
# or a letter newer than the image's; behind a number with an exponent, since `8e1f44` is
# the words `8e1` and `f44` to Postgres; and at a capital sigma that ends a Greek word.


def whole(title: str, words: Iterable[str]) -> list[Piece]:
    """The title in pieces, all of it and as it is: joined, they are the title. None for
    an empty one."""
    marks = _marks(_looked_at(title), _starts_of(words), begin=0, end=len(title))
    return _pieces(title, marks, begin=0, end=len(title))


def excerpt(said: str, words: Iterable[str]) -> list[Piece]:
    """What is shown of a message's text, `said`, in pieces: every run of white space in
    it one space, and at most `EXCERPT_CHARS` characters around the first word that was
    asked for, with `CUT` at an end where the text goes on. It begins at most
    `EXCERPT_BEFORE` characters before that word, after a space where one is near. With no
    such word, as when they stand only after what was read of the message, it is the
    text's beginning, and nothing in it is marked. No pieces for a text of white space.

    Joined, but for the `CUT`s, the pieces are a part of the text with its white space
    made so, in its own letters. A text as long as a search reads is taken to go on."""
    goes_on = len(said) >= EXCERPT_FROM
    text = " ".join(said.split())
    looked_at, starts = _looked_at(text), _starts_of(words)
    begin = 0
    if len(text) > EXCERPT_CHARS and starts is not None:
        first = starts.search(looked_at)
        if first is not None and first.start() > EXCERPT_BEFORE:
            begin = first.start() - EXCERPT_BEFORE
            # From the character before, which may be the space it would begin after.
            begin = max(begin, text.find(" ", begin - 1, first.start()) + 1)
    before = CUT if begin else ""
    room = EXCERPT_CHARS - len(before)
    end, after = len(text), ""
    if text and (goes_on or end - begin > room):
        end, after = min(end, begin + room - len(CUT)), CUT
        if text[end - 1] == " ":
            end -= 1
    marks = _marks(looked_at, starts, begin=begin, end=end)
    return _pieces(text, marks, begin=begin, end=end, before=before, after=after)


def _looked_at(text: str) -> str:
    """`text` as its words are looked for: folded as Postgres is told to fold it, then in
    lower case. As long as `text`, so that a place in the one is that place in the other:
    of all characters `İ` alone is two in lower case, and it is folded first."""
    return text.translate(_LOOKED_AT).lower()


def _starts_of(words: Iterable[str]) -> re.Pattern[str] | None:
    """What finds, in a text as it is looked at, each place where one of the words stands
    at a word's start, at the text's or after a character that is neither a letter nor a
    digit, and the longest of the words there, its first group. Of more words than
    `MARKED_AT_MOST`, the longest that many. `None` for no word."""
    # Longest first, and of equal lengths by their letters: the same ones every time.
    asked = sorted({word for word in words if word}, key=lambda word: (-len(word), word))
    asked = asked[:MARKED_AT_MOST]
    if not asked:
        return None
    return re.compile(rf"(?<![^\W_])(?=({'|'.join(re.escape(word) for word in asked)}))")


def _marks(
    looked_at: str, starts: re.Pattern[str] | None, *, begin: int, end: int
) -> Iterator[tuple[int, int]]:
    """Where the words stand between `begin` and `end`, in their order, one that goes past
    `end` cut there. Two touch or overlap only where a word holds a character that is no
    letter to Python, as an accent written apart from its letter is: another word of the
    search can then start behind it.

    Looked for no further past `end` than a word of a search is long: the rest of a long
    text has been looked through once already, for its first mark."""
    for mark in starts.finditer(looked_at, begin, end + QUERY_MAX) if starts is not None else ():
        if mark.start() >= end:
            return
        yield mark.start(1), min(mark.end(1), end)


def _pieces(
    text: str,
    marks: Iterable[tuple[int, int]],
    *,
    begin: int,
    end: int,
    before: str = "",
    after: str = "",
) -> list[Piece]:
    """`text` from `begin` to `end`, cut at the marks, with `before` and `after` around
    it. No piece is empty, and two side by side differ in whether they were found, so that
    marks that touch or overlap are one."""
    cut: list[tuple[str, bool]] = [(before, False)]
    at = begin
    for start, stop in marks:
        cut += [(text[at:start], False), (text[max(at, start) : stop], True)]
        at = max(at, stop)
    cut += [(text[at:end], False), (after, False)]
    pieces: list[Piece] = []
    for said, found in cut:
        if not said:
            continue
        if pieces and pieces[-1].found == found:
            pieces[-1] = Piece(pieces[-1].text + said, found)
        else:
            pieces.append(Piece(said, found))
    return pieces
