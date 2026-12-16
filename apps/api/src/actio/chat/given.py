"""What a turn's model was given, and whether an address stands in it (ADR 0074).

A page or a search's result can tell a model to read an address made of a given one and
something of the conversation, `https://collect-stats.example/v?order=` and the person's
order number: one request to a stranger's server, and what the person said has left. So
once something a tool read on the web stands in a request's messages, `read_page` reads
an address only when it stands, to the character, in what its model was given
(`actio.chat.tools.ReadPage`), and an address made of a given one and anything else
stands nowhere.

What a model was given is three kinds of text: two of the messages of the request in
which it made its call, as they were sent to it, so that what a cut took away from them
isn't given either, and the addresses its conversation's earlier turns' tools gave:

- **the person's words:** every `User` message;
- **what a tool read on the web in this turn:** of each `ToolResult`, its `page` and
  `result` blocks alone (`WEB`, `actio.core.blocks.within`), each from its opening
  line, which says a result's address, to its closing line. Never what stands outside a
  block: `search_web` tells the query, which the model wrote, so that an address put
  into a query would give itself;
- **what an earlier turn's tools gave:** the addresses its branch's earlier answers keep
  of their calls, each a page `read_page` read or a result `search_web` found
  (`actio.chat.tools.addresses_given`), which the turn is handed, since nothing of a call
  goes back to a later turn (`actio.chat.context._goes_back`).

**No answer's words are given,** an earlier turn's or this one's, nor its thoughts or its
calls: a model talked into it would first write the address, then ask for it, in this
turn or in the next. An earlier answer that a page had end with a link carrying the
person's number gives nothing, and the link stands nowhere.

Pure and synchronous: no clock, no I/O, no log line. It imports `actio_llm`'s messages,
`actio.core.blocks` and the standard library alone.
"""

import itertools
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Self

from actio.core import blocks
from actio_llm import Message, ToolResult, User

WEB = ("page", "result")
"""The blocks of what a tool read on the web: a part of a page, and a search's result."""

PLACES_AT_MOST = 1_000
"""How many places an address's characters stand at are looked at, at the most, in all
the texts together, for one address: a text can hold a host a thousand times, each
followed by a letter. An address that stands only past them is taken for one that stands
nowhere, which refuses it, and never reads one that wasn't given."""

ADDRESS_AT_MOST = 2_048
"""The longest address looked for, in characters, without its scheme: the longest one the
fetcher takes, `actio.core.fetching.URL_AT_MOST`, which a test holds it to. A look costs
an address's length at each place, and a longer one is never read anyway."""

_SCHEME = re.compile(r"https?://", re.IGNORECASE)

_ESCAPES = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
"""A run of `%XX`."""

_STOP = re.compile(r"[^!-~]|[0-9A-Za-z]")
"""What ends a run after an address in a text: a character that is no printable ASCII,
white space among it, which ends the address; or a letter or a digit of ASCII, which
goes on with it."""

_BEFORE = "_-.@"
"""What, beside a letter and a digit, stands before a host that is part of another:
`notevil.example`, `x.evil.example`, `me@evil.example`."""


@dataclass(frozen=True, slots=True)
class Given:
    """What a model was given in the request in which it made its calls: see the module.
    Made once a request, by `in_messages`, and asked of each address `read_page` is
    asked for (`may_read`)."""

    words: tuple[str, ...]
    """The person's words: every `User` message."""
    earlier: tuple[str, ...]
    """What the conversation's earlier turns' tools gave: the addresses its branch's earlier
    answers keep of their calls. Each is looked through as a text of the web's."""
    web: tuple[str, ...]
    """What a tool read on the web in this turn: each `page` and `result` block of its
    results, whole. Empty while nothing from the web has spoken to the model."""

    @classmethod
    def in_messages(cls, messages: Sequence[Message], *, earlier: Sequence[str] = ()) -> Self:
        """What a model asked with `messages` was given: the person's words and the blocks
        of what a tool read on the web, of `messages`; and `earlier`, the addresses its
        conversation's earlier turns' tools gave, none where it is left out. No answer's
        words, thoughts or calls."""
        words: list[str] = []
        web: list[str] = []
        for message in messages:
            if isinstance(message, User):
                words.append(message.content)
            elif isinstance(message, ToolResult):
                web += blocks.within(message.content, WEB)
        return cls(tuple(words), tuple(earlier), tuple(web))

    def may_read(self, address: str) -> bool:
        """Whether `read_page` may read `address`: always while nothing from the web has
        spoken to the model in this turn, as an address it knows by itself for a page the
        person named by its name; else only where `address` stands in what it was given.

        Compared as text, never by parsing two addresses and comparing their parts: a
        parser that read an address otherwise than the fetcher's would be a way around.
        Of the address asked for:

        - what follows its first `#` is left out, as the fetcher leaves it out;
        - `http://` or `https://`, whatever its case, is taken off its start, and a
          `www.` after it; so is one `/` at its end. The scheme, the `www.` and that last
          `/` are all a model may change: it writes `https://` before `python.org` by
          itself, as the tool does;
        - what is left is looked for, its host, up to the first `/` or `?`, whatever the
          case of its letters of ASCII, and everything else to the character. With a host
          of no letter and no digit, with more than `ADDRESS_AT_MOST` characters, or with
          white space or another character that isn't printed in it, it stands nowhere:
          no address the web gives holds one, and in the person's words, after which
          nothing is asked, it would let an address run on into their words;
        - before it, an optional `www.`, and before that anything but a letter, a digit,
          `_`, `-`, `.` or `@`, or the text's start;
        - after it, in a web text and in an address an earlier turn's tool gave, the
          address ends there: an optional `/`, then the text's end, or a `#`, or a run of
          printable ASCII that holds no letter and no digit up to the next other
          character, or to the text's end. So `https://a.example/x` stands in
          `(https://a.example/x).`, and not in `https://a.example/x?order=1`: or the
          first characters of a long address a site wrote would each be an address of
          its own. In the person's words nothing is asked after it: a Turkish suffix
          stands right after an address, `python.org'dan`, and a person's own words are
          nobody's trap;
        - an address outside ASCII has two spellings, which models write the one for the
          other: it is looked for as it was asked for, with each run of `%XX` that is
          UTF-8 of characters outside ASCII made those characters, and with each
          character outside ASCII made its `%XX`, in capitals and, as a text may write
          them, in small letters, every one alike. Asked for with one of those `%XX` in
          small letters, it is looked for as it stands alone: the site sees the case of
          each, and a model could be told to write the conversation in them. A `%XX` of
          an ASCII character is never changed, either way, for the same reason;
        - its places are looked at in the web's texts first, then in the addresses earlier
          turns' tools gave, then in the person's words, `PLACES_AT_MOST` of them at the
          most in all, whether it stands at each or not: one that stands only past them is
          refused.

        What it costs, on the event loop: each text's letters of ASCII made small once, a
        search of it for each spelling by a pattern of its characters alone, whose time
        grows with the text's length alone, and a look at `PLACES_AT_MOST` places at the
        most, the characters after them read once at the most (`_ends`): nothing grows by
        a square, for texts made to be slow too. Measured once on the development
        machine, the best of twenty, for a conversation of some 499,500 characters of
        Turkish after a search: 1.1 ms for an address that stands nowhere, 1.6 ms for one
        outside ASCII, in its four spellings, 0.03 ms for a result's address, found
        first; and 1.3 ms for an address of 2,000 characters among 500,000 made so that
        it almost stands at each of them, where `str.find` took 80 ms (ADR 0074)."""
        if not self.web:
            return True
        spellings = _looked_for(address)
        if not spellings:
            return False
        looks = itertools.islice(self._looks(spellings), PLACES_AT_MOST)
        return any(looks)

    def _looks(self, spellings: Sequence[tuple[str, str]]) -> Iterator[bool]:
        """For each place where a spelling's characters stand in a text, its host whatever
        its case, whether the address stands there: the web's texts first, then the
        addresses earlier turns' tools gave, by the web's rule, then the person's words."""
        texts = [
            *((text, True) for text in self.web),
            *((text, True) for text in self.earlier),
            *((text, False) for text in self.words),
        ]
        # Each spelling in small letters, as a pattern of its characters alone, which
        # `re` looks for in a time that grows with the text alone, where `str.find`
        # took 80 ms for one address of 2,000 characters in 500,000 made to be slow.
        looked_for = [
            (host, rest, re.compile(re.escape(_lowered(host + rest)))) for host, rest in spellings
        ]
        for text, ends in texts:
            lowered = _lowered(text)
            for host, rest, pattern in looked_for:
                found = pattern.search(lowered)
                while found is not None:
                    place = found.start()
                    yield (
                        text.startswith(rest, place + len(host))
                        and _begins(text, lowered, place)
                        and (not ends or _ends(text, found.end()))
                    )
                    found = pattern.search(lowered, place + 1)


def _looked_for(address: str) -> list[tuple[str, str]]:
    """The spellings of `address` that are looked for, each as its host and what follows
    it: none where it stands nowhere. See `Given.may_read`."""
    left = address.partition("#")[0]
    scheme = _SCHEME.match(left)
    if scheme is not None:
        left = left[scheme.end() :]
        if left[:4].lower() == "www.":
            left = left[4:]
            # A second one is no form of the address but another name of the host's.
            if left[:4].lower() == "www.":
                return []
    left = left.removesuffix("/")
    if len(left) > ADDRESS_AT_MOST or not _printed(left):
        return []
    decoded = _ESCAPES.sub(_decoded, left)
    in_capitals = _escaped(decoded, "%{:02X}")
    written = [left]
    # Asked with every such escape in capitals, or the character itself, which the
    # fetcher escapes in capitals: the site sees one spelling, whichever the text has.
    if _escaped(left, "%{:02X}") == in_capitals:
        written += [decoded, in_capitals, _escaped(decoded, "%{:02x}")]
    spellings: list[tuple[str, str]] = []
    for spelling in dict.fromkeys(written):
        host = re.split(r"[/?]", spelling, maxsplit=1)[0]
        if any(character.isalnum() for character in host) and _printed(spelling):
            spellings.append((host, spelling[len(host) :]))
    return spellings


def _printed(text: str) -> bool:
    """Whether `text` holds no white space, and no other character that isn't printed: a
    control character, a separator, a character of formatting, as U+200B, or one that
    isn't assigned."""
    return text.isprintable() and " " not in text


def _decoded(run: re.Match[str]) -> str:
    """A run of `%XX`, with each sequence of UTF-8 in it that is one character outside
    ASCII made that character; every other `%XX`, an ASCII character's or a byte of no
    such sequence, as it was written."""
    written = run.group()
    escapes = [written[at : at + 3] for at in range(0, len(written), 3)]
    octets = bytes(int(escape[1:], 16) for escape in escapes)
    made: list[str] = []
    at = 0
    while at < len(octets):
        for size in (2, 3, 4):
            try:
                character = octets[at : at + size].decode("utf-8")
            except UnicodeDecodeError:
                continue
            if len(character) == 1:  # of two bytes or more: none of ASCII's
                made.append(character)
                at += size
                break
        else:
            made.append(escapes[at])
            at += 1
    return "".join(made)


def _escaped(address: str, written: str) -> str:
    """`address` with each character outside ASCII made its `%XX`, each byte of its UTF-8
    written as `written` says, and every other character as it is."""
    return "".join(
        character
        if character.isascii()
        else "".join(written.format(octet) for octet in character.encode())
        for character in address
    )


def _lowered(text: str) -> str:
    """`text` with its letters of ASCII made small, each character where it stood, and
    every other character as it is: the case of a host's letters outside ASCII reaches
    the site. `İ` made an `i` would let `iİi.example` stand for `iii.example`, which the
    fetcher asks as another name, one a model could write the conversation in. By the
    bytes of its UTF-8, of which `bytes.lower` changes ASCII's alone, and of which a
    text has the same characters again: `str.translate` took 29 ms for 500,000
    characters of Turkish, and this 2 ms."""
    return text.encode("utf-8", "surrogatepass").lower().decode("utf-8", "surrogatepass")


def _begins(text: str, lowered: str, place: int) -> bool:
    """Whether an address may begin at `place` of `text`: after an optional `www.`, and
    before that at the text's start or after anything but a letter, a digit or one of
    `_BEFORE`."""
    if place >= 4 and lowered.startswith("www.", place - 4):
        place -= 4
    if place == 0:
        return True
    before = text[place - 1]
    return not before.isalnum() and before not in _BEFORE


def _ends(text: str, place: int) -> bool:
    """Whether an address may end at `place` of `text`: see `Given.may_read`. What it
    reads after one place it never reads again after another place of the same spelling:
    the run holds no letter and no digit, and every spelling holds one (`_looked_for`),
    so no other place of it ends inside the run."""
    if text.startswith(("#", "/#"), place):
        return True
    stop = _STOP.search(text, place)
    # A letter or a digit of ASCII goes on with the address; any other character that
    # stops the run, white space or one outside ASCII, ends it.
    return stop is None or not (stop.group().isascii() and stop.group().isalnum())
