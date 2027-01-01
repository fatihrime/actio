# 0063. A passage's text is read from the API when its item is opened

- **Status:** accepted
- **Date:** 2026-12-11

## Context

Since [ADR 0059](0059-a-turns-record-says-the-passages-its-model-was-shown.md) a turn's record says where each passage its model was shown came from, its document's id, name and kind, its position, page and headings, and never its text: "a later step gives the page a way to read one passage of a document, while the document is there". Since [ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md) the page lists those passages under an answer, in one folded line, each by its number, its document's name and where in the document it is from. None of them could be read there: a reader who wanted to see what `[2]` said had to find it in the file by hand. This record is the step that reads one.

What the choice had to fit:

- **The record as built:** a passage is named by its document's id and its position, from 0, which is its row's key, `(document_id, position)`; a document's passages are written once, by its reading, and never change after, so that pair names the same text for as long as the document is there. A document deleted since is still named by the record, by the id it had (ADR 0059).
- **Whose a document is:** a document is its owner's, looked up by its id and the account's in the statement itself, and another account's answers 404 as one that isn't there ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md)).
- **A passage's text** is at most 1,200 characters, its white space tidied, single line breaks and blank lines between paragraphs kept, and is what a turn's model is shown, as it is stored ([ADR 0056](0056-a-document-is-read-in-a-process-of-its-own-and-cut-into-passages.md); [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)). A document is cut into 10,000 passages at the most.
- **The line under an answer** is a `details` whose open state is the browser's own, which a render never writes, and opening it changes what is inside it alone (ADR 0062); nothing is added after an element that holds much ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "nothing is added after an element that holds much").
- **A model's words reach the page through one component,** which decides what an answer may do ([ADR 0016](0016-answers-shown-as-markdown.md)): a document's text is no model's words.
- **The component tests' simulated page,** jsdom 31.0.0, has `details` and its `toggle`, and no `showModal` for a dialog.
- **React 19.3.1 hands an inner element's `toggle` up the tree,** to an `onToggle` of an element around it, though the browser's event doesn't bubble.
- **One person maintains it, on a budget of nothing:** no new dependency.

## Options considered

**Where the text comes from:**

1. **Kept on the turn's record,** beside where the passage is from.
    - Con: decided against in ADR 0059: six passages of full length are 7,200 characters an answer, in the stream and in every read of the conversation, and a document's delete would leave its text behind in every conversation that was shown it.
2. **Read from the document when it is asked for.** Chosen: the record names it, and the document's owner reads it while the document is there.

**How much a request reads:**

1. **All of a turn's passages in one request.**
    - Con: most are never opened, and a record's positions may be of several documents: a route of its own for a turn's list, or a list of pairs in a query.
2. **A document's whole text.**
    - Con: up to 2,000,000 characters for one passage of 1,200, and no route gives a document's content back (ADR 0055).
3. **One passage a request.** Chosen: the page asks for what a reader opens, by the record's own pair.

**How an item shows its text:**

1. **A dialog, or a popover.**
    - Con: the keyboard would have to be moved into it and back, and its open state would be the page's to keep; and the simulated page has no `showModal`, so no component test could hold a dialog.
2. **A folded line that opens in its place.** Chosen: its open state is the browser's own, as the line around the list is; the keyboard stays on the line that opened it, so that nothing has to move it; and what it opens changes what is inside the item alone.

**When the text is asked for:**

1. **With the line around the list,** every passage at once, or with the answer, before anybody opens anything.
    - Con: up to six requests for each answer shown, also for a line nobody opens, and for every stored conversation read.
2. **When its item is opened.** Chosen: a request for each item opened, none for a line nobody opens.

**How the text is shown:**

1. **As markdown,** as an answer is.
    - Con: a document's text is not the model's words, and ADR 0016's rules are for those: a PDF's text drawn as markdown would make headings, lists and links of what the file had as characters.
2. **As written,** its line breaks kept. Chosen.

## Decision

**`GET /api/documents/{document_id}/passages/{position}` gives an account one passage of its own documents, with its text. Under an answer, each item of the list of passages its model was shown is a folded line of its own, which, opened, reads its passage's text from that route and shows it under its line, as written.**

**The route** (`get_passage` in `apps/api/src/actio/api/documents.py`), on the documents' router, with a session, a guest's included:

| Status | When | Says |
|---|---|---|
| 200 | The passage is the account's: whatever state its document is in, one still `embedding` and one that `failed` while its passages were embedded, which keeps them, too | `PassageOut`: `document_id`; `position`, from 0; `page`, or null; `heading`, or null; `text`, as it is stored, which is as a turn's model is shown it. Never its vector, its words, its document's name or its bytes |
| 404 | A document the account hasn't got, another account's, one deleted, or one of its own with no passage at that position, as a `waiting` document, or one that `failed` before its reading cut it, which has none | One sentence, whichever it was: "You have no document with this id, or it has no passage at this position." (`NO_PASSAGE`) |
| 422 | `position` that is no whole number from 0 to 9,999, or a `document_id` that is no UUID | The framework's refusal, in the API's form for a request that is wrong: where, never what was sent |
| 401 | No session | As every route of the documents' |

- **One statement,** `documents.passage` in `apps/api/src/actio/knowledge/documents.py`, beside `one`: the passage by its document's id and its position, joined with its document, whose `user_id` is the account's, in the statement itself. It names neither `embedding` nor `words`, which a read that doesn't name them doesn't load; nothing is written or committed, and no second statement asks why there was none.
- **The position's bound is the path's,** `Path(ge=0, lt=reading.PASSAGES_AT_MOST)`, named by the constant: a number past it, or one Postgres' `integer` can't hold, never reaches a statement.
- **No attempt is counted,** as `GET /api/documents/{document_id}` counts none: it takes a session and reads one row by its key. It writes no line of the log of its own.

**The page** (`Passage` in `apps/web/components/chat/passage.tsx`, which `Passages` in `apps/web/components/chat/message.tsx` draws for each item):

- **An item is a `details` inside its `li`,** closed at first, its open state the browser's own, no state of React's for it and no `open` a render writes; its `summary` says what the item said before, word for word, `[1] Tern 3 manual.pdf, page 3, Tern 3 > Chain care`, and an item never opened draws no words beyond it.
- **It asks when its `toggle` finds it open** with no text and nothing of it under way: in the event's handler, never from an effect; the line around the list has no `onToggle`, since React hands an item's toggle up to one, and nothing that toggles stands inside an item. Nothing is asked until an item is opened. The call is `readPassage` in `apps/web/lib/api/client.ts`, by the record's document id and position, which `PassageSaid` holds beside its words, with a signal.
- **Until the text is there,** it says "Reading the passage…" in its place. **Once it has it,** it keeps it, folded or open, for as long as the answer is on the page, whatever is drawn again around it: in the item's own state, under no store, so that another answer's item of the same passage asks for itself.
- **What can't be read says so,** in the text's place, in the page's words of `apps/web/lib/chat/passages.ts` (`whyUnread`): the route's 404, "This passage can’t be read any more: its file was deleted."; anything else, no answer, a 5xx, any other refusal, the session's end among them, "This passage couldn’t be read. Close it and open it again to try once more.". And it does: an item without its text asks again each time it is found open, after a 404 too. No button.
- **A read under way when the item leaves the page** is given up by its signal, and nothing is said after.
- **The text is shown as written:** a plain text node, never through `apps/web/components/chat/markdown.tsx`, its line breaks kept by the styles, under its item's line, inside the item, set apart by a line at its left, which stands where colours are forced too, in the colour of the page's words, small as the list is; a word wider than the line folds inside it. The sentences of the wait and of what can't be read are quiet, as the list is.
- **The keyboard:** an item's `summary` takes it as the browser gives it, and shows it as the line's own does; nothing moves it when an item opens, closes or gets its text. **A screen reader** is told of none of it: the line around stays `aria-live="off"`, and an item adds no live region.
- **Everything else of the line is as built in ADR 0062:** when it comes, where, the article the model's words alone, the list's name and order.

## Tests

- **the route** (`apps/api/tests/test_passages_api.py`): a PDF's passages with their pages and headings and a note's with neither, each read back member for member as its row has it, the five members exactly, a text with `<`, `"`, a line break and a blank line as stored; a guest's, and the same after its login, its account's; another account's, 404 in the words of a document nobody has; a position past the last, a `waiting` document and a document deleted, the same request that was answered before, each the one sentence; a document still `embedding`, and one that `failed` with its passages cut, read; `-1`, a word, a fraction, 10,000 and thirty digits, each the 422 naming `path.position` and repeating nothing sent but the bound, which is the API's own; 9,999 of a document with no such passage, the 404; a `document_id` that is no UUID, the 422; the request one statement more than a request that reads the session alone, and that statement the function's, with the account's id and neither the vector nor the words; and, with every limit on how often something is tried at one an hour, a passage read four times;
- **the route's 401 and its description** (`apps/api/tests/test_documents_api.py`), and `apps/api/openapi.json` and `apps/web/lib/api/schema.d.ts` as `make openapi` writes them;
- **the words** (`apps/web/lib/chat/passages.test.ts`): an item's document id and position as the record has them, also of a document deleted since; why a passage isn't there, the 404's words and the others' at a 5xx, a 401, a 422 and no answer;
- **the page** (`apps/web/components/chat/passages.test.tsx`): the line opened, three items each a folded line of its own, closed, its `summary` the item's words, its whole text its line, and no request; an item opened, in StrictMode, one request of its own document and position, the wait's words until the answer, then its text exactly, and its `open` written by nothing before the click; markdown, HTML and a line break shown as written, no element of them; closed and opened again, and drawn again by the models' arrival, its text kept and no second request; folded and opened again while its text is still being read, one request, and the text when it comes; the conversation read again after a question the server refused, the item open with its text still, and no second request; two items of one document, each its own position, and the line around closed and opened again asking nothing, with an item read and with none; a 404, its words, no button, nothing asked by the fold, and opened again, asked again; no answer and a 500, the other words, and then the text; a read under way when the conversation leaves the page, given up, and nothing said after; an answer that arrived on the page, opened as a stored one; the article the model's words alone with an item open and read, the line before what the answer took;
- **the whole stack** (`apps/web/e2e/attach.spec.ts`): after the answer, the line opened, the "Chain" item opened by the keyboard, its `summary` focused and Enter, the section's own sentence under it, the keyboard on that line still, and the same after a reload; then the file deleted through the API by the page's own session, and the "Saddle" item opened: the words for a deleted file.

## Consequences

- **Easier:**
    - a reader reads, under an answer, each passage its model was shown, as the model was shown it, without finding it in the file;
    - a program reads a passage a turn's record names, by the record's own pair.
- **Harder:**
    - each item is a request the first time it is opened on a page, and again after a reload: six passages read under an answer are six requests;
    - an item holds state of its own, which goes with its answer when the answer leaves the page.
- **What it leaves:**
    - **the passages under an answer are still all its model was shown,** used or not, and an answer's `[n]` leads to none of them yet: the next step's;
    - **a deleted file's passages can't be read,** and its name and headings stand under the answer still; nothing says so before an item is opened;
    - **a read refused because the session has ended says only that the passage couldn't be read:** the page learns of the session's end at its next other request;
    - **every 404 is said as a deleted file:** where the session is another account's by now, as after a login to another account in another tab, the conversation shown is no longer the session's, the API answers 404 for its passages as for a file that is gone, and the item says that the file was deleted;
    - **a passage is read one a request,** and no route reads a document's whole text;
    - **nothing of it was heard with a screen reader,** and no test holds that a long word folds, how an item shows the keyboard, nor that its line's words can be selected: the simulated page has no layout, no `:focus-visible` and no selection of its own, so a review reads for them, as it does for two things of how the item is built, which the rule in `conventions/web/answers.md` names: that the toggle's handler asks and no effect, and that the text is under no store.
- **How to reverse it:** `get_passage`, `PassageOut`, `NO_PASSAGE`, `NO_PASSAGE_HERE` and the module's docstring in `apps/api/src/actio/api/documents.py`, and `documents.passage`, then `make openapi`; `readPassage` and `DocumentPassage` in `apps/web/lib/api/client.ts`; `apps/web/components/chat/passage.tsx`, with `Passages`' item back to the `li` of ADR 0062; in `apps/web/lib/chat/passages.ts` the words of the wait and of what can't be read, `whyUnread`, and `documentId` and `position` of `PassageSaid`; the tests above; the rule in `conventions/api/documents.md` and the one in `conventions/web/answers.md`, with their opening words in `apps/api/AGENTS.md` and `apps/web/AGENTS.md`, and what the rule before the web one says of an item; and the pages: `docs/getting-started.md`, `docs/architecture.md`, `docs/development.md`, `docs/known-limitations.md`, `conventions/layout.md`.

## Measured

The supervisor's, 2026-12-11, on the development machine, a MacBook Pro M1 Pro, by a script outside the repository.

**Read in the tools' own source,** before the choice: jsdom 31.0.0's `HTMLDetailsElement` fires `toggle`, in a task of its own, when its `open` attribute is added or taken away, and its `HTMLDialogElement` is an empty class, with no `showModal`; React 19.3.1 hands an event to the handlers of its target alone only for `scroll` and `scrollend`, so a `toggle` goes to every `onToggle` up the tree.

**The look,** in the page as built, on the running stack (`make up` with this step's tree, 127.0.0.1:8080), 17:35 to 17:37 UTC, in Playwright's Chromium 158, Firefox 159 and WebKit 27.2, each a new guest, the window 1280 by 800, with the shipped models; the machine's load 13.5 at its start and 8.0 at its end. One Markdown file of two sections, "Saddle" and "Chain", the second holding `**dry**`, a list of two items, `<b>the manual</b>` and a link's markdown:

- **Nothing was asked for a passage until an item was opened:** the line under the answer opened to two items, each closed, with no request.
- **An item opened by a click** asked once, 200, and its text stood under its line 51 to 77 ms after the click in Chromium, 48 to 59 in Firefox and 49 to 80 in WebKit, by the look's own clock, the click's handling in it, over five openings an engine. The longest frame from the click on was 16.7 to 16.8 ms in Chromium, 9.8 to 10.3 in Firefox and 18 to 19 in WebKit. The text was the section's as written, its marks as characters, `**dry**`, `- Wipe it first.`, `<b>the manual</b>` and `[the site](https://example.com)`, its blank lines kept, in one `p`. The line clicked stayed where it was.
- **Closed and opened again,** it asked nothing more.
- **By the keyboard,** going back from the box, with Option in WebKit, whose Tab goes by the fields alone, the first stop was the last item's line, shown by an outline of 2 px in the ring's colour; Enter opened it, its text came, and the keyboard was on that line still.
- **A read that got no answer,** given up at the network by the look: "This passage couldn’t be read. Close it and open it again to try once more."; closed and opened again, it asked again and showed its text.
- **After a reload,** an item opened asked once and showed its text.
- **In a conversation higher than its window,** 794 to 1,114 px in 617 to 621 after a second answer of some two hundred words: the first answer's item, opened before the second question, was open with its text still. With the reader at the end, an item of the last answer opened, the page followed the end, the line clicked going from 586 px to 478, 590 to 482 in Firefox, and the text stood whole in the window, from 498 to 594 px of 668, 502 to 598 of 672 in Firefox. With the reader up at the first answer, 321 to 641 px from the end, an item opened there stayed where it was, and the conversation grew below it.
- **The file deleted through the API,** 204: an item of the second answer never opened before asked, was answered 404, and said "This passage can’t be read any more: its file was deleted."; the items read before kept their texts.
- **A passage of 1,188 characters with one word of 336:** the conversation was 992 px wide in 992 at a window of 1280, and 390 in 390 at 390, in each engine. Nothing scrolled sideways.
- **Light at 1280, dark at 390, and in Chromium with forced colours,** looked at in pictures: the line at the text's left stands where colours are forced.
- **No error of the page's scripts** in any engine. Chromium's and WebKit's consoles note a request that failed in the browser's own words: the 404 of the deleted file, and in Chromium the request the look gave up.

## Revisions

### 2026-12-12: the line around the list has an `onToggle`

Under "Decision", "the line around the list has no `onToggle`, since React hands an item's toggle up to one" no longer holds as written, and stays as it was. Since [ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md)'s revision "the list under a line is drawn once the line is opened", the line draws its list, and the items with it, only once it is first opened: in the reader's click on its `summary`, and, for a line opened any other way, at its `onToggle`. React still hands an item's toggle up to that handler: it draws the list only for a toggle that is the line's own and finds the line open, and an item can toggle only where the list is drawn already, so an item's toggle heard there changes nothing. An item asks for its text at its own toggle, as before, and nothing that toggles stands inside an item. An item is on the page from the line's first opening on, and keeps its text, the line folded or open, as this record says of the item.

### 2026-12-16: a model is shown a passage quoted

What no longer holds: under "Decision", that the route's `text`, "as it is stored", "is as a turn's model is shown it", and wherever else this record says that an item shows the text as the model was shown it. Since [ADR 0075](0075-a-passage-is-quoted-line-by-line-and-what-actio-didnt-write-holds-no-mark-of-a-models-template.md) a model is shown each line of a passage after `> `, with the `<` of a block's tag and of a mark of a model's template a `(`. The route and the item give the text as it is stored, as before, and the route's description says so.

### 2027-01-01: a passage that can't be read says so to a screen reader

What no longer holds: under "Decision", that a screen reader is told of none of it, and that an item adds no live region.

Whoever opens an item and doesn't see it was told nothing of what came of that. The text is the next thing after the line the keyboard is on, and is read by moving on. But where the read came to nothing, its sentence stood there unsaid, and somebody who waits for the text, or folds the item again, never met it.

**Decided:** the sentence of what can't be read stands in a `role="status"` of the item's own, and is said as it comes. That element is on the page from the moment the item is opened, and empty while the passage is read, so that the sentence comes into it, and comes into it again at the next read that came to nothing. The sentence of the wait is in none: it is gone in a moment, and the text or the other sentence says that it is over. Nor is the text: a whole passage, up to 1,200 characters, would be read aloud at every opening. The line around stays `aria-live="off"`, as before.

**Test:** `components/chat/passages.test.tsx`: the element there and empty while the passage is read, each of two reads that came to nothing said in it, and none once the text is there.
