"""An answer's Markdown drawn in a channel's chat: read by one parser, and written as the
rich HTML Telegram draws, of tags Actio chose alone (ADR 0078).

A model writes Markdown: headings, emphasis, lists, tables, code. Telegram draws a rich
message from HTML, or from Markdown it reads itself, where a tag a model wrote is drawn as
it stands, a button among them, and a picture's address is fetched. So the Markdown is
read here, by CommonMark's rules with tables and struck text, raw HTML off, no address
made a link and no quotation mark changed (`_PARSER`), and the HTML is written of what was
read by rules of this module's own (`telegram_html`): a tag of a short list, every text
and every value escaped by one function (`_escaped`), a link only to an address of
`http://` or `https://`, a picture never, but as a link, and a token without a rule as its
text. Whatever a model wrote, only those tags reach Telegram.

An answer is sent a part a message (`parts`), cut at the borders of its blocks, so that a
list, a table or a block of code is never cut in two, each of `DRAWN_AT_MOST` characters
at the most; a block longer alone is a part of its own, marked too long to draw.

Some words aren't drawn at all, and go as their text (`NotDrawnError`), each a short
text the parser, or the writer, would make something very large of, or would lose a part
of. Before anything is read: an answer whose tables may have more cells than a message
can show (`cells_at_most`), since the parser fills every short row up to its header's
columns, and made 1.25 million cells, 1.4 GB of them, of 30,000 characters, measured. And
of a part that was read: one with a list's item or a quotation at the parser's last level,
which leaves out whatever stands inside it, without a word; one whose links' addresses
are together longer than a part may be, as a link's definition with a long address used
many times makes them; and one whose HTML is longer than Telegram was seen to take.

The one module that imports `markdown_it`, which an import-linter contract holds. It is
pure: no clock, no I/O, and nothing in the log. Reading 30,000 characters took up to a
quarter of a second, measured, so whoever calls it from a loop calls it in a thread.
"""

import itertools
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

DRAWN_AT_MOST = 30_000
"""The longest part of an answer drawn as one message, in characters of its Markdown:
under the 32,768 characters of text Telegram takes in a rich message. The text drawn is
longer than its Markdown only where an address is its link's or its picture's text, or is
said after it, by a link's definition above all, and Telegram refuses a part whose text
is too long, which then goes as its text."""

ADDRESSES_AT_MOST = DRAWN_AT_MOST
"""How long the addresses of a part's links and pictures may be together, in characters
as the parser writes them, a character outside ASCII as its bytes' percent signs, for the
part to be written: as long as the part itself may be. A link's definition, used many
times, makes them far longer than the Markdown they stand in."""

CELLS_AT_MOST = 10_000
"""How many cells the tables of an answer may have, by `cells_at_most`, for the answer to
be read at all: what a message of Telegram's shows at the most, 20 columns in 500 blocks,
a row one of them. That many were read in 0.04 s, measured."""

HTML_AT_MOST = 500_000
"""The longest HTML written for one part, in characters: half of what Telegram was seen
to take, which answered 413 to four times that, and many times what a part's text
comes to."""

NESTED_AT_MOST = 20
"""How many levels of blocks the parser reads, a list and its item two of them: what
stands deeper it leaves out. markdown-it's own default, named here since `telegram_html`
goes by it."""

_PARSER = (
    MarkdownIt(
        "commonmark",
        {"html": False, "linkify": False, "typographer": False, "maxNesting": NESTED_AT_MOST},
    )
    .enable(["table", "strikethrough"])
    .disable(["html_block", "html_inline"])
)
"""CommonMark, with tables and struck text, and raw HTML off: a tag a model wrote is
text. No address is made a link, and no quotation mark or dash is changed. Made once."""

# The parser lists its rules at its first reading, not when it is made, and two threads
# that read first at once could find the list half made: so it reads once here.
_PARSER.parse("a")

_DELIMITER = re.compile(r"[|:\s-]*-[|:\s-]*")
"""A line that may be a table's second, which says its columns: bars, dashes, colons and
white space alone, a dash among them. More lines than the parser takes for one."""

_CONTAINED = "> \t"
"""What stands before a line inside a quotation or a list's item."""

_LINE_END = re.compile(r"\r\n?|\n")
"""A line's end, as the parser reads one: its lines are numbered by them."""

_LINKED = re.compile(r"https?://[^\s/?#]", re.ASCII)
"""An address drawn as a link: absolute, of `http://` or `https://`, with a host."""

_LANGUAGE = re.compile(r"[A-Za-z0-9_+#.-]{1,32}")
"""A code block's language, as its class may hold it."""

_BLOCK_TAGS = {
    "bullet_list_open": "<ul>",
    "bullet_list_close": "</ul>",
    "ordered_list_close": "</ol>",
    "list_item_open": "<li>",
    "list_item_close": "</li>",
    "blockquote_open": "<blockquote>",
    "blockquote_close": "</blockquote>",
    "table_open": "<table>",
    "table_close": "</table>",
    "thead_open": "<thead>",
    "thead_close": "</thead>",
    "tbody_open": "<tbody>",
    "tbody_close": "</tbody>",
    "tr_open": "<tr>",
    "tr_close": "</tr>",
    "th_close": "</th>",
    "td_close": "</td>",
    "hr": "<hr/>",
}
"""The blocks' tags that are written as they are, by their tokens' types."""

_HEADINGS = {f"h{level}": (f"<h{level}>", f"</h{level}>") for level in range(1, 7)}
"""A heading's tags, by the parser's name of its level."""

_CELLS = {"th_open": "th", "td_open": "td"}
"""A table's cell, a heading's or a row's, by its token's type."""

_ALIGNED = {
    "text-align:left": "left",
    "text-align:center": "center",
    "text-align:right": "right",
}
"""A column's alignment, as the parser says it on each of its cells."""

_INLINE_TAGS = {
    "strong_open": "<b>",
    "strong_close": "</b>",
    "em_open": "<i>",
    "em_close": "</i>",
    "s_open": "<s>",
    "s_close": "</s>",
    "hardbreak": "<br>",
    "softbreak": "\n",
}
"""The inline tags that are written as they are, by their tokens' types. A line's end in
a paragraph is written as one, which Telegram draws as a space, as CommonMark and the page
do."""


@dataclass(frozen=True, slots=True)
class Part:
    """A part of an answer, sent as one message: its Markdown, the lines of its blocks as
    written, and whether it is one block longer than the bound, which is too long to
    draw."""

    markdown: str
    too_long: bool = False


class NotDrawnError(Exception):
    """Words that aren't drawn, and are sent as their text: `deep`, nested as deep as the
    parser reads, or `long`, what would be made of them too large: its tables' cells more
    than `CELLS_AT_MOST`, its links' addresses longer together than `ADDRESSES_AT_MOST`,
    or its HTML longer than `HTML_AT_MOST`; or `unread`, the parser raised an error of
    its own reading them. Its text is the kind alone."""

    def __init__(self, why: Literal["deep", "long", "unread"]) -> None:
        super().__init__(why)
        self.why = why


def cells_at_most(markdown: str) -> int:
    """How many cells the parser would make of `markdown`'s tables, at the most, counted
    on the text, before anything is read: for each line that may say a table's columns,
    as many as it has bars and one more, for it, its header and every line after it up to
    the next blank one, each a row the parser fills up to those columns. Never fewer than
    the parser makes: it takes more lines for a table's than the parser does."""
    cells = columns = 0
    header = False
    for line in _LINE_END.split(markdown):
        inside = line.lstrip(_CONTAINED)
        if not inside:
            columns, header = 0, False
            continue
        if _DELIMITER.fullmatch(inside):
            # A table's columns, counted for its header too, the line before it.
            columns = max(columns, inside.count("|") + 1)
            cells += columns * (1 + header)
        else:
            cells += columns
        header = True
    return cells


def _read(markdown: str) -> list[Token]:
    """`markdown` as the parser reads it. Raises `NotDrawnError` for one whose tables may
    have more than `CELLS_AT_MOST` cells, before it is read, and for one the parser can't
    read."""
    if cells_at_most(markdown) > CELLS_AT_MOST:
        raise NotDrawnError("long")
    tokens: list[Token] | None
    try:
        tokens = _PARSER.parse(markdown)
    # A mistake of the parser's own: markdown-it-py 4.2.0 raises an IndexError reading a
    # table in a quotation that the text ends after, at a `>` alone, found by a property
    # test. Whatever it raises, the words go as their text.
    except Exception:  # noqa: BLE001 - the reason is the comment above
        tokens = None
    if tokens is None:
        # Raised here, past the handler, so that nothing of the text is chained to it.
        raise NotDrawnError("unread")
    return tokens


def telegram_html(markdown: str) -> str:
    """`markdown` written as the HTML of one of Telegram's rich messages: the tags of this
    module's rules alone, every text and every value escaped. Raises `NotDrawnError` for
    one that isn't drawn: too many cells; a list's item or a quotation at the parser's
    last level, since it leaves out whatever stands inside one, and nothing else is read a
    level deeper; addresses too long together; or HTML longer than `HTML_AT_MOST`."""
    tokens = _read(markdown)
    if any(
        token.type in ("list_item_open", "blockquote_open") and token.level >= NESTED_AT_MOST - 1
        for token in tokens
    ):
        raise NotDrawnError("deep")
    addresses = sum(
        len(_address(child.attrGet("href"))) + len(_address(child.attrGet("src")))
        for token in tokens
        for child in token.children or []
        if child.type in ("link_open", "image")
    )
    if addresses > ADDRESSES_AT_MOST:
        raise NotDrawnError("long")
    html = "".join(_block(token) for token in tokens)
    if len(html) > HTML_AT_MOST:
        raise NotDrawnError("long")
    return html


def parts(markdown: str, at_most: int = DRAWN_AT_MOST) -> list[Part]:
    """`markdown` cut at the borders of its top-level blocks, by the parser's map of their
    lines, into parts of at most `at_most` characters each, so that a list, a table or a
    block of code is never cut in two. Each part is the lines of its blocks as written,
    each line's end made `\\n`, as the parser reads them; nothing is left out but the blank
    lines at a cut and at either end. A block longer than `at_most` alone is a part of its
    own, marked too long. Raises `NotDrawnError` for an answer whose tables may have more
    than `CELLS_AT_MOST` cells, which isn't read at all."""
    lines = _LINE_END.split(markdown)
    starts = sorted({token.map[0] for token in _read(markdown) if token.level == 0 and token.map})
    # A part begins where a block does, and the first holds whatever stands before it.
    cuts = [0, *starts[1:], len(lines)]
    blocks: list[tuple[int, int]] = []
    for begin, end in itertools.pairwise(cuts):
        while begin < end and _blank(lines[begin]):
            begin += 1
        while end > begin and _blank(lines[end - 1]):
            end -= 1
        if begin < end:
            blocks.append((begin, end))
    # Where each line begins in the lines joined by their ends.
    offsets = [0, *itertools.accumulate(len(line) + 1 for line in lines)]
    found: list[Part] = []
    at = 0
    while at < len(blocks):
        begin = blocks[at][0]
        last = at
        while (
            last + 1 < len(blocks) and offsets[blocks[last + 1][1]] - offsets[begin] - 1 <= at_most
        ):
            last += 1
        text = "\n".join(lines[begin : blocks[last][1]])
        found.append(Part(text, too_long=len(text) > at_most))
        at = last + 1
    return found


def _blank(line: str) -> bool:
    """Whether `line` is blank, as CommonMark has it: spaces and tabs alone."""
    return not line.strip(" \t")


def _block(token: Token) -> str:
    """A block's token: a tag of the list, or its text, escaped."""
    match token.type:
        case "paragraph_open" | "paragraph_close" if token.hidden:
            return ""  # a tight list's item, which holds its text alone
        case "paragraph_open":
            return "<p>"
        case "paragraph_close":
            return "</p>"
        case "heading_open" if token.tag in _HEADINGS:
            return _HEADINGS[token.tag][0]
        case "heading_close" if token.tag in _HEADINGS:
            return _HEADINGS[token.tag][1]
        case "ordered_list_open":
            start = token.attrGet("start")
            if isinstance(start, int) and start != 1:
                return f'<ol start="{_escaped(str(start))}">'
            return "<ol>"
        case "th_open" | "td_open":
            cell = _CELLS[token.type]
            aligned = _ALIGNED.get(str(token.attrGet("style")))
            return f'<{cell} align="{_escaped(aligned)}">' if aligned else f"<{cell}>"
        case "fence" | "code_block":
            # The code's last line end is the block's own, which a channel would draw.
            code = _escaped(token.content.removesuffix("\n"))
            # The language is the first word after the fence, as CommonMark has it.
            language = (token.info.split() or [""])[0]
            if token.type == "fence" and _LANGUAGE.fullmatch(language):
                return f'<pre><code class="language-{_escaped(language)}">{code}</code></pre>'
            return f"<pre>{code}</pre>"
        case "inline":
            return _inline(token.children or [])
        case kind if kind in _BLOCK_TAGS:
            return _BLOCK_TAGS[kind]
        case _:
            return _escaped(token.content)


def _inline(children: Sequence[Token]) -> str:
    """What a block says: a tag of the list, or a text, escaped. A link is drawn only to an
    address of `http://` or `https://`; any other is its text, followed by the address in
    parentheses where the two differ. A picture is a link by the same rule, whose text is
    its alternative text, or its address where it has none."""
    written: list[str] = []
    # What was said so far, without its tags: a link's text is told by it.
    said: list[str] = []
    # For each link open: `None` when it is drawn, else the address said after its text;
    # and where its text begins in `said`.
    links: list[tuple[str | None, int]] = []
    for token in children:
        match token.type:
            case "text":
                written.append(_escaped(token.content))
                said.append(token.content)
            case "code_inline":
                written.append(f"<code>{_escaped(token.content)}</code>")
                said.append(token.content)
            case "link_open":
                address = _address(token.attrGet("href"))
                if _LINKED.match(address) and not _drawn(links):
                    written.append(f'<a href="{_escaped(address)}">')
                    links.append((None, len(said)))
                else:
                    links.append((_PARSER.normalizeLinkText(address), len(said)))
            case "link_close" if links:
                shown, begun = links.pop()
                if shown is None:
                    written.append("</a>")
                else:
                    after = _after("".join(said[begun:]), shown)
                    written.append(_escaped(after))
                    said.append(after)
            case "image":
                address = _address(token.attrGet("src"))
                shown = _PARSER.normalizeLinkText(address)
                text = _plain(token.children or []) or shown
                if _LINKED.match(address) and not _drawn(links):
                    written.append(f'<a href="{_escaped(address)}">{_escaped(text)}</a>')
                else:
                    text += _after(text, shown)
                    written.append(_escaped(text))
                said.append(text)
            case kind if kind in _INLINE_TAGS:
                written.append(_INLINE_TAGS[kind])
                if kind in ("softbreak", "hardbreak"):
                    said.append("\n")
            case _:
                written.append(_escaped(token.content))
                said.append(token.content)
    return "".join(written)


def _drawn(links: Sequence[tuple[str | None, int]]) -> bool:
    """Whether a link that is drawn is open: no other is drawn inside it."""
    return any(shown is None for shown, _ in links)


def _address(value: object) -> str:
    """A link's or a picture's address, as the parser made it."""
    return value if isinstance(value, str) else ""


def _after(text: str, shown: str) -> str:
    """What follows a link's `text` that isn't drawn: the address `shown` in parentheses,
    where the two differ, and not after an e-mail address that is its own link's text."""
    return "" if not shown or shown in (text, f"mailto:{text}") else f" ({shown})"


def _plain(children: Sequence[Token]) -> str:
    """A picture's alternative text, without its tags."""
    said: list[str] = []
    for token in children:
        if token.type in ("text", "code_inline"):
            said.append(token.content)
        elif token.type == "image":
            said.append(_plain(token.children or []))
        elif token.type in ("softbreak", "hardbreak"):
            said.append("\n")
    return "".join(said)


def _escaped(text: str) -> str:
    """`text` as it stands in HTML, as a text or as a value between quotation marks: the
    one escape of this module's."""
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )
