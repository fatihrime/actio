"""Reading a document: its bytes in, its text cut into passages out, in a process of its
own for each document (ADR 0056).

Why a process of its own: the worker runs one job at a time on one event loop, which a
reading of seconds would hold; a thread can't be ended at a time limit; and a PDF is read
by PDFium, native code, which a hostile file can crash, and which then takes the child
alone with it. This module is both sides:

- **The child,** `python -m actio.knowledge.reading KIND HEADINGS TEXT_AT_MOST` (`main`),
  reads one file from its standard input and writes to its standard output, as JSON,
  either its passages or the reason it wasn't read, never both, and ends. Before it reads
  anything it bounds itself (`bounded`). It is started with an empty environment. It
  writes nothing to disk, and nothing of a
  file's text to its standard error. At import this module loads the standard library
  alone, and of Actio nothing but its packages' own `__init__`: `pypdfium2`, which reads
  a PDF, is imported where a PDF is read, and no other module of Actio imports it.
- **The parent,** `read`, which the worker's job calls: it starts the child, in a session
  of its own, gives it the file, and takes its answer, within `READ_WITHIN_S`. Whatever
  the file makes the child do, crash, hang, answer rubbish or write without end, comes
  out of it as `NotReadError`, with its reason; and whenever it ends early, the child is
  killed and reaped before it returns or raises.

The reasons a document isn't read, of `actio.knowledge.models.FailedFor`: `locked`, a PDF
that needs a password, told by PDFium's own code for it; `unreadable`, a file that can't
be read as its kind, or a child that crashed or answered rubbish; `no_text`, read, and
no passage came of it; `too_long`, more than `TEXT_AT_MOST` characters of text, or more
than `PASSAGES_AT_MOST` passages, counted as they are made, where the reading stops, so
that nothing of such a document is kept; `too_slow`, the time limit. The sixth, `error`,
is the job's own.

How a file is read, by its kind (`actio.knowledge.documents.kind_of`):

- **a PDF,** page by page, by PDFium: its text as PDFium gives it, a page's lines ended
  by line breaks. Where a hyphen at a line's end broke a word, PDFium writes U+0002 in
  the place of the two, a control character, which the cut takes out with the others:
  so the halves are one word again. It has no headings Actio reads, and each passage
  says the page its first character is on;
- **a Word file,** with the standard library alone, `zipfile` and expat, streamed, never
  the whole XML in memory: `word/document.xml` and, for the headings, `word/styles.xml`,
  and no other part of the archive. A document type, which no Word file declares and
  which is how entities are smuggled in, is refused at once. Its text is counted as it
  comes, and so is the markup that makes text, each tab, line break, paragraph's end,
  cell and row one character: paragraphs, tabs or cells without end reach the bound
  too. Markup of other kinds isn't counted, a very long tag or elements nested very
  deep: the child's own bounds end such a reading, its memory's or its time's;
- **a text,** UTF-8: its paragraphs are what blank lines part, and, when its name is a
  Markdown file's, its ATX headings are headings.

Then one rule cuts all three into passages (`cut`).
"""

import argparse
import asyncio
import bisect
import codecs
import contextlib
import io
import json
import os
import re
import resource
import signal
import sys
import unicodedata
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast
from xml.parsers import expat

if TYPE_CHECKING:
    from actio.knowledge.models import FailedFor, Kind

PASSAGE_MAX = 1_200
"""The most characters a passage holds. The model that embeds the passages, `bge-m3`,
takes 2,048 tokens a text, and counted 235 of them for 1,000 characters of English, 689
of Chinese and 1,003 of emoji (ADR 0056, "Measured"): for ordinary text, a token a
character at the most, emoji's, so a passage with its heading, 1,402 characters, stays
below the model's 2,048. Characters the model's tokenizer writes out as several, as
ligatures, are more: what is embedded of a passage is cut for them
(`actio.knowledge.embedding.as_embedded`, ADR 0057)."""

HEADING_MAX = 200
"""The most characters a passage's heading holds: past it, the outermost headings of its
path are dropped first, and the nearest alone, if still longer, is cut."""

TEXT_AT_MOST = 2_000_000
"""The most characters of text a document may hold, counted as they are read: the
reading stops at the next one, and the document is refused whole (`too_long`). A Word
file's markup that makes text counts too: each tab, line break, paragraph's end, cell
and row one character."""

PASSAGES_AT_MOST = 10_000
"""The most passages a document is cut into: the cut stops at the next one, and the
document is refused whole (`too_long`), as one of too much text is. A document of
`TEXT_AT_MOST` characters in passages of 200 on average. Each passage cost the process
that takes them about 0.8 kB, 116 MB for 145,000, before a row of it is written (ADR
0056, "Measured"), and its vector, of about 4 kB, is kept too (ADR 0057)."""

READ_WITHIN_S = 60.0
"""How long the child is given to read a file and answer. Past it, it is killed, and the
document isn't read (`too_slow`)."""

ENDS_ITSELF_AFTER_S = int(READ_WITHIN_S) + 5
"""When the child's own alarm ends it, a little after `READ_WITHIN_S`: so that a child
whose parent died, and can't end it, ends by itself."""

ADDRESS_SPACE_AT_MOST = 512 * 1024 * 1024
"""The most address space the child takes, where the platform lets it be bound: Linux
does, and macOS refuses it, and there the child goes on without. PDFium read 2,001 pages
in 52 MB of it (ADR 0056, "Measured")."""

OUTPUT_AT_MOST = 32_000_000
"""The most the child may write, in bytes, past which what it writes isn't read further
and the document is `unreadable`. A document's text and its passages' headings are
4,000,000 characters at the most, `TEXT_AT_MOST` and `PASSAGES_AT_MOST` headings of
`HEADING_MAX`; six bytes each, as JSON escapes a character of the Basic Multilingual
Plane, are 24 MB, and the rest is room for the form. A document written mostly in
characters outside that plane, twelve bytes each, can pass it, and is then
`unreadable`."""

OOM_SCORE_ADJ = Path("/proc/self/oom_score_adj")
"""Where Linux takes how readily a process is killed when memory runs out: the child
writes 1000, the most, which a process may write of itself without any capability. Its
address space's bound is above the worker's container's memory, and there the kernel
acts first, on the process that weighs most by its own reckoning: so it takes the child
before the worker. macOS has no such file."""

CHILD: tuple[str, ...] = (sys.executable, "-m", "actio.knowledge.reading")
"""The command that starts the child, to which `read` adds its three arguments."""

_PIECE = 64 * 1024
"""How many bytes are handed on, or decoded, at a time."""

_SAID_BY_THE_CHILD = frozenset({"locked", "unreadable", "no_text", "too_long"})
"""The reasons the child itself may give. `too_slow` is the parent's, `error` the job's."""


@dataclass(frozen=True, slots=True)
class Heading:
    """A heading of a document, of `level`, 1 the outermost."""

    level: int
    text: str


@dataclass(frozen=True, slots=True)
class Block:
    """A part of a document's text between headings, as its reading found it: a
    paragraph, a table, or a PDF's page, which is on `page`."""

    text: str
    page: int | None = None


@dataclass(frozen=True, slots=True)
class Passage:
    """A part of a document's text, as `cut` made it."""

    position: int
    """Where it stands among its document's passages, from 0."""
    page: int | None
    """The page of a PDF its first character is on, from 1, or `None`."""
    heading: str | None
    """The headings above it, outermost first, joined by ` > `, or `None`."""
    text: str


class NotReadError(Exception):
    """A document that isn't read, and why (`reason`). Its text is the reason alone,
    never a word of the file."""

    def __init__(self, reason: "FailedFor") -> None:
        super().__init__(reason)
        self.reason: FailedFor = reason


# --- The parent -------------------------------------------------------------------------


async def read(
    content: bytes, *, kind: "Kind", name: str, command: Sequence[str] = CHILD
) -> list[Passage]:
    """The passages of the file `content`, of the kind `kind`, read in a child process
    started with `command`, in a session of its own. `name`, the document's, says only
    how a text's headings are found: a Markdown file's, by its ending, `.md` or
    `.markdown`, has them.

    The child is given `READ_WITHIN_S`, an empty environment, which keeps the worker's
    passwords and keys out of its own, and its standard error goes nowhere. Raises
    `NotReadError` when the file isn't read: with the child's own reason; `too_slow` past
    the time limit; `unreadable` for a child that ended with another status than 0, died
    by a signal, wrote more than `OUTPUT_AT_MOST`, answered more than `PASSAGES_AT_MOST`
    passages, or something else than the JSON it writes. Nothing a file can cause raises
    any other error.

    Whenever this ends early, past the time limit or cancelled, as when the worker is
    told to stop, the child is killed and reaped before it returns or raises, and the
    cancellation goes on as it came. A session of its own keeps it from a signal meant
    for the terminal's whole group, as Ctrl-C under `make dev` is: the parent ends it.

    Every text and heading that comes back is made storable (`actio.core.text`): JSON
    carries a U+0000, or half a surrogate pair, that a PDF can hold."""
    child = await asyncio.create_subprocess_exec(
        *command,
        kind,
        "markdown" if name.lower().endswith((".md", ".markdown")) else "plain",
        str(TEXT_AT_MOST),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
        # The worker's holds the database's and Valkey's addresses with their passwords,
        # and the cloud providers' keys: none of it is the child's business.
        env={},
    )
    try:
        try:
            async with asyncio.timeout(READ_WITHIN_S):
                said = await _said(child, content)
        except TimeoutError:
            raise NotReadError("too_slow") from None
    finally:
        await _ended(child)
    if said is None or child.returncode != 0:
        raise NotReadError("unreadable")
    return _passages(said)


async def _said(child: asyncio.subprocess.Process, content: bytes) -> bytes | None:
    """What the child wrote to its standard output, once it has ended, or `None` once it
    has written more than `OUTPUT_AT_MOST`. Its file is given to it meanwhile."""
    stdin, stdout = child.stdin, child.stdout
    if stdin is None or stdout is None:
        raise RuntimeError("the child was started without its pipes")
    giving = asyncio.create_task(_give(stdin, content))
    try:
        said = bytearray()
        while piece := await stdout.read(_PIECE):
            said += piece
            if len(said) > OUTPUT_AT_MOST:
                return None
        await child.wait()
        return bytes(said)
    finally:
        giving.cancel()
        await asyncio.wait({giving})


async def _give(stdin: asyncio.StreamWriter, content: bytes) -> None:
    """Write `content` to the child's standard input, a piece at a time, and close it."""
    given = memoryview(content)
    # A child that ended without reading it all has closed its end: its answer, or its
    # status, says what happened.
    with contextlib.suppress(OSError):
        for at in range(0, len(given), _PIECE):
            stdin.write(given[at : at + _PIECE])
            await stdin.drain()
        # Closed, and not waited for: a wait for it cut short by a cancellation leaves
        # asyncio a future to set that is no longer to be set (`InvalidStateError`).
        stdin.close()


async def _ended(child: asyncio.subprocess.Process) -> None:
    """Kill the child unless it has ended, with whatever it started in its session, wait
    for it, and close its pipes."""
    if child.returncode is None:
        # It may have ended in this very moment: once it is reaped, both platforms raise
        # `ProcessLookupError`; before, Linux raises nothing, and macOS `PermissionError`.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(child.pid, signal.SIGKILL)
    await child.wait()
    if child.stdin is not None and not child.stdin.transport.is_closing():
        child.stdin.transport.abort()
    if child.stdout is not None:
        # What it wrote that nobody read, so that its pipe closes: it has ended, so this
        # is no more than the pipe held.
        await child.stdout.read()


def _passages(said: bytes) -> list[Passage]:
    """The passages the child's answer holds, each made storable, numbered in its order.
    Raises `NotReadError` with the reason the child gave, or `unreadable` for an answer
    that isn't one the child writes."""
    from actio.core.text import storable  # here: the child never loads it

    try:
        answer = json.loads(said)
    except (ValueError, RecursionError):  # what isn't JSON, or is nested beyond reading
        raise NotReadError("unreadable") from None
    match answer:
        case {"failed_for": str() as reason} if len(answer) == 1 and reason in _SAID_BY_THE_CHILD:
            raise NotReadError(cast("FailedFor", reason))
        case {"passages": [_, *_] as found} if len(answer) == 1:
            if len(found) > PASSAGES_AT_MOST:  # no child of ours answers so many
                raise NotReadError("unreadable")
            passages: list[Passage] = []
            for position, each in enumerate(found):
                match each:
                    case [page, None | str() as heading, str() as text] if (
                        text and heading != "" and _a_page(page)
                    ):
                        passages.append(
                            Passage(
                                position,
                                page,
                                None if heading is None else storable(heading),
                                storable(text),
                            )
                        )
                    case _:
                        raise NotReadError("unreadable")
            return passages
    raise NotReadError("unreadable")


def _a_page(page: object) -> bool:
    """Whether `page` is a page's number, from 1, or `None`: never `true`."""
    return page is None or (type(page) is int and page >= 1)


# --- The child ---------------------------------------------------------------------------


def main(arguments: Sequence[str]) -> None:
    """The child: bound this process, read the file on standard input, and write the
    answer to standard output, as JSON: `{"passages": [[page, heading, text], ...]}`, in
    the document's order, or `{"failed_for": reason}`."""
    bounded()
    parser = argparse.ArgumentParser(
        prog="python -m actio.knowledge.reading",
        description="Read one file from standard input, and write its passages as JSON.",
    )
    parser.add_argument("kind", choices=("pdf", "docx", "text"))
    parser.add_argument("headings", choices=("markdown", "plain"))
    parser.add_argument("text_at_most", type=int)
    given = parser.parse_args(arguments)
    answer = answer_to(
        sys.stdin.buffer.read(),
        kind=given.kind,
        markdown=given.headings == "markdown",
        text_at_most=given.text_at_most,
    )
    sys.stdout.buffer.write(json.dumps(answer).encode())


def bounded() -> None:
    """Bound this process before it reads anything: its address space to
    `ADDRESS_SPACE_AT_MOST`, where the platform takes that; the first to be killed
    where memory runs out, where the platform says so (`OOM_SCORE_ADJ`); and an alarm,
    whose signal ends it, `ENDS_ITSELF_AFTER_S` from now."""
    limit = (ADDRESS_SPACE_AT_MOST, ADDRESS_SPACE_AT_MOST)
    with contextlib.suppress(ValueError):  # macOS refuses it, and it goes on without
        resource.setrlimit(resource.RLIMIT_AS, limit)
    with contextlib.suppress(OSError):  # no such file, as on macOS
        OOM_SCORE_ADJ.write_text("1000")
    signal.alarm(ENDS_ITSELF_AFTER_S)


def answer_to(content: bytes, *, kind: str, markdown: bool, text_at_most: int) -> dict[str, object]:
    """What the child answers for `content`, of the kind `kind`: its passages, or the
    reason it wasn't read."""
    try:
        if kind == "pdf":
            found = _read_pdf(content, text_at_most)
        elif kind == "docx":
            found = _read_word(content, text_at_most)
        else:
            found = _read_text(content, markdown=markdown, text_at_most=text_at_most)
        passages = cut(found)
    except NotReadError as error:
        return {"failed_for": error.reason}
    except Exception:  # noqa: BLE001 - whatever a file makes its reading raise: it can't be read as its kind
        return {"failed_for": "unreadable"}
    if not passages:
        return {"failed_for": "no_text"}
    return {"passages": [[each.page, each.heading, each.text] for each in passages]}


# --- A PDF ---------------------------------------------------------------------------------


def _read_pdf(content: bytes, text_at_most: int) -> list[Heading | Block]:
    """A PDF's pages, each a block on its page, but a page without text, which is none.
    A page's text is what lies within its box, as PDFium's `get_text_bounded` gives it:
    what a page's content draws beside it isn't read. PDFium loads a page whole before
    any of its text is counted: one whose content unpacks to very much is the child's
    memory's bounds to end. `locked` for one that needs a password, by PDFium's own
    code for it, never by its error's words: one with an owner's password alone opens.
    The U+0002 PDFium writes where a hyphen at a line's end broke a word goes with the
    other control characters, in the cut, which joins the halves."""
    import pypdfium2  # here: a Word file or a text never loads it

    try:
        pdf = pypdfium2.PdfDocument(content)
    except pypdfium2.PdfiumError as error:
        locked = error.err_code == pypdfium2.raw.FPDF_ERR_PASSWORD
        raise NotReadError("locked" if locked else "unreadable") from None
    found: list[Heading | Block] = []
    counted = 0
    try:
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                text_page = page.get_textpage()
                try:
                    text: str = text_page.get_text_bounded()
                finally:
                    text_page.close()
            finally:
                page.close()
            counted += len(text)
            if counted > text_at_most:
                raise NotReadError("too_long")
            if text.strip():
                found.append(Block(text.replace("\r\n", "\n"), page=index + 1))
    finally:
        pdf.close()
    return found


# --- A Word file ---------------------------------------------------------------------------

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_DOCUMENT = "word/document.xml"
_STYLES = "word/styles.xml"

# Names as expat gives them, each namespace and local name apart by a space.
_P, _R, _T = f"{_W} p", f"{_W} r", f"{_W} t"
_PPR, _PSTYLE, _OUTLINE = f"{_W} pPr", f"{_W} pStyle", f"{_W} outlineLvl"
_TAB, _BR, _CR = f"{_W} tab", f"{_W} br", f"{_W} cr"
_TBL, _TR, _TC = f"{_W} tbl", f"{_W} tr", f"{_W} tc"
_STYLE, _NAME = f"{_W} style", f"{_W} name"
_VAL, _TYPE, _STYLE_ID = f"{_W} val", f"{_W} type", f"{_W} styleId"
_FALLBACK = f"{_MC} Fallback"
"""What a reader that knows the content before it doesn't read: Word writes a text box
twice, and the second copy is here."""

_HEADING_NAME = re.compile(r"heading ([1-9])")
_OUTLINE_LEVEL = re.compile(r"[0-8]")


def _read_word(content: bytes, text_at_most: int) -> list[Heading | Block]:
    """A Word file's paragraphs and tables, in its order, and which paragraphs are
    headings, by `word/styles.xml`. No other part of the archive is opened."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        styles = _Styles()
        if _STYLES in archive.namelist():  # a file without them has no styled headings
            _parse(archive, _STYLES, styles.start, styles.end)
        word = _Word(styles.levels(), text_at_most)
        _parse(archive, _DOCUMENT, word.start, word.end, word.characters)
    return word.found


type _Start = Callable[[str, dict[str, str]], None]
type _End = Callable[[str], None]
type _Characters = Callable[[str], None]


def _parse(
    archive: zipfile.ZipFile,
    part: str,
    start: _Start,
    end: _End,
    characters: _Characters | None = None,
) -> None:
    """Stream the archive's `part` through expat, a piece at a time, with these handlers.
    A document type declaration is refused at once."""
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = _no_document_type
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    if characters is not None:
        parser.CharacterDataHandler = characters
    with archive.open(part) as stream:
        while piece := stream.read(_PIECE):
            parser.Parse(piece, False)
    parser.Parse(b"", True)


def _no_document_type(*_: object) -> None:
    """No Word file declares a document type, and one is how entities are smuggled in."""
    raise NotReadError("unreadable")


def _outline_level(value: str | None) -> int | None:
    """A heading's level from an outline level, `0` to `8`: 1 to 9."""
    return int(value) + 1 if value is not None and _OUTLINE_LEVEL.fullmatch(value) else None


class _Styles:
    """The paragraph styles of `word/styles.xml` that are headings, by their names,
    `heading 1` to `heading 9` and `Title`, which are English in every language's Word,
    where the style's id is not, or by their outline level."""

    def __init__(self) -> None:
        self._open: list[str] = []
        self._style: str | None = None
        """The id of the paragraph style that is open."""
        self._named: dict[str, int] = {}
        self._outlined: dict[str, int] = {}

    def levels(self) -> dict[str, int]:
        """Each heading style's level, by its id: by its name first."""
        return self._outlined | self._named

    def start(self, name: str, attributes: dict[str, str]) -> None:
        above = self._open[-2:]
        self._open.append(name)
        if name == _STYLE:
            paragraph = attributes.get(_TYPE, "paragraph") == "paragraph"
            self._style = attributes.get(_STYLE_ID) if paragraph else None
        elif self._style is None:
            return
        elif name == _NAME and above[-1:] == [_STYLE]:
            said = attributes.get(_VAL, "").strip().lower()
            heading = _HEADING_NAME.fullmatch(said)
            if heading is not None:
                self._named[self._style] = int(heading[1])
            elif said == "title":
                self._named[self._style] = 1
        elif name == _OUTLINE and above == [_STYLE, _PPR]:
            level = _outline_level(attributes.get(_VAL))
            if level is not None:
                self._outlined[self._style] = level

    def end(self, name: str) -> None:
        self._open.pop()
        if name == _STYLE:
            self._style = None


class _Word:
    """What `word/document.xml` holds, as its elements come: a paragraph, `w:p`, is its
    `w:t` elements' text in order, a `w:tab` a tab, a `w:br` and a `w:cr` a line break;
    deleted text is in `w:delText`, which is no text. A paragraph inside another, as a
    text box's are, is a line of it. A table's row is one line, its cells' texts joined
    by ` | `, a cell's paragraphs by a space, a table inside a cell part of that cell's
    text. Whatever stands inside `mc:Fallback` is skipped. A paragraph without text adds
    nothing. The characters of text are counted as they come, and so is each tab, line
    break, paragraph's end, cell and row, one character each, past `text_at_most`
    refused (`too_long`): so paragraphs, tabs or cells without end stop at the bound, and
    nothing is kept for what is empty. Other markup isn't counted: a tag of gigabytes, or
    elements nested without end, cost the child memory or time, which its own bounds
    end (`bounded`, and the parent's time limit)."""

    def __init__(self, levels: dict[str, int], text_at_most: int) -> None:
        self.found: list[Heading | Block] = []
        self._levels = levels
        self._at_most = text_at_most
        self._counted = 0
        self._open: list[str] = []
        self._skipped = 0
        """How many `mc:Fallback` are open."""
        self._paragraphs = 0
        """How many paragraphs are open, one inside another."""
        self._parts: list[str] = []
        """The outermost paragraph's text so far."""
        self._level: int | None = None
        """The outermost paragraph's level, when it is a heading."""
        self._in_text = False
        self._tables = 0
        """How many tables are open, one inside another, outside any paragraph."""
        self._rows: list[str] = []
        """The outermost table's rows so far, each one line."""
        self._cells: list[str] = []
        """The row's cells so far."""
        self._cell: list[str] = []
        """The cell's paragraphs so far, each one line."""

    def start(self, name: str, attributes: dict[str, str]) -> None:
        above = self._open[-2:]
        self._open.append(name)
        if name == _FALLBACK:
            self._skipped += 1
        if self._skipped:
            return
        in_table = self._tables == 1 and not self._paragraphs
        if name == _P:
            self._paragraphs += 1
            if self._paragraphs == 1:
                self._parts, self._level = [], None
            else:
                self._made("\n")
        elif name == _TBL and not self._paragraphs:
            self._tables += 1
            if self._tables == 1:
                self._rows = []
        elif name == _TR and in_table:
            self._cells = []
        elif name == _TC and in_table:
            self._cell = []
        elif not self._paragraphs:
            return
        elif name == _T:
            self._in_text = True
        elif name == _TAB and above[-1:] == [_R]:
            self._made("\t")
        elif name in (_BR, _CR) and above[-1:] == [_R]:
            self._made("\n")
        elif self._paragraphs == 1 and above == [_P, _PPR]:
            # The outermost paragraph's own properties: a text box's paragraph has its
            # own, and so has a change of them that Word tracks, which aren't these.
            if name == _PSTYLE:
                self._level = self._levels.get(attributes.get(_VAL, ""), self._level)
            elif name == _OUTLINE:
                self._level = _outline_level(attributes.get(_VAL)) or self._level

    def end(self, name: str) -> None:
        self._open.pop()
        if self._skipped:
            if name == _FALLBACK:
                self._skipped -= 1
            return
        in_table = self._tables == 1 and not self._paragraphs
        if name in (_P, _TC, _TR):
            self._counted_more(1)  # a paragraph's end, a cell, a row
        if name == _T:
            self._in_text = False
        elif name == _P:
            self._paragraphs -= 1
            if self._paragraphs:
                self._parts.append("\n")  # counted above, as the paragraph's end
            else:
                self._ended_paragraph("".join(self._parts))
        elif name == _TC and in_table:
            self._cells.append(" ".join(part for part in self._cell if part))
        elif name == _TR and in_table:
            if any(self._cells):
                self._rows.append(" | ".join(self._cells))
        elif name == _TBL and not self._paragraphs:
            self._tables -= 1
            if not self._tables and self._rows:
                self.found.append(Block("\n".join(self._rows)))

    def characters(self, data: str) -> None:
        if not self._in_text or self._skipped:
            return
        self._made(data)

    def _made(self, text: str) -> None:
        """`text`, counted, added to the outermost paragraph's."""
        self._counted_more(len(text))
        self._parts.append(text)

    def _counted_more(self, characters: int) -> None:
        self._counted += characters
        if self._counted > self._at_most:
            raise NotReadError("too_long")

    def _ended_paragraph(self, text: str) -> None:
        if not text.strip():  # a paragraph without text adds nothing
            return
        if self._tables:
            self._cell.append(_one_line(text))
        elif self._level is not None and (heading := _one_line(text)):
            self.found.append(Heading(self._level, heading))
        else:
            self.found.append(Block(text))


# --- A text ----------------------------------------------------------------------------

_ATX = re.compile(r" {0,3}(#{1,6})[ \t]+(.*)")
"""A Markdown heading of the ATX kind: one to six `#` at a line's start, after up to three
spaces, then a space, then the heading's text."""

_CLOSING = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
"""The `#`s that may close an ATX heading."""

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
"""A line that opens a fenced block of code, or closes one, by three or more backticks or
tildes."""


def _read_text(content: bytes, *, markdown: bool, text_at_most: int) -> list[Heading | Block]:
    """A text's paragraphs, which blank lines part, and when it is `markdown`, its ATX
    headings, never inside a fenced block of code. A heading's line is no part of the
    text. A byte-order mark is no text."""
    lines = _decoded(content, text_at_most).replace("\r\n", "\n").replace("\r", "\n")
    found: list[Heading | Block] = []
    paragraph: list[str] = []
    fence: str | None = None
    """The marks that opened the fenced block of code this line is in."""

    def end_paragraph() -> None:
        if paragraph:
            found.append(Block("\n".join(paragraph)))
            paragraph.clear()

    for line in lines.split("\n"):
        if markdown and fence is None:
            heading = _heading_in(line)
            if heading is not None:
                end_paragraph()
                found.append(heading)
                continue
            opened = _FENCE.fullmatch(line)
            if opened is not None and not (opened[1][0] == "`" and "`" in opened[2]):
                fence = opened[1]
        elif markdown and fence is not None:
            closed = _FENCE.fullmatch(line)
            if (
                closed is not None
                and not closed[2].strip()
                and closed[1][0] == fence[0]
                and len(closed[1]) >= len(fence)
            ):
                fence = None
        if line.strip():
            paragraph.append(line)
        else:
            end_paragraph()
    end_paragraph()
    return found


def _heading_in(line: str) -> Heading | None:
    """The ATX heading `line` is, with its closing `#`s taken off, or `None`: also for one
    that has no text."""
    found = _ATX.fullmatch(line)
    if found is None:
        return None
    text = _CLOSING.sub("", found[2]).strip()
    return Heading(len(found[1]), text) if text else None


def _decoded(content: bytes, text_at_most: int) -> str:
    """`content` as UTF-8, without a byte-order mark, decoded a piece at a time and
    counted as it comes: past `text_at_most` characters, `too_long`."""
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    given = memoryview(content)
    pieces: list[str] = []
    counted = 0
    for at in range(0, len(given), _PIECE):
        piece = decoder.decode(given[at : at + _PIECE])
        counted += len(piece)
        if counted > text_at_most:
            raise NotReadError("too_long")
        pieces.append(piece)
    decoder.decode(b"", final=True)  # a character the last bytes began and didn't end
    return "".join(pieces)


# --- Cutting ---------------------------------------------------------------------------

_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
"""Every control character, Unicode's `Cc`, but a tab and a line break."""

_BLANKS = re.compile(r"[ \t]+")
_LINE_ENDS = re.compile(r" ?\n ?")
_BREAKS = re.compile(r"\n{3,}")
_SPACE = re.compile(r"\s*")
_SENTENCE_END = re.compile(r"[.!?…](?=\s)")


def cut(read: Iterable[Heading | Block]) -> list[Passage]:
    """A document's passages, from what its reading found, in its order: the same rule
    for every kind.

    - A passage is filled with what follows in the document until the next piece
      wouldn't fit in `PASSAGE_MAX`; then it ends at the last paragraph break before the
      bound, else the last line break, else the last sentence's end, a `.`, `!`, `?` or
      `…` before white space, else the last white space, else at the bound itself. No
      two overlap: the next begins where one ended.
    - A heading ends the passage under way: no passage holds text from under two
      headings. A new page doesn't.
    - Its heading is the path of the headings above it, outermost first, joined by
      ` > `, each made one line: a heading of level n replaces those of level n and
      deeper. Over `HEADING_MAX` characters the outermost are dropped first, and the
      nearest alone, if still longer, is cut.
    - White space is tidied: every control character but a line break and a tab is
      taken out, runs of spaces and tabs are one space, spaces at a line's ends go, three
      line breaks or more are two, and a passage begins and ends with no white space. A
      passage that would be empty isn't one.
    - Its position counts the document's passages from 0, its page is the page of its
      first character.

    Raises `NotReadError`, `too_long`, at the first passage past `PASSAGES_AT_MOST`: what
    the document has after it is never cut, nor read from `read`."""
    passages: list[Passage] = []
    path: list[tuple[int, str]] = []
    section: list[Block] = []

    def end_section() -> None:
        heading = _heading_of(path)
        for page, text in _cut_section(section):
            if len(passages) == PASSAGES_AT_MOST:
                raise NotReadError("too_long")
            passages.append(Passage(len(passages), page, heading, text))
        section.clear()

    for item in read:
        if isinstance(item, Block):
            section.append(item)
            continue
        text = _one_line(item.text)
        if text:  # a heading with nothing in it is none
            end_section()
            path[:] = [(level, said) for level, said in path if level < item.level]
            path.append((item.level, text))
    end_section()
    return passages


def _cut_section(blocks: Sequence[Block]) -> Iterator[tuple[int | None, str]]:
    """The passages of the text under one heading, each with its first character's page:
    its blocks tidied and parted by a paragraph break, then cut."""
    tidied: list[str] = []
    starts: list[int] = []
    pages: list[int | None] = []
    at = 0
    for block in blocks:
        text = _tidy(block.text)
        if not text:
            continue
        if tidied:
            at += 2  # the paragraph break before it
        starts.append(at)
        pages.append(block.page)
        tidied.append(text)
        at += len(text)
    whole = "\n\n".join(tidied)
    begins = 0
    while begins < len(whole):
        ends = _end(whole, begins)
        yield pages[bisect.bisect_right(starts, begins) - 1], whole[begins:ends].rstrip()
        space = _SPACE.match(whole, ends)
        begins = ends if space is None else space.end()


def _end(whole: str, begins: int) -> int:
    """Where the passage that begins at `begins`, with no white space, ends."""
    bound = begins + PASSAGE_MAX
    if len(whole) <= bound:
        return len(whole)
    # Each kind of break may begin at the bound, after the passage's last character.
    paragraph = whole.rfind("\n\n", begins + 1, bound + 2)
    if paragraph != -1:
        return paragraph
    line = whole.rfind("\n", begins + 1, bound + 1)
    if line != -1:
        return line
    # Its end, which the white space after it shows, is the bound at the most.
    sentence = max(
        (end.end() for end in _SENTENCE_END.finditer(whole, begins, bound + 1)), default=-1
    )
    if sentence != -1:
        return sentence
    for space in range(bound, begins, -1):
        if whole[space].isspace():
            return space
    return bound


def _tidy(text: str) -> str:
    """`text` with its white space tidied, as `cut` says."""
    text = _BLANKS.sub(" ", _CONTROLS.sub("", text))
    return _BREAKS.sub("\n\n", _LINE_ENDS.sub("\n", text)).strip()


def _one_line(text: str) -> str:
    """`text` on one line: its control characters that aren't white space taken out, and
    each run of white space, line breaks among it, one space."""
    kept = "".join(c for c in text if c.isspace() or unicodedata.category(c) != "Cc")
    return " ".join(kept.split())


def _heading_of(path: Sequence[tuple[int, str]]) -> str | None:
    """The heading of a passage under `path`, as `cut` says, or `None` under none."""
    texts = [text for _, text in path]
    while len(texts) > 1 and len(" > ".join(texts)) > HEADING_MAX:
        del texts[0]
    if not texts:
        return None
    joined = " > ".join(texts)
    return joined if len(joined) <= HEADING_MAX else joined[:HEADING_MAX].rstrip()


if __name__ == "__main__":
    main(sys.argv[1:])
