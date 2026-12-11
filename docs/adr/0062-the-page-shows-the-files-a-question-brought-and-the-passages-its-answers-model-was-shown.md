# 0062. The page shows the files a question brought and the passages its answer's model was shown

- **Status:** accepted
- **Date:** 2026-12-11

## Context

Since [ADR 0059](0059-a-turns-record-says-the-passages-its-model-was-shown.md) a conversation's read says the documents each question brought (`MessageMetadata.documents`), and a turn's record, in the read and in its stream from the first chunk on, where each passage its model was shown is from (`TurnOut.passages`): its number, its document's id, name and kind, its position, page and headings, never its text. Since [ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md) files are attached to a question in the page's box. The page drew none of it: a sent question showed nothing of its files, and an answer's `[2]` named nothing a reader could find. This record is the step that draws both. And it closes a gap that [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) left: "a question reworded doesn't bring its first wording's documents … which a page that rewords a question has to do". The page sends a question that takes the place of one that got no answer as a new version beside it, which follows the same message on a branch of its own: the documents the earlier version brought were not on that branch, and it was answered without them (under [Measured](#measured)).

What the choice had to fit:

- **The API as built:** a turn answers from the documents attached on its own branch alone, the questions that led to it (ADR 0058); a question names at most 10 documents, each once, each `ready` (`NewMessage.documents`, `_each_once` in `apps/api/src/actio/api/turns.py`); a row of `attachments` is its question's and its document's together, so one document may be attached to two questions of a conversation; a document deleted is no longer among a question's documents, and a turn's record names it still (ADR 0059).
- **The server is the truth** about a conversation ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)): the page reads, and makes up nothing of what only the server knows, as a message's `created_at` and `versions`. Until the next read, a question just sent is the page's own, as the chat library holds it.
- **An answer's `article` is the model's words and nothing else,** and nothing is added after an element that holds much (ADR 0015, revision "nothing is added after an element that holds much").
- **What an answer took comes a frame after its last words,** by one wait, kept where it draws nothing of the answer's words (ADR 0015, revision "what an answer took comes a frame after its last words").
- **The next step** makes an answer's `[n]` lead to its passage, and reads the passage's text: this one reads nothing of an answer's words.
- **One person maintains it, on a budget of nothing:** no new dependency.

## Options considered

**Which passages an answer lists:**

1. **Those the answer names,** by the `[n]` in its words.
    - Con: a pattern over a model's text, which ADR 0059 measured naming an earlier answer's number now and then, one that names no passage, or none at all; and a passage the model used without naming it would be hidden.
2. **All its model was shown, as the turn's record says them.** Chosen: what the record holds, said as it holds it, whatever the answer did with it.

**When they are said:**

1. **From the stream's first chunk,** which carries the record.
    - Con: a line that comes before the answer's first word and stands under it while it grows, at the end of the conversation the reader follows; and it would come apart from the figures, a frame later than the answer's last words.
2. **Once the turn has ended, with what the answer took.** Chosen: by the same wait, in the same frame, never while the answer arrives.

**A question that takes the place of one that got no answer:**

1. **The API hands the earlier question's documents on** to the question that takes its place.
    - Con: ADR 0058 decided that a branch answers from what led to its question; a new version of a question is a branch of its own, and the API would have to guess which earlier version's documents it means.
2. **The page names them again,** after the new question's own files, as many as a question brings. Chosen: the API stays as built, and the request says what the question brings.
3. **Nothing,** as before.
    - Con: measured (under [Measured](#measured)): the question that named none was shown no passage, and answered from nothing.

## Decision

**A question that brought documents names them under it, from its first draw, a question just sent too. An answer whose turn's model was shown passages says so in one folded line under it, once its turn has ended, which opens to the list of all of them, as the record says them. A question that takes the place of one that got no answer names that one's documents again, after its own files'.**

**The files under a question** (`Brought` in `apps/web/components/chat/message.tsx`): right after the question's `article`, as its next sibling, a list a screen reader names "Files with this question", an item a document, in the order the question named them, each by its name, cut by the styles where it is long and whole in its `title`, as a row of the box is; quiet, at the right under the bubble, small, each item on the muted ground with a line where colours are forced, the paper clip in it; `aria-live="off"`, since the person attached these files and was told of each as it became ready. No button, no link. A question that brought none draws no element for them.

**Where the page reads them:** a message's metadata, through `documentsOf` in `apps/web/lib/chat/messages.ts`, beside `turnOf`. `ChatMessage`'s metadata is narrowed to what the page reads of it, `turn` and `documents` (`ChatMetadata`), both optional in the generated type: a stored message's whole metadata fits it, and a question made on the page holds the documents it brings alone. `send` gives the new question those documents, as the rows held them; the next read of the conversation replaces the message with the server's.

**The passages under an answer** (`Passages` in `message.tsx`): a `details`, closed at first, whose open state is the browser's own, no state of React's and no `open` written by a render. Its `summary` says "3 passages shown to the model", or "1 passage shown to the model"; open, it holds a list named "Passages shown to the model", in the record's order, an item a passage:

| The record says | The item says |
|---|---|
| A page and headings | `[1] Tern 3 manual.pdf, page 3, Tern 3 > Chain care` |
| A page alone | `[1] Tern 3 manual.pdf, page 3` |
| Headings alone | `[1] Tern 3 service.docx, Service > Brakes`, the headings as stored |
| Neither, as a plain text without headings | `[2] notes.md, passage 1`: its position and one |

The words are made in `apps/web/lib/chat/passages.ts` (`passagesOf`), pure, from the turn's record alone, as `figuresOf` makes an answer's figures; nothing for a turn shown none, or still being written. The line stands after the answer's `article`, never in it, before what the answer took: the article, the passages, the figures; with none, the figures are the article's next sibling, as before. It is quiet as the figures are, brought close under the answer as they are, `aria-live="off"`, a name or a heading wider than the line folding there (`wrap-anywhere`). Its `summary` takes the keyboard as the browser gives it, and shows it as the page's other controls do. It is said exactly when what the answer took is said, by the same wait (`useSettled`, asked in `Took`, never in `Answer`): never while the answer arrives, nor once its `finish` chunk is in and its stream hasn't ended; for an answer that arrived on this page one frame after its last words, in the same frame as the figures; for a stored answer from its first render; whether or not there is a figure to say; never under an answer that draws nothing. A turn stopped or cut off with words says them as a completed one does. A document deleted since is named as the record names it, and nothing says that it is gone.

**A question that takes the place of one that got no answer** (`send` in `apps/web/components/chat/chat.tsx`): the question whose place it takes is the last message, a question, once an answer of which nothing arrived is left out, whether the conversation's read said it or the page made it and read nothing since. The new question names its own files' documents first, in the rows' order, then those of that question it doesn't name yet, by their ids, in their order, until there are 10 (`brought` in `apps/web/lib/chat/attached.ts`, `ATTACHED_AT_MOST`). That list is what the request names (`message.documents`) and what stands under the new question at once. A question that follows an answer names its own files alone, and "Try again" none, as before. The question last sent keeps the box's own rows alone, which come back with its words where the server hasn't got it: the earlier question's documents are no rows, are never deleted by the page, and stay that question's at the server, which shows them under it again where the new question is refused. Nothing in the box says beforehand that they come along, and none can be taken off there.

## Tests

- **the words** (`apps/web/lib/chat/passages.test.ts`): the recorded turn's three passages, a PDF's with its page and headings and a note's with neither, in the record's order; one passage as one; a page alone, headings alone, neither, its position and one; a heading with ` > ` of its own and a name with `<` and `"`, as stored; none for a turn shown none and for one still being written;
- **the documents named** (`apps/web/lib/chat/attached.test.ts`): a question's own files' documents in the rows' order, the earlier question's after them, a document that is both once, where its own row has it, and no more than 10: its own first;
- **the passages on the page** (`apps/web/components/chat/passages.test.tsx`): the recorded conversation's answer, its line closed, under the article and not in it, before the figures, `aria-live="off"`, and opened, its three items word for word; one passage; none, with the figures the article's next sibling; a turn with no figure to say; an answer with nothing to read; a document deleted, named by the passages and by no question's list; an arriving answer, `passages.sse`, with nothing of them while it arrives nor once its `finish` is in, and then in the same frame as the figures, one frame after the last words;
- **the files on the page** (`apps/web/components/chat/attached.test.tsx`): the recorded question's two files, its next sibling, each whole in its title, its article its words alone; a question that brought none, its answer its next sibling; a question just sent, its files under it before the server has answered, and the box empty; a question that follows an answer, naming its own alone; a question that takes the place of one the read says failed or was stopped, naming its two documents, which stand under it at once; with files of its own, those first; and one in the place of the page's own question, whose turn completed with no words and nothing read since;
- **the whole stack** (`apps/web/e2e/attach.spec.ts`): after a question with a file is answered, the file under it, the folded line under the answer, and opened, each passage by its number, the file's name and its heading, the same after a reload; a question with a file stopped before its first word, its file under it, and the question that takes its place, nothing attached, answered from the file, the file under it, also after a reload.

## Consequences

- **Easier:**
    - a reader sees which files each question brought, and from which passages of them an answer was written, by their numbers;
    - a question that takes the place of one that got no answer is answered from that one's files, as the reader meant.
- **Harder:**
    - an answer's line of what it took has a line above it where its model was shown passages;
    - a question made on the page holds a part of its metadata until the conversation is read again, and the type of a message's metadata is narrower than the API's.
- **What it leaves:**
    - **the passages under an answer are all its model was shown,** used or not: which the answer used, it names by their numbers alone;
    - **no passage can be opened or read there yet,** nor an answer's `[n]` followed to its passage: the next step's;
    - **a question that takes the place of one that got no answer brings that one's files without a word beforehand,** none of which can be taken off, and past 10 in all the earlier question's last are left out without a word;
    - **a document deleted since is still named under an answer,** by its name and headings as they were, with nothing that says it is gone;
    - **a document of the earlier question's that was deleted since the page last read the conversation,** as a program can delete one through the API, is named all the same, and the question is refused for it, 404: the notice says to take the file off, which has no row; the read that follows no longer has it, and the question sent again goes through;
    - **nothing of it was heard with a screen reader,** and where colours are forced it was looked at in Chromium alone;
    - **no test holds that a long name or heading folds:** the simulated page has no layout, so the look did (under [Measured](#measured)), and a review reads for it.
- **How to reverse it:** `Brought`, `Passages` and the passages in `Took` in `apps/web/components/chat/message.tsx`; `apps/web/lib/chat/passages.ts`; `ChatMetadata` and `documentsOf` in `apps/web/lib/chat/messages.ts`, with the metadata in `apps/web/lib/chat/turns.test.ts` as it was; `brought` in `apps/web/lib/chat/attached.ts`, and in `send` the question whose place is taken, its documents and the question's metadata, back to `idsOf(files)`; `ShownPassage` in `apps/web/lib/api/client.ts`; the tests above, with the ids of `components/chat/attached.test.tsx` and its `bothReady` as they were; the two rules in `conventions/web/documents.md` and the one in `conventions/web/answers.md`, with their opening words in `apps/web/AGENTS.md`, and what the rule of what an answer took and two rules of `apps/web/AGENTS.md` say of the passages; and the pages: `docs/getting-started.md`, `docs/architecture.md`, `docs/development.md`, `docs/known-limitations.md`, `conventions/layout.md`.

## Measured

The supervisor's, 2026-12-11, on the development machine, a MacBook Pro M1 Pro, by a script outside the repository.

**A question that takes the place of another,** on the running stack (`make up`, 127.0.0.1:8080) at 15:26 UTC, one guest, with the shipped models: one Markdown document of two sections, "Chain" and "Saddle", uploaded and `ready`; then three first questions of one conversation, each following nothing (`parent_id` null), as the page sends a question that takes the place of one that got no answer:

1. **The first brought the document:** 200 in 5.2 s. Its turn's record said two passages shown, number 1 under "Chain" and 2 under "Saddle"; its answer said "You must oil the chain of your Tern every month with a dry lubricant [1]."; the read said the document under it.
2. **The second named none:** 200 in 1.4 s. Its record said no passage shown, and its answer was written from nothing: "The chain should generally be oiled every 50 hours or at least once a month, whichever comes first."; the read said no document under it, and two versions of the question.
3. **The third named the same document again:** 200 in 1.3 s, shown the same two passages, and answered "You should oil the chain every month with a dry lubricant. [1]"; the read said the document under it, and three versions of the question.

The conversation's delete, 204, took the document with it: none was left.

**The look,** in the page as built, on the same stack after `make up` with this step's tree, 16:09 to 16:13 UTC, in Playwright's Chromium 158, Firefox 159 and WebKit 27.2, each a new guest, the window 1280 by 800, with the shipped models; the machine's load 7.3 at its start and 16.9 at its end. What the log held was noted in the page at each change, with the number of frames drawn until then:

- **The files under a question just sent** came in the change that drew the question, 11 to 13 ms after Enter in each engine, and the box had no row then.
- **The passages and what the answer took** came in one change, after the answer's last words, under both answers an engine whose changes the look noted. Under an answer of 148 to 186 words shown two passages, the seven frames around that change were 16.6 to 16.7 ms in Chromium, 7.9 to 13.1 in Firefox and 13 to 19 in WebKit; under one of 155 to 178 words shown none, 16.6 to 16.8, 8.1 to 16.7 and 12 to 21. The longest frame from Enter to the answer's end was 16.8 ms in Chromium and 26 in WebKit, either way; Firefox drew one of 191.5 ms with passages and one of 200.9 without, neither among those seven.
- **Opened by a click,** the line showed its two items, `[1] Velora Tern care.md, Chain` and `[2] Velora Tern care.md, Saddle`, and the reader stayed at the conversation's end, in each engine. **By the keyboard,** going back from the box, with Option in WebKit, whose Tab goes by the fields alone, the line took the keyboard and showed it by an outline of 2 px in the ring's colour, and Enter folded it.
- **After a reload** the question, its file, the answer, the folded line and the figures were in the log in one change, the first that drew any of them.
- **A follow-up with nothing attached** named no document; its answer's line said the two passages, and no file stood under it.
- **A question with a file, Stop clicked right after Enter:** the question stayed, stopped, its file under it, the box and its rows empty. The next question, nothing attached, named the one document, following nothing, showed the file under it at once, and was answered from it; the read said the document under the question shown, which had two versions. One of the three such answers, Firefox's, named no number, and its line said the two passages all the same.
- **A name of 183 characters and headings of 103, with hyphens and spaces, and then a name of 177 and a heading of 154 that are each one word,** folded in the passage's item, the name under the question cut, and whole in its title: the conversation was 992 px wide in 992 at a window of 1280, and 390 in 390 at 390, in each engine. Nothing scrolled sideways.
- **Dark, and in Chromium with forced colours,** looked at in pictures: each file under a question has a line around it where colours are forced.
- No error of the page in any engine.
