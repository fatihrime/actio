"""An answer's Markdown drawn (`actio.channels.drawing`, ADR 0078, ADR 0084): read by one
parser, and written as the rich HTML Telegram draws, of the writer's own tags alone, or in
the marks WhatsApp draws of a text, and cut at the borders of its blocks into the parts a
message takes.

Each construct by its exact HTML, and by its exact text; what a model could write to have
a tag of its own drawn, a button, a picture fetched, an address that isn't the web's, an
attribute closed, by the cases that try it; and, with Hypothesis, over any text and over
texts made of Markdown's and HTML's marks, that the HTML holds only the writer's tags,
each closed in its order, that a WhatsApp text holds every word and every address, and
that the parts are whole blocks, which lose nothing but blank lines."""

import re
from collections.abc import Callable, Iterator, Sequence
from html.parser import HTMLParser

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
    whatsapp_text,
)

WRITERS = [telegram_html, whatsapp_text]
"""The two writers, which read alike, and refuse the same words before they write."""

READERS: list[Callable[[str], object]] = [parts, *WRITERS]
"""What reads an answer: the cut, and each writer."""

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
        pytest.param(
            "![Tom &amp; Jerry \\*new\\*](https://example.com/p.jpg)",
            '<p><a href="https://example.com/p.jpg">Tom &amp; Jerry *new*</a></p>',
            id="a picture whose text has a reference and an escaped character",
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


# --- WhatsApp's marks ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        pytest.param("plain words", "plain words", id="a paragraph"),
        pytest.param(
            "**bold**, *italic*, _italic_ and ~~struck~~",
            "*bold*, _italic_, _italic_ and ~struck~",
            id="inline formatting",
        ),
        pytest.param("***both***", "_*both*_", id="bold in italics"),
        pytest.param("**a **b** c**", "*a b c*", id="bold in bold"),
        pytest.param("*i **b** i*", "_i *b* i_", id="bold inside italics"),
        pytest.param("a `code` word", "a `code` word", id="inline code"),
        pytest.param("`` a`b ``", "a`b", id="inline code with a backtick in it"),
        pytest.param("# Title", "*Title*", id="a heading"),
        pytest.param("## A **b** `c`", "*A b `c`*", id="a heading with bold and code in it"),
        pytest.param("Text\n===", "*Text*", id="a heading underlined"),
        pytest.param("one\ntwo", "one two", id="a line's end"),
        pytest.param("one\\\ntwo", "one\ntwo", id="a hard break"),
        pytest.param("**a\\\nb** c", "*a*\n*b* c", id="a hard break in bold"),
        pytest.param("```python\nprint(1)\n```", "```print(1)```", id="a code block"),
        pytest.param("```\na\n  b\n```", "```a\n  b```", id="a code block of two lines"),
        pytest.param("    indented", "```indented```", id="an indented code block"),
        pytest.param("- a\n- b", "- a\n- b", id="a list"),
        pytest.param("* a\n* b", "- a\n- b", id="a list of asterisks"),
        pytest.param("+ a\n+ b", "- a\n- b", id="a list of plus signs"),
        pytest.param("3. a\n3. b\n9. c", "3. a\n4. b\n5. c", id="a numbered list from three"),
        pytest.param("1) a\n2) b", "1. a\n2. b", id="a numbered list with parentheses"),
        pytest.param("- a\n  - in\n- b", "- a\n  - in\n- b", id="a list in a list"),
        pytest.param("1. a\n   - in", "1. a\n   - in", id="a list in a numbered list"),
        pytest.param("- a\n\n  more\n\n- b", "- a\n  more\n- b", id="an item of two paragraphs"),
        pytest.param("- [ ] todo", "- [ ] todo", id="a task list's box"),
        pytest.param("> a\n> b", "> a b", id="a quotation"),
        pytest.param("> a\n>\n> b", "> a\n\n> b", id="a quotation of two paragraphs"),
        pytest.param("> > deep", "> > deep", id="a quotation in a quotation"),
        pytest.param("> - item\n> - two", "> - item\n> - two", id="a list in a quotation"),
        pytest.param(
            "| A | B |\n|---|---|\n| 1 | **2** |",
            "*A* | *B*\n1 | *2*",
            id="a table, its header bold",
        ),
        pytest.param("---", "---", id="a divider"),
        pytest.param(
            "[the guide](https://example.com/guide)",
            "the guide (https://example.com/guide)",
            id="a link",
        ),
        pytest.param(
            "<https://example.com/x>", "https://example.com/x", id="an address in angle brackets"
        ),
        pytest.param(
            "[https://example.com](https://example.com)",
            "https://example.com",
            id="a link whose text is its address",
        ),
        pytest.param("[](https://example.com)", "https://example.com", id="a link without a text"),
        pytest.param(
            "[mail us](mailto:help@velora.example)",
            "mail us (mailto:help@velora.example)",
            id="a link to an e-mail address",
        ),
        pytest.param("<help@velora.example>", "help@velora.example", id="an e-mail address"),
        pytest.param(
            "[**docs**](https://example.com)", "*docs* (https://example.com)", id="a bold link"
        ),
        pytest.param(
            "[r][1]\n\n[1]: https://example.com/r",
            "r (https://example.com/r)",
            id="a link by reference",
        ),
        pytest.param(
            "[x](https://example.com/a%20b%0Ac)",
            "x (https://example.com/a%20b%0Ac)",
            id="an address with a space and a line's end in percent signs",
        ),
        pytest.param(
            "[ürün](https://example.com/ürün)",
            "ürün (https://example.com/%C3%BCr%C3%BCn)",
            id="an address outside ASCII",
        ),
        pytest.param(
            "![a bike](https://example.com/b.png)",
            "a bike (https://example.com/b.png)",
            id="a picture",
        ),
        pytest.param(
            "![](https://example.com/b.png)",
            "https://example.com/b.png",
            id="a picture without its text",
        ),
        pytest.param(
            "![Tom &amp; Jerry \\*new\\*](https://example.com/b.png)",
            "Tom & Jerry *new* (https://example.com/b.png)",
            id="a picture whose text has a reference and an escaped character",
        ),
        pytest.param("<b>x</b> &amp; <tg-button>", "<b>x</b> & <tg-button>", id="tags, as text"),
        pytest.param("\\*not\\*", "*not*", id="an asterisk escaped, for which there is no escape"),
        pytest.param(
            "# T\n\nwords\n\n- a", "*T*\n\nwords\n\n- a", id="blocks, an empty line apart"
        ),
    ],
)
def test_each_construct_is_written_in_whatsapps_marks(markdown: str, text: str) -> None:
    """The contract of ADR 0084, which rests on WhatsApp's help page alone: the eight marks
    it documents, and for what it has no form for, or says nothing of, what reads right as
    plain text."""
    assert whatsapp_text(markdown) == text


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        pytest.param("***a\\\nb***", "_*a*_\n_*b*_", id="a hard break two marks deep"),
        pytest.param("**a *b  \nc* d**", "*a _b_*\n*_c_ d*", id="one where only one mark ends"),
        pytest.param("**a \\\nb**", "*a*\n*b*", id="a space before a hard break"),
        pytest.param("**\\\nb**", "\n*b*", id="a hard break with nothing before it"),
        pytest.param("a\\\nb\n===", "*a*\n*b*", id="a hard break in a heading"),
        pytest.param("a\\\n\\\nb", "a\n\nb", id="two hard breaks in a row"),
        pytest.param("**a\\\n\\\nb**", "*a*\n\n*b*", id="two in a row in a mark"),
        pytest.param("**a&#10;b**", "*a b*", id="a reference for a line's end, a space"),
        pytest.param("a&#13;&#10;> b", "a > b", id="one that would begin a quotation"),
        pytest.param("~~a ~~b~~ c~~ *a *b* c*", "~a b c~ _a b c_", id="struck and italic twice"),
        pytest.param("**a *b **c** d* e**", "*a _b c d_ e*", id="bold in italics in bold"),
        pytest.param("a **[]()** ***![]()*** b", "a   b", id="marks around nothing"),
        pytest.param("# **[]()**", "", id="a heading of nothing"),
        pytest.param("` `` `", "``", id="a code of backticks alone"),
        pytest.param("a ` ` b", "a   b", id="a blank code"),
    ],
)
def test_a_mark_is_written_once_and_closed_before_a_lines_end(markdown: str, text: str) -> None:
    """The same mark inside itself would close it, and WhatsApp's page doesn't say that one
    holds over two lines: each line has marks of its own, closed innermost first; and none
    stands around nothing, which would be read as it is."""
    assert whatsapp_text(markdown) == text


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        pytest.param(
            "<https://example.com/a%20b%0Ac>",
            "https://example.com/a%20b%0Ac",
            id="between angle brackets",
        ),
        pytest.param(
            "<https://example.com/100%?q=a%20b%0Ac>",
            "https://example.com/100%?q=a%20b%0Ac",
            id="between angle brackets, with a percent sign alone",
        ),
        pytest.param(
            "<https://example.com/a%00b%1Fc%7Fd>",
            "https://example.com/a%00b%1Fc%7Fd",
            id="between angle brackets, with control characters",
        ),
        pytest.param(
            "[https://example.com/a b](https://example.com/a%20b)",
            "https://example.com/a%20b",
            id="as its link's text, with a space",
        ),
        pytest.param(
            "<https://example.com/ürün>", "https://example.com/ürün", id="its letters as they are"
        ),
        pytest.param(
            "[ ](https://example.com/x)", " https://example.com/x", id="after a text of white space"
        ),
        pytest.param("[x]()", "x", id="none to say"),
        pytest.param(
            "[help@velora.example](mailto:help@velora.example)",
            "help@velora.example",
            id="an e-mail address that is its own link's text, said once",
        ),
        pytest.param("[home](/new)", "home (/new)", id="a relative one"),
        pytest.param("[me](tg://user?id=1)", "me (tg://user?id=1)", id="another scheme's"),
        pytest.param(
            "[![logo](https://example.com/l.png)](https://example.com)",
            "logo (https://example.com/l.png) (https://example.com)",
            id="a picture's and its link's",
        ),
        pytest.param(
            "![a\nbike](https://example.com/b%20c.png)",
            "a bike (https://example.com/b%20c.png)",
            id="a picture's, whose text has two lines",
        ),
        pytest.param(
            "> [x](https://example.com/a%0Ab)\n> y",
            "> x (https://example.com/a%0Ab) y",
            id="in a quotation, on one line",
        ),
        pytest.param(
            "[a\\\nb](https://example.com)", "a\nb (https://example.com)", id="after two lines"
        ),
        pytest.param(
            "[x](https://example.com) [x](https://example.com)",
            "x (https://example.com) x (https://example.com)",
            id="at each use",
        ),
    ],
)
def test_an_address_is_said_as_the_parser_made_it_and_never_cut_in_two(
    markdown: str, text: str
) -> None:
    """Percent-encoded: read as the parser shows it, `%20` would be a space that ends the
    link, and `%0A` a line's end. An address between angle brackets has the parser's own
    reading as its text, whose white space is written as the address has it."""
    assert whatsapp_text(markdown) == text


def test_a_numbered_list_counts_on_past_nine_and_indents_by_its_marks_length() -> None:
    """From its start, zero among them, whatever number each item was written with: the
    ninth item's further lines are three spaces in, the tenth's four."""
    markdown = "9. nine\n\n   more\n9. ten\\\n   more\n\n   - in\n9. eleven"

    assert whatsapp_text(markdown) == ("9. nine\n   more\n10. ten\n    more\n    - in\n11. eleven")
    assert whatsapp_text("0. a\n5. b") == "0. a\n1. b"
    assert whatsapp_text("\n".join(f"1. item{n}" for n in range(1, 13))) == "\n".join(
        f"{n}. item{n}" for n in range(1, 13)
    )


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        pytest.param(
            "- a\n\n  > b\n  >\n  > c\n\n  ```\n  d\n\n  e\n  ```",
            "- a\n  > b\n  > c\n  ```d\n\n  e```",
            id="a quotation and a code block in an item",
        ),
        pytest.param(
            "> a\n>\n> ```\n> b\n>\n> c\n> ```\n>\n> 1. d\n>\n>    e",
            "> a\n\n> ```b\n\n> c```\n\n> 1. d\n>    e",
            id="a code block and a loose list in a quotation",
        ),
        pytest.param("- - a\n  - b", "- - a\n  - b", id="a list first in an item"),
        pytest.param("- a\n-\n- c", "- a\n-\n- c", id="an empty item, its mark alone"),
        pytest.param("1. a\n2.\n3. c", "1. a\n2.\n3. c", id="an empty numbered item"),
        pytest.param(
            "| | A |\n|---|---|\n| 1 | |\n| 2 |", " | *A*\n1 |\n2 |", id="a table's empty cells"
        ),
        pytest.param("# \n\na\n\n```\n\n```\n\n>\n\nb", "a\n\nb", id="blocks that say nothing"),
        pytest.param(
            "| | |\n|---|---|\n| Weight | 12 kg |\n| | |\n| Frame | steel |",
            "Weight | 12 kg\nFrame | steel",
            id="a table's rows that say nothing, its header among them",
        ),
        pytest.param(
            "| a&#10;b | c |\n|---|---|\n| 1 | 2 |",
            "*a b* | *c*\n1 | 2",
            id="a table's row, one line whatever a cell holds",
        ),
    ],
)
def test_blocks_inside_blocks_are_written_line_by_line(markdown: str, text: str) -> None:
    """In a list's item each block is on a line of its own, with no empty line; in a
    quotation each line but an empty one has its mark; and white space ends no line."""
    assert whatsapp_text(markdown) == text


def test_a_token_whatsapps_writer_has_no_rule_for_is_its_text_and_what_is_inside_it() -> None:
    """As for Telegram: the parser as it is set makes none, and one that a later version
    made would lose nothing."""
    opened, closed = Token("aside_open", "aside", 1), Token("aside_close", "aside", -1)
    code = Token("fence", "code", 0, content="x\n")
    tokens = [Token("html_block", "", 0, content="<b>x</b>"), opened, code, code, closed]
    inline = Token("inline", "", 0, children=[Token("html_inline", "", 0, content="<u>&")])

    assert drawing._texts(tokens, "\n\n") == ["<b>x</b>", "```x```\n\n```x```"]
    assert drawing._marked([inline]) == "<u>&"


def words_in(tokens: Sequence[Token]) -> Iterator[str]:
    """What the parser read of a model's own words, in their order: the content of every
    token that holds no others, whatever its type, a text's and a code's, and in a
    picture's text an escaped character's and a character reference's, which the parser
    leaves tokens of their own there. No type is named: a list of them would leave out
    what the writer left out."""
    for token in tokens:
        if token.children is None:
            yield token.content
        else:
            yield from words_in(token.children)


def without_spaces(text: str) -> str:
    """`text` without its white space, and without the control characters that an address
    between angle brackets is written without, percent signs in their place."""
    return re.sub(r"[\s\x00-\x1f\x7f-\x9f]", "", text)


PICTURES = st.builds(
    "![{}](https://example.com/p.png) {}".format,
    st.lists(
        st.sampled_from(["a", "&amp;", "&#60;", "\\*", "\\_", " ", "**b**", "`c`", "\n"]),
        max_size=6,
    ).map("".join),
    TEXTS,
)
"""A picture whose text holds what the parser leaves tokens of their own there, an escaped
character and a character reference: `TEXTS` alone hardly ever makes one."""


@settings(deadline=None, max_examples=500)
@given(markdown=TEXTS | PICTURES)
def test_whatever_is_written_a_whatsapp_text_holds_every_word_in_its_order(markdown: str) -> None:
    """Nothing a model wrote is left out without a word: every character of every text and
    code that isn't white space stands in what is written, in its order, whatever stands
    between, a picture's text among them; or the words aren't written, and nothing else is
    raised."""
    try:
        written = whatsapp_text(markdown)
    except NotDrawnError:
        return

    left = iter(without_spaces(written))
    said = without_spaces("".join(words_in(tokens_of(markdown) or [])))
    assert all(character in left for character in said)


def links_in(markdown: str) -> Iterator[tuple[str, str, bool]]:
    """Each link's and each picture's text, without its marks, its address as the parser
    made it, and whether it stood between angle brackets, where the text is the address by
    the parser's word; but for those inside a picture's text, which is a text alone."""
    for block in tokens_of(markdown) or []:
        begun: list[tuple[str, bool, list[str]]] = []
        for token in block.children or []:
            if token.type == "link_open":
                begun.append((str(token.attrGet("href")), token.info == "auto", []))
            elif token.type == "link_close":
                address, between_brackets, said = begun.pop()
                yield "".join(said), address, between_brackets
            else:
                text = "".join(words_in([token]))
                if token.type == "image":
                    yield text, str(token.attrGet("src")), False
                for _, _, said in begun:
                    said.append({"softbreak": " ", "hardbreak": "\n"}.get(token.type, text))


@settings(deadline=None, max_examples=500)
@given(
    markdown=TEXTS
    | st.lists(
        st.sampled_from(
            [
                *("[", "](", "![", "<https://example.com/", "https://example.com/", "mailto:"),
                *("%20", "%0A", "%C3%BC", "%00", "%", "&#10;", "ü", "a", "a@example.com"),
                *(")", ")", ">", ">"),
                *(" ", "\n", "**", "`", "> ", "- ", "\n\n", "\\\n"),
            ]
        ),
        max_size=40,
    ).map("".join)
)
def test_whatever_is_written_every_address_is_said_and_holds_no_white_space(markdown: str) -> None:
    """A text hides no address: each stands in what is written as the parser made it, whole,
    or its text is the address already, by what it says or, between angle brackets, by the
    parser's word. And nothing that the parser read of percent signs is written as a
    control character, U+0000 above all."""
    try:
        written = whatsapp_text(markdown)
    except NotDrawnError:
        return

    for text, address, between_brackets in links_in(markdown):
        assert not re.search(r"\s", address)
        shown = drawing._PARSER.normalizeLinkText(address)
        own = text in (address, shown) or f"mailto:{text}" in (address, shown)
        assert between_brackets or own or address in written
    assert "\x00" not in written or "\x00" in markdown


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


@pytest.mark.parametrize("write", WRITERS)
@pytest.mark.parametrize("nested", [listed, quoted, quoted_lists])
def test_whatever_is_nested_is_written_whole_or_not_at_all(
    nested: Callable[[int], str], write: Callable[[str], str]
) -> None:
    """The parser leaves out what stands deeper than it reads, without a word, measured: a
    list ten deep lost its innermost item, and Telegram took the rest. So a part with a
    list's item or a quotation at the parser's last level isn't written: at every depth,
    each item is in what is written, or the part goes as its text."""
    depths, whys = [], set()
    for depth in range(1, 2 * NESTED_AT_MOST):
        try:
            written = write(nested(depth))
        except NotDrawnError as not_drawn:
            whys.add(not_drawn.why)
            continue
        depths.append(depth)
        assert [f"item{level}." in written for level in range(depth)] == [True] * depth
    # The shallow ones are written, every one up to the deepest that is.
    assert depths == list(range(1, max(depths) + 1))
    assert max(depths) >= 8
    assert whys == {"deep"}


@pytest.mark.parametrize("write", WRITERS)
def test_a_list_nine_deep_is_written_and_one_ten_deep_goes_as_its_text(
    write: Callable[[str], str],
) -> None:
    """Nine deep its item's words stand at the parser's last level, and are read; ten deep
    its item does, and what is inside it isn't. The error's text is its kind alone."""
    assert telegram_html(listed(9)).count("<ul>") == 9
    assert whatsapp_text(listed(9)) == listed(9)
    with pytest.raises(NotDrawnError, match=r"^deep$"):
        write(listed(10))
    with pytest.raises(NotDrawnError, match=r"^deep$"):
        write(listed(11))


def test_a_table_at_the_parsers_last_level_is_written_whole() -> None:
    """Only a list's item and a quotation hold blocks a level deeper: a table's cells in a
    list eight deep stand at the last level, and lose nothing."""
    table = "\n".join(" " * 16 + line for line in ("| A | B |", "|---|---|", "| one | two |"))

    html = telegram_html(f"{listed(8)}\n\n{table}")

    assert html.count("<ul>") == 8
    assert "<td>one</td><td>two</td>" in html
    assert whatsapp_text(f"{listed(8)}\n\n{table}") == (
        f"{listed(8)}\n{' ' * 16}*A* | *B*\n{' ' * 16}one | two"
    )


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
    by the kind `unread`, from the cut and from each writer."""
    assert tokens_of(UNREADABLE) is None
    assert tokens_of(UNREADABLE + "\n") is not None

    for read in READERS:
        with pytest.raises(NotDrawnError, match=r"^unread$") as not_drawn:
            read(UNREADABLE)
        assert not_drawn.value.__cause__ is None
        assert not_drawn.value.__context__ is None


def test_tables_of_more_cells_than_a_message_shows_arent_read_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The parser fills every short row up to its header's columns: 30,000 characters of
    such tables were 1.25 million cells, six seconds and 1.4 GB, measured. So the cells are
    counted on the text first, and past the bound neither the cut nor a writer reads."""
    many = table_of(100, 99) + table_of(3, 3)
    assert cells(table_of(100, 99)) == 10_000
    assert cells_at_most(many) > CELLS_AT_MOST
    assert len(many) < 1_000
    monkeypatch.setattr(drawing, "_PARSER", None)  # reading would be another kind, `unread`

    for read in READERS:
        with pytest.raises(NotDrawnError, match=r"^long$"):
            read(many)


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
    from a short text: up to the bound it is written, past it the part goes as its text,
    by either writer."""
    address = "https://example.com/" + "a" * 980
    defined = f"[r]: {address}\n\n"
    fits, over = ADDRESSES_AT_MOST // 1000, ADDRESSES_AT_MOST // 1000 + 1

    assert telegram_html(defined + use * fits).count(f'href="{address}"') == fits
    assert whatsapp_text(defined + use * fits).count(address) == fits
    for write in WRITERS:
        with pytest.raises(NotDrawnError) as not_drawn:
            write(defined + use * over)
        assert not_drawn.value.why == "long"
    assert len(defined + use * over) < DRAWN_AT_MOST


def test_a_whatsapp_text_has_no_bound_of_its_own() -> None:
    """It may be longer than its Markdown, as headings one under the other are, an empty
    line between each, and than a text WhatsApp takes, which its caller knows."""
    markdown = "# a\n" * 10_000

    written = whatsapp_text(markdown)

    assert written == "\n\n".join(["*a*"] * 10_000)
    assert len(written) > len(markdown)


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
