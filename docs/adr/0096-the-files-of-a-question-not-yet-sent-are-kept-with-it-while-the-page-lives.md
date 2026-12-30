# 0096. The files of a question not yet sent are kept with it while the page lives

- **Status:** accepted
- **Date:** 2026-12-29

## Context

Since [ADR 0095](0095-a-question-not-yet-sent-is-kept-with-its-conversation.md) what a conversation's box holds when the conversation leaves the page is kept, and is in the box again when the conversation is next there: its words, the edit under way, and what was taken off an earlier question's files. The files attached in the box were not. The page gave up their uploads and deleted them as the conversation left ([ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md)), so a question written for two files came back with its words and without them, and nothing said that they had gone. ADR 0095 left it to this step.

Below, **a draft** is what is kept of one conversation's box, **its files** are the rows of the files attached in that box, never the documents of an earlier question's ([ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md)), and **the page may delete** a file where ADR 0061 lets it: one the server keeps, of no question that the server may hold.

What the choice had to fit:

- **A document's delete takes it from the question that brought it.** `DELETE /api/documents/{id}` deletes the account's document whoever holds it, and its attachments go with it ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)). So a page must never delete a document that another page may have sent.
- **A tab made from this one begins with a copy of its `sessionStorage`,** as when a tab is duplicated (ADR 0095, "Measured"). So whatever the tab's copy of the drafts holds, two living pages may hold.
- **A file that no question brought is deleted by the server an hour after its upload,** by a job that runs every ten minutes ([ADR 0060](0060-a-document-goes-with-the-last-conversation-that-holds-it.md)), and until then it holds a place of its plan's number, sent or not: a guest has 3, an account 20.
- **An upload is a request of the page's,** of a `File` that only this page has, and a reading is looked at by the page every second while its row is there (ADR 0061).
- **A box is drawn as it is from its first draw,** and takes its height from the window before the reader is put at their place (ADR 0095).
- **What is held for a session is dropped when that session ends** ([ADR 0019](0019-accounts-in-the-one-screen.md)).
- **One person maintains it, on a budget of nothing:** no new dependency, and nothing in the API changes.

## Options considered

1. **Where the files are kept:**
    1. **Nowhere,** as before.
        - Con: a look at another conversation costs every file attached, uploaded and read again.
    2. **In the page's memory alone,** with their draft, and their names in the tab's copy (chosen).
        - Pro: one page holds a document's id, so its delete can take the document from nobody.
        - Con: a page loaded again has the names and not the files.
    3. **In the tab's copy, by their documents' ids.**
        - Pro: they would be there after a reload.
        - Con: a tab made from this one begins with the same ids. Either page could send them, and the other's delete, at "Remove", at a draft let go or as it is left, would take the document from a question that was sent.
    4. **At the server,** with the drafts themselves.
        - Con: the drafts aren't there (ADR 0095): a feature of its own.
2. **A file that isn't uploaded yet when its conversation leaves:**
    1. **Dropped unseen.**
        - Con: the question comes back without a file it was written for, and nothing says so.
    2. **Given up, and said** in its row when the conversation is back (chosen).
        - Con: it has to be attached again.
    3. **Uploaded behind the conversation that is away.**
        - Con: uploads would need a holder above every conversation, with its own queue, refusals and end of the session, for a moment that is short as a rule: an upload of 9 MB took under a tenth of a second on the development machine ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md), "Measured").
3. **When the page is left for good:**
    1. **The files are left to their hour.**
        - Con: no page holds them any longer, and each keeps a place of the plan's number for up to an hour, unseen: a guest who reloads a page with three files could attach none.
    2. **The page deletes them,** those of every draft and of the box on the page, by requests that outlive it (chosen), as it did those of the box.
4. **When the session changes hands:**
    1. **The page deletes them.**
        - Con: it would ask as the next session, about what another one attached: refused where that is another account's, and after a guest's login a delete of what the account was just handed.
    2. **They are left to their hour** (chosen).

## Decision

**The files attached to a question not yet sent stay with its draft for as long as the page lives: they are rows of the box from its first draw when the conversation is next there, and the page deletes none of them meanwhile. A file goes with its draft when that is let go, and with the page when the page is left for good. The tab's copy holds the files' names alone, and a page loaded again says of each that it is no longer attached.**

- **A draft has a fourth member, `files`** (`apps/web/lib/chat/drafts.ts`): the rows of the box's own, in their order, as they are when the conversation leaves (`asLeft` in `apps/web/lib/chat/attached.ts`). A file the server keeps, one it no longer has and one that was refused are kept as they are. One that waits for its upload, or is being uploaded, is given up, and is kept as a row that says so: "Not uploaded: you left before it was. Attach it again." Where its upload is answered all the same, its document is deleted, as before; where the server kept it and no answer came, no row has it (under "What it leaves"). No `File` and no request is kept. A box with a file leaves a draft whatever else it holds.
- **They are in the box from the first draw.** `useAttached` begins with the draft's rows, so Send, the list, the switch for tools and the form's height are as the box is from that draw on, and what is kept is taken in the commit of that draw, with the words: a draft is in one place at a time, its files too. A screen reader is told nothing as they come.
- **A file that comes back is looked at at once,** by one reading of the documents, whatever its state was: its hour may be over, or it may have been deleted elsewhere. Its row then says what is so, and a screen reader is told of what changed. After that the looks are as they were, every second while a file is being read and none otherwise; and a look without an answer is made again after a second. No look is made where no file of the server's came, and none for a conversation that is away.
- **The page deletes a draft's files, those it may, only where the draft is really let go:**
    - its conversation is deleted from the list, at once where it is away, and as it leaves the page where it is there;
    - a hundred newer drafts are kept, and it is the one left longest ago;
    - the page is left for good, at a `pagehide` that isn't `persisted`: the files of every draft and of the box on the page, each once, by requests that outlive the page, from one place;
    - the page comes back from the browser's back/forward cache, and a newer page of the tab has written another copy of the drafts meanwhile: that copy's drafts take the place of the page's, with their files' names, and no other page ever held the ids of the files that the page's had.
- **And nowhere else.** A draft is read, and the tab's copy written, by working on a copy of the drafts that is thrown away, and what that copy lets go of is kept all the same. A page that goes into the browser's cache, and one that is hidden, delete nothing.
- **Back from the browser's cache to the copy it wrote itself, to the letter, the page keeps its drafts,** and their files with them, where it read the copy again before: the copy has the names alone.
- **A session that changes hands lets the drafts go, and nothing is deleted for it.**
- **The tab's copy holds the names,** in the rows' order, of every file whatever became of it, and never the id of a file's document, a row's key or its state. The ids of documents that the copy has had since ADR 0095 are of an earlier question's that were taken off: those are that question's at the server, and the page deletes none of them. A page that reads it makes a row of each: "No longer attached: files aren’t kept when the page is loaded again. Attach it again." It is no document: nothing is looked at for it, and nothing deleted. The copy is believed only where each draft has exactly the four members, the fourth a list of texts, so a copy as ADR 0095 wrote it, without them, is as if there were none.
- **Both new rows are files that will never be sent:** Send waits until they are taken off, they don't count among the question's ten, and "Remove" asks nothing.
- **The plan's refusal says where its places may be held:** "Not uploaded: your plan keeps 3 files at once. Take a file off a question you haven’t sent, or delete a conversation whose questions brought files." It said "off this question", and the files may now wait in another conversation's box.

## Consequences

- **Easier:**
    - a reader can look something up in another conversation, or in the account's place, and send the question with its files afterwards;
    - after a reload the box says which files the question had, where it said nothing.
- **Harder:**
    - the page's deletes are asked from two modules now: from `attached.ts` for a row that is taken off, an upload answered after it was given up and files handed back once their conversation has left, and from `drafts.ts` for a draft that is let go. Whatever lets a draft go has to say what becomes of its files;
    - a draft can't be compared with the tab's copy any longer: the copy has less than the page.

### What it leaves

- **a page loaded again, a closed tab opened again and a tab made from this one have the names and not the files:** the page that was left deleted them, the tab made from this one never had them, and they are attached again;
- **an upload under way, or waiting for the one before it, is given up when its conversation is left,** and the file is attached again;
- **an upload given up may have been kept by the server all the same,** its id never known to the page, as one taken off at that moment (ADR 0061): a document that no row has, for its hour. Its row says "Attach it again", and a guest whose three places are held so is refused a file with none in any box to take off;
- **a page that comes back from the browser's cache after a newer page of the tab changed the session** asks for its old drafts' files to be deleted as whoever has the session by then: refused where that is another account, and after a guest's login a delete of files that the account was handed and no question can hold. And with a hundred drafts kept, the one that a session started over pushes out is asked for with a session that has ended;
- **a draft's files hold places of the plan's number for up to their hour,** in a conversation that the list doesn't mark;
- **a session that changes hands leaves its drafts' files to their hour,** and so does a browser that ends a hidden tab, which tells the page of nothing, and a page that the browser's back/forward cache lets go;
- **a file whose hour passes while its draft waits says so only when its conversation is back,** as does one whose reading failed meanwhile;
- **the rows of a draft are told to no screen reader as they come:** they are in the list, as the words are in the box;
- **a question that didn't arrive while its conversation was away loses its files as before:** the page deletes those it may, and no draft has them;
- **the first look at a draft's files draws the conversation's box once more,** whether or not it changes a row: by it the page knows that the look was made;
- **an edit of the page's code under `make dev` gives up an upload that is under way then,** whose row says "you left before it was", and no longer deletes the files attached.

### How to reverse it

In `apps/web/lib/chat/drafts.ts`: `files` in `Draft`, `StoredDraft`, what `keepIn` hands back with the deletes that follow it, those of `letDraftGo` and `backFromTheCache`, `leaveThePage` back to `keepInTab`, `written`, and the names in the copy, in what is believed of it and in `takeFrom`. In `apps/web/lib/chat/attached.ts`: the two reasons of a refusal, `unseen` with `isUnseen` and the look at once, `asLeft`, `namesOf`, `byName`, `kept`, `leaving` and `bringBack` of `useAttached`, whose last effect deletes the rows again, as the conversation leaves and at a `pagehide`; and the plan's sentence. In `apps/web/components/chat/chat.tsx`, what `useAttached` begins with, and the files in the layout effect that takes the draft and has it kept. Then the tests of `lib/chat/attached.test.ts`, `lib/chat/drafts.test.ts`, `components/chat/draft.test.tsx`, `components/chat/attached.test.tsx` and `e2e/draft.spec.ts` that hold it, the first rule of `conventions/web/documents.md` and the last of `conventions/web/conversation.md`, the two items of the known limitations and the sentence of "Getting started" on a file that is left, and the revisions of ADR 0061 and ADR 0095 that point here. Nothing stored at the server changes. A tab's copy with names is as if there were none to the page before.

## Measured

On 2026-12-29, on the development machine (an M1 Pro), in Playwright's Chromium, Firefox and WebKit, in a window of 1280 by 800.

- **Before, on a stack with ADR 0095's build and the shipped local model:** a file attached in a new chat and ready, with words typed, then looked for after a stored conversation and "New chat", after "New chat" pressed in the new chat itself, after Back and Forward, and after a reload. In all four looks the words were in the box, the row was gone, the API listed no document, and Send could be pressed with the words alone.
- **The look, on the end-to-end stack with this record's build, in the three engines:** 276 observations, 92 an engine, none unexpected.
    - **A stored conversation and a new chat, a file in the box of each:** each had its own file and its own words after the other had been on the page, by "New chat", by Back and Forward, after "New chat" pressed in the new chat, and after the login form and Back. The page asked for no delete in all of it, and read the documents once at each of the two comings where that was counted. Read at each frame from the moment a box came onto the page, it had its row and its words from the first. Sent, the question's request named the document, the file stood under the question, and neither that box nor the next new chat had a row; the other conversation still had its file, and "Remove" there deleted it by one request.
    - **A conversation left while one file was being uploaded and another waited,** each upload held four seconds on its way: back, both rows said "Not uploaded: you left before it was. Attach it again.", Send waited, the server had neither, and nothing was asked to be deleted.
    - **A reload, with a file in each of three boxes, a guest's three places:** hidden first, by the event, the tab's copy had the three names and none of the documents' ids, and nothing was deleted. Loaded again, each box had its words and a row that said that the file is no longer attached, Send waited, and the API listed none of the three 92 to 138 ms after the reload was asked for. For those rows nothing was read and nothing deleted, and a file attached again was ready.
    - **Twenty files of an account's, ten in each of two boxes, and a reload:** the API listed none of the twenty 144 to 156 ms after the reload was asked for.
    - **A file deleted at the server while its conversation was away,** as the hour's job would: back, the row said "Ready" at first, then that the file is no longer kept, by the one look; a screen reader's line said so, and Send waited.
    - **A conversation deleted from the list with a file in its box,** while it was away and while it was on the page: the API no longer listed the file either time.
    - **A guest who signs up with a file in the box:** the box was empty afterwards, the page asked for no delete, and the account had the document, left to its hour. Logged out with a file in an account's box, the guest that followed had no row, and the tab's copy no name.
    - **A tab opened from this one by the page's own script, once this one had written its copy:** it began with the words and a row that said that the file is no longer attached, its storage held no document's id, and it asked for no delete, at that row's "Remove" or as it was closed. The first tab's file was still the server's, and its row as it was.
    - **A conversation of 120 messages left some screens above its end, with two files and words in its box,** a short one opened, and the long one opened again, twice an engine: the same message stood at the window's top, at the same place to the pixel, the form was as high as when it was left (216 px in Chromium and WebKit, 212 in Firefox, where it is 94 and 90 with nothing in it), and its two rows were there from the first frame.
    - **A tab closed, by Playwright's close, with a ready file in its box:** another tab of the same session found no document at the API in Chromium and WebKit, and the file still there in Firefox.
    - **Another document in the same tab and Back:** the three engines loaded the page again, so the rows said that the files are no longer attached, and the server had none. Chromium started without the switch by which Playwright turns the back/forward cache off loaded the page again too, and gave "masked" as its reason: the cache itself was not looked at.
- **After, on the stack of the first look, with this record's build:** in the three looks within the page the file's row said "Ready" beside the words, Send could be pressed, the API still listed the document, and the page had asked for no delete. After the reload the row said that the file is no longer attached, Send waited, and the API listed none. Attached again and sent, the file stood under the question, and the model's answer was written from it.
- **Mistakes planted in a scratch copy of the tree, each run against the tests of the two modules and of the page:** 50, of which 49 failed a test. In a first run 48 did. Of the two that failed nothing, one was the note of what the page last wrote to the tab, left as it was when the page removes its copy: a newer page's copy that is to the letter one this page wrote before would have been passed over. A test holds it now. The other is the one that no test holds: the rows of a draft as it is taken taking the place of others that the first draw had, which nothing but an edit of the page's code under `make dev` was found to bring about.
- **Not measured:** a real back/forward cache; a page really hidden, behind another tab or by a phone's browser; a tab the browser duplicates, for which a tab opened by script stands here; a tab closed by a person, in Firefox above all, where Playwright's close left the file; an edit of the page's code during an upload under `make dev`; a screen reader, as a conversation comes with its files' rows; a phone; how long a conversation takes to come with a draft's files, beyond that its box is as it was from the first frame.
- **The look's own driver, in Firefox:** with a listener for each press, as the end-to-end tests wait for a chooser, a second press of "Attach files" opened no chooser in 10 runs of 26 of the long conversation's scene, though the page had the click and pressed its input each time; with one listener kept for the page's life, in none of 8. The look keeps one. The end-to-end tests run in Chromium, where it was not seen.
