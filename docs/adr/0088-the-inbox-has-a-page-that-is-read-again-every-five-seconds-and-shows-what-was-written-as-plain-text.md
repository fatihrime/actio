# 0088. The inbox has a page that is read again every five seconds and shows what was written as plain text

- **Status:** accepted
- **Date:** 2026-12-22

## Context

An account whose plan has `inbox = true` reads the chats of the installation's channels that asked for a person ([ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md)), takes one over, answers in it and hands it back ([ADR 0087](0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md)), by five routes. Nobody who answers people does it with `curl`: the inbox needs a page.

This record is the inbox's third step, that page. The routes stay as they are. What the bot and its model say of a person comes after it.

What the choice had to fit:

- **What the page shows is what strangers wrote,** beside what a model wrote and what a colleague did. A model's words reach the page through one component, which decides what they may do ([ADR 0016](0016-answers-shown-as-markdown.md)); a stranger's have never been on it.
- **An answer asked twice is sent twice,** to a person, and nothing tells the second from the first (ADR 0087).
- **A chat that is handed back leaves the inbox,** and is a 404 from then on (ADR 0087): what its person wrote in the seconds before is read by nobody.
- **The page is one screen,** which reads from the address what to show, and moves without loading a page ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), [ADR 0019](0019-accounts-in-the-one-screen.md)). What arrives late must move nothing that is there, and nothing is added after an element that holds much.
- **Nothing is pushed to the page** but a turn's stream, which one conversation reads.
- **The end-to-end stack has no channel,** by a test, so no chat there ever asked for a person ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), [ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md)).

## Options considered

1. **How the page knows whether to show a link to the inbox:**
    1. **`GET /api/usage` says so,** one member, `inbox`, beside the plan and its windows (chosen).
        - Pro: it is the one answer about the plan, read with the session and again after every turn, so a change of plan shows without a reload.
        - Con: it shows only at the usage's next reading.
    2. **`GET /api/me`,** or whatever else says who has the session.
        - Con: it says who somebody is, and is read once a page: a plan changed meanwhile would show at the next reload.
    3. **A member of the plan, `PlanOut`.**
        - Con: `GET /api/key` answers a plan too, and a key opens no inbox.
    4. **No link shown until `GET /api/inbox` was asked and answered.**
        - Con: a request, and for nearly every account a refusal, at every opening of the page.
2. **Where the link is:**
    1. **Under the list of conversations** (chosen).
        - Pro: the list is where the app's places are chosen, at every width.
    2. **In the header.**
        - Con: its row is full in a narrow window, and what arrives in it must not move what stands there.
    3. **In the account's place.**
        - Con: two steps away, for a place that somebody looks at all day.
3. **How the page learns of what a chat wrote:**
    1. **It reads again every five seconds** (chosen).
        - Pro: no new part on either side: the two reads took 5 to 7 ms and 24 to 27 ms in the database on large made-up tables (ADR 0086, "Measured").
        - Con: a line is seen up to five seconds late, and each read of an open chat is a line of the API's log.
    2. **The API pushes it,** as a stream of events.
        - Con: a second kind of stream to hold open, to join again and to close at a shutdown, for a page that a few people have open.
4. **How a line is shown:**
    1. **As it was written, plain text** (chosen).
        - Pro: nothing a stranger writes can be more than characters, and whoever answers sees what the chat was sent.
        - Con: the assistant's answer is read with its Markdown's marks.
    2. **The assistant's lines drawn,** by the component that draws a model's words in a conversation.
        - Con: a chat's answers are written from what strangers asked, and that component brings links, code and diagrams, for lines somebody reads over before they answer.
5. **What a hand-back does about what the chat wrote just before:**
    1. **It reads the chat first, and holds where its person wrote something new** (chosen).
    2. **It asks "Are you sure?".**
        - Con: a question at every hand-back, that says nothing of whether there is something to read.
    3. **Nothing.**
        - Con: a message that nobody reads, from a person who was told that a person answers.
6. **What the end-to-end tests cover:**
    1. **The link, the empty inbox and a guest's place** (chosen), with the rest in the component tests.
    2. **A chat written into the database by a test.**
        - Con: it could be listed and read, never taken over or answered, since its channel isn't connected, which is the routes' 409; and the tests would be tied to the tables.
    3. **A channel there, with a container that plays Meta inside the stack.**
        - Con: its API has no way out to the machine, so the stand-in would be one more container, with policy tests of its own, and the rule that the stack has no channel would go: a step of its own.

## Decision

**An account whose plan includes the inbox finds it at `/inbox`, by a link under the list of conversations: the chats that asked for a person, as the API lists them, and at `/inbox/<id>` one of them, with its lines, where it is taken over, answered in and handed back. The page reads the list, or the open chat, again every five seconds and after everything it does to a chat, and shows every line as it was written, as plain text. An answer can't be sent twice by pressing twice, and a hand-back first reads whether the chat wrote something new.**

- **The API says whether the caller may open the inbox:** `UsageOut.inbox`, from `inbox_allowed`, the one function that decides it, never true of a guest. It decides whether a link is shown, and nothing else: the gate stays the routes' own.
- **The place.** `/inbox` is the list, `/inbox/<a UUID>` that chat, and `/inbox/<anything else>` the list. A guest there is told that the inbox is for an account, with the way to log in, and nothing of the inbox is asked of the API. Whoever logs in or signs up from there is back there afterwards, at the list or at the chat, as from a conversation (ADR 0019): a person whose session ran out lands where they were going. An account's is asked for whatever its usage says, since the routes are the truth about who may, and a 403 is said in their words, with nothing else.
- **The link,** "Inbox", stands under the list of conversations, not in it, and comes onto the page with the usage's reading, as the usage meter after it does. The list is never the last of what stands there, with the link or without it: the choice of a light or dark page is, from the first.
- **The list** says of each chat its channel, when it asked, who has it, nobody, you or another account, and the beginning of what it wrote to ask, in the API's order. Each is a link to the chat.
- **A chat** says when it asked and who has it, then its lines, oldest first, each with who wrote it, "Person", "Assistant" or "Staff", and when, and after them, in one part that is there from their first draw, what can be done to it. Nobody has it: "Take over". You have it: a box to answer in, "Send", and "Hand back". Another account has it: "Hand back" alone.
- **The newest lines are in view when a chat opens, and stay so while more come,** and a reader who has scrolled up isn't moved. No script does it: the element that scrolls lays its one child out from its end (`flex-direction: column-reverse`), so its end is where it starts, and the browser's own scroll anchoring holds what a reader who left the end has in view. Each line is drawn under a key of when it was written, by whom, and which of those alike it is, since it has no id: by its place, each new line past the 200 the API says would write all of them anew, under a reader's eyes and as news to a screen reader.
- **The box's text is the browser's own,** read from it when it is sent, as the question's box is. A text longer than the API takes, 4,096 UTF-16 code units, isn't sent and isn't cut: the page says how long it is. While an answer is being sent, nothing sends again, not the button, not Enter, and the box can't be changed; sent, it is emptied, and the line is shown once a reading says it. Refused, what was typed stays.
- **Enter sends, once a press,** and Shift+Enter is a new line, as in the question's box: never by its repeats while it is held down, which would send again whatever stands in the box once a request is over, and never where the keydown is an input method's. Safari ends a composition before it sends the keydown of the Enter that ended it, which then says that nothing is being composed, and has the key code of a key an input method took, 229: one function tells both, and the question's box asks it too, which asked `isComposing` alone until now.
- **Once a request is over, the page moves the keyboard only where it is on nothing, or still on something of the chat's.** A send may take as long as a channel is given, 15 s: whoever went on to type a title in the list of conversations meanwhile keeps the keyboard there, and the rest of the title isn't typed into the answer's box.
- **A hand-back reads the chat once more first.** Where that reading shows a line of the person's that wasn't on the page, nothing is handed back: the line is shown, the page says so, and the next press hands back, unless there is something new again. Any such line, and not only one after the newest that was shown: what a chat writes while the bot is still sending an answer it had begun is kept once that is sent, dated by when it came in, and may stand before a line that was on the page already. Where the reading fails, nothing is handed back either.
- **A chat that isn't there any more,** handed back by a colleague or never asking for a person, is said so, whichever reading or action learned it, and nothing more is asked for it.
- **Every five seconds,** by the client library's own timer (SWR's `refreshInterval`), which asks nothing while the window is hidden or the browser is offline, reads again when the window is returned to, and asks nothing while its last read failed. So a failure is shown with "Try again", and nothing is asked behind the person's back; and a chat that isn't there, or an inbox the plan doesn't include, isn't asked for every five seconds. Nor is anything read by the timer while a chat is being taken over or handed back: the API changes who has it before it tells the chat, which can take seconds, and answers after that, so a reading in between would say of a chat that is being handed back that it isn't there.
- **The end-to-end stack gives its accounts the inbox,** in its own plans file, and stays without a channel.

## Consequences

- **Easier:**
    - whoever answers people does it in the page, and sees within five seconds what a chat wrote;
    - what the inbox shows and does is held by component tests, in a second, against answers typed by the API's own description.
- **Harder:**
    - each chat somebody has open is read twelve times a minute, and leaves as many lines in the API's log;
    - the page has a second place that shows what was said in a chat, by rules of its own.

### What it leaves

- **the lines are shown as they were written:** an answer of the assistant's with a table or a list is read as its Markdown;
- **no end-to-end test drives a take-over,** an answer or a hand-back: the component tests hold the page to the API's description, and the API's own tests hold the routes;
- **each read of an open chat is a line of the API's log,** at `info`, twelve a minute for each chat somebody has open;
- **nothing asks before a take-over or a hand-back,** each of which tells the chat;
- **a line of the person's that comes in between the reading and the hand-back is still missed:** the moment between the two requests, which nothing in the page can close, since the hand-back's route takes no word of what was read;
- **the link is shown by the usage's last reading:** a plan changed meanwhile shows at the next, after a turn or when the window is returned to;
- **the list doesn't say that a chat wrote something new,** nor does the browser's tab: a chat has to be open to be read;
- **what was typed goes with the chat's page:** an answer not yet sent is gone once the place is left, or the chat is handed back by a colleague;
- **a reader who has scrolled up and then makes a wide window narrow** may be taken to the first lines, in Chromium and in Safari's engine: beside the list of conversations the lines have no width for a moment. One at the end stays there.

### How to reverse it

Take the two page files, `components/inbox/`, `lib/inbox.ts`, the place `inbox` in `lib/location.ts` and `ChatApp`, and the link in `Sidebar` out, with their tests; `inbox` out of `UsageOut`, then `make openapi`; `inbox` out of the end-to-end stack's plans, with `e2e/inbox.spec.ts`; the rules in `conventions/web/inbox.md` and `conventions/web/e2e.md` with their opening words; and the lines in the guides and on the page of known limitations. The routes don't know of the page.

## Measured

On 2026-12-22, on an M1 Pro with 16 GB. No end-to-end test has a chat, so the page was looked at with one: a throwaway stack of `make up`'s shape with the shipped model, its WhatsApp channel on with made-up settings and its texts asked of the stand-in for Meta (`make whatsapp-stand-in`), where a made-up person typed, and the page driven in Playwright's Chromium, Firefox and WebKit by real clicks and keys. Nothing was asked of Meta.

**In each of the three engines:**

- **a chat that asked was in the list, without a reload,** 4.3 to 6.2 s after its request was typed, over four runs, which holds the 2.5 s a chat is waited on to fall quiet (ADR 0085);
- **what the person wrote was on the chat's page 4.8 to 4.9 s later,** each time typed just after a reading, so near the longest it takes; and the open chat was read 4 times in 21 s;
- **after "Take over" the keyboard was on the answer's box,** and the chat was told once;
- **an answer typed by the keyboard with Enter pressed twice was sent once:** the stand-in printed one text; the box was empty, with the keyboard on it;
- **a stranger's markup was characters:** a line with an `img` that had an `onerror`, a `script`, bold marks and a Markdown link stood on the page as written, no element was made of it, the tab's title was as before, and the page asked nothing of another site;
- **the newest lines were in view,** with 34 to 36 lines 0 px from their end; a reader who had turned the wheel 400 px up wasn't moved by a new line, which left the line watched at the same 423 px; and the chat opened again showed its end;
- **a hand-back pressed 0.9 s after the person wrote,** the line not yet on the page, was held: the line was shown, the page said so, and the chat was told nothing. The next press handed back: the place was the inbox, the keyboard on `main`, and the chat told once.

**In Chromium besides:** at 320 px nothing was wider than the window; the dark page and the page with forced colours were looked at; a guest had no link, and a guest's page at `/inbox` and at a chat's address asked nothing of the inbox in six seconds; a login from a chat's address led back to it; an account on `free` had no link and read `Your plan, "Free", doesn't include the inbox.`; and a second account of the inbox had no box in a chat the first had taken.

**The look found one thing.** Back at the list after a take-over, the chat's row said "Waiting for a person", as read before, until the new reading arrived. The list is forgotten at a take-over now, as at a hand-back, with a test; in a second look, on the tree as it is committed, the list showed no row and then "Taken over by you". There the API's log dated the hand-back's reading and its request 16 ms apart: the moment in which a line is still missed.

**Not seen:** Safari itself, and an input method in any browser. That Safari's keydown of the Enter that ends a composition says `isComposing: false` with key code 229 is taken from WebKit's known behaviour and held by tests that send such a keydown; no composition was typed.

**Mistakes planted,** in a scratch copy, never the tree: 48, each run against the tests that should notice.

- **The first run, of 32,** caught 28. Four failed nothing, each a hole in a test: the usage route asking the accounts' plan for a guest, which has no inbox in the test's plans; an Enter with `isComposing` that sends, since the real Enter after it found an empty box; and a reading every 4 s and every 6 s, since the tests waited by the constant's name. Each got a test, or a number.
- **After the review's fixes, 43,** all caught, eleven of them new, for what the review had found.
- **On the tree as it is committed, 48,** all caught: the last five are the list forgotten at a take-over, and four in the helper the tests move SWR's timers by, which had no test of its own until one of them failed nothing (`tests/clock.test.ts`).

## Revisions

### 2026-12-27: a time's formatters are kept

Every line of a chat says when it was written, through `atTime` (`lib/time.ts`), which made two `Intl.DateTimeFormat` objects at each call: one of the reader's language, to learn whether its clocks count twelve hours or twenty-four, and the page's own. The lines, 200 at the most, are drawn again when one arrives, when an answer is sent, and each minute, as the place reads its clock. So a chat of 200 lines made 400 of them each time, and a browser takes long to make one: the page stood still for a frame of 100 to 160 ms in Safari's engine and of 40 to 90 in Firefox.

**Decided:**

- **Each formatter is made once, and kept:** the hour cycle of a language, the page's formatter of a time for each hour cycle, with the day and without, and `onDay`'s of a day. Every time is said in the words it was said in before, and nothing that says one changes.
- **They are made anew once the browser's offset from UTC is another** (`getTimezoneOffset`). A formatter writes in the time zone the browser had when it was made, seen in Node 24, while a `Date`, by which `atTime` decides what is today, is read in the zone the browser has now. So on a machine taken to another zone with the page open, a kept one would have said the old zone's hour. The offset is a number, read without a formatter, where the zone's name takes making one.

**Held by** `lib/time.test.ts`: 200 more calls make no formatter, and once the zone is another, each time said is the new zone's.

**What is left:** a change to a zone that has the same offset at that moment isn't seen. The two say the same time of a moment near now, and may differ by an hour for one months away, where only one of them keeps summer time.

**Why only now:** the phase's performance run of 2026-12-26 was the first to measure a chat of 200 lines in the three engines. The page was looked at in them with short chats ("Measured", above).

**Measured** on 2026-12-26, with a chat of 200 lines, before the change:

- **the longest frame when a line arrives:** 101 to 114 ms in WebKit, 83 to 92 in Firefox and 16.8 in Chromium; when an answer is sent, 150 to 160 ms in WebKit and 66.5 to 83.3 in Firefox. The same change made to the document by hand costs one ordinary frame, so the frame is the script's;
- **200 calls of `atTime`:** 66 ms in WebKit (60 to 73), 44 in Firefox (40 to 56) and 11.3 in Chromium; with the two formatters kept, 0, 0 and 0.3 ms, the words the same in all 200.

**On the build as committed,** on 2026-12-27, with the build before it on the same stack, a chat of 200 lines, three tries an engine and build:

- **the frame a line that arrives is made in:** 86 to 104 ms before and 15 to 24 now in WebKit, 65.6 to 74.1 and 8.2 to 9.1 in Firefox;
- **the longest frame as an answer is sent:** 119 to 127 ms before and 18 to 27 now in WebKit, 49.6 to 65.6 and 9.9 to 15.3 in Firefox;
- **the longest frame as the chat is opened from the list:** 85 to 93 ms before and 25 to 28 now in WebKit, 41.4 to 58.1 and 10.6 to 15.6 in Firefox.

The build before read lower that day than in the run above, on a machine less busy. One frame of 64.7 ms fell in one of Firefox's three windows of typing on the new build, in which no key of a hundred was shown later than 13 ms after it; its cause wasn't looked for.

**Mistakes planted,** in a scratch copy, never the tree: six in `lib/time.ts` (a language's hour cycle asked at every call, the page's formatter made at every call, nothing made anew at another offset, one formatter for both hour cycles, one for today and another day, `onDay`'s under another's name), each caught by `lib/time.test.ts`.
