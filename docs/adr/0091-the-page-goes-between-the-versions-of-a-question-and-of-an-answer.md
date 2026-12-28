# 0091. The page goes between the versions of a question and of an answer

- **Status:** accepted
- **Date:** 2026-12-28

## Context

A conversation is a tree ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)): the messages that follow the same message are versions of each other, and the conversation shows one branch. The API says the ids of each message's versions with it, oldest first, so that an interface can offer "2 of 3", and `PUT /api/conversations/{id}/branch` shows the branch that passes through any message, and answers with the conversation as a read of it does. Until this record the page read neither.

And it made versions that it had no way to show, in two ways:

- **a question sent in the place of one that got no answer** (`send` in `apps/web/components/chat/chat.tsx`): both follow the same message, and the server keeps the old one;
- **"Try again" under an answer that was stopped, or whose turn failed, with words kept** (`canRetry` in `apps/web/lib/chat/outcomes.ts`): the new answer stands beside the old one, which was gone from the page.

This record is the first of three steps. The two after it ask for another answer on purpose, and edit a question that was answered. Both make versions, and stand on a way between them.

What the choice had to fit:

- **The server is the truth** about a conversation ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)): which branch is shown is its to keep, and the page shows what it says.
- **An `article` is the message's words and nothing else** ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)): many tests compare an article's whole text.
- **`Message` is memoized,** so nothing that is new at every render may be passed to it, and nothing is added after an element that holds much (ADR 0015, revisions "a long conversation opens newest first" and "nothing is added after an element that holds much").
- **The API takes the request while an answer is being written,** and shows that answer's branch again once it is stored: adding a message shows its branch (ADR 0012), and a question answered again is made the end of the branch that is shown.
- **One person maintains it, on a budget of nothing:** no new dependency, and nothing in the API changes.

## Options considered

1. **Where the control stands:**
    1. **In the message's `article`.**
        - Pro: it is found with the message, whatever stands after it.
        - Con: the article is no longer the message's words, for a reader's screen reader and for every test that compares its text.
    2. **Under the message, after everything the page says of it** (chosen).
        - Pro: where the files under a question and the lines under an answer stand already, by the same rules.
        - Con: under a long answer it is far from the answer's beginning.
2. **What stays in place after a press:**
    1. **Nothing by the page's doing:** the browser keeps what it can.
        - Con: another version is another height, all of it above the control. What was pressed moves from under the pointer, and a second press lands on something else.
    2. **The message's top edge.**
        - Pro: a version is read from its beginning.
        - Con: the control moves by the difference in height, and going through three versions means looking for it three times.
    3. **What was pressed** (chosen).
        - Pro: the same place is pressed again, or the way back, with nothing to look for.
        - Con: the beginning of a longer version may be above the window.
3. **How a question that was just sent learns its versions:**
    1. **A read of the conversation after its turn.**
        - Pro: the server's word alone.
        - Con: one more request after every such question, and nothing under the question until it is answered: the page reads the conversation again only when a turn ends otherwise than well.
    2. **The turn's stream says them,** as it says an answer's.
        - Con: the API changes, and its recorded streams with it.
    3. **The page works them out:** those of the question whose place it takes, and itself (chosen).
        - Pro: they are there from the question's first draw, and are what the page's own request makes of the question, as the documents that stand under it are ([ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md)).
        - Con: they are the page's until the next read: under "What it leaves".
4. **A press while an answer is written:**
    1. **Let through,** since the API takes it.
        - Con: the page would show the version, and the answer's branch again a moment after the answer is stored: it would change under its reader twice, the second time by nobody's doing.
    2. **Held:** the buttons are disabled until the answer has ended (chosen).
        - Con: whoever wants to look at an earlier version waits, or presses Stop.

## Decision

**A question or an answer that has more than one version says under it which one is shown, "2 of 3", with a button to the version before and one to the version after. A press asks the API to show that version's branch, and the page shows what the API answers, what was pressed in the same place in the window and the keyboard on it. No version can be gone to while an answer is being written.**

- **One call,** `showBranch` in `apps/web/lib/api/client.ts`: `PUT /api/conversations/{id}/branch` with the version's id. The API follows the newest version where that branch forks again further down.
- **What the page reads of a message:** `versions` too, a member that may be missing (`ChatMetadata`), through `versionsOf` in `apps/web/lib/chat/messages.ts` and nowhere else. The message alone where the page knows none, or where the list doesn't hold the message itself, as an answer's stream says it of a turn that kept nothing.
- **The control** (`Versions` in `apps/web/components/chat/versions.tsx`) is a group named "Versions of this question" or "Versions of this answer", which a screen reader isn't told of when it comes (`aria-live="off"`). A message with one version draws nothing for it. Under a question it stands after the files it brought, at the right; under an answer after what its tools did, the passages and what it took, at the left. It comes under an answer that arrived with what the answer took, by the same wait and in the same draw (`Took` in `message.tsx`), so never while the answer arrives, nor while its words wait for the renderer; and never under one that draws nothing.
- **It hears from the conversation through a context** (`ShowsVersion`), which holds what a press does, or nothing while none can be made, and which the control's buttons alone read, as the models' titles are read by `Took` alone. So when an answer begins or ends the controls are drawn again, and no message's words are.
- **A press shows a version once the server does.** Nothing on the page changes before the API has answered, but for what a read made first says (below), and a press meanwhile asks nothing. The answer comes onto the page through the function that a read's conversation comes through (`showStored` in `chat.tsx`): the messages, the turn that left the last question open, and the join of an answer that is being written on that branch. One function, so that the two can't drift.
- **What the reader did meanwhile wins:** after a question that was sent, or another try, a late answer changes nothing, and neither does a late refusal. The box, its files and a notice on the page stay as they are, but for what that read gives back.
- **Where it fails,** the page says so as it says any problem of a conversation, and nothing else changes. At a 404, the message or the conversation is gone: the page reads the conversation again and shows that, with the problem. The keyboard stays on the button that was pressed while it is there and can be pressed, and goes on the box otherwise.
- **While an answer is being written both buttons are disabled,** whether the page reads it, reads along with it, or knows of it from the server alone. And so they are while the page asks the server how a turn stands whose reading ended in any way but well (`unsure`): right after a Stop the answer is still being written until the server has recorded the stop.
- **What was pressed stays where it was in the window,** as far as the conversation's length allows it, before the browser paints: `useFollow` says where it is just before the change (`holding`) and puts what stands in its place there just after (`changedAround`). Everything above the message is the same messages. Where the message got so short that the top of what is shown is reached, the older messages still held back above are shown, a step at a time, until it is in its place.
- **Whether the end is followed from then on goes by where the reader is then:** followed where they are at the end, as the hook counts that, and not otherwise. So a branch that is longer below pulls nobody to its end. The browser's word that the size changed, which comes a moment later, moves nobody by itself. And the place the reader is at is noted again, since the message it was in may be gone.
- **The keyboard** goes on the button of the same name under the version now shown, on the other where that one can't be pressed, and on the box where neither can; without a scroll of the browser's for it. Only where the press left it: a reader who began to write in the box meanwhile goes on writing.
- **A question that takes another's place is given its versions by the page,** beside its documents: those of the question whose place it takes, as the page has them, and itself. So it says "2 of 2" from its first draw. A first question, and one that follows an answer, are given none.
- **A read keeps the page's own object for a message that it says as the page has it,** the same id and the same in everything else, compared as JSON (`keepUnchanged` in `messages.ts`): it isn't drawn again. Going between two versions of the last answer draws that answer alone.
- **A question whose answer was read to its end is the server's.** The page holds on to the question last sent until it knows that the server has it, to put its words back into the box if the server hasn't. It learned that from a read of the conversation alone, by finding the question in it: a branch that the question isn't on would have had it back in the box.
- **Where the page is still to hear how a turn stands, a press asks first.** A turn whose reading ended in any way but well is asked about by a read of the conversation, and that read can fail, as while the network is away, or be dropped for what the reader did meanwhile. Then the page doesn't know whether the answer is still being written, nor, where the question's request got no answer at all, whether the server has the question, and it stays so (`unsettled`) until a read is shown. A press then reads the conversation before it asks for the other branch, while the server still shows the branch that the question was sent on, and shows what it read, with what was pressed in its place in the window, as when a version is shown: a question the server has stays the server's, and one it hasn't comes back into the box, where that holds nothing, with its files. Where the turn turns out to be over, what it cost and where its conversation stands in the list are read too. Where that read says that the answer is still being written, or can't be made either, no version is gone to. Read after the other branch was shown, a question that the server has, on the branch left, would have looked like one that never arrived, and would have come back into the box to be sent, and answered, a second time.

## Consequences

- **Easier:**
    - an answer that was stopped, and a question that was worded otherwise, are a press away, also after a reload and in another window, since the server keeps which branch is shown;
    - the two steps that come next make versions, and have nothing to add for showing them;
    - a read of a conversation no longer draws again a message that it says as the page holds it.
- **Harder:**
    - what the page holds about the end of the conversation, the turn left open and the join, can change by a press, and not only by a turn;
    - every new thing the page says under a message has to come before the control, which is last.

### What it leaves

- **a screen reader is told of every message of a branch that comes onto the page,** the version that was asked for and all that follows it, since the log says what is added to it. This was heard with no real screen reader;
- **a version added in another window isn't counted until the next read or press,** under a question that was just sent as under any other. A press there goes by the version's id, which the server checks. And a question whose request the server never took is counted under the one sent in its place until then;
- **the controls can't be used while an answer is written;**
- **going between versions asks the API each time,** and nothing of another version is kept on the page;
- **what follows the message is drawn at once,** however long it is: only what a conversation came onto the page with is drawn in steps. A branch of 600 short messages took one frame of 67 to 177 ms ("Measured"); longer answers weren't measured;
- **a message that arrived on this page is drawn again at the first read after it.** An answer read from its stream holds more than its stored form says, and a question made on the page less, so neither is the same as JSON as what the read says of it. From the second read on they are kept;
- **a question that stands at the end of its branch shows nothing of the answers it had.** "Try again" makes the question the end of the branch, and where the new turn writes nothing it stays so: the answers the question had are the server's still, and the page has no control that leads to them until another try writes one. But where the question has versions itself: going to another of them and back shows its newest answer, since the server follows the newest version down a branch;
- **an answer that holds nothing but blank space has no control under it,** since an answer that draws nothing has nothing under it either. From such a version the way to the others is another answer, or, where the question has versions and the blank answer isn't its newest, to another version of the question and back;
- **how a turn ended stands under the control,** so for a reader at the end who goes to a version that was stopped, that notice may come in below the window.

### How to reverse it

Take out `apps/web/components/chat/versions.tsx` with its test and `e2e/versions.spec.ts`; `Versions` in `message.tsx`, where `Took` takes the answer's parts again; in `chat.tsx` `showVersion`, `unsure`, `unsettled` and the context around the messages; `holding`, `changedAround` and `placed` in `follow.ts`, with their tests; `showBranch` in `client.ts`; `versionsOf` and `versions` in `messages.ts`, and the versions that `send` gives a question. `showStored` and `keepUnchanged` can stay: a read draws less with them. Then the rule in `conventions/web/conversation.md` with its opening words, and what `documents.md`, `answers.md`, the README and the architecture page say of it. The API doesn't change: it had the route and the ids since Phase 1.

## Measured

On 2026-12-28, on the stack of `make e2e`, whose model is the fake one, in Playwright's Chromium, Firefox and WebKit, in a window of 1280 by 800, on the machine of this project's other measurements. The machine wasn't quiet: its load average was 4.9 when the timed run began.

**What a press costs in a long conversation.** A conversation of 300 exchanges, made through the API, each question four short lines of markdown and each answer its echo, with all 600 messages drawn. A press was timed from the click to two frames after the API's answer, and its longest frame is the longest time between two frames in that span. Six presses under the last answer in each engine, and two each way under the second question.

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| A press under the last answer, of three versions | 110 to 163 ms | 108 to 153 ms | 130 to 182 ms |
| Its longest frame | 17 ms | 17 to 40 ms | 18 to 25 ms |
| A press under the second question, to a branch of 4 messages | 100 to 140 ms | 121 to 122 ms | 93 to 127 ms |
| Its longest frame | 17 to 33 ms | 43 ms | 20 to 21 ms |
| A press there, to the branch of 600 messages, 598 of them drawn at once | 191 to 222 ms | 265 to 266 ms | 260 to 341 ms |
| Its longest frame | 67 to 83 ms | 158 to 159 ms | 162 to 177 ms |

- **Under the last answer, the other 599 messages were not drawn again:** no frame was longer than 40 ms, and Chromium reported no task longer than 50 ms. The same press without `keepUnchanged` wasn't measured.
- **A long branch that comes onto the page is drawn at once,** in one frame of 67 to 177 ms for these 598 short messages. Chromium reported one long task for it, of 95 and of 102 ms. Longer answers, and answers with code, weren't measured.

**The place.** In the three engines, the group that was pressed had its top edge where it was after the press, to the pixel: under a question that took another's place, under an answer asked for again, to a longer version and to a shorter one, and at a fork at a conversation's first question, between a branch of one exchange and one of fifteen, where the reader stayed 3,911 to 3,915 px above the longer branch's end. The presses that moved it were at the very top of a conversation, to a version three lines shorter: the group went up by those 72 px, since nothing is above the first message to scroll to.

**The read made first.** With the stack's proxy stopped while an answer arrived, the page said that the server couldn't be reached, and the API wrote the answer to its end. With the proxy back, a press under an earlier answer read the conversation and then asked for the branch, in that order, in the three engines, and nothing came back into the box. On a build that didn't hold the place through that read, Chromium showed the pressed group 504 px from its place for one frame of 36; Firefox and WebKit showed it in none of their frames in that run. With the place held, no engine showed it anywhere else, in 37 to 72 frames.

**The end-to-end tests** hold the place at every frame in Chromium (`e2e/versions.spec.ts`); Firefox and WebKit were looked at by hand, as above.

## Revisions

### 2026-12-28: a question at the end of its branch leads to the answers it had

"A question that stands at the end of its branch shows nothing of the answers it had", under "What it leaves", no longer holds. Since [ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md) another answer is asked for under a good answer too, and a try that wrote nothing would have taken that answer off the page with no way back to it. So a conversation's read says the answers of the question its branch ends at, and the notice of how the try ended has a button that shows the newest of them, "Earlier answer", by the function a press on the control goes by, which didn't change for it. "Try again" is offered under any last answer now, but at the end of its model's context window, and no longer only under one that was stopped or whose turn failed.
