"""A page's bytes made text (`actio.core.pages`): its kinds, its charset, and the six rules
by which HTML is read, each by a small page that shows it and one beside it that the rule
leaves alone; what a page made to be costly takes of the memory, and what bounds it; and
that whatever comes, it ends in a page that can be stored, or in its own "not a kind I
read".

A page made to be slow, and a charset that a careless reader would decode by its codec,
is read on a thread of the test's own, given a few seconds (`within`): a reader that
hangs fails its test instead of the run.
"""

import codecs
import threading
import tracemalloc
from collections.abc import Callable
from html.parser import HTMLParser

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from actio.core import pages
from actio.core.pages import (
    CHARSET_WITHIN,
    CHARSETS,
    LINKS_AT_LEAST,
    LISTS_TRACKED,
    MAIN_AT_LEAST,
    PIECES_AT_MOST,
    TAG_AT_MOST,
    TITLE_AT_MOST,
    NotTextError,
    Page,
    page_of,
)
from actio.core.text import MARK, storable

PATIENCE_S = 5.0
"""How long a test waits for a page made to be slow, or a charset that would decode
slowly, to be read: seconds, where a megabyte made to be slow takes under one."""


def html(markup: str, *, charset: str | None = "utf-8") -> Page:
    return page_of(markup.encode(), media_type="text/html", charset=charset)


def text_of(markup: str) -> str:
    return html(markup).text


def within[T](read: Callable[[], T]) -> T:
    """What `read` gives, on a thread of the test's own given `PATIENCE_S`: one that runs
    past it fails the test, and is left behind, a daemon, which never holds up the run's
    end. What it raises is raised here."""
    given_back: list[T] = []
    raised: list[BaseException] = []

    def run() -> None:
        try:
            given_back.append(read())
        except BaseException as error:  # noqa: BLE001 - raised again in the test's thread
            raised.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(PATIENCE_S)
    if thread.is_alive():
        pytest.fail(f"still reading after {PATIENCE_S} s")
    if raised:
        raise raised[0]
    return given_back[0]


LONG = "A saddle is the seat of a bicycle, and its height is set by the seat post. " * 3
"""Words enough for a main part to be the page's text: over `MAIN_AT_LEAST` characters."""


def test_the_long_words_are_long_enough_for_a_main_part() -> None:
    assert len(LONG.strip()) > MAIN_AT_LEAST


# --- Rule 1: never read -----------------------------------------------------------------


@pytest.mark.parametrize(
    "tag",
    [
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "math",
        "iframe",
        "canvas",
        "object",
        "audio",
        "video",
        "map",
        "select",
        "button",
        "textarea",
        "datalist",
        "dialog",
    ],
)
def test_what_stands_inside_some_elements_is_never_read(tag: str) -> None:
    page = f"<p>Before.</p><{tag}><p>Unseen words.</p></{tag}><p>After.</p>"
    assert text_of(page) == "Before.\n\nAfter."


def test_a_forms_words_are_read_and_its_controls_are_not() -> None:
    """A site may wrap its whole page in a form: its text is read, and what a person
    would type into or choose from is not."""
    page = (
        "<form><p>The page's own words.</p><label>Search:</label>"
        "<input value='typed'><textarea>Typed words.</textarea>"
        "<select><option>Chosen</option></select><button>Send</button>"
        "<datalist><option>Suggested</option></datalist><p>And more of them.</p></form>"
    )
    assert text_of(page) == "The page's own words.\n\nSearch:\n\nAnd more of them."


def test_the_bounds_are_the_numbers_that_were_decided() -> None:
    """Each by its number: the tests above go by the names, and would pass with any."""
    assert (MAIN_AT_LEAST, TITLE_AT_MOST, LINKS_AT_LEAST, LISTS_TRACKED, CHARSET_WITHIN) == (
        200,
        200,
        5,
        32,
        1_024,
    )
    assert (PIECES_AT_MOST, TAG_AT_MOST) == (250_000, 100_000)


def test_a_skipped_element_ends_at_its_own_end_however_it_nests() -> None:
    page = "<p>Before.</p><svg><g><svg><text>A</text></svg><text>B</text></g></svg><p>After.</p>"
    assert text_of(page) == "Before.\n\nAfter."


@pytest.mark.parametrize(
    "attributes",
    ["hidden", 'hidden="until-found"', 'aria-hidden="true"', 'aria-hidden="TRUE"'],
)
def test_what_stands_inside_an_element_said_to_be_hidden_is_never_read(attributes: str) -> None:
    page = f"<p>Before.</p><div {attributes}><div><p>Unseen.</p></div></div><p>After.</p>"
    assert text_of(page) == "Before.\n\nAfter."


def test_an_element_said_not_to_be_hidden_is_read() -> None:
    assert text_of('<p>Before.</p><div aria-hidden="false">Seen.</div>') == "Before.\n\nSeen."


def test_an_element_without_an_end_is_never_skipped_whatever_it_says() -> None:
    """Nothing would end the skipping: the rest of the page would be gone."""
    page = '<p>Before.</p><input hidden><img aria-hidden="true" alt="x"><p>After.</p>'
    assert text_of(page) == "Before.\n\nAfter."


def test_a_skipped_element_that_never_closes_has_the_rest_of_the_page_skipped() -> None:
    assert text_of("<p>Before.</p><div hidden><p>Gone.</p><p>Gone too.</p>") == "Before."
    assert text_of('<p>Before.</p><script>var page = "<p>gone</p>";') == "Before."


# --- Rule 2: around the page ------------------------------------------------------------


@pytest.mark.parametrize(
    "element",
    [
        "<nav>{}</nav>",
        "<footer>{}</footer>",
        "<aside>{}</aside>",
        '<div role="navigation">{}</div>',
        '<div role="menu navigation">{}</div>',
        "<header>{}</header>",
    ],
)
def test_what_stands_around_the_page_is_left_out(element: str) -> None:
    page = "<p>Before.</p>" + element.format("<p>Around the page.</p>") + "<p>After.</p>"
    assert text_of(page) == "Before.\n\nAfter."


@pytest.mark.parametrize(
    "element", ['<div role="note">{}</div>', "<section>{}</section>", "<div>{}</div>"]
)
def test_what_is_no_part_of_whats_around_the_page_is_read(element: str) -> None:
    page = "<p>Before.</p>" + element.format("<p>Read.</p>")
    assert text_of(page) == "Before.\n\nRead."


def test_a_header_inside_the_main_part_is_read() -> None:
    """GitHub's holds a repository's description and its counts."""
    page = (
        "<header><p>The site's own header.</p></header>"
        f"<main><header><h1>The repository</h1><p>Its counts.</p></header><p>{LONG}</p></main>"
    )
    assert text_of(page) == f"# The repository\n\nIts counts.\n\n{LONG.strip()}"


def test_a_header_after_the_main_part_is_read() -> None:
    page = "<main><p>Short.</p></main><header><p>After it.</p></header>"
    assert text_of(page) == "Short.\n\nAfter it."


# --- Rule 3: the main part --------------------------------------------------------------


@pytest.mark.parametrize(
    "opened", ["<main>{}</main>", "<article>{}</article>", '<div role="main">{}</div>']
)
def test_the_main_part_is_the_pages_text_when_it_is_long_enough(opened: str) -> None:
    page = "<p>Before.</p>" + opened.format(f"<p>{LONG}</p>") + "<p>After.</p>"
    assert text_of(page) == LONG.strip()


@pytest.mark.parametrize(
    ("length", "text"),
    [
        pytest.param(MAIN_AT_LEAST, "x" * MAIN_AT_LEAST, id="at its least"),
        pytest.param(
            MAIN_AT_LEAST - 1,
            f"Before.\n\n{'x' * (MAIN_AT_LEAST - 1)}\n\nAfter.",
            id="a character short: the body's",
        ),
    ],
)
def test_a_main_part_too_short_leaves_the_whole_bodys_text(length: int, text: str) -> None:
    """The body's, by the other rules: what stands around the page still left out."""
    page = f"<p>Before.</p><nav>Menu</nav><main><p>{'x' * length}</p></main><p>After.</p>"
    assert text_of(page) == text


def test_the_main_part_is_the_first_that_opens() -> None:
    page = f"<article><p>{LONG}</p></article><main><p>{LONG.upper()}</p></main>"
    assert text_of(page) == LONG.strip()


def test_the_main_part_ends_with_the_element_that_opened_it_however_it_nests() -> None:
    page = (
        f"<article><p>{LONG}</p><article><p>Inside.</p></article><p>Last.</p></article>"
        "<p>After.</p>"
    )
    assert text_of(page) == f"{LONG.strip()}\n\nInside.\n\nLast."


# --- Rule 4: a list of links ------------------------------------------------------------


def links(count: int, *, tag: str = "ul", plain: str = "") -> str:
    """A list of `count` items, each a link, the last with `plain` beside its link."""
    items = [f'<li><a href="/{n}">Link {n}</a></li>' for n in range(1, count)]
    items.append(f'<li><a href="/{count}">Link {count}</a>{plain}</li>')
    return f"<{tag}>{''.join(items)}</{tag}>"


@pytest.mark.parametrize("tag", ["ul", "ol"])
def test_a_list_of_links_is_left_out(tag: str) -> None:
    page = f"<p>Before.</p>{links(LINKS_AT_LEAST, tag=tag)}<p>After.</p>"
    assert text_of(page) == "Before.\n\nAfter."


def test_a_list_of_fewer_links_is_read() -> None:
    page = f"<p>Before.</p>{links(LINKS_AT_LEAST - 1)}"
    assert text_of(page) == "Before.\n\n- Link 1\n- Link 2\n- Link 3\n- Link 4"


def test_a_list_of_links_with_a_word_outside_them_is_read() -> None:
    page = links(LINKS_AT_LEAST, plain=" (new)")
    assert text_of(page) == "- Link 1\n- Link 2\n- Link 3\n- Link 4\n- Link 5 (new)"


def test_a_list_of_links_inside_a_list_of_words_is_left_out_alone() -> None:
    page = f"<ul><li>Saddles{links(LINKS_AT_LEAST)}</li><li>Pedals</li></ul>"
    assert text_of(page) == "- Saddles\n- Pedals"


def test_the_lists_tracked_are_no_more_than_their_bound_however_deep_a_page_nests() -> None:
    """Counters, and a stack of lists no deeper than `LISTS_TRACKED`, however deep the
    page nests."""
    reader = pages._Reader()
    reader.feed('<ul><li><a href="/">x</a>' * 10_000)
    assert len(reader._lists) == LISTS_TRACKED
    assert reader._nested == 10_000
    reader.feed("</ul>" * 10_000)
    assert (reader._lists, reader._nested) == ([], 0)


# --- Rule 5: lines ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        pytest.param("<p>One.</p><p>Two.</p>", "One.\n\nTwo.", id="paragraphs"),
        pytest.param(
            "<h1>A</h1><h2>B</h2><h3>C</h3><h4>D</h4><h5>E</h5><h6>F</h6>",
            "# A\n\n## B\n\n### C\n\n#### D\n\n##### E\n\n###### F",
            id="headings",
        ),
        pytest.param("<ul><li>One</li><li>Two</li></ul>", "- One\n- Two", id="items"),
        pytest.param("<ol><li>One<li>Two</ol>", "- One\n- Two", id="items without ends"),
        pytest.param("One<br>two<br/>three", "One\ntwo\nthree", id="breaks"),
        pytest.param(
            "<div>One</div><section>Two</section><dl><dt>Three</dt><dd>Four</dd></dl>",
            "One\nTwo\nThree\nFour",
            id="divisions, sections and a list of terms",
        ),
        pytest.param(
            "<p>Before.</p><blockquote>Said.</blockquote><figure>Drawn.</figure>",
            "Before.\n\nSaid.\n\nDrawn.",
            id="a quote and a figure",
        ),
        pytest.param(
            "<p>A <b>bold</b> word, <a href='/'>a link</a> and <code>code</code>.</p>",
            "A bold word, a link and code.",
            id="what stands in a line",
        ),
        pytest.param(
            "<p>One   two\n\n three\N{NO-BREAK SPACE}\N{NO-BREAK SPACE}four\tfive"
            "\N{IDEOGRAPHIC SPACE}six</p>",
            "One two three four five six",
            id="white space, run together",
        ),
        pytest.param(
            "<p>One</p><p></p><div></div><br><br><br><p>Two</p>", "One\n\nTwo", id="many breaks"
        ),
        pytest.param("<h2> </h2><p>Words.</p>", "Words.", id="a heading without words"),
        pytest.param("<ul><li></li><li> </li><li>Item</li></ul>", "- Item", id="an empty item"),
        pytest.param(
            "<p>Run:</p><pre>\n  make  test\n\tdone\n\n\n  twice\n</pre><p>After.</p>",
            "Run:\n\n  make  test\n\tdone\n\n\n  twice\n\nAfter.",
            id="a pre's spaces and lines as they are",
        ),
        pytest.param(
            "<pre><b>bold</b>   <i>and</i>\nnext</pre>", "bold   and\nnext", id="tags in a pre"
        ),
    ],
)
def test_lines_are_made_as_markdown_writes_them(markup: str, text: str) -> None:
    assert text_of(markup) == text


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        pytest.param(
            "<table><tr><th>Part</th><th>Price</th></tr><tr><td>Saddle</td><td>40</td></tr>"
            "</table>",
            "Part | Price\nSaddle | 40",
            id="cells",
        ),
        pytest.param(
            "<table><tr><td></td><td>Saddle</td><td> </td><td>40</td></tr></table>",
            "Saddle | 40",
            id="cells without words",
        ),
        pytest.param(
            "<table><tr><td><div>1.</div></td><td><div></div></td><td><p>Saddle</p></td></tr>"
            "<tr><td>2.</td><td>Pedal</td></tr></table>",
            "1. | Saddle\n2. | Pedal",
            id="a row kept one line",
        ),
        pytest.param(
            "<p>Before.</p><table><tr><td>A</td></tr></table><p>After.</p>",
            "Before.\n\nA\n\nAfter.",
            id="a blank line around",
        ),
        pytest.param(
            "<table><tr><td>A</td><td>B</td></tr></table><p>Between.</p>"
            "<table><tr><td>C</td><td>D</td></tr></table>",
            "A | B\n\nBetween.\n\nC | D",
            id="a table after another begins as the first did",
        ),
        pytest.param(
            "<table><tr><td>A</td></tr></table><table><td>C</td><td>D</td></table>",
            "A\n\nC | D",
            id="a cell without a row, after another table",
        ),
    ],
)
def test_a_tables_rows_are_lines_with_their_cells_set_apart(markup: str, text: str) -> None:
    assert text_of(markup) == text


@pytest.mark.parametrize(
    "tag", ["p", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "table", "figure"]
)
def test_a_blank_line_stands_around_each_of_these(tag: str) -> None:
    text = text_of(f"Before.<{tag}>Inside.</{tag}>After.")
    assert text.split("\n") == ["Before.", "", text.split("\n")[2], "", "After."]
    assert text.split("\n")[2].endswith("Inside.")


@pytest.mark.parametrize("tag", ["li", "tr", "div", "section", "dt", "dd"])
def test_a_new_line_stands_around_each_of_these(tag: str) -> None:
    text = text_of(f"Before.<{tag}>Inside.</{tag}>After.")
    assert text.split("\n") == ["Before.", text.split("\n")[1], "After."]
    assert text.split("\n")[1].endswith("Inside.")


def test_a_line_ends_as_html_ends_one_however_the_page_wrote_it() -> None:
    assert text_of("<pre>one\r\ntwo\rthree\nfour</pre>") == "one\ntwo\nthree\nfour"


def test_entities_are_read_as_the_characters_they_name() -> None:
    page = "<p>Fish &amp; chips &lt;3 caf&eacute; &#x1F6B2; &#233;&nbsp;&nbsp;end</p>"
    assert text_of(page) == "Fish & chips <3 café \U0001f6b2 é end"


def test_end_tags_without_their_starts_raise_nothing() -> None:
    page = "</div></ul></ol></a></main></pre></li></td></tr></h2></title></script><p>Read.</p>"
    assert text_of(page) == "Read."


# --- Rule 6: the title ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("markup", "title"),
    [
        pytest.param(
            "<title>  Velora \n Cycles\N{NO-BREAK SPACE}</title>", "Velora Cycles", id="its words"
        ),
        pytest.param(
            f"<title>{'word ' * 100}</title>",
            ("word " * 100)[:TITLE_AT_MOST].strip(),
            id="cut",
        ),
        pytest.param("<title>First</title><title>Second</title>", "First", id="the first"),
        pytest.param("<svg><title>Drawn</title></svg><title>Page</title>", "Page", id="not drawn"),
        pytest.param("<p>No title.</p>", "", id="none"),
        pytest.param("<title>Caf&eacute;</title>", "Café", id="an entity"),
    ],
)
def test_the_title_is_the_first_titles_words(markup: str, title: str) -> None:
    page = html(markup)
    assert page.title == title
    assert len(page.title) <= TITLE_AT_MOST
    assert title not in page.text or not title


# --- Kinds ------------------------------------------------------------------------------


@pytest.mark.parametrize("media_type", ["text/html", "application/xhtml+xml"])
def test_html_is_read_as_html(media_type: str) -> None:
    page = page_of(b"<title>T</title><p>Words.</p>", media_type=media_type, charset=None)
    assert page == Page(title="T", text="Words.")


@pytest.mark.parametrize("media_type", ["text/plain", "text/csv", "application/json"])
def test_text_is_told_as_it_is_without_a_title(media_type: str) -> None:
    body = b'<p>As it is.</p>\r\n  {"a": 1}\n'
    page = page_of(body, media_type=media_type, charset=None)
    assert page == Page(title="", text='<p>As it is.</p>\r\n  {"a": 1}\n')


@pytest.mark.parametrize(
    "media_type", ["application/pdf", "image/png", "application/octet-stream", ""]
)
def test_any_other_kind_is_not_read(media_type: str) -> None:
    with pytest.raises(NotTextError):
        page_of(b"%PDF-1.4\n<p>words</p>", media_type=media_type, charset="utf-8")


# --- The charset ------------------------------------------------------------------------


BOM = "\N{ZERO WIDTH NO-BREAK SPACE}"
"""U+FEFF, the byte order mark."""

TURKISH = "Işık, güneş, çiçek, şöyle."
"""Words of letters that Windows-1254 writes in bytes of its own, and UTF-8 otherwise."""


def in_turkish(markup: str) -> bytes:
    return markup.format(TURKISH).encode("cp1254")


@pytest.mark.parametrize(
    ("body", "charset"),
    [
        pytest.param(in_turkish("<p>{}</p>"), "windows-1254", id="the answer's"),
        pytest.param(in_turkish('<meta charset="windows-1254"><p>{}</p>'), None, id="meta"),
        pytest.param(
            in_turkish(
                '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=windows-1254">'
                "<p>{}</p>"
            ),
            None,
            id="meta, http-equiv",
        ),
        pytest.param(
            in_turkish('<meta charset="koi8-r"><p>{}</p>'),
            "windows-1254",
            id="the answer's before the meta's",
        ),
        pytest.param(
            in_turkish('<meta charset="windows-1254"><p>{}</p>'),
            "utf-7",
            id="the meta's when the answer's isn't taken",
        ),
    ],
)
def test_html_is_decoded_by_the_charset_it_names(body: bytes, charset: str | None) -> None:
    assert page_of(body, media_type="text/html", charset=charset).text == TURKISH


@pytest.mark.parametrize(
    ("label", "body", "text"),
    [
        pytest.param("windows-874", "ภาษาไทย".encode("cp874"), "ภาษาไทย", id="the web's label"),
        pytest.param("x-mac-roman", "café".encode("mac-roman"), "café", id="another of them"),
        pytest.param(" Windows-1254 ", "ğüş".encode("cp1254"), "ğüş", id="as it was written"),
        pytest.param(
            "iso-8859-1", b"\x93quoted\x94 \x96 \x80", "“quoted” \N{EN DASH} €", id="latin 1"
        ),
        pytest.param("us-ascii", b"\x93quoted\x94", "“quoted”", id="ascii"),
        pytest.param("iso-8859-9", b"\x93\xfd\xf0\x94", "“ığ”", id="latin 5"),
    ],
)
def test_a_label_is_read_as_a_browser_reads_it(label: str, body: bytes, text: str) -> None:
    """The web's labels that Python doesn't know, and the three a browser reads by a
    larger codec, whose curly quotes the label's own reads as control characters."""
    assert page_of(b"<p>" + body + b"</p>", media_type="text/html", charset=label).text == text
    declared = b'<meta charset="' + label.strip().encode() + b'"><p>' + body + b"</p>"
    assert page_of(declared, media_type="text/html", charset=None).text == text


@pytest.mark.parametrize("label", ["utf-16", "UTF-16LE", "utf-16be"])
def test_a_meta_that_names_utf_16_is_not_believed(label: str) -> None:
    """A `<meta>` found as ASCII bytes stands in no page of UTF-16: read as UTF-8, as a
    browser reads it. The answer's own charset is believed."""
    body = f'<meta charset="{label}"><p>{TURKISH}</p>'.encode()
    assert page_of(body, media_type="text/html", charset=None).text == TURKISH
    in_utf_16 = f"<p>{TURKISH}</p>".encode("utf-16-le")
    assert page_of(in_utf_16, media_type="text/html", charset="utf-16le").text == TURKISH


def test_a_meta_past_the_bodys_first_bytes_is_not_read() -> None:
    late = in_turkish("<!--" + "x" * CHARSET_WITHIN + '--><meta charset="windows-1254"><p>{}</p>')
    assert page_of(late, media_type="text/html", charset=None).text != TURKISH


def test_text_that_isnt_html_reads_no_meta() -> None:
    body = in_turkish('<meta charset="windows-1254">{}')
    assert page_of(body, media_type="text/plain", charset=None).text == body.decode(
        "utf-8", "replace"
    )


def test_a_body_that_names_no_charset_is_read_as_utf_8() -> None:
    body = f"<p>{TURKISH}</p>".encode()
    assert page_of(body, media_type="text/html", charset=None).text == TURKISH


def test_bytes_that_are_no_utf_8_are_replaced() -> None:
    page = page_of(b"<p>caf\xe9 \xff ok</p>", media_type="text/html", charset=None)
    assert page.text == f"caf{MARK} {MARK} ok"


@pytest.mark.parametrize(
    ("body", "charset"),
    [
        pytest.param(codecs.BOM_UTF8 + b"<p>Words.</p>", None, id="UTF-8"),
        pytest.param(f"{BOM}<p>Words.</p>".encode("utf-16-le"), "utf-16le", id="UTF-16 LE"),
        pytest.param(f"{BOM}<p>Words.</p>".encode("utf-16-be"), "utf-16be", id="UTF-16 BE"),
        pytest.param("<p>Words.</p>".encode("utf-16"), "utf-16", id="UTF-16, its order"),
    ],
)
def test_a_byte_order_mark_is_left_out(body: bytes, charset: str | None) -> None:
    assert page_of(body, media_type="text/html", charset=charset).text == "Words."
    plain = page_of(body, media_type="text/plain", charset=charset).text
    assert not plain.startswith(BOM)


def test_the_charsets_taken_are_named_as_python_names_them() -> None:
    """Each is the name a lookup gives back: a label that names one of them is taken."""
    assert {codecs.lookup(name).name for name in CHARSETS} == CHARSETS
    for label in ("UTF-8", "latin1", "windows-1252", "Shift_JIS", "euc-kr", "utf-16le"):
        assert codecs.lookup(label).name in CHARSETS


HOSTILE = [
    pytest.param("punycode", id="punycode, which decodes for minutes"),
    pytest.param("idna", id="idna, which raises when told to replace"),
    pytest.param("undefined", id="undefined, which always raises"),
    pytest.param("unicode_escape", id="unicode_escape, which reads escapes"),
    pytest.param("utf-7", id="utf-7, which reads + as something else"),
    pytest.param("zlib", id="zlib, no text's"),
    pytest.param("hex", id="hex, no text's"),
    pytest.param("x" * 10_000, id="a name of 10,000 characters"),
    pytest.param("utf\x00-8", id="a name with a U+0000"),
    pytest.param("", id="an empty one"),
]
"""Charsets a page may name that are none of `CHARSETS`."""

ESCAPED = "<p>Café +AGE- \\u0041 \\x41 61 xn--caf-dma ç</p>" * 200
"""A few kilobytes that each of the codecs above reads otherwise than UTF-8 does, or
can't read."""


@pytest.mark.parametrize("charset", HOSTILE)
def test_a_charset_outside_the_list_is_never_decoded_by_its_codec(charset: str) -> None:
    """Read as UTF-8, whether the answer names it, a `<meta>` does, or text that isn't
    HTML is said to be in it."""
    body = ESCAPED.encode()
    as_utf_8 = within(lambda: page_of(body, media_type="text/html", charset=None))

    assert within(lambda: page_of(body, media_type="text/html", charset=charset)) == as_utf_8
    named = f'<meta charset="{charset[:900]}">'.encode() + body
    assert within(lambda: page_of(named, media_type="text/html", charset=None)).text == (
        as_utf_8.text
    )
    plain = within(lambda: page_of(body, media_type="text/plain", charset=charset))
    assert plain.text == ESCAPED


# --- What can't be stored ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "charset", "marks"),
    [
        pytest.param(b"<title>A\x00B</title><p>C\x00D</p>", None, 1, id="a U+0000"),
        pytest.param(b"<title>A&#0;B</title><p>C&#0;D</p>", None, 1, id="a U+0000 by number"),
        pytest.param(
            b"<title>A&#xD800;B</title><p>C&#xDFFF;D</p>", None, 1, id="half a pair by number"
        ),
        # Three bytes that are no UTF-8, each replaced.
        pytest.param(
            b"<title>A\xed\xa0\x80B</title><p>C\xed\xbf\xbfD</p>",
            None,
            3,
            id="half a pair in UTF-8",
        ),
        pytest.param(
            "<title>A".encode("utf-16-le")
            + b"\x00\xd8"
            + "B</title><p>C".encode("utf-16-le")
            + b"\x00\xdc"
            + "D</p>".encode("utf-16-le"),
            "utf-16le",
            1,
            id="half a pair in UTF-16",
        ),
    ],
)
def test_what_cant_be_stored_is_made_storable_in_the_text_and_the_title(
    body: bytes, charset: str | None, marks: int
) -> None:
    page = page_of(body, media_type="text/html", charset=charset)
    assert page.title == f"A{MARK * marks}B"
    assert page.text == f"C{MARK * marks}D"


def test_what_cant_be_stored_is_made_storable_in_text_that_isnt_html() -> None:
    page = page_of(b"A\x00B", media_type="text/plain", charset=None)
    assert page.text == f"A{MARK}B"


# --- Pages made to be slow --------------------------------------------------------------


@pytest.mark.parametrize(
    ("markup", "text"),
    [
        pytest.param("<ul><li>" * 10_000 + "words", "- words", id="10,000 nested lists"),
        pytest.param("<div>" * 10_000 + "words", "words", id="10,000 open divisions"),
        pytest.param("<" * PIECES_AT_MOST, "<" * PIECES_AT_MOST, id="as many < as are read"),
        pytest.param("<p>a</p><!--" + "x" * 100_000, "a", id="a comment that never closes"),
        pytest.param(
            '<p>a</p><p class="' + "x" * 100_000, "a", id="an attribute that never closes"
        ),
    ],
)
def test_a_page_made_to_be_slow_is_read_within_seconds(markup: str, text: str) -> None:
    assert within(lambda: text_of(markup)) == text


# --- What a page costs ------------------------------------------------------------------


COSTS_AT_MOST = 100_000_000
"""How many bytes the making of a page's text takes at the most, whatever the page: the
API's container has 512 MB."""


def cost_of(before: str, unit: str, after: str, size: int) -> tuple[int, str | None]:
    """How many bytes the making of a page's text took at its most, for a page of about
    `size` bytes, `unit` over and over between `before` and `after`; and the text, `None`
    for a page too large to read."""
    body = (before + unit * (size // len(unit.encode())) + after).encode()
    text = None
    tracemalloc.start()
    try:
        text = page_of(body, media_type="text/html", charset="utf-8").text
    except pages.TooLargeError:
        pass
    finally:
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    return peak, text


@pytest.mark.parametrize(
    ("before", "after", "text"),
    [
        pytest.param("<main>Words<a", "> go on.", "Words go on.", id="a start tag"),
        pytest.param("<main>Words<b></b", "> go on.", "Words go on.", id="an end tag"),
        pytest.param("<main>Words<a", "", "Words", id="a start tag that never ends"),
        pytest.param('<main>Words<b></b c=">"', "", "Words", id="an end tag that never ends"),
    ],
)
def test_a_tag_of_half_a_million_attributes_costs_little(
    before: str, after: str, text: str
) -> None:
    """The parser's look at where a tag ends costs as much as its attributes do: so an
    end tag, whose attributes nobody reads, does too, and a tag that never ends."""
    peak, read = cost_of(before, " b", after, 1_000_000)
    assert peak < COSTS_AT_MOST
    assert read == text


@pytest.mark.parametrize(
    ("before", "unit", "size"),
    [
        pytest.param("<main><pre>", "<", 1_000_000, id="< in a pre"),
        pytest.param("<main><p>", "&a", 5_000_000, id="names of characters"),
    ],
)
def test_a_page_of_a_million_pieces_or_more_costs_little_and_is_too_large(
    before: str, unit: str, size: int
) -> None:
    peak, read = cost_of(before, unit, "", size)
    assert peak < COSTS_AT_MOST
    assert read is None


@pytest.mark.parametrize(
    ("before", "unit", "after", "text"),
    [
        pytest.param("<main><p>", "ab\n", "end", "ab " * 1_666_666 + "end", id="a line each"),
        pytest.param("<main><p>", "ab ", "<b> </b>end", "ab " * 1_666_666 + "end", id="a gap"),
        pytest.param("<main><p>", "ab\x00", "", f"ab{MARK}" * 1_666_666, id="U+0000 between"),
        pytest.param("<title>", "ab\n", "</title>", "\N{BICYCLE}", id="in the title"),
    ],
)
def test_a_page_of_five_megabytes_of_short_words_costs_little(
    before: str, unit: str, after: str, text: str
) -> None:
    """However they are set apart."""
    peak, read = cost_of(f"\N{BICYCLE}{before}", unit, after, 5_000_000)
    assert peak < COSTS_AT_MOST
    # Apart from the `assert`, which would write out how two texts of millions differ.
    as_written = read == text
    assert as_written


def test_a_page_whose_every_piece_is_as_wide_as_can_be_costs_no_more() -> None:
    """The dearest page there is: a character outside the first 65,536 in every piece makes
    each of a string's characters take four bytes, in the page, in its pieces and in its
    text, which must not all be held at once. A quarter of a page, for a quarter of the
    cost: a whole one takes seconds to trace."""
    peak, _ = cost_of("<main>", "<b> \N{BICYCLE}abcdefghijk ", "", 1_250_000)
    assert peak < COSTS_AT_MOST / 4


def test_white_space_that_a_long_text_is_cut_in_runs_together_all_the_same() -> None:
    word = "a" * (pages.RUN_AT_ONCE - 1)
    assert text_of(f"<p>{word} \n b</p>") == f"{word} b"


@pytest.mark.parametrize(
    ("before", "unit", "most", "said"),
    [
        pytest.param("", "<", PIECES_AT_MOST, "<", id="words"),
        pytest.param("", "<br>", PIECES_AT_MOST, "", id="breaks"),
        pytest.param("<pre>", "<", PIECES_AT_MOST - 1, "<", id="a pre, whose start is a break"),
        pytest.param("", "&amp;", PIECES_AT_MOST, "&", id="characters by their names"),
    ],
)
def test_a_page_of_as_many_pieces_as_are_read_is_read_and_one_more_is_too_large(
    before: str, unit: str, most: int, said: str
) -> None:
    as_written = text_of(before + unit * most) == said * most
    assert as_written
    with pytest.raises(pages.TooLargeError):
        text_of(before + unit * (most + 1))


def test_a_page_is_too_large_as_soon_as_it_has_too_many_pieces() -> None:
    """Not at its end: this one's are a list of links, which is left out at its own."""
    item = "<li><a href='/'>x</a></li>"  # four: a break, the item's mark, a word, a break
    assert text_of(f"<p>Words</p><ul>{item * 62_000}</ul>") == "Words"
    with pytest.raises(pages.TooLargeError):
        text_of(f"<p>Words</p><ul>{item * 63_000}</ul>")


# --- A long tag -------------------------------------------------------------------------


def of_length(before: str, after: str, length: int) -> str:
    """A tag of `length` characters, `a` over and over between `before` and `after`."""
    return before + "a" * (length - len(before) - len(after)) + after


@pytest.mark.parametrize("quote", ['"', "'", ""])
def test_a_page_around_a_picture_written_into_its_tag_is_read_whole(quote: str) -> None:
    picture = of_length(f"<img src={quote}data:image/png;base64,", f"{quote} alt='1 > 0'>", 200_000)
    page = f"<title>Saddles</title><main><p>{LONG}</p><p>Before {picture}after.</p></main>"
    assert html(page) == Page(title="Saddles", text=f"{LONG.strip()}\n\nBefore after.")


def test_a_tag_is_read_up_to_its_bound_and_passed_over_past_it() -> None:
    """Its attributes say that it is hidden, or nothing does."""
    for length, text in ((TAG_AT_MOST, "After."), (TAG_AT_MOST + 1, "Inside.\n\nAfter.")):
        opened = of_length('<div class="', '" hidden>', length)
        assert text_of(f"{opened}<p>Inside.</p></div><p>After.</p>") == text


def test_an_end_tag_is_read_up_to_its_bound_and_passed_over_past_it() -> None:
    for length, text in ((TAG_AT_MOST, "After."), (TAG_AT_MOST + 1, "")):
        ended = of_length('</svg class="', '">', length)
        assert text_of(f"<svg>Drawn.{ended}<p>After.</p>") == text


@pytest.mark.parametrize("tag", ["script", "style", "SCRIPT"])
def test_code_after_a_tag_passed_over_is_still_never_read(tag: str) -> None:
    opened = of_length(f'<{tag} data-made="', '">', TAG_AT_MOST + 1)
    code = f"write('<{tag}><p>Unseen.</p>'); if (a<b) {{ go() }}"
    assert text_of(f"<p>Before.</p>{opened}{code}</{tag}><p>After.</p>") == "Before.\n\nAfter."


def test_a_tag_passed_over_that_ends_itself_opens_nothing() -> None:
    script = of_length('<script src="data:', '"/>', TAG_AT_MOST + 1)
    assert text_of(f"<p>Before.</p>{script}<p>After.</p>") == "Before.\n\nAfter."


@settings(deadline=None)
@given(
    inside=st.text(alphabet="ab=\"'/> \n\t<", max_size=40),
    opening=st.sampled_from(["<a", "</a"]),
)
@example(inside=' b= "x>y', opening="<a")
@example(inside=' b"="x>y">', opening="</a")
def test_a_tag_ends_where_the_parser_says(inside: str, opening: str) -> None:
    """`_TAG` stands in for the parser's own look at where a tag ends: one that ended
    elsewhere would have a tag's end read as text, or text taken for the tag's."""
    parser = HTMLParser()
    parser.rawdata = markup = opening + inside
    start = opening == "<a"
    ends = parser.check_for_whole_start_tag(0) if start else parser.parse_endtag(0)
    assert pages._end_of_tag(markup, 0) == ends


# --- Whatever comes ---------------------------------------------------------------------


TAGS = [
    "html", "head", "body", "title", "p", "div", "span", "b", "a", "ul", "ol", "li", "main",
    "article", "header", "nav", "footer", "aside", "form", "script", "style", "pre", "table",
    "tr", "td", "th", "h1", "h3", "h6", "br", "hr", "img", "meta", "svg", "template",
    "noscript", "iframe", "textarea", "plaintext", "section", "dt", "dd", "button", "select",
]  # fmt: skip
ATTRIBUTES = [
    "", "", " hidden", ' aria-hidden="true"', ' role="main"', ' role="navigation"',
    ' href="/x"', ' charset="koi8-r"', ' charset="punycode"', ' class="a b"', ' a="',
    " b='x", " c=d", "/",
]  # fmt: skip
PIECES = [
    "<!--", "-->", "<![CDATA[", "]]>", "<!DOCTYPE html>", "<?xml?>", "&amp;", "&#0;",
    "&#xD800;", "&#x110000;", "&", "&nbsp;", "<", ">", "</", "<!", "\x00", " ", "\n", "\r",
    "\t", "\N{NO-BREAK SPACE}", "words", "Işık", "\N{RIGHT-TO-LEFT OVERRIDE}", BOM,
]  # fmt: skip
FRAGMENTS = st.one_of(
    st.builds("<{}{}>".format, st.sampled_from(TAGS), st.sampled_from(ATTRIBUTES)),
    st.builds("</{}>".format, st.sampled_from(TAGS)),
    st.sampled_from(PIECES),
    st.text(max_size=12),
)
MARKUP = st.lists(FRAGMENTS, max_size=60).map("".join)
"""Nearly right HTML: real tags, half-closed ones, the tags the rules name, and the
markup the parser reads apart, in any order."""

BODIES = st.one_of(
    MARKUP.map(lambda markup: markup.encode("utf-8", "surrogatepass")),
    MARKUP.map(lambda markup: markup.encode("utf-16-le", "surrogatepass")),
    st.binary(max_size=300),
)
MEDIA_TYPES = st.sampled_from(
    ["text/html", "application/xhtml+xml", "text/plain", "application/json", "image/png", ""]
)
LABELS = st.one_of(
    st.none(),
    st.sampled_from(["utf-8", "utf-16", "utf-16le", "windows-1254", "shift_jis", "iso2022_jp"]),
    st.sampled_from([each.values[0] for each in HOSTILE]),
    st.text(max_size=20),
)
READ = frozenset({"text/html", "application/xhtml+xml", "text/plain", "application/json"})


@settings(deadline=None)
@given(body=BODIES, media_type=MEDIA_TYPES, charset=LABELS)
@example(body=b"<title>\x00\xed\xa0\x80", media_type="text/html", charset=None)
@example(body=b'<meta charset="punycode"><p>a', media_type="text/html", charset="idna")
@example(body=b"<ul><li><a>x</a>" * 40 + b"</ul>" * 50, media_type="text/html", charset=None)
@example(body=b"<pre>\n\n<td>x<td>y</pre>", media_type="text/html", charset="utf-7")
def test_whatever_comes_it_ends_in_a_page_that_can_be_stored_or_in_its_kind(
    body: bytes, media_type: str, charset: str | None
) -> None:
    """For any bytes, any media type and any charset: a page whose title and text
    `storable` leaves as they are, the title no longer than its bound, or for a kind
    that isn't read its own error, and nothing else."""
    try:
        page = within(lambda: page_of(body, media_type=media_type, charset=charset))
    except NotTextError:
        assert media_type not in READ
        return
    assert media_type in READ
    assert storable(page.title) == page.title
    assert storable(page.text) == page.text
    assert len(page.title) <= TITLE_AT_MOST
