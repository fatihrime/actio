# 0061. Files are attached to a question in its box

- **Status:** accepted
- **Date:** 2026-12-11

## Context

Since [ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md) to [ADR 0060](0060-a-document-goes-with-the-last-conversation-that-holds-it.md) the API keeps a document, reads it, embeds its passages, lets a question bring documents and answers it from them, and lets a document go with the last conversation that holds it, or an hour after an upload that no question brought. Only a program could use any of it: the chat's page had no way to attach a file. This record is the step that gives the page one: a reader attaches files to a question in its box before it is sent. What a sent question brought, and the passages its answer's model was shown, are drawn by the steps after it.

What the choice had to fit:

- **The API as built:** `POST /api/documents` takes the file as the request's body and its name in the header `Document-Name`, as `encodeURIComponent` writes it, and answers the document, `waiting`; the stack's worker reads it on its own time, under a second for a short file and minutes for the largest (under [Measured](#measured)); `GET /api/documents` lists the account's documents with `at_most`, how many its plan lets it keep, and `bytes_at_most`, the largest file taken; a turn's `message.documents` names at most 10, each `ready`, and refuses with nothing kept a document that isn't ready (409) and one the account hasn't got (404, `document_id`); a document that no question brought is deleted an hour after its upload ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), ADR 0060).
- **Firefox can't read the proxy's refusal of a file over the bound,** and twenty files of 10 MB at once pressed the API's container against its memory (ADR 0055, under [Measured](#measured)).
- **The plan's number counts every document of the account, sent or not** (ADR 0060): a guest keeps 3, and a file that is never sent holds a place for up to an hour.
- **The box's text is the browser's own, and no draw writes it** ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the box's text is the browser's own, and no draw writes it"); a question that didn't arrive comes back when the page reads the conversation and the server hasn't got it (`resync`), into an empty box alone.
- **Nothing is added after an element that holds much,** and what arrives with the session fills a place that was already there (ADR 0015, revisions "nothing is added after an element that holds much" and of 2026-11-21).
- **The server is the truth** about a conversation, the list of conversations and the usage: the page reads, and works out nothing of what the server would say.
- **One person maintains it, on a budget of nothing:** no new dependency.

## Options considered

**When a file is uploaded:**

1. **When its question is sent,** the files with it.
    - Con: Send would wait for every upload and then for every reading, from under a second to minutes, with the box emptied; and a file the API refuses, of no kind it reads or past the plan's number, would be said only then.
2. **When it is chosen.** Chosen: it is uploaded and read while the question is written, and what is wrong with it is said at once.

**How many uploads at once:**

1. **Every file chosen, at once.**
    - Con: twenty files of 10 MB at once took the API's container to 459 MB of its 512 MiB (under [Measured](#measured)).
2. **One at a time, in the order chosen.** Chosen.

**How a file is sent:**

1. **A multipart form,** as an HTML form sends a file.
    - Con: the API takes the file as the body, and would need a parser for a form, a new dependency, for nothing a page needs (ADR 0055).
2. **The `File` itself as the request's body,** which a browser reads from disk as it sends it. Chosen: never read into the page's memory first, which `arrayBuffer()` would do with 10 MB.

**How the page learns where a file's reading is:**

1. **A request a file, `GET /api/documents/{id}`, every second.**
    - Con: as many requests a second as files being read, ten for a question that brings ten.
2. **The account's list, `GET /api/documents`, one request a look whatever the number of files,** every second while a file is `waiting` or `embedding`, and none once each is settled. Chosen: the list is the read the page has anyway, for `at_most` and `bytes_at_most`.

**How far an upload has come:**

1. **A count of its bytes, as a bar.**
    - Con: `fetch` says nothing of a request's progress; only `XMLHttpRequest` does, a second way of calling the API beside `lib/api/client.ts`. An upload of 9 MB took 48 to 99 ms on the development machine, the medians of five in three engines (ADR 0055, "Measured"); over a slow connection it wasn't measured.
2. **Words alone:** "Uploading…", then "Reading…". Chosen.

**What becomes of a file that won't be sent:**

1. **Left to the hour,** after which the API deletes it (ADR 0060).
    - Con: it holds a place of the plan's number all that time: a guest who took off three files couldn't attach a fourth for an hour.
2. **Deleted by the page as soon as it knows that the file won't be sent:** taken off, left with its conversation, or with the page. Chosen. A page that is left goes with a request that outlives it (under [Measured](#measured)).

## Decision

**A file is attached to the question in the box by "Attach files", in the box's row: uploaded when it is chosen, one at a time, its length checked first. While a file is being read, the page reads the account's documents every second, and a file's row says what the list says of its document. The question waits until every file is ready, and is sent naming them. A file that has an id and won't be sent is deleted by the page; the files of a question that was sent are the server's, until the page reads that the server hasn't got the question, and hands them back. Handed back from a question that the server was not heard to refuse, they are shown and can be sent again, and the page deletes none of them: the server may store that question yet.**

**Where a file is attached** (`components/chat/composer.tsx`): a button named "Attach files", a paper clip drawn in `components/icons.tsx` (`PaperclipIcon`), in the box's row, in one group with Send, right before it, at the row's end, where a third child of the row would stand in its middle. It is in its place from the box's first render, unseen, disabled and hidden from a screen reader until the documents' read says that the account may keep documents (`at_most` above 0), and stays so where it says 0: nothing else in the row moves when it shows. It opens the browser's own file chooser, an input of its own that has no place on the page, for several files at once, with no `accept`: a file's kind is told by its bytes, and any text in UTF-8 is taken (ADR 0055). It stays usable while an answer is being written.

**The documents' read** (`lib/documents.ts`, `useDocuments`): `GET /api/documents`, read once with the session, in `Current`, above every conversation, as the models are, with SWR under `["documents", holder]`, so that it is dropped with its session. It gives `at_most` and `bytes_at_most`, and the looks below. A look is a reading of its own (`look`), whose list is then held as the newest: SWR's own reading again, asked for, hands back whatever it holds once it is over, the list from before where the reading failed, and a list read before a file's upload was answered doesn't have the file.

**The uploads** (`useAttached` in `lib/chat/attached.ts`): each chosen file becomes a row at once, after those there, in the order chosen. A file longer than `bytes_at_most` is never sent. The others are uploaded one after another, never two at once: the next begins when the one before was answered, refused, got no answer, or was taken off. An upload is begun by what a person does or by the end of the one before, never from an effect, which React's StrictMode runs twice. The name goes as `encodeURIComponent(file.name)` in `Document-Name`, the `File` itself as the body, `Content-Type: application/octet-stream` (`uploadDocument` in `lib/api/client.ts`). A question brings 10 files at the most (`ATTACHED_AT_MOST`, which `tests/contract/limits.test.ts` holds to `NewMessage.documents`' `maxItems`): a file chosen when the question has 10 rows already that are, or may still become, sendable is not uploaded, and its row says so.

**A file's state:** while any attached file is `waiting` or `embedding`, the page reads the documents again every second (`LOOK_EVERY_MS`), each look once the one before has its answer: one request a look, whatever the number of files, and none once every file is settled. A row follows what the list says of its document's id, `state` and `failed_for`, from a look that began after its upload was answered: a file kept after a look began may not be in its list yet. A file the list no longer has is no longer kept. A look that changes nothing changes no state of `Chat`'s, and nothing is drawn again for it. A look refused because the session has ended ends the looks, and the page says so as it says any other request's 401. No count of how far a reading is.

**What a row says:** the rows stand in the box's form, above its text, as a list named "Files attached", in the order chosen, on the page from the box's first render and `hidden` while there is none (`components/chat/attached.tsx`). A row has the file's name, cut by the styles where it is long and whole in its `title`; what is becoming of the file, in the page's words (`saidOf`); and a button named `Remove <name>`. A row that will never be sent stands out in a notice's tone, with its line; the others by their ground, with a line where colours are forced.

| The file | Its row says |
|---|---|
| waits for an upload before it | `Waiting to upload…` |
| is being uploaded | `Uploading…` |
| `waiting` or `embedding` | `Reading…` |
| `ready` | `Ready` |
| `failed`, `locked` | `Can’t be read: this PDF needs a password to open.` |
| `failed`, `unreadable` | `Can’t be read: the file may be damaged.` |
| `failed`, `no_text` | `No text was found in it, as in a scan, whose pages are pictures.` |
| `failed`, `too_long` | `It holds more text than Actio reads in one file.` |
| `failed`, `too_slow` | `Reading it took too long.` |
| `failed`, `error` | `Couldn’t be read: a fault of Actio’s own, or its model for documents can’t be reached. Attaching it again may help.` |
| longer than `bytes_at_most` | `Too large: a file may be 10 MB at the most.`, the number from `bytes_at_most`, in MB of a million bytes |
| refused 409 at its upload | `Not uploaded: your plan keeps 3 files at once. Take a file off this question, or delete a conversation whose questions brought files.`, the number from `at_most` |
| past the question's 10 | `Not uploaded: a question brings 10 files at the most.` |
| got no answer | `Not uploaded: the server didn’t answer. Check your connection, and attach it again.` |
| no longer kept | `No longer kept: a file waits an hour for its question. Attach it again.` |
| refused any other way at its upload | the API's own words, as they are |

An upload refused 401 is the session's end: beside its row's words, the API's, `Chat` is told as it is of any other request's 401, and the notice with "Start a new session" stands as before. A screen reader is told once, with the file's name, when a file becomes ready and when one can't be sent, by a `role="status"` line in the form from its first render (`announced`): "Velora.md is ready.", "Velora.pdf can’t be sent. Can’t be read: the file may be damaged."; nothing is said at every look, and "Uploading…" and "Reading…" are said only where the rows are read.

**Send waits:** while a row is there that isn't `Ready`, Send is disabled and Enter sends nothing; its `title` says "Your files are still being read." while one waits for its upload, is being uploaded or is being read, and otherwise "Take off the file that can’t be sent.", after the reasons that were there before; and where more than 10 are ready, as when a refused question's files came back beside others attached since, "A question brings 10 files at the most: take some off.", since the question would be refused for its form (`blockedBy`). "Try again" under a turn is not held by them: it asks another answer to a question already sent, which brings none. The page never sends by itself when a file becomes ready, and files alone send nothing: a question needs words, as before.

**Sent with the question:** the turn's request names the files' documents, in the rows' order, as `message.documents`; a question without files has no such member, as before (`turnRequest` in `lib/chat/turns.ts`). The rows go when the question is sent, as the box's words do, and are kept with them as the question last sent (`sent` in `components/chat/chat.tsx`). They come back where the words would: when the page reads the conversation and the server hasn't got the question (`resync`), the files come back as rows, before any attached since, whatever the box holds, where the words come back into an empty box alone: left out, each file would hold a place of the plan's number for an hour. A refusal of the turn, 404, that names a `document_id` among them: that file's row says that it is no longer kept, and the notice above the box says, in the page's words and not the API's "No such document.": "A file of this question is no longer kept: a file waits an hour for its question. Take it off, and attach it again." (`explain` in `lib/chat/outcomes.ts`). Every other refusal of a turn is said as before.

**Whose the files are when they come back:** the page's again, to delete as below, only where the server was heard to refuse the question with nothing of it kept (`keptNothing` in `lib/chat/outcomes.ts`): by its rules, a 4xx, or because something it needs is away, a 503, each of which the API answers before it stores the question. A question stopped before its answer began, and one that got no answer, a 500 or a proxy's 502, the server may store after the page read that it hadn't: it stores and answers a question whose request was given up before its answer began, and a read made at that moment doesn't find it yet (under [Measured](#measured)). The files of such a question come back all the same, ready, and can be sent again, marked as ones the server may hold (`maybeSent`, which a later refusal doesn't take away); the page deletes none of them from then on, taken off, left with the conversation or with the page (`deletable`). Such a file that was not stored after all goes with the hour.

**When the page deletes a file:** a file that has an id and was not sent is deleted by the page (`DELETE /api/documents/{id}`) when the page knows that it won't be sent:

- **its row's "Remove" is pressed:** the row goes at once, the delete is not waited for, and nothing is said when it fails or answers 404; a file being uploaded has its upload given up, by the request's signal, and one waiting for its upload is never sent; the next file's upload begins;
- **its conversation leaves the page,** its component going: each such file is deleted, and an upload under way is given up;
- **the page is left for good,** at a `pagehide` whose `persisted` is false: each such file is deleted by a request that outlives the page (`keepalive`). A page that goes into the browser's back/forward cache, `persisted` true, deletes nothing, and finds its files when it comes back.

The files of a question that was sent are never deleted by the page, whether or not its answer has come: from the send on they are the server's, until `resync` hands them back, and then the page's again only as above. Files handed back once their conversation has left the page, the read of the server having been under way when it went, are shown by no row: those that are the page's are deleted then. An upload given up, or a file whose upload was answered once it was taken off, may have been kept by the server: the second is deleted, its id known; the first goes with the hour.

**The keyboard:** after files are chosen, it is put on the box, in the handling of the choice itself; after "Remove", on the box. A first build put it there a task later, on the word that the chooser takes the keyboard back after it has told of the choice: put there at once, every test passed, so the wait came out. Where the keyboard is after a real file dialog was not looked at: the tests' chooser, and the look's, are the test tools' own. The chooser's input is emptied after each choice, so that the same file can be chosen again.

**The fake API of the component tests** (`tests/fake-api.ts`) keeps a call's headers and whether it was to outlive the page, reads no body whose type says that it isn't JSON, and answers every page's read of the documents with a guest's: none kept, 3 at the most, 10,000,000 bytes, which `tests/contract/fake-api.test.ts` holds to the API's description. A component test can't read a file's bytes from a request (under [Measured](#measured)), and the page doesn't change what it sends for the tests' sake: the end-to-end test holds that the bytes arrive.

## Tests

- **the files, as plain values** (`apps/web/lib/chat/attached.test.ts`): what a row says of each stage, the six reasons a reading failed by a table, one that gave none, a length in MB of 10,000,000, 2,500,000, 10,485,760 and 10 bytes, the plan's number of 3 and of 1, the question's 10, no answer and the API's words; why Send waits, a file coming before one that can't be sent; a choice, a file too long and one exactly as long, the question's number counting the rows that are or may become sendable, and not those that never will; a look, its state and reason taken, a document the list no longer has gone, a file kept after the look began left, the same rows given back where nothing changed, and the second between two looks; what a screen reader is told, a file ready and one that can't be sent, once, and nothing of a file still coming; an upload's refusal, the plan's 409 by the read's number, another in the API's words, anything else as no answer; the ids in the rows' order; more than 10 ready keeping the question back; a refused question's files back as they were, and those of a question the server wasn't heard to refuse back ready and none the page's to delete, also after a later refusal; only a file the server keeps the page's to delete;
- **the page** (`apps/web/components/chat/attached.test.tsx`): the control in its place, beside Send, unseen and out of reach before the documents are read, and where the plan keeps none; a file uploaded at once, `Document-Name` as `encodeURIComponent` writes `Velora Tern %20 İzmir.md`, `Content-Type`, its name whole in its title, "Uploading…" then "Reading…"; two files one at a time in the order chosen, after the first was answered, refused, or got no answer; a file too long never sent; the keyboard on the box after a choice, and the same file chosen twice; StrictMode, one upload and no delete; the looks, one a second for two files, none once each is settled, ended by a 401 with the session's notice, none beside one that is still under way, a file whose upload was answered after a look began left as it is by that look's list, going on after one that got no answer and one refused for now, and none once the conversation has left; a file the list no longer has; the six reasons a reading failed; the upload refused at the plan's number, by the read's number, of no kind, with no answer, and for the session's end; Send waiting while a file is uploaded or read, for a file that can't be sent until it is taken off, and open once every file is ready and the box has words, sending nothing by itself, and "Try again" under a turn pressed while a file is uploaded, which brings none; a question with two files naming them in the rows' order, a question without files as before; a refused question's files back, ready, into an empty box and whatever the box holds, before a file attached since, and none deleted meanwhile; the 404 of a file no longer kept, its row and the page's words; a refused question's files the page's again, one taken off deleted and the other with its conversation; the files of a question stopped before its answer began, and of one that got no answer, back and sendable, and none deleted when one is taken off, the page goes or the conversation is left; a question's files handed back once its conversation has left, deleted where it was refused and left alone where it got no answer; "Remove", at once, the keyboard on the box, a delete answered, answered 404 or unanswered saying nothing, an upload under way given up with no delete, a file waiting never sent, one whose upload was answered after all deleted, a file never uploaded sending nothing; ten files and an eleventh, and one more after a row is taken off; files left with their conversation, at a `pagehide` that leaves and one that keeps the page, and a sent question's files never deleted when its conversation is left while its answer comes; what a screen reader is told;
- **the request, the notice and the limits** (`apps/web/lib/chat/turns.test.ts`, `apps/web/lib/chat/outcomes.test.ts`, `apps/web/tests/contract/limits.test.ts`, `apps/web/tests/contract/fake-api.test.ts`): `message.documents` in its order, none for another answer and none for a question without files; the 404 that names a document in the page's words, any other in the API's; what the server refuses with nothing kept, and what it may not have; the page's 10 the API's `maxItems`; the fake API's list of documents and a document of it with the members of the API's description, and its largest file the 10 MB the upload's description says; and the test of the model picker's that no status says anything, the box's own status line being empty, and its end-to-end test of the keys, whose Tab from the menu reaches "Attach files" now, right before Send (`apps/web/e2e/picker.spec.ts`);
- **the whole stack** (`apps/web/e2e/attach.spec.ts`): a Markdown file chosen in the chooser that "Attach files" opens, the keyboard on the box, "Ready", and a question whose answer holds its passage's own sentence: the one test that holds that a file's bytes arrive; a file taken off, which the API no longer lists; a file that begins as a PDF and is none, which the stack's worker reads, whose row says it can't be read, and Send waits.

## Consequences

- **Easier:**
    - a reader attaches files to a question in the chat, and its answer is written from them;
    - what is wrong with a file is said as soon as it is chosen, or read;
    - a file taken off, or left on a page that goes, frees its place in the plan at once.
- **Harder:**
    - while a file is being read, the page reads the account's documents every second, which a long file makes minutes of requests;
    - the box's row has one more control, and the box above its text a list;
    - a refused question's files come back as its words do, and only once the server is read.
- **What it leaves:**
    - **no drag and drop, and no paste of a file:** "Attach files" is the one way;
    - **no count of how far a file's reading is,** nor of its upload: a long file says "Reading…" for up to minutes (under [Measured](#measured));
    - **a file's row is lost with its conversation's place on the page:** the rows are the conversation's component's, and its files are deleted when it goes, a reload included, which deletes them as the page goes;
    - **an upload given up may have been kept by the server,** its id never known to the page: it goes with the hour;
    - **a sent question shows nothing of its files** until the next step draws them under it;
    - **a question stopped before its answer began is stored and answered all the same,** as it was before this step, for a question without files too: the page reads that the server hasn't got it, puts its words and files back, and the answer is written unseen, and counted. With files the moment is longer, the question being embedded before it is stored: a second press on Send's place, where Stop then stands, falls into it (under [Measured](#measured)). This step keeps the page from deleting such a question's files; that the answer isn't written is a fix of its own, the API's and the page's;
    - **a file that came back from a question the server wasn't heard to refuse, and that the server did not store after all,** holds its place for up to an hour and ten minutes once it is taken off: the page can't tell it from one the server holds;
    - **the files of a question whose send got no answer are neither shown nor deleted while the conversation can't be read either,** as its words aren't put back then: they are kept with the question last sent, and lost with the next question sent, to the hour;
    - **two rows of one name that become ready one after the other are told once:** the status line says the same words again, which a screen reader isn't told of as a change;
    - **a page left while a delete is under way, or whose `keepalive` request the browser drops,** leaves the document to the hour;
    - **the looks go on in a tab that isn't shown,** as fast as its browser lets a timer run there;
    - **under `make dev`, an edit of the page's code deletes the files attached then,** their rows still shown: Fast Refresh runs every effect's cleanup;
    - **never looked at:** a real file dialog, in any engine, the tests' and the look's chooser being the test tools' own; a page that came back from the back/forward cache; a screen reader; a phone.
- **How to reverse it:** `listDocuments`, `uploadDocument`, `deleteDocument` and their two types in `lib/api/client.ts`; `lib/documents.ts`, and `useDocuments` with `documents` in `Current`, `StoredChat` and `Chat`; `lib/chat/attached.ts` and `components/chat/attached.tsx`; in `components/chat/composer.tsx` the status line, the rows, the group with "Attach files", its chooser and `files`; in `components/chat/chat.tsx` `useAttached`, the files in `sent`, `take` in `send`, `giveBack` in `resync`, the 404's `gone` and the refusal's `refused` in `onError`, and Send's `blocked`; `documents` in `turnRequest` and `TurnOptions`; `NOT_KEPT` in `explain`, and `keptNothing`; `PaperclipIcon`; the fake API's headers, `keepalive`, JSON body, `unanswered`, `uploaded`, `documentList` and its default; the tests above, the end-to-end test among them, the model picker's status test back to none at all, and its end-to-end test's Tab back to Send; `conventions/web/documents.md` with its opening words in `apps/web/AGENTS.md`, and the rows of `conventions/layout.md`, `docs/getting-started.md`, `docs/architecture.md` and `docs/known-limitations.md`.

## Measured

The supervisor's, 2026-12-11, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository.

**From an upload's start to `ready`,** on the running stack, with the shipped local embedding model, the document asked for every 100 ms: a Markdown file of 2 short sections (1,621 bytes) 0.608 s, and 1.986 s when the embedding model had to load first; 40 sections (32,829 bytes) 3.015 s; 200 sections (165,969 bytes) 13.013 s. `embedding` was first seen 0.465, 0.379, 0.36 and 0.469 s after the upload's start, the upload itself included. [ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md) has the largest: 138 s for 1,502 passages.

**A file over the bound, and many at once,** measured at step 4a-2 ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md), "Measured"): in Firefox a body over the proxy's bound gets no answer a page can read (`TypeError: NetworkError when attempting to fetch resource`, 5 of 5), where Chromium and WebKit read the 413 after about 520 ms; and twenty files of 10 MB sent at once took the API's container to 459 MB of its 512 MiB. Hence: the length first, and one upload at a time.

**A delete that outlives the page,** in three engines, Chromium 158, Firefox 159 and WebKit 27.2, Playwright's: a `DELETE` sent by `fetch` with `keepalive: true` from a `pagehide` listener reached the server when the page was reloaded, left for another site, and when its tab was closed: 3 of 3 each in Chromium and Firefox, and in WebKit 3 of 3, 3 of 3 and 2 of 2 (the third run failed for the probe's own reason: it had no session). Without the listener, after a reload, the document stayed, 3 of 3 in Chromium and Firefox; WebKit's control did not run. Not looked at: whether `pagehide`'s `persisted` was true in any of these runs, a page that really went into the back/forward cache, and any phone.

**A question whose request is given up before its answer begins,** on the running stack, by a script that writes a turn's request and closes the connection 0, 20, 100 or 400 ms later, nothing read, then reads the conversation at once, 0.3 s later and 6 s later: the server stored and answered the question each time, 8 of 8, four with a document and four without. The read made at once found no conversation (404) in 4 of the 8: with a document after 0, 20 and 100 ms, and after 20 ms 0.3 s later still; without one after 0 ms alone. With a document the question is embedded before it is stored: a question of 16 tokens took 48 ms there, the model loaded (ADR 0057, "Measured").

**The look,** on the running stack built from this step's tree (`make up`), with its shipped models, in Chromium 158.0.8127.18, Firefox 159.0 and WebKit 27.2, Playwright's, each as a new guest:

- nothing moved when the control showed: Send stood at the same place before and after it, and the box was as high, in each engine;
- a short file's row said "Uploading…" 85, 48 and 48 ms after the choice, "Reading…" after 129, 98 and 93 ms, and "Ready" after 6.32 s in Chromium, the look's first file after the models had been idle (the cause was not looked at), 1.15 s in Firefox and 1.13 s in WebKit;
- a file of 200 sections was ready after 14.4, 13.4 and 13.4 s, with 14, 13 and 13 looks, 1,012 to 1,049 ms apart over the three, and none in the 2.5 s after it;
- the question sent with both files was answered from them by the shipped model, six passages shown to it: "You must oil the chain of the Tern every month with a dry lubricant. [1]";
- a file of 11 MB was never sent; a picture's row said the API's words; a guest's fourth file said the page's, with the plan's 3;
- the page reloaded with a ready file not sent: 3 documents kept before, 2 after, in each engine, the delete sent through the page's own API client;
- the keyboard was on the box after a choice and after "Remove"; Tab reached the control, with Option in WebKit, whose Tab goes by the fields alone as Safari's does; its outline was 2 px, and Enter on it opened the chooser in each;
- in the look's first run in Firefox, a second press on the control opened no chooser within 5 s. That was the test tool's: with every core kept busy by ten loops, Playwright's Firefox, a listener set up for each press, opened a chooser at 3 of 12 and 7 of 12 presses, the page's own input clicked at every one of them, and at 12 of 12 with one listener kept for the run; Chromium, which the end-to-end tests run in, and WebKit opened 12 of 12 either way; on a quiet machine Firefox opened 54 of 54.

**A file in the component tests,** probed with jsdom 31.0.0 and Node 24.11.1: a `File` of the simulated page is no `Blob` of Node's. Handed to Node's `Request` as its body, it arrives as the 13 bytes `[object File]`; the request's headers arrive as written. So no component test can read a file's bytes from a request: the end-to-end test holds them, and a comment says so where a component test would be expected to. `await file.arrayBuffer()` works in jsdom, and would hold 10 MB in the page's memory: what the page sends is not changed for the tests' sake.

## Revisions

### 2026-12-11: a question stopped before its answer began is stopped at the server

The page gives a question's request up only once the server has answered it, and then stops the turn the server has, or says its refusal ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "a question's request is given up only once the server has answered it"). So a question stopped before its answer began is no longer one the server may store unseen: its files stay the server's with it, or come back from a refusal as the page's again. In "Whose the files are when they come back" and in "What it leaves", what is said of "a question stopped before its answer began" is overtaken; and the item after it in "What it leaves", of a file that came back and that the server did not store after all, holds for a question that got no answer alone: none at all, a 500, a proxy's 502, or none within the 20 seconds after a Stop, after which the page gives the request up. The test of the files of a question stopped before its answer began, under "Tests", is of one that got no answer within those 20 seconds now. The text above stays as it was.

### 2026-12-12: the uploads' code stays in a first visit's scripts

#### Context

**A first visit on the phone profile came some 40 ms later since the page attaches files.** The performance run of 2026-12-12 put the build of that day beside the build of 2026-12-09, `0c52cc4`, in turns, in Chromium with its CPU slowed four times on a slow 4G connection, 1.6 Mbit/s: the box could be typed into after 1,977 ms in the middle of 30 visits against 1,935, and 7 of the 30 were over the 2.0 s that [the performance page](../performance.md) held every visit to, against 3. A first visit loaded 4,628 bytes more of script before its largest paint, 262,859 against 258,231: what the page needs to attach files to a question (this record), and to show them and the passages under an answer ([ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md), [ADR 0063](0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md), [ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)).

**The largest part of it that a first visit doesn't use is this record's:** `useAttached` in `apps/web/lib/chat/attached.ts`, the uploads one at a time, the looks while a file is read, the deletes, and the words a row says. It is in the page's own script, since `Chat` holds the hook from its first draw, and none of it runs until a file is chosen. What draws a stored conversation's files and passages is used by a first visit that opens such a conversation by its address.

#### Options considered

1. **The uploads loaded apart,** at the first choice of a file: `useAttached` a thin hook over a store that a dynamic `import()` brings.
    - Pro: at the most 1,963 bytes fewer of script as it is sent (under "Measured", below), some 10 ms on the phone profile's connection.
    - Con: the uploads, the looks and the deletes when a conversation or the page is left live in the hook's callbacks and effects: a store loaded later is those written anew, with their tests, and a first choice would wait for a fetch, where its handling puts the keyboard on the box today.
    - Con: a fresh browser's first page, 2,038 to 2,087 ms in the run, would still be over 2.0 s.
2. **Left where it is, and the performance page's number said as measured.** Chosen.

#### Decision

**The documents' code stays in the scripts a first visit loads.** The performance page holds the first visit on the phone profile to 2.0 s in the middle of ten visits, and to 2.2 s in every one, a fresh browser's first page among them, where it held every visit to 2.0 s. Nothing of the code changes.

#### Consequences

- **What it leaves:** a first visit loads what it needs only once a file is chosen. What else of a first visit's scripts a first visit doesn't use was not looked at: the page's own script is 117,464 of the 300,094 gzipped bytes that the first page's document names.
- **How to reverse it:** the first option, with the performance page's line of the first visit and its paragraph of the run of 2026-12-12.

#### Measured

The supervisor's, 2026-12-12, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository.

- **The scripts the first page's document names,** in the production build of `32659ba`, each file gzipped as `gzip -6` does: eight files, 1,009,344 bytes and 300,094 gzipped. The page's own script is 414,876 bytes and 117,464 gzipped, and everything of the documents that a first visit loads is in it.
- **Without the uploads,** a scratch build of the same tree in which `useAttached` is a stand-in that holds no file, and `lib/chat/attached.ts` keeps its types, its two numbers, `conditionOf`, `brought` and that stand-in alone: the page's own script 409,485 bytes and 115,501 gzipped, 5,391 and 1,963 fewer. At 1.6 Mbit/s, 209,715 bytes a second, 1,963 bytes are 9 ms.
- **Over the wire,** by the run's probe, the scripts before the largest paint: 258,231 bytes on 2026-12-09, 262,859 in the run, 262,897 on `32659ba` and 262,991 on the tree of ADR 0062's revision of 2026-12-12.
- **The first visit on the phone profile, the same day,** ten visits a leg, `32659ba` and the tree of ADR 0062's revision in turns: on `32659ba`, 30 visits, the box after 1,947 to 2,052 ms, 1,972 in the middle, 4 over 2.0 s; on the revision's tree, 40 visits, 1,952 to 2,086 ms, 1,972 in the middle, and 4 over 2.0 s, each a leg's first visit, a fresh browser's first page, 2,046 to 2,086 ms; the largest paint after 1,964 to 2,108 ms, 1,986 in the middle.

### 2026-12-28: a row may be an earlier question's document

The box's list holds more than the files attached in it. Since [ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md) the documents of the question whose place the box's question would take, the one that is being edited or the last one, which got no answer, are rows before them. To the table of what a row says come "From the question you’re editing" and "From your last question, which got no answer". Its "Remove" takes the document off the new question alone, and the page deletes none of them. The question's ten count them, for Send, which waits past ten in all, and for a file that is chosen. And a second `role="status"` line in the form tells a screen reader how many come along.

### 2026-12-29: the files of a question not yet sent are kept with it

Since [ADR 0096](0096-the-files-of-a-question-not-yet-sent-are-kept-with-it-while-the-page-lives.md) the files of the box are kept with the rest of what it held when its conversation leaves the page, and are its rows again when the conversation is next there. So of "When the page deletes a file" the second item no longer holds: a conversation that leaves deletes none of them, and only gives up an upload under way. They are deleted with their draft, where that is let go: its conversation deleted from the list, or a hundred newer drafts kept. At a `pagehide` that isn't `persisted` the page deletes those of every draft, and those of the box on the page as before, by one listener of the drafts' module. "Remove", what is never deleted, and files handed back once their conversation has left the page are as they were.

- **What a row says** has two sentences more: "Not uploaded: you left before it was. Attach it again.", of a file that had no document yet when its conversation left, and "No longer attached: files aren’t kept when the page is loaded again. Attach it again.", of one that a page loaded again knows by its name alone. And the plan's sentence says "Take a file off a question you haven’t sent" where it said "Take a file off this question", since the files that hold the plan's places may wait in another conversation's box.
- **The looks:** a file that comes back with its conversation is looked at at once, and not a second later, whatever its state was. That first look changes a state of `Chat`'s also where it changes nothing of the row.
- **Of "What it leaves",** a file's row is no longer lost with its conversation's place on the page, but for a reload, which leaves its name; and under `make dev` an edit of the page's code no longer deletes the files attached then: it gives up an upload that is under way.

### 2027-01-01: every sentence of the files' line is a change of its words

What no longer holds: in "What it leaves", that two rows of one name that become ready one after the other are told once.

The status line tells of a file by its name, and a screen reader says what changes in such a line. So a second file of one name was told to nobody: "Velora Tern care.md is ready." was put where the same words stood already. And the line kept its last words once its question was sent, so the next question's file of that name was told to nobody either.

**Decided:** every sentence that is put into the line is a change of the words that were there, whatever the files are called. By two things:

- **Where the box's list has more rows than one, a sentence says which of them its file is:** "Velora Tern care.md, file 2 of 2, is ready.", and "Velora Tern care.md, file 2 of 2, can’t be sent." with why after it. With one row the words are as they were. The rows are counted as the list shows them, the documents that come along from an earlier question among them, which stand first ([ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md)): whoever goes to the list finds the file at that place.
- **The line is emptied whenever the list becomes another one:** as files are chosen, in the draw that may say at once that one can't be sent; as a row is taken off, of either kind; as the rows go with their question; and as an earlier question's documents come or go, since each sentence before counted them or didn't; and as rows come back, from a question that was refused or with their conversation. As before, a screen reader is told nothing of those, and the ones of a refused question stand before any file attached while the server was asked, whose place the line's words would then say wrongly.

**Considered:** a line that is emptied at each sentence and filled once the browser has painted it empty, as "Copied." is said. It needs no place in the list. But two files of one name would be told of in the same words, and nobody would know which of them can't be sent.

**What it leaves:** a name that itself ends in ", file 2 of 2,", of a file that is alone in the list and can't be sent, and then a file of the name before those words: the two sentences are one.

**Tests:** `lib/chat/attached.test.ts` (`announced`) and `components/chat/attached.test.tsx`: two files of one name that become ready one after the other; one that can't be sent, chosen twice, and taken off and chosen again; a file that begins to come; a question sent, and refused, also with a file attached while the server was asked; and the documents of an edited question before the box's own, one of them taken off, and the edit given up.
