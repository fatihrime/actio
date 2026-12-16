"""The blocks Actio writes around what it didn't write (ADR 0073).

A model is shown text that neither the person nor Actio wrote: a document's passages and
the outline of its headings, a part of a web page's text and a search's results. Each
stands in a block, an opening line that says where it is from, the text, and a closing
tag, so that the model can tell whose words it reads:

    <page address="https://example.com/a" title="An example">
    The page's text.
    </page>

No text can close a block, nor open one: inside a block, a `<` that would begin one of
the blocks' tags is a `(` (`enclosable`), and in an opening line a value can't end the
member it stands in, nor begin a tag (`quotable`). Every block is written by `block`.
And the first characters of something a tool told, as a cut leaves them, are made to
close every block again (`closed`). What stands in a text's blocks, and not among the
lines around them, is found by `within` (ADR 0074).

Pure and synchronous: no clock, no I/O, no log line, and nothing beyond the standard
library.
"""

import re
from collections.abc import Collection, Mapping

BLOCKS = ("passage", "outline", "page", "result")
"""The blocks' names: a passage of a document, a document's outline, a part of a web
page's text, and one result of a search."""

_NAMES = "|".join(BLOCKS)

_TAG = re.compile(rf"<\s*+/?\s*+(?:{_NAMES})", re.IGNORECASE)
"""A `<` that may begin a block's tag: optional white space, an optional `/`, optional
white space again, and a block's name, whatever its case. It begins one where the name
is followed by anything but a letter, or by the text's end (`_harmless`). The white space
is taken whole, never given back (`*+`): a `<` before a long run of it is looked at once,
where a pattern that gives it back a character at a time takes time by its square."""

_QUOTED = str.maketrans({'"': "'", "<": "(", "\n": " ", "\r": " "})

_OPENING = re.compile(rf'<({_NAMES})(?: [a-z]+="[^"]*")*>')
"""A block's opening line, whole, as `block` writes it: its name, each member with its
value between quotation marks, which hold no `"` (`quotable`), and its `>`."""

_BEGUN = re.compile(rf"<(?:{_NAMES}) ")
"""How an opening line with members begins: `<`, a block's name and a space."""


def enclosable(text: str) -> str:
    """`text` as it can stand inside a block: it closes none, and opens none. Every `<`
    that is followed by optional white space, an optional `/`, optional white space
    again and one of `BLOCKS`' names, whatever its case, itself followed by anything but
    a letter or by the text's end, is a `(`: so `</passage>`, `</ PAGE >`, `<result
    number="9"`, `< /outline` and `<page>` become `(/passage>`, `(/ PAGE >`, `(result
    number="9"`, `( /outline` and `(page>`, and `<pages>`, `<div>`, `a < b` and
    `<resultset>` stay. A `(`, as in an opening line (`quotable`).

    Nothing else changes, and the length stays the same: a page's `from` and the
    numbers of a part's last line count the page's own characters. "Whatever its case"
    is Python's, `re.IGNORECASE`, which also takes a Turkish `İ` or `ı` for an `i`, the
    long s, U+017F, for an `s`, and the Kelvin sign for a `k`: `</OUTLİNE>` is changed
    too. Look-alike characters, as the full-width less-than sign, U+FF1C, and the single
    angle quotation mark, U+2039, and HTML's entities, as `&lt;`, are left as they are,
    by decision (ADR 0073): they are no `<` of a tag of ours."""
    return _TAG.sub(_harmless, text)


def _harmless(tag: re.Match[str]) -> str:
    """A `<` that `_TAG` found made a `(`, where the name after it is followed by
    anything but a letter, or by the text's end; as it is where a letter follows, as in
    `<pages>`."""
    follows = tag.string[tag.end() : tag.end() + 1]
    return tag.group() if follows.isalpha() else f"({tag.group()[1:]}"


def quotable(value: str) -> str:
    """`value` as it stands between quotation marks in a block's opening line: `"` a `'`,
    so that it can't end the member it stands in, and `<` a `(`, so that it can't begin a
    tag. A `>` stays: the ` > ` between a heading's levels is one, and the model was
    measured reading it so (ADR 0058). And a line break is a space, so that an opening
    line is one line whatever it is given, which `closed` reads it by: no value has one
    today, a document's name and its headings being one line already
    (`documents.cleaned`, `reading.cut`), and a page's title, a search's titles, whose
    white space is run together, and the addresses."""
    return value.translate(_QUOTED)


def block(name: str, members: Mapping[str, str | int | None], inside: str) -> str:
    """One block, the only place a block is written: the opening line, `<name` and then
    ` key="value"` for each member in the order given, each value `quotable`, a member
    whose value is `None` left out, and `>`; a line break; `inside`, `enclosable`; a line
    break and `</name>`. With `inside` empty, the opening line, a line break and the
    closing tag. `name` is one of `BLOCKS` and a member's key lower-case letters alone,
    which its callers write themselves: `closed` knows an opening line by both."""
    opening = "".join(
        f' {key}="{quotable(str(value))}"' for key, value in members.items() if value is not None
    )
    if not inside:
        return f"<{name}{opening}>\n</{name}>"
    return f"<{name}{opening}>\n{enclosable(inside)}\n</{name}>"


def closed(text: str) -> str:
    """`text`, the first characters of something a tool told, as a cut leaves them, with
    every block closed.

    - **It ends inside an opening line of a block,** a last line that begins with `<`, a
      block's name and a space, and isn't whole, its `>` after the closing quotation mark
      of every value: that line is taken off, with the white space before it. A `>` inside
      a value, as in a title "Docs > API", doesn't end it.
    - **The last opening line has no closing line of its name after it:** a line break and
      that closing tag are added.
    - **A text without a block, and one whose blocks are closed,** come back as they are.

    It relies on `enclosable` and `quotable`: inside a block, no `<` begins a tag of
    `BLOCKS`, so no line there is an opening or a closing line; and an opening line holds
    no `<` after its first, and no `"` inside a value. A cut that leaves the first
    characters of a closing tag, `</pa`, leaves them as a line before the one added, and
    one that leaves `<`, a name's first letters or the name alone, without its space, as
    the last line, leaves them as they are: neither begins a tag."""
    *before, last = text.split("\n")
    if _BEGUN.match(last) and not _OPENING.fullmatch(last):
        text = text[: len(text) - len(last)].rstrip()
        *before, last = text.split("\n")
    lines = [*before, last]
    for place in range(len(lines) - 1, -1, -1):
        opening = _OPENING.fullmatch(lines[place])
        if opening is not None:
            closing = f"</{opening.group(1)}>"
            return text if closing in lines[place + 1 :] else f"{text}\n{closing}"
    return text


def within(text: str, names: Collection[str] = BLOCKS) -> list[str]:
    """The blocks of `names` that stand in `text`, in their order, each whole: from its
    opening line, as `block` writes one, to its closing line, both included, with the
    line breaks between. What stands outside a block, the lines of Actio's own around
    it and a search's query, is in none of them.

    A block is an opening line of one of `names` and the first line after it that is
    its closing tag alone. It relies on `enclosable` and `quotable`, as `closed` does:
    inside a block no line is an opening line or a closing line of a block, whatever the
    text holds, so that a page can neither end its block early nor begin another. An
    opening line with no closing line after it begins no block: none is left so, since
    every cut of what a tool told closes its blocks (`closed`). One pass over the
    lines."""
    found: list[str] = []
    lines = text.split("\n")
    opened: tuple[int, str] | None = None
    for place, line in enumerate(lines):
        if opened is None:
            opening = _OPENING.fullmatch(line)
            if opening is not None and opening.group(1) in names:
                opened = (place, f"</{opening.group(1)}>")
        elif line == opened[1]:
            found.append("\n".join(lines[opened[0] : place + 1]))
            opened = None
    return found
