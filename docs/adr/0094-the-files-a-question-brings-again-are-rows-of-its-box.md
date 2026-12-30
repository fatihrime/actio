# 0094. The files a question brings again are rows of its box

- **Status:** accepted
- **Date:** 2026-12-28

## Context

A turn answers from the documents attached on its own branch alone ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)). So a question that takes another question's place, a new version beside it, has to name that question's documents again. The page does that in two cases: since [ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md) for a question sent where the conversation ends with one that got no answer, and since [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md) for the edit of a question.

It did both without a word. Nothing in the box said that those files come along, none of them could be taken off there, and past ten in all the earlier question's last were left out silently. A reader who edited a question because it had brought the wrong file sent that file again. Both records left it under "What it leaves", and this one settles it.

Below, **the earlier question** is the question whose place the box's question would take if it were sent now.

What the choice had to fit:

- **The box shows files already** ([ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md)): a list named "Files attached", a row a file, each with a line that says what is becoming of it and a button "Remove", and Send that waits for them.
- **The page deletes a file of the box that won't be sent** (ADR 0061), and the earlier question's documents are that question's: at the server, and under it on the page.
- **Which question gives its place changes with much:** an edit that begins, ends, is sent or comes back, another version shown, a read of the conversation, a turn's end.
- **The page doesn't always know how the conversation stands:** right after a question is sent, and until the read that follows a turn that ended in any way but well, a question stands last that may be answered, stored or refused.
- **One person maintains it, on a budget of nothing:** no new dependency, and nothing in the API changes.

## Options considered

1. **Where the rows live:**
    1. **In the state of the box's own files** (`useAttached`), put there and taken away at each event that changes whose place a question takes.
        - Pro: one list, held in one place.
        - Con: many events, and one that is missed shows another question's files. And that state is what the page deletes from.
    2. **Worked out at each draw,** from the messages, the edit and what the page knows of an answer under way, with what was taken off as the one state (chosen).
        - Pro: no event can be missed, and none of these documents is ever where a delete looks.
        - Con: the box's list is made of two sources, and "Remove" has to tell them apart.
2. **Their order:**
    1. **The box's own first,** as ADR 0062 named them.
        - Con: a file attached during an edit comes in above rows that are there already.
    2. **The earlier question's first** (chosen).
        - Pro: a new row comes after those there, as ever.
        - Con: such a question names its documents in another order than before.
3. **Past ten in all:**
    1. **The last of the earlier question's are left out,** as before.
        - Con: what the box shows isn't what is sent.
    2. **Send waits,** and says why, as it does for ten ready files (chosen).
        - Pro: which file stays behind is the reader's to say.
4. **What was taken off:**
    1. **Kept for as long as the conversation is on the page.**
        - Con: no way back to a file that was taken off by mistake, since the page can't attach another question's document.
    2. **Let go when an edit begins or ends** (chosen).
        - Pro: "Cancel", and "Edit" again, bring every file back.
5. **While the page doesn't know how the conversation stands:**
    1. **The rows are shown all the same.**
        - Con: every refused question with files shows its own files for a moment as an earlier question's.
    2. **They are not shown** (chosen).
        - Con: in one moment a question can be sent that names files no row shows (under "What it leaves").

## Decision

**The documents of the question whose place the box's question would take are rows of the box's list, before the box's own. Each says which question it is from and has "Remove", which takes it off the new question and deletes nothing. What is sent names exactly the rows, and past ten in all Send waits.**

- **Which question that is** (`earlierQuestion` in `apps/web/lib/chat/sending.ts`) is worked out as the page is drawn, by no effect and by no state that copies it. While a question is being edited, that question, whatever else is going on. Otherwise the conversation's last question, while the page knows of nobody who is answering it: no answer is being written, none that the page reads along with or looks for, and no read is under way after a turn that ended badly. But not a last question that has answers already, as far as the page has read: a question sent there follows the newest of them and takes no place (ADR 0093). Whose place a question takes stays `placeOf`'s to say, for the rows as for what is sent.
- **The list** (`boxRows` in `apps/web/lib/chat/attached.ts`) begins with that question's documents, in the order it named them, and the box's own files follow, as before. A row looks as one of the box's own that is ready, and says "From the question you’re editing", or "From your last question, which got no answer". A document that a file of the box's own has too, as one that came back from a question the server stored after all, is one row, the box's own. A stored conversation that ends with such a question has its rows from the box's first draw. The state of the box's own files never holds one of them, and the type of a row keeps the two apart: the page deletes only what is a file of the box's own (`deletable`).
- **"Remove" takes a document off the new question.** The row goes at once, the keyboard goes on the box, and no request is made: the document stays the earlier question's, at the server and under it on the page. What was taken off is one small state of `Chat`'s, held with that question's id (`TakenOff`), and it counts only while that question is the earlier one. It is let go when an edit begins or ends, and when a question is sent. "Try again" lets go of nothing. "Remove" on a row of the box's own whose document the earlier question has too takes it off both.
- **Send names the rows** (`brought`), from the same function that makes the list: the earlier question's documents that weren't taken off, then the box's own. The same documents stand under the new question from its first draw.
- **Ten are counted over all the rows.** While there are more, Send waits, with "A question brings 10 files at the most: take some off.", and a file chosen when ten rows are, or may become, sendable is not uploaded, as before.
- **A question that didn't arrive comes back with what had been taken off** taken off again, beside its words, the edit it was and its own files, so that the second Send names what the first did. Where something was taken off by then, as in an edit begun meanwhile, that stays. And where it was taken off the very question that didn't arrive, whose own button was pressed while it waited, it goes on with the edit that question goes on as (`offAgain`). An own file of that question that was taken off it so stays off as well: when the others come back it is taken off the box as "Remove" does it, in the same draw, and so it is deleted where the server was heard to refuse the question, and left alone where it may hold it (`resync` in `apps/web/components/chat/chat.tsx`).
- **No row while the page doesn't know.** From a question's Send until its answer has ended, or the read after a bad end is over, no document is a row as an earlier question's, at any draw, unless an edit is under way. The page stops being unsure of how a turn ended in the very draw that shows what it read, where it did a draw later before (`findOut`): so the rows come in that draw. The notice of how the turn ended is in it too where a frame has passed since the reading ended, and comes a frame later otherwise. Where the read couldn't be made, the page goes by the question it has, and its files are rows then.
- **Nor while a question waits to follow an answer.** One that is sent where the last question has answers already is sent once the server has shown the newest of them (`sendAfter`, ADR 0093), and the branch it shows may go on from that answer and end with a question that got none. That one's files aren't the waiting question's to bring: until it is sent, they are no rows and don't count among its ten (`following`). Where it isn't sent after all, they are rows from then on. And the wait is over for the rows as soon as any question is sent: one that the reader sends meanwhile, as an edit, while the server is still asked, is gone by as any other is.
- **A screen reader is told when they come,** in a second `role="status"` line of the box's form, there from its first render: "2 files of the question you’re editing come along.", or "1 file of your last question, which got no answer, comes along." Its words are worked out from the rows (`comingAlong`), so they change when the rows come and when one is taken off, and not at a look.

## Consequences

- **Easier:**
    - a reader sees before Send which files go with the question, and from where;
    - a question can be put again without a file it brought, and nothing is left out without a word.
- **Harder:**
    - the box's list has rows of two kinds, which "Remove", the count and the deletes tell apart;
    - a question that takes another's place and brings files of its own names its documents in another order than before, the earlier question's first;
    - a reader whose question brought ten files has to take one off before the next question in its place can bring another.

### What it leaves

- **a file taken off comes back only by "Cancel" and "Edit" again,** or, for a question that got no answer, by "Edit" under it. Each brings back the others that were taken off too. The page can't attach another question's document;
- **what was taken off a question that got no answer is let go when an edit of another question begins:** once that edit is cancelled, the last question's files are all there again. The same goes for a question that didn't arrive while another was being edited: its words come back at that edit's "Cancel", and what had been taken off with them is let go then;
- **one moment in which a question can be sent and the rows aren't shown:** while the page reads how a turn stands that ended in any way but well. A question sent then takes the last question's place and names all of its documents, as before, but for those taken off it before, as after "Try again"; and past ten in all the last of those are left out. Send isn't held for it;
- **where that read can't be made,** as on a connection that is down, the question on the page counts as the last question, which got no answer, though the server may have it, or never got it: its files are its rows, and none that is taken off is deleted then;
- **files that are lost to the page:** a question sent in the place of such a one, itself refused, and then read not to be at the server, neither of the two. Its words come back, and the first question's files, which the page no longer holds, don't: the second Send names none of them. So ADR 0061 left it for a question whose send got no answer;
- **where the page hasn't read which answers the last question has,** as after "Try again" whose answer completed with no words, that question's files are rows "From your last question, which got no answer" though it has an answer, and a question sent takes its place, as ADR 0093 left it;
- **nothing of it outlives a reload,** or the conversation's leaving the page: what was taken off is there again;
- **a row says nothing of a document deleted since the conversation was read,** as a program can delete one through the API: the question that names it is refused once, as ADR 0062 left it, and the read that follows no longer has it;
- **the switch for the chat's tools goes by every question on the page still** ([ADR 0072](0072-the-page-has-a-switch-for-the-chats-tools.md)): taking off every file of an edited question doesn't make its answer one with tools;
- **the box grows when the rows come,** at a press on "Edit" and where a question ends without an answer, by a row a file;
- **no screen reader was heard with it.** Where a stored conversation ends with such a question, the line has its words from the box's first draw, and whether they are said then is the screen reader's to decide.

### How to reverse it

In the page: `earlierQuestion` in `apps/web/lib/chat/sending.ts`; in `apps/web/lib/chat/attached.ts` `Again`, `Row`, `TakenOff`, `offOf`, `offAgain`, `boxRows`, `comingAlong`, `BoxFiles` and the count that `withChosen` and `choose` are given, with `brought` given the earlier question's documents again, after the rows', and `blockedBy` asked of the box's own rows; in `apps/web/components/chat/chat.tsx` the state `off` with what sets it, `off` in `sent` and in `latest`, what `resync` takes off again after `giveBack`, the state `following`, the rows and `takeOff`; the second status line in `composer.tsx`. `heard`, by which the page is sure in the draw that shows a read, can stay. Then the tests of `lib/chat/attached.test.ts`, `lib/chat/sending.test.ts`, `components/chat/attached.test.tsx`, `e2e/attach.spec.ts` and `e2e/turns.spec.ts` that hold it, the first and the third rule of `conventions/web/documents.md`, what `conversation.md` says of an edit's files, the sentences of the architecture page, "Getting started", the development page and the known limitations, and the revisions of ADR 0061, ADR 0062 and ADR 0093 that point here. Nothing stored changes, and nothing in the API.

## Measured

On 2026-12-28, on the stack of `make e2e`, whose model is the fake one, in Playwright's Chromium, Firefox and WebKit, in a window of 1280 by 800, on the machine of this project's other measurements. The machine wasn't quiet: its load average was 7.9 when the timed run began, and 11.0 at the look.

**What the rows cost in a long conversation.** A conversation of 300 exchanges, made through the API, each question four short lines of markdown and each answer its echo, with all 600 messages drawn; its last question brought two files, the one before it none. Each time is from the press to two frames after what it brings was on the page; the longest frame is the longest time between two frames in that span.

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| A press on "Edit" under the question with two files, three presses | 66 ms | 105 to 116 ms | 67 to 83 ms |
| Its longest frame | 17 ms | 25 to 41 ms | 17 ms |
| A press on "Edit" under the question without files, three presses | 66 to 116 ms | 107 to 123 ms | 67 to 83 ms |
| Its longest frame | 17 to 33 ms | 33 ms | 18 to 23 ms |
| The edit sent with its two rows, until Stop came | 50 ms | 81 ms | 49 ms |
| Its longest frame, and the longest from there to the answer's end | 17 and 17 ms | 32 and 42 ms | 19 and 23 ms |
| A question stopped before its first word, from Stop until its file was a row | 244 ms | 246 ms | 249 ms |
| Its longest frame | 17 ms | 42 ms | 19 ms |

- **The rows cost a press on "Edit" nothing that was measured:** with two files as without, and no frame over 42 ms where they came or were sent. Chromium reported no task longer than 50 ms.
- **From Stop to the row is the server's time,** which stops the turn and is read twice: no frame of it was longer than 42 ms, and the reader was at the conversation's end when the row had come.

**The look.** In the three engines, with nothing unexpected in 250 observations, and in 18 of the timed scene:

- **an edit's rows** came in one change of the page, both at once, and with them the box's form was 252 px high where it had been 94, in Firefox 248 and 90. A row of the edited question's was 710 by 52 px, as a row of the box's own is. The reader stayed at the conversation's end, and nothing scrolled sideways. The keyboard was on the box, and Shift+Tab from there reached the last row's "Remove" first, in WebKit with Option held. The second status line said "2 files of the question you’re editing come along.", and after one was taken off, "1 file of the question you’re editing comes along.";
- **a file attached during the edit** stood after the question's two. "Remove" on one of those took its row off, left the keyboard on the box, and asked nothing of the server. The edit that was sent asked one request, the turn's, which named two documents, the one left and the new one, after nothing; they stood under the new question at once, and the answer echoed the passage of the file that was left. "Previous version" showed the earlier question with both its files, and the server listed all three documents;
- **taken off, then "Cancel":** the list was hidden and the second status line said nothing. "Edit" again showed both rows;
- **a question with a file, stopped before its first word:** the list changed four times, the box's own row, none while Stop was there, none still once Stop was gone, and then the question's file as a row, in the change in which the page said "This answer was stopped before it was finished.", three to five frames after Stop had gone. After a reload the row was there at the box's first sight, and the form's height was the same in each of twelve frames. The row taken off, the next question's request named no document, its answer echoed no passage, no file stood under it, and the server still listed the file. "Previous version" showed the stopped question at the end again, its file a row;
- **while an answer was written,** 350 to 700 frames, no row of an earlier question's at any change. After a turn whose model failed, the failed question's own file was a row one or two frames after Stop had gone, never while it was there, and "Try again" took it off the page for as long as the try was on its way;
- **an edit begun while another answer was being written** had its rows at once, with Stop there;
- **a window 390 px wide:** two rows, the page didn't scroll sideways, a name of 166 characters was cut to 234 px, whole in its title, and "Remove" stood whole inside its row. Dark, and in Chromium with forced colours, where a row has a line of 1 px around it, were looked at in pictures.

**Through the real model,** on the stack of `make up` with the shipped models, Qwen 3.5 4B and `bge-m3` on this machine's Ollama, in Chromium: a question that brought two files, of one passage each, was answered from the first 2.5 s after it was asked, "You must oil the chain of your Tern every month with a dry lubricant [1]." "Edit" showed both files as rows of the box. With the first taken off, the edit was answered 2.1 s after its send, from the second alone, "The tyres of your Tern can take a maximum of four bar. [1]": one passage shown to its model, the one file under the question, and "2 of 2" with no reload. Its request named one document, and no delete was asked. "Previous version" showed the earlier question with both its files, and a reload the version shown last, with no row in the box.

**The end-to-end tests** hold both flows in Chromium, and that a stop leaves the file a row (`e2e/attach.spec.ts`, `e2e/turns.spec.ts`); Firefox and WebKit were looked at by hand, as above.

## Revisions

### 2026-12-29: what was taken off is kept with its conversation

"Nothing of it outlives a reload, or the conversation's leaving the page: what was taken off is there again", under "What it leaves", no longer holds for the same tab. Since [ADR 0095](0095-a-question-not-yet-sent-is-kept-with-its-conversation.md) what was taken off is kept with the box's words and the edit under way, and is off again when the conversation is next on the page, also after a reload. It counts as before only while the earlier question is still that one, and is let go when an edit begins or ends and when a question is sent. In another tab, and once the session changed hands, every file is there again.

### 2026-12-30: no row while the page owes a read of the conversation

"Where the read couldn't be made, the page goes by the question it has, and its files are rows then", under "No row while the page doesn't know", holds now only for a read that the server refused. A read that found no server, one that got no answer at all or one of 500 or more, is one the page still owes: it makes it again by itself until a server answers ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of 2026-12-30), and until then it doesn't know whether its last question arrived, as while the first read was under way. So no document is a row as that question's meanwhile, and the rows come in the draw that shows the read that was answered.

**What it costs.** "One moment in which a question can be sent and the rows aren't shown", under "What it leaves", was the length of one read. It is as long now as the page owes the read: until a server answers and the next try is made, which in a window that is seen comes up to 30 seconds after that, the longest wait between two tries. A question sent in it takes the last question's place and names all of that one's documents, as before, and its reader can neither see them nor take one off.

**Why now.** Until that revision the page asked once and went by what it had from then on, for good: the rows were the one way to send the question again with its files. Now the server's word comes by itself, seconds after the server is back, and rows shown before it would be taken away again where the question had arrived after all.
