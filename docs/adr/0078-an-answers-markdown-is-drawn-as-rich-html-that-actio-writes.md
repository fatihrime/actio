# 0078. An answer's Markdown is drawn as rich HTML that Actio writes

- **Status:** accepted
- **Date:** 2026-12-18

## Context

A model answers in Markdown: headings, bold and italics, lists, tables, code with its language, quotations, dividers and links, which the page draws ([ADR 0016](0016-answers-shown-as-markdown.md)). The installation's Telegram bot sent it as the plain text the model wrote, asterisks and all ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), "What it leaves").

Telegram draws a rich message, `sendRichMessage` (Bot API 10.5), from one of three forms: `markdown`, which Telegram reads itself; `html`, of the tags it knows; and `blocks`, its own structures written out.

What the choice had to fit:

- **A model's words aren't Actio's:** a page, a search's result or a document can talk a model into writing anything ([ADR 0073](0073-what-actio-didnt-write-is-shown-to-a-model-in-blocks-that-no-text-can-close.md)), a tag among it. Whatever a model writes, only what Actio chose may be drawn, and nothing may be fetched that nobody clicked ([ADR 0074](0074-once-something-from-the-web-was-read-read-page-reads-only-an-address-that-was-given.md)'s reasoning).
- **Telegram's bounds:** 32,768 characters of text in a rich message, 500 blocks, 16 levels and 20 columns, each a 400 past it; 4,096 characters in a plain one.
- **What is sent, and in which order, is `replies`',** which knows no channel's form, for WhatsApp.

## Options considered

1. **Telegram's `markdown` form:** the model's words as they are.
    - Con: measured, a tag inside it is drawn, Telegram's own button among them, and a picture's address is fetched by Telegram's servers (below).
2. **`blocks`:** Telegram's own structures, written out by Actio.
    - Con: as safe as HTML Actio writes, and more code bound to one channel's classes.
3. **The older `parse_mode` of `sendMessage`:** HTML or Telegram's MarkdownV2 in a plain message.
    - Con: no headings, tables or lists.
4. **HTML that Actio writes, of the Markdown it reads** (chosen): only the tags of Actio's own list can reach Telegram, every text escaped, and Telegram's parser draws only what is written (below).

## Decision

**What a model wrote is read by one Markdown parser, and written as the HTML of Telegram's rich message by Actio's own writer, of a short list of tags, every text escaped; each part of an answer is sent as one rich message, and a part Telegram won't draw goes as its text.**

- **Where:** `actio.channels.drawing`, the one module that imports `markdown-it-py` (MIT, with `mdurl`, MIT), which an import-linter contract holds. It is pure: no clock, no I/O, nothing in the log. Its callers call it in a thread: reading 30,000 characters took up to a quarter of a second (below), which would hold up every answer the API's process is writing.
- **The parser:** CommonMark with tables and struck text, raw HTML off, so that a tag a model wrote is text; no address made a link, and no typographer. Made once.
- **The writer** (`drawing.telegram_html`) writes only `<p>`, `<h1>` to `<h6>`, `<hr/>`, `<pre>`, `<pre><code class="language-…">`, `<ul>`, `<ol>` with `start` where it isn't 1, `<li>`, `<blockquote>`, `<table>`, `<thead>`, `<tbody>`, `<tr>`, `<th>` and `<td>` with their column's `align`, and inline `<b>`, `<i>`, `<s>`, `<code>`, `<a href>`, and `<br>` for a hard break. A line's end in a paragraph is written as one, which Telegram draws as a space, as CommonMark and the page do. Every text and every attribute's value is escaped by one function. A token it has no rule for is written as its escaped text: no branch copies a token's markup out.
- **A link** is drawn only to an absolute `http://` or `https://` address; any other, `tg:`, `mailto:` or a relative one, is its text, followed by the address in parentheses where the two differ, and not after an e-mail address that is its own link's text. **A picture** is never `<img>`: it is a link by that rule, whose text is its alternative text, or else its address. **A code block's language,** the first word after its fence, goes into the class only when it is made of `[A-Za-z0-9_+#.-]` alone, 32 characters at the most.
- **Parts:** an answer is cut at the borders of its top-level blocks, by the parser's map of their lines, into parts of 30,000 characters at the most (`drawing.DRAWN_AT_MOST`), under Telegram's 32,768: the text drawn is longer than its Markdown only where an address is its link's or its picture's text, or is said after it, and a part whose text is too long Telegram refuses. A part is its blocks' lines as written, so that a list, a table or a code block is never cut in two; a block longer alone is a part of its own, marked too long to draw. Nothing is lost between parts but blank lines.
- **What isn't drawn** (`drawing.NotDrawnError`), and goes as its text, each a short text that the parser or the writer would make something very large of, or lose a part of:
    - **an answer whose tables may have more than 10,000 cells** (`CELLS_AT_MOST`), which is what a message of Telegram's shows at the most, 20 columns in 500 blocks. The parser fills every short row up to its header's columns, so that 30,000 characters of tables were 1.25 million cells, six seconds and 1.4 GB (below). The cells are counted on the text, before anything is read (`drawing.cells_at_most`): for each line that may say a table's columns, its bars and one more, for every line up to the next blank one. The count takes more lines for a table's than the parser does, and so never falls short, which a property test holds. Past the bound the answer isn't read at all, and goes whole as its text;
    - **a part with a list's item or a quotation at the parser's last level,** the twentieth (`NESTED_AT_MOST`), a list and its item two of them: what stands inside one the parser leaves out without a word, and Telegram, which counts a list and its item as one level, took a list ten deep without its innermost item (below). Nothing else is read a level deeper. So a list nine deep is drawn, and one ten deep goes as its text;
    - **a part whose links' and pictures' addresses are together longer than a part may be** (`ADDRESSES_AT_MOST`), counted as the parser writes them: a link's definition with a long address, used many times, makes megabytes of HTML from 30,000 characters;
    - **a part whose HTML is longer than 500,000 characters** (`HTML_AT_MOST`), whatever made it so: half of what Telegram was seen to take, which answered a body of 4 MB with 413, no refusal to draw;
    - **words the parser can't read** (`unread`): markdown-it-py 4.2.0 raises an error of its own, an `IndexError`, reading a table in a quotation that the text ends after, at a `>` alone (below). Whatever the parser raises, the words go as their text.
- **Sending:** `said_of` and the others tell the model's words (`replies.Words`) from Actio's own sentences, plain texts. Each part of the words is sent through `Sender.send_drawn`, which Telegram's sender asks as `sendRichMessage` with the HTML and nothing else: Telegram finds the plain addresses in it, and fetched none, measured. A part too long to draw, one that isn't drawn, and one Telegram refuses to draw (400), the last two `undrawable`, are sent as their Markdown, cut into plain messages as before, with a line in the log, the message's id and the status, or that it wasn't written. So is a part whose reading or writing raises an error nobody expected, with its kind and its line: an answer that can't be drawn must not hold up its chat for good. Any other failure is a plain text's: waited for, tried again, or, a 403, the message settled. Actio's own sentences are sent as before, plain, with no preview, each a message of its own after the words. `replies` never sees HTML.

## Consequences

- **An answer reads in Telegram as it does in the page:** headings, emphasis, lists, tables, quotations and code, a code block with its language.
- **Nothing a model writes reaches Telegram as a tag of its own:** a button, an underline, a picture, a link to a Telegram user or to a script are text.
- **The API image ships two more packages,** markdown-it-py and mdurl, both MIT.

### What it leaves

- **math isn't drawn,** and stays as written, `$$` and all;
- **a task list's boxes are text,** `[ ]` and `[x]`;
- **a tag a model writes is text,** `<br>` in a table's cell among them, which models write;
- **what an older Telegram app shows of a rich message** wasn't looked at;
- **an answer Telegram refuses to draw arrives as its Markdown,** asterisks and all: one past 500 blocks, 16 levels or 20 columns, or of nothing but a divider, an empty quotation or an empty code block; and so do a block longer than a part may be, a list ten deep, an answer whose tables may have more than 10,000 cells, by a count that takes a code block's lines of dashes for tables too, and a part whose addresses or whose HTML are too long;
- **what the parser leaves out, as the page does:** a table's cells past its header's count, a link's and a picture's title, and what follows the language after a code block's fence;
- **an address in upper case, `HTTPS://…`, isn't a link,** but its text with the address after it: what Telegram makes of one wasn't looked at;
- **reading and writing an answer of 30,000 open brackets takes half a second of a thread,** which the API's other work shares its time with, and a longer answer of them more than in proportion: nothing bounds an answer's reading but its model's longest answer;
- **a failed turn's words and its explanation are two messages,** and so are a turn's that broke off and the sentence that says so;
- **a link's definition in one part and its use in another** are drawn as text, in an answer longer than one part.

### How to reverse it

The words go plain again when `replies` sends them through `send` instead of `send_drawn` (`_drawn`). In the code: `actio.channels.drawing` and its contract in `pyproject.toml`, the dependency in `apps/api/pyproject.toml`, `replies.Words`, `Sender.send_drawn` and the kind `undrawable`, `drawing.NotDrawnError`, `Telegram.send_rich` and its sender's `send_drawn`, and the tests that hold them.

## Measured

On 2026-12-18, by probes outside the repository, on Telegram's Bot API 10.5, with the maintainer's bot: 72 silent sends to the maintainer's own chat, of which Telegram took 50 messages and 2 drafts and refused 20, each message deleted again but two, whose delete failed on the connection. The first 44 were asked before anything was built, the other 28 of the writer as built.

- `sendRichMessage` takes `{"chat_id": …, "rich_message": {…}}`, where `rich_message` has exactly one of `html`, `markdown` and `blocks`. The answer is the sent message, with `rich_message.blocks`.
- **The `markdown` form is unsafe for a model's words:** `<tg-button type="url" url="https://example.com">press</tg-button>` inside it became a real button, `<u>` real underlining, and `![](https://example.com/p.jpg)` was answered `400 RICH_MESSAGE_PHOTO_NO_MEDIA_FOUND`: Telegram's servers went to fetch the address.
- **The `html` form, with tags Actio writes and every text escaped, draws only what is written:** `&lt; &gt; &amp; &quot; &#39;` come back as the characters. Its parser is lenient: an unsupported tag (`<span>`, `<div>`) is dropped and its text kept, an unclosed tag is closed.
- Taken, and answered as the blocks one expects: `<p>`, `<b>`, `<i>`, `<s>`, `<code>`, `<a href="https://…">`, `<br>`, `<h1>` to `<h6>`, `<hr/>`, `<pre>…</pre>`, `<pre><code class="language-python">…</code></pre>` (the language kept, the code's line ends and indentation kept), `<ul>`, `<ol start="3">` (numbered from 3), `<li>` holding `<p>`s, a nested list or a `<pre>`, `<blockquote>` holding `<p>`, a list or another `<blockquote>`, and `<table><thead><tr><th>…</th></tr></thead><tbody><tr><td>…</td></tr></tbody></table>` with `align="left|center|right"` on a cell (also `style="text-align:right"`), inline formatting inside a cell.
- **A line end inside `<p>` is a space;** only `<br>` breaks a line there. Bare text without tags is one paragraph, its empty lines gone.
- A link's address: `https://…` is a link; `mailto:` an e-mail link; `tg://user?id=…`, `javascript:`, a relative one and `ftp:` were drawn as their text alone.
- Plain addresses in text are detected by default (`https://example.com/x`, `example.org`, `/new`, `@name`, `#tag`), and not with `skip_entity_detection: true`.
- **No address in a rich message was fetched by Telegram's servers** within 50 s: neither an `<a href>`, nor a detected plain address, nor an undetected one. The control, a plain `sendMessage` with previews on, was fetched within 1 s by `TelegramBot (like TwitterBot)`; a plain one with `link_preview_options: {"is_disabled": true}`, as Actio sends, was not. `sendRichMessage` has no parameter for previews.
- Limits, each a `400`: more than 32,768 characters of text, counted as characters (20,000 two-byte characters and 20,000 emoji were taken; markup isn't counted): `RICH_MESSAGE_TEXT_TOO_LONG`; more than 500 blocks: `RICH_MESSAGE_BLOCKS_TOO_MANY`; more than 16 levels, of blocks or of inline tags: `RICH_MESSAGE_DEPTH_INVALID`; more than 20 columns: `RICH_MESSAGE_TABLE_COLS_TOO_MANY`; nothing to show (`<p></p>`, white space alone): `RICH_MESSAGE_EMPTY`; an empty `html`: `RICH_MESSAGE_HTML_INVALID`.
- A plain message's 4,096 characters are counted as characters, not UTF-16 code units: 4,096 emoji were taken, 4,097 letters refused. `replies.cut` stays as it is, on the safe side.

Of the writer as built, after the review:

- **An answer of every construct,** with a button's tag and an underline's a model might write, was taken as one message of the blocks one expects, the tags as text, a picture as a link. Also taken: `<ol start="0">`, a link without a text, which is drawn as nothing, a tight item's text followed by a nested list, an empty cell. Refused as `RICH_MESSAGE_EMPTY`, and so sent as their text: a divider alone, an empty quotation, an empty item, an empty code block.
- **A list ten deep lost its innermost item, and Telegram took the rest:** the parser reads 20 levels, a list and its item two of them, and wrote nine items of ten, and of eleven. Telegram counts a list and its item as one level: it took the lists of seven to eleven, and refused a quotation seventeen deep (`RICH_MESSAGE_DEPTH_INVALID`), sixteen being taken. This is why a part with a list's item or a quotation at the parser's last level isn't written.
- **Tables whose short rows the parser fills up:** one of 256 columns and 256 rows of a letter each, 1,541 characters, was 65,792 cells, 0.23 s to read and 595,000 characters of HTML. Nineteen of them, 29,279 characters, were 1,250,048 cells: 6.0 s to read, 1.3 s to write, 11.3 MB of HTML, and 1.4 GB of memory at the most. A table of 20 columns and 500 rows, 10,020 cells, took 0.04 s to read. Counted on the text first, the nineteen are refused by the cut and by the writer in 2 ms together.
- **The parser raises an error of its own:** `> a|b`, `> -|-` and `>`, three lines without a line's end after the last, is an `IndexError` in markdown-it-py 4.2.0, with the library's own settings and tables on as with Actio's; with a line's end after it, it is read. Found by a property test run outside the repository over 30,000 texts made of tables' pieces, in which the count of cells never fell short of the parser's, and the parser raised on seven; a second 30,000 had the cut and the writer raise nothing but that the words aren't drawn.
- **A large body:** 96, 288 and 961 links of 1,000 characters each, bodies of 0.1, 0.3 and 1 MB, were taken; 3,846 links, 4 MB, were answered `413 Request Entity Too Large`.
- **How long the reading takes,** on the maintainer's machine, for 30,000 characters, the cut and the writing each: plain words 2 ms; a table of 20 columns 62 and 78 ms; asterisks and underscores 84 and 82 ms; open brackets alone 242 and 241 ms, the slowest of twelve kinds tried. An answer of 109,000 characters of ordinary Markdown took 138 ms to cut into its four parts.

## Revisions

### 2026-12-22: the longest part is its channel's, and the module writes a second form

Since [ADR 0084](0084-an-answers-markdown-is-written-in-whatsapps-own-marks.md), `actio.channels.drawing` also writes an answer's Markdown in the marks WhatsApp draws, `drawing.whatsapp_text`, read and refused by the same rules as Telegram's HTML but the bound on that HTML, which is Telegram's alone. How long a part may be is the channel's to say, told to its `Replies` (`drawn_at_most`): Telegram's is `drawing.DRAWN_AT_MOST`, 30,000 characters, as under "Decision", and nothing Telegram is sent changes, but for one mistake mended:

- **A picture's alternative text lost its escaped characters and its character references,** without a word: `![Tom &amp; Jerry \*new\*](…)` was drawn as a link whose text was "Tom  Jerry new". The parser leaves each of them a token of its own inside a picture, `text_special`, where everywhere else it joins them to the text around them, and the function that reads a picture's text (`_plain`) took the tokens it knew by name. It takes every token's content now, and Telegram is sent "Tom &amp; Jerry *new*". Found only now, by the review of the second writer, which reads a picture's text through the same function: the property that holds that no word is left out named the same token types as the writer, and so agreed with it.
