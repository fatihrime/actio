# 0056. A document is read in a process of its own and cut into passages

- **Status:** accepted
- **Date:** 2026-12-10

## Context

Since [ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md) an account uploads a document and Actio keeps it: a row in `documents`, its bytes in `document_contents`. Nothing read what a document holds. Phase 4 has Actio answer from documents ([ADR 0054](0054-texts-are-embedded-by-a-model-the-models-file-names.md)): the worker reads each document, cuts its text into passages, embeds them and indexes them, and a turn answers from them. This record is the first of those steps: a document read, and its text cut into passages, kept in a table of their own, and a document that says where its reading is. No vector, no index and no search: the next steps embed the passages and answer from them.

What the choice had to fit:

- **A file is anything its sender made.** A PDF can be cut off, locked, a scan, or written to make its reader crash; a Word file is a ZIP archive, which can unpack to gigabytes, and XML, which can declare entities that grow. Only the kind is known, told by the bytes ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md)).
- **The worker runs one job at a time on one event loop** ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)): its beat, which says it works, comes from that loop, and so does every other job, a conversation's title among them. Under `make dev` the worker is inside the API's process, whose loop serves the requests too.
- **The worker's container has 256 MiB,** a read-only root, and no capabilities (`compose.yaml`).
- **The model that will embed the passages, `bge-m3`, takes 2,048 tokens a text,** and how many tokens a character is depends on what it is (under [Measured](#measured)).
- **A job may run more than once,** from its start, after a stop or a worker that died, and with more than one worker twice at once (ADR 0024, revision "the queue looks after what its workers leave behind"): a handler is safe to repeat and to run beside itself.
- **What people wrote stays out of the log:** a document's name and its text alike.
- **One person maintains it, on a budget of nothing:** as few new dependencies as will do, each with a permissive license.

## Options considered

**What reads a PDF:**

1. **pdfplumber,** the plan's.
    - Con: on a PDF of 2,001 pages, 7.2 MB, it took 246 s and 3.9 GB of memory (under [Measured](#measured)); and it brings five more packages.
2. **pypdf,** in pure Python.
    - Con: 69 s and 252 MB on the same file.
3. **pypdfium2,** the bindings to PDFium, Chromium's PDF engine. Chosen: 5.7 s and 69 MB on that file.
    - Con: native code, which a hostile file can crash, and a crash takes its process with it: hence the process of its own, below.

**What reads a Word file:**

1. **python-docx, with lxml.**
    - Con: two packages; it opens every part of the archive, pictures included, whole in memory, so that a small archive that unpacks to gigabytes fills it; and its `paragraphs` leave a table's cells out.
2. **The standard library,** `zipfile` and expat, streamed, `word/document.xml` and, for the headings, `word/styles.xml`, and no other part. Chosen.

**Where a file is read:**

1. **In the worker's event loop.**
    - Con: a reading of seconds would hold the loop, its beats with it, and every other job.
2. **In a thread.**
    - Con: a thread can't be ended at a time limit, and a crash of PDFium's takes the worker with it.
3. **In a process of its own, one for each document.** Chosen.

**A document too long:**

1. **Read its first part.**
    - Con: an answer from it would say the document holds nothing about what its later pages say, without a word that they weren't read.
2. **Refused whole.** Chosen.

**How long a passage is, and whether passages overlap:**

1. **By tokens.**
    - Con: it takes the embedding model's tokenizer in the process.
2. **By characters, 1,200, and no overlap.** Chosen: a passage keeps its position, so a later step can take its neighbours.

**The documents kept before this step:**

1. **Left `waiting` for ever, marked failed, or found by a scheduled job.**
    - Con: one more job every ten minutes, for a case that ends with this migration.
2. **The migration defers their jobs.** Chosen.

**A job that fails:**

1. **Run again by the queue** (`again`, ADR 0024, revision "a job is run again after an error its listing names").
    - Con: a file that can't be read can't be read later either.
2. **The document says `failed`, and why.** Chosen.

## Decision

**The worker reads each document a job at a time, in a child process of its own, which `pypdfium2` reads a PDF in, and the standard library a Word file and a text; the child cuts the text into passages of at most 1,200 characters, under the headings above them, by one rule for every kind, 10,000 at the most, and answers them as JSON; the job writes them, and the document says `ready`, or `failed` and why. A document too long, of more than 2,000,000 characters or 10,000 passages, too slow or that can't be read is refused whole, and never tried again. The documents kept before this step are read too: the migration defers their jobs.**

**The module** `actio.knowledge.reading`, both sides of the reading:

- **the child,** `python -m actio.knowledge.reading KIND HEADINGS TEXT_AT_MOST`, reads one file from its standard input, and writes to its standard output either `{"passages": [[page, heading, text], …]}` or `{"failed_for": reason}`, never both, and ends. Before it reads anything it bounds itself: its address space to 512 MiB (`ADDRESS_SPACE_AT_MOST`, `RLIMIT_AS`), where the platform takes that bound, which Linux does and macOS refuses, and then it goes on without; on Linux, the first process the kernel kills where memory runs out, by writing 1000 to `/proc/self/oom_score_adj`, which a process may write of itself without any capability, since the bound is above the worker's container's 256 MiB, where the kernel acts first, on the process that weighs most by its own reckoning, which need not be the child; and an alarm 65 s after its start (`ENDS_ITSELF_AFTER_S`), a little after the parent's limit, so that a child whose parent died ends by itself. It writes nothing to disk, and nothing of a file's text to its standard error. At import it loads the standard library alone, and of Actio its packages' `__init__`: `pypdfium2` is imported where a PDF is read, so a Word file or a text never loads it;
- **the parent,** `reading.read(content, kind=…, name=…)`, starts the child with `sys.executable`, in a session of its own (`start_new_session`): under `make dev` a Ctrl-C at the terminal goes to the whole foreground group, and a child killed by it would make its document `unreadable`, so the worker ends the child itself. The child is started with an empty environment: the worker's holds the database's and Valkey's addresses with their passwords, and the cloud providers' keys, and the child runs native code on files anyone may send. That keeps them out of the child's own environment; a process of the same user can still read its parent's, through `/proc`, so it is one hindrance, not a wall. The child's standard error goes nowhere. It is given 60 s (`READ_WITHIN_S`); whenever the call ends early, past that time or cancelled, the child and whatever it started in its session are killed, by its group, and reaped, before the call returns or raises, and a cancellation goes on as it came. A child that ended in that very instant is passed over: once it is reaped, both platforms say so with `ProcessLookupError`, and before, macOS with `PermissionError`, where Linux says nothing. A child that ends with another status than 0, dies by a signal, writes more than 32 MB (`OUTPUT_AT_MOST`), answers more than 10,000 passages, which no child of ours writes, or answers anything but its JSON is `unreadable`: nothing a file can cause raises another error out of `read`. The 32 MB hold a document's text and its passages' headings, 4,000,000 characters at the most, 2,000,000 of text and 10,000 headings of 200, at six bytes each, as JSON escapes a character of the Basic Multilingual Plane, 24 MB, and the form; a document written mostly in characters outside that plane, twelve bytes each, can pass it, and is then `unreadable`. Every text and heading it takes is made storable (`actio.core.text.storable`), since JSON carries a U+0000, or half a surrogate pair, that a PDF can hold.

**The reasons** a document isn't read (`FailedFor`):

| Reason | When |
|---|---|
| `locked` | A PDF that needs a password, told by PDFium's own code for it, `FPDF_ERR_PASSWORD`, never by its error's words. One with an owner's password alone opens, and is read |
| `unreadable` | The file can't be read as its kind: any other error of PDFium's or of the reading; an archive without a readable `word/document.xml`, or whose XML is broken; a Word file's XML that declares a document type, which no Word file has and which is how entities are smuggled in; a child that crashed or answered rubbish |
| `no_text` | Read, and no passage came of it: a scan, blank pages, white space alone |
| `too_long` | More than 2,000,000 characters of text (`TEXT_AT_MOST`), or more than 10,000 passages (`PASSAGES_AT_MOST`), counted as they are read and made, where the reading stops: nothing of such a document is kept, never its first part |
| `too_slow` | Not read within 60 s |
| `error` | Actio's own: its reading began three times and was cut off each time, or failed for a reason no file causes |

**How each kind is read:**

- **a PDF,** page by page, `page.get_textpage().get_text_bounded()`, each object closed. PDFium gives a page's text as visual lines ended by `\r\n`, which become line breaks, and writes U+0002 in the place of a hyphen and a line break that broke a word, a control character, which the cut takes out with the others, so that the halves are joined. A page's text is what lies within its box: what its content draws beside the page isn't read (under [Measured](#measured): 49 lines of a page that draws 100,000). A page without text adds nothing. PDFium loads a page whole before any of its text is counted, so a page whose content unpacks to very much is ended by the child's memory's bounds, not by the count. A passage's `page` is the page its first character is on, from 1. A PDF has no headings Actio reads;
- **a Word file,** `zipfile` on the bytes, and expat on `word/document.xml`, a piece at a time, never the whole XML in memory and never a tree of it: a paragraph, `w:p`, is its `w:t` elements' text in order, a `w:tab` a tab, a `w:br` and a `w:cr` a line break, and deleted text, `w:delText`, is none. A paragraph inside another, as a text box's are, is a line of it. A heading is a paragraph whose style, by `word/styles.xml`, is named `heading 1` to `heading 9` or `Title`, names that are English in every language's Word where a style's id is not, or that has an outline level, 0 to 8, in itself or in its style: its level is the number, the outline level's plus one, `Title` 1. A table's row is one line, its cells' texts joined by ` | `, a cell's paragraphs by a space, and a table inside a cell is part of that cell's text. What stands inside `mc:Fallback` is skipped: Word writes a text box twice, and the second copy is there. A paragraph without text adds nothing. The characters of text are counted as they come, and so is the markup that makes text, each tab, line break, paragraph's end, cell and row one character: so an archive that unpacks to gigabytes of text stops after 2,000,000 of them, and so does one of paragraphs, tabs, breaks, cells or rows without end. Markup of other kinds isn't counted: a tag or a comment of gigabytes, which expat holds whole, elements nested very deep, runs and properties without end, what stands inside `mc:Fallback`, and all of `word/styles.xml` cost the child memory or time, and its own bounds end such a reading, its memory's or its time's;
- **a text,** UTF-8, a byte-order mark no text: paragraphs are what blank lines part. When the document's name ends in `.md` or `.markdown`, whatever the letters' case, its ATX headings are headings, one to six `#` at a line's start, after up to three spaces, then a space and the heading's text, the closing `#`s taken off, and never inside a fenced block of code, opened by three or more backticks or tildes. A heading's line is no part of the passages' text. Under any other name a text has no headings: a `# comment` of a script stays text. The kind is still told by the bytes alone; the name only says how headings are found.

**The cut** (`reading.cut`), the same for all three:

- a passage is filled with what follows in the document until the next piece wouldn't fit in 1,200 characters (`PASSAGE_MAX`), and then ends at the last paragraph break before the bound, else the last line break, else the last sentence's end, a `.`, `!`, `?` or `…` before white space, else the last white space, else at the bound itself. No overlap: the next passage begins where one ended;
- a heading ends the passage under way: no passage holds text from under two headings. A new page doesn't;
- a passage's `heading` is the path of the headings above it, outermost first, joined by ` > `, each made one line, a heading of level n replacing those of level n and deeper; over 200 characters (`HEADING_MAX`) the outermost are dropped first, and the nearest alone, if still longer, is cut to 200;
- white space is tidied: every control character but a line break and a tab is taken out, runs of spaces and tabs are one space, spaces at a line's ends go, three line breaks or more are two, a passage begins and ends with no white space, and a passage that would be empty isn't one;
- `position` counts a document's passages from 0, in its order;
- a document is cut into 10,000 passages at the most (`PASSAGES_AT_MOST`): the cut raises `too_long` at the first passage past it, and cuts nothing after it; the file has been read by then, within its own bound. 10,000 is a document of 2,000,000 characters in passages of 200 on average; each passage cost the process that takes them about 0.8 kB, before a row of it is written (under [Measured](#measured): 116 MB for 145,000), and the next step keeps a vector of about 4 kB for each. Without it, a Markdown file of 1.0 MB whose every line stands under a heading of its own gave 145,000 passages, and a Word file does it with less.

**The tables** (migration 0021):

- **`passages`:** `document_id`, deleted with its document, `position`, from 0, `page`, null or from 1, `heading`, null or text, and `text`, never empty, a check each for the three bounds; the primary key is `(document_id, position)`;
- **`documents` gains** `state`, `waiting`, `ready` or `failed`, `failed_for`, null or one of the six reasons, set exactly when `state` is `failed`, and `tries`, how many times a reading of it began, from 0. Each is held by a check, whose words a test holds to the code's;
- **the documents there were** are `waiting`, and the migration defers the job that reads each, oldest first, in SQL of its own: Procrastinate 3.11.0's own function, `procrastinate_defer_jobs_v1`, in the queue `default`, the document's id its one argument, as `jobs.defer` writes the same job, never through `actio.core.jobs`, whose code may change with a later version of the queue while this migration always runs on the queue as migration 0009 built it. Going back deletes the jobs of this name that haven't run, and drops the table and the columns.

**The job,** `read-document` (`documents.READ`):

- **deferred where the document is kept,** by `documents.keep`, in the same transaction, with the document's id alone, never in a savepoint: a document whose job the queue refused isn't kept, and its upload fails as any failed statement does;
- **listed in `actio.worker` without `again`:** no error of it is worth another try;
- **a run** (`documents.read`, which takes the database's session factory, as `titles.write` does, and no `now`, since it dates nothing): in a short transaction, the document's row held `FOR NO KEY UPDATE`; gone or no longer `waiting`, the run ends well; with three tries already (`TRIES_AT_MOST`), it is made `failed`, for `error`, without being read; else its try is counted and its bytes read. Then, holding no database connection, the file is read. Then the row is held again: gone meanwhile, or settled by another run, nothing is written; else its passages and `ready`, or `failed` with its reason;
- **`TRIES_AT_MOST` is at most `jobs.RUNS_AGAIN`:** the queue runs a job once and three times again, so its last run finds the tries used up and settles the document, which never waits for ever after stops or workers that died;
- **safe to repeat and to run beside itself:** a document is settled once, and has one set of passages;
- **a stop** kills the child, leaves the document `waiting` with its try counted, and the cancellation goes out as it came, so that the queue runs the job again;
- **an error nobody expected,** in the reading or in the writing, makes the document `failed`, for `error`, in a transaction of its own, and is raised on as it was, so that the job fails with its trace in the log; if even that can't be written, the first error goes on all the same;
- **the log:** one line an ending, `info` for a document read and `warning` for one that isn't, with its id, its kind, and how many passages or why. Never a name, never a word of the text.

**The API:** a document says `state` and `failed_for` (`DocumentOut`), in the upload's 201, `waiting`, and in its list and its read, as its row says. No route gives passages back.

**Only `actio.knowledge.reading` imports `pypdfium2`,** held by an import-linter contract: PDFium is read in the child alone. mypy takes what it gives as `Any`: it ships no types.

**Tests:**

- **the reading** (`apps/api/tests/test_reading.py`): through the real child, with files the tests write themselves, a PDF of several pages in Turkish letters, written by hand with its font named and not embedded, and each passage's page, a word broken across two lines joined and a control character gone, a locked one, one that is a PDF in its first line alone, one cut off and one without pages, blank pages with no text; a Word file made with `zipfile`, with styles whose ids aren't English, headings two levels deep, by name and by outline level, a table with a table in a cell, a text box written twice, a tab, a line break and tab stops that are none, and deleted text, one without styles, documents that declare a type, broken XML and no archive, empty paragraphs; a Markdown file's headings, a fenced `#` and the same bytes under other names; text a character past the bound, the parent's, told the child, in each kind and in characters, and as much as the bound read, a PDF's one line of exactly the bound among them; a Word file of empty paragraphs, of tabs, of line breaks and of empty cells past the bound, too long, and within it, with no text; a Markdown file of 10,001 headings with a line each, too long, and of 10,000, read; with stand-ins for the child, each known by the process the parent started, never by its own word, one that sleeps past the time limit, killed and reaped, one cancelled, killed and reaped, the cancellation going on, one that writes without end, also when its group can't be signalled any more as macOS says it, one that dies by a signal, and eighteen answers of rubbish or of another status, and one of 10,001 passages, each `unreadable`, one of 10,000 taken, the four reasons the child gives passed on, a U+0000 and half a surrogate pair made storable, a standard error that reaches neither the parent's nor its log, a session of the child's own, an environment without any of the parent's, a secret of the test's own among them, and what the child is told; as a process, the standard library alone loaded at import, `pypdfium2` by a PDF alone, the bounds, on Linux its score where memory runs out; what is empty, a paragraph or a PDF's page, adding no block to what a reading holds; the cut, each place a passage ends at, the bound at the bound, the headings' path and its bound, a page across a passage, the white space, and the passages' bound, at which it stops and asks for nothing after; and a property, with Hypothesis, that no passage is longer than the bound or empty, and that what isn't white space is all there, in order, once;
- **the job** (`test_reading_job.py`), against a stand-in reader: each branch of a run, each reason, a document gone before and while it is read, one settled already, the tries used up, by the run after the third, held to `RUNS_AGAIN`, two runs at once, a stop, no connection held while a file is read, an error of the reader and of the writing, and one whose failure can't be written either, the log's lines without a name or a word; and through the queue, with the real reader;
- **the upload, the tables and the migration** (`test_documents.py`, `test_documents_api.py`, `test_schema.py`, `test_worker.py`): a document kept `waiting` with its job deferred, and not kept when the queue refuses the job; the checks, and their words against the code's; passages deleted with their document, and kept at a guest's login; an upload read by a worker of the test, `ready` and `failed`, and no job for a refused one; the description; the worker's list; and documents at migration 0020, made `waiting` and deferred as the queue's own code defers, their jobs deleted going back, then read by a worker;
- **the whole stack** (`apps/web/e2e/documents.spec.ts`): the 3 MB upload's list compared whatever its reading's state; a PDF written by hand `ready`, and a file that only begins as a PDF `failed`, `unreadable`.

## Consequences

- **Easier:**
    - the next step embeds passages that are there, each short enough for its model, with its heading to say where it stands;
    - a file that crashes PDFium, hangs it or fills its memory takes a child down, never the worker;
    - a document says why it wasn't read, and its owner knows to upload it again.
- **Harder:**
    - each document starts a process, a Python of its own, before anything of it is read, and `pypdfium2` is native code in the image;
    - the worker holds a document's job for as long as its file takes, up to the minute;
    - the child's memory is the worker's container's: a reading that needs more than the container has left is killed by it, the child first, by the score it gives itself.
- **What it leaves:**
    - **a PDF's headings aren't read,** only its pages; a scan has no text, and nothing reads pictures;
    - **a PDF's text is in the order PDFium gives it,** and a real hyphen at a line's end is lost with the soft ones;
    - **a Word file's headers, footers, footnotes and comments aren't read,** nor a Markdown heading written by underlining;
    - **a document over 2,000,000 characters, or of more than 10,000 passages, is refused whole,** a Word file's markup that makes text counted among its characters;
    - **a Word file's other markup isn't counted,** nor is a PDF's page before PDFium has loaded it whole: a file made to cost memory that way is ended by the child's bounds, as `unreadable`, and one written mostly in characters outside the Basic Multilingual Plane can pass the 32 MB of the child's answer, `unreadable` too, where it was only long;
    - **the child's empty environment is one hindrance, not a wall:** a process of the same user can still read its parent's;
    - **a failed document is never tried again:** its owner deletes it and uploads it again;
    - **a document can stay `waiting`:** one whose job failed before anything of it could be written, the database away at the job's first statement, or each of the queue's four runs cut off before its own, has no job left, and nothing looks for documents left waiting: its owner deletes it;
    - **the worker runs one job at a time,** so a title waits while a document is read, up to the time limit;
    - **on macOS, under `make dev`, the child's memory has no bound:** macOS takes neither the address space's bound nor the score, and a PDF of 24 kB took the child to 1.3 GB there, one of 1.2 MB to 3.7 GB, until its alarm ended it (under [Measured](#measured)). In the image's Linux each was ended within two seconds;
    - **`ready` means read and cut,** until the next step, which embeds;
    - **nothing shows a passage to anyone yet.**
- **How to reverse it:** migration 0021 down, which drops `passages` and the three columns and deletes the jobs that haven't run; `actio.knowledge.reading`, `documents.read`, `READ` and `TRIES_AT_MOST` and the deferral in `documents.keep`; the job in `actio.worker.listed`; `state` and `failed_for` in `DocumentOut`, and `make openapi`; `pypdfium2` with `uv remove`, its contract and its mypy setting in `pyproject.toml`, and its row in `THIRD_PARTY_NOTICES.md`; the tests above; and the rules in `conventions/api/documents.md`, with their opening words in `apps/api/AGENTS.md`.

## Measured

On 2026-12-10, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository; the machine's load was 5 to 6 meanwhile.

**Reading a PDF,** each library in a process of its own, the file's bytes in memory first (seconds, and the most memory the process held):

| File | pypdfium2 5.15.2 | pypdf 7.3.1 | pdfplumber 0.11.11 |
|---|---|---|---|
| 5 pages, 68 kB | 0.45 s, 46 MB | 1.47 s, 95 MB | 0.82 s, 95 MB |
| 51 pages, 225 kB | 0.17 s, 35 MB | 1.74 s, 48 MB | 5.2 s, 414 MB |
| 501 pages, 1.8 MB | 1.44 s, 44 MB | 17.2 s, 94 MB | 56.0 s, 2,308 MB |
| 2,001 pages, 7.2 MB, 6.9 million characters | 5.7 s, 69 MB | 69.1 s, 252 MB | 245.7 s, 3,920 MB |
| A paper of 15 pages, 2.2 MB | 0.28 s, 50 MB | 0.39 s, 57 MB | 1.12 s, 135 MB |
| 3 pages that are pictures alone | 0.02 s, no text | 0.06 s, no text | 0.05 s, no text |

The files were printed by Chromium from fictional text in English and Turkish, but the paper, a public one. pypdfium2 read Turkish letters, a table's rows as lines, and two columns one after the other.

**Files that can't be read, pypdfium2:** one under a password, one cut off after two fifths, one that is a PDF's first line and then random bytes, and one without pages each failed within 0.03 s, the first with PDFium's password error (code 4), the others with its format error (code 3); one with an owner's password alone was read; 20,000 blank pages were read in 0.28 s, with no text.

**As a child process in the image's own Linux** (`python:3.13.18-slim-trixie`, aarch64, glibc 2.41, the `manylinux_2_17_aarch64` wheel; a container with 256 MiB, a read-only root, no capabilities): the 2,001 pages in 7.3 to 7.6 s from the child's start to its end, the child's address space 52 MB at its most and its memory 42 MB; a bound on its address space of 1,024, 512, 256 or 128 MiB changed neither; the 5 pages 0.21 s; the container held 71 MB at its most. macOS refuses the bound (`ValueError: current limit exceeds maximum limit`).

**A Word file, the standard library against python-docx 1.2.0** (a file python-docx wrote: 27 paragraphs, 5 headings, a table): 12 ms against 48 ms; python-docx's `paragraphs` gave 21, without the table's cells. An archive of 2 MB whose document unpacks to 2 GB of one letter was refused after 5 ms, at the 2,000,000th character; a document type declaration at once.

**`bge-m3`'s tokens for 1,000 characters** (Ollama 0.40.16, `/api/embed`, told not to cut): English 235, Turkish 255, Turkish in long words 261, German 193, Arabic 262, code 317, digits 396, punctuation 418, table rows 487, Chinese 689, URLs 693, hex 749, emoji 1,003. So, for every kind of text measured, a token a character at the most, emoji's: a passage with its heading, 1,400 characters, stays below the model's 2,048 tokens.

**PDFium's mark of a word broken across lines:** U+0002 in the hyphen's and the line break's place, 16 times in the paper (`transduc`, U+0002, `tion`); it also stands for a real hyphen at a line's end (`English`, U+0002, `to-German`), so joining the halves makes that one word.

**A PDF written by hand,** 1.5 kB, Helvetica named and not embedded, the Turkish letters Latin-1 lacks by their glyph names in the encoding's `/Differences`: read back letter for letter. One that says it is encrypted, with strings no password matches: PDFium's password error.

**A document's passages, before they were bound** (through `reading.read`, with the real child; the machine's load was 7 to 8): a Markdown file whose every line stands under a heading of its own gave 20,000 passages from 140 kB, and the process that called `read` held 54 MB at its most, from 31 MB; 100,000 from 700 kB, 118 MB, from 36 MB; 145,000 from 1.0 MB, 155 MB, from 39 MB, about 0.8 kB a passage; with 250,000, from 1.75 MB, the answer passed 32 MB, and the document was `unreadable`. The worker's container has 256 MiB, and the insert of the rows comes on top.

**With the bound,** the same kind of file, the machine's load 3 to 4: 10,000 passages, and the process that called `read` held 41 MB at its most, from 31 MB; with 10,001 headings `too_long`, 30 MB before and at its most; the file of 145,000 `too_long` after 0.3 s, 39 MB before and at its most.

**Where memory runs out, in the image's own Linux** (as the user 10001, with a read-only root, no capabilities, 256 MiB and no swap): a child wrote 1000 to `/proc/self/oom_score_adj`, and the file read back 1000. Beside a parent that held 100 MB, a child that took memory without end was killed, status -9, with the score and without it, and the parent lived: the child was the heavier of the two. Beside a parent that held 170 MB, more than the child had when the limit was reached, the kernel took the parent when the child's score was left alone, twice of two, and the container ended with status 137; with the score at 1000 it took the child, twice of two, and the parent lived.

**Files made to cost memory, through `reading.read` in the built image,** under the worker's container's limits (256 MiB, no swap, a read-only root, no capabilities, the user 10001), one after another in one process, which lived through all of them:

| File | What came of it | After |
|---|---|---|
| The 5 pages, 68 kB | 17 passages | 0.4 s |
| A PDF of 158 pages, 9.7 MB, most of it pictures | 15 passages, the container at 81 MB at its most | 0.7 s |
| A PDF of 24 kB whose one page draws 100,000 lines, 6.8 MB of content unpacked | `unreadable`: the kernel killed the child | 1.5 s |
| A PDF of 1.2 MB whose one page draws 5,000,000 lines, 340 MB unpacked | `unreadable`: the kernel killed the child | 1.0 s |
| The Word file of 2 MB that unpacks to 2 GB of one letter | `too_long` | 0.4 s |
| The 501 pages, 1.7 million characters | 1,502 passages | 2.2 s |
| The 2,001 pages, 6.9 million characters | `too_long` | 2.3 s |

**The same two PDFs on macOS,** where neither bound is taken, the child alone, by the system's own count of its memory: the page of 100,000 lines took it to 1.33 GB, and it answered passages, since PDFium gave 2,987 characters of that page, 49 lines, those within the page's box; the page of 5,000,000 lines took it to 3.67 GB, and it ended after 66 s without an answer, its alarm being set for 65 s.

**On the stack itself** (`make up`, built from this step's tree; the worker's container has 256 MiB, and Docker Desktop lends a container swap beyond its limit). Times are from an upload's start to the first read of the document that said so, asked every 0.1 s:

- **The documents kept before:** two uploaded while the stack still ran the last step's code were read after the migration, by the jobs it deferred, the older first: one `ready`, 17 passages, its job 0.49 s, and one `failed`, `locked`, its job 0.36 s.
- **Read:** the 5 pages after 0.46 s; a Word file after 0.45 s, each passage under its headings' path; a Markdown file after 0.45 s, with its headings, and the same bytes under a name ending in `.txt` with none, its `#` lines text; the paper of 15 pages after 0.61 s, 39 passages; one with an owner's password alone; the PDF of 9.7 MB after 0.75 s; the 501 pages after 2.37 s, 1,502 passages; a Markdown file of 1.8 million characters after 0.69 s, 2,000 passages.
- **Refused, each with its reason:** a PDF under a password, one cut off, one of a first line alone, a scan, 20,000 blank pages, a Word file of 5.3 million characters, one with a document type, a Markdown file of 2.4 million characters, a text of 9.9 MB and white space alone, each within 0.9 s; the 2,001 pages after 2.56 s.
- **The worker's container** held 86 MB at rest, 163 MB at its most after the largest files that are read, and 185 MB after the refused ones.
- **The two PDFs made to cost memory** were `unreadable` after 1.7 s and 1.0 s. The container was at its limit meanwhile, 1,255 times by its own count, and killed nothing: it was lent swap, and the child's own bound on its address space ended the child. The worker wasn't started again, and read the documents after them as before; its log held one line a document, an id, a kind and a count or a reason, and no trace.

**On uvloop,** the loop the worker runs on inside the API's process (`--role all`), on macOS: a PDF read through `reading.read`, a reading cancelled, whose cancellation came out as it was and whose child was gone, and one past its time, `too_slow`.

**`os.killpg` of the group of a child that has ended and that nobody waited for yet:** on macOS, `PermissionError` (errno 1); on Linux, nothing. After the child is reaped, `ProcessLookupError` on both.

**An empty environment,** on macOS: the child read a text and a PDF, status 0.

## Revisions

### 2026-12-10: a document is embedded after it is read, and a token a character is not the most

The next step embeds a document's passages ([ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md)), and two things this record says change with it.

**`ready` means embedded now.** The reading's last step writes the passages and makes the document `embedding`, not `ready`, its tries back to 0, and defers the job that embeds them, in the same transaction; that job makes it `ready` once every passage has its vector. So `ready`, in the decision, under "The API" and in the table of reasons, is now "read, cut, and every passage has its vector"; `tries` counts the readings of a `waiting` document and the embedding's tries of an `embedding` one; and `error` covers a document whose passages couldn't be embedded. "`ready` means read and cut, until the next step, which embeds", under "What it leaves", no longer holds. A reading that gives no passage is `failed`, for `no_text`, as before.

**"A token a character at the most" was true of the kinds measured then, and is not true of every character.** Under "Context", "Measured" and the cut, this record said that `bge-m3` counted a token a character at the most, so that a passage with its heading, 1,400 characters, stays below the model's 2,048 tokens. The kinds of text measured then, English to emoji, do. Characters that the model's tokenizer writes out as several don't: 1,402 characters of ligatures, of vulgar fractions, of parenthesized numbers, of Arabic presentation forms or of U+FDFA were each refused by Ollama 0.40.16 as over the model's 2,048, and squared katakana words counted 1,873 tokens, roman numerals 1,754 (ADR 0057, "Measured"). It surfaced now because the step that embeds measured what it sends. The cut stays as it is: what is embedded of a passage is written out as Unicode's form NFKC and cut at 1,600 characters, which every kind tried passed, 1,603 tokens at the most.

The rest of this record stands.

### 2026-12-11: a document that failed, or stayed waiting, is cleared away after an hour

Two items under "What it leaves" say less than holds now ([ADR 0060](0060-a-document-goes-with-the-last-conversation-that-holds-it.md)). "A failed document is never tried again: its owner deletes it and uploads it again" still holds, and a failed document its owner leaves alone is deleted by a job of the worker's once an hour has passed since its upload, as every document that no question brought is. Of "a document can stay `waiting` … nothing looks for documents left waiting: its owner deletes it", the end no longer holds: no question can bring a document that isn't `ready`, so that job clears a document left `waiting` too, an hour after its upload. Nothing reads it again. The rest of this record stands.

### 2026-12-18: a document of the knowledge base is never cleared away

The revision above holds of an account's documents alone ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)). A document of no account, one of the installation's knowledge base, is read as any document is, and the worker's job never clears it away: one that failed, or stayed `waiting`, stays until the next load replaces it, or `actio knowledge --none` empties the knowledge base, and `actio knowledge` says which it is. The rest of this record stands.
