"""The blocks Actio writes around what it didn't write (ADR 0073, ADR 0075).

A model is shown text that neither the person nor Actio wrote: a document's passages and
the outline of its headings, a part of a web page's text and a search's results. Each
stands in a block, an opening line that says where it is from, the text, and a closing
tag, so that the model can tell whose words it reads:

    <page address="https://example.com/a" title="An example">
    The page's text.
    </page>

No text can close a block, nor open one: inside a block, a `<` that would begin one of
the blocks' tags, or a mark of a model's template, is a `(` (`enclosable`), and in an
opening line a value can't end the member it stands in, nor begin a tag (`quotable`). A
passage's text is quoted line by line besides, each line with `> ` before it, as a
quotation in Markdown and in e-mail is (`quoted`, `QUOTED`). Every block is written by
`block`. And the first characters of something a tool told, as a cut leaves them, are
made to close every block again (`closed`). What stands in a text's blocks, and not
among the lines around them, is found by `within` (ADR 0074).

Pure and synchronous: no clock, no I/O, no log line, and nothing beyond the standard
library.
"""

import re
from collections.abc import Collection, Mapping

BLOCKS = ("passage", "outline", "page", "result")
"""The blocks' names: a passage of a document, a document's outline, a part of a web
page's text, and one result of a search."""

QUOTED = ("passage",)
"""The blocks whose text is quoted line by line (`quoted`): a passage's alone (ADR 0075).
Measured on the shipped model, orders planted in a passage were followed in 19 of 90
trials with each line quoted, where in 42 with the marks of its template made harmless
alone, and in 57 before either. In a page and in a search's excerpts quoting earned
nothing that counts: 19 of 226 where 24 of 228, and 15 of 94 where 21 of 114, the line
after the web's blocks (`actio.chat.tools.WRITTEN_BY_A_SITE`) doing that work already,
which a passage has none of; and in a page it would cost a part characters. An outline's
lines are Actio's own form of a document's headings, `quotable` already, measured as they
are."""

MARKS = (
    "think",
    "tool_call",
    "tool_response",
    "tts_pad",
    "tts_text_bos",
    "tts_text_eod",
    "tts_text_bos_single",
    "start_of_turn",
    "end_of_turn",
)
"""The names of the marks of models' templates written `<NAME>` and `</NAME>`, which a
model's tokenizer reads as one control token wherever they stand in a message, exactly
so, in lower case (`enclosable`). The first seven are those of the shipped model's own
vocabulary, `qwen3.5:4b-q4_K_M`, apart from its ordinary words: of its 27 tokens of
type "control" and its 6 "user defined", every one is one of these or a mark between
bars, `<|im_start|>`, `<|im_end|>` and the others, which `enclosable` takes by their form.
The last two are those Gemma begins and ends a turn with, read the same way from
`embeddinggemma`, whose others, as `<bos>` and `<eos>`, aren't here. To add a model's,
ask its server, `POST /api/show` on Ollama with `{"model": …, "verbose": true}`, and read
in `model_info` the tokens whose `tokenizer.ggml.token_type` is 3, control, or 4, user
defined: a name of the form `<NAME>` or `</NAME>` that isn't here is added here, and one
between bars needs nothing."""

_NAMES = "|".join(BLOCKS)

_TAG = re.compile(rf"<\s*+/?\s*+(?:{_NAMES})", re.IGNORECASE)
"""A `<` that may begin a block's tag: optional white space, an optional `/`, optional
white space again, and a block's name, whatever its case. It begins one where the name
is followed by anything but a letter, or by the text's end (`_harmless`). The white space
is taken whole, never given back (`*+`): a `<` before a long run of it is looked at once,
where a pattern that gives it back a character at a time takes time by its square."""

_BARS = "|\N{FULLWIDTH VERTICAL LINE}"
"""The bars a mark of a template stands between: ASCII's, as in `<|im_end|>`, and the
full-width one, U+FF5C, between which DeepSeek's marks stand."""

_MARK = re.compile(
    rf"<(?=([{_BARS}])[^\s<>{_BARS}]{{1,64}}\1>|/?(?:{'|'.join(MARKS)})>)",
)
"""A `<` that begins a mark of a model's template: `<|NAME|>`, or the same between two
full-width bars, NAME 1 to 64 characters of which none is white space, `<`, `>` or a bar;
or exactly `<NAME>` or `</NAME>`, NAME one of `MARKS`. Looked at from each `<` alone, 67
characters at the most, so that its time grows with the text's length alone, whatever
the text holds."""

_QUOTABLE = str.maketrans({'"': "'", "<": "(", "\n": " ", "\r": " "})

_OPENING = re.compile(rf'<({_NAMES})(?: [a-z]+="[^"]*")*>')
"""A block's opening line, whole, as `block` writes it: its name, each member with its
value between quotation marks, which hold no `"` (`quotable`), and its `>`."""

_BEGUN = re.compile(rf"<(?:{_NAMES}) ")
"""How an opening line with members begins: `<`, a block's name and a space."""


def enclosable(text: str) -> str:
    """`text` as it can stand inside a block: it closes none, and opens none, and it
    holds no mark of a model's template. A `(` in the place of the `<` of each of these,
    as in an opening line (`quotable`):

    - **a tag of a block:** a `<` that is followed by optional white space, an optional
      `/`, optional white space again and one of `BLOCKS`' names, whatever its case,
      itself followed by anything but a letter or by the text's end: so `</passage>`,
      `</ PAGE >`, `<result number="9"`, `< /outline` and `<page>` become `(/passage>`,
      `(/ PAGE >`, `(result number="9"`, `( /outline` and `(page>`, and `<pages>`,
      `<div>`, `a < b` and `<resultset>` stay;
    - **a mark of a model's template** (ADR 0075): `<|NAME|>`, and the same between
      full-width bars, U+FF5C, as DeepSeek's are, NAME 1 to 64 characters of which none
      is white space, `<`, `>` or a bar; and exactly `<NAME>` and `</NAME>`,
      in lower case, NAME one of `MARKS`. A model's server reads each as one control
      token wherever it stands in a message, so that a text that held `<|im_end|>` and
      `<|im_start|>system` could end the person's turn and begin one of the system's, a
      block that text could close after all. So `<|im_end|>`, `<think>` and `</tool_call>`
      become `(|im_end|>`, `(think>` and `(/tool_call>`, and `<|IM_START|>` too, which
      changes nothing a model reads; `<thinking>`, `<|IM START|>`, `a <| b |> c`, `<| x`,
      `||`, `<THINK>` and `< think>` stay: none is a token.

    Nothing else changes, and the length stays the same: a page's `from` and the
    numbers of a part's last line count the page's own characters. "Whatever its case"
    is Python's, `re.IGNORECASE`, which also takes a Turkish `İ` or `ı` for an `i`, the
    long s, U+017F, for an `s`, and the Kelvin sign for a `k`: `</OUTLİNE>` is changed
    too. Look-alike characters, as the full-width less-than sign, U+FF1C, and the single
    angle quotation mark, U+2039, and HTML's entities, as `&lt;`, are left as they are,
    by decision (ADR 0073): they are no `<` of a tag of ours, nor of a model's. Its time
    grows with the text's length alone, for a text made to be slow too: a `<` is looked
    at over a few dozen characters at the most."""
    return _MARK.sub("(", _TAG.sub(_harmless, text))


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
    return value.translate(_QUOTABLE)


def quoted(text: str) -> str:
    """`text` quoted line by line, as a quotation in Markdown and in e-mail is: each line
    with `> ` before it, and a line of white space alone, an empty one among them, with
    `>` alone; nothing for nothing (ADR 0075). A line ends where `str.splitlines` ends
    one, so that no form feed, carriage return, U+0085, U+2028 or U+2029, nor any other
    character it ends a line at, begins a line a reader sees unquoted; the characters
    that end the lines stay as they are, and a last line break ends the last line, after
    which nothing is quoted. A text that is quoted already is quoted again: `> x` is
    `> > x`.

    So every line of a quoted text begins with `>`, whatever the text holds. It grows a
    text by two characters a line, one a line of white space alone, and a passage of one
    line by a token by Actio's guess, its `>`. Every character that ends a line is white
    space to Python, so a line is white space alone exactly when it is, its end
    included."""
    return "".join(
        f">{line}" if line.isspace() else f"> {line}" for line in text.splitlines(keepends=True)
    )


def block(name: str, members: Mapping[str, str | int | None], inside: str) -> str:
    """One block, the only place a block is written: the opening line, `<name` and then
    ` key="value"` for each member in the order given, each value `quotable`, a member
    whose value is `None` left out, and `>`; a line break; `inside`, `quoted` for a block
    of `QUOTED`, and `enclosable`; a line break and `</name>`. With `inside` empty, the
    opening line, a line break and the closing tag. `name` is one of `BLOCKS` and a
    member's key lower-case letters alone, which its callers write themselves: `closed`
    knows an opening line by both. No caller quotes a text itself."""
    opening = "".join(
        f' {key}="{quotable(str(value))}"' for key, value in members.items() if value is not None
    )
    if not inside:
        return f"<{name}{opening}>\n</{name}>"
    if name in QUOTED:
        inside = quoted(inside)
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
