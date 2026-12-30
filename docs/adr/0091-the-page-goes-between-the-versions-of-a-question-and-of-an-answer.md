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

### 2026-12-29: a branch that comes onto the page comes in steps

**Why now.** "What follows the message is drawn at once", under "What it leaves", was measured above with answers of a few short lines, and left there for longer ones. The performance run of 2026-12-28 measured those, with answers as a model writes them, of headings, lists, code and tables, three tries each: "Next version" under the second question of a conversation, by which everything after it comes back, in one frame.

| The longest frame of the press | Chromium | WebKit | Firefox | Chromium with the CPU slowed four times |
|---|---|---|---|---|
| 300 exchanges, 598 messages back | 350 to 367 ms | 514 to 526 ms | 565 to 618 ms | 1,500 to 1,550 ms |
| 100 exchanges | 117 to 150 ms | 198 to 208 ms | 206 to 237 ms | not measured |

The page holds itself to no frame longer than 100 ms where a conversation of 100 exchanges is opened, or its end is gone to from anywhere in 300. The same draw came by two more ways, since all three go through `showStored`: an edit that the server refuses ([ADR 0093](0093-an-answered-question-is-edited-in-the-box.md)), and any read after a turn that ended in any way but well. Both took a reader who was at the end along to the new one's end.

**Decision.** What comes onto the page from the first message that is another one than the page's comes in steps, as a stored conversation's messages below a place do ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "a conversation opens where its reader left it"): a first part in the draw that shows it, and the rest below it, 20 messages at a step, each step a transition. What was pressed stays where it was, and after a refused edit the reader is at the edited question.

- **By the steps that are there, and more of them where the branch is longer** (`changedFrom` in `apps/web/components/chat/chat.tsx`). The steps a conversation came with keep their boundaries, and hold whatever messages stand between them now. Where a branch begins among the messages they hold, or right after the last of those, and has more than they hold, more are made after them for the rest, 20 messages each. So a conversation that opened on a short branch has the long one in steps' elements, as when it opens on that, though with other boundaries, and no message on the page gets another parent by it, since every one from the first new one on is new. The first part is what the step of the first new message holds from it on, 20 messages at the most. Where no more than that is new, nothing is held back.
- **What is before the first new message stays as it is:** its elements, and whether they are drawn and shown. But where that message's step is above what is shown, as while a conversation's older messages are still to come in, that step is drawn, if it wasn't, and shown from its beginning, since what was shown is gone. And where that message is itself among what is held back below, nothing new is drawn for it.
- **After messages that came on this page and stay, no step can be made.** A question asked after all that the steps hold, and its answer, are the log's own children, and given a step's element for a parent they would be drawn anew. A branch that begins after them, as at the edit of the second question asked here, follows them as the log's own children too: the first 10 of it at once, and the rest 20 at a step, by how many of them are drawn (`beyond`).
- **Each step's element ends with an element that is never displayed,** as the log does ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "nothing is added after an element that holds much"). A question stands in a step's element where it is sent as the edit of a question there, or asked once a shorter branch is shown than the steps hold. Its answer was then that element's last child, and what the page says of the answer was added after it, as the next question was: an element that holds much stopped being the last in its parent. Since the page goes between versions and a question is edited in the box, both of 2026-12-28, that held for a conversation opened on its long branch, and with the steps made anew it would have held for one opened on a short branch too; the review of this revision found it. What it cost in a step's element wasn't measured. In the log, the same addition after an answer of 1,500 lines of code took Safari's engine one frame of 103 to 124 ms for the line and of 128 to 219 ms for a question (that revision).
- **Filled before it is painted.** Where the first part is less than the window has room for, as where it is two messages, the next step is shown with it, until the window is filled.
- **While anything is held back below, the page is as when a conversation opens at a place:** what is said at the conversation's end isn't said yet, an answer that is read along with waits, the end isn't followed, and the way to the newest message is offered. One thing is new: a reader who followed the end when that began isn't taken along by the steps, nor followed again until they go there.
- **Another message is one of another id,** never another object. A read says each message that arrived on this page otherwise than the page has it ("What it leaves", above), and told by the objects, the read after a failed turn would have taken such a conversation down and brought it back.
- **The place after a read.** Where the page shows a message and the read has another one in its place, that one stands where the page's stood, as what stands in a pressed control's place does. Where some of the page's was in the window, and nothing of the other would be there, it goes to the window's nearest edge: an edit of forty lines that is refused began far above the window, where a question of one line would be out of sight, and the box, which has the forty lines again, takes its height from the window. So what the box is given back, its words and its files, is drawn in the same draw as the messages. Where the page has no message there, as when an answer comes back after "Try again" was refused, or the read has none, as where a question at the end didn't arrive, everything is as before.
- **But a reader who was at the end stays at the end, where that has the message in the window too:** where nothing is held back below, and the message and all that follows it are no higher than the window as it is then. So the last question comes back with its short answer in view, and a question that got no answer with the notice of how its turn ended, and "Try again" in it, which could be below the window where the question stood. This is for a read's message alone. What a press holds stays where it was, to the pixel.
- **What was pressed out of the window is no reason to draw everything.** A button can be pressed by the keyboard from any number of screens away. Its place is kept as far as what is shown allows, and no more is shown for it than fills a window from it on.
- **The end, asked for meanwhile,** by the button or by a question that is sent, is shown in the task of the press, as if the conversation had been opened there: its last step, with as many before it as fill the window, and the rest comes in above while the reader is still. An edit that is sent, and a question that follows an earlier answer, take what is after theirs off the page, and what was held back of that is never drawn.
- **One state for the steps, what is drawn of them and what is shown** (`Run`), where there were three beside steps that never changed. Its steps after the new message's are drawn no longer, and what is shown ends with that step again: the one exception, beside the way to the end, to "a step is only ever added, `to` only goes down". React runs an effect it still owes before the next thing it draws. So a step that was decided for the branch before may be asked for after the new one is there. Taken then, it would bring back what was shown of the one before: a short branch, whole already, would be told as held back, without what stands at its end. A step drawn in a transition is therefore taken only from the very state it was decided in.

**What it leaves:**

- **a branch that begins after messages which came on this page and stay is drawn at once when its end is asked for while it comes in,** all that is held back of it, in the task of the press: only the steps can be passed over and brought in above. That takes a conversation that began on this page, or went on here past what it was opened with; another version of a question or of an answer, after a message that came here and stays, with a long branch after it; and the end asked for before all of that is there. Once the conversation is opened again, its steps hold all of it;
- **what is held back below a version can wait for the steps above it.** The steps are drawn below and above in turn, counted from the step the conversation opened at. Where that is its first, as for one opened on a short branch, and the end of a long one was asked for while it came in, a version pressed before the steps that were passed over are drawn has all of those drawn first, out of sight, and what follows it, with what is said at its end, only after them. Nothing is lost;
- **what was pressed isn't held in its place where a read made first took it off the page.** The message that takes its message's place stands there then. But a version that the press then leads to beyond that one is shown with nothing held in its place, and a reader who followed the end is taken to it, where nothing is held back;
- **a long branch that is taken off the page is still one draw,** as by an edit of an early question or a press that leads from it to a short one;
- **a screen reader is told of less of a branch than before.** The log says what is added to it only while nothing is held back, so of a long branch neither the first part nor the steps are said, where all of it was. Neither was heard with a real screen reader;
- **what ends the conversation comes later than it did:** "Try again", and the notice of how the last turn ended, are there once the last step is;
- **what no test holds,** and a review reads for: how long the frames are, which the performance run measures; that where what was pressed goes with the message it stood under, at a read made first, the message in that one's place stands there; that the page puts a read's message in the other's place while something is held back below, where what is above it is the same either way and only the hook's own tests hold the place and its limit at the window's edges; that the end which a question is sent at is taken by the step of the last message that stays, where the question begins a step of its own: taken by that one, as before, the step of the answer it follows would be out of sight until the window is filled again, which is the same task unless the question fills it alone; and that nothing but `showStored` puts a conversation the server answered on the page, since only what comes through it comes in steps.

**To reverse it:** in `chat.tsx`, `showStored` without `changedFrom`, with which `stepsFor` and `beyond` go, and `resync` without what is `replaced`; in `follow.ts`, `orEnd` with `followed`, and `seen`, the loop in `changedAround` that shows what is held back below, and the fill of the window for it; `forkOf` in `messages.ts`; and the tests of "a long branch that comes onto the page". `Run` can stay, and so can the last element of a step's element.

**Measured.** On 2026-12-29, on a stack of the end-to-end kind, whose model is the fake one, in Playwright's Chromium, Firefox and WebKit, in a window of 1,440 by 900. The build before (`32a2367`) and the tree took turns: the tree, the build before, the tree again, three tries a leg each time, so three of the build before and six of the tree. The conversation is the performance run's: 300 exchanges with answers as a model writes them, and a fork at its second question, whose other branch is one exchange, or as long. A press is the pointer brought to the control, a rest, then the button down and up, and every figure is the page's own, frame by frame from the press on. The machine wasn't quiet: its load average was between 2 and 7.

From here on the press is held to no frame longer than 100 ms for a branch of 300 exchanges, in the three engines: the number the page holds for the way to the newest message. `docs/performance.md` takes it with the next step.

| The longest frame, in ms | Chromium | Firefox | WebKit | Chromium, its CPU slowed four times |
|---|---|---|---|---|
| "Next version", 598 messages back, in a conversation opened on that branch: the build before | 367 to 383 | 589 to 593 | 516 to 757 | 1,500 to 1,600 |
| the tree | 17 | 42 to 58 | 25 to 57 | 33 to 50 |
| The same, opened on the short branch: the build before | 383 | 601 to 618 | 554 to 572 | not measured |
| the tree | 17 | 42 to 51 | 24 to 54 | not measured |
| Under 100 exchanges, 198 messages back: the build before | 133 | 217 to 226 | 192 to 205 | not measured |
| the tree | 17 | 41 to 50 | 22 to 32 | not measured |
| The second question's edit refused, from the read on: the build before | 350 to 383 | 502 to 535 | 501 to 525 | 1,467 to 1,517 |
| the tree | 17 to 33 | 42 to 50 | 24 to 43 | 33 to 50 |
| Two branches of 598 messages each, one for the other, either way: the build before | 367 to 400 | 602 to 1,519 | 522 to 569 | not measured |
| the tree | 17 | 50 to 93 | 56 to 72 | not measured |
| "Go to the newest message" 150 ms after the version's first frame, opened on the long branch: the tree, three tries | 17 to 33 | 48 to 53 | 35 to 38 | 83 |
| The same, opened on the short branch: the tree, three tries | 17 to 33 | 49 to 51 | 72 to 81 | 83 |

- **The version is on the page sooner, and all of it later.** In a conversation opened on the long branch it was first painted 84 to 114 ms after the press in Chromium, 104 to 144 in Firefox and 86 to 123 in WebKit, where the build before painted all of it after 451 to 479, 687 to 755 and 724 to 994 ms. All 598 messages were there after 0.68 to 0.86 s, 0.94 to 1.01 s and 1.42 to 1.54 s, and with Chromium's CPU slowed four times after 4.2 to 4.5 s, the first of them after 87 to 158 ms, where the build before took one frame of 1.5 to 1.6 s.
- **What was pressed stood where it was at every frame:** 0 px off in each of the 68 to 149 frames a try from the press on, 287 to 310 with the CPU slowed, in all 96 tries of a press that brings a branch. And what was shown was one run of the conversation with nothing missing, at the end of each of the 120 tries.
- **After the refused edit the question stood where the new one had stood:** 0 px off in 93 to 140 frames a try from the read on, 283 to 309 slowed. The reader was 422,716 px above the conversation's end, with the way to the newest message offered, the edit's words in the box; on the build before they were at the end. The question's request was answered by the probe, in the API's place, with a refusal after 400 ms.
- **The end asked for was shown within 31 ms of its press,** in 24 tries, and what had been passed over came in above it.
- **Why the steps are made anew.** On this step's first build, where a branch after the steps followed them as the log's own children, "Go to the newest message" pressed in a conversation opened on its short branch drew the rest at once: one frame of 250 and 267 ms in Chromium, 415 and 437 in WebKit and 468 and 575 in Firefox, two tries each, in the second or so in which the branch came in.
- **A long branch that leaves the page is as it was:** one frame of 17 to 33 ms in Chromium, 58 to 69 in Firefox and 49 to 60 in WebKit on the tree, and 17 to 33, 58 to 67 and 51 to 59 on the build before; with the CPU slowed, 67 to 100 on both.
- **The tests, made to fail.** The first review replaced the guard of the step taken in a transition by the plainest wrong form, the step as it was decided, and every test passed: where another step followed, that one wrote over the late one. Three tests in which nothing is left to decide after the change fail with it now. Then 23 mistakes were planted in a scratch copy, one at a time, in what comes in steps, how a change is told, the steps made anew, the end asked for, the place after a read and the last element of a step. 21 failed a test. A conversation that is gone while a branch after messages of this page comes in left that branch held back for one step more, and failed nothing: it has a test now. The way to the end taken by the step the next message would stand in failed nothing either, and the rule says why no test tells the two apart. The test of a step's last element was written before that element was there, and failed.
- **Not measured:** the frame of the limit that is left, a branch after messages that came on this page whose end is asked for meanwhile; anything in a step's element in Safari's engine with an answer that holds much; a conversation whose answers show documents or tools.

### 2026-12-29: an answer with nothing to read cuts the way to the versions before it

"From such a version the way to the others is another answer", under "What it leaves", no longer holds as it stands, and that item spoke of blank space alone. Found when the page of known limitations was written from this record and reviewed, and then seen on the tree of that day, on a stack of the end-to-end kind, in Playwright's Chromium.

- **An answer whose model called a tool and wrote no word is such an answer too.** A turn that ends with parts stores its answer, and a tool's call is a part (`_end` in `actio.chat.turns`), while the page draws an answer for its text and its reasoning alone (`isBlank` in `lib/chat/messages.ts`). Seen: a question answered in words, then "Try again" asked with the chat's tools of a model that calls one and writes nothing after it. The conversation's read ends with that answer, names both versions under it, and says no earlier answers of the question, which it says only where the branch ends with a question ([ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md)). The page shows the question, "The model gave no answer." and "Try again": no control and no "Earlier answer", after a reload too. By the code a try that is stopped, or fails, after a call and before a word is stored the same way; neither was run.
- **Another answer leads forward alone.** "Try again" there wrote a third version, under which the control says "3 of 3". "Previous version" shows the empty one, where no control stands: so the first answer can't be shown on the page again. The server keeps it, and shows it to whoever asks for its branch.
- **A question sent there takes its question's place.** Its request names nothing to follow, and its model is shown neither that question nor its answers: the page takes an answer without text or reasoning for none, as it does where a first answer ends so. The way of [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md), a question that follows the newest of the earlier answers, goes by what the read says of a question at the branch's end, which this is not.

Nothing is changed for it in this revision. `docs/known-limitations.md` says it, under "Versions, another answer and an edited question".

### 2026-12-29: an answer with nothing to read says which of its versions it is

The revision before this one no longer holds, and neither does "an answer that holds nothing but blank space has no control under it", under "What it leaves".

**Why now.** The revision before this one found the hole when the page of known limitations was written for `v0.6.0`, and wrote it down. That an answer the reader had is a press away is what this record is for, and there it couldn't be shown on the page again, after as little as one press, "Try again" with the chat's tools on. This revision closes it in the release that page is for.

**Decision.** In three parts, the third with one exception:

- **The control stands where the answer would, alone.** An answer that is over and has nothing to read, nothing but blank space or a tool's call and no word, still draws no article, no line of its calls, no passages and nothing of what it took. Where it has more than one version, it draws the control of its versions, at the left, and the notice of how its turn ended stands under that, with "Try again" in it, as under any last answer. With one version it draws nothing, as before. The control comes by the wait it comes by under any answer, in the frame that notice comes in, and is there from the first draw of a stored one (`Took` in `message.tsx`). Nothing of the answer stands above it, so it isn't brought up close as under an answer's lines, but keeps the log's gap on both sides (`alone` in `versions.tsx`). A press on it is a press on any control, and the way to the version before it, and from one after it, goes through it.
- **The page alone changes.** The conversation's read, and an answer's stream, name the versions of such an answer already. The API, its description and the recorded streams are as they were.
- **To a question that is sent, such an answer is as no answer.** Where it has other versions, the question follows the newest of them, by the way of [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md): the server is asked to show that one, and the question is sent after it in the task that shows its branch. Where it is its question's one answer, the new question takes that question's place, as after a turn that left no answer at all. Both go by one word for "nothing to read" (`isBlank`), by which the page draws no article too: a question sent after an answer of blank space alone followed that answer until now. One function says which answers those are, for Send and for the rows of the box, which name an earlier question's documents only where its place is taken (`otherAnswers` in `lib/chat/sending.ts`).
- **But not while the page last heard of that answer's turn as running.** An answer's stream names it among its question's answers from its first piece on, before anything of it is stored. So of a try whose reading broke off, or that was just stopped, the page holds an answer with nothing to read that names the others, while the server may still be writing it. No control stands under it, as under any answer in that state, and a question sent then takes its question's place, as before this revision: the API refuses it while the turn runs, and the read that follows a refusal says that an answer is being written. Asked to show another answer first, the server would have shown it, and its read would no longer have said so: the page would have stopped reading along, and the branch would have changed behind it once that answer was stored. The review of this revision found it.

**What was weighed for the way to the others:**

- **"Earlier answer" in the notice,** as after a try that left no answer at all ([ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md)). It leads to the newest of the others alone, so the first of three would stay out of reach, and an answer that isn't the conversation's last has no notice.
- **The line of its calls, and what it took, with the control under them,** as under any other answer. That an answer with nothing to read shows none of its calls is a limit of its own, which `docs/known-limitations.md` says, and it doesn't keep anybody from an answer.
- **The control alone** (chosen). It leads to each of the others, and stands where the reader who came by it looks for it. What it costs: "2 of 3" stands there with no answer above it, and what it is said of is in its name, "Versions of this answer", and in the notice.

**And for a question sent there:**

- **It follows the answer that is shown.** The API would take it, but only an answer's words go back to a model: its model would be shown the earlier question and nothing of the answer the reader had read.
- **It takes its question's place, as it did.** Its model is shown neither that question nor its answers.
- **It follows the newest of the others** (chosen), for the reason ADR 0093 has: the model is shown what the reader had read. It costs one request more before the turn, and a question isn't sent where that fails.

**What it leaves:**

- **the newest of the other answers may have nothing to read itself,** as after two tries that ended so. The question follows it all the same, and its model is shown the earlier question and none of its answers: the page knows the others by their ids alone;
- **such an answer then stands between two questions as the control alone,** with no word of how its turn ended, which is said of the conversation's last message;
- **a try that completed and kept nothing is still followed by no read of the conversation** (ADR 0092, "What it leaves"). Its stream names the question's answers without one of its own, so no control stands there, and a question sent there takes its question's place, until the conversation is read again;
- **an answer of a thought alone is no such answer:** its thought is there to read, the control stands under it as before, and a question sent there follows it, though a thought doesn't go back to a model either.

**Two sentences of other records hold for less than they say.** [ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md), in its revision "a question sent after a try that wrote nothing follows the earlier answer", and [ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md), under "What it leaves", give a try that completed with no words as a case in which the page hasn't read which answers the question has. Since this revision that is so only where the server kept nothing of the try. Where it kept an answer with nothing to read, that answer's own stream names the others: a question sent follows the newest of them, and the question's files are no rows of the box.

**Seen.** On 2026-12-29, on a stack of the end-to-end kind, in Playwright's Chromium, Firefox and WebKit, in a window of 1,280 by 800, the same in the three, to the pixel. A question was answered in words, and "Try again", with "Use tools" on, by a model that calls a tool and writes nothing after it:

- **as that answer arrived, and after a reload,** the control said "2 of 2", 24 px under the question's line and 24 px above "The model gave no answer.", with "Try again" in that notice, and no line of the call;
- **"Previous version" showed the first answer,** the keyboard on "Next version", and that one the empty answer again, the keyboard on "Previous version". At the conversation's top the control went down by 56 px, the answer and the line of what it took, and back, since nothing is above the first message to scroll;
- **from a third answer, in words, "Previous version" twice** led through "2 of 3", the control alone with the notice under it, to "1 of 3";
- **a question sent while the empty answer was shown** had the page ask the server for the first answer's branch, and then named that answer as the one it follows: both exchanges were on the page, after a reload too.

**To reverse it:** in `message.tsx`, `Answer` draws nothing again for an answer that is over and `isBlank`, and `nothing` goes from `Took`, with `alone` in `versions.tsx`; in `sending.ts`, `otherAnswers` goes, with the server's own word, `open.earlier`, in its place in `chat.tsx`. `placeOf` can stay as it is: without `otherAnswers`, a question sent after such an answer takes its question's place. Then the tests of both, the rules in `conventions/web/`, and the item on the page of known limitations.

### 2026-12-30: no version can be gone to while the page owes a read of the conversation

"The read made first", under "Measured", was measured with the stack's proxy stopped while an answer arrived: the page said that the server couldn't be reached, and once the proxy was back a press under an earlier answer read the conversation and then asked for the branch. That is no longer what happens there. A read that found no server is one the page still owes, and makes again by itself until a server answers ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of 2026-12-30): until then no version can be gone to, both buttons disabled, as while the first read is under way, and once it is answered the page has the server's word before any press.

A press still makes the read first where the read that asks how a turn stands was refused, or was dropped for what the reader did meanwhile: nothing makes that one again.

**Why now.** While the page asked once and never again, a press was the first thing that could ask. With the page trying by itself, a press beside a try would have two reads of the conversation under way, each showing what it read.
