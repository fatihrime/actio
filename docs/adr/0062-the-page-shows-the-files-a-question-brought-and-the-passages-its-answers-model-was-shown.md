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

## Revisions

### 2026-12-12: the list under a line is drawn once the line is opened

#### Context

**The list under the line was drawn while the line was shut.** As built above, `Passages` drew the line's `summary` and, in the same `details`, the list with an item for each passage, whether or not anybody opened the line; since [ADR 0063](0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md) each item is a `details` of its own. The performance run of 2026-12-12 put a conversation of 300 exchanges whose every question brought a document, and whose every answer was shown six passages, beside the same conversation without documents (under "Measured", below):

- **the elements on the page:** 34,580 with documents against 22,921 without. Of what the documents added, 7,200 were the six items of each folded line, 24 a line, drawn while the line was shut;
- **a change of the system's between light and dark,** the one frame in which the page stops: in WebKit 407 to 464 ms to dark and 430 to 442 to light, where it took 300 to 316 and 297 to 317 without documents. [The performance page](../performance.md) holds 350 ms for that frame under 600 messages, in all three engines: with documents WebKit didn't hold it.

**Why only now:** the steps that built the line and its items, this record, ADR 0063 and [ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md), looked at single answers. A long conversation in which every answer has a line was first measured by that run.

#### Options considered

1. **Left as it is,** the performance page's number said as measured with documents.
    - Con: every conversation written from files would stop the page for longer at each change of light and dark, for lists nobody opened.
2. **The list drawn at a click on the line's `summary` alone:** in the very event, before the browser opens the line.
    - Pro: the list is there in the frame in which the line opens.
    - Con: a line opened any other way, as by setting its `open`, would stand open and empty.
3. **The list drawn at the line's toggle alone.**
    - Pro: one way, whatever opened the line.
    - Con: the browser fires the toggle in a task after it has opened the line. Built so first, and measured: in Chromium the list came two frames after the line opened, 35 to 61 ms after the press (under "Measured", below).
4. **The list drawn only while the line is open.**
    - Con: an item keeps its passage's text in its own state (ADR 0063), which would go with the item each time the line was folded, and be asked for again.
5. **The list drawn once the line is opened, and kept from then on:** in the click on its `summary`, at its toggle where it was opened any other way, and at a press on a number. Chosen.

#### Decision

**A line under an answer holds its `summary` alone until it is first opened, and from then on its list with its items too, for as long as it is on the page, folded or open.**

- **One state of the line's** (`drawn` in `Passages`, `apps/web/components/chat/message.tsx`): whether its list is drawn, which only ever goes from no to yes. It is not the line's open state, which stays the browser's own, with no state of React's for it and no `open` that a render writes, as above: this record's "no state of React's" is of that, and holds. The `ul` is drawn with its items, never before them, inside the line after its `summary`, which holds one sentence: nothing is added after an element that holds much, and the line stays where it is among the answer's siblings.
- **The reader's way:** the line's `summary` has an `onClick`, which draws the list in the click itself, the mouse's or the one the browser makes of a key on it, before the browser opens the line: so the line opens with its list in it. A click that folds the line draws nothing new.
- **A line opened any other way,** as by its `open` set: the line has an `onToggle`, which draws the list when a toggle that is the line's own finds the line open. React hands an item's toggle up to it (ADR 0063); an item can toggle only where the list is drawn already, so heard there it would change nothing, and the handler asks that the toggle is the line's own all the same, which no test tells apart.
- **A press on a number** (ADR 0064): `Answer` holds a ref, which `Took` hands down to the line, and the line gives it a handle (`useImperativeHandle`). The article's handlers find the number as before (`numberAt`, `keyedNumber`) and call the handle with the passage's number. The handle draws the list at once, in the press's own handler (`flushSync`, from `react-dom`): React draws a state set in such a handler once the handler is over, and the item would not be on the page yet to be opened. Then it does what the press did before, in its order (`toThePassageOf`): the line's `open`, the item's `open`, the keyboard on the item's `summary` with `preventScroll`, and the item to the middle of the window. With no line on the page yet the ref is empty, and nothing happens, nor throws; a number the line has no item of draws nothing and opens nothing.
- **Once drawn, the list stays:** an item keeps its text, the line folded or open, as ADR 0063 says of an item.
- **Unchanged:** when the line comes (`useSettled` in `Took`), what its sentence says and when it says its marks, the items' words and marks once they are drawn, how an item asks for its text, the article's text, the deferred numbers of `Answer`, `Markdown`, `apps/web/lib/chat/markdown.ts` and `apps/web/lib/chat/passages.ts`.

#### Tests

- **the page** (`apps/web/components/chat/passages.test.tsx`):
    - a line never opened holds its `summary` alone, with no list named "Passages shown to the model" on the page, hidden or not, also a moment later, under a stored answer and under one that arrived on the page; opened, it has its list, every passage an item. Both fail where the list is drawn from the first;
    - a click on the line has the list there when the click is over, the line open and its toggle not yet fired, and the toggle that follows changes nothing: it fails where the click draws nothing. A line opened by its `open` alone has its list once its toggle has come: it fails where the toggle isn't heard;
    - an item opened and read, then the line around it folded: the item under it still, open with its text; and the line opened again: the same item, its text, and nothing more asked. It fails where the list is drawn only while the line is open;
    - the three tests of a press, clicked, with Enter and with Space, press a number under a line that holds its `summary` alone, and say so: each fails where the handle doesn't draw the list before it looks for the item;
    - five tests read the items of a line that nothing had opened, and now take them where something has: of two answers that name the same passage, each line's items are taken after the press that draws them, and the line of the answer not yet pressed holds its `summary` alone; a press before the line is there leaves the line, when it comes, with its `summary` alone; beside an answer that names two passages, the line of one that names none is opened before its items are read; the line of an answer that arrives, marked in the frame it comes in by its sentence, is opened before its items are read; and the line that stood before its buttons, which comes with the conversation's read and which nothing opens, is read at each change by its sentence alone, its marks with the buttons in one change, and fails as before where the marks are read in an effect after the paint.
- **the whole stack** (`apps/web/e2e/attach.spec.ts`), unchanged: before the line is clicked none of its items is found, and after it the two; a number pressed with Enter under a line nothing had opened opens the line and the item, in a real browser.
- **What no test holds, and a review reads for:** that the line's `onToggle` asks that a toggle is its own and finds the line open: an item toggles only where the list is drawn already, and a toggle finds the line shut only once it was open (planted without both, it failed no test of the web app); and that a number the line has no item of draws nothing, which the page can't bring about: a number is a button only for a passage the record has, and the items are the record's passages.

#### Consequences

- **Easier:** a line nobody opened holds its sentence alone, and its items are no part of the page until it is opened.
- **Harder:** the line holds a state of React's, and gives a handle that a press calls through a ref handed down from the answer; a press draws the line in its own handler, at once; and the line draws its list in two places, a click on its `summary` and its `onToggle`, to which React hands its items' toggles too.
- **What it leaves:**
    - **a line opened another way than by a press on it gets its list at its toggle,** which the browser fires in a task after it has opened the line: such a line may be painted open before its list is there. Nothing on the page opens a line that way today;
    - **a browser's own search of the page finds a passage's line only under a line that was opened once:** a file's name or a heading in an item is no part of the page before;
    - **a conversation with documents still holds more elements than one without:** the numbers in the answers, the files' lists under the questions, and the lines;
    - **a list once drawn stays** for as long as its line is on the page, folded or open: a reader who opens every line has every list on the page.
- **How to reverse it:** in `apps/web/components/chat/message.tsx`, `Passages` back to drawing its list always, without `drawn`, the click on its `summary`, its `onToggle` and its handle; the article's handlers back to finding the line as the article's next sibling, with `toThePassageOf(pressed, article)`, and `Lead` and `lead` out of `Answer` and `Took`; the comments of `Answer`, `Took`, `Passages`, the article's handlers and `toThePassageOf`, and of `Passage` in `apps/web/components/chat/passage.tsx`; in `apps/web/components/chat/passages.test.tsx`, the five tests this added, `heldBy`, the five tests that read a shut line's items and the comments of the tests of a press; the three rules in `conventions/web/answers.md`; the revisions of 2026-12-12 of ADR 0063 and ADR 0064 that point here; and the item of `docs/known-limitations.md`.

#### Measured

The supervisor's, 2026-12-12, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository.

**The run,** on a scratch stack of `0565dd9`, its production build, in Playwright's Chromium, Firefox and WebKit: a conversation of 300 exchanges whose every question brought a document and whose every answer was shown six passages, beside the same conversation without documents, in turns.

- **The elements on the page:** 34,580 with documents against 22,921 without, 11,659 more. What the documents added: 7,200 the six items of each folded line, 24 a line, drawn while the line was shut; 900 the lines themselves, each a `details`, its `summary` and its `ul`; 2,194 the numbers in the answers; and 1,500 the files' lists under the questions. That is 11,794: the rest of the page held 135 elements fewer with documents than without.
- **A change of the system's between light and dark,** four times each, with documents / without, in ms: WebKit 407 to 464 / 300 to 316 to dark, and 430 to 442 / 297 to 317 to light; Chromium 216.6 to 249.9 / 149.9 to 200; Firefox 166.6 to 283.3 / 132.9 to 158.3.
- **In WebKit,** a choice of Dark or Light by a press: 282 to 322 / 198 to 226 ms; a window made narrower and wider again: 115 to 142 / 84 to 111 ms.
- **100 exchanges opened by their address** were all there 11 to 24 % later with documents.

**A candidate,** a scratch build that drew no item under any line, for timing alone, its `ul` there and empty: 27,420 elements. WebKit's change of the system's scheme took 350 to 364 ms to dark and 327 to 354 to light, where the build as it was, measured right after, took 383 to 403 and 395 to 415; a choice of Dark or Light 227 to 232 ms against 278 to 300; and 100 exchanges were all there 4 to 9 % sooner, the middle in Chromium, Firefox and WebKit 518, 719 and 696 ms against 551, 756 and 765.

**A throwaway of this design,** in a scratch copy of `32659ba`: `tsc` and `eslint` passed, and of the web app's 1,317 tests all but five, each of which read the items of a line that nothing had opened (under "Tests", above). In the simulated page a click on the line's `summary` had its list there by the time the click was over, jsdom firing `toggle` in a task of its own, as browsers do; and a press on a number, by a click, Enter or Space, opened the line and the item, the list drawn in the handler itself. The linter refused a ref written through a property, `lead.current = …` in a layout effect (`react-hooks/immutability`: "Modifying component props or hook arguments is not allowed"), and passed `useImperativeHandle` on a ref handed down as a property. `flushSync` was tried with the tests' React, 19.3.1; the page as built runs the React that Next.js brings (`apps/web/node_modules/next/dist/compiled/react-dom`), 19.3.0-canary.

**The fix as built,** on the same stack brought up again and seeded anew, 300 exchanges with documents and the same without: the build before it, `32659ba`, and the fix in turns, twice, and then the tree as it is handed over once more. Until that last leg the fix drew a line's list at its toggle alone (the third option above).

- **The elements on the page,** under 300 exchanges with documents: 26,964, where the build before held 34,464. The 7,500 fewer are the 300 lists, a `ul` and six items of four elements each. The same conversation without documents holds 22,765. What the documents still add: 2,194 numbers, 1,500 elements of the files' lists, and 600 of the lines, a `details` and its `summary` each; the rest of the page holds 95 fewer than without.
- **A change of the system's between light and dark in WebKit,** with documents, eight times each on each build, in ms: 344 to 371 to dark and 329 to 357 to light, where the build before took 398 to 429 and 364 to 409. On the tree as handed over, four times each: 333 to 375 and 353 to 372. Without documents, four times each: 300 to 315 and 273 to 311, and on the build before 287 to 315 and 268 to 295. **So with documents that frame is 329 to 375 ms where it was 364 to 429, and still over the 350 the performance page held:** the page holds 400 ms for a conversation with documents since.
- **In Chromium** the same change took 199.9 to 216.7 and 183.4 to 216.7 ms, where the build before took 183.3 to 216.6 and 183.2 to 216.7: no difference. **In Firefox** 141.7 to 173.2 and 150.2 to 183.3, against 175 to 192.5 and 166.7 to 199.9.
- **In WebKit,** a choice of Dark or Light by a press, the one long frame, eight presses on each build: 214 to 246 ms, against 262 to 296. A window made narrower and wider again: 99 to 124 and 110 to 125 ms, against 114 to 144 and 108 to 128.
- **100 exchanges with documents opened by their address,** all there, the middle of six later pages: Chromium 520 ms against 535, Firefox 705 against 766, WebKit 683 and 669 against 731 and 734.
- **A line's first opening, by a press on it,** four tries an engine, read at each frame. With the list drawn at the line's toggle alone: in WebKit the list was there in the frame that showed the line open, in 8 tries of 8; in Firefox in 3 of 4, and a frame later in one; in Chromium two frames later in 4 of 4, 35 to 61 ms after the press. With the list drawn in the click on the line too, as handed over: in the frame that showed the line open in 12 of 12, four in each engine.
- **A press on a number under a line that nothing had opened,** until the passage's text was under its item, two tries an engine: 46 and 51 ms in WebKit, 61 and 60 in Firefox, 95 and 84 in Chromium, where the build before took 51 and 47, 59 and 47, 61 and 92. A line shut and opened again, and its other items opened to their texts, took no frame over 50 ms on either build.

### 2026-12-28: a question that takes another's place holds its versions too

A question made on the page "holds the documents it brings alone", and the page makes up nothing of a message's `versions`, no longer hold: since [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md) a question sent in the place of one that got no answer is given, beside its documents, that one's versions and itself, until the next read of the conversation replaces them with the server's.

### 2026-12-28: whose place a question takes

"The question whose place it takes is the last message, a question, once an answer of which nothing arrived is left out" no longer says all of it. Since [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md) a question on the page can be edited, wherever it stands and whether or not it was answered: the new one takes its place, and names its documents again after its own files', by the same function (`brought`). And a last question that has answers already, left at the conversation's end by a try that wrote nothing, no longer gives its place to the next question, which follows the newest of those answers and names its own files' documents alone. Which it is, `placeOf` in `apps/web/lib/chat/sending.ts` says. "Nothing in the box says beforehand that they come along, and none can be taken off there" holds for an edited question's documents too.

### 2026-12-28: the documents named again are rows of the box

"The new question names its own files' documents first … then those of that question it doesn't name yet … until there are 10", "the earlier question's documents are no rows", and "nothing in the box says beforehand that they come along, and none can be taken off there" no longer hold, nor does the revision above where it says the same of an edited question's. Since [ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md) they are rows of the box's list, before its own files, each of which can be taken off; the new question names what the rows show, in their order; and past ten in all Send waits, and none is left out without a word. They are still never deleted by the page, and stay the earlier question's at the server.
