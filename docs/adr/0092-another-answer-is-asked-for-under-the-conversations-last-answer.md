# 0092. Another answer is asked for under the conversation's last answer

- **Status:** accepted
- **Date:** 2026-12-28

## Context

A conversation is a tree ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)): the answers to one question are versions of each other, and since [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md) the page goes between them. The API answers a question once more whenever it is asked to. But the page asked for that only where a turn had ended badly: "Try again" stood in the notice of how a turn ended, and a good answer has no such notice. A reader who wanted another answer to compare had to write the question anew.

And a try could take the answer away. The question that is answered again is made the end of the branch that is shown, and an answer shows its own branch once it is stored. Where the new turn writes nothing, stopped before its first word or failed, the question stays at the end: the page showed the question, how that try ended, and no way to the answers the question had, which ADR 0091 named under "What it leaves". Under a stopped answer that was a small loss. Under a good one it is the answer the reader had.

This record is the second of three steps. The third edits a question that was answered.

What the choice had to fit:

- **The server is the truth** about a conversation ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)): which answers a question has is its to say, to a page that was reloaded and to another window too.
- **An `article` is the message's words and nothing else** ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)), `Message` is memoized, and nothing is added after an element that holds much (ADR 0015).
- **Another answer costs what an answer costs,** and is asked with the whole conversation before it.
- **One person maintains it, on a budget of nothing:** no new dependency, and no table changes.

## Options considered

1. **Under which answers another one can be asked for:**
    1. **Any answer.**
        - Pro: an earlier answer can be asked again where it stands.
        - Con: an earlier answer asked again takes everything that follows it off the page, onto another branch, at a press that doesn't say so.
    2. **The conversation's last answer alone** (chosen).
        - Pro: nothing but that answer leaves the page, and it is where "Try again" stood already.
        - Con: an earlier answer can't be asked again from the page.
2. **What the button is called, and where it stands:**
    1. **A new name under every answer,** such as "Another answer", beside "Try again" in the notice.
        - Con: under an answer that was stopped two buttons would do the same thing by two names.
    2. **"Try again", in the notice where the page says how a turn ended, and quiet under the answer where it says nothing** (chosen).
        - Pro: one act, one name, and never two buttons for it.
        - Con: it stands in one of two places, by whether the page has something to say of the turn's end.
3. **How a question left at the end leads to its answers:**
    1. **The page asks for the question's branch itself** after a try of its own that wrote nothing.
        - Con: a page that was reloaded, or another window, knows of no such try, and shows the question without a way back.
    2. **The API shows the earlier answer again by itself** when a try writes nothing.
        - Con: the word of how the try ended, which is said under the conversation's last message, is lost with it.
    3. **The conversation's read says which answers the question has, and the page offers them** (chosen).
        - Pro: the server is the truth, for every page that reads the conversation.
        - Con: one member more in the read, and one statement more where a branch ends with a question.

## Decision

**Under the conversation's last answer, whatever its turn's end, a reader can ask for another answer, "Try again". And where a try leaves its question at the end of the branch with nothing written, the notice that says so leads back to the answers the question already had.**

- **Another try is offered for every turn that is over** (`canRetry` in `apps/web/lib/chat/outcomes.ts`), by its record alone, whatever it left. Not at the end of the model's context window, which another try of the same question meets again, but where that window is one of a model that answered in the place of the one asked. So an answer that was cut after words, at the longest it may be or take, or at what a usage limit left it, is offered another try too, which it wasn't: that such a try costs again, and may meet the same limit, is as true of a good answer's, and is the reader's to weigh.
- **One act, one name, one function** (`retry` in `apps/web/components/chat/chat.tsx`). Where the page says how the turn ended, "Try again" stands in that notice, as before. Where it says nothing, a quiet button stands under the answer (`TryAgain` in `try-again.tsx`), after everything the page says of the answer, the control of its versions among it. The two conditions exclude each other, so there is never a second one, and none stands under any message but the conversation's last.
- **`Chat` draws the quiet button, at the log's end, and `Message` hears nothing of it.** It comes in the frame in which the notice would come, a frame after the answer's last words, with what the answer took, and so not while the answer's words still wait for the code that draws them (`useAnswersWaitForRenderer` in `message.tsx`, which asks for nothing itself); only while the conversation's end is shown; and by the conditions of the notice's button, so not at a usage limit that no model that costs nothing answers at, at the session's end, or while the model can't answer. And never while an answer is being written, nor while the page asks the server how a turn stands. A screen reader isn't told of it when it comes, as it isn't of the lines under an answer.
- **A press does what it did:** the answer leaves the page, the question stands at the end with the line that waits, the keyboard goes on the box, and the end is followed. It asks as the box's row says now, and brings no documents.
- **The new answer says which version it is by its own stream,** whose first chunk and last say the question's answers. So "2 of 2" stands under it once it has ended, with no read of the conversation, and "Previous version" shows the answer it was asked beside.
- **A conversation's read says the answers of the question its branch ends at,** `earlier_answers`, by their ids, oldest first, and none where the branch ends with an answer, whose versions say them. Both routes that answer with a conversation say it. It is one statement, by the conversation and the parent, which one index holds together, and the very read a turn begins with: written once, `answers_to` in `actio.chat.tree`.
- **The page offers the newest of them in the notice of how the try ended,** after "Try again": "Earlier answer", or "Earlier answers" where there are more. The page holds them with the turn that left the question open, in one state, so that the two are set and let go together. A press goes the way a press on the control of versions goes (`showVersion`): one request at a time, the page showing what the API answers, a failure said, and what the reader did meanwhile first. The newest is where the control under it leads on from.
- **"Earlier answer" is offered when a version can be gone to, and not only when a question can be asked:** it asks no model, so a reader at a usage limit can go back to the answer.
- **After that press** the keyboard is on a button of the versions' control under the answer shown, or on the box where that answer is the question's only one. With a control, it stands where the button was. Without one, nothing stands in the button's place: what is above stays where it was, the answer begins under its question, and the end is followed from then on only where the reader is at it then, as after any press that shows another branch (ADR 0091).
- **A try that the API refuses brings the answer back.** A refusal keeps nothing, and the page reads the conversation after a turn that ended in any way but well: the answer stands on the page again, with the refusal said as before. Nothing was built for it.

## Consequences

- **Easier:**
    - another answer to compare is a press away, and so is the one before it;
    - after a try that is stopped, or fails, the answer it was asked beside is a press away, also after a reload and in another window.
- **Harder:**
    - every answer at a conversation's end has one more button under it;
    - a press takes a good answer off the page until the new one has come, and another try is paid for as any answer is;
    - whoever adds a line under an answer has one more thing after it.

### What it leaves

- **an answer that isn't the conversation's last can't be asked again;**
- **another try asks as the box's row says now,** the model, the thinking and the tools, not as the first answer was asked;
- **a try that completed and wrote nothing, "The model gave no answer.", is followed by no read of the conversation,** so "Earlier answer" isn't offered until the next read, as after a reload;
- **the earlier answers are said of the question at the branch's end alone, and as the last read said them:** one written in another window meanwhile isn't counted until the next read;
- **a question sent while a try's question stands at the end takes that question's place.** After a try that wrote nothing the conversation ends with the question, and the page's rule for a question sent after one that got no answer holds (`send` in `chat.tsx`): the new one follows what that question followed, its model is shown neither that question nor its answers, and the question leaves the page, a press away under the new one, with its newest answer. Until this record that could follow only an answer that was stopped or had failed. The next step, which gives the box the edit of a question, decides whether such a question follows the newest earlier answer instead;
- **where the read after a try can't be made,** as while the server is away, whether the try reached it or not, was refused or was stopped, the page says so, and shows the question without its answer, and with neither button, until the conversation is read again, as after a reload. The server has the answer still. A question sent then takes the question's place too.

### How to reverse it

In the page: take out `TryAgain` with its test, and the second button of the notice with `earlier` in `chat.tsx`, whose `open` is then the turn again; and give `canRetry` its second argument back. In the API: take `earlier_answers` out of `ConversationOut` and `_with_messages`; `tree.answers_to` stays, for the turn's start. Then `make openapi`, the recorded reads, and the rules in `conventions/web/` and `conventions/api/`. Nothing stored changes.

## Measured

On 2026-12-28, on the stack of `make e2e`, whose model is the fake one, in Playwright's Chromium, Firefox and WebKit, in a window of 1280 by 800, on the machine of this project's other measurements. The machine wasn't quiet: its load average was 5.6 when the timed run began.

**What a press costs at the end of a long conversation.** A conversation of 300 exchanges, made through the API, each question four short lines of markdown and each answer its echo, with all 600 messages drawn. Three presses on "Try again" under the last answer in each engine, each timed from the click to two frames after Stop was on the page, and then to the new answer's end, when the control of its versions and the button come under it. The longest frame is the longest time between two frames in that span.

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| From the press to two frames after Stop came | 60 to 121 ms | 91 to 120 ms | 81 to 130 ms |
| Its longest frame | 17 to 33 ms | 17 to 33 ms | 17 to 39 ms |
| The longest frame from there to the new answer's end | 17 ms | 25 to 42 ms | 19 to 21 ms |

- **No frame was longer than 42 ms,** at a press or at an answer's end: Chromium reported no task longer than 50 ms, and all 600 messages stayed drawn. Which messages were drawn again wasn't counted.
- **The reader stayed at the end** through the three answers, in the three engines.

**The read's statement.** In that stack's database, of 2,928 messages, the answers of the last question of a conversation of 603 were read by one scan of the index that holds the conversation and the parent together (`ix_messages_conversation_id_parent_id`): 4 rows, in 0.02 to 0.03 ms, asked twice.

**The look.** In the three engines, with nothing unexpected in 198 observations:

- **the quiet button** stood under the answer, 32 px under the answer's words with what the answer took between them, and its words began where the answer's do; under an answer with versions it stood 8 px under their control. The keyboard reached it from the box by Shift+Tab, in WebKit with Option held, as that engine moves to a button, and showed on it by the ring of the page's other controls; a press by the keyboard asked one request, the turn's, with `answer_to`, and no read of the conversation, and left the keyboard on the box;
- **the way back** was offered after a try stopped before its first word, and after a reload of that page, and a press asked one request, for the branch. With one earlier answer the keyboard went on the box, with the reader at the end; with two, on "Previous version";
- **the place:** in a conversation longer than the window, the control under the answer that "Earlier answers" showed stood where the button had been, 550 to 554 px under the top of what scrolls, at every frame in which it was on the page, 26 to 54 of them, and the reader was 13 px from the end after it;
- **a window 390 px wide** held the notice's two buttons side by side under its words, and the page didn't scroll sideways.

**The end-to-end tests** hold the two flows in Chromium (`e2e/versions.spec.ts`); Firefox and WebKit were looked at by hand, as above.

## Revisions

### 2026-12-28: a question sent after a try that wrote nothing follows the earlier answer

"A question sent while a try's question stands at the end takes that question's place", under "What it leaves", no longer holds where the page has read that the question has answers. Since [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md) such a question follows the newest of them: the page asks the server to show that answer first, by the request that "Earlier answer" makes, and sends the question after it. Its model is shown the question and the answer the reader had read. Where the page hasn't read which answers the question has, as after a try that completed with no words, or where the read after a try couldn't be made, the new question takes its place as before. And the third of the three steps is that record: a question on the page is edited in the box.

### 2027-01-02: no other try where the model asked had no room for the conversation either

"Not at the end of the model's context window, which another try of the same question meets again, but where that window is one of a model that answered in the place of the one asked", in the decision, no longer holds of every such window. Where that stand-in filled its own window and the turn's record says that the model asked had no room for the conversation either, by Actio's guess (`room`) or by its own server's word (`context_overflow`), no other try is offered, and the notice advises a new chat alone: the model asked can't answer one. With any other reason, and for a turn recorded before the record said one, another try is offered as before. It goes by the turn's record alone (`canRetry`), as the decision has it. The reasons are in [ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a turn says why its model didn't answer, and the page says so from the stand-in's first piece on".
