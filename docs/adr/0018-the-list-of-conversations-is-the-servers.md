# 0018. The list of conversations is the server's: read again, never rearranged

- **Status:** accepted
- **Date:** 2026-11-14

## Context

The chat page shows one conversation, and reaches an earlier one only by its address ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)). This step puts the list of a person's conversations beside the chat: open one, rename it, delete it.

- **The API already has all of it** ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)): the list, most recently active first, a page at a time by where the last page ended; a rename; a delete with no way back. A new conversation is named after its first question ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)).
- **The list changes without anyone touching it.** A first question adds a conversation. Going on with an old one moves it to the top. Another window does the same.
- **The page has a rule for a conversation already:** the server is the truth, and the page reads it again instead of working out what happened ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)).
- **An answer lasts as long as someone reads it.** Closing the page stops it ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)). With a list, leaving a conversation half-way through an answer becomes an everyday thing.
- **The components are written here** ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)). No menu, dialog or drawer comes ready-made.
- **A layout for phones is planned for a later phase.** Until then a list beside the chat must not make a narrow window useless.

## Options considered

**How the list stays in step with what the page does:**

1. **The page rearranges it:** puts a conversation on top when a question is sent, and shows a rename or a delete as done at once.
    - Pro: the list reacts before the server has answered.
    - Con: the page repeats the server's rule for the order, and has to take its guess back when a request fails.
    - Con: the list is held in pages. One row moved to the top moves the end of every page.
2. **The page reads the list again** whenever something happened that changes it.
    - Pro: one rule, the server's, and nothing to take back.
    - Con: one more request for each change, and the change shows a moment later.

**How a long list is read:**

1. **All of it at once.** It grows for as long as the installation is used.
2. **More when the reader reaches the end.** The page has to notice the end coming into view, which someone using a keyboard never causes by scrolling.
3. **A page at a time, by a button** at the end.

**Where renaming and deleting happen:**

1. **A menu on each row, and a dialog that asks before deleting.**
    - Pro: what most chat applications do.
    - Con: a menu and a dialog are the two parts hardest to get right for a keyboard and a screen reader, and both would have to be written here.
2. **In place.** The row turns into a box to type in, or into the question with its two answers.

**What becomes of an answer that is being written, when its reader opens another conversation:**

1. **It goes on, unseen.**
    - Con: nothing on the page could stop it any more.
    - Con: a local model writes one answer at a time. The next question would wait behind an answer nobody is reading.
2. **It stops,** as when the page is closed. What was written is kept.
3. **It goes on at the server, and can be joined again.** That is what the plan calls detached turns, a later step: it changes how a turn runs, not how a list looks.

**What a narrow window does with the list:**

1. **Shows it beside the chat anyway.** At a phone's width that leaves the chat about a hundred pixels.
2. **Shows none,** until there is a layout for phones.
3. **Lays it over the chat while it is wanted.**

## Decision

**The list on the page is what the server said last. The page reads it again after every turn, and changes what it holds only once the server has done what was asked. Renaming and deleting happen in place. Leaving a conversation stops its answer, for now.**

**Reading the list** (`lib/chat/list.ts`):

- **A page at a time:** 30 conversations, and a button for older ones.
- **Pages follow from each other.** Each is held under where the page before it ended. When the first page changes, the ones after it are read from its new end, so no conversation is skipped or shown twice.
- **Read again at three moments:**
    - when the server has taken a question, which the first piece of its answer says;
    - when a turn has ended, however it ended;
    - when the window is returned to. That brings in what another window did.
- **Held under the account's id,** so a list never outlasts its owner's session.
- **A failure is shown,** with a button to try again. The chat doesn't depend on the list: one that can't be read leaves everything else working.

**Changing it** (`components/sidebar/`):

- **A rename** is typed in place: Enter saves, Escape or leaving the box doesn't. The new title shows once the server has answered with it. If it couldn't be saved, the box keeps what was typed.
- **A delete asks first,** in place, and the keyboard lands on Cancel. There is no way back ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)), so the question says so.
    - The row goes when the server has deleted the conversation. One that was already gone counts as deleted.
    - Deleting the conversation on the page starts a new one in its place. Its address leaves the browser's history: Back doesn't return to it.
- **Neither is shown before it is true.** Both take a few milliseconds here. Over a slow connection the row waits, visibly, and never shows something that then has to be taken back.

**Leaving a conversation stops the answer that is being written in it.** It ends like one stopped with the button: what had arrived is kept, and the question can be asked again.

- Chosen over letting it go on unseen, for the two reasons above.
- It is the least good part of this step, and temporary. With detached turns an answer goes on at the server, and the page joins it again.

**Where the list is:**

- **In a wide window, beside the chat.** A button puts it away and brings it back, and the browser remembers which.
- **In a narrow one** (under 48 rem), **over the chat** while it is wanted. It goes away when a conversation is chosen, with Escape, or with a click beside it.
- **Nowhere without a session,** like its button and New chat: there is nothing to list, and nobody to list it for.

**Every action is a link or a button,** and the keyboard is left somewhere sensible after each: on the box when renaming starts, back on the button afterwards, on the neighbouring row when a row was deleted. A click on a row with a modifier key is left to the browser, which opens the conversation in a new tab.

**Colours.** The components older than the colour names of [ADR 0016](0016-answers-shown-as-markdown.md) now use them too. No component names a colour with its dark twin any more.

## Measured

On a MacBook Pro (M1 Pro, 16 GB), in a headless Chromium against the stack of `make e2e`, 2026-11-14:

| | |
|---|---|
| Scripts a first visit downloads | 233 kB, 4 kB more than before the list |
| The first page of 200 conversations | 6.2 kB; 6 ms at the median of 20 requests |
| From a reload until the list shows | 72 ms |
| Each further page, from the click | about 60 ms |
| One turn, with all seven pages read | seven requests: every page's end had moved by one row |

- **Leaving a conversation frees the model.** Tried once with the real model (`qwen3.5:4b-q4_K_M`, through `make up`): an essay of 600 words was left after 2.5 seconds, and a question asked at once in another conversation had its whole answer 0.9 seconds later. The essay's first 495 characters were kept, with the notice that it was stopped.
- **Seven mistakes were planted,** to see the tests fail: the list not read again after a turn, a delete that leaves the deleted conversation on the page, one conversation in two pages shown twice, a missing conversation treated as a failed delete, a title box that stays when it is left, the defect below put back, and the list beside the chat in a narrow window. Each failed the tests meant for it, and no other.
- **Every test in a real browser six times over, two at a time: 114 of 114 passed.**

## Consequences

- **Easier:**
    - the order of the list is decided in one place, the API's query;
    - nothing on the page can show a change that didn't happen;
    - another window's changes arrive by the same path as the page's own.
- **Harder:**
    - **every change costs a request,** and a turn costs up to two readings. Someone who has read seven pages pays seven small requests for a turn, see above;
    - **switching away from an answer loses the rest of it.** The notice says so when the conversation is opened again, and Try again asks once more;
    - **the keyboard's path through the list is this project's to keep right.** The component tests check where the keyboard is after each action; a screen reader has not been tried yet.
- **Not done yet:**
    - no search, and no grouping by day;
    - a title is the first question's first line until someone renames it. Titles written by a model come with the worker process;
    - an answer doesn't go on without its reader. Detached turns;
    - on a narrow window the list works, but nothing else was designed for a phone: sizes for fingers, the keyboard covering the box. The layout for phones is a later phase;
    - a guest's list is gone with the guest, after a day ([ADR 0009](0009-sessions-in-the-database.md)). The pages for signing up, which keep it, are the next step.
- **How to reverse it:**
    - **showing a change at once** is a change inside `lib/chat/list.ts`: its `rename` and `remove` would update what is held before asking the server, and put it back on a failure. Nothing outside that file would notice;
    - **a menu and a dialog** would replace `components/sidebar/row.tsx` alone.

## Revisions

### 2026-11-14: the list is held under the session, not under the account

The decision said that the list is "held under the account's id, so a list never outlasts its owner's session". With logging in and out ([ADR 0019](0019-accounts-in-the-one-screen.md)) that was no longer true.

- **What was wrong.** An account logged out and, in the same page, back in. Its id is the same both times, so the page showed the list it had read during the first session. A conversation that a guest had brought along meanwhile was missing from it.
- **Why it surfaced only now.** When the list was built, a page had one session for its whole life: everyone was a guest, and the only change was "start a new session", which makes a new guest with a new id. The account's id stood for the session without being it. The first test in a real browser that logs out and in again failed on the difference.
- **The fix.** The list is held under the session it was read in: whose it is, and which of the page's sessions it is. What was held for a session is dropped when it ends.

Two smaller things:

- **A guest's list being gone after a day,** under "Not done yet": the list says so underneath, with a link to sign up, which keeps it.
- **"The defect below",** among the mistakes that were planted, points at nothing in this record. It is the one in [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)'s revision of the same day: a conversation that began on the page, shown empty when it was returned to.

### 2026-11-16: leaving a conversation no longer stops its answer

The decision said: "Leaving a conversation stops the answer that is being written in it", and called it the least good part of the step, and temporary. It is gone ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)).

- **Why it was so, and why it could change only now.** An answer lived inside the request that read it, so a page that stopped reading stopped the answer, whatever the page wanted. Since this step an answer is written at the server in a task of its own.
- **What the page does now.** Opening another conversation ends the reading, and tells the server nothing. The answer is written to its end. Whoever comes back before that is shown that an answer is on its way, and gets it when it is done; the page looks every second and a half, as it already did for an answer asked for in another window. Reading along again while it is written is the next step.
- **Deleting a conversation** on the page still ends its answer, but the API does it: it stops the turn before it deletes. The page sends the one request.
- **What that costs.** An answer nobody reads is still paid for. Before, leaving was a way to stop, and now only Stop is.
- **The list is read again** when the page finds that such an answer has ended, as after any turn: its conversation has moved to the top. The usage counts are read then too ([ADR 0021](0021-usage-limits-in-the-page.md)).
- **"An answer doesn't go on without its reader",** under "Not done yet", is done. So is "switching away from an answer loses the rest of it", under "Harder".
- **The tests that held the old behaviour were changed with it:** the component test of deleting a conversation with an answer under way, which now fails if the page asks to stop anything; and the end-to-end test of leaving, which now waits for the whole answer.

### 2026-11-17: coming back reads along

"The page looks every second and a half… Reading along again while it is written is the next step", in the revision above, is done ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of the same day).

- **Whoever comes back before the answer is done reads along with it:** the words written so far at once, the rest as they are written, and Stop to end it.
- **The look every second and a half is left for an answer whose stream can't be read.**
- **The list and the usage counts are read again** when the answer ends, as before.
- **The tests of coming back were changed with it:** the component test now reads along, and the end-to-end test sees the answer arrive, with Stop offered, before it is whole.

### 2026-11-20: read again while a title is on its way

A model names a conversation now, about half a second after its first answer ended ([ADR 0025](0025-titles-written-by-a-model.md)). The list read at that end was a moment too early, and showed the first line until it was next read.

- **A fourth moment at which the list is read again:** while the server says of a conversation on the list's first page that its title is on its way, `title_pending` on each conversation of the list, every second. The first page alone decides, since such a look reads the first page alone. The server stops saying so once the title is written, and 15 seconds after the model was asked at the latest.
- **The page follows that member.** It never works out from titles, times or counts whether a title is coming.
- **Such a look reads the first page alone,** where a conversation that was just answered is, unless where it ends has moved. The pages after it are read as before, from where the page before them ends.
- **The rule of the decision holds:** the title shows once the server has it, and nothing on the page moves a row. A title that arrives while its row's rename box is open leaves the box as it is.
- **What it costs:** a request a second for a few seconds after a conversation's first answer, and for 15 at most when no title comes. Where no model is named for titles, nothing.

### 2026-12-30: a box over the list searches the conversations

"No search", under "Not done yet", is done: the API finds an account's conversations by the words of their messages and of their titles ([ADR 0097](0097-an-accounts-conversations-are-searched-by-the-words-of-their-messages.md)), and the page has the box that asks it. Grouping by day is not done.

**What the page does now:**

- **The box is in the list's region,** under its heading and over what scrolls, so it stays in view. It is there whenever the list's place is: while the list is read, with no conversation in it, and where it couldn't be read.
- **What was found stands in the list's place.** A row for each conversation, in the list's order and pages, with its title and, under it, an excerpt of the newest message that holds every word, a question's after "You:" and an answer's after "Answer:", what was searched for marked in both. A line over the rows says how the search stands: how many were found, how many so far where there are older ones, that nothing was, or that the page searches. The list is read on behind it, and is back once the box is empty, by its button "Clear the search", by Escape in it or by hand.
- **The words are asked for 300 ms after the box's text last changed, or at Enter.** The words that are searched for already ask for nothing, unless their search failed, and an empty box, or one of blank space, ends the search and asks for nothing.
- **What is shown is what the last words found.** An answer that comes late, for words that are no longer the last, is never shown. Until the last words are answered, the rows of the search before stay, and their list says that it is busy. After an emptied box, or a search that failed, no earlier rows come back for other words: the page says "Searching…" and shows none.
- **It is read again when the list is:** when the server has taken a question, when a turn has ended, and when the window is returned to. Not every second while a title is on its way: that look is the list's.
- **It is held under the session, as the list is, and by the page around the list,** so that a list put away and brought back has the words and the rows again. Another session, a guest's that becomes an account's among them, starts with an empty box.
- **A search that couldn't be made says so in the rows' place,** with a button to try again, and isn't tried again by itself. Enter in the box asks again too. Where the rows that went for the notice had the keyboard, on one of them or on the button for older ones, it goes on the box.

**Decided:**

- **In the list's place, and not over it or beside it.** The rows are the same conversations, opened the same way, and the list's place has no room for both. A dialog over the page is one more thing to get right for a keyboard and a screen reader, as this record found of a menu's.
- **By itself after a pause, and not at Enter alone.** What is found shows whether the words were the right ones, before they are all typed. 300 ms is meant to outlast the time between two keys of somebody who types on, so that a word is a request or two, and not one a letter; how people type was not measured.
- **The rows before stay for a moment, though they are other words'.** Taken away at each pause in the typing, the rows would go and come under their reader's eyes. That they are the search's before is said to a screen reader, `aria-busy`, and is over in the time of one request.
- **Every search is asked for anew,** also for words searched for before: what they found then may hold a conversation deleted since.
- **A found row is a link and nothing else.** Renaming and deleting stay the list's: a row would need the list's two forms in place, and what becomes of a found row whose new title no longer holds the words.
- **The page works nothing out.** Which words were found, and where in a text, comes from the API in pieces, which the page puts side by side.

**What it leaves:**

- **A press opens the conversation where its reader left it,** and not at the message that was found. And a message on a branch that isn't the one shown isn't on the page then: the versions of the message where the branches part lead to it. Leading there is the next step;
- **no rename or delete from a found row:** the list has them, once the box is empty;
- **the words are gone once the page is loaded again,** and in another tab;
- **a click with a modifier key opens the conversation alone** in its new tab, with an empty box there;
- **a failure of any page takes the rows away,** also where only older ones couldn't be read: "Try again" searches from the first page again;
- **what each search found stays in the page's memory until the session ends** or the page is loaded again, a page of rows for each pause in the typing: nothing lets it go before;
- **a word that was found beyond what fits in a title's one line isn't seen:** the whole title is the row's tooltip, without marks.

**Measured**

On 2026-12-30, on the development machine (an M1 Pro, 16 GB), in Playwright's Chromium, Firefox and WebKit against the stack of `make e2e`, built from the tree as it is committed, whose model is the fake one, in a window of 1280 by 800 and in one of 390 by 800; and once through the stack as people get it, with the shipped model.

- **What the typing asks.** "torq", typed at 40 ms a key, asked the API once in each engine: `POST /api/conversations/search` with `{"query":"torq"}`, and nothing in the address. Enter 10 ms after the last key asked within 200 ms, and the pause asked nothing more. A list that a chosen row had put away in the narrow window, brought back, had the words and the row, and asked nothing.
- **The same in the three engines:** the box 271 px wide with its button and without it; the box where it was while the rows under it were scrolled to their end; Tab from the box on the button that clears it, and then on the first found row, whose outline was 2 px (in WebKit with Option, as Safari goes to a control that is no box); `isi` marked "Isı"; Escape in a box with words emptied it and left the list over the narrow window's chat, and in the empty box put that list away, the keyboard on the list's button.
- **Searches made to fail, by the browser's own routing:** the notice, no rows, and the keyboard still on the box; Enter asked once more, and nothing asked by itself in the second and a half after; "Try again" pressed with the pointer left the keyboard on the box in each engine, in WebKit too, where a press puts it on no button; and a page of older ones that couldn't be read, asked for with the keyboard on its button, left the keyboard on the box.
- **A mark's colours,** as the browsers worked them out: 10.5 to 1 between its words and its ground where the page is light and 6.8 to 1 where it is dark, reckoned from the lightness of each. With forced colours Chromium and Firefox gave it the system's own mark, black on yellow, under the page's line; Playwright's WebKit forces no colour, and drew the line.
- **An excerpt has Markdown's signs as they were written:** of an answer that held `**torque**`, a span of code and a link, the row showed all three as text.
- **What the step adds to the page:** the built scripts, all of them together, went from 17,371,707 to 17,377,720 bytes, 6.0 kB more, of which gzip over all of them at once leaves 2.9 kB; the stylesheet went from 71,247 to 72,143 bytes. What a first visit downloads of them was not measured apart: the phase's performance run does that.
- **Through the stack as people get it, with the shipped model** (`qwen3.5:4b-q4_K_M`): two short questions, one of them in Turkish. `torq` found the first by its title, which the model had written, and by its answer; `isi` found the second, "Isı" and "ısı" marked in their own letters; `stem bolt` marked both words in the title and in the answer; `orque` and `?!` found nothing. Six searches for six pauses in the typing, each in a request's body. A press opened the conversation, and the box kept its words.
- **The planted mistakes:** 33, one at a time, in a scratch copy of the tree: in what is shown for which words, the session, when the page asks, clearing and the keyboard, and how a row is drawn. 32 failed the test meant for each, at once. The one that failed nothing takes away a guard that no key or press reaches, two searches asked for with no draw of the page between them: the guard is kept, and the code says that no test reaches it.
- **The review** found two tests that passed with their rule broken. That "Try again" brings no rows of other words back was asked by no test that had found rows first. And where the keyboard is after it was held by a click that had put the keyboard on the button, so that the notice's going moved it to the box by itself: the test presses now as Safari does, which gives the button no keyboard. Two things were changed after the review: Enter in the box asks again after a failure, and the keyboard goes on the box where a failure takes away the rows that had it.
- **The checks,** on the tree as it is committed: 9,251 Python tests passed and 8 were skipped, 2,272 of the web app passed, and the 189 end-to-end tests.

**Tests:** `apps/web/components/sidebar/search.test.tsx`: the box and when it asks, what was found and how it is marked, what is said of it, what stays while an answer is on its way and what doesn't, clearing, older ones, a failure, what reads it again, the session's end, and the list put away and brought back. `apps/web/tests/contract/limits.test.ts`: the longest search. `apps/web/e2e/search.spec.ts`: through the whole stack, a conversation found by the beginning of a word, by a word of its question under another title, and by a Turkish word in other letters, opened, and the list back. `apps/web/e2e/forced-colours.spec.ts`: the line under what was searched for, where a system's own colours take the place of the page's.
