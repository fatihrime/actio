# 0071. The page shows what an answer's tools did, and its sources

- **Status:** accepted
- **Date:** 2026-12-15

## Context

A turn whose request asks for the chat's tools runs the calls its model makes ([ADR 0068](0068-a-turns-model-may-call-the-chats-tools-which-actio-runs.md)): `current_time`, `read_page` ([ADR 0069](0069-the-chats-tool-that-reads-a-web-page.md)) and `search_web` ([ADR 0070](0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md)). Each call is a part of the answer, `dynamic-tool`, stored and streamed in the shape the page's library keeps it (ADR 0068, decisions 6 and 8): its tool's name, its state, the model's arguments (`input`), and what its tool showed (`output`), or the sentence of why it didn't run (`errorText`). ADR 0068's decision 11 left the page drawing nothing of a call: it showed an answer's words, and what it took, and said nothing of what was searched for, which pages were read, or which failed. While a tool ran, an answer that had thought before its call showed its thought and nothing else, for as long as the tool and the next request's first word took: seconds, for a page read.

What the choice had to fit:

- **An answer's `article` is the model's words and nothing else**, a passage's number among them a button the page made of it ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)), so that tests compare an article's whole text with what the model wrote, as many do. What the page says of an answer stands after it.
- **The page already says what an answer waits for,** in one line inside the article, until something of it is drawn: "Waiting for the model…", or "Waiting behind 2 other answers…" at its model's gate ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "an answer waits for the model until it has words"; [ADR 0023](0023-answers-that-wait-their-turn.md), revision "a turn says that it waits, and behind how many answers").
- **What an answer took, and the passages its model was shown, come once its turn has ended,** a frame after its last words, by one wait, in a folded line whose list is drawn once it is first opened ([ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md), revision "the list under a line is drawn once the line is opened").
- **What a tool showed is all the page has of a call:** a page's address and title, a search's query and its results' addresses and titles, a time zone. What the model was told of it, the page's text or the excerpts, isn't kept (ADR 0068, "What is kept of a call").
- **Everything in a call was written by a model or a tool:** an argument may be missing or of another type, an address may be no web address, and an address the fetcher refused may be one inside the installation.
- **How fast a model wrote** is worked out by the page from the turn's record (`figuresOf`), whose counts are its last request's: for an answer of several requests whose server states no time of its own, the clock's span from the first word to the end is the whole turn's, its tools' runs among it, and the rate came out too low (ADR 0068, "Known, and left").
- **No new dependency,** and no change to the API's source.

## Options considered

**Where a call is said:**

1. **In the article, where it happened,** between the thought and the words.
    - Con: the article would no longer be the model's words alone, which tests compare whole and the passages' line reads its buttons from; and a call drawn while the answer arrives would be one more thing that comes and goes in the part of the page the reader follows.
2. **One folded line under the answer, once its turn has ended,** as the passages' line, which opens to each call. Chosen.

**What the page says while a call's tool runs:**

1. **Nothing, as before:** an answer that thought shows its thought, and nothing says that anything happens.
2. **The line that waits,** which says what the call does while its tool runs, and waits for the model after it, until the next request's first thought or word is drawn. Chosen: it is where the page already says what an answer waits for.

**When the list under the line is drawn:**

1. **Always, under every line.**
    - Con: what ADR 0062's revision measured of the passages' lists, most of the elements a long conversation's documents added, for lists nobody opened.
2. **Once the line is first opened, and from then on,** as the passages' list. Chosen.

**A source's address:**

1. **Text alone.**
    - Con: to visit a page the tool read, the reader copies its address.
2. **A link through the markdown component,** which shows the address in a dialog before it opens ([ADR 0016](0016-answers-shown-as-markdown.md)).
    - Con: the dialog is for a link in a model's words, whose words may name another site than its address; and that component is for a model's words alone.
3. **A link whose words are the address itself, whole:** the reader sees where it leads. Chosen.

**How fast the model wrote, of an answer that called a tool:**

1. **As before:** the last request's tokens over the whole turn's time, too low by as much as the tools and the other requests took.
2. **No rate where the model's server stated no time of its own;** with one, as before. Chosen: a figure that can't be right is left out, as the page leaves out any other.
3. **A rate of each request's,** from times the record doesn't keep: a change to the API.

## Decision

**Once an answer's turn has ended, one folded line under it says what its tools did, counted by kind, and opens to each call, with what it looked for and the places it read or found, each a link whose words are its address. While a call's tool runs, the line that waits says what the call does, and waits for the model after it. The page says no rate for an answer that called a tool where its model's server stated no time of its own.**

**1. The words, in one module** (`apps/web/lib/chat/calls.ts`), as the passages' are made in `lib/chat/passages.ts` and the figures in `lib/chat/figures.ts`: pure functions of a message's parts, and nothing else on the page makes words of a call. `input` and `output` are `unknown` to the library: each member is checked where it is read, and one that is missing or of another type is left out of the words.

- **What a call under way does** (`callUnderWay`), of the first of the answer's calls in state `input-available`: a request's calls are all said before the first is run, and run one after another in the order made (ADR 0068, decision 5), so the first that hasn't ended is the one whose tool runs. `Searching the web for “velora saddles”…`, the query with its white space run together, or `Searching the web…` without one; `Reading example.org…`, the host of an `http` or `https` address that `URL` reads, with `, looking for “saddle height”` before the ellipsis where the model gave words to find, or `Reading a page…` for any other address; `Looking at the time…`; and `Using a tool…` for any other tool, never the name a model wrote.
- **What an ended answer's tools did** (`callsOf`), nothing for an answer with no call. The sentence counts the calls that ran by kind, in the order of each kind's first call that ran, and the calls that didn't run last, whatever their tool: `1 web search` / `2 web searches`, `1 page read` / `2 pages read`, `1 look at the time` / `2 looks at the time`, `1 call of another tool` / `2 calls of other tools`, `1 call that failed` / `2 calls that failed`, joined by commas, as `1 web search, 1 page read, 1 call that failed`. A call that didn't run is one that ended in an error, or that has its input and no end in an answer that is over, as a turn given up on keeps one.
- **An item a call,** in the order of the answer's parts, one sentence and under it its sources:
    - a search: `Searched the web for “velora saddles”`, the query it searched, else the one its model wrote, and its results, in their order; with none, `…, and found nothing`;
    - a page read: `Read a page`, with `, looking for “saddle”` where the model gave words to find, and `, from character 7,500` where it gave a whole number above 0 to read from, as a number or as digits in a string; and the page as its one source;
    - the time: `Looked at the time in Asia/Tokyo`, or `Looked at the time` where its tool showed no zone;
    - another tool: `Called look_up`;
    - a call that didn't run: `Couldn't search the web for “velora saddles”.`, `Couldn't read https://example.com/.`, the address as the model gave it, `Couldn't look at the time.` or `Couldn't call look_up.`, each followed by its tool's sentence, as it is, or `It didn't finish.`; no source.
- **A source** is its title, where it has one that isn't blank, and its address; and whether the address may be a link: only where it begins with `http://` or `https://` and `URL` reads it. `http:page`, without the slashes, is none: `URL` reads it as the site `page`, and a browser, in a link, as a path of the site the page itself is on.

**2. The line that waits** (`Answer` and `Waiting` in `apps/web/components/chat/message.tsx`): besides where it stood before, nothing of the answer drawn yet, or its words waiting for the renderer, it stands while the answer is being written and nothing that is drawn, a thought or words, comes after its last call. One line, one `role="status"` element whose words change: a call under way says what it does, the one whose tool runs where several were made at once; else, above 0, how many answers it waits behind, as before, at its model's gate, which a later request of the turn may wait at again (ADR 0068, decision 8); else `Waiting for the model…`. It goes in the draw that brings the next request's first thought or word, the first words the first thing drawn of them, as before. A thought before a call stays open, as the last piece drawn, until the words after it come. An answer without a call waits as before. A long query folds inside the line (`wrap-anywhere`).

**3. The folded line under an ended answer** (`Calls` in `message.tsx`), drawn by `Took` before the passages and the figures: the article, what its tools did, the passages, the figures; without calls, nothing changes. It comes exactly when they do, by the same wait (`useSettled` in `Took`): never while the answer arrives, nor once its last chunk is in and its stream hasn't ended; a frame after the last words of an answer that arrived on the page, in the same frame as the figures; from the first render of a stored one; never under an answer that draws nothing. `Took` is handed the message's own parts. A `details`, closed at first, its open state the browser's own, whose `summary` holds the sentence alone; its list, named "What the tools did", is drawn in the click on the `summary` before the browser opens it, or at the line's own toggle where something else opened it, and from then on. An item is its sentence, then its sources as a list of their own, each its title and its address, as `<a href target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">` whose words are the address, whole, where it may be a link, and as text otherwise: it opens in a new tab that can't reach back into this one, and is sent no referrer; no dialog asks first. A call that didn't run names its address in its sentence, as text: it may be one inside the installation, which the fetcher refused. Everything a tool or a model wrote is React's text, never markdown, never HTML. Quiet as the passages' line and the figures, small, muted and brought close under the answer, `aria-live="off"`; a title, a query or an address wider than the line folds inside a word. Its `summary` and its links show the keyboard as the page's other controls do. It shares no code with the passages' line, whose own is unchanged.

**4. The rate** (`figuresOf` in `lib/chat/figures.ts`, a third argument, whether the answer holds a call): no "tokens a second" for an answer that holds a call where its turn's record has no `generation_ms` above 0. With one, as before, which is the last request's time to write, as `output_tokens` is its count. Every other figure as before.

**5. Nothing else changes:** the API, its description, the request that asks for a turn, which still asks for no tools (the switch is the next step), `isBlank`, `hasWords` and `hasContent`, which go by an answer's text and reasoning alone, the markdown component, and the passages' line.

## Tests

- **the words** (`apps/web/lib/chat/calls.test.ts`): every wording of a call under way and of an ended answer's line and items, one and more of each kind, the kinds' order and the failed calls last, a failed call of each tool, a call still waiting in an ended answer, members missing or of another type (a query that is a number, a `from` of `"7500"`, `0`, `-1`, `1.5`, `"7,500"`, an `output` that is no object, `results` that is no list, a result without an address), addresses that are no web address (`javascript:alert(1)`, `file:///etc/passwd`, words) never a link, and nothing for an answer without calls;
- **the line on the page** (`apps/web/components/chat/tools.test.tsx`, rewritten on purpose: it held that nothing of the calls was on the page): the stored answers of `with_tools.json` and `with_sources.json` and the arriving ones of `tools.sse` and `sources.sse` with the line, closed, its `summary` alone until it is opened, after the article and before the figures, the article the model's words; opened, its list in that click, each item's words, each source's link with its `href`, `target`, `rel` and `referrerpolicy`, and the failed call's address no link; a line opened by its `open` alone; nothing while the answer arrives, nor once its last chunk is in, and the line in the same frame as the figures; nothing under an answer without calls. And the line that waits, with the recorded streams sent a chunk at a time: what a call under way does, under the thought drawn before it, which stays open; `Waiting for the model…` after the call's end, a new step and a piece of words begun with no words yet; one element all along; and gone with the first words;
- **the rate** (`apps/web/lib/chat/figures.test.ts`, `apps/web/components/chat/figures.test.tsx`): no rate by the clock for an answer that called a tool, and the same record's rate where it called none; the rate by the server's own time either way;
- **the recordings** (`apps/api/tests/test_turn_fixtures.py`): `sources.sse`, a turn of three requests whose scripted model searches the web, through a searcher of the test's own that finds three results of fictional sites, then reads one of them, looking for words, through a fetcher of the test's own, and fails to read another, a name its resolver doesn't know, then answers in words; and `with_sources.json`, that conversation read back; read by the real `ai` package (`apps/web/tests/contract/turn-stream.test.ts`), stream and store the same parts, each call in its turn the first with its input and no end;
- **end to end** (`apps/web/e2e/tools.spec.ts`): the three conversations asked with tools there, opened, each shows its line, `1 look at the time` and `1 call that failed` twice, and opened, the time's zone, the refusal of the stack's own address and the failed search's sentence.

## Consequences

- **Easier:**
    - a reader sees what an answer's tools did, what was searched for, which pages were read and which weren't, and can open each place a tool read or found;
    - while a page is read or a search made, the page says so.
- **Harder:**
    - an answer that used tools has one more line under it, and its line that waits comes and goes with each call;
    - the rate is said of fewer answers.
- **How to reverse it:** take `Calls` and the `parts` it is given out of `Took`, and `sinceACall` and `calling` out of `Answer` and `Waiting`, in `apps/web/components/chat/message.tsx`; `apps/web/lib/chat/calls.ts` and its tests; the third argument of `figuresOf`; `components/chat/tools.test.tsx` back to holding that nothing of a call is on the page; the tests of the rate; the recordings `sources.sse` and `with_sources.json` and their tests; the additions to `e2e/tools.spec.ts`; the rule in `conventions/web/answers.md` with its opening words in `apps/web/AGENTS.md`, and what the rules on the line that waits, on the gate, on what an answer took and on the article say of calls; and the pages: `docs/known-limitations.md`, `docs/architecture.md`, `docs/development.md`, `conventions/layout.md`.

## Known, and left

- **A result cut for room, or left out, is shown as any other:** the fit comes after the call's end was streamed (ADR 0068, revision of 2026-12-14). The line says "Read a page", which the tool did, also where its model was told a part of it, or nothing.
- **An answer with nothing to read shows none of its calls:** a turn that failed in its fifth request, or was stopped while a tool ran, before any words and with no thought, isn't drawn, and nothing says what its tools did. One that thought first is drawn, its thought alone, and its line says its calls.
- **How many answers a later request waits behind, after a call, is held by no test:** no recorded turn waits at its gate after a call. The line is given the number there as before an answer's first word.
- **A failed search's sentence ends in words meant for the model,** "Say that you couldn't search, and answer from what you know if you can.", which the reader reads too (ADR 0070, "Known, and left"), until a sentence for a person is kept apart.
- **The page has no switch for tools yet:** a call reaches the page only from a conversation asked through the API.
- **No end-to-end test shows a source's link:** the stack's search is cut off from the web there, and its fetcher refuses the stack's own addresses, so no search finds anything and no page is read.
- **A thought or words before a call stop being the article's last element when the line comes after them,** which Safari's engine restyles them for (ADR 0015, revision "nothing is added after an element that holds much"): once a piece, as the next piece drawn after them had it do before, but in an answer that ends with nothing drawn after its last call, whose last piece is the article's last element again when the line goes, a second time.
- **The phase's performance run is due** for a new kind of line under an answer: nothing was measured here.

## Measured

On 2026-12-15, on the stack built from the tree (`make up`), the shipped model and the shipped configuration, on a MacBook Pro (M1 Pro, 16 GB), by a script outside the repository that drives the page in Chromium, Firefox and WebKit, each as a new guest. The page has no switch for tools, so each question was asked with tools through the API from the page's own session, and the page, opened on the conversation while its turn ran, read along with it. Eight turns: a page read in each engine, the time in each, and a search in two.

- **The line that waits,** at each change of the conversation: "Waiting for the model…", then for a page read "Reading en.wikipedia.org…", or "Reading en.wikipedia.org, looking for “made of”…" where the model gave words to find, for 0.4 to 1.0 s; for the time "Looking at the time…", for about 20 ms; for a search "Searching the web for “first Tour de France held year”…", for 3.1 s; then "Waiting for the model…" again, for 0.3 to 4.6 s, until the first word. One search and then a page read, in one turn, said each in its turn. Nothing of the folded line or the figures came before the answer's end, and both came in one change.
- **The folded line:** "1 page read", "1 look at the time", "1 web search, 1 page read", and "1 call that failed" for the one search that got no engine (all three timed out, the first search after 21 hours in which none was asked; [ADR 0070](0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md), revision of 2026-12-14): its item said "Couldn't search the web for “when was the first Tour de France held”. The search engines aren't answering now. Say that you couldn't search, and answer from what you know if you can." The line stood between the answer's article and what the answer took, 8 px under the one and 8 px above the other, at 12 px, and held its `summary` alone until it was opened. The search that found something showed its five results, each a title and its address, and the page read under it; every link's words were its address, with `target="_blank"`, `rel="noopener noreferrer"` and no referrer.
- **The rate** was said under each of these answers, 37 to 40 tokens a second: Ollama states its own time to write.
- **The keyboard:** the line's sentence takes it and shows it (an outline of 2 px) in the three engines, and Enter opens the line; the next Tab goes to the source's link in Chromium and Firefox, which shows it, and past it to the box in WebKit, which leaves links out of the Tab's order unless its reader's settings say otherwise, as it does for every link.
- **Nothing scrolled sideways,** at 1,280 px and at 390 px, light and dark. With a sentence, a title, an address and a query each made one word of 400 characters and more, by hand in the drawn page at 390 px, each folded inside the line in the three engines, and nothing stood wider than the window.
- **After a reload** the line was there in the first draw that held the answer's words.
- **The page's own errors:** none in any engine.

**The planted mistakes,** in a scratch copy of the tree, each a line or two changed and the tests of the words, the page, the figures and the stream run: 19 of 19 failed a test. Among them: an address that needs no `http://` or `https://` to be a link, one `URL` can't read, the page drawing every address as a link whatever the words' module says, a link without its `rel`, its `target` or its referrer policy; the line naming the last call under way where it is the first that runs, not standing after a call, never saying what a call does, staying after words were drawn; the folded line after the figures, or while the answer arrives; its list not drawn in the click, not at the toggle, or drawn under a line never opened; a failed call counted with those that ran; and the rate by the clock.

**Not measured:** what the line that waits costs Safari's engine in an answer with a long thought before a call ("Known, and left"); an answer on a cloud model through the page, where no rate is said; and the under-way line driven end to end by a test, which waits for the page's switch.

## Revisions

### 2026-12-15: the page has its switch, a failed call's sentence is a person's, and the end-to-end tests go through the page

What no longer holds: under "Known, and left", "The page has no switch for tools yet", and "A failed search's sentence ends in words meant for the model, … which the reader reads too"; of decision 5, that the request that asks for a turn "still asks for no tools (the switch is the next step)"; of "Tests", that the end-to-end tests ask for tools "there" through the API, the three conversations then opened; and of "Measured", "Not measured", that the under-way line driven end to end "waits for the page's switch".

[ADR 0072](0072-the-page-has-a-switch-for-the-chats-tools.md) gives the page a switch, "Use tools", in the line under the box, which has a question ask for the chat's tools while it is on, and shows off in a conversation with documents. A failed call's part keeps a sentence for a person, apart from what its model is told: a failed search's line says "Couldn't search the web for “velora cycles”. The search engines aren't answering now.", where the model is told the words measured, which end in what to answer. `lib/chat/calls.ts` does what it did, a comment apart: it draws the `errorText` it is given. `e2e/tools.spec.ts` asks through the page now, as a person does, the switch turned on and the question typed and sent. The under-way line has no end-to-end test still: on the end-to-end stack, five searches took 2.1 to 14.3 ms from the call's start to its end, too short to be seen by a test that doesn't fail now and then. A source's link has none either, as above.

### 2026-12-17: the performance run measured the lines, and found nothing that tools cost

What no longer holds: under "Known, and left", "The phase's performance run is due for a new kind of line under an answer: nothing was measured here"; and under "Measured", of "Not measured", "what the line that waits costs Safari's engine in an answer with a long thought before a call". The other two of "Not measured" stay.

Measured in the performance run before `v0.4.0`, on 2026-12-16, on the production build with the fake model, its answers let through at 300 words a second, a search answered by a stand-in with made-up results, in Chromium, Firefox and WebKit, each answer beside the same words without calls ([performance](../performance.md)). The longest frame while it arrives, in ms, with calls / without:

| | WebKit | Chromium | Firefox |
|---|---|---|---|
| A search, then 4,000 words (nine tries in WebKit, three else) | 31 to 55 / 31 to 44 | 16.8 to 33.3 / 16.8 | 16.6 to 25.5 / 16.8 to 24.8 |
| ... its end | 34 to 48 / 33 to 62 | 16.8 / 16.8 | 9.3 to 16.7 / 9.1 to 16.4 |
| 2,000 words of thought, then a search | 31 to 34 / 25 to 35 | 16.8 to 33.4 / 16.8 | 16.6 to 41.4 / 24.6 to 25.9 |
| 2,000 words, then a search | 28 to 32 / 27 to 33 | 16.8 / 16.8 | 16.6 to 25.5 / 16.7 to 33.2 |
| Three searches and the time in one request (nine tries in Firefox, three else) | 19 to 22 / 18 to 19 | 16.8 / 16.8 | 9.5 to 84.1 / 9.3 to 16.7 |

- **The line that waits, coming and going,** also after the long thought and the long words: WebKit 17 to 19 ms, 22 once, and 18 to 23; Chromium 16.8; Firefox at the most 15.8 and 25.5. No long frame was seen at it.
- **WebKit's 55 ms and Firefox's 84.1 were seen once each,** and not again in six tries more: 33 to 45 and 9.5 to 16.7 ms.
- **With the CPU slowed four times, in Chromium:** 50 to 66.6 / 33.4 to 66.6 ms while it arrives, and 16.8 to 33.3 / 16.8 at its end.
- **Under 300 exchanges whose every answer called tools,** around the call's line and the end: in WebKit no frame over 37 ms in ten tries but one of 60, among the words after the call, and one of 335 in the thought before it, which came once without tools too, 301 ms, and whose cause wasn't found; in Firefox 67.6, 58.4 and 74.7 in two of the first four tries, and in ten more at the most 31.6 ms but one of 49.8.
- **The folded line,** opened, shut and opened again under an answer in the middle of those 300 exchanges, five tries: at the most 22 ms in WebKit and 16.8 in Firefox; in Chromium 33.3 to 50 the first time and 16.8 after, and with the CPU slowed four times 66.6 to 83.4 the first time.
- **The 300 exchanges themselves,** beside the same without calls: 23,478 elements where 22,884, two elements a folded line, its list drawn once it is opened. Scrolled, light and dark changed, a window resized and 100 such exchanges opened by their address are in the performance page's table.

Tools cost the page's frames nothing that was found.
