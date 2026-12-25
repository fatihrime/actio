"""A page's bytes made text: what the chat's tool that reads a web page tells its model
(ADR 0069).

`page_of` takes a body with its media type and its charset, as `actio.core.fetching`'s
`Fetched` says them, and gives the page's title and its text, both made storable
(`actio.core.text.storable`), or raises `NotTextError` for a kind it doesn't read, and
`TooLargeError` for a page of too many pieces.

- **Kinds.** `text/html` and `application/xhtml+xml` are read as HTML. Any other
  `text/…`, and `application/json`, is told as it is, without a title. Everything else,
  a body that names no media type among it, is not read.
- **The charset.** The answer's, when it is one of `CHARSETS`; else, for HTML, the one a
  `<meta>` names within the body's first `CHARSET_WITHIN` bytes, when it is one of them;
  else UTF-8. Decoded with `errors="replace"`, a byte order mark left out. The list is
  closed: a page names its own charset, and Python has codecs that no page should pick,
  one that decodes for minutes, others that raise whatever they are told, others that
  read ASCII as something else.
- **HTML,** in one pass of the standard library's parser, by six rules (`_Reader`):
  what is never read, what stands around the page, the main part, a list of links, the
  lines, and the title.

Synchronous and pure: no clock, no I/O, no log line. The parser's time grows with the
page, up to some seconds for 5 MB made to be slow: whoever calls it from a loop calls it
on a thread. Its state is counters, a stack of lists bounded by `LISTS_TRACKED`, and the
pieces of the text, bounded by `PIECES_AT_MOST`: nothing grows with how deep a page
nests, and no page of 5 MB takes more than about 100 MB, whatever it holds, since every
step that would keep an entry for each of a page's words, characters or attributes has a
bound (`TAG_AT_MOST`, `RUN_AT_ONCE`). A skipped element that never closes has the
rest of the page skipped, and an end tag without its start, or a start without its end,
raises nothing. Which errors the standard library raises for hostile markup is nobody's
promise: none is known, and none is caught here.
"""

import codecs
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from actio.core.text import MARK, storable

MAIN_AT_LEAST = 200
"""How many characters the main part's text has at the least to be the page's text: a
shorter one, such as an `article` that is one teaser of many, leaves the whole body's."""

TITLE_AT_MOST = 200
"""How many characters of the first `title`'s words are kept."""

LINKS_AT_LEAST = 5
"""How many items a list has at the least to be left out when no word of it stands
outside a link: a menu, a table of contents, the languages of an article."""

LISTS_TRACKED = 32
"""How many lists inside each other are tracked apart, each with its items and whether a
word stands outside its links. A list deeper than that is part of the deepest one
tracked: so nothing grows with how deep a page nests."""

CHARSET_WITHIN = 1_024
"""How many of an HTML body's first bytes are looked through for a `<meta>` that names
its charset, as a browser looks before it reads a page."""

PIECES_AT_MOST = 250_000
"""How many pieces a page's text is made of at the most, its breaks among them: a page
with more is too large to read. A piece costs some 160 bytes however short it is, and
1 MB can hold a million: each `<` in a `pre` is one. No more `&` either: each may begin a
character written by its name or its number, which is a piece while it is read."""

TAG_AT_MOST = 100_000
"""How many characters a tag has at the most: a longer one, as a picture written into its
tag makes it, is passed over as if it weren't there, before its attributes are read, each
of which costs some 160 bytes."""

RUN_AT_ONCE = 100_000
"""How many characters of a text have their white space run together at once, which keeps
an entry for each word meanwhile: 120 MB for 5 MB of short words done in one go."""

CHARSETS = frozenset(
    {
        "utf-8",
        "utf-16",
        "utf-16-le",
        "utf-16-be",
        "ascii",
        *(f"iso8859-{number}" for number in (*range(1, 12), *range(13, 17))),
        *(f"cp{number}" for number in range(1250, 1259)),
        "cp874",
        "koi8-r",
        "koi8-u",
        "mac-roman",
        "shift_jis",
        "euc_jp",
        "iso2022_jp",
        "gbk",
        "gb2312",
        "gb18030",
        "big5",
        "euc_kr",
    }
)
"""The codecs a page is decoded by, each by Python's own name for it
(`codecs.lookup(label).name`): the encodings the web's pages use, each of which decoded
5 MB, of bytes made against it too, in under 0.15 s. A label that names another codec,
or none, is not taken. Python has codecs no page should pick: `punycode` was still
decoding 5 MB after minutes, `idna` and `undefined` raise even when told to replace,
`zlib`, `hex` and `base64` are no text's, and `utf-7` and `unicode_escape` read ASCII as
something else. Add none without timing it."""

_LABELS = {"windows-874": "cp874", "x-mac-roman": "mac-roman"}
"""The web's labels for a listed codec that Python doesn't know it by."""

_AS_A_BROWSER_READS = {"iso8859-1": "cp1252", "ascii": "cp1252", "iso8859-9": "cp1254"}
"""The codecs a browser reads by a larger one, as the web's pages are written: one
labelled ISO 8859-1 or ASCII by Windows-1252, and one labelled ISO 8859-9 by
Windows-1254, whose curly quotes and dashes the label's own codec reads as control
characters. Each larger one is of `CHARSETS`."""

_HTML = frozenset({"text/html", "application/xhtml+xml"})
"""The media types read as HTML."""

_DECLARED = re.compile(rb"<meta\b[^>]*?\bcharset\s*=\s*[\"']?\s*([^\s\"';>/]+)", re.IGNORECASE)
"""A `<meta>` that names a charset, in either form: `<meta charset="…">`, or
`<meta http-equiv="Content-Type" content="text/html; charset=…">`."""

_BYTE_ORDER_MARK = "\N{ZERO WIDTH NO-BREAK SPACE}"
"""U+FEFF, which a body may begin with, and which no page means as text."""

_SPACES = re.compile(r"\s+")
"""White space, which runs together into one space: U+00A0 among it."""

_MET = re.compile(r" {2,}")
"""Spaces that meet where two pieces of text are joined."""

_TAG = re.compile(
    r"""
    </?[a-zA-Z][^\t\n\r\f />]*  # its name
    [\t\n\r\f /]*
    (?:
        (?<=['"\t\n\r\f /])[^\t\n\r\f />][^\t\n\r\f /=>]*  # an attribute's name
        (?:[\t\n\r\f ]*=[\t\n\r\f ]*(?:'[^']*'|"[^"]*"|(?!['"])[^>\t\n\r\f ]*))?  # its value
        [\t\n\r\f /]*
    )*+
    >?
    """,
    re.VERBOSE,
)
"""A start tag or an end tag, to where the standard library's parser says that it ends, or
as far as one goes that doesn't end. The parser's own look keeps what it would need to go
back to each attribute, 160 MB for 1 MB of them; `*+` keeps nothing."""

_CODE = re.compile(r"<(script|style)[\t\n\r\f /]", re.IGNORECASE)
"""The start of a tag after which code stands, up to the end tag of its name."""

_NEVER = frozenset(
    {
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
    }
)
"""Rule 1: what stands inside these is never read. A form's controls are among them, and
a `form` itself is not: a site may wrap its whole page in one, and on the 19 pages
measured, leaving forms out took nothing off any page's first part that reading them,
without their controls, doesn't (a label, "Search:", on one)."""

_AROUND = frozenset({"nav", "footer", "aside"})
"""Rule 2: what stands around the page, left out."""

_MAIN = frozenset({"main", "article"})
"""Rule 3: the elements that open the main part, beside one with `role="main"`."""

_LISTS = frozenset({"ul", "ol"})
"""Rule 4: the lists that may be a list of links."""

_APART = frozenset(
    {"p", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "table", "figure"}
)
"""Rule 5: a blank line around each of these."""

_LINE = frozenset({"li", "tr", "br", "div", "section", "dt", "dd"})
"""Rule 5: a new line around each of these."""

_HEADINGS = {f"h{level}": "#" * level for level in range(1, 7)}
"""Rule 5: the mark before a heading's words, by its level."""

_CELLS = frozenset({"td", "th"})
"""Rule 5: a table's cells, with ` | ` between those of one row."""

_MARKED = _APART | _LINE | _LISTS | _CELLS | _HEADINGS.keys() | {"a", "tr"}
"""The elements whose start or end marks the text, or what is counted of it: every other
element is read as if its tags weren't there."""

_VOID = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)
"""The elements that have no end: never skipped, whatever their attributes say, since
nothing would end the skipping."""


class NotTextError(Exception):
    """A body of a kind that isn't read: neither HTML nor text."""

    def __init__(self) -> None:
        super().__init__("a kind that isn't read")


class TooLargeError(Exception):
    """A page of more than `PIECES_AT_MOST` pieces."""

    def __init__(self) -> None:
        super().__init__("more pieces than are read")


@dataclass(frozen=True, slots=True)
class Page:
    """What a page is, made text."""

    title: str
    """The first `title`'s words, their white space run together, at most
    `TITLE_AT_MOST` characters: `""` for a page that has none, and for text that isn't
    HTML."""
    text: str
    """Its text: lines of words, a blank line between paragraphs, headings and items
    marked as Markdown marks them. Text that isn't HTML as it is."""


def page_of(body: bytes, *, media_type: str, charset: str | None) -> Page:
    """The page `body` is, by its media type and its charset as `Fetched` says them: see
    the module. Raises `NotTextError` for a kind that isn't read, `TooLargeError` for a
    page of too many pieces, as soon as it has them, and nothing else."""
    html = media_type in _HTML
    if not html and not (media_type.startswith("text/") or media_type == "application/json"):
        raise NotTextError
    codec = _codec(charset) or (_declared(body) if html else None) or "utf-8"
    text = body.decode(codec, errors="replace").removeprefix(_BYTE_ORDER_MARK)
    # As `storable` does below, which keeps an entry for each character it replaces.
    text = text.replace("\x00", MARK)
    if not html:
        return Page(title="", text=storable(text))
    reader = _Reader()
    # As HTML reads a page: a line ends with `\n` alone.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.count("&") > PIECES_AT_MOST:
        raise TooLargeError
    reader.feed(text)
    # Up to 20 MB, which its pieces and the text made of them each take again.
    del text
    reader.close()
    return Page(title=storable(reader.title), text=storable(reader.text))


def _codec(label: str | None) -> str | None:
    """Python's name for the codec `label` names, when it is one of `CHARSETS`, or for
    the larger one a browser reads it by (`_AS_A_BROWSER_READS`); else `None`."""
    if not label:
        return None
    label = label.strip().lower()
    try:
        name = codecs.lookup(_LABELS.get(label, label)).name
    # Whatever a lookup raises for a label a page wrote, a U+0000 in it among it: never
    # one of the list.
    except Exception:  # noqa: BLE001
        return None
    name = _AS_A_BROWSER_READS.get(name, name)
    return name if name in CHARSETS else None


def _declared(body: bytes) -> str | None:
    """The codec a `<meta>` within the body's first `CHARSET_WITHIN` bytes names, when it
    is one of `CHARSETS`. Never UTF-16: a `<meta>` that could be found as ASCII bytes
    stands in no page of UTF-16, and a browser reads such a page as UTF-8."""
    found = _DECLARED.search(body, 0, CHARSET_WITHIN)
    if found is None:
        return None
    codec = _codec(found.group(1).decode("ascii", "replace"))
    return None if codec is None or codec.startswith("utf-16") else codec


class _Kept(str):
    """Text of a `pre`, kept as it was written: its spaces and its line breaks."""

    __slots__ = ()


class _Cells(str):
    """What stands between two cells of a row that have words: ` | `, in the place of
    the breaks between them, which a cell's own `div` or `p` leaves, so that a row stays
    one line."""

    __slots__ = ()


_BETWEEN_CELLS = _Cells(" | ")


class _Row(str):
    """What stands between two rows of a table: one line break, in the place of the
    breaks a cell's own `p` leaves at its end, so that rows stand on lines that follow
    each other."""

    __slots__ = ()


_NEXT_ROW = _Row("\n")

type _Piece = str | int
"""What the text is made of, in order: words, their white space run together into one
space; a `pre`'s text (`_Kept`); what stands between two cells (`_Cells`) or two rows
(`_Row`); or a break, 1 for a new line and 2 for a blank one."""


@dataclass(slots=True)
class _List:
    """A list that may be a list of links: where it began in each text, how many items
    it has, and whether a word of it stands outside a link."""

    body: int
    main: int
    items: int = 0
    plain: bool = False


@dataclass(slots=True)
class _Texts:
    """The two texts a page is read into: the whole body's, and its main part's."""

    body: list[_Piece] = field(default_factory=list)
    main: list[_Piece] = field(default_factory=list)


class _Reader(HTMLParser):
    """One pass over a page's HTML, by the six rules:

    1. *Never read:* what stands inside `_NEVER`, and inside any element with the
       attribute `hidden` or `aria-hidden="true"`.
    2. *Around the page, left out:* `_AROUND`, any element with `role="navigation"`, and
       a `header` that stands before the main part begins. One inside it or after it is
       read.
    3. *The main part:* what stands inside the first `main`, `article` or element with
       `role="main"`, whichever opens first. It is the page's text when it is at least
       `MAIN_AT_LEAST` characters; else the whole body's is.
    4. *A list of links is left out:* a `ul` or `ol` of `LINKS_AT_LEAST` items or more in
       which no word stands outside an `a`.
    5. *Lines:* a blank line around `_APART`, a new line around `_LINE`, ` | ` between a
       row's cells, which keeps a row one line, `#` to `######` before a heading's words
       and `- ` before an item's, a `pre`'s text as it is, and everywhere else white space
       run together into one space, and line breaks into two at the most. A heading, an
       item or a cell without words leaves no mark.
    6. *The title:* the first `title`'s words.

    A skipped element ends at the end tag of its own name that closes it, counted: one
    that never closes has the rest of the page skipped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._texts = _Texts()
        self._skipped: str | None = None
        """The name of the element skipped (rules 1 and 2), whose end ends the skipping."""
        self._skipping = 0
        """How many elements of that name are open inside the skipped one, itself too."""
        self._titling = False
        self._titled = False
        self._title = ""
        self._main: str | None = None
        """The name of the element that opened the main part, while it is open."""
        self._in_main = 0
        """How many elements of that name are open, the main part's own among them."""
        self._mained = False
        """Whether the main part has begun, and so a `header` is no longer before it."""
        self._lists: list[_List] = []
        """The lists open, the outermost first: `LISTS_TRACKED` at the most."""
        self._nested = 0
        """How many lists are open, however deep."""
        self._unmarked = False
        """Whether a list open may still be a list of links: none of its words stood
        outside a link yet."""
        self._links = 0
        self._pre = 0
        self._pre_begun = False
        """Right after a `pre`'s start tag, whose first line break HTML drops."""
        self._heading: str | None = None
        self._item = False
        self._cell = False
        self._row_cells = 0
        """How many cells of the row have words, so that the next with words is set apart."""

    @property
    def title(self) -> str:
        return self._title.strip()[:TITLE_AT_MOST].strip()

    @property
    def text(self) -> str:
        main = _joined(self._texts.main)
        return main if len(main) >= MAIN_AT_LEAST else _joined(self._texts.body)

    def check_for_whole_start_tag(self, i: int) -> int:
        """What the parser asks before it reads a start tag's attributes: where the tag at
        `i` ends, or -1 when it hasn't ended. And -1 for one longer than `TAG_AT_MOST`,
        so that the parser reads nothing of it."""
        end = _end_of_tag(self.rawdata, i)
        return -1 if end - i > TAG_AT_MOST else end

    def parse_starttag(self, i: int) -> int:
        """The parser reads the start tag at `i`, and one longer than `TAG_AT_MOST` is
        passed over here."""
        end = super().parse_starttag(i)
        if end >= 0:
            return end
        end = _end_of_tag(self.rawdata, i)
        code = _CODE.match(self.rawdata, i)
        if code and end >= 0 and self.rawdata[end - 2] != "/":
            # What stands inside it is code all the same, and no text of the page's.
            self.handle_starttag(code[1].lower(), [])
            self.set_cdata_mode(code[1])
        return end

    def parse_endtag(self, i: int) -> int:
        """The parser reads the end tag at `i`, once it is known to end, and to be no
        longer than `TAG_AT_MOST`: it looks where one ends itself, and asks nothing."""
        end = _end_of_tag(self.rawdata, i)
        return end if end < 0 or end - i > TAG_AT_MOST else super().parse_endtag(i)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skipped is not None:
            if tag == self._skipped:
                self._skipping += 1
            return
        self._pre_begun = False
        if tag in _VOID:
            if tag == "br":
                self._put(1)
            return
        if tag == "title":
            self._titling = True
            return
        roles: list[str] = []
        if attrs:
            named = {name: (value or "").strip().lower() for name, value in attrs}
            roles = named.get("role", "").split()
            if "hidden" in named or named.get("aria-hidden") == "true" or "navigation" in roles:
                self._skipped, self._skipping = tag, 1
                return
        if tag in _NEVER or tag in _AROUND or (tag == "header" and not self._mained):
            self._skipped, self._skipping = tag, 1
            return
        if not self._mained and (tag in _MAIN or "main" in roles):
            self._main, self._in_main, self._mained = tag, 1, True
        elif tag == self._main:
            self._in_main += 1
        if tag in _MARKED:
            self._started(tag)

    def _started(self, tag: str) -> None:
        if tag == "tr":
            # A row after one with words begins on the next line, whatever the cells
            # before it ended with.
            self._put(_NEXT_ROW if self._row_cells else 1)
            self._row_cells, self._cell = 0, False
            return
        if tag in _APART:
            self._put(2)
        elif tag in _LINE:
            self._put(1)
        if tag == "table":
            # A table's first row follows no row of the table before it.
            self._row_cells, self._cell = 0, False
        elif tag == "a":
            self._links += 1
        elif tag in _LISTS:
            self._nested += 1
            if self._nested <= LISTS_TRACKED:
                self._lists.append(_List(len(self._texts.body), len(self._texts.main)))
                self._unmarked = True
        elif tag == "li":
            self._item = True
            if self._lists:
                self._lists[-1].items += 1
        elif tag in _HEADINGS:
            self._heading = _HEADINGS[tag]
        elif tag in _CELLS:
            self._cell = True
        elif tag == "pre":
            self._pre += 1
            self._pre_begun = True

    def handle_endtag(self, tag: str) -> None:
        if self._skipped is not None:
            if tag == self._skipped:
                self._skipping -= 1
                if self._skipping == 0:
                    self._skipped = None
            return
        self._pre_begun = False
        if tag == "title":
            if self._titling:
                self._titling, self._titled = False, True
            return
        if tag in _MARKED:
            self._ended(tag)
        if tag == self._main:
            self._in_main -= 1
            if self._in_main == 0:
                self._main = None

    def _ended(self, tag: str) -> None:
        if tag in _APART:
            self._put(2)
        elif tag in _LINE:
            self._put(1)
        if tag == "a":
            self._links = max(self._links - 1, 0)
        elif tag in _LISTS:
            self._ended_list()
        elif tag == "li":
            self._item = False
        elif tag in _HEADINGS:
            self._heading = None
        elif tag in _CELLS:
            self._cell = False
        elif tag == "pre":
            self._pre = max(self._pre - 1, 0)

    def _ended_list(self) -> None:
        if self._nested == 0:
            return  # an end without its start
        if self._nested <= LISTS_TRACKED:
            ended = self._lists.pop()
            if ended.items >= LINKS_AT_LEAST and not ended.plain:
                del self._texts.body[ended.body :]
                del self._texts.main[ended.main :]
        self._nested -= 1
        self._item = False

    def handle_data(self, data: str) -> None:
        if self._skipped is not None:
            return
        if self._titling or self._pre:
            self._kept(data)
            return
        # Most text has no white space to run together: a page made of a million `<`
        # has the parser call this a million times.
        if not data.isprintable() or "  " in data:
            data = _run_together(data)
        if (
            self._cell or self._item or self._heading is not None or self._unmarked
        ) and data.strip():
            self._worded()
        self._texts.body.append(data)
        if len(self._texts.body) > PIECES_AT_MOST:
            raise TooLargeError
        if self._main is not None:
            self._texts.main.append(data)

    def _kept(self, data: str) -> None:
        """The title's words, or a `pre`'s."""
        if self._titling:
            if not self._titled:
                # Run together as it comes, as far as it is kept, and kept no longer than
                # the title can be.
                said = _SPACES.sub(" ", self._title + data, TITLE_AT_MOST + 1).lstrip()
                self._title = said[: TITLE_AT_MOST + 1]
            return
        if self._pre_begun:
            data = data.removeprefix("\n")
            self._pre_begun = False
        if data.strip():
            self._worded()
        self._put(_Kept(data))

    def _worded(self) -> None:
        """Words come: the marks they were waiting for before them, and every list open
        is no list of links when they stand outside a link."""
        if self._cell:
            if self._row_cells:
                self._put(_BETWEEN_CELLS)
            self._row_cells += 1
            self._cell = False
        if self._item:
            self._put("- ")
            self._item = False
        if self._heading is not None:
            self._put(f"{self._heading} ")
            self._heading = None
        if self._unmarked and not self._links:
            for open_list in self._lists:
                open_list.plain = True
            self._unmarked = False

    def _put(self, piece: _Piece) -> None:
        self._texts.body.append(piece)
        if len(self._texts.body) > PIECES_AT_MOST:
            raise TooLargeError
        if self._main is not None:
            self._texts.main.append(piece)


def _run_together(text: str) -> str:
    """`text` with its white space run together, `RUN_AT_ONCE` characters at a time, so
    that two spaces may meet between two of them, as they do between two pieces."""
    return "".join(
        _SPACES.sub(" ", text[start : start + RUN_AT_ONCE])
        for start in range(0, len(text), RUN_AT_ONCE)
    )


def _end_of_tag(markup: str, i: int) -> int:
    """Where the tag at `i` of `markup` ends, a start tag or an end tag: -1 for one that
    hasn't ended, and `i` itself where no tag stands, as at the `</` of `</>`."""
    tag = _TAG.match(markup, i)
    if tag is None:
        return i
    return tag.end() if markup[tag.end() - 1] == ">" else -1


def _joined(pieces: list[_Piece]) -> str:
    """The text `pieces` make: words with one space between them where white space
    stood, a `pre`'s text as it is, and a break as one or two line breaks, the larger of
    those that meet, none at the start or the end. Words that follow each other are
    joined first, and their spaces run together then: so a page made of a million pieces
    costs one join, not a million steps."""
    out: list[str] = []
    lines, space = 0, False
    words: list[str] = []
    for piece in pieces:
        if type(piece) is str:
            words.append(piece)
            continue
        if words:
            lines, space = _words_after(out, "".join(words), lines, space)
            words.clear()
        if isinstance(piece, int):
            lines = max(lines, piece)
        elif isinstance(piece, _Cells):
            if out:
                out.append(piece)
            lines, space = 0, False
        elif isinstance(piece, _Row):
            lines, space = 1, False
        elif out or piece.strip():  # a `pre`'s text, kept as it was written
            _between(out, lines, space)
            out.append(str(piece))
            lines, space = 0, False
    if words:
        _words_after(out, "".join(words), lines, space)
    return "".join(out).rstrip()


def _words_after(out: list[str], said: str, lines: int, space: bool) -> tuple[int, bool]:
    """`said`, words whose white space is spaces, after the text so far: the line breaks
    and the space that stand before what comes after it."""
    said = _MET.sub(" ", said) if "  " in said else said
    space = space or said.startswith(" ")
    words = said.strip(" ")
    if not words:
        return lines, space
    _between(out, lines, space)
    out.append(words)
    return 0, said.endswith(" ")


def _between(out: list[str], lines: int, space: bool) -> None:
    """What stands between the text so far and what comes next: the line breaks a break
    asks for, less those a `pre`'s text ended with, or a space."""
    if not out:
        return
    if lines:
        ended = len(out[-1]) - len(out[-1].rstrip("\n"))
        if ended < lines:
            out.append("\n" * (lines - ended))
    elif space:
        out.append(" ")
