"""The reading of a document (`actio.knowledge.reading`): a file read in a process of its
own and cut into passages.

The readers are tested through the real child, the command the worker starts, with files
each test writes itself, of fictional words: a PDF written by hand, whose font is named
and not embedded, and a Word file's archive made with `zipfile`. No file made by another
program is here: a PDF a browser prints embeds a system font, and a Word file a library
writes carries its template. What the parent does with a child that sleeps, dies,
answers rubbish or writes without end is tested with stand-ins, scripts of the test's
own that `read` starts in the child's place. The cut, a pure function, is tested on its
own, and by a property. Every read has a time limit, so that a broken child fails its
test instead of hanging the run.
"""

import asyncio
import errno
import io
import json
import os
import signal
import subprocess
import sys
import unicodedata
import zipfile
from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from actio.core.text import MARK
from actio.knowledge import reading
from actio.knowledge.models import Kind
from actio.knowledge.reading import (
    ADDRESS_SPACE_AT_MOST,
    ENDS_ITSELF_AFTER_S,
    HEADING_MAX,
    PASSAGE_MAX,
    PASSAGES_AT_MOST,
    READ_WITHIN_S,
    Block,
    Heading,
    NotReadError,
    Passage,
)

pytestmark = pytest.mark.anyio

PATIENCE_S = 30.0
"""How long a test waits for a reading. A file here takes a fraction of a second; this
only keeps a broken child from hanging the run."""


async def passages_of(content: bytes, kind: Kind, name: str = "manual", **more: Any) -> Any:
    """The passages `read` gives `content`, with a time limit."""
    async with asyncio.timeout(PATIENCE_S):
        return await reading.read(content, kind=kind, name=name, **more)


async def reason_for(content: bytes, kind: Kind, name: str = "manual", **more: Any) -> str:
    """Why `read` refuses `content`: the reason it raises."""
    with pytest.raises(NotReadError) as refused:
        await passages_of(content, kind, name, **more)
    return refused.value.reason


# --- Files written by hand -------------------------------------------------------------

GLYPHS = {
    "ğ": (0x80, "gbreve"),
    "ş": (0x81, "scedilla"),
    "ı": (0x82, "dotlessi"),
    "İ": (0x83, "Idotaccent"),
    "Ğ": (0x84, "Gbreve"),
    "Ş": (0x85, "Scedilla"),
}
"""The Turkish letters Windows' Latin-1 lacks, each at a code of its own, which the
font's encoding names by the glyph a PDF reader knows it by."""


def _shown(line: str) -> bytes:
    """`line` as a PDF string's bytes, in the pages' encoding, its brackets escaped."""
    written = b"".join(bytes([GLYPHS[c][0]]) if c in GLYPHS else c.encode("cp1252") for c in line)
    return written.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def a_pdf(*pages: Sequence[str], locked: bool = False) -> bytes:
    """A PDF written by hand, whose pages each hold these lines, one under the other, in
    Helvetica, which every reader has, so that no font is embedded. `locked`: one that
    says it is encrypted, with strings no password matches."""
    differences = " ".join(f"{code} /{glyph}" for code, glyph in GLYPHS.values())
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # the pages' list, once their numbers are known
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Type /Encoding"
        b" /BaseEncoding /WinAnsiEncoding /Differences [" + differences.encode() + b"] >> >>",
    ]
    kids = []
    for lines in pages:
        shown = b"BT /F1 10 Tf 40 800 Td 12 TL "
        shown += b"".join(b"(" + _shown(line) + b") Tj T* " for line in lines) + b"ET"
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(shown), shown))
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources"
            b" << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % len(objects)
        )
        kids.append(len(objects))
    listed = b" ".join(b"%d 0 R" % kid for kid in kids)
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (listed, len(kids))
    trailer = b"/Root 1 0 R"
    if locked:
        objects.append(
            b"<< /Filter /Standard /V 1 /R 2 /P -44 /O <%s> /U <%s> >>" % (b"11" * 32, b"22" * 32)
        )
        trailer += b" /Encrypt %d 0 R /ID [<%s> <%s>]" % (len(objects), b"ab" * 16, b"ab" * 16)
    written = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(written))
        written += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = len(written)
    written += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    written += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    written += b"trailer\n<< /Size %d %s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        trailer,
        table,
    )
    return bytes(written)


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NAMESPACES = (
    f'xmlns:w="{W}"'
    ' xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
    ' xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
    ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    ' xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
    ' xmlns:v="urn:schemas-microsoft-com:vml"'
    ' mc:Ignorable="wps"'
)

STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}">'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "</w:style>"
    # The ids a Turkish Word writes, and the names, which are English in every Word.
    '<w:style w:type="paragraph" w:styleId="KonuBal"><w:name w:val="Title"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Balk1"><w:name w:val="heading 1"/>'
    '<w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Balk2"><w:name w:val="heading 2"/></w:style>'
    '<w:style w:type="character" w:styleId="Balk1Char"><w:name w:val="heading 1"/></w:style>'
    # A style of the writer's own, a heading by its outline level alone.
    '<w:style w:type="paragraph" w:styleId="Ozel"><w:name w:val="Bolum"/>'
    '<w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>'
    "</w:styles>"
)


def run(text: str, *, preserved: bool = False) -> str:
    """A run of `text`."""
    space = ' xml:space="preserve"' if preserved else ""
    return f"<w:r><w:t{space}>{text}</w:t></w:r>"


def paragraph(*runs: str, style: str | None = None, properties: str = "") -> str:
    """A paragraph of these runs, of `style`, with more of its own `properties`."""
    styled = "" if style is None else f'<w:pStyle w:val="{style}"/>'
    return f"<w:p><w:pPr>{styled}{properties}</w:pPr>{''.join(runs)}</w:p>"


def a_word_file(
    body: str,
    *,
    styles: str | None = STYLES,
    declared: str = "",
    parts: dict[str, str] | None = None,
) -> bytes:
    """A Word file's archive, made here, its document's body `body`, after a document
    type `declared`, if any. `parts` replaces or adds parts by their names."""
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>{declared}'
        f"<w:document {NAMESPACES}><w:body>{body}</w:body></w:document>"
    )
    written = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
        ),
        "word/document.xml": document,
    }
    if styles is not None:
        written["word/styles.xml"] = styles
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as made:
        for name, part in (written | (parts or {})).items():
            made.writestr(name, part)
    return archive.getvalue()


TEXT_BOX = "Zincir ayda bir yağlanır."
"""A text box's words, which Word writes twice: once for whoever reads text boxes, and
again for whoever doesn't."""

BOXED = (
    "<w:r><mc:AlternateContent>"
    '<mc:Choice Requires="wps"><w:drawing><wp:anchor><a:graphic><a:graphicData>'
    f"<wps:wsp><wps:txbx><w:txbxContent>{paragraph(run(TEXT_BOX))}</w:txbxContent>"
    "</wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>"
    "<mc:Fallback><w:pict><v:textbox><w:txbxContent>"
    f"{paragraph(run(TEXT_BOX))}</w:txbxContent></v:textbox></w:pict></mc:Fallback>"
    "</mc:AlternateContent></w:r>"
)

WARRANTY = "".join(
    [
        paragraph(run("Velora Cycles"), style="KonuBal"),
        paragraph(run("Garanti"), style="Balk1"),
        # Tab stops in its properties, which are no tab of its text.
        paragraph(
            run("Çerçeve") + "<w:r><w:tab/></w:r>" + run("on yıl"),
            "<w:r><w:br/></w:r>",
            run("Parçalar") + "<w:r><w:tab/></w:r>" + run("iki yıl"),
            properties='<w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs>',
        ),
        paragraph(run("İade"), style="Balk2"),
        paragraph(
            run("Kullanılmamış ürünler ", preserved=True),
            '<w:del w:id="1" w:author="Velora"><w:r><w:delText>asla </w:delText></w:r></w:del>',
            run("30 gün içinde iade edilir."),
        ),
        "<w:tbl>"
        "<w:tr><w:tc>"
        + paragraph(run("Model"))
        + "</w:tc><w:tc>"
        + paragraph(run("Ağırlık"))
        + "</w:tc></w:tr>"
        "<w:tr><w:tc>"
        + paragraph(run("Tern 3"))
        + paragraph(run("şehir"))
        + "</w:tc><w:tc><w:tbl><w:tr><w:tc>"
        + paragraph(run("12,4 kg"))
        + "</w:tc></w:tr></w:tbl></w:tc></w:tr>"
        "</w:tbl>",
        paragraph(run("Bakım"), BOXED),
        paragraph(run("Bir başlık"), properties='<w:outlineLvl w:val="0"/>'),
        paragraph(run("Özel bölüm"), style="Ozel"),
        paragraph(run("Son.")),
    ]
)
"""A Velora Cycles warranty: a title, headings two levels deep by styles whose ids aren't
English, a tab and a line break, deleted text, a table with a table in a cell, a text
box written twice, and headings by an outline level, the paragraph's and the style's."""


# --- A PDF, through the real child ------------------------------------------------------


def page_of(word: str) -> list[str]:
    """Forty lines of a page, about 800 characters in all, each ending in `word`."""
    return [f"Velora Cycles {line:02} {word}" for line in range(40)]


async def test_a_pdf_is_read_page_by_page_and_each_passage_says_its_first_page() -> None:
    """In Turkish letters too, which the font names by their glyphs. The third page is
    blank, and gives no passage. A page is about 840 characters, and two don't fit in a
    passage: each ends at the paragraph break a page's end is."""
    pages = [page_of("ğış"), page_of("İĞŞ"), [], page_of("şehir, ağaç")]

    read = await passages_of(a_pdf(*pages), "pdf")

    assert [(passage.position, passage.page, passage.heading) for passage in read] == [
        (0, 1, None),
        (1, 2, None),
        (2, 4, None),
    ]
    assert [passage.text for passage in read] == ["\n".join(page) for page in pages if page]


async def test_a_word_broken_across_two_lines_is_one_again_and_control_characters_go() -> None:
    """PDFium writes U+0002 where a hyphen at a line's end broke a word, in place of the
    two: taken out, the halves are joined. Its lines are ended by `\\r\\n`, which become
    line breaks; another control character is taken out."""
    pdf = a_pdf(["The saddle clamp of the transduc-", "tion arm takes 5 Nm.", "Velora\x01Cycles"])

    [read] = await passages_of(pdf, "pdf")

    assert read.text == "The saddle clamp of the transduction arm takes 5 Nm.\nVeloraCycles"


async def test_a_pdf_that_needs_a_password_is_locked() -> None:
    assert await reason_for(a_pdf(["Velora Cycles: dealer prices"], locked=True), "pdf") == (
        "locked"
    )


@pytest.mark.parametrize(
    "content",
    [
        b"%PDF-1.7\n" + bytes(range(256)) * 40,
        a_pdf(["Velora Cycles"])[:200],
        a_pdf(),
    ],
    ids=["a PDF in its first line alone", "one cut off", "one without pages"],
)
async def test_a_pdf_that_cant_be_read_is_unreadable(content: bytes) -> None:
    assert await reason_for(content, "pdf") == "unreadable"


async def test_a_pdf_of_blank_pages_has_no_text() -> None:
    """As a scan is, whose pages are pictures: read, and nothing to cut."""
    assert await reason_for(a_pdf([], [], ["   "]), "pdf") == "no_text"


# --- A Word file, through the real child ------------------------------------------------


async def test_a_word_files_paragraphs_headings_tables_and_text_boxes_are_read() -> None:
    """Every heading level replaces those of its level and deeper: the title is level 1,
    so the first `heading 1` takes its place. The text box is read once, the deleted
    text not at all, and the tab stops of a paragraph's properties are no tab."""
    read = await passages_of(a_word_file(WARRANTY), "docx")

    assert read == [
        Passage(0, None, "Garanti", "Çerçeve on yıl\nParçalar iki yıl"),
        Passage(
            1,
            None,
            "Garanti > İade",
            "Kullanılmamış ürünler 30 gün içinde iade edilir.\n\n"
            "Model | Ağırlık\nTern 3 şehir | 12,4 kg\n\n"
            f"Bakım\n{TEXT_BOX}",
        ),
        Passage(2, None, "Bir başlık > Özel bölüm", "Son."),
    ]


async def test_a_word_file_without_styles_has_headings_by_their_outline_level_alone() -> None:
    """Its paragraphs name a style that isn't there: they are no headings by it."""
    body = paragraph(run("Garanti"), style="Balk1")
    body += paragraph(run("Bakım"), properties='<w:outlineLvl w:val="1"/>')
    body += paragraph(run("Zincir ayda bir yağlanır."))

    assert await passages_of(a_word_file(body, styles=None), "docx") == [
        Passage(0, None, None, "Garanti"),
        Passage(1, None, "Bakım", "Zincir ayda bir yağlanır."),
    ]


GROWS = (
    '<!DOCTYPE w:document [<!ENTITY a "Velora Velora Velora">'
    '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
)
"""A document type with an entity that grows, as entities are smuggled in."""


@pytest.mark.parametrize(
    "content",
    [
        a_word_file(paragraph(run("&b;")), declared=GROWS),
        a_word_file(paragraph(run("Velora")), declared="<!DOCTYPE w:document>"),
        a_word_file("", parts={"word/document.xml": "<w:document><w:body><w:p>"}),
        a_word_file(paragraph(run("Velora")), parts={"word/styles.xml": "<w:styles"}),
        b"PK\x03\x04[Content_Types].xml word/document.xml" + bytes(range(256)),
    ],
    ids=[
        "a document type with an entity",
        "a document type alone",
        "a document whose XML is broken",
        "styles whose XML is broken",
        "no archive",
    ],
)
async def test_a_word_file_that_cant_be_read_is_unreadable(content: bytes) -> None:
    assert await reason_for(content, "docx") == "unreadable"


async def test_an_archive_without_a_word_document_is_unreadable() -> None:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as made:
        made.writestr("[Content_Types].xml", "<Types/>")
        made.writestr("word/styles.xml", STYLES)

    assert await reason_for(archive.getvalue(), "docx") == "unreadable"


async def test_a_word_file_of_empty_paragraphs_has_no_text() -> None:
    body = paragraph(run("  ")) + paragraph() + paragraph(run("Garanti"), style="Balk1")

    assert await reason_for(a_word_file(body), "docx") == "no_text"


# --- A text, through the real child -------------------------------------------------------

MANUAL = "\n".join(
    [
        "Velora Cycles: the manual.",
        "",
        "# Saddle #",
        "The clamp takes 5 Nm.",
        "   ## Clamp ##",
        "Turn it slowly.",
        "```sh",
        "# not a heading: a comment of a script",
        "```",
        "~~~~",
        "## nor this",
        "~~~",
        "~~~~",
        "#No space, no heading.",
        "####### Seven, no heading.",
        "# Chain",
        "",
        "Oil it monthly.",
    ]
).encode()


@pytest.mark.parametrize("name", ["manual.md", "MANUAL.MD", "manual.Markdown"])
async def test_a_markdown_files_atx_headings_are_headings_but_in_a_fenced_block(
    name: str,
) -> None:
    """Up to three spaces before, a space after, and the closing `#`s taken off. A
    heading's line is no part of the text."""
    read = await passages_of(b"\xef\xbb\xbf" + MANUAL, "text", name)

    assert read == [
        Passage(0, None, None, "Velora Cycles: the manual."),
        Passage(1, None, "Saddle", "The clamp takes 5 Nm."),
        Passage(
            2,
            None,
            "Saddle > Clamp",
            "Turn it slowly.\n```sh\n# not a heading: a comment of a script\n```\n~~~~\n"
            "## nor this\n~~~\n~~~~\n#No space, no heading.\n####### Seven, no heading.",
        ),
        Passage(3, None, "Chain", "Oil it monthly."),
    ]


@pytest.mark.parametrize("name", ["manual.txt", "manual", "manual.md.txt"])
async def test_the_same_bytes_under_another_name_have_no_headings(name: str) -> None:
    """The kind is told by the bytes; the name says how headings are found. A byte-order
    mark is no text, and blank lines part paragraphs."""
    read = await passages_of(b"\xef\xbb\xbf" + MANUAL, "text", name)

    assert [(passage.heading, passage.text[:30]) for passage in read] == [
        (None, "Velora Cycles: the manual.\n\n# ")
    ]
    assert read[0].text.endswith(
        "#No space, no heading.\n####### Seven, no heading.\n# Chain\n\nOil it monthly."
    )


async def test_a_text_of_white_space_alone_has_no_text() -> None:
    assert await reason_for(b" \n\t\r\n \n", "text") == "no_text"


# --- Too long, through the real child ----------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "content"),
    [
        ("text", b"a" * 101),
        ("text", "ç".encode() * 101),
        ("docx", a_word_file(paragraph(run("a" * 59)) + paragraph(run("b" * 40)))),
        ("pdf", a_pdf(["a" * 60], ["b" * 60])),
        # A line of 101 letters would leave the page, which PDFium doesn't read: two
        # lines, 98 and 1 letters and the `\r\n` between them.
        ("pdf", a_pdf(["a" * 98, "b"])),
    ],
    ids=[
        "a text",
        "a text of two bytes a character",
        "a Word file, with its two paragraphs' ends",
        "a PDF of two pages",
        "a PDF of two lines",
    ],
)
async def test_a_document_of_more_text_than_is_read_is_too_long_whole(
    kind: Kind, content: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bound is the parent's, which the child is told: 100 characters here, where it
    is 2,000,000. Each is one character past it."""
    monkeypatch.setattr(reading, "TEXT_AT_MOST", 100)

    assert await reason_for(content, kind) == "too_long"


@pytest.mark.parametrize(
    ("kind", "content"),
    [
        ("text", b"a" * 100),
        ("text", "ç".encode() * 100),
        ("docx", a_word_file(paragraph(run("a" * 59)) + paragraph(run("b" * 39)))),
        ("pdf", a_pdf(["a" * 100])),
    ],
    ids=[
        "a text",
        "a text of two bytes a character",
        "a Word file, with its two paragraphs' ends",
        "a PDF of one line, as PDFium gives it",
    ],
)
async def test_a_document_of_as_much_text_as_is_read_is_read(
    kind: Kind, content: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reading, "TEXT_AT_MOST", 100)

    assert len(await passages_of(content, kind)) == 1


EMPTY_CELLS = "<w:tbl><w:tr>" + "<w:tc/>" * 100 + "</w:tr></w:tbl>"


@pytest.mark.parametrize(
    "body",
    [
        paragraph() * 101,
        paragraph("<w:r>" + "<w:tab/>" * 100 + "</w:r>"),
        paragraph("<w:r>" + "<w:br/>" * 50 + "<w:cr/>" * 50 + "</w:r>"),
        EMPTY_CELLS,
    ],
    ids=["empty paragraphs", "tabs", "line breaks", "empty cells and their row"],
)
async def test_a_word_files_markup_without_text_is_counted_and_too_long_past_the_bound(
    body: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each tab, line break, paragraph's end, cell and row counts one character, as the
    text's own do: 101 here, of a bound of 100. So paragraphs, tabs or cells without end
    stop at the bound. Markup of other kinds isn't counted."""
    monkeypatch.setattr(reading, "TEXT_AT_MOST", 100)

    assert await reason_for(a_word_file(body), "docx") == "too_long"


@pytest.mark.parametrize(
    "body",
    [
        paragraph() * 100,
        paragraph("<w:r>" + "<w:tab/>" * 99 + "</w:r>"),
        "<w:tbl><w:tr>" + "<w:tc/>" * 99 + "</w:tr></w:tbl>",
    ],
    ids=["empty paragraphs", "tabs", "empty cells and their row"],
)
async def test_a_word_files_markup_without_text_within_the_bound_has_no_text(
    body: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """100 characters of markup, of a bound of 100: read, and nothing came of it."""
    monkeypatch.setattr(reading, "TEXT_AT_MOST", 100)

    assert await reason_for(a_word_file(body), "docx") == "no_text"


def test_what_is_empty_adds_no_block_to_what_a_reading_holds() -> None:
    """A paragraph without text, and a PDF's page without text: the cut would drop an
    empty block all the same, but a file may hold a million of them, and the child
    would hold each until then."""
    spaces = paragraph(run("  "))
    word = a_word_file(paragraph() * 100 + spaces + paragraph(run("Velora")))

    assert reading._read_word(word, 1_000) == [Block("Velora")]
    assert reading._read_pdf(a_pdf([], ["Velora"], []), 1_000) == [Block("Velora", page=2)]


def headed(sections: int) -> bytes:
    """A Markdown file of `sections` headings, each with a line under it: a passage
    each."""
    return "".join(
        f"# Section {number}\n\nLine {number}.\n\n" for number in range(sections)
    ).encode()


async def test_a_document_of_more_passages_than_are_kept_is_too_long_whole() -> None:
    """10,001 passages, about 300 kB of Markdown: the bound is never made small, since
    it costs little to reach."""
    assert len(headed(reading.PASSAGES_AT_MOST + 1)) < 400_000

    assert await reason_for(headed(reading.PASSAGES_AT_MOST + 1), "text", "manual.md") == (
        "too_long"
    )


async def test_a_document_of_as_many_passages_as_are_kept_is_read() -> None:
    read = await passages_of(headed(reading.PASSAGES_AT_MOST), "text", "manual.md")

    assert len(read) == reading.PASSAGES_AT_MOST == 10_000
    assert (read[-1].position, read[-1].heading, read[-1].text) == (
        9_999,
        "Section 9999",
        "Line 9999.",
    )


def test_the_bounds_of_a_documents_text_its_passages_and_its_answer() -> None:
    """The answer's bound holds a document's text and its passages' headings, 4,000,000
    characters at the most, at six bytes each, as JSON escapes a character of the Basic
    Multilingual Plane, 24 MB, with room for the form. One outside it takes twelve: a
    document written mostly in them can pass the bound, and is then unreadable."""
    characters = reading.TEXT_AT_MOST + reading.PASSAGES_AT_MOST * HEADING_MAX

    assert (reading.TEXT_AT_MOST, reading.PASSAGES_AT_MOST) == (2_000_000, 10_000)
    assert characters == 4_000_000
    assert len(json.dumps(chr(0x4E2D))) - 2 == 6
    assert len(json.dumps(chr(0x1F6B2))) - 2 == 12
    assert 6 * characters < reading.OUTPUT_AT_MOST == 32_000_000 < 12 * characters


# --- The parent, with children that stand in ----------------------------------------------

ANSWERS = (
    "import sys; sys.stdin.buffer.read(); sys.stdout.write(sys.argv[1]); sys.exit(int(sys.argv[2]))"
)
"""A child that answers what it is told, `argv[1]`, and ends with the status `argv[2]`."""

SLEEPS = "import time; time.sleep(600)"
"""A child that sleeps."""

WRITES_ON = "import sys\npiece = b'a' * 65536\nwhile True:\n    sys.stdout.buffer.write(piece)"
"""A child that writes without end."""

DIES = "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"

MANY = (
    "import json, sys; sys.stdin.buffer.read();"
    " print(json.dumps({'passages': [[None, None, 'Velora']] * int(sys.argv[1])}))"
)
"""A child that answers `argv[1]` passages."""


def answering(said: str, status: int = 0) -> tuple[str, ...]:
    return (sys.executable, "-c", ANSWERS, said, str(status))


def gone(pid: int) -> bool:
    """Whether the process `pid` is gone, reaped: one that ended and wasn't is still
    there, as a zombie."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class Started:
    """The children `read` started, as the processes the parent holds: so a test knows
    each one's id however slowly a Python starts, without its own word."""

    def __init__(self) -> None:
        self.children: list[asyncio.subprocess.Process] = []
        self.one = asyncio.Event()
        """Set once a child has been started."""


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Started:
    """`asyncio.create_subprocess_exec`, which `read` starts its child with, wrapped so
    as to keep what it returns."""
    noted = Started()
    starting = asyncio.create_subprocess_exec

    async def noting(*command: Any, **options: Any) -> asyncio.subprocess.Process:
        child = await starting(*command, **options)
        noted.children.append(child)
        noted.one.set()
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", noting)
    return noted


async def test_a_child_that_takes_longer_than_its_time_is_killed_and_too_slow(
    started: Started, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second here, where it is a minute. It is killed and reaped before `read` says
    so."""
    monkeypatch.setattr(reading, "READ_WITHIN_S", 1.0)

    reason = await reason_for(b"Velora", "text", command=(sys.executable, "-c", SLEEPS))

    [child] = started.children
    assert reason == "too_slow"
    assert child.returncode == -signal.SIGKILL
    assert gone(child.pid)


async def test_a_reading_cancelled_kills_its_child_and_the_cancellation_goes_on(
    started: Started,
) -> None:
    """As when the worker is told to stop: the cancellation comes out as it came, never
    as a reason, and the child is gone by then."""
    reading_it = asyncio.create_task(
        passages_of(b"Velora", "text", command=(sys.executable, "-c", SLEEPS))
    )
    await asyncio.wait_for(started.one.wait(), PATIENCE_S)

    reading_it.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(reading_it, PATIENCE_S)

    [child] = started.children
    assert child.returncode == -signal.SIGKILL
    assert gone(child.pid)


async def test_a_child_that_writes_without_end_is_read_no_further_and_killed(
    started: Started, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A million bytes here, where it is 32 MB."""
    monkeypatch.setattr(reading, "OUTPUT_AT_MOST", 1_000_000)

    reason = await reason_for(b"Velora", "text", command=(sys.executable, "-c", WRITES_ON))

    [child] = started.children
    assert reason == "unreadable"
    assert gone(child.pid)


async def test_a_child_whose_group_macos_wont_signal_any_more_is_no_other_error(
    started: Started, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On macOS, `os.killpg` of the group of a child that has ended, and wasn't reaped
    yet, raises `PermissionError`: here a stand-in kills the group, then raises it, as
    the reading of a child that wrote past the bound ends. Still `unreadable`."""
    monkeypatch.setattr(reading, "OUTPUT_AT_MOST", 1_000_000)
    killing = os.killpg

    def killed_then_refused(group: int, sent: int) -> None:
        killing(group, sent)
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "killpg", killed_then_refused)

    reason = await reason_for(b"Velora", "text", command=(sys.executable, "-c", WRITES_ON))

    [child] = started.children
    assert reason == "unreadable"
    assert gone(child.pid)


async def test_an_answer_of_more_passages_than_a_document_may_have_is_refused() -> None:
    """No child of ours writes one: `cut` stops before. As many as a document may have
    are taken."""
    command = (sys.executable, "-c", MANY)
    at_most = reading.PASSAGES_AT_MOST

    assert await reason_for(b"Velora", "text", command=(*command, str(at_most + 1))) == (
        "unreadable"
    )
    assert len(await passages_of(b"Velora", "text", command=(*command, str(at_most)))) == at_most


SET_BY_THE_PLATFORM = frozenset({"LC_CTYPE", "__CF_USER_TEXT_ENCODING"})
"""What a process started with no environment has in it all the same: `LC_CTYPE`, which
Python sets where it makes the C locale UTF-8's, and on macOS `__CF_USER_TEXT_ENCODING`,
which the system gives every process."""


async def test_the_child_is_given_an_empty_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker's holds passwords and keys: here one of the test's own, which the
    parent has, and the child hasn't, nor anything else of the parent's."""
    monkeypatch.setenv("ACTIO_TEST_READING_SECRET", "a password of the test's own")
    script = (
        "import json, os, sys; sys.stdin.buffer.read();"
        " print(json.dumps({'passages': [[None, None, ' '.join(['-', *sorted(os.environ)])]]}))"
    )

    [read] = await passages_of(b"Velora", "text", command=(sys.executable, "-c", script))

    names = set(read.text.split()) - {"-"}
    assert "ACTIO_TEST_READING_SECRET" in os.environ
    assert "PATH" in os.environ
    assert names <= SET_BY_THE_PLATFORM


RUBBISH = {
    "a good answer, and another status than 0": ('{"passages": [[null, null, "Velora"]]}', 3),
    "a reason, and another status than 0": ('{"failed_for": "locked"}', 1),
    "what isn't JSON": ("Velora Cycles", 0),
    "nothing": ("", 0),
    "no passage": ('{"passages": []}', 0),
    "a page 0": ('{"passages": [[0, null, "Velora"]]}', 0),
    "a page that is true": ('{"passages": [[true, null, "Velora"]]}', 0),
    "a page that is a fraction": ('{"passages": [[1.5, null, "Velora"]]}', 0),
    "an empty text": ('{"passages": [[null, null, ""]]}', 0),
    "an empty heading": ('{"passages": [[null, "", "Velora"]]}', 0),
    "a heading that is a number": ('{"passages": [[null, 7, "Velora"]]}', 0),
    "a passage without its text": ('{"passages": [[null, null]]}', 0),
    "passages as objects": ('{"passages": [{"text": "Velora"}]}', 0),
    "passages and a reason": ('{"passages": [[null, null, "Velora"]], "failed_for": "locked"}', 0),
    "the parent's reason": ('{"failed_for": "too_slow"}', 0),
    "the job's reason": ('{"failed_for": "error"}', 0),
    "a reason nobody has": ('{"failed_for": "boredom"}', 0),
    "JSON nested beyond reading": ("[" * 100_000, 0),
}


@pytest.mark.parametrize("case", RUBBISH)
async def test_a_child_that_answers_rubbish_or_fails_is_unreadable(case: str) -> None:
    said, status = RUBBISH[case]

    assert await reason_for(b"Velora", "text", command=answering(said, status)) == "unreadable"


async def test_a_child_that_dies_by_a_signal_is_unreadable() -> None:
    assert await reason_for(b"Velora", "pdf", command=(sys.executable, "-c", DIES)) == (
        "unreadable"
    )


@pytest.mark.parametrize("reason", ["locked", "unreadable", "no_text", "too_long"])
async def test_the_reason_a_child_gives_is_the_documents(reason: str) -> None:
    said = json.dumps({"failed_for": reason})

    assert await reason_for(b"Velora", "pdf", command=answering(said)) == reason


async def test_what_the_child_answers_is_made_storable() -> None:
    """JSON carries a U+0000, and half a surrogate pair, which a PDF can hold and
    Postgres can't: each is the mark for a character that can't be shown."""
    said = '{"passages": [[2, "Velora\\u0000", "saddle \\ud800clamp"], [3, null, "chain"]]}'

    assert await passages_of(b"Velora", "pdf", command=answering(said)) == [
        Passage(0, 2, f"Velora{MARK}", f"saddle {MARK}clamp"),
        Passage(1, 3, None, "chain"),
    ]


async def test_the_childs_standard_error_goes_nowhere(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Neither to the parent's own, nor into its log: it could quote the file."""
    caplog.set_level("DEBUG")
    script = (
        "import sys; sys.stdin.buffer.read(); sys.stderr.write('Velora saddle secrets\\n');"
        ' sys.stdout.write(\'{"passages": [[null, null, "Velora"]]}\')'
    )

    read = await passages_of(b"Velora", "text", command=(sys.executable, "-c", script))

    assert read == [Passage(0, None, None, "Velora")]
    written = capfd.readouterr()
    assert "secrets" not in written.out + written.err
    assert "secrets" not in caplog.text


async def test_the_child_runs_in_a_session_of_its_own() -> None:
    """So a signal sent to the terminal's whole group, as Ctrl-C under `make dev` is,
    never reaches it: its parent ends it."""
    script = (
        "import json, os, sys; sys.stdin.buffer.read();"
        " print(json.dumps({'passages': [[None, None, f'{os.getsid(0)} {os.getpid()}']]}))"
    )

    [read] = await passages_of(b"Velora", "text", command=(sys.executable, "-c", script))

    session, pid = read.text.split()
    assert session == pid
    assert session != str(os.getsid(0))


async def test_the_child_is_told_its_kind_how_headings_are_found_and_the_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = (
        "import json, sys; sys.stdin.buffer.read();"
        " print(json.dumps({'passages': [[None, None, ' '.join(sys.argv[1:])]]}))"
    )
    monkeypatch.setattr(reading, "TEXT_AT_MOST", 1_234)
    command = (sys.executable, "-c", script)
    asked: list[tuple[Kind, str]] = [
        ("docx", "manual.md"),
        ("text", "Notes.MarkDown"),
        ("text", "a.mdx"),
    ]

    said = [
        (await passages_of(b"Velora", kind, name, command=command))[0].text for kind, name in asked
    ]

    assert said == ["docx markdown 1234", "text markdown 1234", "text plain 1234"]
    assert (sys.executable, "-m", "actio.knowledge.reading") == reading.CHILD


# --- The child, as a process ------------------------------------------------------------


def loaded_by(script: str, *arguments: str, given: bytes = b"") -> list[str]:
    """What a process of this Python prints, given `given`, as words."""
    return (
        subprocess.run(  # noqa: S603 - this Python, with a script of the test's own
            [sys.executable, "-c", script, *arguments],
            input=given,
            capture_output=True,
            check=True,
            timeout=60,
        )
        .stdout.decode()
        .split()
    )


def test_the_child_loads_the_standard_library_alone() -> None:
    """And of Actio its packages' own `__init__`: the child starts for every document,
    and nothing else of Actio is its business."""
    loaded = loaded_by("import actio.knowledge.reading, sys; print(*sorted(sys.modules))")
    packages = {name.partition(".")[0] for name in loaded}

    assert packages - set(sys.stdlib_module_names) == {"__main__", "actio"}
    assert [name for name in loaded if name.startswith("actio")] == [
        "actio",
        "actio.knowledge",
        "actio.knowledge.reading",
    ]


@pytest.mark.parametrize(
    ("kind", "content", "loads_it"),
    [
        ("pdf", a_pdf(["Velora"]), True),
        ("docx", a_word_file(paragraph(run("Velora"))), False),
        ("text", b"Velora", False),
    ],
)
def test_only_a_pdf_loads_its_reader(kind: str, content: bytes, loads_it: bool) -> None:
    script = (
        "import sys; from actio.knowledge import reading;"
        " said = reading.answer_to(sys.stdin.buffer.read(), kind=sys.argv[1], markdown=False,"
        " text_at_most=100);"
        " print('passages' in said, 'pypdfium2' in sys.modules)"
    )

    assert loaded_by(script, kind, given=content) == ["True", str(loads_it)]


def test_the_child_bounds_its_memory_where_it_can_and_its_time() -> None:
    """Its address space where the platform takes that bound: Linux does, and macOS
    refuses it, and the child goes on without. Where memory runs out, Linux takes it
    first: macOS has no such score, and no file to say it. Its alarm comes a little
    after the parent's time limit, so that a child whose parent died ends by itself."""
    script = (
        "import resource, signal; from actio.knowledge import reading; reading.bounded();"
        " print(*resource.getrlimit(resource.RLIMIT_AS), signal.alarm(0),"
        " reading.OOM_SCORE_ADJ.read_text().strip() if reading.OOM_SCORE_ADJ.exists() else -1)"
    )
    soft, hard, alarm, score = (int(said) for said in loaded_by(script))

    if sys.platform == "linux":
        assert (soft, hard) == (ADDRESS_SPACE_AT_MOST, ADDRESS_SPACE_AT_MOST) == (2**29, 2**29)
        assert score == 1000
    else:
        assert score == -1
    assert alarm in {ENDS_ITSELF_AFTER_S - 1, ENDS_ITSELF_AFTER_S}
    assert READ_WITHIN_S < ENDS_ITSELF_AFTER_S <= READ_WITHIN_S + 10


# --- The cut -------------------------------------------------------------------------------


def lengths(passages: list[Passage]) -> list[int]:
    return [len(passage.text) for passage in passages]


def test_a_passage_ends_at_the_last_paragraph_break_before_the_bound() -> None:
    """Before any line break, sentence or space after it, and so a whole paragraph is
    never cut while one more fits."""
    first = "One. Two.\nThree " + "a" * 600
    read = reading.cut([Block(first), Block("b" * 400), Block("c. " + "c" * 400)])

    assert [passage.text for passage in read] == [first + "\n\n" + "b" * 400, "c. " + "c" * 400]


def test_a_passage_of_the_bound_ends_at_the_break_right_after_it() -> None:
    read = reading.cut([Block("a" * PASSAGE_MAX), Block("b")])

    assert lengths(read) == [PASSAGE_MAX, 1]


def test_without_a_paragraph_break_a_passage_ends_at_the_last_line_break() -> None:
    """Before a sentence's end that comes after it."""
    text = "a" * 500 + "\n" + "b" * 400 + "\nc. " + "d" * 600

    read = reading.cut([Block(text)])

    assert [passage.text for passage in read] == ["a" * 500 + "\n" + "b" * 400, "c. " + "d" * 600]


@pytest.mark.parametrize("mark", [".", "!", "?", "…"])
def test_without_a_line_break_a_passage_ends_after_the_last_sentence(mark: str) -> None:
    """A mark before white space: a version's `1.2` is no sentence's end, nor one at the
    passage's last character, whose white space comes after the bound."""
    text = f"Velora 1.2{mark} " + "a" * 500 + f"{mark} " + "b" * 500 + " " + "c" * 300

    read = reading.cut([Block(text)])

    assert [passage.text for passage in read] == [
        f"Velora 1.2{mark} " + "a" * 500 + mark,
        "b" * 500 + " " + "c" * 300,
    ]


def test_a_sentence_ends_at_the_bound_when_its_white_space_follows_it() -> None:
    text = "a" * (PASSAGE_MAX - 1) + ". b"

    assert lengths(reading.cut([Block(text)])) == [PASSAGE_MAX, 1]


def test_without_a_sentence_a_passage_ends_at_the_last_white_space() -> None:
    text = "a" * 500 + " " + "b" * 500 + " " + "c" * 500

    read = reading.cut([Block(text)])

    assert [passage.text for passage in read] == ["a" * 500 + " " + "b" * 500, "c" * 500]


def test_without_white_space_a_passage_ends_at_the_bound() -> None:
    assert lengths(reading.cut([Block("a" * 3_000)])) == [PASSAGE_MAX, PASSAGE_MAX, 600]


def test_the_cut_stops_at_the_first_passage_past_the_bound_and_asks_for_nothing_after() -> None:
    """The heading after the 10,001st section ends it, and its passage is one past the
    bound: the cut raises there, and never asks what follows, which fails the test here,
    as a document that went on for ever would hold it."""

    def sections() -> Iterator[Heading | Block]:
        for number in range(PASSAGES_AT_MOST + 1):
            yield Heading(1, f"Section {number}")
            yield Block(f"Line {number}.")
        yield Heading(1, "One past")
        pytest.fail("the cut asked for what follows the first passage past the bound")

    with pytest.raises(NotReadError) as refused:
        reading.cut(sections())

    assert refused.value.reason == "too_long"


def test_a_cut_of_as_many_passages_as_are_kept_ends_well() -> None:
    read = reading.cut(
        item
        for number in range(PASSAGES_AT_MOST)
        for item in (Heading(1, f"Section {number}"), Block(f"Line {number}."))
    )

    assert [passage.position for passage in read] == list(range(PASSAGES_AT_MOST))


def test_white_space_is_tidied_and_control_characters_go() -> None:
    """Every control character but a tab and a line break, a carriage return among them;
    runs of spaces and tabs one space; spaces at a line's ends gone; three line breaks or
    more two; and nothing of white space at a passage's ends."""
    text = "  Velora\t\t Cycles  \n  saddle\x07 clamp\x00 \n\n\n\n torque\r\n\x0b\x0c end "

    [read] = reading.cut([Block(text)])

    assert read.text == "Velora Cycles\nsaddle clamp\n\ntorque\nend"


NO_BREAK_SPACE, LINE_SEPARATOR = chr(0x00A0), chr(0x2028)
"""White space that is neither a space nor a line break. Written by their numbers, so
that no such character is in this file."""


def test_what_is_white_space_alone_is_no_passage() -> None:
    blank = NO_BREAK_SPACE + LINE_SEPARATOR

    assert reading.cut([Block(" \n\t\x07"), Heading(1, "Velora"), Block(blank)]) == []


def test_a_heading_ends_the_passage_and_its_path_is_above_each() -> None:
    """A heading of level n replaces those of level n and deeper, whatever the levels
    between; a heading made one line; and one with nothing in it is none."""
    read = reading.cut(
        [
            Block("Intro"),
            Heading(1, "Velora\n Cycles\x07"),
            Block("a"),
            Heading(3, "Saddle"),
            Block("b"),
            Heading(2, "Chain"),
            Block("c"),
            Heading(2, " \n"),
            Block("d"),
            Heading(1, "Warranty"),
            Block("e"),
        ]
    )

    assert [(passage.heading, passage.text) for passage in read] == [
        (None, "Intro"),
        ("Velora Cycles", "a"),
        ("Velora Cycles > Saddle", "b"),
        ("Velora Cycles > Chain", "c\n\nd"),
        ("Warranty", "e"),
    ]
    assert [passage.position for passage in read] == [0, 1, 2, 3, 4]


def test_a_heading_too_long_drops_its_outermost_first_and_the_nearest_is_cut() -> None:
    def heading_of(*path: str) -> str | None:
        found = [Heading(level, text) for level, text in enumerate(path, start=1)]
        return reading.cut([*found, Block("Velora")])[0].heading

    assert (
        heading_of("A" * 50, "B" * 60, "C" * 84) == "A" * 50 + " > " + "B" * 60 + " > " + "C" * 84
    )
    assert heading_of("A" * 50, "B" * 60, "C" * 85) == "B" * 60 + " > " + "C" * 85
    assert heading_of("A" * 150, "B" * 197) == "B" * 197
    assert heading_of("A" * 150, "B" * 250) == "B" * HEADING_MAX
    assert heading_of("x" * 199 + " yz") == "x" * 199


def test_a_new_page_ends_no_passage_and_a_passage_says_the_page_it_begins_on() -> None:
    read = reading.cut(
        [
            Block("a" * 500, page=1),
            Block("b" * 500, page=2),
            Block("word " * 400, page=3),
            Block("c", page=4),
        ]
    )

    assert [(passage.page, len(passage.text)) for passage in read] == [
        (1, 1_002),
        (3, 1_199),
        (3, 802),
    ]


PIECES = st.sampled_from(
    [
        "Velora",
        " ",
        "  ",
        "\t",
        "\n",
        "\n\n",
        "\n\n\n",
        ". ",
        "!",
        "? ",
        "…",
        "\x07",
        "\r\n",
        NO_BREAK_SPACE,
        LINE_SEPARATOR,
        "\x1c",
        "a" * 400,
        "word " * 90,
    ]
)
TEXT = st.one_of(
    st.text(st.characters(exclude_categories=()), max_size=60),
    st.lists(PIECES, max_size=60).map("".join),
)
READ = st.lists(
    st.one_of(
        st.builds(Block, TEXT, st.none() | st.integers(1, 9)),
        st.builds(Heading, st.integers(1, 9), TEXT),
    ),
    max_size=10,
)


def kept(text: str) -> str:
    """What of `text` no cut may lose or repeat: everything but white space and the
    control characters taken out."""
    return "".join(c for c in text if not (c.isspace() or unicodedata.category(c) == "Cc"))


@settings(deadline=None)  # a long text is cut in a few milliseconds, more on a busy machine
@given(found=READ)
def test_no_passage_is_too_long_or_empty_and_nothing_is_lost_or_twice(
    found: list[Heading | Block],
) -> None:
    read = reading.cut(found)

    assert all(0 < len(passage.text) <= PASSAGE_MAX for passage in read)
    assert all(passage.text == passage.text.strip() for passage in read)
    assert [passage.position for passage in read] == list(range(len(read)))
    assert all(
        passage.heading is None or 0 < len(passage.heading) <= HEADING_MAX for passage in read
    )
    assert kept("".join(passage.text for passage in read)) == kept(
        "".join(item.text for item in found if isinstance(item, Block))
    )
