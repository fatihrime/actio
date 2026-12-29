# 0093. An answered question is edited in the box

- **Status:** accepted
- **Date:** 2026-12-28

## Context

A conversation is a tree ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)): the messages that follow the same message are versions of each other. Since [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md) the page goes between them, and since [ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md) another answer is asked for under the conversation's last one. The API takes a new version of any question: a question with the `parent_id` of the message it is to follow. But the page sent one in a single case, a question sent after one that got no answer. A reader who had worded a question badly, and was answered, could only write it anew at the end, under the answer to the bad one, which its model was shown too.

This record is the third of three steps.

It also settles what ADR 0092 left to it. "Try again" makes a question the conversation's end again, and a try that writes nothing leaves it there. By the page's rule for a question sent after one that got no answer, the next question took that question's place: its model was shown neither the question nor the answers it had, which the reader had read.

What the choice had to fit:

- **The box's text is the browser's own,** and no draw of the page writes it ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the box's text is the browser's own, and no draw writes it").
- **An `article` is the message's words and nothing else** ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)), `Message` is memoized, and nothing is added after an element that holds much (ADR 0015).
- **A long conversation is drawn in steps,** of which only some are shown (ADR 0015, revisions "a long conversation opens newest first" and "fewer messages at once, the end without a wait, the place kept over a reload"): an early question may stand in one that is out of sight.
- **A turn answers from the documents attached on its own branch** ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)): a new version of a question that brought a file has to name the file again.
- **One person maintains it, on a budget of nothing:** no new dependency, and nothing in the API changes.

## Options considered

1. **Where a question is edited:**
    1. **In its bubble,** which becomes a box of its own.
        - Pro: the words are changed where they stand, with what is before them in view.
        - Con: a second place where words are written, with everything the box has built again: the files, Send and the limits that hold it, the keys, an input method, a question that comes back when it didn't arrive.
    2. **In the box** (chosen).
        - Pro: one place where words are written, with its files, Send and the limits that hold it.
        - Con: what the box held has to go somewhere: it is kept for "Cancel" alone. And the question may be far from the box.
2. **Under which questions:**
    1. **The last one alone,** as "Try again" stands under the last answer alone.
        - Pro: nothing but its answer leaves the page.
        - Con: a question that was worded badly three questions ago can't be edited, though the API takes it.
    2. **Every question** (chosen).
        - Pro: an edit is two acts, a press and a Send, and between them the box says that the earlier question is kept with what followed it. That is a press away under the new one.
        - Con: an edit of an early question takes everything that followed it off the page.
3. **What a question follows that is sent after a try that wrote nothing:**
    1. **What the try's question followed:** it takes that question's place, as it did.
        - Con: its model is shown neither the question nor its answers, which the reader has read, and nothing on the page says so.
    2. **The API shows the earlier answer again by itself** when a try writes nothing.
        - Con: weighed in ADR 0092: the word of how the try ended is lost with it.
    3. **The newest of the question's earlier answers, which the page asks the API to show first** (chosen).
        - Pro: the model is shown what the reader had read.
        - Con: one request more before the turn, in that state alone, and a question that isn't sent where it fails.

## Decision

**Under every question on the page a quiet button, "Edit", puts the question's words into the box, which says that a question is being edited, with a way to cancel. Sent, the new question takes the edited one's place: it follows what that one followed, the messages from that one on leave the page, and the control under the new question leads back to them. And a question sent where the conversation ends with a question that already has answers follows the newest of those answers, which the page has the server show first.**

- **The button** (`EditQuestion` in `apps/web/components/chat/edit.tsx`) says "Edit" and is named "Edit this question". It stands under every question from its first draw, after the files the question brought, in one line at the right with the control of its versions, which keeps its place at the line's end. It is quiet, as "Try again" is, and a screen reader isn't told of it when it comes. It is never disabled: a press asks nothing of the server, and what can't be sent is held by Send. While its question is being edited it is pressed (`aria-pressed`), its word underlined.
- **It hears of the edit through a context** (`Edits`), which holds the question that is being edited and what a press does, and whose value changes only when an edit begins or ends. The buttons alone read it: they are drawn again then, and no message's words are.
- **A press** (`pressEdit` in `chat.tsx`) writes the question's words into the box, through the one function that writes it (`writeBox`), and puts the keyboard after the last of them, with the end of a text longer than the box in view. The edit is drawn before the keyboard goes there, so that the line below describes the box by the time the keyboard arrives. What the box held, its words alone, is kept. Another question's button pressed meanwhile replaces the words, and what is kept stays what the box held first. The same button pressed again ends the edit. The code that draws answers and the model are asked for, as when a question is written, and nothing else is asked.
- **The box says so** (`Composer`): a line first in its form, "Editing your question. The earlier one is kept, with what followed it.", with "Cancel", named "Cancel the edit". It is on the page from the box's first render, `hidden` while there is no edit, and describes the box while there is one. "Cancel", and Escape in the box, give the box back what it held, or empty it, and leave the keyboard there. An Escape of an input method's is that method's.
- **Where a question goes is one function's to say** (`placeOf` in `apps/web/lib/chat/sending.ts`): the messages it follows, and the question whose place it takes. The edited one's place, whatever followed it; or after a given answer; or at the end, where one that got no answer gives its place, as before.
- **An edit that is sent is one request, the turn's.** It has a new id and the `parent_id` of the message before the edited question, `null` for a first one. It names its own files' documents, then the edited question's, and stands with them, and with its versions, that one's and itself, from its first draw, as a question in the place of one that got no answer does ([ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md), ADR 0091). The conversation isn't read for it.
- **The conversation's end is where the edited question stood** (`toTheEnd`): the messages leave in the draw that shows the step the new question stands in, and with it whatever is above it on the page already. So the new question and the line that waits are on the page in the task of the press, wherever the reader was.
- **An edit that didn't arrive comes back as an edit.** The question last sent holds which question it was an edit of. Where its words go back into the box, the edit is under way again, if the conversation as read still has that question, with nothing kept for "Cancel". Where the box holds other words by then, those of an edit begun while the question waited, the words that didn't arrive are what that edit keeps for "Cancel", if it kept nothing: before there was an edit, only what the reader had written could stand in their way. And where that edit is of the very question that didn't arrive, its button pressed while it waited, the box's words go on as what the question was: the edit of the one whose place it took, or a question of their own.
- **An edit is over when its question is no longer among the page's messages,** as once another version of it, or of a question before it, is shown. That is worked out as the page is drawn, from the messages, by no effect. The box keeps its words, which are a new question's from then on.
- **A question sent after a try that wrote nothing** goes by what the server last said of the question at the conversation's end (`earlier_answers`). Where that question has answers, and isn't itself being edited, the page asks the server to show the newest of them (`sendAfter`), and sends the question after that answer in the task in which it shows the branch. Until then nothing is taken from the box and nothing on the page changes. Another Send, and a press that shows a version, ask nothing meanwhile. The other way round, a Send while a press that shows a version still waits is sent all the same: what the reader did meanwhile wins (ADR 0091), and that press's late answer changes nothing. Where the reader asked again, began an edit or emptied the box meanwhile, or a file they attached is still being read, the question isn't sent, and the box keeps what it holds. Where the server can't show the answer, nothing is sent, and the page says why, as it does when a version can't be shown, by one function for both (`branchOf`).

## Consequences

- **Easier:**
    - a question is put otherwise where it was asked, and the answer to the first wording is a press away;
    - after a try that wrote nothing, the conversation goes on from the answer the reader had.
- **Harder:**
    - every question has one more button under it, and a line of its own for it;
    - an edit of an early question takes everything that followed it off the page, and brings all of it back at once at "Previous version", or where the edit is refused;
    - the box holds one of two things, a new question or an edit, and whatever writes it has to say which.

### What it leaves

- **the edited question's files come along without a word** until the next step: nothing in the box says so before Send, and none can be taken off there;
- **what the box held when the edit began is let go at Send;**
- **a second edit sent of a question whose first edit the server stored unseen,** as when its request got no answer, makes a third version;
- **where the page hasn't read which answers the last question has,** as after a try that completed with no words, or where the read after a try couldn't be made, a question sent takes that question's place, as before;
- **the newest earlier answer may have been followed by other questions,** on a branch that was left. The new question follows that answer all the same, beside them, and says so only from the next read of the conversation on;
- **"Try again" under an earlier answer still isn't there:** an answer that isn't the conversation's last is asked again by an edit of its question that changes nothing;
- **a question that didn't arrive while another was being edited comes back at "Cancel" as a question of its own,** also where it was an edit, and not at all where that edit had kept other words. And where it comes back into a box that was emptied during an edit, what that edit kept is let go;
- **where a Send took the wait over from a press on a version, and wasn't sent after all,** as where the server couldn't show the answer it was to follow, the server may show the pressed version while the page shows the conversation as it was, until the next read;
- **an edit that the server refuses brings everything that followed the edited question back in one draw,** and the reader is at the conversation's end then, not at that question;
- **the switch for the chat's tools goes by every question on the page** ([ADR 0072](0072-the-page-has-a-switch-for-the-chats-tools.md)): an edit of a question from before the conversation's first document is asked without tools, as the switch shows it at the press, though its branch will have no document;
- **no screen reader was heard with it:** neither that the line is said as the keyboard arrives on the box, nor that nothing is said of the draw between the edited question's leaving and the new one's arrival, which are one task, and in which the page of a conversation's first question holds its first words, "What would you like to know?".

### How to reverse it

In the page: take out `edit.tsx` with its test, `EditQuestion` in `message.tsx`, whose line is then the control's alone, and the line and Escape in `composer.tsx`; in `chat.tsx` the state `edit` with `pressEdit`, `endEdit`, the context and `latest`, and `edited` in `sent`; `sendAfter`, with which a question sent after a try takes its question's place again. `placeOf` and `toTheEnd` can stay: without an edited question or an answer to follow they say what was said before. Then the rule in `conventions/web/conversation.md` with its opening words, what `documents.md`, the README, the architecture page and the known limitations say of it, and the revisions of ADR 0015, ADR 0062 and ADR 0092 that point here. Nothing stored changes: the versions are the server's, and the page goes between them.

## Measured

On 2026-12-28, on the stack of `make e2e`, whose model is the fake one, in Playwright's Chromium, Firefox and WebKit, in a window of 1280 by 800, on the machine of this project's other measurements. The machine wasn't quiet: its load average was 4.5 when the timed run began.

**What an edit costs in a long conversation.** A conversation of 300 exchanges, made through the API, each question four short lines of markdown and each answer its echo, with all 600 messages drawn. Each time is from the press to two frames after what it brings was on the page: the words in the box, Stop, or the messages. The longest frame is the longest time between two frames in that span.

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| A press on "Edit" under the last question, three presses | 64 to 147 ms | 117 to 160 ms | 62 to 130 ms |
| Its longest frame | 17 to 33 ms | 33 to 43 ms | 18 to 26 ms |
| The edit of the last question sent, until Stop came | 76 ms | 119 ms | 52 ms |
| Its longest frame, and the longest from there to the answer's end | 17 and 17 ms | 33 and 41 ms | 27 and 22 ms |
| The edit of the fifth question sent, 590 messages leaving the page | 53 ms | 78 ms | 64 ms |
| Its longest frame | 17 ms | 41 ms | 39 ms |
| "Previous version" under it, the 600 messages back | 286 ms | 327 ms | 255 ms |
| Its longest frame | 117 ms | 191 ms | 167 ms |
| "Next version", the edit again | 128 ms | 140 ms | 128 ms |

- **No frame was longer than 51 ms at an edit's beginning, at "Cancel" or at its send,** whichever question was edited; Chromium reported no task longer than 50 ms there. Which messages were drawn again wasn't counted in the browsers: a component test counts that no answer is.
- **A long branch that comes back is drawn at once,** in one frame of 117 to 191 ms for these 600 short messages, and Chromium reported one long task for it, of 123 ms: as ADR 0091 measured it for a press on a version. Longer answers weren't measured.

**An edit while steps are held back.** The same conversation, opened by a reload at a place near its twentieth question, and a question in the window edited and sent at once. In Firefox 346 of the 600 messages were drawn at the press and in WebKit 186, the end not yet shown: the new question was in the window two frames after Stop came, 72 and 71 ms after the press, the last question on the page, and the reader at the end. Chromium had drawn all 600 by the press. "Previous version" under the new question then brought all 600 messages back, in their order, those that had not been drawn before the edit among them.

**The look.** In the three engines, with nothing unexpected in 270 observations, and in 90 of the timed scenes:

- **the button** was 34 by 24 px, 8 px under the question's bubble, its right edge the bubble's, and the answer began 24 px under it. Beside a control of versions it stood 6 px before it, on its line, the control where it stands without it. The keyboard reached it from the box by Shift+Tab twice, past "Try again", in WebKit with Option held, as that engine moves to a button. Enter on it put the question's words into the box, the keyboard after the last of them, and asked nothing of the conversation; Escape emptied the box again, and a press on the pressed button did too;
- **an edit that was sent** asked one request, the turn's, with the `parent_id` of the message before the edited question, `null` for a first one, and the new answer echoed the new words. "2 of 2" stood under the question, "Previous version" showed the earlier exchange, and a reload showed what the server kept. A question edited twice from its first version said "3 of 3", and the server said the same three;
- **a question sent after another answer was stopped before its first word** asked two requests, the branch and then the turn after that answer, and the page showed the question, its earlier answer, the new question and its answer, as it did after a reload. The same question edited instead asked one, and took its place;
- **a window 390 px wide** folded the box's line onto two, beside "Cancel", and the page didn't scroll sideways;
- **a question, and a draft, of 40 lines:** after "Edit", after Escape and after "Cancel" the end of the text was in view in the box, the keyboard after it.

**Through the real model,** on the stack of `make up` with the shipped model, Qwen 3.5 4B on this machine's Ollama, in Chromium: a question was answered 3.7 s after it was asked, edited in the box, and answered again 1.2 s after the send. "2 of 2" stood under it with no reload, "Previous version" showed the first exchange, and a reload the version shown last.

**The end-to-end tests** hold the four flows in Chromium (`e2e/versions.spec.ts`, `e2e/attach.spec.ts`); Firefox and WebKit were looked at by hand, as above.

## Revisions

### 2026-12-28: the edited question's files are rows of the box

"The edited question's files come along without a word", under "What it leaves", no longer holds, and "it names its own files' documents, then the edited question's" no longer does. Since [ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md) that question's documents are rows of the box from the press on "Edit" on, before the box's own files, each of which can be taken off, and the edit names what the rows show, in their order. "Cancel" takes them away with the edit, and the next edit has every one again. An edit that didn't arrive comes back with what had been taken off taken off again.

### 2026-12-29: a refused edit leaves its reader at the edited question

"An edit that the server refuses brings everything that followed the edited question back in one draw, and the reader is at the conversation's end then, not at that question", under "What it leaves", no longer holds, and neither does "brings all of it back at once", under "Consequences". What followed comes back in steps, below its first part, and the edited question stands where the new one stood in the window, the edit's words in the box again as before. Where all that follows the question is in the window with it at the conversation's end, as a short answer to the last question, a reader who was at the end is at it still: [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md), revision "a branch that comes onto the page comes in steps". So it is for "Previous version" under the new question. An edit that is sent still takes what followed the old one off the page in one draw.

### 2026-12-29: a question sent after an answer with nothing to read follows the newest of the others

"A question sent after a try that wrote nothing", under "Decision", now holds also where the try left an answer that has nothing to read: blank space alone, or a tool's call and no word. The server stores such an answer, so the conversation ends with it and not with the question, and the read says no `earlier_answers`. A question sent there took the place of the question before it, or, after blank space alone, followed the blank answer; either way its model was shown none of the answers the reader had read. Now it follows the newest of that answer's other versions, which the page knows from the answer itself, by the same way (`sendAfter`), and takes its question's place only where there is no other, or while the page last heard of that answer's turn as running, as after a reading that broke off. So "where the page hasn't read which answers the last question has, as after a try that completed with no words", under "What it leaves", is left for a try of which the server kept nothing. Which answers those are, one function says (`otherAnswers`), and why, [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md), revision "an answer with nothing to read says which of its versions it is".

### 2026-12-29: an edit under way is kept with its conversation

An edit was let go when its conversation left the page, and at a reload, though this record didn't say so. Since [ADR 0095](0095-a-question-not-yet-sent-is-kept-with-its-conversation.md) it is under way again when the conversation is next there, in the same tab and session, from the first draw: the box's words, its line, the button pressed, and what "Cancel" puts back. Where the conversation no longer shows the edited question by then, the edit is over by the rule under "Decision", and the box's words are a new question's.
