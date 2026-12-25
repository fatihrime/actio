# 0055. A document is uploaded and kept in Postgres

- **Status:** accepted
- **Date:** 2026-12-10

## Context

Phase 4 has Actio answer from documents ([ADR 0054](0054-texts-are-embedded-by-a-model-the-models-file-names.md)): an account uploads a file, the worker reads it, cuts it into passages and embeds them, and a turn answers from its conversation's documents. This record is the first of those steps: a document uploaded and kept, listed, read and deleted. Nothing reads what a document holds yet.

What the choice had to fit:

- **The API and the worker share no volume,** and each container runs with a read-only root file system (`compose.yaml`, [ADR 0005](0005-container-images.md)). The worker must read what the API kept, and its one way to the API's data is the database.
- **An account owns what it made, and takes it along when it goes:** a guest that ran out is deleted by the sweep, `sessions.delete_expired`, in one statement, and the database deletes what points at it ([ADR 0009](0009-sessions-in-the-database.md)). Nothing of a deleted account may be left behind.
- **Every body the API takes is JSON, read whole** (`Body`, [ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md), revision of 2026-11-20), and the proxy refuses a body over 2 MB on the API's routes before the API reads it ([ADR 0023](0023-answers-that-wait-their-turn.md)). A file is larger, and isn't JSON.
- **The database's pool has ten connections,** five and five over (`actio.core.database`), for every request of the API: a request that held one while a file came slowly would hold it from all the others.
- **How many things an account may have is its plan's to say,** asked through `Plans.plan_for`, and counted under the account's row, as API keys are ([ADR 0033](0033-api-keys-kept-as-their-hashes.md), [ADR 0020](0020-usage-limits-on-turns.md), revision "an account has a plan of its own").
- **A route that anyone with a session can call counts the attempt before its work** ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md)).
- **A file's name is what people wrote,** and a later step shows it to a model as a passage's source.
- **One person maintains it:** no new dependency, and no new service.

## Options considered

**Where a file's bytes are kept:**

1. **A folder, each file under its hash, with an adapter for an object store such as S3,** the plan's first sketch.
    - Con: the API and the worker would need a volume they share, writable by the API, where each container now has a read-only root and nothing shared.
    - Con: a deleted account's files are deleted apart from its rows, outside their transaction: a sweep that deletes guests would have files to find and delete, and a crash between the two leaves one or the other.
    - Con: an object store is one more service to run, or to pay for.
2. **In Postgres, in the document's row.**
    - Con: every read of a row, a list of an account's documents among them, would carry its file.
3. **In Postgres, in a table of its own beside the documents',** `bytea`, as Postgres makes the column. Chosen.
    - Pro: the worker reads what the API kept through the database it has already; an account's documents go with it in the same transaction; a list never carries a file, and one function reads them.
    - Con: the database's dump holds every document, and a file is whole in memory where it is written and read (under [Measured](#measured): 10 MB in 0.12 s and 0.14 s).

**How the column keeps it:** Postgres's default for `bytea`, which compresses a long value where that saves room and keeps it apart from the row, or `EXTERNAL`, which only keeps it apart. The default, for the room (under [Measured](#measured)): on bytes that don't compress `EXTERNAL` was faster, to insert, 97 ms against 118 ms, and to read, 127 ms against 138 ms; on text it was slower to insert, 100 ms against 83 ms, and five files of 10 MB of text took 51.9 MB on disk, where the default's took 0.7 MB, some 70 times less.

**How a file is sent:**

1. **A multipart form,** as an HTML form sends a file.
    - Con: reading it takes a parser, a new dependency, and buys nothing: a page sends a `File` as a request's body as it is.
2. **The request's body, as it is,** and the file's name beside it, `POST /api/documents`. Chosen.
    - Con: the one body of the API's that isn't JSON.

**Where the file's name goes, beside such a body:**

1. **In the query,** `POST /api/documents?name=…`.
    - Con: the API's server writes an access line for every request, with its path and its query (uvicorn's `get_path_with_query_string`), so every upload, kept or refused, would write its document's name into the log, as the first build of this step did; and so may any proxy in front of the API that logs the requests it passes.
2. **In a header of its own, `Document-Name`,** percent-encoded as UTF-8, as a page's `encodeURIComponent` writes it, since a header's value is ASCII. Chosen.
    - Con: a header no browser sends by itself; a page and a program each set it.

**How large a file may be:**

1. **A size for each plan.**
    - Con: the proxy's bound would be the largest plan's for everyone, and the API's own bound one more number of the plan's.
2. **One size for the installation, 10 MB.** Chosen.

**Where a file too large is refused:**

1. **At the proxy alone.**
    - Con: the API's own port is reached without the proxy too, under `make dev`, and the API would read whatever it is sent.
2. **In the API alone.**
    - Con: the proxy's 2 MB refuses a file before the API sees it.
3. **Both: the proxy with a bound of its own at the upload's path, and the API by the length a request says, and by what it sends.** Chosen.

**How the proxy tells the upload's path:**

1. **Caddy's path matcher.**
    - Con: it ignores the letters' case, merges doubled slashes and resolves dots before it matches: `/API/documents` and `/api//documents` would get the larger bound, where the API answers another route, or none.
2. **An expression on the request's path, as `@gateway` is** ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), revision of 2026-12-03): the path percent-decoded, as the API's server hands it to the app, and nothing else tidied. Chosen.

**How a file's kind is told:**

1. **By its name, or by the request's `Content-Type`.**
    - Con: whoever sends says what they like, and the reading chosen by it would meet something else.
2. **By its bytes, with Python's `zipfile` for a Word file's archive.**
    - Con: opening an archive builds an object for each of its entries: a hostile one has as many as its bytes hold.
3. **By its bytes, a search of them:** a PDF's header, a ZIP's first bytes and the two names a Word file's archive holds, which an archive keeps uncompressed, or UTF-8 that decodes. Chosen.

**How many documents an account may keep:**

1. **No number.**
    - Con: the rows, and the bytes, grow without a bound.
2. **A number the plan says, `documents`, from 0 to 100.** Chosen. Unlike API keys, a guest may keep documents when its plan says so.

**How two uploads of one account are counted:**

1. **Under the account's row held `FOR UPDATE`,** as an API key is made.
    - Con: a new conversation of the same account checks that its account is there with `FOR KEY SHARE`, which `FOR UPDATE` makes wait for as long as the file takes to be written, 0.1 s for 10 MB.
2. **Under the account's row held `FOR NO KEY UPDATE`.** Chosen: two uploads of one account wait for each other, and nothing else of the account does.

## Decision

**A document is the request's body, its kind told by its bytes, its name a header, percent-encoded, and cleaned to one line, and it is kept in Postgres: its row in `documents`, its bytes in `document_contents`, which one function reads. An installation takes a file of at most 10 MB, which the proxy holds at the upload's path alone, and the API by the length said and by what is sent, holding no database connection while it reads. A plan says how many documents an account, a guest's included, may keep, counted under the account's row; an upload is counted against the account before its work, as a question is. A guest that logs in hands its documents to its account. Nothing reads a document's content yet.**

**The module** (`actio.knowledge`, a layer of its own between `chat` and `catalog | identity | usage`, which never imports the web framework): its tables point at `users`, by the class, and a later step's `chat` will point at its own. Tables in `actio.knowledge.models`, listed in `actio.tables`; rules in `actio.knowledge.documents`, which never commits and takes the time as `now`; routes in `actio.api.documents`.

**The tables** (migration 0020):

- **`documents`:** `id`, made by `NewId`; `user_id`, deleted with its account; `name`; `kind`, held to `pdf`, `docx` and `text` by a check constraint; `byte_count`, how long the file is in bytes, held above 0 by another; `uploaded_at`. An index on `user_id`, `uploaded_at` and `id` finds an account's documents, newest first.
- **`document_contents`:** `document_id`, its primary key, deleted with its document; `content`, the bytes, as `bytea` with Postgres's default storage.
- **No state, no hash and no conversation:** nothing in this step would write or read them.

**The kind** (`documents.kind_of`, the bytes alone):

- `pdf`: `%PDF-` begins and ends within the first 1,024 bytes, where PDF readers look for it;
- `docx`: the bytes begin as a ZIP's, `PK\x03\x04`, and hold the names `[Content_Types].xml` and `word/document.xml`;
- `text`: the whole is UTF-8, a byte-order mark allowed, and holds no U+0000, whose one byte, 0, UTF-8 writes for nothing else. Checked 64 KiB at a time (`CHECKED_BY`), a character cut by the edge of one taken up by the next, and never decoded into the whole text: the file isn't held twice. Markdown is text, and so is a CSV or a source file;
- anything else is none. Asked in that order. It is a sniff that chooses who reads the file later: whether a PDF opens is that reading's to say, and nothing here opens or parses a file.

**The name:** the header `Document-Name`, required, percent-encoded as UTF-8, as `encodeURIComponent` writes it, and never the query, which the server's access line writes. Read strictly (`urllib.parse.unquote`, its errors strict): a character outside ASCII, which no percent-encoding writes, and a percent-encoding that isn't UTF-8, are a 422 of their own words (`NAME_SENT`), and so is a header longer than 8,192 characters (`NAME_SENT_MAX`), before any of it is decoded, since a name's refusal counts no attempt and nothing else paces it (under [Measured](#measured)); a `+` is a plus, a sign `%` with no two hex digits after it is that sign. Then cleaned by one function (`documents.cleaned`): made storable (`actio.core.text.storable`), then only what follows its last `/` or `\`, the characters that change the direction it is shown in taken out, U+202A to U+202E and U+2066 to U+2069, where `Velora`, U+202E and `fdp.exe` are shown as `Veloraexe.pdf`, and Unicode's other format characters left, the joiners among them, which belong to names in some scripts; every control character (Unicode's category `Cc`) made a space, runs of white space made one space, and the spaces around it taken away; then 1 to 255 characters, or 422 (`NAME_RULE`). Each 422 names `header.document-name`, in words that never repeat the name. A name is one line. No line of the log holds a name: ids and kinds alone, and this step writes none.

**The limits:**

- **`documents`** in a `[plans.<name>]` table: how many documents an account on the plan may keep at once, a whole number from 0 to `MAX_DOCUMENTS`, 100, taken only as TOML writes it. Left out, or 0: none, as `api_keys`. The shipped file and the example's give `guest` 3, `free` 20 and `dev` 100; the end-to-end stack's `guest` 3 and `free` 20.
- **The count is checked where the document is kept:** the account's row held `FOR NO KEY UPDATE`, then the account's documents counted, then the two rows written (`documents.keep`). At the plan's number, or past it, 409, in the words a key's refusal has: how many, the plan's title, and to delete one, or so many, first.
- **An upload is counted against its account before its work,** `limits.upload`, in a bucket of its own, `limit_uploads_per_user`, `60/hour` (`ACTIO_LIMIT_UPLOADS_PER_USER`), and refused with "Too many uploads in a short time." and the wait, a 429 of the limit `uploads`, which `GET /metrics` counts.
- **The size:** `documents.MAX_BYTES`, 10,000,000 bytes, as Caddy counts `10MB`, the same on every plan.

**The routes** (`actio.api.documents`, each with a session, a guest's included):

| Route | Answers |
|---|---|
| `POST /api/documents` (`upload_document`), the file as the body, its name in `Document-Name` | 201, the document: `id`, `name`, `kind`, `byte_count`, `uploaded_at` |
| `GET /api/documents` (`list_documents`) | `documents`, newest first; `at_most`, how many the account's plan lets it keep, 0 for none; `bytes_at_most`, the largest file taken |
| `GET /api/documents/{document_id}` (`get_document`) | the document; 404 for one that isn't the account's, or isn't there |
| `DELETE /api/documents/{document_id}` (`delete_document`) | 204, the document and its bytes gone, no way back; 404 as above |

- **An upload refuses, in this order, keeping nothing:** no session, 401; a name that can't be read or kept, 422, and the framework's 422 for none at all; a plan that allows none, 403, `Your plan, "Guest", allows no documents.`, neither of which counts an attempt; then the attempt is counted, and past the pace 429, of which nothing of the body is read; a length said over the bound, 413, nothing read; the body read, 413 at the first piece past the bound, and 422 for none; a kind that is none of the three, 415; then, in one transaction, the account's row, the count, 409, the two rows and the commit.
- **An account gone while its file came,** a guest that logged in to its account from another tab, or that the sweep deleted, has no row to hold: `documents.keep` says so by an error of its own (`AccountGoneError`), and the route answers the 401 of a request without a session, in its words, keeping nothing. Without it, the insert failed on the foreign key, a 500 with a trace.
- **The body's own `Content-Type` is not read,** and the API's description says it as `application/octet-stream`, binary, the one request body of the API's that isn't JSON, nor a `Body`: the test that every route's body is one names it as the one exception ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md), revision of 2026-12-10).
- **No route gives the bytes back.** The worker will read them through `documents.content_of`, by the document's id, exactly as they came.
- **A client that hangs up while its file is read** is answered the empty 499 that nobody reads, as the gateway answers a program that hung up: never the 500 of a mistake of the API's own, and nothing is kept.

**The bound, in three places:**

- **The proxy** (`deploy/caddy/Caddyfile`): two `request_body` bounds inside `handle @api`, by matchers that exclude each other, `@upload`, an expression that asks whether the request's path, percent-decoded, is `/api/documents`, exactly, and `@not_upload`, the very same with `!=`: 10 MB for the one, and 2 MB as before for every other path the API is sent. In `handle_errors 413`, `handle @upload` comes first, with a problem document in the API's own words, `TOO_LARGE`: "This file is too large: Actio takes a document of at most 10 MB." `/api/%64ocuments` gets the upload's bound, which is right, since the API's server hands the app the route's own path for it; `/api/documents/`, `/API/documents`, `/api//documents`, `/api/x/../documents`, `/api/documents/abc` and `/api/documents%2F` keep the 2 MB.
- **The API, by the length a request says,** before any of it is read.
- **The API, by what is sent,** read piece by piece (`request.stream()`) into one buffer, whatever length was said, and refused at the first piece that would take it past the bound: no more than the bound and a piece is read from the client, and the pieces are never joined into a second copy.

**No database connection while the body is read:** the session's read, `CurrentPrincipal`, has ended its transaction by its commit, and nothing of the route asks the database before the file is whole; the transaction that counts and keeps it begins after.

**A guest that logs in to its account hands its documents over** with its conversations (`documents.move_all`, called where `conversations.move_all` is). Nothing is refused for the count then: the count refuses a new upload alone.

**Tests:**

- **the rules** (`apps/api/tests/test_documents.py`): the kinds' table, a PDF's header at byte 0, at 1,019, ending at the 1,024th, and at 1,020 and 1,024, after bytes no text has, a Word file's archive made in the test, one that isn't a Word file, a spreadsheet's, which holds the first of the two names alone, and one that holds the second alone, text with and without a byte-order mark, in UTF-16, in Latin-1, with half a surrogate pair and with U+0000, a character cut by the edge of the bytes checked at a time, text that ends half-way through a character, a byte no UTF-8 has and a U+0000 past the first bytes checked, and no bytes; the names' table, a path of either slash, line breaks, a line separator, a C1 control, U+0000, half a surrogate pair, the characters that change a name's direction, at the ends of their two ranges, and the two joiners, which stay, 255 and 256 characters, and nothing left; a document kept with its bytes apart, exactly; the number an account is told and fewer, keeping nothing of a refused one; another account's not counted; an account's own, newest first, two of one moment by their ids; found and deleted by its account alone, its bytes with it; handed from a guest to its account whatever it may keep, and a third account's left its own; an account that is gone, keeping nothing; gone with a guest the sweep deleted, and with a deleted account, bytes and all; the database's two checks, and the kinds its check names, exactly the code's; the largest file whole; and an upload under way holding a second of the same account, which waits, and no new conversation of it, which doesn't;
- **the routes** (`apps/api/tests/test_documents_api.py`): the main path, member by member, by the test's clock and ids; newest first; the kind by the bytes whatever the name or the type; the bytes as they came; the names, read from their header as UTF-8, a plus a plus, and their refusal, a header that can't be read or a name that can't be kept, in words that never repeat them; over a real server with the API's own log config, an upload kept and three refused, and no line of the log, access lines among them, that holds the name, written or encoded; each refusal in its order, and what it reads, by a body sent from the test's own generator: a plan with none and a name that can't be kept counting no attempt, the pace reading nothing, and each account paced on its own, a length said too long reading nothing, a body past the bound with no length or a smaller one read no further, exactly the bound kept and a byte more refused, no bytes, the kinds that are none, the plan's number, and two uploads at once one short of it, while the test holds the account's row: one kept and one refused; no connection held while a body waits half-way; an account deleted while its body waits half-way, answered 401 and keeping nothing; another account's document neither found, deleted nor listed; a guest's documents its account's after its login, and counted; every route's 401; a client that hangs up, over a real connection, counted as the 499 and keeping nothing; and the description, with the body and the header;
- **the plans file's member** (`apps/api/tests/test_plans.py`), the setting (`test_settings.py`), the limit's word (`test_metrics_api.py`) and the one body that isn't a `Body` (`test_unstorable.py`): left out it is 0, 0, 1 and 100 taken, and −1, 101, a word, a number in quotes, a fraction and a yes refused; the shipped files' and the end-to-end stack's numbers; the bucket's default; a refused upload counted as `uploads`, alone and among the page's other refusals; the upload's body described as bytes, and left out of the routes whose body must be a `Body`, by name;
- **the proxy** (`deploy/tests/test_compose_policy.py`, `deploy/tests/test_proxy.py`): the two expressions' text against the route's path, the bounds against `MAX_BYTES` and the largest question, the upload's refusal against `TOO_LARGE`; and the proxy in its pinned image, with the tree's Caddyfile, before a server of the test's own that reads every body whole: 3 MB passed at the upload's path as each of its spellings, exactly 10 MB passed by its length and in chunks, a byte more refused in the API's words by its length and in chunks, 3 MB at another path, at the gateway and at the spellings that aren't the upload's refused with the 2 MB in their form, and 2 MB and a byte in chunks refused elsewhere where 2 MB passes;
- **the whole stack** (`apps/web/e2e/documents.spec.ts`): a guest uploads 3 MB that begin as a PDF, named by `encodeURIComponent`, finds it listed with `at_most` and `bytes_at_most`, and deletes it; 10,000,001 bytes are refused 413, as a problem document in the upload's words, the proxy's own, which says no `Cache-Control` where the API's answers say `no-store`.

## Consequences

- **Easier:**
    - the worker reads a document's bytes through the database it has, by the document's id, and a turn finds an account's documents by a query;
    - an account's documents go with it, bytes and all, in the transaction that deletes it, a guest's that ran out among them;
    - a backup of the database is a backup of the documents.
- **Harder:**
    - the database grows by every document's bytes, compressed where they compress, and its dump with it;
    - the API holds a file whole while it keeps it, and the worker will while it reads it;
    - the proxy has two bounds, which a test holds to the API's numbers.
- **What it leaves:**
    - **a document is in no conversation yet,** and one never sent with a message is kept until its account deletes it: the attach, and the clearing away, come with the turn's step;
    - **nothing reads a document yet,** nor says whether the installation has a model that embeds (ADR 0054's own item);
    - **in Firefox a body over the proxy's bound gets no answer a page can read** (under [Measured](#measured)), so the page will check a file's length first, from `bytes_at_most`;
    - **a document is whole in the API's memory while it is uploaded and kept, and nothing bounds how many are under way at once:** each file of 10 MB under way took the API's container about 15 MB, and the pace lets one account send sixty at once, which pressed the container against its 512 MiB for 18 s (under [Measured](#measured)). It answered every one of them, with memory the machine lent it beyond its limit; what a machine that lends none does then wasn't tried, and the API's container doesn't start again by itself. A bound on the uploads a process reads at once is left, with a time limit on a body, which that bound needs;
    - **a body sent slowly holds its request for as long as it is sent,** as every route's does, though no database connection;
    - **a document kept in the instant its guest logs in to an account can go with the guest:** the login hands the guest's documents over in one statement and ends the guest in a later one, and a document whose transaction ends between the two is the guest's still, and is deleted with it, after its 201. Read from the order of the statements, not seen; a conversation started in that instant goes the same way;
    - **the bytes are in the database,** so its dump holds every document, and there is no object store;
    - **a document's bytes can't be had back through the API;**
    - **text in another encoding than UTF-8, and other kinds of file, are refused;**
    - **a plan says how many documents, and not how large.**
- **How to reverse it:** migration 0020 down, which drops both tables and every document with them; `actio.knowledge`, with its place in `actio.tables` and in the layers and the contract of `pyproject.toml`; `actio.api.documents` and its router in `create_app`, with `NEEDS_A_SESSION` back inside `get_principal` if nothing else says it; the exception in `test_unstorable.py` and ADR 0008's revision of 2026-12-10; `documents.move_all` in `log_in`; `documents` and `MAX_DOCUMENTS` in `actio.usage.plans`, the member in the plans files and the helper's keyword in the tests; `limits.upload`, `limit_uploads_per_user` in the settings, `compose.yaml` and `.env.example`, and `uploads` in `problems.Limit` and the table of `docs/getting-started.md`; `@upload`, `@not_upload`, the upload's bound and its `handle` in the Caddyfile, with the 2 MB bound back to no matcher; the tests above; `conventions/api/documents.md` with the rules' opening words in `apps/api/AGENTS.md`; and `make openapi`.

## Measured

On 2026-12-10, on the development machine, by scripts outside the repository.

**Postgres,** in the pinned image (`pgvector/pgvector:0.8.7-pg17`, Postgres 17.11), through SQLAlchemy's async engine on psycopg, the medians of five:

| What | Insert, with its commit | Read |
|---|---|---|
| 10 MB that can't be compressed | 118 ms | 138 ms |
| 1 MB | 12 ms | 16 ms |
| A document's length alone | | 1.9 ms |

- The event loop was never still for longer than 23 ms meanwhile.
- Five files of 10 MB of text took 0.7 MB on disk with the default storage, which compressed them, at 83 ms to insert each, and 51.9 MB with `EXTERNAL`, some 70 times more, at 100 ms. On bytes that don't compress, `EXTERNAL` was faster: 97 ms to insert against 118 ms, and 127 ms to read against 138 ms.

**The proxy,** a trial config in the pinned image (`caddy:2.11.9-alpine`): two `request_body` bounds by matchers that exclude each other, and in `handle_errors 413` a `handle @upload` before the rest:

- 10,000,000 bytes passed and 10,000,001 were refused with the upload's sentence, by their length and in chunks;
- 3 MB passed at `/api/documents`, and were refused with the 2 MB sentence at `/api/other` and `/v1/chat/completions`;
- of the spellings `/api/documents/`, `/API/documents`, `/api//documents`, `/api/x/../documents`, `/api/documents/abc` and `/api/documents%2F`, each kept the 2 MB bound, and `/api/%64ocuments` got the upload's.

**The proxy's log,** in the pinned image with the tree's own Caddyfile, the API away: for an upload answered by the proxy's 502, and one answered by its 413, the proxy logged no line at all, and so nothing of a request's query or headers. The API's server does write a line for every request, with its path and its query: the reason the name is a header.

**A long name:** decoding and cleaning a `Document-Name` of a million characters took up to 76 ms of the process's own time (letters alone; 64 ms for line breaks percent-encoded), one of 65,536 characters up to 5 ms, and one of 8,192 under 1 ms. Hence the header's bound.

**The browsers,** Chromium 158, Firefox 159 and WebKit 27.2, each sending a `Blob` as a request's body from a page through the trial proxy, 5 of 5 each:

- an upload of 9 MB was answered 200 in each;
- an upload of 9 MB the app refused before reading a byte arrived as its 429 in every engine, in about the time a whole upload took there, the medians of five: 47 ms against 48 ms in Chromium, 51 ms against 52 ms in WebKit, and 83 ms against 99 ms in Firefox;
- **an 11 MB body the proxy refused for its length arrived as the 413 in Chromium and WebKit, after about 520 ms, and as no answer at all in Firefox** ("NetworkError when attempting to fetch resource");
- 3 MB refused at another path arrived as its 413 in all three.

**The API's memory,** on the end-to-end stack built from this step's tree, whose API container has the 512 MiB of `compose.yaml` and no restart policy: one guest sent files of 10 MB at once, of which its plan kept three and refused the rest with 409, each read whole first. The container's own count of its memory (`memory.current` of its cgroup, in MB of a million bytes), read about eight times a second, the runs one after another on the same container. Its own highest (`memory.peak`) agreed with the highest seen to within 6 MB:

| Files at once | Highest seen | Before | All answered in |
|---|---|---|---|
| 1 | 142 MB | 130 MB | 0.1 s |
| 10 | 304 MB | 153 MB | 0.8 s |
| 20 | 459 MB | 178 MB | 1.4 s |
| 20 again | 487 MB | 461 MB | 1.4 s |
| 40 | 536 MB, the limit | 453 MB | 4.1 s |
| 60 | 536 MB, the limit | 530 MB | 17.8 s |

- Ten files at once took 151 MB: about 15 MB for each file of 10 MB under way.
- The memory didn't come back between the runs: after the first twenty the container stood at 461 MB, where it had stood at 178 MB before them.
- At the limit, with sixty at once, the container wasn't killed, and every request was answered, 3 kept and 57 refused: its cgroup counted no kill and 19,846 times at its limit, and had 461 MB in swap afterwards, of the 512 MiB of swap it was allowed on this machine's Docker Desktop. The API answered its health check afterwards.

## Revisions

### 2026-12-10: a document has a state, and is read

A document is read now, by the worker, in a process of its own, and its text cut into passages ([ADR 0056](0056-a-document-is-read-in-a-process-of-its-own-and-cut-into-passages.md)). Its row has a state, `waiting`, `ready` or `failed`, why it failed, and how many times its reading began, which "No state, no hash and no conversation", under "The tables", said this step wouldn't add; its upload defers the job that reads it, in the transaction that keeps it; and a document's answer says its state and why it failed. "Nothing reads a document's content yet", in the decision, and "nothing reads a document yet", under "What it leaves", no longer hold. The rest of this record stands.

### 2026-12-10: a document is attached to a question, and searched by its branch

A question names the documents it brings now, and each is attached to it, a row of a table of its own, `attachments`; a turn answers from the documents attached to the messages of its branch ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)). So of "a document is in no conversation yet", under "What it leaves", the attach this step left to the turn's is built: a document a question brought is in that question's conversation, through its attachment, which goes with the question, its conversation or the document. The document's own row still names no conversation, as "No state, no hash and no conversation" said, and a document may be attached to questions of several conversations. What stays of that item: a document never sent with a message is kept until its account deletes it, and so is one whose conversations are all deleted; the clearing away is a later step's (4a-4c). The rest of this record stands.

### 2026-12-11: a document goes with the last conversation that holds it

A document has an end now ([ADR 0060](0060-a-document-goes-with-the-last-conversation-that-holds-it.md)): a conversation's delete takes the documents its questions brought that no other conversation holds, and a job of the worker's clears away, every ten minutes, the documents that no question's attachment names an hour after their upload. So "one never sent with a message is kept until its account deletes it", under "What it leaves", no longer holds, nor do the last sentences of the revision above, "What stays of that item: a document never sent with a message is kept until its account deletes it, and so is one whose conversations are all deleted; the clearing away is a later step's (4a-4c)." Its owner's delete, `DELETE /api/documents/{id}`, the plan's count, which counts every document of the account, sent or not, and a guest's documents handed to its account at its login, are as they were. The rest of this record stands.

### 2026-12-18: a document of no account is the installation's

A document may belong to no account now ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)): `documents.user_id` may be null (migration 0027), and such a document is one of the installation's knowledge base, which `actio knowledge` loads and a channel's chats are answered from. So "`user_id`, deleted with its account", under "The tables", holds of an account's document alone, and a document is no longer always what an account made. Every lookup this record made compares the account's id in the statement itself, and so finds none of the knowledge base's: the routes, the count under the account's row and `documents.move_all` are as they were, and the knowledge base counts against no plan. The rest of this record stands.

### 2026-12-25: the other paths' bound is no longer one number

Under "Decision", of **the proxy**, `@not_upload` and "2 MB as before for every other path the API is sent" no longer hold. The upload's path keeps its 10 MB and its own refusal, by `@upload`, as it stands there. Of the other paths, those where the API takes a long body, a question's, the developer gateway's and the WhatsApp webhook's, take 2 MB (`@long` in the Caddyfile), and every other takes 32 KB (`@short`, the very opposite of the two others, so that a path is always one of the three). Why, and what was measured: [ADR 0023](0023-answers-that-wait-their-turn.md), revision of 2026-12-24.
