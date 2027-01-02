# 0015. The web chat: the browser calls the API, and the server stays the truth

- **Status:** accepted
- **Date:** 2026-11-13

## Context

The API holds conversations and streams answers ([ADR 0012](0012-conversations-as-a-tree-of-messages.md), [ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)). This step puts a chat page on top of it, built on the AI SDK's `useChat` ([ADR 0003](0003-web-app-on-nextjs.md)).

- **Next.js can do the work in two places.** Its server can fetch data and render it into the page, or the page can fetch from the browser.
- **The session is a cookie that page scripts can't read** ([ADR 0009](0009-sessions-in-the-database.md)), and the API limits some requests by the client's address ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md)).
- **An answer can end in several ways:** complete, stopped by the reader, failed half-way, refused before it began, or cut by a lost connection. The page has to show the right thing after each.
- **The API is Python and the page is TypeScript.** Something has to keep the page's idea of a response equal to what the API sends.
- **The plan named shadcn/ui and AI Elements for the interface.** Both work by copying their components' source into the repository. This project's rule is that third-party code enters only as a declared dependency (`AGENTS.md`).

## Options considered

**Who calls the API:**

1. **The Next.js server,** which renders conversations into the page and passes requests on.
    - Pro: a conversation is in the first HTML the browser gets.
    - Con: a second place that handles the session, and every request it passes on has to carry the client's address, or the rate limits count the web server instead.
    - Con: a streamed answer would pass through one more process.
2. **The browser,** at the address the page came from. The reverse proxy already sends `/api/*` to the API ([ADR 0004](0004-local-development-stack.md)).
    - Pro: one path for the cookie, and the API sees who is really asking.
    - Con: a stored conversation shows a moment later than the page around it.

**How the page moves between conversations (`/` is a new one, `/c/<id>` a stored one):**

1. **The framework's navigation.** Each address is a page of its own.
    - Con: a new conversation gets its address while its first answer is still streaming. A navigation at that moment builds the page anew, which ends the stream.
2. **One component for both addresses,** which changes the address through the browser's history and reads it back from there.

**What the page shows after a turn that didn't end well:**

1. **What it can work out itself.** It knows what it sent and what arrived.
    - Con: often it can't know. Was a question that was stopped at once stored? Did the server keep the same half answer the page shows?
2. **What the server has.** The page asks for the conversation again.

**How the page knows the API's shapes:**

1. **Types written by hand.** Nothing notices when they fall behind.
2. **A client generated from the API's description** (OpenAPI), functions included.
    - Con: a lot of generated code for a dozen routes.
3. **Types generated from the description, and a small typed `fetch`** (`openapi-typescript`, `openapi-fetch`; both MIT).

**Where the interface's components come from:**

1. **shadcn/ui and AI Elements,** copied in and adapted.
    - Pro: a finished look, and accessible parts, quickly.
    - Con: several thousand lines of someone else's code in the repository, to be kept current by hand. It would break the rule above, or need the rule changed.
2. **Components written here,** on libraries that are declared dependencies.
    - Con: more to write, and accessibility is this project's own work.

## Decision

**The browser calls the API itself. The chat library holds the page's state while an answer streams, and the server's copy replaces it whenever a turn ends any other way than well. The API's shapes reach the page as generated types. The components are written here.**

**Calling the API:**

- **Only the browser calls it,** with `fetch`, at the page's own address. The Next.js server renders the frame of the page and nothing of anyone's: it has no session to ask with.
- **A first visit starts a guest session** (`POST /api/session/guest`), which also keeps a session that is already there. When the API refuses because the network has started too many guests, the page says what the API said, with how long to wait and a button to try again. It doesn't retry by itself: each try counts against the same limit.
- **A refusal is an error with the API's own words.** Every error is a problem document, and its `detail` is written for people. The page shows it as it is.

**Moving between conversations:**

- **Both addresses show one component, `ChatApp`.** It reads the conversation's id from the address, and changes the address with `history.pushState` and `replaceState`, which Next.js follows by itself. Back, Forward and reload work; no page is loaded in between.
- **A new conversation's id is made in the browser,** like its questions' ids: version 7 UUIDs, from `crypto.getRandomValues`. The handier `crypto.randomUUID` is missing on pages served over plain HTTP, which a home network may do.
- **The address becomes `/c/<id>` once the server has the conversation,** and not before: a first question that is refused leaves nothing to give an address to.

**The page's state:**

- **`useChat` holds the messages,** and streams an answer into them. Each message's `metadata` is the API's own: the message it follows, its versions, and for an answer the turn that wrote it.
- **The page sends only what is new,** through the library's hook for shaping a request: the question and the id of the message before it, or the id of a question to answer again.
- **After a stop, a failure, a refusal or a lost connection, the page reads the conversation again** and shows that. A refused question's words go back into the box. Right after a stop the server may not have recorded it yet, so the page asks again shortly until it has.
- **How a turn ended is told from what the API stores about it,** a status and a code, in the page's own words. So a failed turn reads the same while it happens and after a reload.
- **A question that got no answer can be tried again, or reworded.** A new question sent in its place follows the same message, so the old one becomes an earlier version ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)).

**The API's shapes:**

- **The API's description is a file, `apps/api/openapi.json`,** and a Python test fails when the API no longer matches it.
- **The page's types are generated from that file** (`apps/web/lib/api/schema.d.ts`), and a test of the web app fails when they no longer match it. `make openapi` writes both again; then the TypeScript compiler points at every call that no longer fits.
- **The description now says what errors look like.** Every error response has the `Problem` schema, where the framework described a body this API never sends, and each route lists the errors it answers. Operations are named after their functions, such as `start_turn`.
- **The stream's shapes come from the `ai` package itself,** and the recorded streams keep the two sides together ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)). `@ai-sdk/react` is pinned too: each of its versions depends on exactly one version of `ai`.

**The components:**

- **Written in this repository,** with Tailwind CSS, on the browser's own elements where they do the job: a reasoning block is a `<details>`, the message box a `<textarea>`.
- **Libraries come in as dependencies:** SWR for reading from the API (the AI SDK already depends on it), and Streamdown for showing markdown, in the next step.

## Measured

On a MacBook Pro (M1 Pro, 16 GB) with `qwen3.5:4b-q4_K_M`, through `make dev` and Caddy, in a headless Chromium, on 2026-11-13:

| | First words on the page | Whole answer |
|---|---|---|
| First question, model not loaded | 3.7 s | 5.1 s |
| Follow-up | 0.6 s | 1.4 s |
| A question with reasoning | 0.3 s (the reasoning) | 17.2 s |

After Stop, the page showed what the server had kept within 0.1 s.

## Consequences

- **Easier:**
    - nothing but the API handles a session, and the limits count real clients;
    - the page can't drift from the server: whatever went wrong, it ends up showing what is stored;
    - a change to a route or a schema fails two tests, and then the compiler lists what to fix.
- **Harder:**
    - **a stored conversation appears after the page around it,** with a short "Loading" in between;
    - **the interface is this project's to build and to keep accessible.** Keyboard use and labels are checked in the component tests; a screen reader has not been tried yet;
    - **two recorded files to keep current** after a change to the API, though one command writes both.
- **Not done yet:**
    - answers are shown as plain text. Markdown, code and formulas come in the next step;
    - no list of conversations: an earlier one is reached by its address or the browser's history;
    - no pages for signing up and logging in;
    - the tests run in a simulated browser, against a fake API that answers with the recorded streams. Tests in a real browser, against the real stack, come in a later step. For this step the page was driven by hand in a headless Chromium;
    - an answer that another window started is waited for, not followed word by word, and closing the page stops an answer ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md));
    - two windows opened at the same instant by a first-time visitor each start a guest, and the first loses its session;
    - the interface is in English only.
- **How to reverse it:**
    - **server rendering** can be added for one kind of page, such as a shared conversation, without touching the chat: the API doesn't care who calls it;
    - **ready-made components** could replace these one by one, after changing the rule on copied code. Nothing outside `apps/web/components` knows how they are made.

## Revisions

### 2026-11-14: answers are shown as markdown

The first item under "Not done yet" is done. How answers are shown, and what they are kept from doing, is its own decision: [ADR 0016](0016-answers-shown-as-markdown.md).

- **The page no longer scrolls on each new message.** It now watches the size of what is shown, because formatted answers grow after their words have arrived.
- **Why now, and not planned at the start:** following by message was enough for plain text, and what formatted answers need wasn't known until they were on the page.

### 2026-11-14: a question sent before the page has read the conversation again

A question typed right after an answer had failed could be refused with "This conversation has no such message", and went back into the box.

- **The cause.** A failed answer's stream begins like any other, so the page holds an answer for it. The server stores no answer of which nothing arrived ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)). The page finds that out when it reads the conversation again, as decided above, and until then it sent the next question as following the answer that doesn't exist.
- **Why it surfaced only now.** The gap is as long as one request takes: a few milliseconds on one machine, more over a slow connection. The component tests always waited for what the server kept before they went on, because that is what they assert on, and nobody types that fast. The first tests in a real browser, against the real stack, do ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)): one of them failed in three runs of four.
- **The fix.** The page works out what a new question follows from what it holds, without waiting: an answer with nothing in it is left out, and then a question without an answer, which the new one replaces. A component test sends the second question while the server's reply about the first is still held back.

The tests in a real browser, listed under "Not done yet", exist since the same day.

### 2026-11-14: a conversation that began on this page is read again once the page has left it

Someone asks a first question, opens another conversation, and comes back to the first. The page showed it empty, under its own address. A question asked there would have become a second first question, beside the real one.

- **The cause.** A conversation that began on this page isn't loaded from the server: its messages are already there. The page told "began here" by the id alone. But what the page holds of a conversation is gone the moment it shows another one, and the id stayed "began here" for as long as no new chat was started.
- **Why it surfaced only now.** Until there was a list, the only way back to a conversation was the browser's Back and Forward. The tests went Back to a conversation that had been loaded, and to one from before a New chat, which gives the next conversation a new id and so hid the defect. Forward into one that began here was never tried. The list of conversations ([ADR 0018](0018-the-list-of-conversations-is-the-servers.md)) makes leaving and returning one click each. The defect was found while building it, by reading how the page decides what to load, and then shown by a test written for it, which failed.
- **The fix.** The page gives the id up as soon as the address names another conversation. From then on that conversation is read from the server like any other. A component test goes Back and then Forward, and a test in a real browser leaves and returns through the list.

Two more things changed with the list:

- **The list of conversations,** under "Not done yet", exists: [ADR 0018](0018-the-list-of-conversations-is-the-servers.md).
- **The notice for an answer that is being written elsewhere** no longer says "in another window". It can also be this page's own answer, for the moment between leaving a conversation and the server recording that this stopped it.

### 2026-11-14: the one screen shows more than the chat

"No pages for signing up and logging in", under "Not done yet", is done: [ADR 0019](0019-accounts-in-the-one-screen.md). They are not pages but places in the same component, for the reason given above for conversations: nothing loads between them.

- **`ChatApp` now reads from the address what to show:** a conversation, or one of `/login`, `/signup` and `/account`.
- **A conversation that began on the page is read from the server again after any of these was shown,** not only after another conversation. The rule of the revision above is the same; what can take a conversation's place on the page is more.
- **"A first visit starts a guest session" still holds,** for every address. What is new is that the session can change during a page's life, and that the page then forgets what it had read.

### 2026-11-16: Stop is a request, and leaving is not a stop

An answer is now written at the server in a task of its own, whether or not a page reads it ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)). Two sentences above no longer hold.

- **"Right after a stop the server may not have recorded it yet, so the page asks again shortly until it has."** Closing the connection was the stop, and the page then waited for the server to notice: up to ten looks, 300 ms apart. Now the page stops reading, reads the conversation, and asks the API to stop the turn that it says is running. The API answers once that is recorded, so the next look at the conversation is the last. The waiting loop is gone.
- **Why the page reads the conversation before it stops anything.** It doesn't always know the turn: an answer of which nothing has arrived yet has told the page no id. The server knows what is running. So Stop goes one way, whatever has arrived.
- **The chat library ends its reading whenever its component leaves the page,** and reports that the same way as a Stop. The page tells the two apart by remembering that Stop was pressed, and forgets it once the library is done: an answer that ended by itself at that moment must not leave a stop waiting for the next one.
- **"An answer that is being written elsewhere"** is now also, and mostly, the page's own answer after a reload or a look at another conversation. The page still looks every second and a half until it is done, and then reads the list and the usage counts, which changed without it. Reading along again is the next step.
- **The rule itself stands:** after anything but a clean end, the page shows what the server has. A stream that ends cleanly and says "stopped" is a clean end, and needs no second look.

### 2026-11-17: the page reads along again

"The page still looks every second and a half until it is done… Reading along again is the next step", in the revision above, has become this ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of the same day):

- **An answer that is being written, and that the page isn't reading, is read along with.** The page asks the library to join the turn's stream, by the turn's id, and the words arrive as they are written, with Stop, as for an answer the page asked for.
- **The look every second and a half is the fallback,** for a turn whose stream can't be read: gone, refused, or lost on the way. The page tries once for each turn, and doesn't try that turn again while its conversation is on the page.
- **The rule above still holds:** a joined stream that ends in an error is no clean end, and the page reads the conversation.
- **One notice no longer stays until it is dismissed:** the one that said the server can't be reached when the page's own answer broke off. The page then reads along with that answer again, and the notice goes once the page reads along with an answer: that one, or a later one. Every other notice stays as before.

### 2026-11-21: the page's frame is there before the session

#### Context

The server renders the frame of the page, as decided above, and the browser paints that HTML before any of the app's scripts have run. So the server's guess is what people see first. It knows neither the window's width nor whether this browser put the list of conversations away, which the browser's own storage holds.

The page first painted a header with "Actio", and "Starting…" where the chat would be. When the session arrived (`me` known, in `components/chat/chat-app.tsx`), three things moved what was already on the page:

- **the list's button appeared before the title,** which moved from x=12 to x=62;
- **the buttons are taller than the title:** the header grew from 45 to 51 px, and everything below it moved 6 px;
- **in a wide window the list appeared,** 288 px wide, and pushed the chat from x=0 to x=288.

Measured on 2026-11-21 on a production build of `34db4ad`, in Chromium 158, Firefox 159 and WebKit 27.2. In a narrow window the title and the header moved the same way in all three. Chromium's layout-shift score, where over 0.1 is no longer good and over 0.25 is poor:

| Window | Layout shift |
|---|---|
| 1440×900, at `/` and at `/c/<id>` | 0.1904 |
| 1280×720, the end-to-end tests' window | 0.2115 |
| 1440×900, the list put away: the header alone | 0.033 |
| 390×844 | 0.0565 |

And `/favicon.ico` answered 404 at every load: the app had no icon.

#### Options considered

**For someone who put the list away,** which only the browser knows:

1. **A script in the page's head marks `<html>` before the first paint,** and CSS decides whether the list has a place.
    - Pro: right from the first paint, for everyone.
    - Con: a script written into the page, the one the app writes there itself, which a Content-Security-Policy will have to allow.
2. **Read the switch once the page's scripts run,** and accept one moment in which the list's place shows and goes.
    - Con: a shift as large as the one being removed, for exactly those people.
3. **Keep no place for the list,** and put only the header right.
    - Con: leaves most of the shift in a wide window: 0.19, less the header's 0.033.
4. **Keep the switch in a cookie that the server reads.**
    - Con: every page would be rendered for each request, and the Next.js server would have a part in the session, against the first decision above.

**For the header:**

1. **Placeholders of the buttons' size.**
    - Con: they drift from the buttons when those change.
2. **The buttons themselves,** there before the session, and hidden until it comes.

#### Decision

**What arrives with the session fills places that were already there. Nothing that is on the page before the session moves when it arrives.**

- **The header's two buttons are always in the page,** "Conversations" and "New chat": the same elements before the session and after, so their size can't differ. Until the session comes they are disabled, `aria-hidden`, and invisible (`visibility: hidden`, which keeps their box). Until then the list's button says nothing of whether the list is shown: no `aria-expanded`, no `title`.
- **The list has a place before the session:** while nobody has a session, an empty `div` of the list's width, edge and colour stands where the list will be, `aria-hidden`. Not an `aside`: a landmark with nothing in it would be announced. CSS alone shows it, in a wide window only (`hidden md:block`), since the page's own reading of the width says "wide" on the server. It stays for as long as nobody has a session, also when none could be started. Its width, edge and colour and the list's come from one constant.
- **Someone who put the list away has no place for it, from the first paint.** One script in the page's head (`app/layout.tsx`) runs while the HTML is read, and sets `data-list-away` on `<html>` when the browser's storage says the list was put away. It never throws: storage can be off limits. `<html>` has `suppressHydrationWarning`, since React doesn't know that attribute: without it, React's development build says at every load that the page it takes over doesn't match, for whoever put the list away. A variant of the styles, `list-away:` (`html[data-list-away] &`), hides the place, and outweighs `md:block` by its selector, whatever the order of the built stylesheet.
- **The page keeps the mark in step with the switch** from then on, at its start and at every change. After a log-out the place is shown again with no page loaded in between, and must say what the switch says now. Next.js's guide also warns that React's StrictMode, in development, clears an attribute of `<html>` that React doesn't manage. Under `next dev` of this version it didn't: the mark stayed with this upkeep taken out. The log-out is the reason.
- **What the server sent is what the browser's first render makes.** The remembered switch is read in that first render, and React doesn't repair an attribute that differs from the HTML it takes over. The window's width is read otherwise, with the server's answer first and the browser's right after: it can't differ, but what hangs on it would change in front of the reader, a moment after the first paint. So nothing rendered before the session depends on the switch, the window's width, or whether the list lies over the chat: CSS and the mark decide.
- **One module holds what the script and the page must agree on,** `lib/frame.ts`: the name the switch is stored under, the attribute, the script's text built from both, and the function the page sets the mark with. The layout, which only the server renders, imports it.
- **This is the one script the app itself writes into a page,** and its one use of `dangerouslySetInnerHTML`. Next.js writes scripts of its own into every page. The rule against that (`AGENTS.md`, [ADR 0016](0016-answers-shown-as-markdown.md)) is about a model's words reaching the page; this is a constant written here.
- **The app has an icon:** `app/icon.svg`, and `app/favicon.ico` with the same drawing at 16, 32 and 48 px, for whatever asks for the default address. Next.js's convention for those files turns them into two links in the head.

**Tests:**

- in the page's component tests: the HTML the server sends holds both buttons, out of reach, and the list's place (`app/page.test.tsx`); the layout sends the script, and tells React to let its mark be (`app/layout.test.tsx`); the very text it sends, run in the simulated page, marks `<html>` only when the switch is on, and throws nothing when storage is off limits (`lib/frame.test.ts`); the server's HTML is hydrated as three visitors, with nothing remembered, with the list put away and in a narrow window, and none may cause a recoverable error or an error in the console, which a control shows the test would see (`components/chat/frame.test.tsx`); the buttons are there and out of reach until the session comes (`components/chat/chat-app.test.tsx`); the mark follows the switch, also in StrictMode (`components/sidebar/sidebar.test.tsx`);
- end to end, in a real browser (`e2e/frame.spec.ts`), with the session's answer held back until the test lets it go: the header, the title and the chat have the same boxes before the session and after, and the layout shifts that Chromium measures from before the page's first script add up to less than 0.01: in a wide window and in a narrow one, at `/` and at `/c/<id>`, and in a wide one with the list put away, at `/`. Before the session the buttons can't be seen or used. The icon's addresses answer, the default one and those of the two links (`e2e/icon.spec.ts`). The narrow window is only narrow: with a phone's profile, touch emulated, Chromium marks each shift as one that followed a person's input, and leaves it out of the sum. The boxes are compared for that reason too.

#### Measured

After, on 2026-11-21, on a production build of this change, in the same three browsers: at `/` and at `/c/<id>`, in a wide window, a wide one with the list put away and a narrow one, the title, the header and the chat keep their places. Chromium's layout shift is 0.0007 in a wide window and 0 in a narrow one: what is left is the group of links at the header's right, which grows leftwards when "Sign up" and "Log in" arrive. No hydration error in any of them, and under the development server (`next dev`) none of the three says anything about the page it takes over; with `suppressHydrationWarning` taken off `<html>`, each of them does, for whoever put the list away.

#### Consequences

- **A Content-Security-Policy, when there is one, has this script to allow beside Next.js's own.** Next.js writes inline scripts of its own into every page, so the policy needs an answer for those anyway. Its guide gives two: nonces, which are impossible for a page that is rendered before anyone asks for it, or a policy that allows inline scripts. This one falls under whichever is chosen, and being a constant, it could also be allowed by its hash.
- **The list's place and the list share their width, edge and colour through one constant,** so a change to one is a change to both.
- **The header's buttons exist before the session.** Anything that looks for them has to look as a person does, by their role, which skips them while they are hidden.
- **The icon is a placeholder drawn for this project,** which the maintainer may replace.
- **Not done:** "Sign up", "Log in" and the link to an account have no places before the session. They appear at the header's right, beside "New chat", and move nothing that was visible.

**Why now, and not at the start:** the page began as a header and the chat, and the parts that depend on the session came in later steps: the list ([ADR 0018](0018-the-list-of-conversations-is-the-servers.md)) and what the header says of the session ([ADR 0019](0019-accounts-in-the-one-screen.md)). The shift they cause was first measured in the performance runs of 2026-11-20.

### 2026-11-21: the page is laid out before its sizes are watched

#### Context

The page keeps the end of a growing answer in view by watching the size of what is shown (`components/chat/follow.ts`; the revision of 2026-11-14 above): a `ResizeObserver` on the conversation and on the element that scrolls it.

In WebKit, Safari's engine, every page load reported "ResizeObserver loop completed with undelivered notifications" as an error of the page. Measured on 2026-11-21, on a production build of `9e7dfbf`, in WebKit 27.2: at 15 of 15 visits when the page loads at `/`, and at 6 of 6 under `next dev`. Never at a new chat, a conversation opened from the list, or a reload at a conversation, and never in Chromium 158 or Firefox 159.

Nothing on the page goes wrong by it: the observer is told again at the next frame. But it is an error in the console of every visit in Safari, and it would fail any test that takes an error of the page's scripts for a failure, as the end-to-end tests do.

**The cause,** read from what the observer was told, in a build that logs it: WebKit's first word to the new observer was 0×0 for both elements, their sizes from before they were laid out, since they had come onto the page in that same frame, when the session arrived. It then laid the page out, found both changed, told the observer of the conversation again, and could not tell it of the scroller, the outer of the two, in the same pass: which is what the error says. Chromium's first word already has the sizes as laid out.

#### Options considered

The first three were built, and each loaded 15 times in WebKit:

1. **Lay the page out before the sizes are watched:** one read of the scroller's box, before `observe`. The error at 0 of 15 loads.
2. **See to what is on the page at once, and start watching with the next frame.** 0 of 15.
    - Con: a frame in which nothing is watched, and the first move to the end becomes a call of its own.
3. **Start watching in a layout effect** instead of an effect. 14 of 15: no help.
4. **Go to the end a frame after a change of size,** which was first taken for the remedy. Not counted over 15 loads.
    - Con: the error has nothing to do with scrolling, as what the observer was told showed, and the end would fall a frame behind what is written.

#### Decision

The first.

#### Measured

After, on a production build of this change: the error at 0 of 15 page loads in WebKit, and at 0 of 6 under `next dev`; none in Chromium and Firefox, as before. The end of a growing answer stays in view as it did: below the screen in none, one or two of an answer's painted frames, 211 to 759 of them, in the three browsers, before and after, for prose, for 120 lines of code, and for both in one answer.

#### Consequences

- **One layout is forced when a conversation appears on the page,** which the browser does in that frame anyway.
- **The end-to-end tests can't see this error:** they run Chromium, which never had it ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)). A component test holds the order of the two calls (`components/chat/follow.test.tsx`); what WebKit makes of it was measured by hand, and would have to be again after a change to how the hook starts.

**Why now, and not at the start:** the page was first run in WebKit in the performance runs of 2026-11-20.

### 2026-11-21: a long conversation opens newest first

#### Context

A stored conversation came onto the page in one render: every message, and the markdown of every answer, before the browser could draw another frame. Measured on a production build of `c406a1d`, in a window of 1440×900, with conversations of 100 and of about 300 exchanges whose answers are 110 to 260 words with headings, lists, code and tables, in Chromium 158, Firefox 159 and WebKit 27.2:

| Opened from the list | Chromium | Firefox | WebKit | Chromium at a quarter of the CPU's speed |
|---|---|---|---|---|
| 100 exchanges: longest time between two frames | 183 ms | 251 to 258 ms | 238 to 260 ms | 750 ms |
| 300 exchanges | 350 to 367 ms | 475 to 567 ms | 513 to 523 ms | 1,467 ms |

Opened by its address, with a reload or a link, the same: 133 to 242 ms at 100 exchanges, 383 to 650 ms at 300, and 583 and 1,500 ms at a quarter of the speed. The first message was on the page 245 to 359 ms after the click at 100 exchanges, and 444 to 751 ms after it at 300.

And at every opening, in all three browsers, one frame was painted with the conversation at its top, its end 126,385 px below the screen at 100 exchanges and 417,483 px at 310. The next frame was at the end. The page went to the end when the `ResizeObserver` of `components/chat/follow.ts` first reported, and that observer is made in an effect, which React runs after the browser has painted what was committed.

#### Options considered

1. **One render, as it was.**
2. **One transition around the whole conversation.** Measured in the performance runs of 2026-11-20: the longest stop 83 ms, 326 ms at a quarter of the speed.
    - Con: the opening took 659 ms instead of 526 ms. The answers of the list, of the usage and of the models, arriving meanwhile, each start the interrupted render again from its beginning, and nothing of the conversation is on the page until all of it is done.
3. **Newest first, the older messages in steps behind them, each step a transition drawn straight onto the page.** Built first, and measured: its frames were as short as the fifth's, under "Measured" below.
    - Con: in Firefox and WebKit a reader's own scroll is lost while the older messages come in. Measured on a production build, with a conversation of about 300 exchanges: one wheel notch at a random moment of the filling in was kept 3 of 16 times in Firefox and 6 of 16 in WebKit; otherwise the reader was at the end afterwards, as if the wheel had not been turned. A swipe of thirty small wheel events, 600 px in all, ended 0, 0 and 600 px from the end in three tries in Firefox, and 460 to 600 px in WebKit. A Page Up in WebKit moved the reader 633 or 0 of 701 px. Chromium lost nothing, and on a conversation that was whole all three kept everything.
    - The cause, as far as it was measured: a browser scrolls on a thread of its own, and the page hears of it a frame later. Each step changes the page above the reader and moves the scroller, and in Firefox and WebKit that overrides a scroll that is under way. It is not only the page's own writing of `scrollTop`: a build that wrote it only where the browser had not kept the place itself wrote it once in a whole opening, the first move to the end, since the browsers' own anchoring kept the place at all 30 steps, in all three, and it still lost wheel turns.
4. **The same in plain steps, with a timer between them.** Measured in Chromium at a quarter of the CPU's speed, at 300 exchanges: steps of 20 left 24 frames over 50 ms, the longest 100 ms; steps of 10 left 4, of 67 ms at the longest; steps of 40 left 15 over 100 ms. Transitions left none over 50 ms: React draws a transition in slices, and only its commit is one piece. At full speed the two don't differ.
    - Pro: a step lands in a bounded time, whatever else goes on.
5. **Newest first, each step drawn out of sight as a transition, and shown a step at a time only while the reader is still.**
6. **The third, writing `scrollTop` only where the browser did not keep the place.** Built and measured in the three browsers.
    - Con: no help. And in WebKit a Page Up then left the reader 12,000 to 48,000 px away: WebKit's own anchoring doesn't hold while it animates a scroll of the keyboard's.
7. **The third, taking no step while the reader scrolls,** the steps still drawn straight onto the page. Built and measured.
    - Pro: swipes kept whole in all three.
    - Con: a lone notch was still lost 1 of 3 times in Firefox and 2 of 3 in WebKit, by the step that was already under way.
8. **The fifth, showing what is drawn less often and in larger pieces,** at most every 150 ms. Built and measured.
    - Con: no better than a step at a time: in WebKit 12 of 16 notches kept, against 11 of 16.
9. **Draw only what is near the screen,** a windowed list. Not built.
    - Con: the browser's own search finds only what is drawn, the scrollbar is a guess for messages whose height is unknown, and keeping the end in view and a reader's place become that code's.
10. **Read the conversation from the server in pages,** the older ones when the reader scrolls up. Not built.
    - Con: the same loss for the browser's search, and a change to the API. And reading isn't what takes the time: drawing is.
11. **`content-visibility: auto` on each message.** Not built.
    - Con: it skips the layout and painting of what is off the screen, not React's rendering and the markdown, where the time goes.

#### Decision

The fifth. **The newest messages are on the page at once, at the conversation's end from the first painted frame. The older ones are drawn behind, out of sight and without holding the page up, and shown while the reader is still. What the reader looks at never moves by it, and a scroll of theirs is never taken from them.**

- **Newest first** (`components/chat/chat.tsx`). A `Chat` that starts from a stored conversation of more than 20 messages draws its newest 20 (`DRAWN_FIRST`), and holds the older ones back. They are drawn in steps of 20 (`DRAWN_EACH_STEP`), the newest of them first.
- **What is held back is a count of the conversation's oldest messages,** and only what it had when it came onto the page. A question, an answer that arrives, and whatever the conversation holds beyond that count when it is read again from the server (`resync`), are drawn and shown as they come, as before. Only the drawing and the showing start later. What a new question follows, whether the conversation has an answer yet, how its last turn ended, whether it is empty and which message is being written still read every message; which message is being written is counted in the whole list. A conversation that is gone when it is read again, an empty list, throws nothing, and takes both counts to nothing with it: a question asked next is the first message of a new conversation, at the place in the list where a step was held back, and is shown as it comes.
- **Drawn out of sight, each step a transition** (`startTransition`), begun from an effect once the step before it is committed. What is out of sight changes nothing the reader sees or scrolls, so drawing doesn't wait for them. The next count is worked out from the one on the page, not by a function of the state before it: React's StrictMode, as under `make dev`, runs the effect twice, and the second run takes no second step.
- **Each step's messages are in an element of their own,** which stays their parent for good: a message that moved to another parent would be drawn anew. It is keyed by where its step begins, and has the `hidden` attribute until it is shown. The attribute, not a class: it is what the browser and the queries by role go by, and the simulated page of the component tests has no stylesheet. It lays its messages out as the log lays out its own children (`flex flex-col gap-6`), so the page looks as it did. Not `display: contents`: keeping the reader's place needs the position of the first thing shown, and an element without a box has none. The newest 20 are in such an element too, shown from the start; a step that has no messages left has none.
- **Shown while the reader is still,** a step at a time, the newest first, each in a task of its own, begun by a timer. A second count says which message is the first that is shown. While something is drawn and not shown, an effect sets a timer whose task asks `useFollow` how long until the reader is still (`untilStill`). If that isn't 0 it waits that long and asks again; otherwise it reads where the reader stands (`standing`), shows the step with `flushSync`, and tells `useFollow` right after (`addedAbove`). Asking, showing and putting the reader back are one task, so nothing of the reader's comes between them. The timer is cleared when the effect is undone, and the next count is worked out from the current one, as for drawing.
- **20 and 20.** Steps of 10, each a transition, made no frame shorter than steps of 20 beyond the noise (59 against 75 ms in Firefox at a page's first opening, 69 against 68 in WebKit), and took as long in all. And 20 fills a screen even with messages of one line, which 10 may not.
- **`Message` is memoized** (`components/chat/message.tsx`): a step drawn or shown, a key pressed in the box and an answer arriving draw no message again whose message and `writing` didn't change. Measured in the performance runs of 2026-11-20: the time the page's scripts took while an answer arrived under 300 exchanges went from 626 to 243 ms with it.
- **A screen reader says nothing of the older messages.** The log is a live region, whose additions are said. While anything is still to be shown it has `aria-live="off"`; once nothing is, it has no `aria-live`, as before. A conversation that fits in the first 20 never has it.
- **At the end before the first paint.** `useFollow` goes to the end in a layout effect when it starts. The observer stays in the effect, with the read of the scroller's box before `observe`: starting to observe in a layout effect did not cure WebKit's error (the revision before this one).
- **The reader's place holds when messages are shown above, measured, not inferred.** Browsers keep a reader's place by themselves (`overflow-anchor`, which all three support), but none does at `scrollTop` 0, the top of what is shown, where a reader who wants the older messages goes. `standing` gives the scroller's `scrollTop`, and the first thing of the conversation that is shown, the log's first child that isn't `hidden`, with its `offsetTop`. `addedAbove` takes how far that thing moved down, sets `scrollTop` to what it was plus that, and moves the hook's note of where the reader last was (`top`) by as much. Where the browser has already moved the scroller, that sets the value it has. Not the growth of `scrollHeight`: the change that shows older messages can let an arriving answer grow at its end at once. Seen in the throwaway that showed with `flushSync` and took the growth: a reader who had scrolled up slipped by 24 px, one line, once an opening, in all three browsers.
- **Why `top` moves along.** The hook tells that the reader went up by comparing `scrollTop` with `top`. When messages are added above between a reader's scroll and the browser's `scroll` event, `scrollTop` has grown by what was added, so it is larger than `top` although the reader went up: the hook took that for down, kept following, and pulled the reader back to the end at the next change of size. In the first throwaway, before `top` moved along, a reader who had scrolled up 700 px was back at the end, and the message they looked at had moved 834 px.
- **Whether the reader is still.** The hook notes when the reader last did something that scrolls: a `wheel` event, a `touchmove` or a `pointerdown` on the scroller, which is a scrollbar taken hold of too; a key that scrolls (`PageUp`, `PageDown`, `Home`, `End`, `ArrowUp`, `ArrowDown`, space), pressed anywhere, since those keys scroll the conversation wherever the keyboard is, heard on the window while it is captured; and a `scroll` event that finds the reader a pixel or more from where the hook last noted them. The page's own moves leave the note where they put the scroller, so they don't count. The reader is still once 150 ms have passed since (`STILL_AFTER_MS`): longer than the time between two events of one gesture, of a key held down, or of the frames of a scroll the browser animates itself, and shorter than anyone notices. The time is read with `Date.now()`, so a test sets it (`tests/clock.ts`), and a clock that went backwards counts as still. The hook hands out one function for it: how long until the reader is still, 0 when they are.
- **A wheel turned up leaves the end at once.** A `wheel` event with `deltaY < 0`, where there is something above (`scrollTop > 0`), ends the following then, not when the browser says that the reader scrolled: until then a change of size would take the reader back to the end, over the scroll under way. Not with Ctrl held: that makes the page larger and scrolls nothing, and two fingers moved apart on a trackpad are reported the same way.

**Tests:**

- in the page's component tests (`components/chat/newest-first.test.tsx`), with a stand-in for the code that draws markdown, which notes each text it drew once React has put it on the page, in order, with the `writing` it was given, and can wait for a promise the test keeps (`use`) for one older answer, which keeps that step from being drawn for certain:
    - a conversation of 50 messages is drawn newest 20 first, then the 20 before them, then the first 10, also under StrictMode, and ends with every message on the page once, in its order;
    - while the reader scrolls, by a wheel or a key, and the test's clock stands still, every older message is drawn and none is shown, and none is found by its role; once the clock has moved on, they are shown a step at a time, the newest first, and each was drawn once, showing included;
    - its log has `aria-live="off"` from the moment it is on the page, and none once all are shown; a conversation of 20 messages never has it;
    - each stored answer is drawn once by the time all are shown, and none again for typing, a question and its answer;
    - an answer that arrives while older messages aren't all shown is drawn as arriving;
    - a question asked while older messages are held back follows the conversation's last message, its answer shows, and the older messages still all arrive. The app is opened inside a Suspense boundary there (`open(path, { suspense: true })`): a step that waits and isn't a transition would put the boundary's fallback in the page's place, and each of those tests says that it stayed away. Without a boundary, React 19.3 leaves the page as it was for any update that waits, and throws nothing, so a test without one could not tell;
    - a conversation read again while older messages are held back ends whole, and one that is gone by then holds nothing back, at once, and shows a question asked next as it comes;
- in the hook's tests (`components/chat/follow.test.tsx`), with made-up sizes:
    - the page is at the end when it is first painted, before any size was reported;
    - messages shown above leave a reader at the end at the end, and a reader elsewhere at what they read, with the button to the newest message; what grew at the end in the same change doesn't move the reader, which fails when `addedAbove` takes the growth of `scrollHeight`; and a reader whose place the browser kept is moved no further;
    - a scroll up that the browser tells of only after messages were shown above is a scroll up, after which a change of size leaves the reader where they are. That one fails when `top` doesn't move along;
    - each thing that counts as the reader scrolling does, and the page's own moves, a key that doesn't scroll and a scroll of less than a pixel don't; the reader is still 150 ms after, by the clock, and not before, and with a clock that went backwards;
    - a wheel turned up ends the following at once, so that a change of size before any `scroll` event leaves the reader; one turned up with nothing above, turned down, or turned with Ctrl held doesn't;
- end to end, in a real browser (`e2e/newest-first.spec.ts`), with a conversation of 60 exchanges whose answers each hold a small table, made through the API from the page's own session, and the page watched from inside at the start of each frame, counting the messages that are shown:
    - opened from the list, the page is at its end at every frame from the first that shows a message, and in the end all messages are there and the log has no `aria-live`;
    - opened by its address, its first frame is at the end;
    - a reader who goes to the top of what is shown once the first frame has begun, in a task of its own, sees the message there move a pixel at the most, at every frame until all messages are in, and is offered "Go to the newest message".

    In each, the first frame showed less than the whole conversation, or the reader went up while messages were still to come: the control that the test saw them come in. No test says how long a frame took: on a shared machine that says little. And no end-to-end test turns a wheel: those tests run Chromium, which kept every scroll on the first build too.

#### Measured

On a production build of this change, in the same window and browsers. By then the larger conversation had grown to about 330 exchanges, its newest fifteen each with an answer of 1,500 words, from the runs with an arriving answer below. Two runs each, opened from the list:

| | Chromium | Firefox | WebKit | Chromium at a quarter of the CPU's speed |
|---|---|---|---|---|
| 100 exchanges: longest time between two frames | 33 to 50 ms | 74 to 75 ms | 69 to 76 ms | 267 to 333 ms |
| 330 exchanges | 17 to 33 ms | 50 to 51 ms | 34 to 45 ms | 117 to 150 ms |
| 100 exchanges: first messages shown after | 116 to 124 ms | 121 to 138 ms | 123 to 133 ms | 346 to 425 ms |
| 330 exchanges | 106 to 118 ms | 125 to 133 ms | 107 to 198 ms | 234 to 288 ms |
| 100 exchanges: all shown after | 320 to 328 ms | 496 to 551 ms | 506 to 519 ms | 1,377 to 1,502 ms |
| 330 exchanges | 855 to 921 ms | 1,311 to 1,326 ms | 1,300 to 1,347 ms | 3,309 to 3,465 ms |

The 100-exchange conversation was each run's first opening after a page load, which is where its longer frame comes from. At a quarter of the speed the one render, measured again once the larger conversation had grown, had taken 900 ms at 100 exchanges and 1,717 ms at 314. Opened by its address: 17 to 75 ms at the longest at full speed in the three browsers, and 183 to 200 ms at a quarter of the speed.

**Where the page stands.** A reader who scrolled up 700 px, or to the very top, as soon as the first frame had been shown: the message they looked at moved 0 px until all messages were shown, in all three browsers, in every run. No frame began with the conversation anywhere but at its end, with one exception: in one of Firefox's eight openings a frame began 134 px from the end, before the page watched its size, and the next was at the end. Its cause was not looked for here. WebKit's "ResizeObserver loop" error (the revision before this one) was counted again, since the hook now starts with a move to the end: at 0 of 15 page loads, new chats, conversations opened from the list and reloads.

**A reader's own scroll,** with the conversation of about 330 exchanges, while the older messages came in. Sixteen tries a browser for the lone notch, at random moments, where the first build (the third option) had kept 3 in Firefox and 6 in WebKit:

- a lone wheel notch: kept 16 of 16 in Chromium and in Firefox; in WebKit 9 and 12 of 16 in two rounds, and 7 of 16 while the machine was busy with other work;
- a swipe of thirty small wheel events: kept whole in all three, 9 of 9;
- a Page Up: kept whole in all three, 12 of 12.

**With an answer arriving** in the conversation as it is opened, 1,500 words at 200 words a second: every older message was shown after 1.2 s in Chromium, 1.6 s in Firefox and 1.7 s in WebKit. At a quarter of the CPU's speed in Chromium, 91 of 331 exchanges were shown when the answer ended after 7.4 s, and all of them 2.9 s later. A reader who scrolled up as soon as the page read along: the message they looked at moved 0 px, in five runs, two of them at a quarter of the speed.

#### Consequences

- **Until the older messages are shown, the browser's own search finds only what is shown,** and the scrollbar shortens as they come.
- **The first messages are on the page sooner, and all of them later than with the one render:** at about 300 exchanges, the first after 106 to 198 ms where they took 444 to 751 ms, and all of them after 855 to 1,347 ms, while the reader is still.
- **While the reader scrolls, nothing older is shown,** however long: what is drawn waits until they have been still for 150 ms. A key that scrolls counts wherever it is pressed, a space typed into the box too, and so does any press on the conversation, as a click that begins to select some text.
- **In WebKit a lone wheel notch that falls together with a step being shown is still lost:** 4 to 7 of 16 at random moments of the filling in, and 9 of 16 while the machine was busy, where the first build lost 10. No write of the page's own is needed for it: a build that wrote the scroller's place once in a whole opening lost them too. Whatever follows the notch is kept, since the page then waits for the reader.
- **Scrolling in Firefox and WebKit is held by no test.** The end-to-end tests run Chromium ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)), which kept every scroll on the first build too. It was measured by hand, and would have to be again after a change to how a conversation comes onto the page.
- **While an answer arrives in the conversation being opened, on a slow device the older messages come more slowly.** At a quarter of the CPU's speed, with an answer of 1,500 words arriving at 200 words a second, 91 of 331 exchanges were shown when the answer ended, after 7.4 s, and all of them 2.9 s later; at full speed all were shown after 1.2 to 1.7 s in the three browsers. And React finishes a transition at once that has waited five seconds.
- **`Message` is memoized,** so nothing that is new at every render may be passed to it: every message would be drawn again each time.
- **How long a frame takes is held by no test.** It was measured by hand, in three browsers, and would have to be again after a change to how a conversation comes onto the page.

**Why now, and not at the start:** the page was first measured with long conversations in the performance runs of 2026-11-20. The frame at the top was found while measuring this step, and the scrolls lost in Firefox and WebKit while measuring its first build.

### 2026-11-22: the frame's script stands at the start of the body

#### Context

The revision "the page's frame is there before the session" put one script into the page's head (`app/layout.tsx`): it marks `<html>` before the first paint when the list of conversations was put away. In the HTML that Next.js sends, that script comes after the stylesheet's `<link>`, so the browser's parser stops at it until the stylesheet is in. While the parser stood there, Chromium asked for only one of the page's scripts at a time, which Next.js marks `async`.

Seen directly, on 2026-11-22, in Playwright 1.65 with Chromium 158, Firefox 159 and WebKit 27.2, every script of the app's and the stylesheet held back at a route:

- **with the script in the head,** Chromium asked for 1 of the 7 scripts the document names while they were held; Firefox and WebKit for 7 of 7;
- **with the script as the body's first child,** Chromium asked for 7 of 7 too, within 10 ms.

What it costs, in Chromium, on an emulated phone of 390×844 with the CPU at a quarter of its speed and "slow 4G" (150 ms latency, 1.6 Mbit/s). Five visits each, the builds swapped back to back; medians, the range in brackets:

| | Before the script existed (`b63af23`) | The script in the head (`4e77c01`) | The script at the start of the body |
|---|---|---|---|
| The box can be typed into | 1,869 ms (1,855 to 1,926) | 2,017 ms (2,005 to 2,035) | 1,852 ms (1,838 to 1,860) |
| The same, at a sixth of the CPU's speed | 1,940 ms | 2,120 ms | 1,936 ms |
| The same, over HTTPS with HTTP/2 | 1,853 ms | 2,023 ms | 1,855 ms |
| The first paint: "Starting…" and the frame | 584 ms | 468 ms | 572 ms |

The third column was measured on a throwaway that held this change alone. The code as built was timed against `4e77c01` once more, back to back, five visits each: the box can be typed into at 1,861 ms (1,853 to 1,873) against 2,023 ms (2,006 to 2,035), at a sixth of the CPU's speed at 1,928 ms, and the first paint comes at 588 ms against 472 ms.

Over HTTPS, with a proxy and a throwaway certificate in front, the difference stays: it is not a matter of HTTP/1.1. With the script in the head, the first of the document's scripts was in at 678 ms instead of 500 ms, the last at 1,729 instead of 1,585 ms, for the same bytes (247,625 against 246,687). The first paint came sooner with the script in the head: with the scripts held back, the stylesheet had the line to itself.

Which rule inside Chromium does this was not read in its source. What is written here is what was measured.

#### Options considered

1. **The script in the head, as it was.**
    - Con: on the slow phone the box can be typed into 148 ms later than before the script existed.
2. **The script before the stylesheet, in the head.**
    - Con: React and Next.js place the stylesheet first, and the app can't order them.
3. **An external script that blocks rendering,** in place of one written into the page.
    - Con: a request more, before the first paint. And `blocking="render"`, which would make an external script hold the paint without holding the parser, is not in every browser.
4. **The script as the body's first child.**
    - Con: the first paint comes about as late as before the script existed.

#### Decision

The fourth.

- **The script is the first child of `<body>`** (`app/layout.tsx`), before the page's content. The layout renders no `<head>` of its own any more: Next.js writes the head, with the stylesheet, the page's scripts and the icon's links. In the HTML it sends, React puts a hidden `<div>` of its own before the script; the script still comes before the header and everything else of the frame.
- **The parser waits at it until the stylesheet is in,** as it did in the head. By then it has read the whole head, and Chromium asked for all of the page's scripts at once.
- **It still runs before anything of the frame has been read,** so the mark is on `<html>` before the frame's first paint. The frame does not move: the frame's probe said "nothing moved" in 18 of 18 cases, in the three browsers, in a wide window, a wide window with the list put away and a narrow one, at `/` and at a stored conversation's address. And it hydrates without a complaint in production.
- **Firefox and WebKit ask for all of the page's scripts at once either way.**
- Everything else of the revision "the page's frame is there before the session" holds: the one script the app writes into a page, a constant, its one use of `dangerouslySetInnerHTML`, `suppressHydrationWarning` on `<html>`, and what a Content-Security-Policy will have to allow.

**Tests:**

- `app/layout.test.tsx` held the script in the head, and was changed on purpose: the page holds one script, the head none, and it is the body's first element, before the page's content. It fails when the script is put back in the head, and when something is rendered before it in the body.
- End to end, in a real browser (`e2e/first-load.spec.ts`): every script and stylesheet of the app's held back at a route, the scripts that the document names are read from its own source, without the one marked `nomodule`, and each of them has to be asked for while all are still held; then they are let through, and the box can be typed into. On the code before this revision Chromium asked for one of the seven, and the test failed when its wait was over. The end-to-end tests run Chromium alone ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)), which is where it showed.

#### Consequences

- **On the slow phone the box can be typed into about 160 ms sooner** than with the script in the head, and no later than before the script existed: 1,861 ms as built, against 2,023 ms, and 1,869 ms before.
- **The first paint is where it was before the script existed:** 588 ms on the slow phone as built, against 472 ms with the script in the head and 584 ms before it. That is what was given up.
- **What the frame's script does is unchanged,** and so is the frame from its first paint.

**Why now, and not at the start:** the script came in with the revision "the page's frame is there before the session", whose measurements were of the frame: whether it moves when the session arrives. A performance run after the steps of that week compared the slow phone's first visit with the build before them, back to back, and found the box later than before.

### 2026-11-23: an answer says what it took

Under each answer that has ended, one quiet line says what it took, in up to three figures: how fast the model wrote, how long the first word took, and what the answer cost, such as "8.5 tokens a second · first word after 1.2 s · 1,234 credits". Each comes from the turn's record, which the page already had ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)), and which says since the same day when the first word came (ADR 0014, revision "a turn says when its first word came").

- **The server counts, and the page divides.** The tokens, the credits and the moments are the server's, as what answers cost is ([ADR 0021](0021-usage-limits-in-the-page.md)). The page adds up nothing: it divides the tokens by a time, takes one moment from another, and words the numbers (`lib/chat/figures.ts`, which knows nothing of React).
- **How fast:** the tokens written, over the time the model's server says it took to write them (`generation_ms`), which for Ollama is the rate `ollama run --verbose` prints. A server that says nothing of it, as an OpenAI-compatible one, is timed by the server's clock, from the first word to the end. Either way a rate is said only when the writing took a quarter of a second at the least (`SHORTEST_WRITING_MS`). By the clock, a server that sends a whole answer in one piece would otherwise be said to write thousands of tokens a second. And a server's own time is no better over a few tokens: Ollama times what it wrote from the first token to the last, so that two tokens are timed over the one gap between them (measured below). To a tenth, and whole from 10 on: "7.4 tokens a second", "37 tokens a second". No rate without tokens, and none under 0.05 a second, which would say "0.0" of a model that wrote.
- **How soon:** from the question to the first word, reasoning included, by the server's clock: "first word after 240 ms", "1.2 s", "42 s", "1 min 5 s", said through `lib/time.ts`, and never "0 ms". A first word the record places before the question or after the end can't be right, and is left out, with the rate that would be timed from it.
- **What it cost:** the credits the server counted, as English groups them: "0 credits", "1 credit", "1,234 credits".
- **A figure that can't be right is left out,** and a figure the record doesn't have: the page never shows `NaN`, `Infinity` or a negative number. An answer that was stopped says when its first word came and what it cost, and has no rate: its model never said how many tokens it wrote. One that was given up on has none of the three, and then there is no line at all.
- **Always there, not on hover,** as first planned: a phone has no hover, and neither has a keyboard, and what the interface offers is for everyone. It is quiet instead: small, in the muted colour of `app/globals.css`, and it wraps on a narrow screen.
- **A list a screen reader names,** "What this answer took", with an item a figure. The dots between them are drawn, with nothing in them to read. A question gets nothing of the sort. The log is a live region, which says what is added to it, and the line is no news: it says `aria-live="off"`, to be there for whoever looks for it, and not read out after every answer.
- **After the answer's `article`, as its next sibling,** 8 px under it, so that it reads as that answer's. Not inside it: the article is the model's words and nothing else, which is what many tests compare its whole text with, and what the page says about an answer stands after it, as the notice of how its turn ended already did.
- **Only once the answer is over:** not while it arrives, nor while its words wait for the code that draws markdown ([ADR 0016](0016-answers-shown-as-markdown.md)), nor for a turn the server says is still running. And only under words: a model that answered with nothing, and was counted for what it read, gets no line under nothing. The line comes with the record of the stream's `finish` chunk, and reads the same, word for word, once the conversation is read again.
- **Not shown yet:** the model's name; a way to turn the line off.

**Tests:**

- the rules and their words, boundaries included, in `lib/chat/figures.test.ts` and `lib/time.test.ts`; and the recorded stream with every figure, read by the real `ai` package, with them in its metadata (`tests/contract/turn-stream.test.ts`);
- in the page's component tests (`components/chat/figures.test.tsx`), on a recorded stream whose turn has every figure: the line's three items, found by the list's role and name, after the answer's article and not in it; nothing while the answer arrives, also once its `finish` chunk is in and its stream hasn't ended; the same words for the same record stored; a stopped answer's figures; no list for a record without a figure, nor for an answer of no words whose turn was counted (a recorded stream of its own, `no_words.sse`); nothing for an answer read along with until it has ended. And in `components/chat/renderer.test.tsx`, nothing while the answer's words wait for the code that draws markdown;
- end to end (`e2e/figures.spec.ts`), with the fake model at a pace of about a second: the three figures in their forms, the line in view for a reader who followed the answer, and the same words after a reload.

**Measured** on 2026-11-23, in Playwright 1.65 with Chromium 158, Firefox 159 and WebKit 27.2:

- **With the real model,** on the maintainer's own stack (Qwen 3.5 4B through Ollama), a new guest in each engine: "39 tokens a second · first word after 290 ms · 78 credits" in Firefox, and the like in the other two. No line while the answer arrived, the same words after a reload, and no error of the page. The first answer after the model had been unloaded said "first word after 2.0 s": 1.7 s of that was Ollama loading the model. An answer with reasoning first said "first word after 480 ms", which was its first thought's. One stopped after three seconds said "first word after 300 ms · 183 credits", and no rate.
- **The server's clock against the model server's own time,** in those answers, from the first word to the end: 2,073 ms against Ollama's 2,074, 7,712 against 7,708, 1,951 against 1,938, and 2,119 against 2,117. A rate by the clock is as good as one by the model's server.
- **What Ollama says of very short answers,** asked directly, the same model: one token in 0 ms; two tokens in 26 to 27 ms, which is 75 to 77 a second; five in 102 ms (49 a second); eight in 177 ms (45); 16 in 421 ms (38); 64 in 1,659 ms and 142 in 3,640 ms (39). It times its tokens from the first to the last, so the fewer they are, the more the rate says. Hence the quarter of a second for its time too: under it, this model has written fewer than ten tokens.
- **The page when the line appears,** under an answer taller than the screen, in the three engines: a reader at the conversation's end is at its end at every frame after, and the page has gone up by 22 px, as for one more line of the answer. A reader who turned the wheel up while the answer arrived is where they were. The line stands 8 px under its answer, in 12 px type, with dots of 3 px. In a window 320 px wide the three figures take two rows, and the page is no wider than the window.
- **What it costs the page:** nothing that showed. The web app as built against the committed one (`f2b5a1d`), on one stack, the builds swapped back to back:
    - **an answer of 1,500 words arriving at 150 words a second at the end of more than 300 exchanges,** two rounds: no frame over 34 ms in Chromium or WebKit with either build. In Firefox one frame of 134 to 208 ms in every run of both, which is Firefox's own with a page this large ([ADR 0016](0016-answers-shown-as-markdown.md), revision "an arriving answer is drawn at most every 50 ms");
    - **the same at a quarter of the CPU's speed in Chromium,** 14 runs each: a frame over 50 ms in four runs as built (50 to 100 ms) and in one before (67 and 167 ms), each in the middle of the answer and none at its end, where the line appears. The time in scripts (3.9 to 4.5 s) and in layout (151 to 187 ms) was the same;
    - **a conversation of 100 and of 300 exchanges opened from the list,** its longest frame, five rounds each in Firefox and WebKit: Firefox 43 to 75 ms before and 43 to 74 ms as built, apart from the first run after the stack had started (132 and 133 ms, not seen again). WebKit with 100 exchanges 68 to 73 ms before and 68 to 79 ms as built, with 300 exchanges 24 to 56 ms before and 28 to 67 ms as built. Chromium, two rounds: 17 to 50 ms before and 17 to 67 ms as built;
    - **Stop** sends again within 9 to 35 ms with either.
- **Not heard with a screen reader.** `aria-live="off"` is the standard's way to say that an addition to a live region is no news. Chromium's accessibility tree, read through its DevTools protocol, has the list with its name and its three items, and says nothing of how an addition is passed on. Whether a given screen reader stays quiet at it was not tried.
- **Planted,** one at a time in a scratch copy of the tree: 60 mistakes, 16 in what the API records and 44 in the page's arithmetic, its wording and the line. Each fails a test. Three failed none at first, and each got one: a whole rate under ten, which keeps its decimal ("7.0 tokens a second"); an answer of no words whose turn was counted, which gets no line; and a turn given up on before it had written anything, which says nothing of a first word. Two more were no mistakes: guards against a rate and against credits that aren't finite, which no record can hold, and which were taken out.

### 2026-11-23: a turn that left no answer says so

The page says how a turn ended under the conversation's last message: stopped, failed and why, interrupted, cut at a length limit. One ending had no words: a turn that completed, and left no answer. Its model wrote nothing, and ended as a finished answer does. The page then showed the question, an empty answer, and nothing else: no word of what happened, and no way to ask again but to write the question anew. After a reload it showed the question alone.

- **When:** a turn completed, and the conversation has no answer of it that says anything. Either its model wrote nothing: the server stores no empty answer ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)), so the question stands open. Or it thought, and then wrote nothing: the answer holds its reasoning and no words.
- **What the page says:** "The model gave no answer.", where it says how a turn ended, with "Try again", which asks for another answer to the same question, as after a failure. A model that reached its length limit before a word keeps the sentence of that limit, and can be tried again now too.
- **The page tells, from the conversation.** A turn's record says `completed` either way, and has no member that says whether an answer was left. `outcomeOf` and `canRetry` (`lib/chat/outcomes.ts`) are told whether the conversation's last message is an answer that says anything (`hasWords` in `lib/chat/messages.ts`: text that isn't blank). A thought is no answer.
- **An answer that is over and has nothing in it to read isn't drawn** (`Answer` in `components/chat/message.tsx`, `isBlank` in `lib/chat/messages.ts`). An answer's stream begins with a message for it, and when nothing followed, the page held an empty `article` until it next read the conversation. The message itself stays where it was, as before: a question asked next takes the open question's place. An answer of nothing but blank space, which a model can write and the server stores, is treated the same: not drawn, and no answer.
- **What an answer took still stands under an answer that only thought:** it has something in it to read. Under an answer that isn't drawn, nothing does.
- **What such a turn costs is as it was:** a model that read the question and wrote nothing is counted for what it read, when its server says so ([ADR 0020](0020-usage-limits-on-turns.md)).

**Options considered:**

1. **The API says it:** a member of the turn's record for "left an answer", or a status of its own.
    - Con: the record changes, and every recorded stream with it, for something the conversation already says. And the turn did complete: the model's server made no mistake that Actio could name.
2. **The page reads the conversation again after an answer of nothing,** and shows what is stored.
    - Con: a request more, for a state the page can tell from what it has. It would still need the words for it.
3. **The page tells from what it has.** Chosen.

**Why now, and not at the start:** nothing had produced this ending. The fake model echoes its question, and a real model nearly always says something. The step of the same day, which shows what an answer took, needed a test of an answer without words, and with it a recording of a model that answers with nothing (`no_words.sse`). Run through the page, that recording showed the empty answer.

**Tests:**

- in the page's component tests (`components/chat/chat-app.test.tsx`): the recorded stream of a model that answered with nothing, which says so, draws no answer, and is asked again; a stored question whose turn completed without an answer; a stored answer that holds only a thought, which is asked again too; one of nothing but blank space, which isn't drawn; and a turn that reached the length limit before a word, which keeps its own sentence and can be tried again. An answer with words says nothing of the sort and offers no other try, once it is over;
- one older test rested on the empty `article` this revision no longer draws (`components/chat/newest-first.test.tsx`, a conversation read again after a model failed): its wait for the page to show "what the server has" was a wait for that article to go. It now tells what was read again from what the stream left by the turn's own sentence, which its fake conversation words differently from its stream;
- end to end (`e2e/no-answer.spec.ts`), with the stack's quiet model, which the question's request is given on its way out: the sentence under the question, the same after a reload, and an answer after "Try again".

**Measured** on 2026-11-23:

- **Before:** the four component tests written first failed on the code as it was (`15ddeeb`): no sentence in three of them, and no "Try again" in the fourth.
- **On a real stack, in Chromium 158, Firefox 159 and WebKit 27.2:** the end-to-end stack, its quiet model asked by giving the first request its name. The sentence and "Try again" stood under the question when the answer's stream ended, and again after a reload, at the same place, with no answer drawn. "Try again" got an answer from the default model, and the sentence went. No error of the page.
- **A model that thought and then said nothing,** the quiet model with a `[[think: ...]]` directive, in Chromium: its thought, the line of what the answer took, then the sentence and "Try again", when the stream ended and after a reload.
- **Planted,** one at a time in a scratch copy: 18 mistakes. 17 fail a test. One is no mistake: a running turn that "can be tried again" shows nowhere, since nothing is said of a turn while it runs. One failed nothing at first, blank text taken for words, and got a test. The end-to-end test fails against a build with the sentence taken out.
- **Not seen with a real model:** nothing here makes one answer with nothing on demand.

### 2026-11-23: the page says how full the model's window is

A model reads the whole conversation with each question, inside a window of so many tokens: 8,192 for the default one. A conversation that no longer fits fails its turn, with "This conversation has become too long for the model", and an answer that fills the window is cut ([ADR 0007](0007-local-models-through-ollamas-native-api.md)). Nothing on the page said how close a conversation was to either. Under the box where a question is written, one line says it now:

```text
Context  ▮▮▮▯▯▯▯  39% full · 3,214 of 8,192 tokens
```

- **The server says the figure, and the page divides.** A turn's record says how many tokens of the window its conversation takes after it, `context_tokens` ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), revision "a turn says how much of the window its conversation takes"), and `GET /api/models` says each model's `context_window`. The page divides the one by the other, and adds up nothing: what a conversation takes follows from what the server sends back to a model, which the page doesn't know (`lib/chat/context.ts`, `contextFill`).
- **Which figure: the newest there is.** The turns, newest first: the one that left the conversation's last question open, as the server reports it, then each answer's turn from the newest message back. The first that has a figure is said. A turn that runs has none, so while an answer arrives the line says the figure from before it, and the answer's once its turn has ended.
- **After Stop, or a turn that failed, the line keeps the newest figure there is.** Nobody counted the stopped answer: its model's server never said what it read and wrote. So the figure is a little under what the conversation takes, by what the stopped answer added.
- **Which window: the model's that answers now,** the one the page sends a question to: the installation's default, or the model that costs nothing, chosen at a usage limit. When the newest figure is another model's, the line says nothing: those are tokens of another window.
- **What it says:** the word "Context", a bar in the usage meter's look ([ADR 0021](0021-usage-limits-in-the-page.md)), and the share in its words: whole percent, rounded down, "under 1%" of a little, and never more than "100% full", also of a figure over the window. Where the line has 384 px of room, the tokens too, grouped as English groups them. From 90 % (`NEARLY_FULL`), the bar and the words take the caution colour, and where the line has 576 px it ends "start a new chat soon". The words take a name of their own in `app/globals.css`, `caution-foreground`: the bar's caution colour is too light for small type on a light page.
- **When it says nothing:** before any turn of the conversation has a figure, while the models haven't been read, and when the newest figure is another model's. Then there is no meter on the page, and its place stays, empty.
- **Under the box, in a place that is there from the box's first render,** one line high, with a figure or without: when the figure comes, changes or goes, nothing else on the page moves, neither the box nor the conversation. Nothing in the line wraps. How much it says goes by the room the line itself has, not by the window's width (a container query): the list of conversations stands beside the chat in some windows and not in others, so that a window 768 px wide leaves the line 448 px, less than a phone held sideways does. Should the words still not fit, the bar gives way first, down to 16 px, and then the words end in "…": they never reach outside the line. Not in the box's own row: in a narrow window "Think before answering" and Send leave no room there. Not a notice: a figure that changes is no news. Not in the log: its children are the messages and what follows them.
- **For a screen reader,** a meter named by the word "Context", from 0 to 100, its value the whole percent, and its text the rest, as in "39% full: 3,214 of 8,192 tokens", and from 90 % "93% full: 7,640 of 8,192 tokens. Start a new chat soon." The words beside it say the same, and are hidden from it, so that it is told once. It is in no live region, and nothing tells a screen reader when the figure changes.
- **Drawn again only when what it says changes,** on plain values (`memo`): not at each piece of an answer that arrives. No test holds that: drawn again, the line says the same, and nothing on the page can tell.

**Options considered, and not built:**

1. **In the box's own row,** beside "Think before answering" and Send.
    - Con: in a narrow window there is no room left in it.
2. **A notice at 90 %,** where the page says what needs attention.
    - Con: a share of a window that grows a little with each answer is no news, and a notice would come again and again. The line says it in the caution colour, where the figure always is.
3. **The turn's peak,** what the model read and wrote together.
    - Con: that is what the window held when the answer ended, its thought included. After an answer that thought, the line would say 17 % and then fall to 2 % after the next plain answer (ADR 0014, revision above).
4. **What the line says decided by the window's width,** the tokens and the words about a new chat from the `sm` width up. It was the step's first build.
    - Con: with the list beside the chat, a window 768 px wide left the line 448 px, and its longest words, with the bar at its shortest, took 440 px in Chromium on macOS. Another font, or a model with a larger window and so longer numbers, would have pushed them outside the line.

**Measured on the built code,** in Chromium, Firefox and WebKit (Playwright 1.65, on macOS), against the end-to-end stack and against a stack with the real model:

- **Nothing moves when the figure comes.** The box and the conversation, read at every frame from the moment a question is sent, are where and as large as they were before the question once the meter shows, in all three engines. The place is 16 px high and 6 px under the box from the first render. While an answer is written the box stands 2 px higher, because Stop has a border and Send has none: that is older than the meter, and not its doing.
- **The meter says the turn's record,** and the same after a reload, in all three. While a second answer arrived it said the first one's figure until the turn had ended, and after a stopped answer it stayed. With the real model, after answers that thought 506, 1,146 and 2,048 tokens, it said 134, 130 and 115 tokens, and the next prompts held 153, 150 and 133 (ADR 0014, revision above).
- **One line at every width.** In windows 320, 360, 375, 390, 412, 430, 600, 768, 1,024 and 1,280 px wide the line was 16 px high, with nothing cut and nothing outside its place. The tokens show from the window 430 px wide, a line of 398 px, where the words end at 343 px with the bar at its full 96. With a window of 1,048,576 tokens, 95 % full, put in the page's way, they end at 382 px of those 398, and at 514 px with the words about a new chat, which show from the window 1,024 px wide, a line of 704 px. The three engines measured the same to the pixel, with this machine's fonts.
- **The small words can be read:** on the light page 5.03 to 1 in the caution colour and 4.83 to 1 otherwise.
- **Not heard with a real screen reader.** Chromium's accessibility tree has a meter named "Context" with its value, and no other node that says the figure.

**Tests:**

- the rule and its words in `lib/chat/context.test.ts`: the newest figure, the open turn's first, a turn without one passed over, another model's, the models not read yet, the rounding, under 1 %, never more than 100 %, and the step at 90 %; and the recorded streams with the member, read by the real `ai` package (`tests/contract/turn-stream.test.ts`);
- in the page's component tests (`components/chat/context-meter.test.tsx`): the place under the box from the start, empty, and the meter in it once an answer has ended, with its name, its values and the words a screen reader isn't told, outside the log and in no live region; a stored conversation's figure as soon as it is shown; the server's figure of an answer that thought, not the two counts together; the figure from before while an answer arrives, and the answer's once its turn has ended; the figure from before after a stopped answer; the figure of a turn that completed and left its question open, stored and as it arrives; the caution colour and the added words from 90 %, and none below; 100 % at the most; no meter for another model's figure once the model that costs nothing answers, nor before the models are read. One older test asked for no meter at all, and now names the usage meters it meant (`components/usage/usage.test.tsx`);
- end to end (`e2e/context.spec.ts`): after a guest's first answer, the figure the API recorded for it, of the stack's 8,192, in the meter's words and the same after a reload, with the box and the conversation where they were before the figure came; after an answer that thought, the record's figure, which is less than what its model read and wrote; and for a conversation that nearly fills the window, one line in a window 320 px wide, with the share alone, in one 768 px wide, with the list beside the chat, with the tokens too, and in one 1280 px wide with all its words, each as high as the others, with nothing in it overflowing or cut.

### 2026-11-23: the box is as large with Stop in it as with Send

Measuring the line above showed something older: while an answer is written, the box where a question is written was 2 px higher on the page, and 2 px taller, than before and after. Stop has a border, and Send had none, so the row the button stands in grew by the border's two widths whenever Stop took Send's place: 94 px against 92 in Chromium and WebKit, 90 against 88 in Firefox. The conversation above lost those 2 px, and got them back when the answer ended.

Send has a border now too, as wide as Stop's. It is transparent, so the button's own colour shows through it: Send's face is 2 px taller and wider than it was, and as large as Stop. The box is 2 px taller than it was at rest, and the same with either button in it.

**Why only now:** the page's frame and the answers were each checked for moving (the revision "the page's frame is there before the session" and what followed), and the box was not: no test compared it across an answer's beginning and end. The meter's own check did, which read the box at every frame.

**Tests:** end to end, in a real browser (`e2e/turns.spec.ts`): the box with Send in it, with Stop in it while an answer is written, and with Send again once the answer was stopped, is where and as large as it was each time. A simulated browser lays nothing out, so no component test can hold it.

### 2026-11-23: the page says which limit an answer reached

**What the maintainer saw:** with "Think before answering" on, the question "huh". Under the thought and nothing else, the page said "The answer reached the model's length limit, and stops here.", beside the meter of the revision "the page says how full the model's window is", which said "1% full · 129 of 8,192 tokens". The turn's record: read 129, wrote 2,048, exactly the model's `max_output_tokens`, reasoning included, `finish_reason` `length`, 7,910 characters of thought and no words. Both statements were true, and the sentence read as if the window were full. Two limits can end an answer, and the page had one phrase for both.

- **The server says which limit** ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), revision "a turn says which limit its answer reached"): a completed turn's `finish_reason` is `context_window` when the conversation and the answer together filled the model's window, and `length` when the answer reached the longest a single answer may be. The page never works it out from the counts.
- **The page's words,** all in `lib/chat/outcomes.ts`, by the turn's record and by whether the conversation has an answer of it with words (`answered`), as before:

    | The turn completed with | Words? | The page says | "Try again" |
    |---|---|---|---|
    | `context_window` | yes | The conversation has filled the model's context window, and the answer stops here. Start a new chat to go on. | no |
    | `context_window` | no | The conversation has filled the model's context window, and the model wrote no answer. Start a new chat to go on. | no: another try meets the same wall |
    | `length`, `capped_by_usage` | either | as before: This answer stops here: your usage limit left no room for more of it. | as before: only without words |
    | `length` | yes | The answer reached the longest a single answer may be, and stops here. | no, as before |
    | `length`, the turn was asked to think (`turn.thinking`) | no | The model was still thinking when it reached the longest a single answer may be, and wrote no answer. Try again, or turn off “Think before answering” first. | yes |
    | `length`, not asked to think | no | The model reached the longest a single answer may be, and wrote no answer. | yes |

- **No "Try again" at the window's end,** with words or without, and also when a usage limit had left the answer less room (`capped_by_usage`): where what was read and written together reached the window, the window's end came first, or at the same moment, and it is what the page names. Another answer to the same question is asked with the same conversation before it, which already fills the window: it would meet the same wall. A new chat is what goes on, and the sentence says so. At the longest an answer may be, another try can go otherwise, and without thinking it has the whole of that room for its words: the sentence says that too, and "Try again" asks with what the switch says then.
- **The sentence for an interrupted turn changed too,** from "The server was restarted while this answer was being written." to "This answer broke off: the server that was writing it was restarted, or stopped answering." The old one was untrue of a turn given up on while its process was only slow ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "a turn that ends after it was given up on says so"). The new one is true of a shutdown, of a process that died, and of that.

**Why it surfaced only now:** the meter put a second limit on the page, the window's, beside a sentence that named neither. Before it, "the model's length limit" could be read as either, and nothing on the page said otherwise.

**Tests:**

- in the page's component tests (`components/chat/chat-app.test.tsx`): each row of the table, from a stored conversation, with "Try again" there or not; the thought that used up the answer as it arrives too, from a recorded stream (`thought_too_long.sse`), and "Try again" after it with the switch turned off first, which asks with `thinking: false`; the recorded answer that reached its length (`cut_off.sse`), in its new sentence; and the sentence of an interrupted turn wherever it is said;
- end to end (`e2e/no-answer.spec.ts`), with "Think before answering" on and a thought longer than an answer may be on the stack: the thought, the sentence and "Try again", and the same after a reload.

### 2026-11-23: the reader chooses light or dark

#### Context

The page followed the operating system's light or dark setting, and nothing else: `color-scheme: light dark` on its root, every colour a `light-dark()` pair or a system colour (`app/globals.css`), and a diagram, which a script draws, asked the system through the media query (`useDarkScheme` in `lib/scheme.ts`). A reader who wanted a dark page under a light system, or the other way round, had no say.

Measured on 2026-11-23, with a throwaway that held only the stylesheet's rules and the script's line of this revision, built into a scratch stack, in Playwright 1.65 with Chromium 158, Firefox 159 and WebKit 27.2:

- **Streamdown colours code through Tailwind's `dark:` variant.** A token is a `span` with the classes `text-[var(--sdm-c,inherit)]` and `dark:text-[var(--shiki-dark,var(--sdm-c,inherit))]`, and the same pair for backgrounds, in `node_modules/streamdown/dist/chunk-*.js`. They are its only uses of `dark:`. The plugins for formulas and diagrams have none, and the app's own components none (`AGENTS.md` rules it out). Tailwind's own `dark` variant is `@media (prefers-color-scheme: dark)`: it follows the system, not a choice. With `color-scheme` alone, someone who chose Light under a dark system would get the dark theme's code colours on a light page.
- **Tailwind 4.3.5 compiles a variant of the app's own** (checked with its `compile()`), and with it code follows the mark:

    ```css
    @custom-variant dark {
      @media (prefers-color-scheme: dark) {
        &:where(:root:not([data-scheme="light"]) *) {
          @slot;
        }
      }
      &:where(:root[data-scheme="dark"] *) {
        @slot;
      }
    }
    ```

    `:where()` keeps a `dark:` class as weighty as the plain class beside it, as Tailwind's own variant does, so the order in the stylesheet goes on deciding.

- **`color-scheme` by a mark on the root is enough for everything CSS decides.** With `:root { color-scheme: light dark }`, `:root[data-scheme="light"] { color-scheme: light }`, `:root[data-scheme="dark"] { color-scheme: dark }` and the variant above: six visitors an engine (the system light or dark; the choice remembered as nothing, "light" or "dark"), each opening a stored conversation with a block of TypeScript and a diagram. In all 18 cases the page's ground (a pixel of a screenshot), its words (the `h1`'s colour: black, or white, in Firefox `rgb(251, 251, 254)`), the list's place (`lab(98.26 0 0)` light, `lab(8.31 0.62 -2.17)` dark) and the keyword `const` (`rgb(215, 58, 73)` light, `rgb(249, 117, 131)` dark) were the chosen scheme's from the first frame the page's own script could see (in Chromium at 50 ms, before the browser's `first-paint` at 72 ms), and never changed while the page loaded. A mark set while the page was open changed all of them at once, with no reload. Without a mark, the page followed the system when it turned dark; marked light under a dark system, it stayed light.
- **The diagram did not follow in the throwaway,** as expected: `useDarkScheme` asked the media query. Its node's fill stayed the system's (`rgb(236, 236, 255)` in the light theme, `rgb(31, 32, 32)` in the dark one), whatever the mark said. And when the system turned dark with the page open, the diagram was drawn anew in the dark theme: Streamdown draws again when the `plugins` it is given change. So once `useDarkScheme` follows the choice, diagrams do.
- **No frame the page paints is in the other scheme.** Chromium's screencast, every frame it painted across reloads, for a reader who chose the scheme their system doesn't have: with the stylesheet arriving as the stack sends it, 0 of 20 loads showed a frame in the system's scheme, and none of 6 more at a sixth of the CPU's speed. The control, the mark set 60 ms after the page was read instead of by the script, showed 3 to 13 such frames in a run of three loads, so the probe sees a flash when there is one.
- **Before the page's first paint, the browser may show a blank of its own,** with nothing of the page in it. In Chromium 158, its screencast, every frame across reloads, for a reader who chose the scheme their system doesn't have, half of the loads with a light choice under a dark system and half the other way round:
    - **the stylesheet arriving as the stack sends it,** not held back: no load began with a blank frame, and no frame was in the system's scheme (0 of 20);
    - **the stylesheet held back 400 ms at a route,** the throwaway otherwise unchanged, its mark set by the script at the start of the body: 23 of 24 loads began with a blank frame, and in 9 of 24 that blank was in the system's scheme, not the chosen one. Held back 100 ms and 200 ms, a light choice under a dark system alone: 3 of 12 each. Held back 50 ms, the same way: every load began blank, and none in the system's scheme (0 of 12);
    - **the stylesheet held back 400 ms, and a script before it:** the document's HTML rewritten on its way to the browser, so that the head began with a script, before the stylesheet's link, which sets the root element's own `color-scheme` from the remembered choice: 0 of 24 in the system's scheme. 22 of 24 still began blank, in the chosen scheme. The same with the root's background set as well: 0 of 24. The same with a `<meta name="color-scheme">` added for the choice: 0 of 24.

    Every frame in the system's scheme was such a blank: none had anything of the page in it. Not measured in Firefox and WebKit: the probe reads Chromium's own screencast.

#### Options considered

**Where the choice is kept:**

1. **Nowhere: the page follows the system only,** as it did.
    - Con: a reader who wants another scheme for this page than for the rest of their device has no way to get it.
2. **On the account.**
    - Con: the page has to know it before its first paint, before it knows whose session it has. A guest has no account. And it is a property of the device as much as of the person.
3. **In the browser's storage,** like the switch that puts the list away.

**How the page shows it:**

1. **A class or a mark that a script always resolves,** the system's side included: the script asks the media query, and marks the page light or dark.
    - Con: the page then needs a script to follow the system, and its mark is wrong until that script has run: when the system changes while the page is open, until a listener has marked it again.
2. **A mark for a choice only, and CSS for the system:** no mark while the choice is the system's, and the browser follows the system by itself, through `color-scheme` and the media query.

**Where the control stands:**

1. **In the header, behind a menu.**
    - Con: the header is there from the first paint, before the session, and a control that showed the choice would differ from the HTML the server sent (the revision "the page's frame is there before the session"). And three named choices need no menu to open.
2. **On a page of settings.**
    - Con: there is none. The account's page is for accounts, and a guest chooses too.
3. **Under the list of conversations,** which arrives with the session.

#### Decision

The last of each: **the reader chooses System, the default, Light or Dark, under the list of conversations. The choice is this browser's, marked on the page's root before the first paint, and CSS shows it. What a script draws asks one hook.**

- **Three choices, the browser's own.** Kept in `localStorage` under `actio.scheme`: `"light"` or `"dark"`. System is no entry: choosing it removes the entry. Anything else stored there reads as System.
- **A mark on the page's root element,** `data-scheme="light"` or `"dark"`, and none for System. The frame's script sets it before the first paint, as it sets the list's mark (`lib/frame.ts`): still one script, the body's first child, a constant, the app's one use of `dangerouslySetInnerHTML`, now named `FRAME_SCRIPT` for what it does. The storage's key and the mark's name are there beside the list's (`SCHEME_KEY`, `SCHEME_MARK`), and `markScheme` beside `markListAway`. The script never throws: storage off limits leaves no mark, and a scheme entry that is none of the two sets none, and doesn't keep the list's mark from being set. Its names are its block's own, so it leaves nothing in the page's scope.
- **The script stays the body's first child,** and none is added before the stylesheet, though one there would colour the browser's blank before the first paint (Context). The app has no place there: React writes the stylesheet's link ahead of everything the app renders into the head (the revision of 2026-11-22, option 2), and a script in the head after the stylesheet is what that revision moved to the body, for what it cost.
- **CSS decides everything it can,** in `app/globals.css`: `color-scheme: light dark` on the root, `light` or `dark` by the mark, and the variant `dark` above, for Streamdown's code colours. The role colours stay as they were. No component of the app's has a `dark:` class.
- **`lib/scheme.ts` is the one place that knows the choice.** `useScheme` gives the choice and a way to make it, the same answer in every component, kept current. `useDarkScheme` says whether the page is shown dark now: the choice, or the system's setting while the choice is System, which it follows as the system changes. `markdown.tsx` asks it as before, and needed no change. No other code of the page's asks `prefers-color-scheme`, and none but that module and the frame's script reads the key. The styles ask the media query themselves, in the variant above, and so does the icon, which stands in the browser's own frame and follows the system.
- **The mark is the page's truth, and the storage what the browser remembers of it.** The hooks read the mark (`useSyncExternalStore`), so what the components say and what CSS shows can't differ.
- **The mark changes only where the choice changes:** in the script at the page's start, when the reader chooses, when a choice made elsewhere arrives, and once when the page starts to follow those (below). Never from an effect that mirrors a hook: while React takes the page over, a hook built on `useSyncExternalStore` answers with the server's System, and an effect that marked the root with that would take away, for a moment, the mark the script set. The list's mark is kept by such an effect in `ChatApp`, but its switch is read at the browser's first render.
- **A choice made elsewhere reaches the page, whatever is on it:** made in another window of this browser (the `storage` event for the key, and for a storage that was cleared, whose event has no key), or while the browser kept this page in its back/forward cache, where it was told of nothing (`pageshow` with `persisted`). The choice is then read again from the storage, and where it isn't what the page shows, it is marked and the components are told. `ChatApp` listens for as long as the app is on the page (`followChoicesMadeElsewhere`), so this holds with the list put away and no answer on the page.
- **The choice is read once more when the page starts to follow, before the browser paints,** for the two ways the mark and the storage can have come apart by then, of which no event tells the page:
    - **another window chose** after the script at the page's start had read the storage and before the page listened;
    - **React could not take the page over as the server sent it,** as when an extension of the browser's changed the page first. It then draws the page anew, and takes every attribute off the root element as it does (`acquireSingletonInstance` in React 19.3), the script's mark with them. Seen on 2026-11-23, in the three browsers, on a build of this change with one word that differs between the server's page and the browser's: the script wrote the mark, React took it off, with its error 418, and without this reading the page showed the system's scheme for the rest of the visit, with the choice still in the storage and the control saying System. Read in an effect that runs after the paint, the mark was back 1 to 22 ms after React took it off (Chromium 1 to 3 ms, Firefox 2 to 3 ms, WebKit 4 to 22 ms), and in 12 of 18 such loads a frame had found the page without it meanwhile: without the list's mark too, which its own effect put back as late. So both are put back in effects that run before the paint (`useLayoutEffect` in `ChatApp`), the list's as well, which was that way since the revision "the page's frame is there before the session". Then no frame found the page without its marks, in 27 of 27 such loads, nine a browser, and the control says what was chosen.

    Where the mark says what is remembered, which is nearly always, nothing is written, so that the mark still changes at no moment while React takes the page over.

- **Storage off limits,** as in some private windows: the choice takes effect for the page that is open, and isn't remembered. A page shown again from the back/forward cache then keeps what it shows. Nothing throws. A storage that can be read and not written, as a full one, keeps its older entry: the page shows the new choice until it next reads the storage, and the older one from then.
- **The control stands under the list of conversations,** the last thing in the list's column, after the usage meter and the guest's note (`components/sidebar/theme.tsx`): a `fieldset` whose `legend` is "Theme", with three of the browser's own radio buttons, "System", "Light" and "Dark", drawn as one row of three segments in the manner of the sections above it, in role colours only, the chosen one set apart, and an outline around the one the keyboard is on. The browser's own radio buttons give what a choice of one in three needs, without code: one stop for Tab, the arrow keys to move and choose, and for a screen reader a group with a name, and which one is chosen. It is there for guests and accounts, at every place of the app, and in a narrow window in the list that lies over the chat.
- **The keyboard is where the browser puts it.** Chosen with an arrow key, it is on the radio button that was chosen, in the three browsers. Chosen with the mouse, it is there in Chromium and Firefox, and not in WebKit, where a click on the choice's words left the keyboard on nothing. And Playwright's WebKit, as Safari does until it is set otherwise, passed by the group at Tab alone, as by the link before it: Option with Tab reached it, once, and went on from it.
- **The outline goes by the browser's word that the keyboard is in use, and by the group's own.** WebKit 27.2 doesn't say so (`:focus-visible`) of a radio button that an arrow key moved to: the outline was there after Tab and gone after the first arrow. So the group notes that an arrow key was pressed in it, until the mouse or a finger is used in it, and the outline is drawn around the radio button the keyboard is on while it says so, as well as where `:focus-visible` holds. No other key is noted: one held for something else, as for a shortcut, moves nothing in the group. After a click, no outline is drawn, in Chromium and Firefox as before.
- **With forced colours the chosen one is underlined.** Where a system's own few colours take the place of the page's (`forced-colors`, as Windows' contrast themes), the ground that sets the chosen one apart is gone, and its heavier letters alone told it from the others. Seen in Chromium with forced colours emulated: the three had one ground and one colour of words. There the current conversation's row in the list is likewise told by its heavier letters alone, and the usage meter's bar isn't seen at all, its share being said in words beside it. Both are as they were: not part of this revision.

**Tests:**

- the script, run as an element of the page (`lib/frame.test.ts`): the names people's browsers hold; "light" and "dark" stored mark the root with that value; nothing stored, "system", "blue", "" and "DARK" mark nothing; storage off limits throws nothing and marks nothing; both marks together; a scheme entry that is none leaves the list's mark set; and `markScheme`, which takes the mark away for System. `app/layout.test.tsx` holds as before: one script in the page, the body's first element, none in the head, its text the frame's script;
- the choice (`lib/scheme.test.ts`): what the page started with; what the page shows, though the storage says otherwise since; a choice remembered, marked, and told to two readers at once, and System, which takes both away; storage off limits; whether the page is shown dark, for each choice under each setting of the system, the system followed as it changes while the choice is System and not while it is Light or Dark; a `storage` event for the key, one for a cleared storage, one whose entry is no scheme, a `pageshow` that was persisted and one that wasn't, an event for another key, which changes nothing, and nothing followed, of either kind, once the following has ended; the choice read once when the following starts, where another window chose meanwhile and where the mark was taken off the root, and nothing written on the root where the mark says what is remembered;
- the control, through the whole app against the fake API (`components/sidebar/theme.test.tsx`): the group "Theme" under the list and last in its column, System chosen; Dark chosen with the mouse, by its words, marked, remembered, chosen, and the keyboard on it, then System, which takes mark and entry away; with the keyboard, one stop for Tab, and an arrow key that chooses the next; the group's note that an arrow key was used in it, and no other key, until the mouse is; Dark chosen on an earlier visit, the page started by its script; the same with the script's mark lost, which the page puts back; a choice made in another window while the list is put away and nothing on the page asks, also in React's StrictMode, and none followed once the app has left the page; the group in the list that lies over the chat in a narrow window. A diagram, through the whole app too, in `components/chat/markdown.test.tsx`, where the stand-in for the diagram's library is at home: drawn in the light theme, anew in the dark one once Dark is chosen, and light again;
- the frame as the browser takes it over (`components/chat/frame.test.tsx`): a fourth visitor, dark chosen on an earlier visit, hydrates without a mismatch, and for every visitor the scheme's mark is what the script left, and changed at no moment, through the hydration and the session's arrival. A `MutationObserver` watches it, and a control shows that it sees a mark taken away and put back at once;
- end to end (`e2e/scheme.spec.ts`), with colours read from the page and compared with what the same page shows in the other scheme, or with the keyword's own two colours, never with a colour written into the test: with nothing chosen, the page follows the system, light and dark, while it is open, and every part read differs between the two; Dark under a light system: the words, the list, the code and the diagram dark, and after a reload the mark, the dark words and the dark list while every one of the app's scripts is held back at a route, then the control says Dark; Light under a dark system: the words, the list, the diagram and the code's keyword light, which Tailwind's own `dark` variant would fail, then System, dark again; Dark chosen and the list put away on a page that React can't take over as it was sent, the server's page with one word changed on its way: drawn anew, with React's error 418, it is dark still and the list away, and no frame, of all the page's frames from its first, found it without either mark once the script had set them; the outline around a choice after a click, none, and with the group's note put on it by hand, around that choice alone, which is the styles' doing for the note, where this browser's own word would draw it at an arrow key; and with forced colours, the chosen one underlined and no other, and none once the page has its own colours again. The test of the page drawn anew says which error it brings about: the tests' rule that no script of the page's may break (`e2e/chat.ts`) lets a test name such an error, from the moment it names it, and fails the test as well if the error never comes;
- one older component test asked for no group on the page at all once a question before deleting was answered, and now names the group it meant (`components/sidebar/sidebar.test.tsx`).

**Measured on what was built,** on 2026-11-23, on a stack of its own built from this change, in Playwright 1.65 with Chromium 158, Firefox 159 and WebKit 27.2:

- **The six visitors an engine again, and the control.** All 18 saw their scheme in ground, words, the list's place, the keyword and now the diagram, with the values of the throwaway. Then, with a second window of the same browser open beside: Dark chosen under a light system, Light, the system turned dark, which changed nothing, System, which went dark with it, and the system turned light again. At each step both windows showed the same scheme, the diagram was drawn anew, and the storage held the choice, or nothing for System.
- **The mark is written once.** Watched from before the page's first script, through React taking the page over and the session's arrival, for a reader who chose the scheme their system doesn't have, with and without the list put away: the script wrote it, and nothing wrote it again, in the three browsers, on the built page and under the development server, where React's StrictMode runs each effect twice. Nothing was said in the console there but one warning of Firefox's own, which the code before this revision gets too.
- **Chromium's screencast, as above:** with the stylesheet as the stack sends it, no load of 24 began blank or showed a frame in the system's scheme; with it held back 400 ms, 23 of 24 began with the browser's blank, and 6 of 24 with that blank in the system's scheme. Two rounds before, on the same code but for what the review changed, gave 10 and 6 of 24. With nothing chosen, none of 12: the blank is the system's, which is then right.
- **The frame doesn't move:** the frame's probe of the revision "the page's frame is there before the session" said "nothing moved" in 18 of 18 cases.
- **The keyboard:** Tab reached the group once and left it again, and each arrow key moved and chose, with the outline around the radio button the keyboard was on at every step, in the three browsers; in WebKit with Option and Tab, and its outline after an arrow key only since the group notes the key.
- **The mistakes planted to see the tests fail,** one at a time in a copy of the change: 49 in the simulated page, of which 48 failed a test that names what broke, and one, a reading of the storage that throws where it can't be read, failed the run with the error itself; and 14 in a stack built from the copy, each of which failed an end-to-end test of this revision. A first round, before the review's findings were settled, had left two of 42 that failed nothing: a following of `pageshow` that never ended, and any text taken for a scheme. Each has its test since.

#### Consequences

- **What is left of the other scheme, before the first paint:** a reader whose choice differs from their system's setting, on a load where the stylesheet is not in the browser's cache and takes long to arrive, such as the first load after a release that changed the styles, on a slow connection, sees the browser's blank in the system's scheme until the stylesheet is in: in 6 to 10 of 24 such loads in Chromium as built, over three rounds, with the stylesheet 400 ms late, and in none where it came within 50 ms, as it did from the stack on the same machine. Never a frame of the page itself. Ending it would take a script before the stylesheet, which the app can't place; or the choice known to the server, which takes a cookie, and pages rendered for each request instead of once; or the styles written into the page itself, which Next.js 16.4 offers as an experiment (`inlineCss`): the styles, about 8 kB compressed today, would then come with every page instead of once. None of these is built.
- **The choice is each browser's.** A choice on the account, which travels between browsers, is not built.
- **A page whose frame script doesn't run shows the system's scheme until the app is on it,** and the remembered one from then: the page reads the choice from the mark, which the script sets at the page's start, and once more when it starts to follow choices made elsewhere. Today the script always runs. A Content-Security-Policy that didn't allow it (the revision "the page's frame is there before the session") would bring that flash to every load of a reader whose choice differs from their system's, beside the list's place at the first paint.
- **The variant `dark` is the app's own.** An upgrade of Streamdown that coloured code by other means than `dark:` would bring the dark theme's code colours back to a page chosen light under a dark system, and the end-to-end test of Light under a dark system would fail.
- **Not built:** nothing for `theme-color`, the colour a browser may give its own frame around the page; a choice on the account.
- **Not heard with a screen reader,** and not seen with a system's own contrast theme, only with Chromium's emulation of forced colours. The tests find the group by its role and name, and the chosen radio button by its state, in the simulated page and through Playwright in Chromium.

**Why now, and not at the start:** the page was dark from its first step for a reader whose system is set so, which was enough to build the chat on. A choice of one's own came with the rest of what the page says and offers of its own accord, in the steps of this week. And that the code's colours hang on Tailwind's `dark` variant only matters once the choice and the system can differ.

### 2026-11-23: with forced colours, what stood apart by its ground has a line

#### Context

Where a system's own few colours take the place of the page's (`forced-colors`, as Windows' contrast themes do), the browser gives every ground on the page the system's one ground, and every word and line one of its few colours. The revision before this one met that at the choice of a theme, underlined the chosen one there, and named two more places, as they were. The page was then looked at: the chat with two conversations, the question before deleting, and the form for logging in. The review of this revision read the classes of what the markdown library draws as well, and found the last two of the list below, which were then looked at too.

Seen on 2026-11-23, on the code of that revision, in Playwright 1.65 with Chromium 158 told that colours are forced (`forcedColors`), under a light and a dark system, from pictures and from the styles as the browser computed them:

- **The current conversation's row in the list** had the ground of every other row, and was told from them by its heavier letters alone.
- **The usage meter's bars and the context meter's bar** were not seen: the bar and what fills it both had the page's ground, and neither a line. What was left were the words beside them.
- **A question** had lost its bubble: its ground was the page's, and it had no line. It was words at the right of the page.
- **Two buttons were words alone:** "Delete" in the question before deleting, beside a "Cancel" that kept its line, and the forms' main button, "Log in", "Sign up" and the account page's. Each is a filled ground without a border. Send, as filled, kept a line: the border it has since the revision "the box is as large with Stop in it as with Send", which nobody sees with the page's own colours, the system colours there.
- **The button that opens a link** was words and an icon alone too, beside a "Copy link" that kept its line: in the dialog that holds a link until the reader has seen its address ([ADR 0016](0016-answers-shown-as-markdown.md)), which is the markdown library's own.
- **The dots between an answer's figures** were not seen in Chromium: a dot is a ground in the colour of the words around it, and got the page's ground. Firefox left them their colour.
- **What had a line kept it:** the notices, the box to write in, every button with a border, a block of code, the question before deleting.

#### Options considered

1. **The system's colours for what is chosen** (`Highlight` and `HighlightText`), with the browser told to leave them (`forced-color-adjust: none`).
    - Con: a ground is what the system takes away there, on purpose, and two more colours by name, for one state, where the page's colours have names by role.
2. **A border that is always there,** of no colour with the page's own colours, as Send has.
    - Con: it makes each of these two pixels larger for everybody, and it can't tell the current row from the others: every row would have it, and the system colours them all.
3. **A line only where colours are forced,** and for what is a ground and nothing else, the colour of the words.

#### Decision

The third, in the styles alone (`forced-colors:` in each component's classes, the rule said once in `app/globals.css`):

- **A line around what stood apart by its ground alone** (`forced-colors:border`, which the system colours): the current conversation's row, a question's bubble, each meter's bar, "Delete" in the question before deleting, and the forms' main button.
- **The button that opens a link gets its line from the app's stylesheet,** by a rule for that dialog where colours are forced (`app/globals.css`): the dialog's classes are the library's, and the page can't write them.
- **What is a ground and nothing else is in the colour of the words:** what fills a meter's bar, and the dot between an answer's figures (`forced-colors:bg-foreground`, the role whose colour is the system's own for text). The system leaves a colour of its own as it is, and gives any other ground the page's: so nothing more is asked of the browser. A class that told it to leave the ground alone (`forced-color-adjust-none`) was built first and taken out: planted as a mistake, its absence failed nothing, and Chromium and Firefox fill the bar in the colour of the words without it.
- **Nothing changes with the page's own colours:** no line is drawn there, and nothing is a pixel larger.
- **Left as they are:**
    - **a level that is close to its limit** has the colour of every other level there. Its share, in figures beside it, is what still says how close;
    - **the rows move by two pixels when another conversation becomes the current one,** there: its line makes the current row that much taller, and a line on every row would tell none apart;
    - **"Delete" is no longer told from "Cancel" by a colour.** Its word says it;
    - **code within a line and the place of a picture that isn't fetched** lose their ground and keep their letters;
    - **the grounds under the pointer** are gone, as every ground is;
    - **the two buttons that are words with the page's own colours too,** "Show older conversations" and a password's "Show", stay words.

**Tests:** end to end (`e2e/forced-colours.spec.ts`), with the browser told that colours are forced. Two conversations, the second on the page: the question, the current row and both meters' bars each have a line, and the other row has none; each bar's filling and the dot between the answer's figures are in the colour of the page's words, which a bar's own ground is not; "Delete" in the question before deleting and "Log in" in its form have a line; and once the browser is told that colours are no longer forced, none of these lines is drawn, "Delete" has none either, and neither a bar nor the dot is in the colour of the words. And an answer with a link: in the dialog that shows its address, the button that opens it has a line, as "Copy link" has, and none once colours are no longer forced, where "Copy link" keeps its own. The simulated page lays nothing out and applies no styles, so there is no component test.

**Measured on what was built,** on 2026-11-23, on a stack of its own built from this change: in Chromium 158 and Firefox 159, under a light and a dark system in Chromium, each had its line in a colour of the system's, and each bar and dot the colour of the words on the page's ground. Playwright's WebKit says that colours are forced when told so, and forces none: Safari has no such mode. The mistakes planted to see the tests fail, one at a time in a stack built from a copy of the change: 15, each of which failed one.

#### Consequences

- **With forced colours, what has a line is two pixels larger** than with the page's own, the line being there only then: the current row, a question and the three buttons. A meter's bar keeps its size, and what fills it is two pixels thinner.
- **A new thing that stands apart by its ground alone needs its line too.** `AGENTS.md` says so; nothing but looking finds one that was forgotten.
- **Not seen with a system's own contrast theme,** only with the browsers' emulation of forced colours.

**Why now, and not at the start:** the page was never looked at with forced colours until the choice of a theme was, on this day. The review of that step asked whether its chosen one could still be told there; it couldn't, and the rest of the page was then looked at the same way.

### 2026-11-23: an answer waits for the model until it has words

**What was wrong.** An answer said "Waiting for the model…" until its first piece began, and then drew that piece. But a piece begins a moment before its first words: the stream says `text-start`, and then the first `text-delta`. When the two reached the page apart, the text was drawn from its beginning, empty, in the wait's place, and its first words were handed to the renderer only when the pace allowed, 50 ms later ([ADR 0016](0016-answers-shown-as-markdown.md), revision "an arriving answer is drawn at most every 50 ms"). Meanwhile the answer was an article with nothing in it.

- **It showed as a flicker:** the wait line went, nothing stood there, then the words came. In a conversation longer than the screen, the conversation got 20 px shorter and then 24 px longer.
- **And it cost a reader their place.** Someone at the end who turned the wheel up a few pixels at that moment was moved up to the new end by the browser when the conversation got shorter. When it got longer again, Chromium put them back where the wheel had left them, by itself, a few frames later. The page took that for the reader scrolling down to the end, and followed the answer again, over the wheel they had just turned.

**How it was found.** The end-to-end test of the page following a long answer failed once in a run of the whole suite. It turns the wheel 6 px up, and waits for the button that leads back to the end. Run alone it then passed 60 times of 60, and the whole suite 17 times of 17, on the code before the step that was being checked and after it. Beside eight busy processes it failed 2 times in 30 on each. A probe then noted every wheel, every scroll, every move the page made itself and every frame around the wheel: the four runs of 32 in which the button never came all showed the conversation 20 px shorter for a few frames right after the wheel, and the reader back at their place when it was longer again. A second probe, frame by frame, found what got shorter: the answer's article, from the wait line's 20 px to nothing, and then to its first line.

- **The test turned its wheel at that moment by a mistake of its own:** it waited for the conversation to be longer than the screen "some seconds into the answer", and the question it asks is as long as the answer, so the wait was over when the question was on the page.

**What changed:**

- **A piece of text that has begun and has no words yet draws nothing** (`Answer` in `components/chat/message.tsx`), and neither does one of blank space alone. Until something of the answer is drawn, the answer goes on saying that it waits for the model. So its first words are the first thing drawn of them, at once, and the pace counts from there. A thought that has begun is drawn as before: it says "Thinking…" by itself.
- **A thought stays open until the text after it has words,** and folds away as they come, in the same draw. It folded when the text began: a moment with the folded thought alone, and nothing yet of the answer. The piece that can still be arriving is the last one that is drawn.
- **A move of the browser's own isn't the reader scrolling down** (`useFollow` in `components/chat/follow.ts`). When what is shown gets shorter and the browser moves the reader up to its new end, the hook keeps where they were. A scroll down that goes no further than that place, to within a pixel, with nothing done by the reader in between, is the browser putting them back, and the end isn't followed again for it. Whatever the reader does that scrolls, a wheel, a key, a finger, a scrollbar taken hold of, makes the next scroll theirs, and so does a scroll past that place.
- **The end-to-end test waits for the answer's own words,** a few hundred of them, before it looks and turns its wheel.

**Measured** on 2026-11-23, on the machine of this record's other measurements, on a stack of `make e2e` built from the code before and after:

| | Before | After |
|---|---|---|
| A frame found the answer empty between the wait line and its first words: Chromium, Firefox, WebKit, 12 runs each with nothing else running | 8, 2 and 5 runs, for up to 50 ms | 0, 0 and 0 |
| The same beside eight busy processes: 16 runs each before, 32 each after | 13, 2 and 6 runs, for up to 50 ms | 0, 0 and 0 |
| An answer that thinks first, 16 runs each beside eight busy processes: a frame found its thought folded with nothing yet of the answer | 10, 4 and 7 runs, for up to 50 ms | 0, 0 and 0 |
| The wheel turned 6 px up as the answer begins, beside eight busy processes, Chromium: runs in which the button to the newest message never came | 4 of 32 | 0 of 192: 64 with the first change alone, 128 with all of them |

- **With a real wheel and real keys, in each engine, the page follows as before:** left where they are after the wheel far up, followed again after the wheel back down to the end, left after 6 px up, followed again after the End key, and after the button.
- **No engine puts a reader back by itself in the ordinary case.** Made on purpose in each, a second after the wheel, and in Chromium also 40 ms after it: the conversation 30 px shorter for a few frames, and as long as before again. The reader stayed at the end they had been moved up to, in Chromium, Firefox and WebKit. What was recorded is a race in Chromium, within a few frames of the wheel, on a busy device.
- **The hook's rule is held by a replay of what was recorded,** with a page whose sizes the test makes up (`components/chat/follow.test.tsx`): the wait line's place is no longer empty, so the end-to-end test meets nothing that gets shorter at that moment.

**What it leaves:**

- **The wait line is 20 px high and a first line 24:** the conversation still gets 4 px longer when the first words come.
- **An answer that thought first still gets shorter as its first words come:** its thought folds away then, once, with the words in its place. A reader near the end is moved up by the browser as before, and the hook's rule holds for them too.
- **A reader the browser moved up to the end, and didn't put back, stays there,** and isn't followed: the button to the newest message comes once the answer has gone on for 48 px.
- **Seen on the way, and older than this:** WebKit reported "ResizeObserver loop completed with undelivered notifications" as an error of the page in 1 run of 144 before these changes and in 1 of 84 after them, with nothing else running. The revision "the page is laid out before its sizes are watched" ended the one at every page load; what brings this rare one about isn't known.

**Why now, and not at the start:** the wait line and the pace were built in different steps, and each was tested with the events that begin an answer arriving together, as they do in the recorded streams the component tests read. The empty answer lasted 50 ms; nobody looked for it. The test that met it had passed in every run until then.

### 2026-11-24: what an answer took comes a frame after its last words

P1's performance run set the page beside the one from before the line of what an answer took (revision "an answer says what it took"), back to back. One of the numbers the project holds itself to was no longer held, in one engine: while an answer of up to 4,000 words arrives at 300 words a second, no frame takes longer than 50 ms. In Safari's engine the frame in which such an answer ends took 37 to 54 ms, where it had taken 26 to 35.

- **What that frame holds.** When an answer ends, the page hands all of its text to the renderer once more, as markdown that is complete ([ADR 0016](0016-answers-shown-as-markdown.md), revision "an arriving answer is drawn at most every 50 ms"). Since the line, the line came onto the page in that same render, after the answer's article. With the line switched off and nothing else changed, the frame was as before; with the line drawn one frame later, too. Why the line's coming costs that engine what it does, at the end of a long answer and not of a short one, isn't known: under the test's driver the engine gives no account of where a frame's time went.
- **The line comes one frame later** (`useSettled` in `components/chat/settled.ts`, asked by `Took` in `components/chat/message.tsx`): for an answer that arrived on this page, once the frame with its last words has been painted (`afterPaint`). A stored answer's line is there from its first render: nothing of it arrived here.
- **The wait is kept where little is drawn.** `Took` draws the line and nothing else, so a frame later the line is drawn and the answer's words are not drawn again.
- **The notice of how the turn ended waits the same frame** (`components/chat/chat.tsx`). It stands under the line. Said with the answer's end as before, it would be there a frame before the line, and move down when the line came in above it.
- **Tests:** with the frames held, an answer that has ended has all of its words on the page and no line, and no notice, until a frame comes; a stored answer has its line with no frame at all (`components/chat/figures.test.tsx`). In a real browser, the first frame that finds the answer over finds no line yet (`e2e/figures.spec.ts`).

**Measured** in Safari's engine (WebKit 27.2), the frame in which an answer of 4,000 words at 300 words a second ends, on the machine of this record's other measurements:

| | Without the line | The line in the same frame | The line a frame later |
|---|---|---|---|
| The night of 2026-11-23, six runs a build, the build before the line against the one with it | 26 to 35 ms | 37 to 54 ms, three of six at 50 or more | |
| 2026-11-24, one build with a switch for the three, eight runs each in turn, the machine busy with other work | 26 to 49 ms, 40 in the middle | 38 to 53 ms, 47 in the middle | 23 to 45 ms, 37 in the middle |
| 2026-11-24, the committed page against this change, twelve runs each in turn, the machine busy with other work | | 43 to 63 ms, 50 in the middle, six over 50 | 31 to 54 ms, 41 in the middle, one over 50 |

In Chromium and Firefox no frame of that answer took longer than 19 ms with this change, in three runs each; the phase's run had found none over 34 ms without it.

**What it leaves:**

- **The frame in which a long answer ends still draws all of its words once more.** That is the 26 to 35 ms of the first row, and on a machine busy with other work it reached 49 ms with no line at all. The wait gives back what the line had added; it doesn't shorten that frame.
- **The line's own frame is the next one,** 16 ms later. What it costs there was not timed apart: no frame after the answer's end was longer than the one that ends it.
- **An answer that is not arriving when it first comes onto the page has its line in the frame that draws its words.** That is a stored answer; it would also be one whose whole stream had been read before the page drew any of it, which was not seen and not looked for. Either way it is the frame a stored conversation is drawn in, and no answer is arriving in it.
- **Tests that look for a notice that must not be there now look a moment after the answer's end,** since a notice would come a frame after it: the end-to-end tests through `chat.answered()`, which waits three frames, and one component test by a short wait.
- **Seen on the way: a click through the test's driver is not a person's click.** The same run found the list of conversations a quarter slower to put away under a long conversation than before the context meter (revision "the page says how full the model's window is"). It was the driver: to click a button it finds by its name, it reads a computed style of some two hundred elements, and with a container query on the page, as the meter's line has, each such read is a layout of the page. Clicked by its place on the screen, the list is put away in one frame of 17 ms under 300 exchanges, 50 at the most the first time, as before the meter. The page's own code reads no computed style, and has to keep it so in anything that runs often.

**Why now, and not at the start:** the step that added the line tested what it says, when, and where it stands. How long the frame takes in which a long answer ends was measured next at the phase's end, against the build before the line: that comparison is what the run is for.

### 2026-11-24: a conversation opens where its reader left it

A stored conversation opened at its end, always (revision "a long conversation opens newest first"). A reader who had gone up to an older message and then left the conversation, for another one, for the account's place, or with Back, came back to its end and had to find the message again. Now they come back to the message, at the same place in the window.

- **The place is a block of a message, and how far into it the window began** (`Spot` in `lib/chat/places.ts`): the id of the message at the top of the window, the way from its `article` down to the block that crossed the window's top edge, a child's index at each of four levels at the most, and how far that edge was below the block's top. Not a position of the element that scrolls, which another window's width or messages that came meanwhile would change. And not an offset from the message's top, which was built first: what is above the window inside a message is not the same height when the conversation is drawn anew. Measured, a message 984 px high when its reader left it 595 px in was 850 px high when they came back, and they were 134 px from where they had been, in all three browsers. That was a block of code drawn as a placeholder while it is off the screen, which is ended at its root ([ADR 0016](0016-answers-shown-as-markdown.md), revision "a block of code has its real height from the first"); a diagram that is drawn later, or a message shown as written until the renderer is there, would do the same.
- **Kept in the page's memory,** for whoever has the session (`session.holder`) and for each conversation: the 100 conversations most recently left, and none of them once the session is another one's. Not in the browser's storage: a reload opens a conversation at its end, as before.
- **A reader at the end has no place.** While the end is followed nothing is kept for the conversation, and what was kept is forgotten: it opens at its end, exactly as it did.
- **Read by the hook that follows the end** (`useFollow`, `remember`): after a scroll of the reader's, at most once a frame, and when the conversation leaves the page, in the cleanup of a layout effect, which React runs while the elements are still on the page. Never for a move of the page's own. The message and the block are found by halves, a few reads of the layout however long the conversation or the answer.
- **Restored before the first paint** (`at`), in the layout effect that otherwise goes to the end: down the place's way as far as it leads to something that is drawn now. Where it leads into something that isn't, as into a thought the reader had opened, which is folded when it is drawn anew, the window's top goes to the deepest element that is drawn, no further than its end.
- **Twenty messages around the place are drawn at once** (`components/chat/chat.tsx`): the 5 before the place's message and 15 from it on, held to the conversation's two ends. Twenty is what the opening's frames were measured with. When those from the place on don't fill the window, the next step below is drawn before the paint, until the place is reached.
- **The rest comes in steps of 20, in both directions, the nearest first, below and above in turn.** Above the place as before: drawn out of sight, shown while the reader is still, the reader kept where they were. Below it a step is shown as soon as it is drawn: nothing above the reader changes by it.
- **While messages are still held back below, the end of what is shown is not the conversation's end.** A reader who goes down to it is not taken to follow the end, the button to the newest message stays, and what stands at a conversation's end, the line that waits for the model and the notices, is not drawn yet. Whatever needs the end draws all that is held back below first, at once: a question that is sent, that button, an answer the page reads along with. The page never shows a message with one missing before it.
- **A message's `article` carries its id** (`data-message-id`), by which a place finds it again. An attribute: the article's text is still the message's words and nothing else.
- **Tests:** the rules of the place, in a page whose sizes the test makes up (`components/chat/follow.test.tsx`, `components/chat/newest-first.test.tsx`, `lib/chat/places.test.ts`); and in a real browser, a loop inside the page that looks at every frame from the first that shows the conversation (`e2e/newest-first.spec.ts`, `e2e/code.spec.ts`): opened from the list, by Back and by its address, the place's message stands where it stood, to within 2 px.

**Measured** on 2026-11-24, on the machine of this record's other measurements, which was busy with other work, on a production build with the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2. Conversations of exchanges of 110 to 260 words with headings, lists, code and tables were gone up through with the wheel, left for another conversation, and come back to through the list, by a click on the row's place on the screen:

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| The block the reader had at the window's top, at the first frame back and at every frame until they acted: 60 and 100 exchanges left halfway up, 12 returns | where it stood, to the pixel | the same | the same |
| The same with the place inside a block of code, 5 returns | to the pixel | the same | the same |
| The same in 300 exchanges, left halfway up and near the top, 7 returns | to the pixel | the same | the same |
| The longest frame while the rest came in, 100 exchanges | 16.8 ms | 42 to 51 ms | 22 to 57 ms |
| The same, 300 exchanges | 16.8 to 33 ms | 50 to 59 ms, and 107 ms once in seven | 26 to 55 ms, and 98 ms once in seven |
| Until all of it was shown, 100 and 300 exchanges | 183 to 301 ms, 567 to 767 ms | 257 to 416 ms, 833 to 1,276 ms | 297 to 452 ms, 1,263 to 1,431 ms |
| A wheel notch turned at a random moment of the first 400 ms: kept | 28 of 28 | 28 of 28 | 17 of 28 |
| A conversation left at its end, 100 exchanges: the longest frame as it opened at its end again | 16.8 ms | 42 ms | 29 to 36 ms |
| 300 exchanges gone up through with the wheel, 60 notches: the longest frame, before this change and after | 17 to 33 ms, 17 ms | 10 ms, 15 to 18 ms | 103 to 131 ms, 117 to 132 ms |

- **A place inside a thought the reader had opened,** in all three: back at the folded thought, its end at the window's top, with nothing drawn below that the window didn't need.
- **WebKit's wheel:** the page before this change, opened at its end and tried the same way, kept 5 notches of 14. It is the loss the revision "a long conversation opens newest first" left in that engine, no more of it.

**What it leaves:**

- **Going to the newest message right after coming back far up a very long conversation stops the page.** With 558 to 580 of 600 messages still held back below, the button drew them at once: one frame of 400 to 417 ms in Chromium, and 1.7 to 1.9 s at a quarter of the CPU's speed. So does a question sent in that moment. It is the uninterrupted drawing that "newest first" ended for opening, kept here for the one case where the reader asks for the end before it is there: about a second after the return in 300 exchanges, a third of one in 100. Filling in behind and going to the end when it is there would never stop the page, and would get there later.
- **A reload opens at the end,** and so does the same conversation in another window: the places are one page's.
- **In a window of another width the place is the same block,** and not the same line of it: the offset is in pixels.
- **A frame of over 100 ms while 600 messages are scrolled through in WebKit** was there before and is there after, once in 60 notches. Its cause is not known.

**Why now, and not at the start:** it was asked for on 2026-11-24, by the maintainer, as a reader of long conversations. The step also found what the measuring of "newest first" had not looked for: a block of code that changes its height when it comes near the window, which ADR 0016's revision of the same day ends.

### 2026-11-24: fewer messages at once, the end without a wait, the place kept over a reload

The revision before this one left two things: going to the newest message right after coming back far up a very long conversation stopped the page, and a reload opened a conversation at its end. The maintainer asked for both to be ended, and whether 20 was the right number of messages to draw at once: it had been given as an example.

- **Ten messages are drawn at once, and more only while they don't fill the window.** Twenty had one reason: 20 messages of one line still fill a window, which 10 may not. Measured on a build whose numbers a probe could set, a conversation of 100 exchanges come back to at a place, five returns a setting, the middle one:

    | Drawn at once | The first frame after the press, WebKit | Firefox | Chromium | The longest frame after it, Chromium at a quarter of the CPU's speed |
    |---|---|---|---|---|
    | 8 | 59 ms | 62 ms | 58 ms | 34 ms |
    | 12 | 66 ms | 62 ms | 56 ms | 67 ms |
    | 20 | 82 ms | 88 ms | 57 ms | 117 ms |
    | 30 | 97 ms | 83 ms | 53 ms | 117 ms |
    | 40 | 107 ms | 83 ms | 41 ms | 183 ms |

    So a conversation opened at its end draws its newest 10 (`DRAWN_FIRST`), and one opened at a place the 2 before the place's message and 8 from it on (`DRAWN_BEFORE_PLACE`). And the reason for 20 is now the rule itself: before the first paint, while what is shown is no higher than the window and messages are held back, the next step is shown at once (`useFollow`). At the end that is the step above (`showAbove`), the reader at the end throughout. At a place it is the step below, while the reader is short of the place or the window isn't filled, and a step above only for a window that isn't filled once nothing is held back below.

- **The steps behind stay at 20.** In 300 exchanges come back to at a place, three returns a setting, steps of 10 brought the whole conversation later in every engine, by a third in Chromium at a quarter of the CPU's speed (6.5 to 6.8 s where 20 took 4.8 to 4.9 s). Steps of 40 brought it 0.8 s sooner there, a little sooner in WebKit and no sooner in Firefox, with no frame longer. Three returns a setting don't tell 20 from 40 with any certainty, and a conversation that is whole sooner behind its first screen is nothing its reader sees: 20 stays.
- **Short of the place for lack of room below it, nothing above is drawn.** As it was built first, a reader held short asked for the step above when none was left below. What is above the place changes nothing of the room below it, so every step was drawn before the first paint: 300 exchanges left 480 px above their end and come back to in a window 500 px taller, as when a draft made the box higher when they left, were all 600 messages in one frame of 517 ms in Chromium and 782 ms in WebKit. The review found it and the measuring confirmed it. Now the step drawn at once is all that frame holds, and the reader is as near the place as the page lets them.
- **Asking for the end is opening at the end** (`toTheEnd` in `components/chat/chat.tsx`). The button to the newest message, and a question that is sent, show the conversation's last step at once, with as many before it as fill the window, the reader at the end and the end followed. Everything else comes in above, a step at a time while the reader is still, the nearest first, as a conversation's older messages do. What was shown around the place is out of sight again and keeps its elements: when its turn comes it is shown, not drawn anew.
- **What comes after the stored messages waits for the end:** an answer the page reads along with, what a later look at the conversation brought. It is drawn after the last stored message once the steps shown reach it, and forces nothing. A reader who came back to a place far up while an answer is written at the end stays at their place; the page reads along meanwhile, and Stop is there.
- **What is shown is one run of the steps, and every update of it is worked out from the state it is applied to.** The page keeps which steps are drawn (`drawn`) and which run of them is shown (`from`, `to`). A step is only ever added, `to` only goes down the conversation, and `from` only up it, but for the reader's own decision in `toTheEnd`. A value taken from the render is not enough. A step drawn in a transition decides the next one in an effect that may run only when the reader has already pressed the button, and its update then comes after the button's. Measured in Firefox, as it was built first: 2 presses of 31 left no message on the page, for 676 ms in the one whose frames were kept. The page before this change had the same order to lose, in its own form: 1 press of 42 took 236 of 298 messages off the page again 58 ms after it had shown them, and brought them back over a third of a second, the reader up to 28,592 px from the end meanwhile.
- **The places are kept for the tab,** in its `sessionStorage`, one entry (`actio.places`): the account whose they are, and for each conversation the place, which is ids, a path and an offset, nothing a message says.
    - **Written when the page is left** (`pagehide`), not at a scroll: the page's memory is the truth while the page lives. **Read once,** at the first ask for someone who has a session, and again when the page comes back from the browser's back/forward cache, since a newer page of the same tab may have written meanwhile.
    - **For the same account only.** A session's holder counts the page's sessions, and starts again after a reload, so the entry names the account (`accountOf` in `lib/session.ts`). The page says whose places they are whenever the session changes hands (`holdPlacesFor`, from `ChatApp`): the last session's go at once, from the tab too, and not when a conversation next asks for one.
    - **Nothing in it is believed without looking.** Storage that the browser refuses, an entry that isn't JSON, or one of another shape, is as if there were none.
    - **Another tab has its own,** and opens the conversation at its end. So does a reader who left it at its end, after a reload too.
- **Tests:** in a page whose sizes the test makes up (`components/chat/newest-first.test.tsx`, `components/chat/follow.test.tsx`), the module's own (`lib/chat/places.test.ts`), and in a real browser the reload and the second tab (`e2e/newest-first.spec.ts`). The press that comes before a step's effect is made on purpose there: from a `MutationObserver`, which runs right after a commit's changes to the page and before that commit's effects.

**Measured** on 2026-11-24, as in the revision before: a production build with the fake model, Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2, the page before this change and after it within the same hour, conversations of exchanges of 110 to 260 words unless said otherwise.

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| Back at a place in 100 exchanges, 5 returns: off the place at the first frame and at every frame until the reader acted | 0 px | 0 px | 0 px |
| The same with the place inside a block of code, 3 returns | 0 px | 0 px | 0 px |
| From the press to the first frame back, the middle of five, before and after | 42 ms, 54 ms | 79 ms, 69 ms | 88 ms, 73 ms |
| The same for a conversation opened at its end | 52 ms, 53 ms | 72 ms, 63 ms | 71 ms, 62 ms |
| The longest frame while the rest came in, at a place and at the end | 16.8 ms | 42 to 50 ms | 23 to 42 ms |
| 40 exchanges of one line in a window 1,500 px high, opened at its end, 4 openings: at the first frame | 30 messages or more, the window filled | the same | the same |
| The button with 580 to 590 of 600 messages not shown: the longest frame, before | 400 to 433 ms | 592 to 608 ms | 649 to 685 ms |
| The same, after | 17 to 33 ms | 43 to 50 ms | 33 ms |
| The end on the page after the press, and all of the conversation | 11 to 14 ms, 0.83 to 0.89 s | 40 to 50 ms, 1.13 to 1.17 s | 27 to 38 ms, 1.22 to 1.25 s |
| Back 480 px above the end in a window 500 px taller: messages at the first frame, and the longest frame | 10, 17 ms | 10, 43 ms | 10, 33 ms |
| Loaded again at a place, 4 times: off the place at the first frame and at every frame | 0 px | 0 px | 0 px |
| A second tab, and loaded again after going to the end | at the end | at the end | at the end |
| Back at a place near the top while an answer is written at the end: off the place; the longest frame; the answer on the page after | 0 px; 17 ms; 0.17 to 0.20 s | 0 px; 42 to 50 ms; 0.26 to 0.27 s | 0 px; 24 to 25 ms; 0.36 to 0.37 s |
| A wheel notch turned at a random moment of the first 400 ms: kept, before and after | 5 of 5, 8 of 8 | 5 of 5, 8 of 8 | 2 of 5, 8 of 8 |

- **At a quarter of the CPU's speed,** in Chromium: the longest frame while a conversation of 100 exchanges came in was 67 ms before and 33 to 50 ms after at a place, and 33 to 67 ms before and 33 to 50 ms after at the end. The button took one frame of 1.7 to 1.9 s before, and 83 to 100 ms after.
- **The run that was emptied:** after the change to the updates, 36 presses in Firefox, none.
- **WebKit's wheel:** the loss of a notch turned while a conversation fills in is not ended by this. The build before this revision's last fixes kept 4 of 5.
- **An answer written fast at the end,** 250 words a second, held nothing back: the steps came in as quickly beside it, at full speed and at a quarter.

**What it leaves:**

- **After the button, the conversation is whole later.** The reader is at the end after 11 to 50 ms where it took 0.4 to 0.7 s, and the rest is in above them after 0.8 to 1.3 s where everything was in after 0.5 to 0.8 s. They see none of that unless they go up at once.
- **A reader who turns the wheel without any pause gets no older messages until they pause.** Older messages are shown only while the reader is still, 150 ms without a notch (revision "a long conversation opens newest first"), and a notch turned at the top edge of what is shown counts as one. That was so before. With 10 at once the edge is nearer: a wheel turned from the first frame on, 600 px a notch and a notch every 16 ms, far faster than a hand, met it after about 0.4 s in Firefox and WebKit where it took 0.6 to 0.8 s, and stood there until it paused, in both builds. Turned in bursts with 220 ms between them, it stood there once, for 150 to 170 ms, in Firefox and WebKit, and never in Chromium. Counting a reader at that edge as still would end it, and was not tried: what Safari does there with a trackpad, whose scroll bounces at an edge, can't be seen in these engines' test builds.
- **The places are a tab's:** not another tab's, another window's or another device's, and none in a browser that refuses its storage, where they last as long as the page.
- **In a window of another width the place is the same block,** and not the same line of it, as before.

**Why now, and not at the start:** each was left by the revision before, named there, and asked for the same day. The order of a transition's update and an urgent one was found by measuring a press many times over, in the engine where it showed: one try in fifteen is no try in three.

### 2026-11-24: nothing is added after an element that holds much

P1's performance run left one figure outside its number and unexplained: 600 messages are to be scrolled without a frame over 50 ms, and in Safari's engine one frame took 126 ms, 114 at the run before (`docs/performance.md`). That page says what a run finds is fixed before the next phase starts, so it was looked into before Phase 2. It is the frame the revision "a conversation opens where its reader left it" left with the words "its cause is not known".

- **Which frame it was.** Always the same one: the frame after the first turn of the wheel away from the conversation's end. On the committed page it took 119 to 172 ms in twenty tries of the run's own probe, and the page's own script was 8 to 12 ms of it in the sixteen tries that timed it: every way the page's script is called (frames, timers, messages, listeners, observers) was timed inside the page, and the rest was the engine's. The run's probe turns the wheel forty times without a pause, 300 ms after the conversation has opened. A reader's wheel, turned in bursts on a page left alone for three seconds, met the same frame (140 to 154 ms), and so did the way back: the frame in which the reader is at the end again took 111 to 133 ms, and the one after a press of the button to the newest message 119 to 134 ms. Left alone, the page had no frame over 23 ms.
- **What the page did in it.** It added one element: the button that leads to the newest message, which was drawn only while the reader was away from the end, after the element that scrolls, as the last element in their parent. On the way back it took the button away.
- **What that costs that engine.** Made by hand on the page at rest, five times for each figure here, the same addition took 100 to 138 ms of style and 8 to 11 ms of layout, read by asking for a computed style and then for a size right after it; taking the button away again took the same. Added before the element that scrolls, or on the body, or into an element that was already there, or already there and only displayed: no style at all, and 0 to 2 ms of layout. With 200 messages in place of 600 the addition took 32 to 36 ms of style. In Chromium and Firefox, with the 600, it took no style and 0 to 3 ms of layout.
- **Why.** WebKit works out anew the style of everything inside an element when that element stops being the last one in its parent, or becomes it, if a rule that asks whether an element is the last child was tried on it (`checkForSiblingStyleChanges` in WebKit's `Source/WebCore/style/ChildChangeInvalidation.cpp`, read on 2026-11-24). Which rules those are here was found by taking them out of the stylesheet on the page: without the ten rules Tailwind writes for its `space-*` and `divide-*` utilities, each of the form `:where(.space-y-3 > :not(:last-child))`, the addition cost 0 ms; without the four of the form `x > :last-child` and with those ten left in, 101 to 106 ms, as before. The element that scrolls holds the whole conversation, 22,000 elements for 600 messages.
- **The button is on the page from the conversation's first render** (`components/chat/chat.tsx`), and `hidden` until the reader is away from the end: not displayed, out of the keyboard's reach and unsaid by a screen reader, as when it wasn't there. It is still the last element in its parent, so the element that scrolls never is.
- **The same was found in two more places, by asking where else something is added after an element that holds much,** and both are ended by one element. A question asked after a stored answer of 1,500 lines of code, 16,800 elements, cost one frame of 128 to 219 ms in seven tries: the question is added after the step that holds the answer, which was the log's last element. And under an answer of that length that arrives on the page, the line of what it took, added after it a frame after its last words, cost one frame of 103 to 124 ms, in five tries of six (in the sixth it fell into the frame before). For an answer of 4,000 words the same addition is 12 ms, made by hand: likely what the revision "what an answer took comes a frame after its last words" met in that frame, 37 to 54 ms where it had been 26 to 35, and could not explain. The log now ends with an element that is never displayed, there from the first render: whatever the conversation gets, a question, an answer, the line under it, the waiting line, a notice, comes before it, so nothing in the log stops being its last element, or becomes it.
- **Not chosen:**
    - the button before the element that scrolls. That costs nothing either, but the keyboard would reach the button before the conversation, and the element that scrolls would be the last one again, for whatever is added next;
    - taking the rules out. The app's own seven `space-y-*` could become gaps, but four of the ten are asked for by the markdown library's own classes (`divide-y`, `divide-border`, `space-y-4`, `space-x-2`), so the rules would stay in the stylesheet;
    - `contain` on the element that scrolls or on the log. Measured, it changes nothing: 106 to 118 ms of style.
- **Tests:** in `components/chat/newest-first.test.tsx`, the button is in the page from the first, not displayed at the end, the same element once the reader is away, and nothing is added to the parent of the element that scrolls, or taken from it, as the reader leaves the end and comes back; the log of a stored conversation and of a new one ends with an element that is not displayed, and a question, its answer and the line under it are all added before something, never as the log's last; and the log ends with that element at every change of the page while a conversation opens at its reader's place, with messages still held back below. In a real browser, neither element is displayed on the built page, whose stylesheet is what decides that (`e2e/scrolling.spec.ts`). What it costs shows in that engine alone, which no test here runs. The performance run's scroll of a long conversation measures the button's part, as it did; the two other places were measured by this revision's own probes, and are no scenario of the run yet.

**Measured** in Safari's engine (WebKit 27.2) on the scratch stack with the fake model, the committed page and this change back to back the same hour, twice each, on the machine of this record's other measurements, busy with other work (load 4 to 9). The longest frame, in a conversation of 300 exchanges unless it says otherwise:

| | The committed page | With this change |
|---|---|---|
| The run's probe: forty turns of the wheel up from the end, 300 ms after it opened | 119 to 172 ms in twenty tries, 135 in the middle | 18 to 24 ms in twelve |
| The same on a page left alone for 3 s first, eight tries | 136 to 166 ms | 18 to 22 ms |
| A reader's wheel: bursts of four turns, a third of a second apart, four tries | 140 to 154 ms | 21 to 25 ms |
| Back down to the end, eight tries | 111 to 133 ms | 18 to 21 ms |
| The button to the newest message pressed, eight tries | 119 to 134 ms | 24 to 37 ms |
| The page left alone, four tries | 20 to 23 ms | 19 to 24 ms |
| The run's probe on 100 exchanges, four tries | 42 to 47 ms | 18 ms |
| All the way to the top, 414,824 px, three tries | | 19 to 29 ms |
| A question asked after a stored answer of 1,500 lines of code, four tries, a conversation of its own for each | 128 to 175 ms | 21 to 32 ms |
| The same asked again and again in one conversation, while the answer was still in the step the log ends with | 131 to 219 ms in three | 20 ms in one |
| The line under an arriving answer of 1,500 lines of code: the longest frame once the answer was over, six tries | 103 to 124 ms in five | 18 to 41 ms |

- **Chromium and Firefox** had no such frame, before or after: 16.8 ms in Chromium in every try of the wheel, the way back and the button, on both pages, and with this change also all the way to the top and asking after the long answer; 8 to 18 ms in Firefox, but for the frames of the next point.
- **Firefox stops for 83 to 108 ms now and then,** with 0 to 1 ms of the page's script in the frame and nothing changed on the page in it: in three of nine tries on the committed page, in four of twelve with this change, one of them on the way to the top, and in one of eight on a page that was left alone, about five seconds after the conversation was whole, or about one. That is why it is taken for that engine's own and not for this fault. It is over the 50 ms the page holds itself to, and not ended by this.
- **The conversation is as high as it was,** 414,824 px: an element that is not displayed takes no room, and the log's gap doesn't follow it.

**What it leaves:**

- **Inside an answer the same holds, and is the markdown library's to draw.** As an arriving answer of 1,500 lines of code ends, one frame takes 131 to 264 ms in Safari's engine, on the committed page (131 to 229, six tries) and with this change (174 to 264, six tries) alike. In the one try that noted where each element was added, a paragraph was added in that frame after the block of code, 15,900 elements, which had been the last element of the answer's markdown. Made by hand on a stored answer of that kind, five times, a paragraph added after the block costs 93 to 102 ms of style, and as much when it is taken away; what else the frame holds was not taken apart. The elements are the library's, and its own rule gives the last one no margin below, so an element of ours can't stand after them. An answer that long is outside the numbers the page is held to, which end at 4,000 words.
- **The list of conversations has the same shape, at a tenth of the cost.** The button that shows older conversations stands after the list, and goes when the last page is read. Made by hand with 300 conversations in the list, 3,600 elements: 9 to 12 ms of style, once. It is left as it is. In an answer, the first words are added after a thought: a thought shares its answer's limit of tokens, so by the 12 ms of an answer of 4,000 words it is a few milliseconds at the most, which is worked out and was not measured.
- **A stored answer's line is in its step, not at the log's end.** It is there from the answer's first render, so nothing is added after the answer later. Made by hand, taking the line away from under a stored answer of 1,500 lines and putting it back still costs 94 to 99 ms each.
- **Two more places would cost the same, and nothing is added there today:** after `main`, and after the row that holds the list and `main` (105 to 118 ms each, by hand, with 600 messages on the page). What comes and goes in that row, the list and what closes it, stands before `main`. Something new there is put on the page from the first, as the button is.
- **The run's figure was named for more than it measured.** "600 messages scrolled through" was forty turns of 500 px up from the end, 20,000 px of 414,824. All the way to the top was measured for this revision, with the change alone.

**Why now, and not at the start:** the frame was in three runs' figures, 107, 114 and 126 ms, as the longest frame of a scenario named scrolling, and the page on performance wrote it down as known and not yet looked into. The probe gave the longest frame and not which one it was, so it read as the engine being slow at scrolling a long page, which nothing in the page could mend. A probe that says where a frame falls, what the page's script took of it and what was added in it showed in its first run that it was one frame, and the page's doing.

### 2026-11-25: the page says which model answered

A turn's record now names the model that wrote its answer, which may be one asked in the place of the one asked ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a turn says which model answered, and the page says so", which has the reasons, the options and the tests). Three things of this record's changed with it:

- **what an answer took** (revision "an answer says what it took") has one more item, last: "answered by" and that model's title, when it isn't the model asked, once the models are read;
- **the line under the box** (revision "the page says how full the model's window is") says a figure over the window of the model that counted it: the model that answers, or one that stands in for it. Any other model's figure says nothing, as before;
- **a turn whose stand-in filled its own window** (revision "the page says which limit an answer reached") is said in words of its own, and offers another try: the model asked may answer it.

### 2026-11-26: an answer that waits its turn says behind how many answers

Until something of an answer is drawn, the page says "Waiting for the model…" (revision "an answer waits for the model until it has words"), also for an answer that waits at its model's gate behind others ([ADR 0023](0023-answers-that-wait-their-turn.md)). Its stream now says behind how many, and the page says it in that line: "Waiting behind 2 other answers…", and "Waiting for the model…" again once its turn has come, until its first words. The number is read from the answer's message alone (`waitsBehind` in `lib/chat/waits.ts`), and the page keeps nothing of it. The line is the same `role="status"` element, whose words change: a screen reader is told of each change, which comes when an answer ends, or somebody comes or leaves, and never by the clock. It is no countdown, and no `role="timer"`. Nothing else of the page moves: the line was there already. The reasons, the options and the tests are in ADR 0023's revision "a turn says that it waits, and behind how many answers".

### 2026-11-27: an answer says which model wrote it, where there is a choice

Since the reader chooses the model that answers ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)), two answers of one conversation can be two models' own. What an answer took (revision "an answer says what it took", and revision "the page says which model answered") now ends, once the models are read, with the model that wrote it, wherever a reader could take it for another's: "answered by" and its title, with "in place of" and the asked model's title when another model than the one asked wrote it. Only the asked model's own answer, where that model is the one on offer, says nothing of it, as before: on an installation of one model, that model's own answers read as they did. A turn whose record names no model says nothing of it either. An item wider than the line, as a long title can make it in a narrow window, shrinks to the line and folds its words, inside a word if need be, so that the conversation never scrolls sideways; one that fits goes to the next row whole, as before. The reasons, the options and the tests are in ADR 0032's revision "an answer says which model wrote it, where there is a choice".

### 2026-11-27: the keyboard's place is never asked of an element around it

The performance run after the model picker ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)), the first inside Phase 2, measured the picker's menu key by key under a long conversation: every key in a menu moves the keyboard, and nothing on the page had done that beside 600 messages. In Safari's engine the menu's keys took frames of 44 to 69 ms at that run, 53 to 68 walking it with the arrow keys, 44 to 65 shutting it and 51 to 69 choosing from it, where the page holds itself to 50 (`docs/performance.md`). That page says what a run finds is fixed before the next phase starts, and this was looked into at once.

- **What it was.** Not the menu. Any move of the keyboard from one control to another, anywhere on the page: Tab from the box to the switch beside it, an arrow key in the menu or in the choice of light or dark, a press on a button that then has the keyboard, and the page's own putting of the keyboard on the box. And on the page of Phase 1's end as on today's: the menu is only the first control whose every key is such a move.
- **What it costs that engine.** Made by hand on the page at rest under 600 messages, 22,733 elements: the keyboard put on one control and then on the other by `focus()`, sixteen moves for each pair of controls, each followed by a computed style read, which is the style pass, and a size read, the layout. The middle of the sixteen was 21 to 27 ms of style across five pairs (the box and the switch, the box and the menu's button, two rows of the list of conversations, two of the choices light and dark, the box and a row), and 14 ms for the keyboard put on the box from nowhere or taken off it, half a move. Layout took 0 to 2 ms. The cost goes with what the page holds: 8 to 10 ms a move under 200 messages, 7,751 elements, and 1 to 2 ms under 8 messages. In Chromium the same moves took 0.5 to 0.9 ms under the 600, and 1 ms in Firefox for all but one pair (below).
- **Which rules.** Found by taking rules out of the stylesheet on the page and having every style worked out anew. Without the ten rules that ask what an element holds, `:has()`: as before. Without two more: 0 to 1 ms. The two are a row's, in the list of conversations (`components/sidebar/row.tsx`, since the list got its buttons on 2026-11-14): `group-focus-within:pr-16` on its link and `group-focus-within:opacity-100` on the element that holds its two buttons, which show the buttons, and make room for them, while the keyboard is in the row. In the stylesheet they read `:is(:where(.group):focus-within .group-focus-within\:pr-16)`.
- **Why those two cost every move.** `:focus-within` is true of every element around the control that has the keyboard, up to the page's root. What that engine does with it at a move was not read in its source, only measured. A move between two neighbouring rows of the list cost as much as one across the page, and the keyboard only taken off the box half as much. And one form of a rule after another was put in the two rules' place on the page:

    | The row's two rules, written as | Style a move, the middle of sixteen across four pairs of controls |
    |---|---|
    | Tailwind writes `group-focus-within:`, `:is(:where(.group):focus-within .x)` | 21 to 28 ms |
    | the same for a class that no element has | 22 to 29 ms |
    | `:where(.group):focus-within .x`, without the `:is()` | 23 to 28 ms |
    | Tailwind writes `in-focus-within:`, `:where(:focus-within) .x` | 21 to 26 ms |
    | Tailwind writes `group-has-focus-within:`, `:is(:where(.group):has(:focus-within) .x)` | 44 to 49 ms |
    | Tailwind writes `group-has-focus:` and `group-has-[:focus]:`, `:is(:where(.group):has(:focus) .x)` | 6 to 7 ms |
    | the same for a class that no element has, and Tailwind's `peer-has-focus:` | 6 ms |
    | `:is(.group:has(:focus) .x)`, without the `:where()` | 7 ms |
    | `.group:focus-within .x`, the group named by its class alone, and the same inside `:is()` | 0 or 1 ms |
    | `.group:has(:focus) .x`, and `:where(.group):has(:focus) .x` | 0 or 1 ms |
    | a parent's, for its own children: `:where(.group):focus-within > .x` | 0 or 1 ms |
    | a neighbour's, as Tailwind writes `peer-focus-within:` and `peer-focus:` | 0 or 1 ms |
    | the element's own: `.x:focus`, `.x:focus-within`, `.x:has(~ .y:focus-within)` | 0 or 1 ms |
    | none of them | 0 or 1 ms |

    So a rule costs whether or not any element is styled by it, and what costs is how Tailwind spells an element around: the group's class inside `:where()` for `:focus-within`, and the whole selector inside `:is()` for a `:has()` with `:focus` in it. The form the run had tried by hand and found free, `.group:has(:focus) .x`, is not what Tailwind writes for `group-has-focus:`, which costs 6 to 7.

- **A row now says where the keyboard is by its own pieces.** Its link makes room for the buttons while the keyboard is on it (`focus:pr-16`) or on one of the buttons after it (`has-[~div:focus-within]:pr-16`), and the buttons show while the keyboard is on one of them (`focus-within:opacity-100`) or on the link before them (`peer-focus:opacity-100`). Each is the styled element's own state, or its neighbour's `:focus`, which changes for the one element the keyboard is on. The row looks as it did in every state looked at (below).
- **A class is not spelled whole in any file of the app's, when its rule is not wanted.** Tailwind writes a rule for every class it finds in a file under `apps/web`, a comment or a test included. The new check found that on its first run: two of the classes it refuses were named whole in its own comments, their rules were in the built stylesheet, and that page cost 6 to 7 ms a move again, with no element styled by either. The check's file now names a variant without what it would style, and spells a class whole only as its selector.
- **Not chosen:**
    - `group-has-focus:`, the shortest change, two classes for two. 6 to 7 ms a move as Tailwind writes it, a quarter of the fault left in;
    - a variant written by hand that names the row by its class alone, `[.group:focus-within_&]:`. It costs nothing, and rests on which of two spellings of one question that engine happens to read cheaply: nothing in the stylesheet would say why one `group` is spelled otherwise than every other;
    - the page keeping, in its own state, which row the keyboard is in. Every move in the list would draw two rows again for what a stylesheet can say;
    - the buttons always shown, and room for them always kept. Every title in the list would lose 52 px of its width for it;
    - leaving out the files that are no part of the page from what Tailwind reads (`@source not`). It would have kept the check's own comments out of the stylesheet, and a class named in a component's comment would still be in it. The check holds both.
- **The pointer's place is still asked of the row,** by `group-hover:`, three times, and once by a class of the markdown library's own. `:hover` changes only on what the pointer enters and leaves. Measured below: one frame of 18 to 27 ms as the pointer crosses between the list and the conversation, and 18 to 24 ms between two rows, where each is 18 to 19 ms without those four rules; nothing between two messages. It is left: the frame is within its number, and one of the four rules isn't the app's to take out.
- **Tests,** in `e2e/keyboard.spec.ts`, since only the built stylesheet decides either:
    - a row that isn't the conversation on the page shows its buttons, and its link makes room for them, with the keyboard on its link, on Rename and on Delete, by Tab and back by Shift+Tab, and neither with the keyboard on the box or on the row before it, while the row of the conversation on the page shows its buttons throughout;
    - no rule of the built stylesheet, read once an answer is on the page, asks an element other than the one it styles whether the keyboard is inside it, by `:focus-within` or by a `:has()` with `:focus` in it. What the styled element is asked itself is let through, and so is the last element that a `:has()` of its own names, as in the link's `has-[~div:focus-within]:`. The stylesheet holds the classes Tailwind found in the app and in the markdown library, so a class of the library's is held to it too. The check reads a selector element by element, and what an element holds in brackets as selectors again. It is stricter than the measurement: it refuses a neighbour's `:focus-within`, a parent's for its children and the group named by its class alone, which cost nothing, and a `:has()` that asks an element inside the styled one for one further in, which was not measured. To let one of the four through, the check is changed on purpose, with the form's figure in that engine under a long conversation. Before it reads the page, the test holds the check itself to twelve selectors it has to refuse and fifteen it has to let through, most of them as Tailwind writes them. After it, the test puts four rules of its own on the page, plain, inside a media query and a layer, and nested in another rule, and the reading has to find the three that ask an element around;
    - what a rule costs shows in that engine alone, which no test here runs. A move of the keyboard, and the menu's keys, under a long conversation are a scenario of the performance run from now on, with a number (`docs/performance.md`).

**Measured** in Safari's engine (WebKit 27.2) on a MacBook Pro (M1 Pro, 16 GB), 2026-11-27, on the scratch stack with the fake model under seven names, in a stored conversation of 300 exchanges, 600 messages. The committed page (`25baaa5`) and this change were swapped back to back, two rounds each, on a machine doing other work (load 2.7 to 3.9). By real keys, four tries a round, eight for each figure: the longest frame of each try's window, and for the arrow keys the time from each key to the paint after it:

| | The committed page | With this change |
|---|---|---|
| Option+Tab three times on from the box and three times back, 150 ms apart | 52 to 62 ms | 18 to 26 ms |
| the same: the longest time from a key going down to the paint after it | 51 ms | 18 ms |
| The menu of models opened by a press on its button | 22 to 50 ms | 19 to 25 ms |
| The menu shut by Escape | 35 to 71 ms | 18 to 24 ms |
| Six presses of ArrowDown in the open menu, 120 ms apart | 49 to 66 ms | 18 to 20 ms |
| the same: from each of the 48 keys to its paint | 28 to 53 ms | 2 to 19 ms |
| Another model chosen with Enter | 36 to 68 ms | 18 to 25 ms |
| The first model chosen again | 40 to 64 ms | 18 to 27 ms |
| By hand, the middle of sixteen moves for each of five pairs of controls | 21 to 27 ms of style | 0 or 1 ms |
| By hand, the keyboard put on the box or taken off it | 14 ms | 0 ms |

- **The tree as committed,** which has the same change of classes and this revision's tests, was measured once more, four tries, on the machine busier still (load 6 to 8): the longest frame 18 to 26 ms over the six kinds of real keys above, an arrow key to its paint 2 to 19 ms, and by hand 0 or 1 ms a move. Its stylesheet has 691 rules, none nested in another, and 13 that name `:focus-within` or a `:has()`.
- **The row looks as it did.** In Chromium, Firefox and WebKit, on the committed page and on the tree as committed: a picture of the whole list in 23 states an engine, 69 pairs, each pair the same byte for byte, and the same right padding of the link, opacity of the buttons, ground and outline read from the page in each. The states: the pointer and the keyboard away; the pointer on the row and on its Rename; the keyboard on its link, put there by the page; on its Rename, its Delete and the next row's link by Tab, and back on its link by Shift+Tab; back on Rename after a rename given up, and on Delete after a delete not confirmed; the keyboard on the next row's link, put there by the page; then six of these, the first, the keyboard on the link and the four that Tab and Shift+Tab make, with a system's own colours in place of the page's, and the same six in a window 390 px wide, where the list lies over the chat. In WebKit Tab was Option+Tab, as in Safari by default.
- **Chromium and Firefox** had nothing to gain and lost nothing: by hand 0.5 to 1.0 ms a move in Chromium and 1 to 2 ms in Firefox on both pages, one pair in Firefox apart (below); by real keys, two tries a page, no frame over 17 ms in Chromium but the menu's opening, 33 to 50 ms on the committed page and 33 with this change, with Tab and the arrow keys shown within 21 ms on both, and in Firefox 10 to 34 ms on the committed page and 10 to 27 with this change. One try of two on each page had one frame of 83 ms in Firefox with the menu open, the engine's own pause that this record's revision "nothing is added after an element that holds much" met.
- **The pointer,** by the driver's real mouse in WebKit, twelve moves for each pair of places, the longest frame of the 300 ms after each: nothing moved 17 to 18 ms; between two rows of the list 18 to 24; between two messages 18 to 19; between a row and a message 18 to 27, three of the twelve over 25. With the four `group-hover:` rules taken out of the stylesheet on the page: 18 to 19 ms for each.
- **The new tests, with a mistake planted** in a scratch copy, one at a time, and nothing planted first, which passes.
    - Nine in the app, the web app built from the copy and the two tests run against that page. The row's two old classes back, `group-has-focus:` in their place, a rule written by hand in the stylesheet's file, `in-focus-within:` on the box, and `peer-focus-within:` on the buttons: each failed the stylesheet's test, and that alone. Each of the row's four classes taken out: each failed the row's test, and that alone.
    - Sixteen in the check itself, against the page of the tree as committed. Fifteen failed, at the selectors the check is held to or at the rules the test puts on the page. The sixteenth takes out the line that holds the page's own rules to the check, which fails nothing on a page without such a rule: the first five of the nine are what show that line.
    - Two mistakes planted in earlier versions of the check failed nothing, and each changed it. With only the first selector of a rule read where a rule has several, nothing failed: one of the twelve was added for the second. And a guard against an escaped `&` in a nested rule's selector could be taken out without any selector being read otherwise: it came out.
    - The check's first version was not found wrong by planting. Read against what Tailwind writes for an element's own state under another variant, as on a dark page, it would have refused that. It was written again to read a selector element by element, and after the review it also reads a rule nested in another with its parent's selector, which the rules the test puts on the page hold.

**What it leaves:**

- **The rule is one engine's.** Chromium and Firefox work out the same styles in a millisecond either way. It is kept by a check of the stylesheet's selectors and not by a measurement, so a form that the check lets through and that engine reads slowly would pass. What the stylesheet holds today that names `:focus-within` or a `:has()`, thirteen rules with the row's among them, costs 0 or 1 ms a move all together, as measured above. A new form is measured in that engine before it is trusted.
- **A move of the keyboard is not free of frames.** The frames above are 18 to 27 ms, on a page whose frames with nothing moved are 17 to 19 ms. What the rest of a move takes was not taken apart.
- **In Firefox, a move between the box and the switch for reasoning takes 10 to 12 ms of style in the middle,** 0 to 21 from one move to the next, on the committed page and with this change alike, and with every rule that names `:focus`, `:focus-within` or `:has()` taken out of the stylesheet too. By real keys there, the longest time from a key going down to the paint after it, among the Tabs beside the box, was 35 ms on the committed page and 40 with this change. Within the page's numbers, and not looked into.
- **The check reads the stylesheet in Chromium,** which is the engine the end-to-end tests run, and the file is the same for every engine. It reads a rule nested in another with its parent's selector, as the rules the test puts on the page show; the built stylesheet has no nested rule today.
- **Nobody measured Safari itself.** Playwright's WebKit is its engine, built for a test driver, as in every measurement of this record.

**Why now, and not at the start:** the two classes came with the list's buttons, when the longest conversation anyone opened had a few messages, and no measurement of Phase 1 moved the keyboard between two controls under a long one: its runs typed, scrolled, opened, stopped. The menu of models is the first control whose every key moves the keyboard, so the run after it measured it key by key in the engine where such faults had shown before, and a probe that takes rules out of the stylesheet named the two in its first run.

### 2026-11-28: a conversation gets its address in the commit that shows it

**What was seen.** CI's end-to-end job failed on a commit that changed nothing of the page (`526488a`): in `apps/web/e2e/account.spec.ts`, "logging out leaves nothing of the account on the page, and logging in brings it back" waited 30 s for the account's "Log out". By its trace, the test signed up, the page asked for the conversation it had been in once more, and the test pressed the account's link: the press began 31 ms after that read was sent, and was over 47 ms after it was answered. At the end the page showed the conversation, at the conversation's address, with the keyboard on the link that had been pressed.

**Why.** `Chat` gave a conversation its address, once the server has it, from an effect that runs after the paint (`onExists`, which puts the conversation's address in the place of the one that is there). Between the commit that draws the conversation and that effect, the page hears what its reader does. The link's press changed the address to `/account`, and React, before it drew the page for that address, ran the effect it still owed: the address was the conversation's again, and the page stayed where it was. The test was right, and a person who pressed at that moment would have been too.

**Options considered:**

1. **A guard where the address is set,** by what the address says at that moment: never over a form's address.
    - Con: it tells `/account` from a conversation's address, and can't tell a reader's "New chat", which leads to `/`, from a new conversation's own start at `/`. The same fault from that side, measured below, would stay.
2. **The address set in the commit itself,** from a layout effect. Chosen.
    - Pro: no moment is left between what the page shows and what its address says, so nothing a reader does can fall into one.
    - Con: the app is drawn for the new address before the paint of a new conversation's first answer, where it was drawn right after it.

**Decision: `Chat` calls `onExists` from a layout effect** (`useLayoutEffect`), under the condition it had. Nothing else changed: not `ChatApp`'s `onExists`, not `go`, and none of the other places that change the address, each of which is in what a press does or in what follows the answer to the request it sent (a link of the app's, "New chat", a conversation deleted, a form sent, a session that ended).

**Tests:** `apps/web/e2e/leaving.spec.ts`, in a real browser. The account's link, pressed as the conversation is put back on the page after signing up, leads to the account, with its "Log out"; and "New chat", pressed as the first answer of a conversation begins, starts a new one. Each press is made by the page itself, in the microtask after the change that put the conversation, or the answer, on the page (a `MutationObserver`), by the element's own `click()`: inside the moment, every time.

**Measured** on 2026-11-28, on the development machine, in Chromium, against the end-to-end stack:

- **The page as it was committed** (a stack built from `526488a`): pressed in that microtask, the address was `/account` right after the press and the conversation's 700 ms later, with no "Log out" on the page, 3 times of 3; and after "New chat" it was `/`, and then the conversation's, with its answer on the page, 3 of 3. Pressed 300 ms after the change instead, each stayed where it went, 3 of 3. Both new tests failed there, at the address they expect.
- **With the change:** the same twelve presses each stayed where they went, and both tests pass. In Firefox and in WebKit, on the changed page alone, eight presses each, four in the microtask and four 300 ms later: all stayed where they went.

**What it leaves:**

- **The frame that shows a new conversation's first answer draws the app once more,** for the address: the render that came right after that frame before. What it adds to the frame was not measured apart.
- **The tests press by the page's own script,** not by the driver's mouse: the driver can't be told to press between a change of the page and the effect after it.
- **No component test holds it.** Whether the simulated page has such a moment at all was not tried.
- **The other effects that run after the paint were read for the same fault,** and none changes the address.

**Why now, and not at the start:** the effect came with the chat page, on 2026-11-14, and the test that met it on the same day, with accounts. The moment is the time from a commit to the effect after it, a frame or less on a quiet machine, and a test that goes as fast as it can lands in it only when the machine is slow at that very instant. The trace of the run that failed had the times that name the cause.

### 2026-12-02: the box's text is the browser's own, and no draw writes it

**What was seen.** A question typed in the page's first moment was wiped by the page, and nothing was sent: the box was empty again, Send stayed disabled, and Enter sent nothing. In WebKit beside eight busy processes, typing the moment the box could be typed into, it came 4 times in 300 tries and 3 in 300 on 2026-12-02, and 7 in 960 on 2026-12-01; in Chromium 0 in 300, and in Firefox 0 in 300.

**Why.** The same in all seven tries that failed, on builds with names left unmangled, with React's own listeners wrapped by the probe, and in the second run with each render saying what it held. The browser put the text into the box and dispatched `input`. React's listener of the capture phase, on the document, ran and left, with the text in the box. Before the next listener ran, one of the page's first lists arrived (in the three tries that say which: the models twice, the usage once), and React drew the page at once, from a microtask of its own (`processRootScheduleInMicrotask` … `performSyncWorkOnRoot` … `commitRoot` … `commitHostUpdate` … `updateTextarea`). That draw drew `Composer` again with `Chat`'s text, still empty, and React wrote it into the box, over the reader's: a textarea whose `value` the page holds is written at every commit that draws it with a value other than the box's own (`updateTextarea`, in `react-dom` 19.3.1). Then React's listener of the bubble phase, the one that reports a change, compared the box with what React had last written into it, found both empty, and reported nothing. The page never heard of the text: Send stayed disabled, and Enter sent nothing.

Made on purpose, the text put into the box by the element's prototype setter, with no event, then a list held back let go, then an `input` event, the text was wiped every time, in every engine and for each of the three lists: 27 times in 27, and 0 in 9 where nothing arrived in between. By itself it was seen in WebKit alone, and that engine does it with no React on the page too: on a page of the probe's own, with one listener of each phase on the document and a request answered as the box is typed into, what follows the kept promise ran between the two listeners in 7 rounds of 1,020.

**Options considered:**

1. **The box kept out of draws that aren't its own:** the textarea in a memoized component of its own, with handlers that stay the same.
    - Con: React's documentation calls `memo` an optimization and no guarantee, so the page's correctness would rest on it. `Chat`'s `onText` and `send` change with the models and the messages, so each would need a wrapper that stays the same. And the question put back would still be written over text the page hasn't heard of.
2. **Hearing the text in the capture phase** (`onInputCapture` beside `onChange`). Three lines.
    - Con: it closes only the gap after React's own listener of the capture phase. Any listener before it, a browser extension's on the window say, opens the same gap in front of it, and a commit there still writes the empty text.
3. **The text left to the browser:** a textarea without `value`. Chosen.
    - Pro: no draw can write over what the reader typed, whatever runs between the text's arrival and the page's hearing of it. The page's other fields that are typed into are built this way already: the account's forms and a key's name are read by `FormData`, and the box that renames a conversation has a `defaultValue` and is read from its element (`components/sidebar/row.tsx`).
    - Con: the text is no longer in React's state. The two writes are by hand, and a draw can't change the text.

**Decision: the textarea in `Composer` has no `value` and no `defaultValue`.** The page hears of each change as before (`onChange`, `onText`), and keeps of it only what it needs to draw: whether the box holds anything but blank space, as far as it has heard (`written`, in `Chat`), which Send follows. `send` reads the text from the element, so that what the box holds is what is sent, also where the page has heard of only a part of it. The page writes the box in two places, by hand, through one function (`writeBox`), which writes the element's own `value` and sets `written` with it: the box emptied when a question is sent, and a question that didn't arrive put back, only into a box whose element holds nothing, asked of the element and never of the state, and not at all when the element is gone with its conversation. The element's own `value` is how React notes what the box holds: written past it, the same words put into the box again in one go, as a paste puts them, would be no change for React to report, and Send would stay disabled. Nothing else changed: not `Composer`'s markup or classes, not where the keyboard is put, not the load ahead, not the rest of what the page does when it reads the conversation again.

**Tests:** `apps/web/components/chat/composer.test.tsx`, against the fake API. Two helpers stand for the browser: the text's arrival in the box, by the prototype's setter of `value`, which goes past React's note of the box and tells nobody, and the `input` event that then tells of it.

- For each of the page's three first lists, the models, the conversations and the usage, held back until the other two are on the page and the text has arrived, unheard: once the list is on the page, the box still holds the text, Send is disabled until the browser tells of it and enabled then, and the question sent carries the text. On the page as it was, each of the three found the box empty.
- Words typed and heard, "Hello", then more that arrive unheard, and Enter pressed in the box: "Hello early" is sent. On the page as it was, "Hello" was. The test presses Enter and not Send: a press on Send takes the keyboard off the box, and then the browser, and the test's driver as well, tells of a change, so that the page as it was heard the rest and sent "Hello early" too.
- A question refused, and while the page reads the conversation that follows the refusal, other words arrive in the box, unheard: they stay, and once the browser tells of them, Send is enabled. On the page as it was, the refused question was written over them.
- A question refused goes back into an empty box, Send is enabled with nothing typed, and pressing it sends the question again. And the same words put into the box in one go twice, a question sent and answered between, the second time as the browser's own edit puts them there: Send is enabled, and they are sent. Both held on the page as it was, and hold the two writes now: with the box written past React's note of it, the second fails at Send.
- A question typed with blank space around it is sent without it, which no test held before.
- A test that typed into the box to draw the conversation again (`components/chat/answered-by.test.tsx`) now types into an empty box: a key that adds to words already there no longer draws the conversation.

**Measured** on 2026-12-02, on the development machine, against the end-to-end stack:

- **The page as it was committed** (`c4c5b93`, built with names left unmangled): typed the moment the box could be typed into, and Enter pressed, beside eight busy processes, the question was not on the page in 4 of 300 tries and in 3 of 300 in WebKit, in 0 of 300 in Chromium and in 0 of 300 in Firefox. In each of the seven, the box was written by script once, the empty text over the question, between React's two listeners of the `input` event. Made on purpose, the text was wiped in 27 of 27 tries, three for each of the three lists in each of the three engines, with nothing sent, and stayed in 9 of 9 where nothing arrived in between.
- **The engine alone,** on a page of the probe's own, eight busy processes beside it: what follows the kept promise ran between the two listeners in 7 of 1,020 rounds in WebKit with the answer held back 0 to 4 ms, and in 0 of 500 with it held back 0 to 40 ms; in Chromium and in Firefox in 0 of 1,020 and in 0 of 500 each.
- **With the change:** made on purpose, the text stayed in 27 of 27, and each question was sent. By itself, in WebKit beside eight busy processes, the question was on the page in 400 of 400 tries, and in 400 of 400 more by the probe that first met the fault, on 2026-12-01.
- **The box as a person uses it,** in each of the three engines: typed key by key and sent with Enter; a second question, sent with the button; a refused question put back into the empty box and sent again; words typed while a refused question is on its way back; words that arrived unheard meanwhile. On the page as it was, the first four held in each engine and the fifth in none: the refused question was written over the words the page hadn't heard of. With the change all five held in each. And with words left in the box and the page loaded again, the box was empty and Send disabled in each engine: no browser puts words back into this box by itself, which would leave Send disabled over them.
- **A stand-in of the change,** four lines in a scratch copy, was measured before it was built: made on purpose 0 of 27 wiped, by itself 0 of 150 in WebKit.

**What it leaves:**

- **No test in a real browser holds it.** The end-to-end tests run Chromium alone, where the fault didn't come by itself in 300 tries. Made on purpose there, as the component tests make it and as the probe did, it would hold nothing they don't: the steps are the same three, and what decides, that React writes no `value` into a textarea the page gives none, is the same code in the build people get. What only a real browser shows, specs that were there hold: text typed into the box stays through a later draw of it (`e2e/picker.spec.ts`, where a model is chosen with a question in the box), and the specs that read the box after a refusal (`e2e/own-wait.spec.ts`, `e2e/no-budget.spec.ts`, `e2e/usage.spec.ts`, `e2e/turns.spec.ts`) go through the two writes.
- **`Chat` is no longer drawn at every key,** only when the box goes from blank space to words, or back. What that saves was not measured.
- **A draw can no longer change the box's text.** Whatever is to change it later writes it by hand, through the one function.

**Why now, and not at the start:** the box was given its `value` by the page since the chat page came, on 2026-11-14. The fault needs a commit inside one event's dispatch, and was seen in one engine on a busy machine, about once in a hundred loads. It was met on 2026-11-30, as a countdown that never came in a look, traced to the page on 2026-12-01, and to its commit on 2026-12-02.

### 2026-12-03: how fast a model wrote is counted from its first piece on

**The fault.** Under an answer the page says how fast its model wrote (revision "an answer says what it took"). Where the model's server says how long it took to write (`generation_ms`, which Ollama and Groq give), the page divides all of the answer's tokens by that. Where it says nothing of it, as the Gemini API's OpenAI-compatible layer, the page divided all of `output_tokens` by the time from `first_word_at` to `finished_at`. The Gemini API reasons before it sends a first piece, and its thoughts are in `output_tokens`, whether it sends them or not: the tokens written before the first piece were counted, and their time wasn't, so the rate read too high. [ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md) named it under "Known, and left".

**What the server says.** The Gemini API's layer states a running count on every chunk of a stream: `usage`, with `prompt_tokens`, `completion_tokens` and `total_tokens`, of which `total_tokens` less `prompt_tokens` is everything written so far, thoughts included (measured below). The client's recorded answers hold the same: the first chunk of `thoughts.json` says 336 tokens written, of 1,887 at the end; the one piece of `reasoning_unseen.json`, `gemini-3.6-flash`'s, 166 of 166; the first of `answer.json`, 2 of 7.

**Options considered:**

1. **No rate for a turn that asked for reasoning,** the page alone.
    - Con: it takes a figure away where it is 14 to 18 % off, with the thoughts shown, and leaves a model that reasons in a turn that asked for none as far off as its unseen thoughts are long, 7 to 8 times in the two answers measured: `gemini-3.6-flash` told nothing reasons so (`reasoning_unseen.json`), which the shipped example keeps from happening by telling it "none", and an installation's own file may not.
2. **All the tokens over the time from the question,** `started_at` to `finished_at`.
    - Con: wrong the other way. The server waited 1.8 to 10 s before its first piece, and had written 1 to 284 tokens by then, the unseen thoughts aside: of the five answers whose thoughts were shown or that didn't reason, this would say 122 to 215 tokens a second, where they were written at 290 to 394 after their first piece.
3. **A time of writing reckoned by Actio,** a `generation_ms` made by the client or the API.
    - Con: it would pass an estimate as the server's own time, which is what the record says that member is.
4. **The count the server states with the first piece, carried to the page.** Chosen.

**Decision: the count the model's server states with the first piece of the answer travels from the model client to the page, and the rate by the clock is the tokens written after the first piece, over the time from the first piece to the end.** Both numbers are the server's, and both moments Actio's clock's: the page still adds up nothing, it subtracts and divides.

- **The client** (`actio_llm`) hands on `Finish.first_piece_tokens`: how many of `usage.output_tokens` the provider had counted when the first piece came, that piece's included. The OpenAI-compatible adapter reads it from the very chunk from which it first hands on an event, by the same reading as the answer's whole count, and only when that chunk carries a count it can read: never an earlier chunk's, nor a later one's. A chunk whose text is only a thought's opening tag hands on nothing, and is no first piece; a call of a tool alone is handed on with the finish, whose count is the whole answer's. A server that counts at the end alone, as Groq's layer and the fake model, gives none, unless its first piece and its count came in one chunk. The Ollama adapter gives none: Ollama says its own time. The client hands on what the server said, and judges nothing.
- **The API** keeps it on the turn's record, `turns.first_word_tokens` (migration 0019, [ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), revision "a turn says how many tokens its first word came with"), for a completed turn alone, only beside a count of the whole answer that the turn keeps (`believed`), and only when it can be right, from 0 to `output_tokens`: one rule, beside the one for the server's times (`_first_word_tokens` in `actio.chat.answering`). A count that can't be right is a warning by the turn's id, with the two numbers alone, and is not kept: it never keeps the answer from being recorded.
- **The page** (`lib/chat/figures.ts`): by the server's own time, which comes first, all the tokens over `generation_ms`, as before. By the clock, `output_tokens` less `first_word_tokens`, over `first_word_at` to `finished_at`, said only over `SHORTEST_WRITING_MS` at least, as before. Its edges:
    - **no count in the record,** as every turn stored before it has, and as a server that counts at the end alone, and so sends each token as it writes it, gives: all of `output_tokens`, as before, in the same words;
    - **a count that can't be right,** more than `output_tokens` or less than none, which the API never stores: no rate;
    - **nothing written after the first piece,** the count equal to all the tokens, as an answer of one piece: no rate, and never "0.0".

**Tests:**

- the client's rule, case by case (`packages/llm/tests/test_openai_compatible.py`): the first piece's own count; the first piece in a later chunk; a count before the first piece and none with it; a count at the end alone; a thought's opening tag alone, which is no piece; a thought first; a call alone, handed on with the finish; a count on the first piece's chunk that can't be read; the whole answer and its count in one chunk; and the count no part of the answer's. The recorded answers, read apart from the client (`test_cloud.py`): 336, 166 and 2 for the Gemini API's three above, 32 for its two calls, and none for Groq's two, and the client holds to the same reading of each;
- the API's rule (`test_answering.py`): kept from 0 to all of the answer; not kept, and said, past it, below none and past what a row holds; and nothing kept and nothing said without a count, beside a count of the answer not believed or none, and without a first piece. Through the route (`test_turns_running_api.py`): the count in the stream's last chunk, the conversation read and the row, and none in its first chunk; a count that can't be right, and the answer recorded all the same; none beside a count of the answer not believed, or none; none for a stopped turn or a failed one; and a stand-in's own count;
- the page's rule (`lib/chat/figures.test.ts`), each by its words: a count known; none, and a count of nothing; `generation_ms` before a count; the count equal to all the tokens, more than all, less than none; less than a quarter of a second after the first piece. A recording was added, of a model asked to think that thought unseen, with the first unseen answer measured below rounded to what a test's clock moves by (`thought_unseen.sse`): the line under it says "260 tokens a second · first word after 4.1 s · 1,700 credits", arrived and stored, and never the 1,864 of the rule before (`components/chat/figures.test.tsx`); the real `ai` package reads the member from it (`tests/contract/turn-stream.test.ts`).

**Measured** on 2026-12-03, seven real answers of `gemini-3.5-flash-lite`, each chunk stamped by the client's clock:

| Asked | Tokens written | First piece after | Counted at the first piece | Ended after | The page's rule before | Tokens after the first piece, over the time after it | All the tokens, over the time from the question |
|---|---|---|---|---|---|---|---|
| Thoughts shown, level high | 2,346 | 5,316 ms | 284 | 10,899 ms | 420 | 369 | 215 |
| The same | 1,848 | 10,004 ms | 251 | 14,062 ms | 455 | 394 | 131 |
| The same | 1,812 | 9,245 ms | 277 | 14,533 ms | 343 | 290 | 125 |
| No reasoning | 477 | 1,764 ms | 2 | 3,298 ms | 311 | 309 | 145 |
| The same | 720 | 3,554 ms | 1 | 5,884 ms | 309 | 309 | 122 |
| Reasoning, level high, thoughts not asked for | 1,678 | 4,147 ms | 1,444 | 4,982 ms | 2,010 | 280 | 337 |
| The same | 2,052 | 7,136 ms | 1,810 | 8,311 ms | 1,746 | 206 | 247 |

- **With the thoughts shown, the rule before read 14 to 18 % too high** (420 for 369, 455 for 394, 343 for 290), **and with the thoughts unseen 7 to 8 times too high** (2,010 for 280, 1,746 for 206).
- **Counting the time from the question is no fix:** the server waited 1.8 to 10 s before its first piece, and had written 1 to 284 tokens by then, the unseen thoughts aside, so that rule would say 122 to 215 of the five answers whose thoughts were shown or that didn't reason, which were written at 290 to 394 a second after their first piece. (The rates are worked out from the stamps to a tenth of a millisecond; the times in the table are rounded to one.)
- **ADR 0027's own figure,** "544 tokens a second, where 270 is nearer", took the time from the question, so its 270 was too low. The fault is real, and its size was overstated for an answer whose thoughts are shown.
- **Through the whole stack,** on the maintainer's own, with the cloud example's files, a guest in Chromium and `gemini-3.5-flash-lite` chosen in the picker, two answers:
    - **with "Think before answering" on,** the line said "450 tokens a second · first word after 4.8 s · 2,471 credits · answered by Gemini 3.5 Flash-Lite". The turn's record: 2,431 tokens written, 292 of them counted by the first piece, which came 4,792 ms after the question, and the end 4,751 ms after that, so 2,139 tokens in that time. The rule before would have said 512 of it, and the time from the question 255;
    - **with it off,** "315 tokens a second · first word after 6.3 s · 842 credits · answered by Gemini 3.5 Flash-Lite": 802 tokens, 2 by the first piece, and 2,541 ms from it to the end, where the rule before would have said 316;
    - the same words after a reload, no warning in the API's log, and no error of the page. `gemini-3.6-flash` was not asked: its recorded answer states its count as flash-lite's do (`reasoning_unseen.json`), and a free account has 20 requests of it a day.
- **Planted,** one at a time in a scratch copy of the tree: 30 mistakes, 7 in the client's reading of the count, 9 in the API's rule for keeping it, 6 in what passes it on and in the migration, and 8 in the page's rule. 28 each fail a test. The other two are no mistakes: without either of two of the page's guards, against a count above all the tokens and against nothing written after the first piece, the page says the same, since a rate of nothing or less is no figure by an older rule. Both stay, so that no rate is ever worked out from a count that can't be right.
- **A count stated as `true`,** found at the review: the client took it for the number 1, as Python counts it, and a column of whole numbers stores it as 1, tried on a throwaway Postgres through the API's own driver. The client now takes no count that is no whole number, of an answer or of its first piece: an answer whose server states one is counted by guess, as one whose server states none.

**What it leaves:**

- **A server that states no count with its first piece, and writes before it,** as none we know does, is still timed too fast.
- **A rate over a short tail after long unseen thoughts rests on few tokens:** 234 in 0.9 s of the recorded answer.
- **Older turns have no count,** and keep the old rule's words.

**Why now, and not at the start:** the rate came on 2026-11-23, and was measured with Ollama, which says its own time. The Gemini API's models came two days later, with ADR 0027, which named the fault and left it.

### 2026-12-09: what a key costs under a long conversation, measured

**What was left.** The revision "the box's text is the browser's own, and no draw writes it" says under "What it leaves": "`Chat` is no longer drawn at every key, only when the box goes from blank space to words, or back. What that saves was not measured." **Measured** at the performance run of 2026-12-09, the build before that change, `64b6538`, in turns with `0c52cc4`, in Chromium 158, Firefox 159 and WebKit 27.2: forty-one letters typed into the box, one every 60 ms, under 600 messages, four tries a build and engine, and twelve tries a build more in Chromium, in turns.

| | Before the change (`64b6538`) | After it (`0c52cc4`) |
|---|---|---|
| Chromium: the page's script for the 41 keys, by the browser's own count | 97 to 111 ms in the four tries, 70 to 108 ms in the twelve | 34 to 39 ms, and 26 to 39 ms |
| Chromium with the CPU slowed four times: the same | 115 to 118 ms | 32 to 39 ms |
| Chromium: layouts and style passes for the 41 keys | 44 and 44 | 44 and 44 |
| WebKit: a key's own task, the mean of 41 | 1.22 to 1.37 ms | 0.59 to 0.68 ms |
| Firefox: the same | 3.93 to 4.32 ms | 1.17 to 2.2 ms |
| A key to its paint, 95 of 100, Chromium's over the four tries and the twelve together | Chromium 19.4 to 23.8 ms, WebKit 18 to 19 ms, Firefox 10 ms | Chromium 21.6 to 26.9 ms, WebKit 17 to 20 ms, Firefox 6 to 10 ms |

**So a key cost the page 1.7 to 2.7 ms of script in Chromium, and costs 0.6 to 0.9 ms now;** about 0.65 ms less in a task of WebKit's that was 1.3 ms, and some 2.5 ms less in Firefox's of 4. **No key was over a frame before, and none is now:** the change took away a draw that a reader could not have seen. **Chromium's key to its paint reads a few milliseconds later after the change at 95 of 100,** 24.7 to 26.9 ms against 19.6 to 23.3 in the four tries, **and that is not work:** the twelve tries took each key's lag apart, and the part inside the frame is the same on both builds, 0.8 to 1.5 and 0.9 to 1.6 ms of a mean of 11.1 to 16.4 and 13.3 to 17.7 ms, and so is the part before the input event, 0.8 to 1.4 and 0.9 to 1.5 ms; what differs from try to try, by up to 5 ms on either build, is the wait for the next frame, 9.2 to 14.4 and 11.3 to 15.1 ms.

### 2026-12-09: Firefox's pause, its slow move to the switch, the rest of a move in Safari's engine, and the rare ResizeObserver error, each looked into

Four sentences of this record's revisions say that something was not looked into, or isn't known. Each was looked into at the performance run of 2026-12-01, on a production build of `64b6538` with the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2, on the machine of this record's other measurements, by scripts outside the repository:

- **Firefox's pause is its font loader, once in a browser's life.** The revision "nothing is added after an element that holds much" says: "Firefox stops for 83 to 108 ms now and then, … That is why it is taken for that engine's own and not for this fault. It is over the 50 ms the page holds itself to, and not ended by this." Read from Firefox's own profiler, three runs under 600 messages each had one frame over 50 ms in the 15 s after the conversation was whole, of 105, 95 and 103 ms, at 7.8 to 7.9 s by the page's own clock. In it the page's process was busy for 91 to 100 ms, all of it a style pass, which `font-info-updated` had asked for 7 to 9 ms before: the word the browser sends a page's process once its font loader has finished. Without the profiler, three rounds of four, each case in turn:

    | | A frame over 50 ms in the 15 s after the conversation is whole |
    |---|---|
    | Firefox as it is | 94, 89 and 93 ms, 6.2 to 6.4 s after |
    | `gfx.font_loader.delay` set to 60 s | none, three times |
    | The browser open for 10 s before the page is | none, three times |
    | `gfx.font_loader.delay` set to 14 s | 87, 97 and 86 ms, 12.2 s after: six seconds later, as the delay is |

    So it is not the page's. Eight seconds after Firefox starts, its font loader has every open page laid out again, once in the browser's life and not once a page, in a frame as long as the page is large: one layout of 22,710 elements here. Every earlier sighting was a probe that opened its page within three seconds of launching the browser: in the performance runs, the frame while 600 messages are scrolled, the one while typing beside an arriving answer, and most likely a frame of 108 ms after a press to the newest message, once in 28 presses, which was of that size and had not been placed. A probe in Firefox has waited ten seconds after the launch since. A person meets it too, once: whoever opens a long conversation within eight seconds of starting Firefox. The frame of 83 ms that the revision "the keyboard's place is never asked of an element around it" met with the menu open was taken for the same pause then, and was not looked at again.

- **In Firefox, a move of the keyboard to the switch walks the document while Send is disabled.** The revision "the keyboard's place is never asked of an element around it" says under "What it leaves": "In Firefox, a move between the box and the switch for reasoning takes 10 to 12 ms of style in the middle, … Within the page's numbers, and not looked into." It is not style. Timed by hand under 600 messages, eight moves a pair, `focus()` itself took 11 to 12 ms in the middle, 11 to 14 in all, to put the keyboard on the switch, from the box, from the menu's button or from nothing, and 0 to 1 ms to put it on the box or on the menu's button; the style pass read right after it took 0 ms and the layout 0 ms, in every pair, and Firefox's profiler had 13 of a move's 14 samples inside `HTMLElement.focus`, none in a style pass. It grows with the document, half a microsecond an element: 1 to 2 ms with no messages, 175 elements, 6 ms at 200 messages and 12 ms at 600, 22,710 elements. No rule of the stylesheet brings it: 10 ms with every stylesheet disabled, and 11 to 13 ms with the rules that hold `:has(`, `peer`, `:focus` or `~` taken out. Each condition taken away and put back, six moves a case:

    | The page's switch, under 600 messages | `focus()` |
    |---|---|
    | As the page is: after it in the document only the disabled Send button | 12 ms (10 to 19) |
    | A button, a text input or a checkbox added at the document's end | 0 to 1 ms |
    | That taken out again | 11 to 12 ms |
    | The Send button enabled by hand | 1 ms (0 to 1) |
    | The switch moved out of the form by hand | 1 ms (0 to 1) |
    | `enterkeyhint="done"` set on it | 11 ms (10 to 11) |

    Read from those conditions: Firefox, given a checkbox in a form to put the keyboard on, looks for a control after it, and with none there it goes through the whole document. The function inside Firefox that does it was not named: its build has no symbols. A reader meets it at a Tab from the menu's button to the switch with nothing typed yet; with a letter in the box, Send is enabled and the move takes 1 ms. Chromium takes 0.3 to 1.2 ms for the same move, and WebKit 0 to 1. **Nothing is changed for it:** 12 ms under 600 messages is inside the page's number for a key that moves the keyboard, shown within 50 ms, where 35 to 40 ms were seen in Firefox; and a fix would change what the form holds after the switch, which is the page's tab order or its Send button: not worth it for the figure as it is.

- **In Safari's engine, the rest of a move is one to three milliseconds of layout.** The same revision says under "What it leaves": "A move of the keyboard is not free of frames. The frames above are 18 to 27 ms, on a page whose frames with nothing moved are 17 to 19 ms. What the rest of a move takes was not taken apart." Taken apart by hand under 600 messages, eight moves a pair: `focus()` 0 to 1 ms, the style pass after it 0 ms, and the layout 0 to 3 ms, 1 in the middle between the box and the switch and 2 between the box and the menu's button; the frame the move is in 16 to 17 ms, as the frames with nothing moved, 16 to 18. With real keys, eight windows each: the longest frame of a window with nothing moved 18 ms in all eight, and of a window with Tab pressed seven times 18, 18, 18, 18, 19, 20, 20 and 25 ms; a press to its paint 1 to 18 ms. So nothing of the page's is left in a move there beyond that layout, under 600 messages, in those moves and windows: the frames of 20 to 25 ms are one frame in a window of 80, in three windows of eight, with a key delivered in them.

- **Safari's engine reports a size of nothing for the conversation as its greeting is replaced.** The revision "an answer waits for the model until it has words" says under "What it leaves": "WebKit reported "ResizeObserver loop completed with undelivered notifications" as an error of the page in 1 run of 144 before these changes and in 1 of 84 after them, with nothing else running. … what brings this rare one about isn't known." It comes in one place: the frame in which a new chat's greeting is replaced by its first message. Every call of every `ResizeObserver` was noted with what it was told, at each frame, a run a new guest who asks one question and reads its answer to the end. The page makes one observer (`components/chat/follow.ts`), told four times a run. In every run with the error, 32 of them, the telling at the first frame that has a message said the conversation was 680×0, the run's second telling in 31 of them and its third in one, with the question's article (44 px) and the wait line (20 px) on the page and the conversation 136 px high when read inside that same call; the error followed within 2 ms, and the next frame told 680×88. In a run without the error that telling was 680×88 at once.
    - **How often:** 2 runs of 320 on a machine at load 3 to 4, four runs at once; 14 of 400 and 16 of 480 beside four busy processes, four at once.
    - **The page's callback takes no part:** in the count of 480 the probe left it out in every other run, and the error came in 8 of 240 runs without it and in 8 of 240 with it. It only writes `scrollTop`. So the size of nothing is the engine's own reading, taken before it has laid out the message that was just put in.
    - **What it costs:** an error in the console, and the observer's callback run once with a stale figure, which puts the reader at the end, where they are. No frame shows the conversation empty: the page is laid out when the callback runs.

**Still not known:** why Safari's engine reads the size of nothing then, which was not found, its build having no profiler here; and which function inside Firefox walks the document at the move to the switch, its build having no symbols.

### 2026-12-09: steps of 40 do make frames longer, and the address set in the commit adds nothing to its frame

Two sentences of this record's revisions are answered by the performance run of 2026-12-01: a production build of `64b6538` with a switch that a probe sets before the page's scripts run, so that two settings take turns page by page in one browser, under the same load, against the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2, and in Chromium at a quarter of the CPU's speed, on the machine of this record's other measurements, by scripts outside the repository.

**Steps of 40.** The revision "fewer messages at once, the end without a wait, the place kept over a reload" says: "The steps behind stay at 20. … Steps of 40 brought it 0.8 s sooner there, a little sooner in WebKit and no sooner in Firefox, with no frame longer. Three returns a setting don't tell 20 from 40 with any certainty, …: 20 stays." What was measured now is not what that sentence measured, 300 exchanges come back to at a place: it is a conversation of 300 exchanges opened by its address, at its end, eight pages a setting a pass, and the button to the newest message pressed with 590 of its 600 messages not shown, six presses a setting a pass, each in two passes. Steps of 40 brought all 600 messages sooner in every engine: by 65 to 76 ms in Chromium, 0.64 to 0.85 s at a quarter of the CPU's speed, 0.25 to 0.28 s in WebKit and 40 to 43 ms in Firefox. That is less of the page's script, half as many renders of the conversation and half as many showings, not less waiting: from the first frame to all shown the page's script took 655 to 687 ms with 20 and 649 to 667 with 40 in Chromium, 1,042 to 1,046 and 861 to 892 in WebKit, 1,125 to 1,130 and 1,063 to 1,069 in Firefox, the middles of the two passes. **And they made its frames longer.** The longest frame while the rest came in, the middle of eight pages and their range, and in brackets the frames over 50 ms in the eight together:

| | Steps of 20, pass 1 | 40, pass 1 | 20, pass 2 | 40, pass 2 |
|---|---|---|---|---|
| Chromium | 26 ms (24 to 31) [0] | 31 (27 to 39) [0] | 26 (25 to 32) [0] | 30 (25 to 39) [0] |
| Chromium at a quarter of the CPU's speed | 65 (57 to 68) [54] | 71 (66 to 89) [110] | 56 (49 to 57) [22] | 67 (61 to 69) [56] |
| WebKit | 46 (28 to 58) [2] | 76 (43 to 85) [6] | 41 (28 to 45) [0] | 44 (36 to 70) [3] |
| Firefox | 52 (45 to 54) [4] | 52 (51 to 56) [10] | 49 (46 to 54) [3] | 56 (49 to 58) [11] |

- **The opening's price:** twice the frames over 50 ms at a quarter of the speed, two to four times as many in WebKit and Firefox at the machine's own speed, and WebKit's longest frame up to 85 ms where 20 had 58.
- **After the button,** all was shown after 853 to 933 ms with 20 and 689 to 695 ms with 40 in Chromium, 1,202 to 1,212 and 907 to 994 ms in WebKit, and 1,151 to 1,173 and 1,030 to 1,042 ms in Firefox, the middles of the two passes; and the longest frame from the press on was 31 to 33 ms with 20 and 42 to 44 ms with 40 in Chromium, 87 to 103 and 115 to 144 ms at a quarter of the speed, 34 to 40 and 56 to 60 ms in WebKit, and 46 to 47 and 51 ms in Firefox. With 40, that longest frame is the press's own in Chromium: the conversation's last step is drawn in it, a step of up to 40 messages, and it is the frame a reader waits for after the press.
- **Where ten messages don't fill the window,** 40 exchanges of one line in a window 1,500 px high, the first frame holds 30 messages with steps of 20 and 50 with 40, and took 27 and 28 ms in Chromium, 100 and 111 ms at a quarter of the speed, and 44 and 59 ms in Firefox; in WebKit the script in it was 43 and 45 ms.

**So 20 stays.** What 40 buys is behind the reader's screen, a conversation whole 0.04 to 0.85 s sooner, which the earlier sentence said too: "a conversation that is whole sooner behind its first screen is nothing its reader sees". What is new is what it costs in front of the screen, the press's own frame 10 to 40 ms longer, and more frames over 50 ms while a reader may be scrolling. The earlier sentence rested on three returns a setting, which couldn't tell the two apart; this rests on sixteen pages and twelve presses a setting, the settings in turns, in two passes.

**The address.** The revision "a conversation gets its address in the commit that shows it" says under "What it leaves": "The frame that shows a new conversation's first answer draws the app once more, for the address: the render that came right after that frame before. What it adds to the frame was not measured apart." It adds nothing to that frame. On the build with the switch, the address set in the commit, and from an effect after the paint as before that revision, in turns page by page, each page a new visitor who asks a first question, whose answer's words the fake model paces, so that the later ones are in later frames: eight first answers a setting a pass, two passes, with every call of the page's script from 0.05 ms on timed, and `history.replaceState` wrapped to say when the address is set. The page's script in the frame in which the answer is put on the page, and in the three frames from it, the middles of the two passes:

| | In the commit: put on, three frames | After the paint: put on, three frames |
|---|---|---|
| Chromium | 3.6 and 3.9 ms; 3.7 and 4.0 | 3.7 and 3.8; 3.8 and 3.9 |
| Chromium at a quarter of the CPU's speed | 10.0 and 10.3; 11.9 and 13.0 | 2.8 and 9.1; 11.9 and 12.5 |
| WebKit, on a clock of 1 ms | 4 and 4; 4 and 4 | 4 and 5; 4 and 5 |
| Firefox, on a clock of 1 ms | 4 and 4; 4 and 4 | 3 and 4; 4 and 5 |

- **When the address is set,** from the start of the frame that first sees the answer: in the commit, always before it, in every engine, 1.9 to 15.2 ms before in Chromium and 5.9 to 11.5 at a quarter of the speed. After the paint, before it as well in most pages, from 13.4 ms before to 1.2 after in Chromium, and always before in WebKit, 2 to 12 ms; at a quarter of the speed up to 5.6 ms after, and then that render was a frame later: the 2.8 ms beside 9.1 in the table. So the effect "after the paint" ran before the paint here: the first part of an answer comes through the chat library's store, and React runs the effects of such a commit at once. The frames themselves were the display's either way, 16 to 17 ms in Chromium and WebKit, 8 to 9 in Firefox.
- **With a list of 30 conversations on the page,** eight a setting: the three frames held 4.2 ms in the commit and 4.5 after the paint in Chromium, 17.2 and 16.3 at a quarter of the speed, 6 and 6 in WebKit, 7 and 6 in Firefox.
- **The fault showed in all three engines.** That revision's "Measured" saw it in Chromium, and in Firefox and WebKit tried the changed page alone. On a build with the one word of the change put back, `useLayoutEffect` to `useEffect`, the two tests of `apps/web/e2e/leaving.spec.ts`, ten times each in each engine, failed 20 of 20 in Chromium, in Firefox and in WebKit, every one at the address it expects, with the conversation's address there instead; on `64b6538`, which has the change, they passed 20 of 20 in each. The repository's own config runs them in Chromium alone.

**Still not known:** seen beside it, and not followed: the conversation's address is written twice at each of the 192 first answers, in the commit and after the paint alike, 1.4 to 1.9 ms apart in six pages of a rehearsal whose notes were printed whole. The app writes it once (`go`), and the framework's router wraps `replaceState`.

### 2026-12-28: another try is offered after words too

In the table of the revision "the page says which limit an answer reached", "Try again" after words, "no, as before" at the longest a single answer may be and "only without words" at what a usage limit left it, no longer holds, nor does "offers no other try" of an answer with words, in the revision "a turn that left no answer says so". Since [ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md) another answer is asked for under a conversation's last answer whatever its turn left, so `canRetry` goes by the turn's record alone and isn't told whether there are words. The page's sentences are as they were, and none is offered at the window's end, for the reason given there.

### 2026-12-28: the page writes the box in four places

"The page writes the box in two places, by hand, through one function", in the revision "the box's text is the browser's own, and no draw writes it", no longer holds: since [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md) a question on the page is edited in the box, and there are two more. The question's words are put into the box when its edit begins, over whatever it holds, which is kept, and what it held is put back when the edit is cancelled. Both are what a press asks for, never a draw or an effect, and both go through the one function (`writeBox`), as that revision asks of whatever writes the box later. The rest of it holds: no draw writes the box, and a question that didn't arrive goes back only into a box that holds nothing.

### 2026-12-29: another branch comes in by the steps too

Three sentences of this record's revisions no longer hold. Two are in the revision "a long conversation opens newest first": "What is held back is a count of the conversation's oldest messages, and only what it had when it came onto the page", and right after it that "whatever the conversation holds beyond that count when it is read again from the server (`resync`)" is "drawn and shown as they come, as before". A conversation that becomes another one from a message on, by a press on a version, a refused edit or a read, comes in by the same steps now, a first part at once and the rest below it, and so does what another window added to its end; more steps are made where it has more messages than they hold. A question asked here and its answer are still drawn and shown as they come. The third is "a step is only ever added, `to` only goes down the conversation, and `from` only up it, but for the reader's own decision in `toTheEnd`", in the revision "fewer messages at once, the end without a wait, the place kept over a reload": where the conversation becomes another one, the steps after that message are drawn no longer, and `to` goes back up to it. Why, and what keeps a late update from undoing it, is in [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md), revision "a branch that comes onto the page comes in steps". What a conversation shows as it opens is as those revisions say.

### 2026-12-29: the page writes the box in a fifth place, and the tab holds a question's words

Since [ADR 0095](0095-a-question-not-yet-sent-is-kept-with-its-conversation.md) what a conversation's box held when the conversation left the page is in the box again when it is next there. Three sentences of this record's revisions no longer hold as they stand.

- **"The page writes the box in four places",** the title of a revision of 2026-12-28, whose text says of the two it added that they are "what a press asks for, never a draw or an effect". There is a fifth, and it is an effect's: a layout effect puts the words of the draft into the box as its conversation comes onto the page, in the commit of the first draw, through the one function (`writeBox`). No draw writes the box still, and no effect once the conversation is there.
- **"Nothing a message says",** of what the tab holds, in the revision "fewer messages at once, the end without a wait, the place kept over a reload". It holds of the places, `actio.places`. Under another name, `actio.drafts`, the tab's storage holds the words of questions not yet sent.
- **"With words left in the box and the page loaded again, the box was empty and Send disabled",** measured in the revision "the box's text is the browser's own, and no draw writes it". The browser puts no words back into this box, as it was measured; the page does now, and Send follows them.

### 2026-12-31: under a finger, and in a window as narrow as a phone's

#### Context

The page fitted a narrow window already: the list of conversations lies over the chat under 768 px, the frame is as high as the window, and the forms fit 320 px. Nobody had gone through it as a phone has it, narrow and under a finger. A survey did on 2026-12-31, on `af73866`, against the end-to-end stack, in Playwright 1.65 with Chromium 158, Firefox 159 and WebKit 27.2 told that they are a phone's (a touch screen, and where the engine has it a mobile profile): windows of 320, 360, 390 and 430 px, a tablet's of 768 and a phone's on its side, 844 by 390 px. In each of them the browser says that nothing can hover (`hover: hover` is false) and that the main pointer is coarse. It found eight things, each in all three engines:

1. **A finger pressed "Delete" without seeing it.** A row's two buttons show under a pointer that hovers over the row, with the keyboard on it, and for the conversation on the page. In every other row they were unseen, by their opacity alone, and took a press all the same: a finger at the right end of such a row opened "Delete this conversation?" in all 18 profiles, where it meant to open the conversation.
2. **An answer made the whole conversation scroll sideways** at 320 px: a word of 80 letters by 318 px, code of 80 letters within a line by 391 to 409, a formula that stands alone by 334, a heading and a quote of one long word by 99, and a thought with such a word, once opened, by 404 to 422. A question folded already, and so did an address, a formula in a line and a file's name; a table and a block of code scrolled by themselves.
3. **The page scrolled sideways with large letters** at 320 px: by 26 to 37 px with the root's letters at 24 px and by 139 to 154 at 32, at every place. Each time it was the header's row, which didn't fold, and "New chat" at its end.
4. **Two boxes to type in had letters of 14 px,** the search's over the list and the one a title is typed into. iOS's Safari zooms the page when a box with letters under 16 px takes the keyboard, and doesn't zoom back: that is its known behaviour, which none of the three engines here shows.
5. **Some of what is pressed was under 24 px in a direction:** "Think" (20 px high), "Use tools" (16), the four styles at `/instructions` (20), and the markdown library's button that copies a table (22 by 22).
6. **A question of two lines could not be written on a phone:** Enter sent it, and the keyboard on a phone's screen has no Shift+Enter. So it was with an answer in the inbox.
7. **The open menu of a table stood over the shade** that the list lays over the chat, white on it. The library puts its menus on the layer the shade is on, and they come later in the document. A press of a finger outside the menu closes it, the one on the list's button too: it is met by whoever brings the list with a key.
8. **In a low window a long question being edited left the conversation no room,** and the page itself scrolled down, by 44 to 103 px: the box grew to 240 px, whatever the window's height.

#### Decision

1. **Where nothing can hover, every row shows its two buttons, and its title keeps their room** (the variant `no-hover:` in `app/globals.css`, `@media (hover: none)`; Tailwind has none for it). Shown, and not kept from a press while unseen: then a finger would have no way to rename or delete a conversation but to open it first, and the list goes at that in a narrow window. Nothing changes where a pointer hovers.
2. **A model's words fold inside a word where one alone is wider than its line,** in an answer and in a thought (`Words` in `components/chat/message.tsx`), as a question's do. By `overflow-wrap: break-word`, and not `anywhere`: the two fold alike, but `anywhere` also lets the least width of a table's cell shrink to a letter, and a table would fold its words letter by letter in 320 px, where it scrolls sideways by itself. **And a formula that stands alone scrolls by itself,** as a table does, since KaTeX breaks no such formula.
    - **The element inside KaTeX's block scrolls, with a padding taken back from its margin.** What scrolls sideways cuts off what reaches past it above and below, as a tall formula's signs do under it, by 3 to 6 px; the room over it is as much, though none of the four formulas looked at needed it. On the block itself, without a padding, a fraction within a fraction lost a row of dots; with a padding there, every answer with a formula was 16 px higher.
    - **The block is a formatting context of its own** (`display: flow-root`). Found while this was built: without it the margin taken back joins the block's own and the next block's, and two formulas one under the other stood 8 px further apart, so that an answer of four was 24 px higher. With it the answers' pictures are the same, dot for dot, as without the rule.
3. **The header's row folds where it has no room,** the group with "New chat" under the rest, at the right still. At ordinary letters it is the one row it was: at 320 px with 17 px to spare in a Mac's letters and 3 in letters as wide as Verdana's, so in wider ones still it folds there.
4. **The two boxes have letters of 16 px where the pointer is coarse,** and 14 under a mouse, as they had. The box that shows a new API key keeps its 14: it is read-only, and its two rows at 320 px go by them ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)).
5. **What is pressed is at least 24 px in both directions, but what stands within a line of words:** a link in a sentence and, in an answer, a passage's number, each as high as its line. That is WCAG 2.2's 2.5.8, of level AA, which leaves what stands in a sentence out too. Not 44 px, 2.5.5 of level AAA and Apple's own measure: the box's row, the line under it and the lines under an answer would have to be laid out anew, higher for everybody, or in two ways. The room is taken from what stood empty around each: no word moved for it.
6. **Where the main pointer is coarse, Enter starts a new line, and the button sends,** in the box a question is written in and in the inbox's. With Ctrl or Cmd held Enter sends there too, for a tablet with a keyboard. No browser says whether the keyboard is on the screen: a coarse main pointer comes nearest to it, and the width of the window says nothing of it. It is asked at the press (`enterSends` in `lib/keyboard.ts`, `pointerIsCoarse` in `lib/media.ts`), never at a draw: nothing that is drawn depends on it, so that nothing differs from the HTML the server sent. Where a browser can't say, the pointer is taken for a fine one. Shift+Enter, an input method's Enter and Escape are as they were, and so is everything under a mouse. So "Enter sends, once a press", as [ADR 0088](0088-the-inbox-has-a-page-that-is-read-again-every-five-seconds-and-shows-what-was-written-as-plain-text.md) has it of the inbox's box, holds under a mouse alone.
7. **`main` is a stacking context of its own** (`isolation: isolate`), so that no layer in it, a library's included, ties with the shade's or the list's. A higher layer for the shade would have held only until the library put something higher still. The library's dialogs, a table's full screen and the one that shows a link's address, are put into the page's body, outside `main`, and stand over all of the page as before.
8. **The box a question is written in is never higher than 40 % of the window,** nor than the 240 px it had. 30 % was tried too: the conversation had 32 to 39 px more in the low windows, and a question 57 px less on a phone held upright.

**Tests:**

- **end to end** (`e2e/phone.spec.ts`), in Chromium told that it is a phone's, 320 by 568 px: a walk through the page's places, a new chat, the menu of models, an answer with everything wide in it and two versions, a question being edited, the list, a title being typed, the instructions, the form that logs in and the one that signs up, an account's header, its place with a new key and the inbox, which holds at each that the page scrolls neither sideways nor down, that nothing on it scrolls sideways by itself, the conversation's box or a place's own, but an answer's table, block of code and formula, that nothing is pressed unseen or is under 24 px, and that no box to type in has letters under 16 px. And, each by itself: every row's buttons and a finger at a row's end; the folding, with the table, the code and the formula as wide as without it; four tall formulas one after the other, the answer as high as if they didn't scroll, nothing of them hidden, and its picture the same, dot for dot, with their boxes made to cut nothing; the header at 320 px at three sizes of letters, a guest's and an account's, which folds at the larger two and never has the page scroll sideways, and its one row at 390 px; Enter and Send; a table's menu under the shade, at 390 px; the long question at 844 by 390; and, under a mouse, the list's two boxes at the 14 px they had;
- and `e2e/tools.spec.ts` says of the line under the box what it said by another figure: its switch is one line of words in a label of 24 px, higher than the line. It took what reaches over the line's edge for words that wrapped;
- **of the components** (`components/chat/composer.test.tsx`, `components/inbox/chat.test.tsx`): Enter, with Shift, Ctrl or Cmd held and without, under a pointer that is said to be coarse and one said to be fine.

**Measured on what was built:**

- **the survey again,** in the three engines at the six sizes, 13 places in each of the 18 profiles: no place scrolls sideways or down, nothing is pressed unseen, the one box with letters under 16 px is the read-only one of a new key, and what is under 24 px is a link in a sentence each time. A finger at the right end of a row that isn't the conversation on the page met a button that is seen, in the 15 profiles where that row is on the screen: at 844 by 390 px the list has room for one row. A table in an answer scrolls by itself by 122 px at 320 px, as it did;
- **what makes an answer wide, one thing a conversation,** at 320 px in the three engines: a word of 80 letters, an address, code within a line, a formula alone, a line deep in a list, a heading and a quote, a run of 120 letters. The conversation scrolls sideways by 0 in all 21, and by 0 with a thought opened and with a file whose name and words hold such a word;
- **four tall formulas, an answer each,** at 320 px: the answers are 133.9, 136.7, 149.7 and 163.6 px high, as before the step, and their pictures are the same, dot for dot, as those taken before it, 12 of 12 in the three engines. Without the padding the signs of a fraction within a fraction reach 4 px over the box and 2 to 3 under it, by the boxes of its last pieces, though of the four pictures only that one's lost anything, a row of two dots at its lower edge;
- **the header:** one row, 51 px, at 320 and at 360 px, a guest's and an account's, in the three engines. Its three parts and the room between them need 303 of the 320 px in a Mac's letters, 317 in Verdana's and 299 in Arial's, and 329 in Courier New's, where it folds. With the root's letters at 17, 18 and 20 px it is 94, 100 and 110 px high where it was 75, 80 and 88, the words in its buttons folding then; at 24 and 32 px it is 131 and 213 px, and the page scrolls sideways by 0 where it did by 37 and 154. With letters at 20, 24 and 32 px at five places, and with a phone's own text scaling at 150 and 200 % in Chromium, the page scrolls sideways by 0 in all 55 readings;
- **the box in a low window,** a question of 14 lines being edited: at 844 by 390, 667 by 375, 568 by 320 and 320 by 568 px it is 156, 150, 128 and 227 px high, the page itself scrolls down by 0, and the conversation keeps 35, 42, 9 and 122 px, 4 more in Firefox;
- **what else moved:** nothing in 72 pictures taken before and after, a new chat, the menu of models, the instructions with their four styles, the form that signs up, an account's header and the inbox, at 320, 360, 390 and 430 px in the three engines: the same, dot for dot. Under a finger the search's box is 38 px high where it was 34. The button that copies a table is 24 px where it was 22;
- **"Think" and "Attach files",** which the step leaves: at 320 px the switch lies under the button from letters of 22 px on, by 4 px, by 31 at 24 and by 115 at 32, and the end of the model's button under the switch from 21 px on; at 390 px they stand clear at 24 px, and the switch is under the button by 18 px at 28 and by 76 at 32;
- **a link in an answer** is the markdown library's button, 24 px high: it needs no exception. A passage's number is as high as its line;
- **mistakes planted** in a scratch copy, 25, each of which failed a test or a place of the walk of its own. 19 in the page, by three builds of the end-to-end stack from the copy, with the walk made to go on after a place that is wrong, in the copy alone, so that one build says every place: a row's buttons unseen, and its title without their room; words that don't fold, 263 px at an opened thought; a formula that doesn't scroll, 293 px; its box without the padding, 4 to 6 px hidden under each of four; KaTeX's block as it comes, 24 px; words folded by `anywhere`, the table 387 px wide where it is 505; a header that doesn't fold, 37 px; the search's box and the title's at 14 px; "Think" at 20 px, "Use tools" at 16, a style's label at 20 and the button that copies a table at 22; Enter that sends; `main` as it was; the box at 240 px, 49 px; the styles at `/instructions` made 400 px wide, which the walk met at that place; and the search's box at 16 px under a mouse. And 6 of Enter against the component tests, four of them a second time against the question's box alone: Ctrl and Cmd ignored, the pointer ignored, Shift ignored, a browser that can't say taken for a finger's, and either box not asking. The coder's tests stood before any planting, and so did what the review brought: the survey of every box that scrolls sideways, the form that logs in, the formulas' picture, the header's row at 390 px, and the test under a mouse;
- **under a finger and under a mouse,** on the build as handed over, in the three engines: the search's box is 38 px high with letters of 16 px and 34 with 14, a title's 34 with 16 and 30 with 14;
- **a look through the shipped model,** Qwen 3.5 4B on the maintainer's own stack, in Chromium told that it is a phone's, 390 px wide: Enter left a new line in the box and sent nothing, and "Send" sent the two lines; the answer, with a name of 79 letters, the quadratic formula on a line of its own and a word of 58 letters, left neither the conversation nor the page anything to scroll sideways; both rows of the list showed their buttons, each title ending 4 px before them; and the search's box had letters of 16 px;
- **the checks, on the tree as handed over:** every static check; 9,393 Python tests, 8 skipped; 2,435 of the components; both builds; and 207 end to end.

#### Consequences

- **A finger's list has less room for a title:** 52 px of each row are the buttons', as they are of the row of the conversation on the page.
- **The search's box is 4 px higher under a finger,** and so is a title's: the list has those 4 px less.
- **With letters a little larger than ordinary the header folds at 320 px,** from 17 px on, where the words in its buttons folded before: it is some 20 px higher there.
- **A place that is new is surveyed by the walk only once it is added to it,** in `e2e/phone.spec.ts`.
- **What this leaves:**
    - **with letters at 200 % in a window 320 px wide, the box's row has no room:** "Think" lies under "Attach files", at the root's letters at 24 and 32 px, from 22 px on, and at a text scaling of 200 %;
    - **most of what is pressed is under 44 px in a direction;**
    - **some of it is a line high still, 16 to 18 px,** where the survey didn't come, found while this was built: the folded lines under an answer, of what its tools did and of its passages, each passage's own, the addresses a call read or found, and the links "Back to the inbox" and "How to set up a model". The lists' items stand 2 to 4 px apart: 24 px for each makes an opened list half as high again;
    - **nothing of this was seen on a phone.** A phone here is a browser on a desktop with a touch screen emulated: it has no keyboard on the screen, and doesn't zoom at a box;
    - **on a tablet with a keyboard and no mouse, Enter is a new line,** and Ctrl+Enter or Cmd+Enter sends;
    - **a laptop with a touch screen has a pointer that hovers:** a finger at a row's right end there was not looked at;
    - **in a low window the list keeps 128 px,** as it did ([ADR 0098](0098-an-account-keeps-instructions-of-its-own-which-every-turn-of-the-page-tells-its-model.md)).

**Why now, and not at the start:** the page was looked at in a desktop's window made narrow. Under a mouse a row shows its buttons as soon as the pointer is on it, and Shift+Enter is there: most of the eight need a finger, large letters, a low window or a very long word to be seen at all.

### 2027-01-01: the keyboard goes on where what it was on is turned off or leaves the page

#### Context

After an action of the page the keyboard is somewhere on purpose: that is the page's rule (`conventions/web/interface.md`), and each notice's button, as it came, was given a place for the keyboard to go. What the rule didn't reach is what the page itself turns off, hides or takes away while the keyboard is on it: then the keyboard is on nothing, a key scrolls nothing and types nowhere, and the next Tab begins where the browser thinks fit. Ten places that do so were measured on 2027-01-01 with real keys, in Playwright's Chromium, Firefox and WebKit, against the end-to-end stack built from `3aa6283`. The three agree unless it is said:

1. **Stop pressed by a key, the box empty:** on nothing. Send takes Stop's place in the same element, and is turned off.
2. **Stop pressed by a key, words in the box:** on nothing in Chromium and WebKit, where Send was off for a moment (the last of the consequences below says why), and on Send in Firefox.
3. **An answer that ends by itself,** with the keyboard on the button, which stayed on it as Send became Stop: on nothing.
4. **Stop pressed by the pointer:** on nothing. In Chromium and Firefox a press puts the keyboard on the button, which is then turned off; in WebKit it puts it on no button.
5. **In a window 390 px wide, Enter on a link of the list that lies over the chat,** a conversation's row, a found row or "Sign up" under it: the list goes, and the keyboard is on nothing. "Instructions" there put it on `main` already.
6. **Enter on a link inside a place that leads to another place:** on nothing after "sign up" at the instructions, the two links of a guest's `/account`, the one under each of the two forms and "Log in" at the inbox. The two links of "You are logged in as…" are the same code, and were not pressed.
7. **A sign-up that succeeds,** by Enter in the password's box and by its button: on nothing. A login runs through the same function.
8. **"Show older conversations", the list's and the search's, by Enter:** on nothing while it reads, since it is turned off, and on nothing once the last page is there and the button is gone.
9. **A delete that takes 2.5 s:** on nothing while it deletes. The reader goes on to write "abc" in the question's box; once the row is deleted the keyboard is on the next row, and the "def" typed then never reaches the box.
10. **"Go to the newest message" by Enter:** the button is hidden once the end is reached, and the keyboard is on nothing.

And two about what takes the keyboard by the page's doing:

- **the list's region had a `tabindex` in its markup:** a press of the pointer on words in the list that are no link, as those of the question before a delete, put the keyboard on the region, and PageDown and Space then scrolled nothing of the list. With the attribute taken away by hand, the same press left the keyboard on nothing, and each key scrolled the list by a page. In WebKit a press on a button in the list put it there too. That is what `main` did until it was given the keyboard by `keyboardTo` alone;
- **a window that lost the keyboard to another one,** seen in the whole of Chromium: with the keyboard on `main` from `keyboardTo`, `blur` came while `document.hasFocus()` was false, the `tabindex` was taken away, and back in front the keyboard was on nothing.

**What a browser does,** with the keyboard on a button, measured the same day:

| What becomes of the button | Chromium | Firefox and WebKit |
|---|---|---|
| Turned off (`disabled`) | On it still at once, on nothing two frames later, with `blur` | The same |
| Taken off the page | On nothing at once, with `blur` | On nothing at once, and no event says so |
| Hidden (`hidden`) | On nothing at once | On it still at once, on nothing two frames later |
| Its `tabindex` taken away | On nothing at once | On nothing two frames later |

#### Decision

**Whether the keyboard is on something is asked while that can still be answered, and never learned from a `blur`.** For what is turned off, in the commit that turns it off, by a layout effect, in which every browser has the keyboard on it still. For what is taken away or hidden, before the commit changes the page. And the keyboard is moved only from there: where its reader has put it elsewhere, it stays.

1. **The box's button, Send and Stop in turn, leaves the keyboard on the box where it is turned off with the keyboard on it** (`components/chat/composer.tsx`), whatever turned it off: a Stop, an answer that ended, a model that can't answer. The box is where the next question is written. An answer that ends while its reader is elsewhere, or has the keyboard on nothing, moves nothing. Nor does anything where the main pointer is a finger (`pointerIsCoarse` in `lib/media.ts`, asked at that moment): on an Android phone a tap puts the keyboard on Send, the one way to send there, and the answer's end would put it on the box, which may bring up the keyboard on the screen over the answer being read. Nothing here can measure that, so under a finger the page does what it did. The two buttons stay one element, which a test holds now: as two, the keyboard would be on nothing at every question sent by the button.
2. **The notice of a usage limit leaves it on the box,** where the refused question waits, when it goes by itself with the keyboard on one of its buttons (`LimitReached` in `components/usage/limit.tsx`): at the limit's reset, and when a read of the usage names another plan. It is asked in the clean-up of a layout effect, as the search's notice does.
3. **A link followed in the list of a narrow window leaves it on `main`,** whichever link it is, as the inbox's and the instructions' did. So the list has one callback for all of them (`onChosen`), and `onPlace`, which differed by that alone, is gone. In a wide window the list stays, and nothing moves.
4. **A link inside a place that leads to another place leaves it on `main`,** as the inbox's own do: `main` is the one element that is there before and after. An account's link in the header stays on the page, and keeps it; a guest's two there don't (12, below).
5. **A sign-up or a login that succeeds leaves it on `main`,** as the end of a session does, where its form is still on the page when the server answers: whoever left the form meanwhile, and writes elsewhere by then, keeps the keyboard there. The review found that the first build took it from them.
6. **"Show older conversations" is `aria-disabled` while it reads, and never `disabled`:** it says "Loading…" as before, looks as it did, keeps the keyboard, and a press asks nothing. When it goes with the last page, the keyboard goes on the first row which that page brought, where its reader goes on reading; on the last row where the page brought none. The list's and the search's are one component now (`OlderOnes` in `components/sidebar/older.tsx`). It is a class, for one method alone: `getSnapshotBeforeUpdate` is what React has for asking the page something right before it changes, and no hook does. The clean-up of an effect would do for the list's button, which is taken away, and not for the search's, which is hidden: an element's own attributes are changed before the clean-up of the component that draws it runs.
7. **The two buttons of the question before a delete are `aria-disabled` while it deletes,** for the same reason. Once the row is gone the keyboard goes on the next row, the one before it or the list's region, as before, but only where it is on nothing then, as it is where it was on the row. So whoever went on to write in the question's box stays there, and keeps the rest of what they type. Where the conversation was the one on the page, its box goes with it: that is drawn first, and then it is asked where the keyboard is, so that it goes on the row from there too.
    - **Which conversation is on the page is asked once the delete is done,** and not as it was when "Delete" was pressed (`onPage` in `components/chat/chat-app.tsx`). Measured on the first build of this, and true before it, in the three engines alike: the conversation on the page deleted, the server taking 2.5 s, another one opened meanwhile and "abc" typed in its box. Once the delete was done the page was at `/`, with a new chat, an empty box and the keyboard on the other conversation's row, and the "def" typed then was lost. Now its reader stays where they went, with "abcdef" in the box; and a conversation that was opened only after the press leaves the page with its delete, as one that was there at the press does.
    - **Escape in the question does nothing while it deletes,** as before, when the keyboard was on nothing by then: let through, it would put away the list that lies over a narrow window's chat.
8. **The list's region can take the keyboard only while the page has put it there,** through `keyboardTo`, as `main`: so a press inside the list leaves the keys that scroll to the list.
9. **`keyboardTo` takes nothing away at a `blur` that is the window's,** one that comes while `document.hasFocus()` is false: the element has the keyboard again when the window is back.
10. **"Go to the newest message" leaves the keyboard on the box where a key pressed it, or a mouse,** and a finger's press moves nothing: on a phone a box that takes the keyboard may bring up the one on the screen, over what the reader went to read. A press by a key is a `click` whose `detail` is 0, in a browser as in the component tests; whether the main pointer is a finger is asked at the press. The first build of this moved nothing at a mouse's press either. Measured on it, in the three engines alike: with the keyboard in the box, that press left it on nothing, since the press itself takes it off the box, while after Enter and Space it was on the box.
11. **Escape puts away the list that lies over a narrow window's chat with the keyboard on nothing too.** It was heard on the element around the page's own, which a key pressed with the keyboard on nothing, on the page's body, never comes to. That showed once a press on words in the list left the keyboard on nothing (8). Measured on the first build, at 390 px, in the three engines alike: the list opened, Escape put it away; the list opened, a press on its heading, and after Escape it was there still. So the key is heard on the window, and only while the list lies there, and the keyboard goes on the list's button as before. What has a use of its own for the key stops it, as before: a title being typed, the question before a delete, a menu. Not on the document: React hears every key there, in a browser, so one that is stopped comes no further, and a listener beside React's would hear it all the same.
12. **A link of the header that goes with its own press leaves the keyboard on `main`:** a guest's "Log in" and "Sign up", and "Log in" where nobody has a session (`Who` in `components/chat/chat-app.tsx`). Each is drawn only away from the form it leads to. Measured on the first build, and true before it, in the three engines alike: after Enter on either of a guest's two, the link was gone and the keyboard on nothing.
13. **The repeat of an Enter that is held down sends nothing and presses nothing.** A key that is held down repeats itself, and its repeats come to wherever the keyboard has gone meanwhile. Measured on the build with the twelve above, with the key down for 0.6 to 0.7 s and repeating itself, in the three engines alike: on "Edit", as before this, the question was sent again as it stood; on "Go to the newest message", since this, what the box held was sent; on Stop with words in the box they were sent as the next question, since the button is Send by then; and on Send, as before this, no answer was left on the page, since the button is Stop by then, and the repeats stopped the answer before it had a word. On "Show older conversations", since this, and on "Delete" in the question before a delete, as before it, the repeats followed the row that the keyboard had been put on, in Firefox and WebKit, and not in Chromium. So in the box an Enter that would send sends only at its own press, and its repeat is taken for nothing, with no line written either (`onKeyDown` in `components/chat/composer.tsx`). And on a button, a link, a folded line or what has a button's role, the repeat of an Enter is no press, anywhere on the page: `ChatApp` hears every key before what it came to, and has the browser carry out nothing of that one (`repeatsAPress` in `lib/keyboard.ts`). It travels on all the same: a passage's number in an answer, which leads at the key's release, has heard each repeat since it was built ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)), and its test failed when the repeat was kept from it. Where Enter writes a line, under a finger or with Shift, its repeats are the browser's as before.

**Tests:**

- **of the components,** each saying where the keyboard is afterwards, and for the box's button, the notice, the delete and the button to the newest message also where it must not move: `components/chat/composer.test.tsx`, `components/chat/chat-app.test.tsx`, `components/chat/newest-first.test.tsx`, `components/usage/usage.test.tsx`, `components/sidebar/sidebar.test.tsx`, `components/sidebar/search.test.tsx`, `components/account/account.test.tsx`, `components/account/instructions.test.tsx`, `components/inbox/inbox.test.tsx` and `lib/keyboard.test.ts`;
- **end to end** (`e2e/keyboard-kept.spec.ts`), with real keys, in Chromium: Stop by Enter, an answer that ends by itself, Enter held down on Send, and on the way to the newest message and on Stop, each with words in the box, older conversations with a page that arrives late, and a row followed in a window 390 px wide. And in `e2e/sidebar.spec.ts`, in that window, Escape from a title being typed, which leaves the list, and after a press on the list's heading, which doesn't: the simulated page's React hears keys on an element inside the body, so that no component test could tell the window from the document.

#### Consequences

- **After a mouse's press on Stop the keyboard is on the box in Chromium and Firefox,** where it was on nothing.
- **Two sentences of other records no longer hold:** that after a press on a found row the keyboard is "on the list's region in Playwright's WebKit", and "on nothing in the narrow window", both in [ADR 0018](0018-the-list-of-conversations-is-the-servers.md), revision "a press on what was found leads to its message". It is on nothing in the first case now, as after any press on a link in that engine, and on `main` in the second.
- **What this leaves:**
    - **after the pointer's press on Stop in Safari's engine the keyboard is on nothing,** where that engine leaves it at any press on a button;
    - **under a finger neither a press on "Go to the newest message" nor the box's button, once it is turned off, moves the keyboard,** which is on nothing then, as it was. What a phone's own keyboard does when the page puts the keyboard on the box was never seen: no engine here has one;
    - **a window that loses the keyboard was measured in Chromium alone:** the other two can't be told to;
    - **some places still leave the keyboard on nothing,** seen in Chromium while this was built: a form's button that is turned off while its request is on its way, where nothing puts the keyboard on a box afterwards, as after a sign-up refused for too many attempts, a password that was changed and a log-out that failed; and, in a narrow window, the delete of the conversation on the page, which puts the list away with the row;
    - **a delete that fails puts the keyboard on its row's button from wherever it is,** the question's box too, as it did;
    - **the two buttons of the question before an API key is revoked are turned off while it runs,** which leaves the keyboard on nothing meanwhile, and once the key is gone the keyboard goes on the next key from wherever it is (`components/account/api-keys.tsx`).
- **A press on Stop with words in the box sent them too,** found while this was built, on the stack built before it: in Chromium and WebKit by a key and by the pointer, in Firefox by the pointer alone. The page has made the button Send by the time the browser does what a press on it does. The question was refused each time, since the conversation was still being answered, and the words came back into the box, which is why Send was off for a moment in the second of the ten places. It is mended the same day, apart from this: [ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "a press on Stop does nothing of its own".

**Why now, and not at the start:** each of these was read in the code or seen in a look since Phase 2, one at a time, and written down as a row of the backlog, beside steps that were about something else. They were measured with real keys, one after another and in the three engines, only today, and side by side they are one fault and not ten.

### 2027-01-01: four places of the list leave the keyboard on something, and take it from nobody

What no longer holds, in the revision "the keyboard goes on where what it was on is turned off or leaves the page", under "What this leaves": that the delete of the conversation on the page leaves the keyboard on nothing in a narrow window, and that a delete that fails puts it on its row's button from wherever it is. The rest there stands.

**Measured** on 2027-01-01, on the end-to-end stack built from `8fe7d37`, with real keys, in Playwright's Chromium, Firefox and WebKit, the three alike:

1. **A found row with the keyboard on it goes when other rows arrive, and the keyboard is on nothing.** So it was where the box's words changed under it by a script, and by its reader's own hand: "b" found two conversations, an "i" was typed and Tab pressed twice within the search's pause of 300 ms, which put the keyboard on the first row, and once "bi" had its one row, the other one, the keyboard was on the page's body.
2. **In a window 390 px wide, the delete of the conversation on the page left the keyboard on nothing.** A new chat takes its place and the list that lay over the chat goes, so that there was neither a row nor a list to put it on.
3. **A delete that failed put the keyboard on its row's "Delete" from wherever it was.** The server answered 500 after 1.5 s, and its reader had gone on to the question's box meanwhile and typed "abc": the "def" typed after the failure never reached the box. With nothing done meanwhile it went on that button too, which is right.
4. **A rename that was saved did the same,** with its row's "Rename". Found while the third was read.

**Decided:**

1. **From a found row that leaves the page the keyboard goes on the search's box,** whether other rows take its place or none, and from that row alone: a row that is found again keeps it, wherever it stands by then. So it does from the button for older ones, which goes with the rows where other words find none; where that button is only hidden, with the last page, it puts the keyboard on a row itself, as before. Whether the keyboard is on either is asked right before the page changes, by `getSnapshotBeforeUpdate`, as `OlderOnes` asks it (`RowsThatGo` in `components/sidebar/search.tsx`).
    - **Not by each row, in the clean-up of a layout effect,** as the notices do it: React's StrictMode, as in `make dev`, undoes and runs again the effects of a component that has just come, and the button for older ones may have put the keyboard on that very row in the same commit. The row would have sent it to the box.
2. **Once a delete is drawn, a keyboard that is on nothing with no list on the page goes on `main`,** the one element that is there through all of it: where the list went with the conversation, and where its reader put it away while the server was asked. Where the list is there, as before, on the row that takes the deleted one's place, the one before it, or the list's region (`remove` in `components/sidebar/sidebar.tsx`).
    - **Whether a list is on the page is the page's to say** (`listPlace` in `components/chat/chat-app.tsx`), asked once the delete is drawn. The list that "Delete" was pressed in knows only that it is gone itself: put away and brought back meanwhile, another one lies over a narrow window's chat, and the first build of this put the keyboard on `main`, under it. There a keyboard on nothing stays as it is, as before.
3. **The keyboard goes back to a row's button from nothing alone,** after a delete that failed, a rename that was saved, and either given up (`components/sidebar/row.tsx`). Where it was in the row still, in the title's box or on a button of the question, it is on nothing once that has left the page. Whoever went elsewhere meanwhile keeps it, with the rest of what they type.
    - **An Escape pressed while a rename is being saved gives nothing up, and is forgotten.** It was kept for later: where that rename then failed, and its reader left the box by a press elsewhere, the button took the keyboard. Read in the code while this was built.

**Tests:** of the components, `components/sidebar/search.test.tsx` and `components/sidebar/sidebar.test.tsx`, each saying where the keyboard is afterwards, and where it must not move from: a row that is found again, the question's box, and a row that the button for older ones has just put it on, in StrictMode. End to end, in `e2e/keyboard-kept.spec.ts`, with real keys in a window 390 px wide, the delete of the conversation on the page.

**Measured on what was built,** on 2027-01-01, on the end-to-end stack built from the tree, with the same keys, the three engines alike:

- from a found row that went, by a second hand and by its reader's own, the keyboard was on the search's box;
- after the delete of the conversation on the page, at 390 px, it was on `main`;
- after a delete that failed and after a rename that was saved, each answered 1.5 s late with "abc" typed in the question's box meanwhile, it was in that box still, which held "abcdef" once "def" was typed. With nothing done meanwhile it was on the row's button, as before;
- the button for older ones that goes with the rows, and a list put away and brought back while a delete runs, are held by the component tests alone: neither was looked at in a browser;
- **mistakes planted** in a copy of the tree, with nothing planted first, which passed: nine in the component tests, one at a time, each failed one: a found row that goes moving nothing; every draw of what was found, and a row that stays, putting the keyboard on the box; the button for older ones not asked; the keyboard put nowhere after a delete that leaves no list; `main` taking it though a list is on the page again; a row's button taking it back from wherever it is, and never; and an Escape during a save remembered. And one in a stack built from the copy, the keyboard put nowhere after the narrow window's delete, which failed the test with real keys.

**What it leaves,** of the places that the revision above names: a form's button that is turned off while its request is on its way, and the question before an API key is revoked. And one that neither revision measured, which the review of this one read in the code: a row of the list itself, and not a found one, that goes with the keyboard on it where the list is read again and its conversation is no longer in it, as at the window's return after a delete in another window, or after a rename that the server answers with a 404 for that reason, which takes the title's box with the row. The keyboard is on nothing then, as before this.

### 2027-01-01: with forced colours, no row moves, what the pointer is over has an outline, and code within a line has a line

What no longer holds, in the revision "with forced colours, what stood apart by its ground has a line": under "Left as they are", that the rows move by two pixels when another conversation becomes the current one, that "a line on every row would tell none apart", that code within a line and the place of a picture that isn't fetched lose their ground and keep their letters, and that nothing stands in the place of the grounds under the pointer. The other three there stay, by decision now (4, below).

#### Context

Where a system's own few colours take the place of the page's (`forced-colors`), what that revision left was looked at again. Measured on 2027-01-01, on the end-to-end stack built from `49b2ca8`, in Playwright's Chromium 158 and Firefox 159, told that colours are forced:

- **The current conversation's row was 38 px high and every other 36,** so the rows under it moved by 2 px when another became the current one, in both.
- **Nothing showed what the pointer was over,** where the page's own colours show it by a ground or by the colour of its words: "Edit", the thumbs, "Try again", a row of the list, the theme's choices, the markdown library's buttons. Chromium by itself gives the line of a button or of a box that has one the system's `Highlight` under the pointer, `rgba(5, 0, 73, 0.8)` in its emulation; what has no line showed nothing.
- **In the menu of models, opened by a press, the row that had the keyboard showed nothing** until a key was used: a ground says it with the page's own colours, and after a press of the pointer the browser doesn't say that the keyboard is to be shown.
- **Code within a line and the place of a picture that isn't fetched** had the page's ground and no line.
- **A usage level close to its limit** had the colour of every other level. So has the browser's own meter in Chromium: a good, a worse and a bad level of a `<meter>` are each `rgb(5, 0, 73)` there, where they are green, yellow and red with its own colours.
- **The keyboard was shown at each of its four stops in an answer,** a formula, a table, a block of code and a diagram as written, by an outline of 2 px in a colour of the system's: nothing to build.

#### Options considered

**For the rows:**

1. **A line of no colour around every row,** and the current one's in a colour.
    - Con: a system colours a line that is transparent, so every row's would be seen, and none told apart.
2. **An outline around the current row in its line's place,** which takes no room.
    - Con: an element has one outline, and the keyboard's is one too, as the pointer's is now: the current row would be told apart only while neither is on it.
3. **A line around every row, in the colour of the page's ground,** and the current one's in the colour of its words (chosen).

**For what the pointer is over:**

1. **A class on each component that shows it.**
    - Con: 32 places of the app's own, each later one to be remembered, where nothing but looking finds one that was forgotten; and the markdown library's controls, whose classes the page can't write.
2. **A rule by the element's kind,** every button and every link.
    - Con: it would outline a link in a sentence too, which shows nothing under the pointer with the page's own colours.
3. **A rule by the text of the class** that gives a ground, or another colour of the words, under the pointer (chosen).

#### Decision

1. **Every row of the list has a line where colours are forced, in the colour of the page's ground, and the current one's is in the colour of its words, as it was.** `forced-colors:border forced-colors:border-background`, and for the current one `forced-colors:aria-[current=page]:border-current`. `--color-background` is the system's own `Canvas`, which a system leaves as it is. So a row is as high as any other, and none moves. The found rows and the links under the list, "Instructions" and "Inbox", have the same.
2. **What the pointer is over has an outline of 1 px in the system's `Highlight`, inside its edge, by one rule** (`app/globals.css`), for whatever has a class whose text holds `hover:bg-` or `hover:text-`. And by a second one, what holds the keyboard and has a class with `focus:bg-`: the menu's row that a press put the keyboard on.
    - **By the text of the class:** what shows the pointer by a ground with the page's own colours is just what has such a class, the library's controls among them, and a control written later needs nothing remembered.
    - **Not where the keyboard is shown** (`:focus-visible`): there the outline is what it is with the pointer away. The first build had no such word, and relied on the layer below: the review read that the markdown library's buttons name no outline, so that what shows the keyboard on them is the browser's own, which a rule of the page's outweighs in whatever layer it stands. Measured then, in Chromium: with the keyboard on "Copy table" and the pointer over it, the browser's `1px auto` at the edge became the pointer's 1 px solid inside it; and around a row's pencil, whose classes name an outline and no place for it, the keyboard's 2 px moved inside the edge by 1 px.
    - **In the base layer,** which every utility outweighs: an outline that a class draws around an element that hasn't the keyboard itself is the one that is drawn under the pointer too, as around the theme's choice, whose label shows the keyboard that is on the button in it. Outside a layer the rule would outweigh that one.
    - **`Highlight`** is the system's colour for what is picked out, and the one Chromium gives a button's line by itself. It is named in the stylesheet's part for forced colours alone, where no colour of the page's is seen.
    - **Inside the edge:** outside it, a row's outline would be cut off by the list's edge.
    - **Not for what is turned off,** `disabled` or `aria-disabled`, and only where the pointer can hover, as Tailwind's own `hover:` has it.
3. **Code within a line, the place of a picture that isn't fetched and the command in the notice that a model isn't ready have a line there:** the first by a rule in `app/globals.css`, since its classes are the library's, the other two by their classes.
4. **Kept as they are, by decision:**
    - **a usage level close to its limit.** Its share in figures stands beside it, a system's theme takes a warning's colour away on purpose, and the browser's own meter has one colour for every level there;
    - **"Delete" in the question before deleting,** told from "Cancel" by its word, for the same reason. A mark by a colour of the system's was the first option of 2026-11-23, and not taken then;
    - **"Show older conversations" and a password's "Show"** are words at rest, as they are with the page's own colours, where "Edit" and "Try again" are words too. Under the pointer they have the outline.

**Tests:** end to end (`e2e/forced-colours.spec.ts`), with the browser told that colours are forced. Of three conversations every row has a line, the current one's in the colour of its own words and the others' in that of the page's ground, both read from the page, and no row's top changes when another one becomes the current one; a found row's line and that of the link to the instructions change their colour and not their width. Code within a line and a picture's place each have a line. Under the pointer "Edit", "Good answer", another conversation's row and the library's "Copy table" have the outline, 1 px inside the edge in the colour the page computes for `Highlight`, and none once the pointer is away; Send has none while it is turned off, nor has a button that is given `aria-disabled` by hand; with the keyboard shown on it, "Edit", a row's pencil and the library's "Copy table" each have under the pointer the outline they have with the pointer away, which is none of the pointer's; the label of the theme's choice keeps its 2 px under the pointer while the keyboard is on the button in it; and in the menu opened by a press the row with the keyboard has it, and so has another under the pointer, until an arrow key gives the next row the keyboard's own. With the page's own colours there is none of it. The command in the notice has no test: every model of that stack can answer, and none is run by Ollama, whose models alone have a command to show.

**Measured on what was built,** on 2027-01-01, on an end-to-end stack built from this change, in Playwright's Chromium 158 and Firefox 159 told that colours are forced, and beside them with the page's own colours, in a context of the browser's made for each: Playwright's Firefox keeps colours forced on a page that was opened with them.

- **The rows:** three, each 38 px high, at 133, 173 and 213 px whichever was the current one, in both; the current one's line in the colour of its words, which is the system's for a link in Chromium, `rgb(0, 0, 159)`, and `rgb(0, 0, 0)` in Firefox, and the others' `rgb(255, 255, 255)`, the page's ground. The link to the instructions was 38 px high at its place and away from it, and the theme's group under it at 834 px both times. With the page's own colours the rows were 36 px each, at 133, 171 and 209, with no line.
- **Under the pointer,** an outline of 1 px solid, 1 px inside the edge, in `Highlight`, which is `rgba(5, 0, 73, 0.8)` in Chromium's emulation and `rgb(51, 153, 255)` in Firefox's: on "Edit", "Good answer", "Try again", a row of the list and the current one, a row's pencil, "New chat", the picker's button, "Attach files", "Instructions", the theme's "Dark", and the library's "Copy table" and "Copy Code" once their 0.15 s were over. None on Send while it was turned off, on the question's box or on a link in an answer; none away from the pointer; and with the page's own colours none at all, in both.
- **Where the keyboard was shown,** the outline was the same with the pointer over it as away, in both: on the library's "Copy table" the browser's own, `1px auto` at the edge in Chromium and `3px auto` in Firefox; on a row's pencil 2 px at the edge; on "Edit" and "Good answer" 2 px, 2 px outside it; and around the label of the theme's "Light", with the keyboard on the button in it, 2 px, 1 px outside.
- **The menu of models,** opened by a press: the row with the keyboard had the 1 px in `Highlight`, and so had another under the pointer; after an arrow key, with the pointer away, the first had none and the next the keyboard's 2 px.
- **Code within a line** was 165.7 by 22 px there and 163.7 by 20 with the page's own colours, the place of a picture 187.4 by 26 and 185.4 by 24, and their paragraph 74 px and 73, in Chromium; in Firefox the paragraph was 74 and 72.5.
- **The command in the notice that a model isn't ready,** with the list of models changed on its way to the browser, so that the one that answers was one of Ollama's that isn't downloaded: 191 by 22 px with a line of 1 px there, and 189 by 20 with none with the page's own colours, in Chromium; 191.1 by 23 and 189.1 by 21 in Firefox.
- **Mistakes planted** in a copy of the tree, a stack built from each group of them, with nothing planted first, which passed: fourteen of this revision's, in eight stacks, each of which failed its test at the line that is there for it. The current row alone with a line; a found row's line, and that of the link to the instructions, only once it is the current one; the current row's line in the ground's colour too; no rule for the pointer; the rule outside the base layer, which the theme's label failed; the rule for what is turned off too, and for what says so by its attribute; for what the keyboard is shown on, which a row's pencil failed by 1 px; at the edge, and not inside it; with the page's own colours too; no rule for the menu's row that a press put the keyboard on; and no line around code within a line, or around a picture's place.

#### Consequences

- **Every row is 38 px high there,** where the current one alone was: a list has 2 px less room for each of the others. With the page's own colours nothing changes.
- **Code within a line and a picture's place are 2 px larger there,** in both directions: tried by hand, code of 163.7 by 20 px became 165.7 by 22, the place of a picture 185.4 by 24 became 187.4 by 26, and their paragraph of three lines went from 73 to 74 px in Chromium, and from 72.5 to 74 in Firefox.
- **What shows the pointer otherwise than by such a class has no outline by itself,** as by a rule written by hand, and a class that is spelled otherwise one day loses it: the test holds four kinds of control, and no more. What is set apart by its ground at rest still needs its line, and is found by looking.
- **With the pointer on a row's pencil or bin the outline is that button's alone,** where with the page's own colours the row keeps its ground besides: the rule asks each element of itself, and the two stand beside the row's link.
- **A button of the markdown library's comes to its outline over 0.15 s,** as it comes to its colour: its classes change everything over that time (`transition-all`). A look that read it at once took the colour on the way, that of the words, for the one it ends in, and the first form of this record said so: read again 0.6 s later it is `Highlight`, as the others', which the test waits for.
- **Not seen with a system's own contrast theme,** only with the browsers' emulation of forced colours.

**Why now, and not at the start:** each of these was seen on 2026-11-23, and the menu's rows on 2026-11-27 ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)), named and left, a row of the backlog each. The step of accessibility is where they were placed.

### 2027-01-01: the last of what is pressed has 24 px, and 44 px was weighed and not built

What no longer holds, in the revision "under a finger, and in a window as narrow as a phone's", under "What this leaves": that the addresses a call read or found, and the links "Back to the inbox" and "How to set up a model", are a line high still. [ADR 0103](0103-an-accessibility-checker-walks-the-pages-places-in-the-end-to-end-tests.md) says the same of them, under "What was mended", where the folded lines under an answer got their 24 px.

#### Context

Measured on 2027-01-01, on the end-to-end stack built from `49b2ca8`, in Chromium 158:

- **each address that a call read or found was a link 16 px high,** 32 where it folds, and from the top of one to the top of the next there were 18 px where neither has a title, and 34 where the next one has;
- **"Back to the inbox" was 114 by 17 px,** alone in a paragraph 20 px high. "How to set up a model" stands the same way in its notice, which that stack can't show;
- **44 px, by level AAA of WCAG 2.2 (2.5.5) and Apple's own measure,** in a window 390 by 664 px under a finger: the chat had 12 things to press, all of them under 44 px in a direction, and 22 of 23 with the list over it; none under 24. With 44 px asked of each by hand, one exchange of a question and an answer was 60 px higher, the log 368 px where it was 308, 20 each for the line of "Edit", the thumbs' and that of "Try again"; the header 61 px where it was 51, the box's form 104 where it was 94, and a row of the list 46 where it was 38. Nothing scrolled sideways, at 390 or at 320 px.

#### Options considered

**For the addresses:**

1. **Their 24 px alone,** the places 2 px apart as they were.
    - Con: two addresses with no title between them would lie on each other by 6 px, and a finger there would open the later one.
2. **Their 24 px, and the places of a call 8 px apart** (chosen).

**For 44 px:**

1. **44 px for everything that is pressed, where the main pointer is a finger.**
    - Pro: fewer presses that meet the one beside the one that was meant.
    - Con: in a window 664 px high every answer gives 40 px of the conversation's room to its buttons, and the last one 60; the header and the box take 20 more; and there are two layouts, by the pointer, each to be held in the tests.
2. **24 px for everybody, held by the tests** (chosen).

#### Decision

1. **Each address a call read or found is 24 px high at the least** (`Calls` in `components/chat/message.tsx`): 4 px around its words, taken back by a margin, as the folded lines have them, with the keyboard's outline drawn inside those 4 px. Over its words those 4 px lie on the line above, the place's own title or the call's sentence, neither of which is pressed: a press on the lowest 4 px of a title opens its address. The places of one call are 8 px apart, so that two addresses with no title between them are 24 px from top to top, and neither lies on the other. Nothing else of an opened list moves, and a long address folds where it did.
2. **"Back to the inbox" and "How to set up a model" are 24 px high,** 2 px over their line and 2 under it, from the empty room around them: the paragraph each stands in is 20 px high, as it was. Each by classes of its own. What the forms' links share (`TEXT_LINK` in `components/account/form.tsx`) is as it was, since others of them stand in sentences.
3. **44 px is not built.** The page holds the 24 px of level AA (2.5.8).

**Tests:** end to end, the walk of `e2e/phone.spec.ts` has three places more, each held to what the others are: a chat of the inbox that isn't there, with "Back to the inbox"; what an answer's tools did, opened; and the passages under an answer, opened, with one of them opened to its text. The last two are a test of their own, so that the time a file takes to be read isn't the first one's. **No test holds the addresses:** that stack's search engine is cut off and finds nothing, and a page that its tool can read is one of the web, which a test asks nothing of. Nor does one hold "How to set up a model", since each of that stack's models can answer. A look does both.

**Measured on what was built,** on 2027-01-01, on an end-to-end stack built from this change, in Chromium 158 and Firefox 159, in a window 390 px wide:

- **an address that the stack's tool read,** one page of the web asked for the look, `https://example.com/`, under "1 page read": a link 126.7 by 24 px, in both;
- **four addresses written into that opened list by hand, with the component's classes,** the second and the third without a title and the fourth one that folds: each 24 px high, and 40 the one that folds; 24 px from the top of one to the top of the next where no title is between them, and 40 where one is; none lying on another; the item that holds them 154 px high, where it was 136. The keyboard's outline on one: 2 px, 2 px inside its edge;
- **"Back to the inbox"** was 114 by 24 px in a paragraph 20 px high, at a chat of the inbox that isn't there. The accessibility checker, asked by hand at that place, was sure of nothing;
- **"How to set up a model",** with the list of models changed on its way to the browser, so that the one that answers wasn't ready: 144.5 by 24 px in a paragraph 20 px high, in a window 1280 px wide and in one of 390, where the page scrolled sideways by nothing; 145.2 by 24 in Firefox;
- **mistakes planted** in a copy of the tree, a stack built from each, with nothing planted first, which passed: two of this revision's. "Back to the inbox" as high as its words, at which the walk failed with "114.0 x 17.0 px"; and the folded line of what the tools did as high as its words, at which the second test of the walk failed with "109.4 x 16.0 px".

#### Consequences

- **An opened list of places is higher:** 24 px for a place without a title where it took 18, a third more, and 40 where it took 34 with one.
- **Most of what is pressed stays under 44 px in a direction,** which the page of [known limitations](../known-limitations.md#a-narrow-window-or-one-that-changes-size) says.

**Why now, and not at the start:** the survey of 2026-12-31 didn't come to these three, and named them and the 44 px when it was done, a row of the backlog each for the two. The step of accessibility is where they were placed.

### 2027-01-02: the box's row folds with large letters

What no longer holds, in the revision "under a finger, and in a window as narrow as a phone's", under "What this leaves": that "with letters at 200 % in a window 320 px wide, the box's row has no room: "Think" lies under "Attach files"". The row of the box a question is written in holds the picker of the model, the switch for reasoning, "Attach files" and Send, and was one line in any width ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)).

**Measured before,** on 2027-01-02, on the end-to-end stack built from `ebade91`, in Chromium 158, Firefox 159 and WebKit 27.2, the same in each, by the size of the root's letters: at 320 px the picker's title had 30 px at 16 and none from 18 on; from 21 the picker lay under the switch, and from 22 the switch under "Attach files", by 4 px, by 31 at 24 and by 66 at 32. At 390 px something lay under something from 28 on.

**The row folds by the least width of what is in it,** and asks neither the window's width nor the letters' size (`components/chat/composer.tsx`):

- **the picker and the switch have 7rem together at the least,** the picker's 2.5, a gap, and the 3.75 of "Think": where the row has less for them, "Attach files" and Send go under them, at the right end still;
- **the picker has no more than the switch and the gap leave it,** so that a long title gives way, as it did, and doesn't push the switch under it;
- **where the whole row has less than 7rem,** the switch goes under the picker, which then has the line to itself;
- **at ordinary letters nothing changed:** one line, 34 px high, at 320 px too, the title giving way first;
- **without a picker the row never folds.** An installation that offers one model has the row it had, whose words fold within the switch's label.

**What was built instead of other ways:** a smaller least for each part had nothing left to give, the title being gone by 18 px; and a row that always folds in a narrow window would be a line higher for everybody at 320 px, where ordinary letters have room.

**Known, and left:**

- **with letters that large in a window that narrow, the box is a row higher once the models are read** than before, when the picker isn't there yet: the page moves once then. At ordinary letters nothing moves, as before;
- **past 32 px the row's end has no room in a window 320 px wide.** "Attach files" and Send never give way, and stand side by side: measured on what was built, in the three engines, nothing is out of place up to 34 px; at 36 px Send reaches 18 px out of the box, and at 40 px 55, where the page scrolls sideways by 17. At 390 px nothing does up to 40 px, and at 48 Send is 59 px out. 32 px is twice the ordinary size, which is as far as WCAG 2.2's 1.4.4 asks a page's words to grow;
- **under 292 px of width the row is two lines at ordinary letters too,** from 290 px on: narrower than the 320 px the page is held to.

Held by `e2e/phone.spec.ts`, at 320 and at 390 px with letters from 16 to 32 px, with a short title and with a long one: no part of the row on another or out of the box, nothing sideways, one line of the same height at 16 px, and at 32 px three lines at 320 px and two at 390; and, at 320 px with letters of 32 px, a model that can't reason has its title whole. In Chromium alone: a look in the three engines did the rest, on what was built, and found the same in each, by the size of the letters.

**Mistakes planted** in what only a browser's styles show, in a scratch copy of the tree, two to a build of the end-to-end stack: a row that never folds, one whose left group has no least width, a picker that keeps room for a switch that isn't there, and a left group that never folds itself. The first three failed their line. The fourth failed nothing at first, since the test asked only for more than one line at the largest letters: it says how many now, and the mistake fails it.

### 2027-01-02: the line under the box is of the model that answers, whoever counted, and its bar gives way before its words

What no longer holds: in the revision "the page says how full the model's window is", that "when the newest figure is another model's, the line says nothing: those are tokens of another window"; in the revision "the page says which model answered", that the line "says a figure over the window of the model that counted it: the model that answers, or one that stands in for it. Any other model's figure says nothing, as before"; and in [ADR 0032](0032-the-reader-chooses-the-model-that-answers.md), that the line "says nothing of another model's figure".

**What was seen,** on the page before the change, in a window 1280 px wide, on the end-to-end stack: its default model "Fake model" has a window of 8,192 tokens; "Away" one of 4,096, a server that isn't there, and the default model to stand in for it; and "Local" one of 8,192, and nobody that stands in for it.

| What was done | The line said |
|---|---|
| the default model answered | `under 1% full · 65 of 8,192 tokens` |
| then "Away" was chosen, and nothing asked | `under 1% full · 65 of 8,192 tokens`, where Away's own window is 4,096 |
| "Away" was asked, and the default model answered in its place | `under 1% full · 70 of 8,192 tokens`, the window of the one that stood in |
| then "Local" was chosen | nothing |
| in a new chat, a question of 5,500 words to the default model | `92% full · 7,604 of 8,192 tokens · start a new chat soon` |
| then "Away" was chosen | the same: nothing said that the conversation was larger than Away's window |
| then "Local" was chosen | nothing |

So the line was empty right after a change of model, when a reader needs it most, and where models stand in for each other it changed its window with whichever answered last, which nobody can see in the line.

**Whose window the line is of:**

1. **That of the model that counted the figure,** where it is the one that answers or stands in for it, and nothing otherwise, as it was.
    - Pro: a model's tokens are only ever said of that model's own window.
    - Con: the two things above.
2. **That of the model that answers, whoever counted,** with an estimate said as one. Chosen: the reader's choice, or the model that costs nothing while a usage limit is reached, is the one thing the line can be about without changing under its reader. Each model counts tokens its own way, so one model's count over another's window is an estimate; and an estimate that says so is worth more than an empty line.

**What the line says** (`contextFill` in `lib/chat/context.ts`):

- **The figure is the newest one that a turn of the conversation has,** found as before: a turn that runs, was stopped or failed has none, and the one before it stands.
- **The room is always the window of the model that answers,** as the list of models says it. So the line follows a choice in the picker at once, before any question is sent.
- **"About" stands before the share where another model counted,** as in "about 39% full · 3,214 of 8,192 tokens": once in the line, the count of tokens as it is, and the same in the meter's words for a screen reader, "about 39% full: 3,214 of 8,192 tokens". "Under 1% full" is said without it, since a bound is loose already, and "about under" is no English. A turn whose record names no model that answered is taken for the asked model's, as before.
- **That a new chat is due soon goes by the same share.** So a model whose window is smaller than what the conversation takes already says "about 100% full" and "start a new chat soon" as soon as it is chosen.
- **Nothing is said** while no turn has a figure, and while the models aren't read, as before.

**The bar gives way before the words.** "Should the words still not fit, the bar gives way first, down to 16 px, and then the words end in "…"" was the rule of the revision "the page says how full the model's window is", and not what the page did. The bar's factor for giving way was 100 and the words' 1, and a browser shares what a line has too little between the two in proportion, from the first pixel on: so the words lost a little as soon as the bar did, and any loss at all ends them in "…". In a window 320 px wide the page said "under 1% f…", with the bar at 72 px of its 96. Until the switch for the chat's tools came into the line ([ADR 0072](0072-the-page-has-a-switch-for-the-chats-tools.md)), that window left the line 288 px, where nothing had to give way (worked out). The end-to-end test in such a window saw nothing of it: its share, "92% full", is short enough to leave the bar whole, and it compared whole pixels.

- **The bar's factor is 100,000,** so that the words' part of what is missing is under the smallest length an engine lays out, 1/64 px. 9,999 measured as nothing too, and 1,000 didn't (below). The larger is taken, since the part grows with the words' length. Nothing else of the line changed.

**What it costs,** each worked out from the rule:

- **a count is said of a window that it wasn't counted for:** how far one model's tokens are from another's isn't known to the page, so "about" says no more than that;
- **a conversation that has outgrown the chosen model's window, and that a model with more room goes on answering in its place, keeps the line at "about 100% full" and "start a new chat soon":** true of the model that was chosen, and the line under each answer says which one answered;
- **a model with less room than the chosen one, answering in its place, can be nearly full with nothing said of it here.** An answer that ends at that model's window says so (revision "the page says which model answered");
- **the menu of models says nothing of a model's window against the conversation:** the line says it once the model is chosen.

**Tests:**

- **the rule** (`lib/chat/context.test.ts`): the count of the model that answers, without "about"; of one that stood in for it, of one it doesn't name, and of a turn that left its question open, each of the window of the model that answers, with "about"; a turn whose record names no model; the newest figure, and not the newest of the model that answers; nearly full by that model's window alone; and the words at 0 %, under 1 %, 1 % and 100 %;
- **on the page** (`components/chat/context-meter.test.tsx`, `components/chat/model-picker.test.tsx`): a stand-in's answer as it arrives; another model chosen, which changes the line with no question sent, and the first one chosen again; one whose window is smaller than the conversation, to a screen reader too; the model that costs nothing at a usage limit, until it has answered itself; and the place, empty, before the models are read;
- **end to end:** "Away" chosen after an answer of the default model's, then asked and answered in its place, then a reload, the line of 4,096 each time, and in a window 320 px wide the words no longer than their box by as much as 0.01 px, with the bar narrower than its 96 px (`e2e/context.spec.ts`): no loss of an engine's smallest length is let through, since Chromium, which the test runs in, still drew the words whole at one that Firefox and WebKit cut them at (below); a turn that asked "Away" while the page's model is the default one (`e2e/stand-in.spec.ts`); and a question too large for the chosen model's room, said of that room (`e2e/room.spec.ts`).

**How to reverse it:** `contextFill` given the list of models again, with the window of the model that counted; the bar's factor in `components/chat/context-meter.tsx`; the tests above, and the sentences in `conventions/web/answers.md`.

#### Measured

On 2027-01-02, on the end-to-end stack built from `191e0a7`, the page before the change, in Chromium 158, Firefox 159 and WebKit 27.2, which agreed in every figure to a quarter of a pixel:

- **what the line said,** in the table above;
- **the line in a narrow window,** after a first short answer: at 320 px its place was 202.9 px wide and the bar 72.0, and the box of "under 1% full" 73.45 px, where the words are 73.64 px long. At 360 and at 390 px the bar was 96 px, and nothing was cut;
- **the bar's factor tried by hand,** by how much the box was shorter than the words, at 320 px:

    | Factor | "under 1% full" | "about 100% full" |
    |---|---|---|
    | 100 | 0.188 px | 0.359 px |
    | 1,000 | 0.016 px | 0.031 px |
    | 9,999 | 0 | 0 |
    | 100,000 | 0 | 0 |

    With letters as wide as Verdana's, "about 100% full" was whole at 100,000 too, the bar at 44.8 px;

- **the longest words there can be, by hand,** "about 100% full" of a window of 1,048,576 tokens, at the two widths of the line where a part of them comes in: at 384 px, with the tokens, the bar was 58 px, and 29 with the wider letters; at 576 px, with the words about a new chat too, 96 px, and 76. Nothing reached out of the line.

After the change, on the stack built from the tree of this revision, in the same three engines, which agreed:

- **what the line said,** in the states of the table above, in their order: `under 1% full · 65 of 8,192 tokens`; with "Away" chosen, `about 1% full · 65 of 4,096 tokens`; once the default model had answered in its place, `about 1% full · 70 of 4,096 tokens`, and the same after a reload; with "Local" chosen, `under 1% full · 70 of 8,192 tokens`; after the long question, `92% full · 7,604 of 8,192 tokens · start a new chat soon`; with "Away" chosen, `about 100% full · 7,604 of 4,096 tokens · start a new chat soon`; and with "Local", `about 92% full · 7,604 of 8,192 tokens · start a new chat soon`;
- **the line in a narrow window,** after a first short answer: the box of "under 1% full" as long as the words, with the bar at 71.8 px in a window 320 px wide, 91.8 at 340 and 96 at 360; and that of "about 100% full" at 320 px, the bar at 57.1 px, and at 44.8 with letters as wide as Verdana's;
- **how small a loss cuts the words,** the bar's factor set by hand, at 320 px: at 1,000, where the box was 0.016 px short by Chromium's measure, 0.017 by Firefox's and 0.010 by WebKit's, Chromium drew "under 1% full" whole, and Firefox and WebKit drew "under 1% f…"; from 3,000 on the box was as long as the words in all three.

### 2027-01-02: a place is a share of its block in a window of another width, the list's button stays, and the pointer's place is never asked of an element around it

What no longer holds: in the revisions "a conversation opens where its reader left it" and "fewer messages at once, the end without a wait, the place kept over a reload", under "What it leaves", that in a window of another width the place is the same block and the offset into it is in pixels; in the revision "nothing is added after an element that holds much", that the button under the list of conversations goes when the last page is read, and is left as it is; in the revision "the keyboard goes on where what it was on is turned off or leaves the page", that the list's button is taken away, where the search's is hidden, and that the clean-up of an effect would do for it: it is hidden too; and in the revision "the keyboard's place is never asked of an element around it", that the row is still asked whether the pointer is on it, and that the fourth form its check refuses was not measured.

#### Context

Three things that were left each by the revision that met it, and measured anew on 2027-01-02, on a production build of `24a25ca` with the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2 (the figures are under "Measured"):

- **A conversation opened again in a window of another width was at the right block and the wrong line.** In a narrower window the same words stand in more lines, and the same number of pixels into the block is another line: up to 18 lines off, from a desktop's width to a phone's.
- **The button for older conversations left the page when the last page was read.** The rows' element is then the last one of its parent, and Safari's engine works out the style of every row anew.
- **The styles asked an element around for the pointer in five places.** Three were a row's of the list, for its link's ground and room and for its buttons. Two are the markdown library's, for a picture's overlay and for the button that downloads it, which no element of the page ever has, since an answer shows no picture. `:hover` is true of every element around the one the pointer is on, and that engine worked out much of the page anew as the pointer crossed from the list into the conversation.

#### Decision

**A place keeps how high its block was, and how wide the column of the conversation,** `high` and `wide` beside `offset` (`Spot` in `lib/chat/places.ts`), and a conversation opens at it so (`goTo` in `components/chat/follow.ts`):

- **Where the column is another width now,** by more than a pixel, as in a narrower window, and the window's top edge was inside the block, the edge goes the same share of the way down it. The column is the element that grows, which holds the messages and is 768 px wide at the most. It was built by two other widths first, and the review found each wrong, by reading:
    - the block's own: some blocks are as wide as what they hold, as a table that is wider than its box, and one that grew while its answer arrived would be a few pixels wider as its reader came back, in the same window. The share of its new height would be 600 px below the row they had left, for 300 px down a table of 400 that is 1,200 by then;
    - that of the element that scrolls: it is wider with the list of conversations put away, and in a wider window, while the column is as wide as before. A reader 100 px down the last paragraph of an answer that was still arriving, 200 px high, who put the list away and came back to it 600 px high, would be 300 px down it.
- **In a column as wide as it was nothing changed,** whatever the block's height and its own width are now, and however wide the window. A block that grew at its end, as the last one of an answer that was still arriving, has its earlier lines where they were.
- **The block is no further down than one whose own words are at the edge** (`wordsBefore` in `components/chat/follow.ts`). The way down from a message goes to the first element, at each level, whose bottom edge is below the window's top edge. In a paragraph that was a word in bold, code, a link or a formula on a later line, and the place was a number of pixels above that word, at any width. Now the way ends at the paragraph, where such an element begins below the edge with words of the paragraph's own before it, back to the drawn element before it; so it does at an item of a list with words of its own and a list under them. An element that crosses the edge is gone into, as it was, and so is one below it with nothing but blank space before it: that is the place between two blocks, held by what is in view and not by what is above the window, which may be another height when the message is drawn anew. At the same width this moves nobody: the edge is at the same pixel, whichever of the two it is measured from.
- **In pixels still,** at any width: an edge above the block, as between two messages, or past its old end; the place of a message that was found, which is read from no block and has 0 for both sizes; and a way that leads no further than a part of itself, as into a thought that is folded now, by the rule that it had.
- **The tab's copy without the two sizes is none,** by the module's own rule that nothing in it is believed that isn't as it writes it. So a tab that is open over the upgrade opens its conversations at their ends, once.

**The button for older conversations is on the page from the list's first draw,** under the list as under what a search found, `hidden` while there are none: out of sight, no stop of the Tab key, and nothing to a screen reader. Nothing is added after the rows, or taken away from after them. The keyboard goes where it went when the last page is read.

**Where the pointer is, a rule of the styles says by the element it styles or by that element's neighbour,** as it says where the keyboard is:

- **A row says it piece by piece** (`components/sidebar/row.tsx`): its link by `hover:` and by the buttons after it, `has-[~div:hover]:`, its buttons by `hover:` and by the link before them, `peer-hover:`. The row looks as it did in every state. Tailwind keeps its own `hover:` to where something can hover, and not a variant that is written out; so the one that gives the link its ground says it too.
- **The stylesheet holds no rule for the library's two:** Tailwind is told not to write them (`@source not inline(…)` in `app/globals.css`). A rule costs whether or not an element has its class.
- **A check of the built stylesheet holds it** (`e2e/keyboard.spec.ts`), beside the keyboard's. Refused is a `:hover` of an element that the styled one is inside of or a child of, however it is bracketed, and within a `:has()` that of any element but the last one it names. Let through are the styled element's own, an earlier neighbour's, and that of the last element of a `:has()`. Refused is stricter than what was measured, as there: Tailwind's `in-hover:` and a group named by its class alone were not measured.

**The fourth form that the keyboard's check refuses,** a `:has()` that asks one element for another further in, is measured now, and stays refused. By hand in WebKit, under 600 messages, a rule of that form put on the page, the middle of sixteen moves of the keyboard for each of four pairs of controls: the link of a row asking the buttons after it for a button in them, `a:has(~ div:focus-within button)`, 20 to 43 ms of style a move, wherever on the page the move was; `main` asking its form for the box in it, 0 to 7 ms; the body, 7 to 8; a row itself and the conversation's log, 0; and with no such rule, 0. In Chromium 0.2 to 3.3 ms, and in Firefox 1 to 2. So what it costs goes by whom it asks, which nothing in its spelling says.

**Tests:** the place, in a page whose sizes the test makes up (`components/chat/follow.test.tsx`): the share, by the column's width, whatever the block's own and the width of what scrolls are, how far down the way goes, and that a place held by a paragraph opens, at the same width, where one held by the word in it did; and as it is kept and stored (`lib/chat/places.test.ts`); in a real browser, a conversation left in the middle of a paragraph of 200 sentences, with a word in bold and a piece of code further down, in a window 1280 px wide and opened again in one of 390, where the words that were at the top edge are within a line and a half of where they stood (`e2e/code.spec.ts`). The button, in the page before the list is read, hidden, and the same element after the rows once the last page is read (`components/sidebar/sidebar.test.tsx`). The row, with the pointer on its link, on each of its buttons and away, and, where nothing can hover, with no ground for a button that the browser takes for hovered; and the check, held to eighteen selectors it has to refuse, eleven it has to let through and four rules that the test puts on the page (`e2e/keyboard.spec.ts`).

#### Measured

Before the change, by scripts outside the repository:

- **The place,** in a conversation of 100 exchanges, left at three places in a window 1440 px wide, where the column is 768, and opened again through its address: in one of 390, the line that had been at the top edge stood 34 to 425 px below it, 1.4 to 17.7 lines, in the three engines alike; from 390 to 1440, 126 to 387 px above it, 5.2 to 16.1 lines; from 1440 to 1000 or 700, where the column is 712 and 700 px, within 14.
- **The place in a paragraph with a word in bold,** in Chromium, on a build that took the share and still went down to the word: a paragraph of 200 sentences, the word in the 150th, left at the 100th at 1280 px, opened 10 lines off at 390, where the same paragraph without the word opened 0.8 off.
- **The button,** with 300 conversations, 3,605 elements in the list, in WebKit: by real presses on it, the longest frame after each of the first eight was 18 to 24 ms, and after the ninth, with which it went, 39 ms. By hand, a button added after the rows cost 21 ms of style and taken away 18, where the revision that left it had read 9 to 12; one that stays, hidden and shown, 0 to 1. In Chromium 0.3 ms either way.
- **The pointer,** in WebKit under 600 messages, 25,900 elements, by the driver's real mouse, twelve crossings between a row of the list and a message on each load of the page, the longest frame of the 300 ms after each:

    | The stylesheet | The longest frame after a crossing | Crossings over 25 ms |
    |---|---|---|
    | as it was | 17 to 44 ms, the middle of a load's twelve 18 to 32 | 18 of 84 |
    | with no rule that asks a group | 17 to 23 ms | 0 of 84 |
    | with the library's two alone | 17 to 34 ms | 7 of 24 |
    | with none that asks a group, and the row's own written piece by piece | 17 to 26 ms | 1 of 24 |

    In Chromium 17 ms and in Firefox 9 ms a frame, either way. With the last of the four the row looked as it did in the three engines, with the pointer away, on its link and on its first button, by its link's ground and right padding and its buttons' opacity.

On the tree as it is committed, built into the same stack, by the same scripts:

- **The place,** the same conversation and places, in the three engines: from 1440 to 390, the line that had been at the top edge stood within 31 px of it, 1.3 lines; from 390 to 1440, within 44 px, 1.8 lines; from 1440 to 1000 or 700, within 14, as before. Back through the list and loaded again in the same window, at the place, and in a second tab at the end, as before.
- **The button:** by real presses in WebKit, the longest frame after each of the nine was 18 to 28 ms, and 20 after the ninth, with which it goes out of sight. By hand, a button added after the rows, now that one stands there already, 0 to 1 ms of style.
- **The pointer,** three loads of the page in WebKit, twelve crossings each between a row and a message: 17 to 23 ms, none of 36 over 25, and the built stylesheet holds no rule that asks a group for the pointer. In Chromium 17 ms and in Firefox 9, as before.
- **The keyboard,** by real keys in WebKit, four tries, the middle of the longest frames: Option+Tab 19 ms, the menu of models opened 22 and shut 18, six arrow keys in it 18, a model chosen 20 and 22.
- **The row,** a picture of the whole list in 23 states an engine, as the revision "the keyboard's place is never asked of an element around it" took them, the pointer's among them, and six with a system's own colours: 69 pairs with the page as it was, each the same byte for byte, and the same right padding, opacity, ground and outline read from the page in each.
- **An answer of 4,000 words arriving at 300 a second,** the two pages in turns, two rounds of two answers each: the longest frame 38 to 45 ms in WebKit on this tree and 37 to 39 on the page as it was, and 16.8 ms in Chromium on both, with 40 ms of style over the whole arrival on both.

#### What it leaves

- **The same share of a block is the same line only where its parts fold alike.** Read at 1280 px and opened at 390, in Chromium, where a line is 24 px: at five places of a paragraph of 200 sentences, 6 to 28 px off; in one with a tall formula in its middle, 33; and in a table of long cells, 9. An item of a list is further off where its own words fold into more lines and the short items under it don't: 151 px, 6 lines, in one of 60 sentences over 30 such items. A block of code doesn't fold, and a place in one is the same line at any width.
- **A block that grew meanwhile, and is opened again in a window of another width, gets a share of its grown height:** the last one of an answer that was still arriving. That is further off than the pixels were.
- **A window made narrower or wider while the conversation is on the page** is as it was: a place is gone to as a conversation opens, and nothing of this is asked then.
- **The list scrolls 8 px further than it did while there are no older conversations:** the gap over the button is there though the button is out of sight, as it is under what a search found.
- **Both checks read a selector, and time nothing.** A form that one lets through and that engine reads slowly would pass: a new one is measured there first.

#### Looked at the same day, and left as it is

Each on the page as committed (`24a25ca`), by scripts outside the repository:

- **A lone notch of the wheel that WebKit loses is lost by the engine, whatever the page writes.** The revisions "a long conversation opens newest first" and "fewer messages at once, the end without a wait, the place kept over a reload" left it, and its cause had not been looked for. With every wheel, scroll and write of the scroller's place noted, under a conversation of 300 exchanges shown again at its reader's place, a notch turned at a random moment of the first 400 ms was lost in 10 of 48 returns: each time 0 to 14 ms after the write that follows a step of older messages shown above, and never where it came 17 ms or more after one. Of a leg's 256 such writes, 240 were of the place the scroller already had: the engine's own anchoring had moved it as the step was laid out. With those writes not made, through a wrapper of the probe's own, it was lost in 8 of 32 returns, 4 to 12 ms after the step, and kept at 19 ms and more. So a notch that falls in the frame after a step is shown is lost with the page's write and without it, and nothing was changed for it. Chromium and Firefox kept every notch, and the place was right in every return, in the three engines. A conversation of 600 messages shows a step every 30 ms or so for a second and a half; one of ordinary length, two or three in all.
- **A wheel turned in bursts never stands at the top edge of what is shown.** Under 100 exchanges, turned up from the moment the conversation opened, three tries an engine: in bursts of twelve notches with 220 ms between them, 0 ms at the edge, in the three engines; without any pause for 6 s, at the edge after 1.1 s in WebKit and 0.9 s in Firefox, with 10 messages shown, and after 3.0 s in Chromium, with 30, and there until it paused. Counting a reader at that edge as still stays untried, for the reason the revision "fewer messages at once, the end without a wait, the place kept over a reload" gave.
- **What a paragraph after 1,500 lines of code costs is the rules that ask a child for its place.** In Safari's engine the frame in which such an answer ends arriving took 134 to 182 ms, three tries, and by hand a paragraph added after the block 94 ms of style, and taken away 99 (Firefox 9, Chromium 0.3). With the 15 rules of the built stylesheet that ask an element whether it is its parent's first, last or n-th child taken out on the page, 0 to 1 ms. Those are Tailwind's rules for the room between siblings, the app's and the markdown library's alike, and the engine tries them on every element: ending it is a stylesheet with none of them, which is every answer's spacing said another way. Not done: such an answer is outside the numbers the page is held to.

#### Why now, and not at the start

Each was named by the revision that left it, with its figure, and was within the page's numbers. The list's has doubled since it was first read, and the pointer's came to frames of 44 ms, where the page holds itself to 50 (`docs/performance.md`).
