"""An answer's Markdown drawn (`actio.channels.drawing`, ADR 0078): read by one parser, and
written as the rich HTML Telegram draws, of the writer's own tags alone, and cut at the
borders of its blocks into the parts a message takes.

Each construct by its exact HTML; what a model could write to have a tag of its own drawn,
a button, a picture fetched, an address that isn't the web's, an attribute closed, by the
cases that try it; and, with Hypothesis, over any text and over texts made of Markdown's
and HTML's marks, that the HTML holds only the writer's tags, each closed in its order,
and that the parts are whole blocks, which lose nothing but blank lines."""

import re
from html.parser import HTMLParser
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from markdown_it.token import Token

from actio.channels import drawing
from actio.channels.drawing import (
    ADDRESSES_AT_MOST,
    CELLS_AT_MOST,
    DRAWN_AT_MOST,
    HTML_AT_MOST,
    NESTED_AT_MOST,
    NotDrawnError,
    Part,
    cells_at_most,
    parts,
    telegram_html,
)

TAGS = {
    "p",
    *(f"h{level}" for level in range(1, 7)),
    "hr",
    "pre",
    "code",
    "ul",
    "ol",
    "li",
    "blockquote",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "b",
    "i",
    "s",
    "a",
    "br",
}
"""Every tag the writer may write, and no other."""

ATTRIBUTES = {"href", "class", "start", "align"}
"""Every attribute it may write."""

MARKS = st.sampled_from(
    [
        *("*", "**", "_", "__", "~~", "~", "`", "```", "~~~", "\\"),
        *("#", "## ", "> ", ">", "- ", "-", "+ ", "1. ", "3) ", "---", "===", "***"),
        *("|", "| a |", "|-|", ":-:", "-:"),
        *("[", "]", "(", ")", "![", "](", "]: ", "<", ">", "&", "&amp;", "&#60;", "&lt;"),
        *('"', "'", " ", "  ", "    ", "\t", "\n", "\n\n", "\r", "\r\n", "\x00"),
        *("http://", "https://example.com/x", "javascript:", "tg://user?id=1", "mailto:", "/"),
        *("<b>", "</b>", '<tg-button url="https://example.com">', "</tg-button>"),
        *("<img src=https://example.com/p.jpg>", "<!--", "-->", "<script>", "<u>", "<p>"),
        *("%3Cu%3E", "%3Ctg-button%20url=%22https://example.com%22%3E", "%26", "%22"),
        *("a", "word", "py", "language-x", "{", "}", "😀"),
    ]
)
"""The pieces Markdown and HTML are made of, and a few words."""

MARKDOWN_ISH = st.lists(MARKS | st.text(max_size=3), max_size=60).map("".join)
"""A text of those pieces, and of any characters among them."""

TEXTS = st.text() | MARKDOWN_ISH


# --- What each construct is drawn as ----------------------------------------------------


@pytest.mark.parametrize(
    ("markdown", "html"),
    [
        pytest.param("# One", "<h1>One</h1>", id="a heading"),
        pytest.param("###### Six", "<h6>Six</h6>", id="the sixth level"),
        pytest.param("Two\n---", "<h2>Two</h2>", id="a heading underlined"),
        pytest.param(
            "**bold** *italic* _italic_ ~~struck~~ `code`",
            "<p><b>bold</b> <i>italic</i> <i>italic</i> <s>struck</s> <code>code</code></p>",
            id="inline formatting",
        ),
        pytest.param("***bold italic***", "<p><i><b>bold italic</b></i></p>", id="nested"),
        pytest.param(
            "line one\nline two", "<p>line one\nline two</p>", id="a line's end, drawn a space"
        ),
        pytest.param("one  \ntwo", "<p>one<br>two</p>", id="a hard break"),
        pytest.param("one\\\ntwo", "<p>one<br>two</p>", id="a hard break by a backslash"),
        pytest.param("One.\n\nTwo.", "<p>One.</p><p>Two.</p>", id="two paragraphs"),
        pytest.param("A\n\n---\n\n***", "<p>A</p><hr/><hr/>", id="dividers"),
        pytest.param(
            "[a bike](https://example.com/a?b=1&c=2)",
            '<p><a href="https://example.com/a?b=1&amp;c=2">a bike</a></p>',
            id="a link",
        ),
        pytest.param(
            "<https://example.com/x>",
            '<p><a href="https://example.com/x">https://example.com/x</a></p>',
            id="an address between angle brackets",
        ),
        pytest.param(
            "[bike][v]\n\n[v]: http://example.com",
            '<p><a href="http://example.com">bike</a></p>',
            id="a link by reference, of http",
        ),
        pytest.param(
            "See https://example.com",
            "<p>See https://example.com</p>",
            id="an address in a text, left to Telegram",
        ),
        pytest.param(
            '"Quotes" -- and dots...',
            "<p>&quot;Quotes&quot; -- and dots...</p>",
            id="no typographer",
        ),
        pytest.param("a &amp; b &lt; c &copy;", "<p>a &amp; b &lt; c ©</p>", id="entities"),
        pytest.param(
            "```python\nprint(1)\n    indented\n\nafter\n```",
            '<pre><code class="language-python">print(1)\n    indented\n\nafter</code></pre>',
            id="a code block with its language",
        ),
        pytest.param(
            "~~~c++\nint a;\n~~~",
            '<pre><code class="language-c++">int a;</code></pre>',
            id="a language of marks",
        ),
        pytest.param("```\nno language\n  kept\n```", "<pre>no language\n  kept</pre>", id="none"),
        pytest.param("    indented = 1", "<pre>indented = 1</pre>", id="an indented code block"),
        pytest.param("- a\n- b", "<ul><li>a</li><li>b</li></ul>", id="a list"),
        pytest.param("1. x\n2. y", "<ol><li>x</li><li>y</li></ol>", id="a numbered list"),
        pytest.param(
            "3. x\n4. y", '<ol start="3"><li>x</li><li>y</li></ol>', id="numbered from three"
        ),
        pytest.param(
            "- a\n  - b\n    1. c",
            "<ul><li>a<ul><li>b<ol><li>c</li></ol></li></ul></li></ul>",
            id="nested lists",
        ),
        pytest.param(
            "- one\n\n  two\n\n  ```\n  code\n  ```\n- three",
            "<ul><li><p>one</p><p>two</p><pre>code</pre></li><li><p>three</p></li></ul>",
            id="an item of two paragraphs and a code block",
        ),
        pytest.param(
            "> Quoted\n> - a\n> - b",
            "<blockquote><p>Quoted</p><ul><li>a</li><li>b</li></ul></blockquote>",
            id="a quotation with a list",
        ),
        pytest.param(
            "> a\n>> b",
            "<blockquote><p>a</p><blockquote><p>b</p></blockquote></blockquote>",
            id="a quotation in a quotation",
        ),
        pytest.param(
            "| A | B | C |\n|:-|:-:|-:|\n| `x` | **y** | z |",
            '<table><thead><tr><th align="left">A</th><th align="center">B</th>'
            '<th align="right">C</th></tr></thead><tbody><tr><td align="left"><code>x</code>'
            '</td><td align="center"><b>y</b></td><td align="right">z</td></tr></tbody></table>',
            id="a table with alignments and inline code",
        ),
        pytest.param(
            "| A |\n|---|\n| 1 |",
            "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>",
            id="a table without alignments",
        ),
        pytest.param(
            "- [ ] a task\n- [x] done",
            "<ul><li>[ ] a task</li><li>[x] done</li></ul>",
            id="a task list's boxes, as text",
        ),
        pytest.param("$$x^2$$", "<p>$$x^2$$</p>", id="math, as written"),
        pytest.param("", "", id="nothing"),
    ],
)
def test_each_construct_is_drawn_as_its_tags(markdown: str, html: str) -> None:
    assert telegram_html(markdown) == html


# --- Nothing a model writes becomes markup ----------------------------------------------


@pytest.mark.parametrize(
    ("markdown", "html"),
    [
        pytest.param(
            '<tg-button type="url" url="https://example.com">press</tg-button>',
            "<p>&lt;tg-button type=&quot;url&quot; url=&quot;https://example.com&quot;&gt;"
            "press&lt;/tg-button&gt;</p>",
            id="Telegram's button",
        ),
        pytest.param("<u>under</u>", "<p>&lt;u&gt;under&lt;/u&gt;</p>", id="a tag Telegram takes"),
        pytest.param(
            "a <b>bold</b> word", "<p>a &lt;b&gt;bold&lt;/b&gt; word</p>", id="inline HTML"
        ),
        pytest.param(
            "<div>\n<b>x</b>\n</div>",
            "<p>&lt;div&gt;\n&lt;b&gt;x&lt;/b&gt;\n&lt;/div&gt;</p>",
            id="an HTML block",
        ),
        pytest.param(
            '<img src="https://example.com/p.jpg">',
            "<p>&lt;img src=&quot;https://example.com/p.jpg&quot;&gt;</p>",
            id="an img tag",
        ),
        pytest.param(
            "<script>alert(1)</script>",
            "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>",
            id="a script",
        ),
        pytest.param("<!-- hidden -->", "<p>&lt;!-- hidden --&gt;</p>", id="a comment"),
        pytest.param('`<b>` & "', "<p><code>&lt;b&gt;</code> &amp; &quot;</p>", id="code"),
        pytest.param(
            "```\n</pre><b>out</b>\n```", "<pre>&lt;/pre&gt;&lt;b&gt;out&lt;/b&gt;</pre>", id="pre"
        ),
        pytest.param(
            "![](https://example.com/p.jpg)",
            '<p><a href="https://example.com/p.jpg">https://example.com/p.jpg</a></p>',
            id="a picture without its text, a link to it",
        ),
        pytest.param(
            "![a *red* bike](https://example.com/p.jpg)",
            '<p><a href="https://example.com/p.jpg">a red bike</a></p>',
            id="a picture, a link by its text",
        ),
        pytest.param("![a bike](/p.jpg)", "<p>a bike (/p.jpg)</p>", id="a picture's own address"),
        pytest.param(
            "[![logo](https://example.com/l.png)](https://example.com)",
            '<p><a href="https://example.com">logo (https://example.com/l.png)</a></p>',
            id="a picture in a link",
        ),
        pytest.param("[me](tg://user?id=1)", "<p>me (tg://user?id=1)</p>", id="Telegram's"),
        pytest.param(
            "[run](javascript:alert(1))", "<p>[run](javascript:alert(1))</p>", id="a script's"
        ),
        pytest.param(
            "[write](mailto:a@example.com)", "<p>write (mailto:a@example.com)</p>", id="mail"
        ),
        pytest.param("<a@example.com>", "<p>a@example.com</p>", id="an address, said once"),
        pytest.param(
            "[a@example.com](mailto:a@example.com)", "<p>a@example.com</p>", id="its link"
        ),
        pytest.param("<mailto:a@example.com>", "<p>mailto:a@example.com</p>", id="the same"),
        pytest.param("[home](/new)", "<p>home (/new)</p>", id="a relative one"),
        pytest.param(
            "[x](/a%3Cu%3Eb%3C/u%3E?c=1&d=2)",
            "<p>x (/a&lt;u&gt;b&lt;/u&gt;?c=1&amp;d=2)</p>",
            id="a tag written in percent signs, which the address said after a text shows",
        ),
        pytest.param(
            "[x](tg://a%3Ctg-button%20url=%22https://example.com%22%3Epress%3C/tg-button%3E)",
            "<p>x (tg://a&lt;tg-button url=&quot;https://example.com&quot;&gt;press"
            "&lt;/tg-button&gt;)</p>",
            id="Telegram's button in percent signs",
        ),
        pytest.param(
            "![a <u>b</u>](/p%3Cu%3E.jpg?c&d)",
            "<p>a &lt;u&gt;b&lt;/u&gt; (/p&lt;u&gt;.jpg?c&amp;d)</p>",
            id="a picture that is no link, its text and its address",
        ),
        pytest.param("![](/p%3Cu%3E.jpg)", "<p>/p&lt;u&gt;.jpg</p>", id="its address alone"),
        pytest.param(
            "[files](ftp://example.com/x)", "<p>files (ftp://example.com/x)</p>", id="ftp"
        ),
        pytest.param("[x](https://)", "<p>x (https://)</p>", id="no host"),
        pytest.param(
            '[x](https://example.com/a"b>c "a \\"title\\" >")',
            '<p><a href="https://example.com/a%22b%3Ec">x</a></p>',
            id="marks in an address and a title",
        ),
        pytest.param(
            '<https://example.com/a"b>',
            '<p><a href="https://example.com/a%22b">https://example.com/a&quot;b</a></p>',
            id="a mark in an address shown",
        ),
        pytest.param('```py"thon\nx\n```', "<pre>x</pre>", id="a quotation mark in a language"),
        pytest.param("```a>b\nx\n```", "<pre>x</pre>", id="a sign in a language"),
        pytest.param(
            '```python title="x.py"\nx\n```',
            '<pre><code class="language-python">x</code></pre>',
            id="the language is the first word",
        ),
        pytest.param('```  py"thon title\nx\n```', "<pre>x</pre>", id="a first word with a mark"),
        pytest.param(f"```{'a' * 33}\nx\n```", "<pre>x</pre>", id="a language too long"),
        pytest.param(
            f"```{'a' * 32}\nx\n```",
            f'<pre><code class="language-{"a" * 32}">x</code></pre>',
            id="a language of 32",
        ),
    ],
)
def test_nothing_a_model_writes_becomes_a_tag_or_an_attribute_of_its_own(
    markdown: str, html: str
) -> None:
    """Raw HTML is text, escaped; a picture is a link, never `<img>`, which Telegram would
    fetch; a link is drawn only to the web, and any other is its text; no mark closes an
    attribute or a tag."""
    assert telegram_html(markdown) == html


def test_a_token_the_writer_has_no_rule_for_is_written_as_its_text_escaped() -> None:
    """The parser as it is set makes none: raw HTML is off. A token of a kind the writer
    doesn't know, as a later version or another setting could make, is its text, escaped,
    as a block and inside one, never passed through."""
    block = Token("html_block", "", 0, content='<tg-button url="https://example.com">')
    inline = Token("inline", "", 0, children=[Token("html_inline", "", 0, content="<u>&")])

    assert drawing._block(block) == "&lt;tg-button url=&quot;https://example.com&quot;&gt;"
    assert drawing._block(inline) == "&lt;u&gt;&amp;"


class Read(HTMLParser):
    """The HTML as a browser reads it: its tags, their attributes, and what is left open."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, list[tuple[str, str | None]]]] = []
        self.open: list[str] = []
        self.out_of_order: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, attrs))
        if tag != "br":
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, attrs))

    def handle_endtag(self, tag: str) -> None:
        if not self.open or self.open.pop() != tag:
            self.out_of_order.append(tag)


@settings(deadline=None, max_examples=500)
@given(markdown=TEXTS)
def test_whatever_is_written_the_html_holds_the_writers_tags_alone_each_closed_in_order(
    markdown: str,
) -> None:
    """Every tag is one of the writer's, every attribute one of its four, every link's
    address the web's; every tag is closed, in its order; and nothing raises but that a
    part isn't drawn."""
    read = Read()
    try:
        read.feed(telegram_html(markdown))
    except NotDrawnError:
        return
    read.close()

    for tag, attrs in read.tags:
        assert tag in TAGS
        assert {name for name, _ in attrs} <= ATTRIBUTES
        for name, value in attrs:
            if name == "href":
                assert value is not None
                assert value.startswith(("http://", "https://"))
    assert read.open == []
    assert read.out_of_order == []


# --- What isn't written, and goes as its text -----------------------------------------------


def listed(depth: int) -> str:
    """A list in a list, `depth` deep, an item each."""
    return "\n".join("  " * level + f"- item{level}." for level in range(depth))


def quoted(depth: int) -> str:
    """A quotation in a quotation, `depth` deep, a word in each."""
    return "\n".join(">" * (level + 1) + f" item{level}." for level in range(depth))


def quoted_lists(depth: int) -> str:
    """A list in a quotation in a list, `depth` deep."""
    return "\n".join(
        "".join(("  ", "> ")[at % 2] for at in range(level)) + f"- item{level}."
        for level in range(depth)
    )


@pytest.mark.parametrize("nested", [listed, quoted, quoted_lists])
def test_whatever_is_nested_is_written_whole_or_not_at_all(nested: Any) -> None:
    """The parser leaves out what stands deeper than it reads, without a word, measured: a
    list ten deep lost its innermost item, and Telegram took the rest. So a part with a
    list's item or a quotation at the parser's last level isn't written: at every depth,
    each item is in the HTML, or the part goes as its text."""
    written, whys = [], set()
    for depth in range(1, 2 * NESTED_AT_MOST):
        try:
            html = telegram_html(nested(depth))
        except NotDrawnError as not_drawn:
            whys.add(not_drawn.why)
            continue
        written.append(depth)
        assert [f"item{level}." in html for level in range(depth)] == [True] * depth
    # The shallow ones are written, every one up to the deepest that is.
    assert written == list(range(1, max(written) + 1))
    assert max(written) >= 8
    assert whys == {"deep"}


def test_a_list_nine_deep_is_written_and_one_ten_deep_goes_as_its_text() -> None:
    """Nine deep its item's words stand at the parser's last level, and are read; ten deep
    its item does, and what is inside it isn't. The error's text is its kind alone."""
    assert telegram_html(listed(9)).count("<ul>") == 9
    with pytest.raises(NotDrawnError, match=r"^deep$"):
        telegram_html(listed(10))
    with pytest.raises(NotDrawnError, match=r"^deep$"):
        telegram_html(listed(11))


def test_a_table_at_the_parsers_last_level_is_written_whole() -> None:
    """Only a list's item and a quotation hold blocks a level deeper: a table's cells in a
    list eight deep stand at the last level, and lose nothing."""
    table = "\n".join(" " * 16 + line for line in ("| A | B |", "|---|---|", "| one | two |"))

    html = telegram_html(f"{listed(8)}\n\n{table}")

    assert html.count("<ul>") == 8
    assert "<td>one</td><td>two</td>" in html


def table_of(columns: int, rows: int, before: str = "") -> str:
    """A table whose rows are a letter each, which the parser fills up to its columns."""
    lines = ["|a" * columns + "|", "|:-:" * columns + "|", *["a"] * rows]
    return "\n".join(before + line for line in lines) + "\n\n"


def tokens_of(markdown: str) -> list[Token] | None:
    """The parser's own reading of `markdown`, with no bound: `None` where the parser
    raises an error of its own, as it does of `UNREADABLE`."""
    try:
        return drawing._PARSER.parse(markdown)
    except Exception:  # noqa: BLE001 - whatever the parser raises
        return None


def cells(markdown: str) -> int:
    """How many cells the parser makes of `markdown`'s tables."""
    return sum(token.type in ("th_open", "td_open") for token in tokens_of(markdown) or [])


UNREADABLE = "> a|b\n> -|-\n>"
"""A table in a quotation that the text ends after, at a `>` alone: markdown-it-py 4.2.0
raises an IndexError reading it, found by a property test of 30,000 examples."""


def test_words_the_parser_cant_read_arent_drawn_and_nothing_of_them_is_chained() -> None:
    """A mistake of the parser's own is no error of an answer's: the words go as their text,
    by the kind `unread`, from the cut and from the writer."""
    assert tokens_of(UNREADABLE) is None
    assert tokens_of(UNREADABLE + "\n") is not None

    for read in (parts, telegram_html):
        with pytest.raises(NotDrawnError, match=r"^unread$") as not_drawn:
            read(UNREADABLE)
        assert not_drawn.value.__cause__ is None
        assert not_drawn.value.__context__ is None


def test_tables_of_more_cells_than_a_message_shows_arent_read_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The parser fills every short row up to its header's columns: 30,000 characters of
    such tables were 1.25 million cells, six seconds and 1.4 GB, measured. So the cells are
    counted on the text first, and past the bound neither the cut nor the writer reads."""
    many = table_of(100, 99) + table_of(3, 3)
    assert cells(table_of(100, 99)) == 10_000
    assert cells_at_most(many) > CELLS_AT_MOST
    assert len(many) < 1_000
    monkeypatch.setattr(drawing, "_PARSER", None)  # reading would be another kind, `unread`

    with pytest.raises(NotDrawnError, match=r"^long$"):
        parts(many)
    with pytest.raises(NotDrawnError, match=r"^long$"):
        telegram_html(many)


def test_a_large_table_under_the_bound_is_read_and_written() -> None:
    markdown = table_of(20, 300)
    assert cells(markdown) == 6_020
    assert cells(markdown) <= cells_at_most(markdown) <= CELLS_AT_MOST

    assert parts(markdown) == [Part(markdown.strip())]
    assert telegram_html(markdown).count('<td align="center">') == 6_000


def test_a_table_is_counted_to_the_next_blank_line_and_no_further() -> None:
    """A long answer after a small table is read: its lines aren't the table's rows, also
    after a blank line inside a quotation."""
    after = "A line.\n" * 5_000
    counted = 5 * 5  # four bars and one more, for its five lines

    assert cells_at_most(table_of(3, 3)) == counted
    assert cells_at_most(table_of(3, 3) + after) == counted
    assert cells_at_most(table_of(3, 3, "> ").rstrip() + "\n>\n" + "> A line.\n" * 5_000) == counted
    assert parts(table_of(3, 3) + after, 100_000) == [Part((table_of(3, 3) + after).strip())]


@pytest.mark.parametrize(
    "markdown",
    [
        pytest.param(table_of(3, 30), id="a table"),
        pytest.param(table_of(5, 10, "> "), id="in a quotation"),
        pytest.param("- x\n\n" + table_of(5, 10, "  "), id="in a list's item"),
        pytest.param("1. " + table_of(4, 6, "   ").lstrip(), id="begun on an item's first line"),
        pytest.param("> - " + table_of(4, 6, ">   ").lstrip("> "), id="in a list in a quotation"),
        pytest.param("a | b\n--|--\n1 | 2\n3\n", id="without bars at its ends"),
        pytest.param(table_of(4, 5) + table_of(6, 7), id="two tables"),
        pytest.param("|a|b|\n|-|-|\n1\n|c|d|e|\n|-|-|-|\n2\n3\n", id="two without a blank line"),
        pytest.param("|a\\|b|c|\n|-|-|\n1\n", id="a bar escaped"),
    ],
)
def test_the_cells_counted_on_the_text_are_never_fewer_than_the_parser_makes(
    markdown: str,
) -> None:
    assert cells(markdown) > 0
    assert cells_at_most(markdown) >= cells(markdown)


TABLE_MARKS = st.sampled_from(
    [
        "|",
        "|a",
        "|-",
        "|:-:",
        "-",
        ":",
        "a",
        " ",
        "  ",
        "\t",
        "\n",
        "\n\n",
        "> ",
        "- ",
        "1. ",
        "\\|",
    ]
)
"""The pieces tables are made of, in a quotation or a list too."""


@settings(deadline=None, max_examples=500)
@given(markdown=st.lists(TABLE_MARKS, max_size=80).map("".join) | MARKDOWN_ISH)
def test_whatever_is_written_the_cells_counted_are_never_fewer_than_the_parser_makes(
    markdown: str,
) -> None:
    """The bound holds only if the count on the text never falls short."""
    assert cells_at_most(markdown) >= cells(markdown)


def test_html_longer_than_telegram_was_seen_to_take_isnt_written() -> None:
    """Whatever else makes much of little: the HTML is held to its own bound, half of what
    Telegram took, which answered 413, no refusal to draw, to four times that."""
    assert HTML_AT_MOST == 500_000
    assert len(telegram_html('"' * 80_000)) == 80_000 * 6 + 7

    with pytest.raises(NotDrawnError, match=r"^long$"):
        telegram_html('"' * 84_000)


@pytest.mark.parametrize("use", ["[x][r] ", "![x][r] ", "![][r] "])
def test_addresses_longer_together_than_a_part_arent_written(use: str) -> None:
    """A link's definition with a long address, used many times, would be megabytes of HTML
    from a short text: up to the bound it is written, past it the part goes as its text."""
    address = "https://example.com/" + "a" * 980
    defined = f"[r]: {address}\n\n"
    fits, over = ADDRESSES_AT_MOST // 1000, ADDRESSES_AT_MOST // 1000 + 1

    assert telegram_html(defined + use * fits).count(f'href="{address}"') == fits
    with pytest.raises(NotDrawnError) as not_drawn:
        telegram_html(defined + use * over)
    assert not_drawn.value.why == "long"
    assert len(defined + use * over) < DRAWN_AT_MOST


def test_an_address_that_is_no_link_counts_too() -> None:
    """Said after its link's text, it makes the text as long as it makes the HTML."""
    defined = f"[r]: tg://{'a' * 990}\n\n"

    with pytest.raises(NotDrawnError):
        telegram_html(defined + "[x][r] " * (ADDRESSES_AT_MOST // 1000 + 1))


# --- The cut --------------------------------------------------------------------------------


def test_a_part_is_under_telegrams_bound_with_room_to_spare() -> None:
    """Telegram takes 32,768 characters of text in a rich message, measured, and refuses a
    part whose text is longer, which then goes as its text."""
    assert DRAWN_AT_MOST == 30_000


def test_an_answer_that_fits_is_one_part_as_written() -> None:
    markdown = "# A bike\n\nIts *parts*:\n\n- a saddle\n- a wheel\n\n```\ncode\n```"

    assert parts(f"\n\n{markdown}\n \n") == [Part(markdown)]
    assert parts("") == parts(" \n\t\n") == []


def test_an_answer_is_cut_at_its_blocks_borders_and_a_block_is_never_cut() -> None:
    """A list, a table and a code block with empty lines inside each stand whole in a part,
    the blank lines between parts left out; a block longer than the bound alone is a part
    of its own, marked too long."""
    listed = "- one\n- two\n\n  still two"
    table = "| A |\n|---|\n| 1 |"
    code = "```\na\n\n\nb\n```"
    long = "x" * 50
    assert len(f"{listed}\n\n\n{table}") == 44

    assert parts(f"{listed}\n\n\n{table}\n\n{code}\n\n{long}\n\nEnd.", 45) == [
        Part(f"{listed}\n\n\n{table}"),
        Part(code),
        Part(long, too_long=True),
        Part("End."),
    ]


def test_a_block_longer_than_a_part_is_never_cut_inside() -> None:
    """A list of three items and a quotation of two paragraphs, each longer than the bound:
    one part each, too long, never a part an item or a paragraph."""
    assert parts("- one\n- two\n- three", 8) == [Part("- one\n- two\n- three", too_long=True)]
    assert parts("> one\n>\n> two\n\nEnd.", 8) == [
        Part("> one\n>\n> two", too_long=True),
        Part("End."),
    ]


def test_what_stands_between_blocks_goes_with_the_block_before_it() -> None:
    """A link's definition, which is no block, is lost nowhere."""
    assert parts("Para.\n\n[a]: https://example.com\n\nNext [a].", 35) == [
        Part("Para.\n\n[a]: https://example.com"),
        Part("Next [a]."),
    ]


def test_line_ends_are_read_as_the_parser_reads_them() -> None:
    """A lone `\\r` ends a line for the parser, whose map numbers the lines by it."""
    assert parts("One.\r\rTwo.\r\n\r\nThree.", 8) == [
        Part("One."),
        Part("Two."),
        Part("Three."),
    ]


def top_level(markdown: str) -> list[str]:
    """The kinds of `markdown`'s top-level blocks, in their order."""
    return [
        token.type for token in tokens_of(markdown) or [] if token.level == 0 and token.nesting >= 0
    ]


@settings(deadline=None, max_examples=500)
@given(markdown=TEXTS, at_most=st.integers(min_value=1, max_value=80))
def test_parts_are_whole_blocks_and_lose_nothing_but_blank_lines(
    markdown: str, at_most: int
) -> None:
    """Read back in order, the parts are the text, its line ends the parser's, but for the
    blank lines at each cut and at either end; each part is whole blocks, read alone as in
    the whole; and none is over the bound but a part of one block, marked too long. An
    answer that isn't read has no parts, and the blocks of a part the parser can't read
    alone aren't compared."""
    source = re.sub(r"\r\n?", "\n", markdown)
    lines = source.split("\n")
    try:
        found = parts(markdown, at_most)
    except NotDrawnError:
        return

    at = 0
    for part in found:
        while at < len(lines) and not lines[at].strip(" \t"):
            at += 1
        whole = part.markdown.count("\n") + 1
        assert "\n".join(lines[at : at + whole]) == part.markdown
        at += whole
        assert part.markdown.strip(" \t\n")
        assert part.too_long == (len(part.markdown) > at_most)
        if part.too_long:
            assert len(top_level(part.markdown)) <= 1
    assert all(not line.strip(" \t") for line in lines[at:])
    if all(tokens_of(part.markdown) is not None for part in found):
        assert [kind for part in found for kind in top_level(part.markdown)] == top_level(markdown)
