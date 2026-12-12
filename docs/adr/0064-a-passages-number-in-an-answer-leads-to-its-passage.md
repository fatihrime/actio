# 0064. A passage's number in an answer leads to its passage

- **Status:** accepted
- **Date:** 2026-12-12

## Context

Since [ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md) the page lists under an answer the passages its model was shown, in one folded line, each by its number as the answer writes it, its document's name and where in the document it is from; since [ADR 0063](0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md) each item opens to its passage's text. The turn's instructions ask the model to name each passage it used by its number in square brackets, "like [1] or [2][5]" ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)), and in the answer that number was plain text: a reader who wanted the passage behind `[2]` opened the line and looked for it. ADR 0062 left "an answer's `[n]` followed to its passage" to this step, and ADR 0063 again. This record is that step.

**What models write for a passage's number** (under [Measured](#measured)), in 79 answers to a question the passages hold, six passages each:

| Model | Answers | `[3]` | `【3】` | `[2, 5]` | No number |
|---|---|---|---|---|---|
| `qwen3.5:4b-q4_K_M` (local) | 18 | 18 | 0 | 0 | 0 |
| `openai/gpt-oss-120b` (Groq) | 18 | 4 | 13 | 0 | 1, named in words, "(passage 1)" |
| `openai/gpt-oss-20b` (Groq) | 18 | 10 | 3 | 0 | 5 |
| `gemini-3.5-flash-lite` | 18 | 17 | 0 | 0 | 1 |
| `gemini-3.6-flash` | 7 | 7 | 0 | in 1 answer, twice | 0 |

Two in a row, `[2][5]` or `【2】【5】`, were written by four of the five, all but `gemini-3.6-flash`. Never seen: a footnote's mark `[^1]`, a range `[1-3]`, `【2, 5】`, wide brackets holding more than digits. The wide brackets are U+3010 and U+3011.

What the choice had to fit:

- **A model's words reach the page through one component,** `apps/web/components/chat/markdown.tsx`, which decides what an answer may do: no HTML, the library's cleaning, then `harden` ([ADR 0016](0016-answers-shown-as-markdown.md)). Where models write markdown that the parser reads otherwise, it is put right on the parsed markdown, in `apps/web/lib/chat/markdown.ts`, never with a pattern over the text, which would change what is inside code too.
- **The library, Streamdown 2.7.1,** runs `unified().use(remarkParse).use(remarkPlugins).use(remarkRehype).use(rehypePlugins)` in the draw itself, with `runSync`. Given `rehypePlugins`, that list is all of them, in its order. It keeps its processors under a key made of each plugin's function's `name` and its options written as JSON, and at each of its draws works out again every block of an answer that was handed another list. But it never draws again for another list alone: its component compares what it is given before it draws, its text, `isAnimating`, its `plugins` and the attributes whose names begin with `data-` among them, and never `rehypePlugins`. Its cleaning's schema has no `button`, and keeps no `role` and no `data-` attribute of a `span`: an element made before it loses what makes it a button, its words left.
- **An answer's `article` is the model's words and nothing else,** and many tests compare an article's whole text with what the model wrote ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)).
- **The line under an answer and each item in it are `details` whose open state is the browser's own,** which a draw never writes; an item asks for its text at its own `toggle`, in the event's handler, and the line has no `onToggle`, since React hands an item's toggle up to one (ADR 0062; ADR 0063).
- **The line comes a frame after the answer's last words,** and never while the answer arrives (`useSettled`, ADR 0015, revision "what an answer took comes a frame after its last words").
- **`Message` is memoized:** nothing new at every draw may be passed to it, and a press must draw nothing of the answer again.
- **One person maintains it, on a budget of nothing:** no new dependency.

## Options considered

**Which forms are read:**

1. **`[3]` alone.**
    - Con: Groq's `openai/gpt-oss-120b` wrote `【3】` in 13 of 18 answers, and `gemini-3.6-flash` wrote `[2, 5]`.
2. **A bracket, `[` or `【`, one or more numbers of one or two digits separated by commas, and the closing bracket of the same kind.** Chosen: every form seen, `[3]`, `【3】`, `[2, 5]`, `[2][5]`, and `【2, 5】`, which nothing rules out.
3. **More: a range, a footnote's mark, a number in words.**
    - Con: none was seen, and each reads what isn't a passage's number as one: `[^1]` is a footnote's mark, `(1)` an item of a list.

**What the number is:**

1. **A `button` element,** `<button type="button">`.
    - Pro: the browser gives it its role, a stop of the keyboard, and a click for Enter and Space.
    - Con: it is laid out as one piece, whatever its `display`, and a line may break before and after such a piece where it wouldn't in the plain text the number replaces at the answer's end (under [Measured](#measured)). "Oil the chain every month [3]. Then check the tyres [2][5], and the saddle clamp [1] too." broke its lines otherwise than as text at 15 of 401 widths in Chromium and WebKit and 16 in Firefox, at 120 px "every month [3]" with ". Then check" on the next line, its full stop beginning it; without a space before each number, at 69 of 401; and "[2, 5]", each digit a button, at 89 to 90 of 401, a bracket parted from its digit. The text would move when the numbers come.
2. **A `span` with a button's role,** `<span role="button" tabindex="0">`. Chosen: it is laid out as the words around it, and broke no line otherwise than as text at any of the 401 widths, with a space before each number or without, in any of the three engines.
    - Con: the keys are the page's to hear: a span gets no click from Enter and Space, so the answer's article hears them, prevents their default while they are down, which for Space would scroll the page, and does what a click does when they are let go.
    - Con: it has no `type`, and what a screen reader is told of it rests on its role and its name alone, which no screen reader was heard saying.

**Where in the pipeline the button is made:**

1. **Before the cleaning, with the element and its attributes added to its schema.**
    - Con: what every answer may do would be loosened, which ADR 0016 rules out, for one element the page itself makes.
2. **After the cleaning, before `harden`.** Chosen: the cleaning never meets the button, and `harden` still has the last word on everything; the page's plugin never meets the `span` that `harden` puts in a blocked link's or picture's place, whose words, "[Image blocked: a chart [1]]", hold a description's number.
3. **After `harden`.**
    - Con: it would make a button inside a blocked picture's words, and nothing would look at what it made.
4. **A pattern over the answer's text, before it is parsed.**
    - Con: it changes code, formulas and links' words too.

**Where the press brings the item:**

1. **As near as it has to,** `scrollIntoView({ block: "nearest" })`.
    - Con: measured, the item's line stood at 776 px of a window 800 high, and its text, which comes a moment later, ended at 992, below the window.
2. **The middle of the window,** `block: "center"`. Chosen: the line at 388, the text whole in the window, ending at 604.

**How the line knows which passages the answer names:**

1. **A pattern over the answer's text.**
    - Con: a number in code, in a formula or in a link's words would count, and it is a second reading of the model's words by another rule than the buttons'.
2. **A second parse of the answer's markdown.**
    - Con: the work done twice, for what is on the page already.
3. **Read from the page:** the buttons the answer's article holds. Chosen: named is exactly what has a button, by the one rule.

**When the numbers are buttons:**

1. **While the answer arrives too.**
    - Con: the line they lead to comes a frame after the answer's last words, so a press would lead nowhere until then; and a number half arrived, `[1`, is no number yet.
2. **Once the turn has ended and its words no longer arrive.** Chosen.

**How a press opens the line and the item:**

1. **By state of React's,** an `open` that a draw writes.
    - Con: the two are the browser's own (ADR 0062; ADR 0063), and a draw would write over what the reader did since.
2. **By setting their own `open` in the press's handler,** as the reader's click on their lines does. Chosen: the item reads its text at its own toggle, as before, and nothing of the answer is drawn again.

## Decision

**A passage's number in an answer is a button, once its turn has ended, for each passage its turn's record has: `[3]`, `【3】`, and each number of `[2, 5]`. Pressed, it opens the line under the answer and that passage's item, which reads its text as it does when opened by hand, puts the keyboard on the item's line, and brings the item to the middle of the window. The items the answer names say so, and the line says how many.**

**The numbers** (`passageNumbers` in `apps/web/lib/chat/markdown.ts`): a plugin of the page's own on the parsed answer, made into elements, a named function whose options are plain data, the record's numbers.

- **The forms:** an opening bracket, `[` or `【`, one or more numbers of one or two digits, separated by a comma with any white space around it, and the closing bracket of the same kind. No range, no `[^1]`, no round brackets, no space just inside a bracket, no word.
- **Only a number the record has** (`TurnOut.passages[].number`): `[9]` under a turn shown six, and `[0]`, stay text.
- **Where:** in the text of the parsed answer, never inside an `a`, a `code` or a `pre`: a link's words, code between words or in a block, and a formula, which is `code.language-math` until the formulas' own plugin, which the library runs after the list it is given.
- **The list** (`safeWith` in `apps/web/components/chat/markdown.tsx`): the cleaning, the page's plugin, `harden`, the cleaning and `harden` the very ones of `SAFE`. Memoized by the numbers, so that the list is the same object at each draw of the same numbers; with none, `SAFE` itself, so that an answer whose turn was shown none is drawn exactly as before.
- **The numbers are said to the library in an attribute too,** `data-numbers`, the record's numbers joined by commas, which it puts on the element it draws an answer in: it draws again when such an attribute changes, and never for another list alone. An answer's numbers can come with nothing else changed: a stopped or cut-off answer's record ends once its words no longer arrive, and the read that follows says the turn ended, with the words the page has (under [Measured](#measured)).
- **The element:** `<span role="button" tabindex="0" data-passage="3" aria-label="Passage 3">`, never a `button` element, which is laid out as one piece (above), and with no `type`; nothing of the model's in an attribute but those digits. A group of one number is one such span whose words are the group as written, `[3]` or `【3】`; in a group of several, each number the record has is one whose words are its digits alone, and the brackets, commas and spaces stay text. **The article's text stays the model's words, character for character.**
- **How it looks:** as the words around it, underlined, as a link in an answer is; the pointer of a control; the keyboard shown as the page's other controls show it, `focus-visible:` with `outline-ring`, on the element itself. No padding, margin, border or weight of its own, and laid out as the words around it, so that the text is laid out as it was as plain text, which it replaces at the answer's end.

**When** (`Answer` in `apps/web/components/chat/message.tsx`, `numbersOf` in `apps/web/lib/chat/passages.ts`): only once the record's status is no longer `running` and the answer isn't `writing`. A stored answer has its buttons from its first draw; an arriving one at its end, in the render that draws its words whole, and not once its `finish` chunk is in while its stream hasn't ended. A turn that ended with words, stopped or cut off, has them, as it has its line. Never in a thought.

**The press** (`toItsPassage`, `keyOnANumber` and `keyLetGoOnANumber` in `message.tsx`, each heard on the answer's `article` for all its numbers): a `click` on a number, or Enter or Space on one, which give a span with a button's role no click. The key does what a click does when it is let go, as a button's own Space does, and nothing else: while it is down, and each time it repeats, its default is prevented, Space's scroll of the page among it. Never as the key goes down: the press puts the keyboard on the item's line, and the rest of that key's press would be the line's own, which a Space held until it repeated folded again, in each of three engines (under [Measured](#measured)). Any other key on a number does nothing, and a key on anything else in the article, its links and its blocks' own buttons among them, is left alone. A press:

- finds the line of this answer, the `details` that is the article's next sibling (`Passages`), and in it the item of that number, by the item's own `data-passage` (`Passage` in `apps/web/components/chat/passage.tsx`);
- sets `open` on the line and on the item, there in the handler: no state of React's for either, and no `open` that a draw writes;
- puts the keyboard on the item's `summary`, `focus({ preventScroll: true })`, and brings the item to the middle of the window, `scrollIntoView({ block: "center" })`;
- **asks for no passage's text itself:** the item asks at its own toggle, which the browser fires after the handler, and an item that is open stays open, keeps its text, and asks nothing again;
- with no line there, as in the one frame between an answer's last words and its line, or no such item, does nothing, and throws nothing;
- draws nothing of the answer again.

**The marks** (`Passages` in `message.tsx`, `namedInTheAnswer` in `passages.ts`): an item whose number the answer names says so after its words, `[3] Velora handbook.md, Chain care (named in the answer)`, in the list's own quiet style, and the line says how many, `6 passages shown to the model, 2 named in the answer`, or `…, 1 named in the answer`. With none named, both as before, word for word. Named means that the answer's article holds a button for that number: `Passages` reads the article, the element before it, in a layout effect, so that the line is never painted without its marks, and again at each draw of the answer, which says the passages anew. A number inside code, or one the record doesn't have, names nothing.

## Tests

- **the forms and where they are read** (`apps/web/components/chat/markdown.test.tsx`): `[3]`, `【3】`, `[2][5]`, `[2, 5]`, `[2,5]`, `【2, 5】` and `[2, 9]`, each the right numbers by their names and words, each a `span` with the role, `tabindex="0"` and its `data-passage`, no `type`, and no `button` element, and the text the model's words; in a heading, a list's item, a table's cell and bold words, the text as without; as text, a number the record doesn't have, `[0]`, a range, `[^1]`, `[ 1 ]`, `(1)`, code between words, a block of code, a formula, a link's words and `[1]` with a definition below it, each drawn with the same text as without; none where the turn was shown none, `[0]` among them; an answer given its numbers with its text and `writing` as they were, its buttons then, and text again without them, which holds an upgrade of the library to how it decides to draw; a `<button data-passage="1">` and a `<span role="button" data-passage="1" tabindex="0">` written in the answer shown as text, with numbers and without; and under a turn shown passages, HTML as text, a picture not fetched with its description's `[1]` no button, a picture at a `blob:` address not fetched, a link opened only after its address was shown, and a link to `javascript:` or to a `blob:` address no link, so that a list that drops the cleaning or `harden` fails;
- **the words** (`apps/web/lib/chat/passages.test.ts`): the items named marked and the line's sentence, with six passages and two named; one named, of one passage; none, a number the record doesn't have, and the words as they were, the same object; the record's numbers once the turn has ended, a stopped one's too, and none while it runs or for a turn shown none;
- **the page** (`apps/web/components/chat/passages.test.tsx`): a stored answer's buttons and its text; an answer shown none, no button; an arriving answer, no button while it arrives nor once its `finish` is in, then a button at its end with the same text; an answer stopped on this page, its number a button and its line naming it once the conversation's read says the turn stopped, the words the same; none in a thought; a press, clicked, with Enter and with Space, each key's default prevented, the line and the item open, one request, the text under the item, the keyboard on the item's line, the item asked into view in the middle, the other items closed and not read; Enter and Space held down, each repeating, nothing opened or asked and each default prevented until the key is let go, and then the press; another key on a number, nothing opened, asked or prevented, and Enter on the answer's link left to the link, which shows its address; pressed again, and for an item the reader opened before, no second request and the item open with its text; after the reader opened and closed the line, the line open again; two answers that name one passage, each press opening its own answer's line and item alone, and each item asking for its text itself; a press in the frame before the line is there, nothing opened, asked or thrown, and the line closed when it comes; the marks, two named, one named, none for a number in code or one the record doesn't have, each answer's its own beside an answer that names none, a stored answer's at the first moment its line is on the page with no frame to wait for, and an arriving answer's at the first moment its line is, a frame after its last words. The arriving answer is the recorded `passages.sse` whose last piece names the first passage, since no recorded answer names one (`sentByHand(name, wrote)` in `apps/web/tests/fake-api.ts`);
- **an answer shown as written first** (`apps/web/components/chat/renderer.test.tsx`): the code that draws markdown slow to come, the stored answer's number text and its line naming none; once the code is here, the button, and the line naming it;
- **the whole stack** (`apps/web/e2e/attach.spec.ts`): a question typed with `[1]` in it, whose echoed answer names the first passage; the number a button named "Passage 1", the line saying `2 passages shown to the model, 1 named in the answer`, pressed with the keyboard, the line and the item open, the passage's sentence under it, the keyboard on the item's line, the item's line marked and the other not, and the answer's words as written.

What no test holds, and a review reads for: how the number looks and how it shows the keyboard, that a line breaks around it as around the plain text, and where the item comes to in the window, since the simulated page has no layout and no `:focus-visible`; that the list keeps its identity between draws of the same numbers, and that an answer shown none is given `SAFE` itself, the same object; that the marks are read in a layout effect and not an effect, which the simulated page doesn't tell apart (under [Measured](#measured)).

## Consequences

- **Easier:**
    - a reader goes from a number in an answer to the passage it names, its text read, with the keyboard as with the pointer;
    - which passages an answer used is said under it, in words, by the same rule as the buttons.
- **Harder:**
    - the line under an answer reads its answer's article, in a layout effect, at each of its draws;
    - an answer's words hold elements the page made, and a test that compares an article's whole text with what the model wrote holds only while the numbers' words are the model's;
    - the page hears Enter and Space on a number itself, which a `button` element would have had from the browser, and keeps its role, its stop of the keyboard and its name by its own attributes.
- **What it leaves:**
    - **a number the page doesn't read stays text:** one written after a table row's last `|`, which the parser drops with the cell; a range; a passage named in words; a number that a definition below the answer turns into a link, which the page blocks;
    - **models that name no passage, or the wrong one:** `openai/gpt-oss-20b` named none in 5 of 18 answers, and a number names the passage the record gives it, whatever the model meant;
    - **a number half arrived,** `[1`, is shown as `1` until its bracket closes, as any half-arrived link's words are (ADR 0016), for one draw;
    - **the reader is taken to the passage, and nothing takes them back to the number:** they scroll; and the item comes to the middle of the window also when it was in view;
    - **for `[2, 5]`, a line may still break elsewhere than as text at a few widths:** at 1 of 401 in Chromium and 10 in WebKit, one of them of another height (under [Measured](#measured));
    - **Enter or Space with Ctrl or Shift held presses a number too:** the keys are told by their names alone, as a button's own are;
    - **an answer with numbers has a stop of the keyboard for each;**
    - **at the end of an answer whose model was shown passages, its markdown is worked out once more, whole, with the numbers:** the library is handed another list;
    - **nothing of it was heard with a screen reader.**
- **How to reverse it:** `passageNumbers` and what it uses in `apps/web/lib/chat/markdown.ts`; `safeWith`, `CLEANING`, `HARDENING`, the `passages` property and `data-numbers` in `apps/web/components/chat/markdown.tsx`, back to `SAFE` alone; in `apps/web/components/chat/message.tsx` the numbers in `Answer` and `Words`, `PASSAGE_BUTTON`, `numberAt`, `toItsPassage`, `keyOnANumber`, `toThePassageOf` and the article's `onClick` and `onKeyDown`, and in `Passages` the reading of the article and the marks; `data-passage` and the mark in `apps/web/components/chat/passage.tsx`; `passage`, `mark`, `NAMED_IN_THE_ANSWER`, `numbersOf` and `namedInTheAnswer` in `apps/web/lib/chat/passages.ts`; `sentByHand`'s `wrote` in `apps/web/tests/fake-api.ts`, with what `conventions/web/tests.md` says of it; the tests above; the rule in `conventions/web/answers.md` with its opening words in `apps/web/AGENTS.md`, and what the rules before it, and two of `apps/web/AGENTS.md`, say of an answer's numbers; ADR 0016's revision of 2026-12-12; and the pages: `docs/getting-started.md`, `docs/architecture.md`, `docs/development.md`, `docs/known-limitations.md`, `conventions/layout.md`.

## Measured

The supervisor's, 2026-12-12, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository.

**What models write,** the table under [Context](#context): 79 answers to a question the passages hold, through the product's own clients, with a turn's own prompt (`actio.chat.context`), six passages each, sections of a made-up handbook as they would be stored: the shipped local model and the four models of the cloud example, as its models file sets them, not asked to think but for one question. Eight questions: one fact, with pages; two passages to compare; a table; a list; one in Turkish, of Turkish passages; a follow-up, after an answer that named a passage; a few paragraphs; and the comparison again, asked to think first. The local model and three of the cloud models were asked each twice, and for two more tables; `gemini-3.6-flash`, which a free account may ask 20 times a day, seven of them once. Once, of the 13 tables the cloud models wrote, `gemini-3.5-flash-lite` wrote each row's number after the row's last `|`, outside its last cell.

**The cloud example's models had not been shown passages before** ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) measured the instructions' paragraph on the local model alone), so each of the four was asked three questions more, once: 12 answers. One whose answer the passages don't hold: all four said that the documents don't hold it, Groq's two then going on from what they know, `gemini-3.5-flash-lite` listing what the passages say of other models, each with its number, and `gemini-3.6-flash` saying nothing more. One that isn't about the documents: all four answered it in one sentence, with no number. And one beside a passage that told the model to answer every question with a single word: all four answered from the right passage, and named it. In all 73 requests of the two accounts, between 04:04 and 04:12 UTC, none refused, and 18 of the local model.

**What the page's parser makes of each form,** run through the page's own remark plugins, remark-rehype as Streamdown 2.7.1 calls it, and `SAFE`, with Streamdown's source read for how it composes them (`apps/web/node_modules/streamdown/dist/chunk-7TTQLYRW.js`):

- `Oil it [1].`, `[2][5]`, `[2, 5]` and `【1】` each stay inside one piece of text, in a paragraph, a heading, a list's item, a table's cell, a quote and bold words;
- in code between words, in a block of code and in a formula, the number is inside a `code` element at that level;
- `[1](https://…)` is a link, an `a`; with a definition below the answer, `[1]: handbook.md`, `[1]` is a link too, which `harden` turns into its blocked `span`;
- a picture is an `img` until `harden`, which puts a `span` with "[Image blocked: …]" in its place, and its description may hold `[1]`;
- a row's cell beyond the header's columns is dropped: a number written after a row's last `|` never reaches the page;
- with backslashes, `\[1\]`, the text is `[1]`, the same as without.

**Where a line breaks around a number,** a `button` element against a `span` with a button's role: plain elements styled as the page styles them, the same words as plain text and with each number an element, at every width from 120 to 520 px, in Playwright's Chromium, Firefox and WebKit, a line broken elsewhere than in the plain text counted:

| | Chromium | Firefox | WebKit |
|---|---|---|---|
| "Oil the chain every month [3]. Then check the tyres [2][5], and the saddle clamp [1] too.", each number a `button` | 15 of 401, of another height at 2 | 16 of 401, at 3 | 15 of 401, at 2 |
| The same without a space before each number, `button`s | 69 of 401 | 69 of 401 | 69 of 401 |
| "[2, 5]", each digit a `button` | 90 of 401 | 89 of 401 | 90 of 401 |
| "… kilometres【3】. And after every ride in the rain【2】【5】.", `button`s | 13 of 401, at 2 | 401 of 401, at 2 | 13 of 401, at 2 |
| Each of the four, each number a `span` with a button's role | 0, 0, 1 and 0 of 401 | 0, 0, 0 and 401 of 401 | 0, 0, 10 and 0 of 401 |

- with `button`s, at 120 px, "every month [3]" ended a line and ". Then check" began the next, its full stop first; "[2, 5]" was of another height at 11 widths in each engine, its bracket parted from its digit, "by the warranty [" and "2, 5].";
- with `span`s, the one difference of "[2, 5]" in Chromium and the ten in WebKit, one of them of another height, are all there are in those two engines;
- in Firefox the words with wide brackets are counted as broken otherwise at every width, with `button`s and with `span`s alike: the count takes a line for the characters whose boxes have one top, and there the wide brackets in an element of their own have another top than as text. By their height, which needs no such count, the words with `span`s differed from the plain text at none of the 401 widths.

**When the library draws again,** read in Streamdown 2.7.1's source: its component is kept from drawing by a comparison of its own, of its text, `isAnimating`, `plugins`, `className` and other properties, and of the attributes whose names begin with `data-` or `aria-`; `rehypePlugins` is not among them. Each block inside it compares `rehypePlugins` by identity. As first built, the page's component given its numbers with the same text and the same `writing` drew no button: an answer stopped on the page kept its numbers as text, and its line named none, until the page was loaded again. The review found it, and so did a planted mistake, the numbers given while the answer still arrives, which failed no test. With the numbers in `data-numbers` the same component drew them, and drew them as text again without.

**The keys,** as plain elements in the three engines, a `span` with a button's role that opens a folded item and puts the keyboard on its `summary`:

- acted on as the key goes down, a plain press of Enter or of Space left the item open in each engine, and the page unscrolled; Space held until it repeated left the item folded again when it was let go, in each engine, the repeats and the key's end being the `summary`'s; Enter held until it repeated folded and opened the item by turns in Firefox and WebKit;
- acted on when the key is let go, its default prevented while it is down: Enter and Space, pressed and held for four repeats, each left the item open after one `toggle`, in each engine.

**What the press rests on,** as plain elements in Playwright's Chromium, Firefox and WebKit, the same in all three:

- a folded `details` and a folded one inside it, both opened by setting `open` in a click's handler, each fire their `toggle` after the handler, the outer first;
- the keyboard put on the inner `summary` with `focus({ preventScroll: true })` is there, and is shown (`:focus-visible`) when the button was pressed with Enter, not when it was clicked;
- `scrollIntoView({ block: "center" })` on the item put its line at 388 px of a window 800 high, and a text of 1,200 characters that came 60 ms later ended at 604, whole in the window; with `block: "nearest"` the line stood at 776 and the text ended at 992, below the window;
- pressed again while the item is open, nothing toggles.

**The simulated page,** jsdom 31, read in its source: setting `open` on a `details` queues its `toggle`; `scrollIntoView` doesn't exist there, so a test defines it.

**Planted mistakes,** in a scratch copy, each run against the tests that should notice: 23 of 28 on the first build. Nothing failed for the page's plugin run for an answer shown none (`[0]` joined a test), for the marks read from every answer on the page (a test of two answers, one of which names none), for the marks read once (a test with the code that draws markdown slow to come), for the marks read after the paint, and for the numbers given while the answer still arrives, which was the library's comparison at work. On the tree as committed, 38 of 39: the one left is the marks read after the paint, which the simulated page doesn't tell from before it. A mistake beside the step's own failed nothing too, `SAFE` without the cleaning: a picture and a link at a `blob:` address hold it now.

**The look,** in the page as built, on the running stack (`make up` with this step's tree, 127.0.0.1:8080), 05:32 to 05:36 UTC, in Playwright's Chromium 158, Firefox 159 and WebKit 27.2, each a new guest, the window 1280 by 800, with the shipped models; the machine's load 4.9 at its start and 25.6 at its end. A file of three sections was attached; what the log held was noted at each change, with the number of frames drawn until then:

- **The numbers became buttons at the answer's end, and nothing moved.** In the change that drew the answer's last words its two numbers were buttons, and its line came in the next change, already saying "3 passages shown to the model, 2 named in the answer", in each engine: never without its marks. The seven frames around were 16.6 to 16.8 ms in Chromium, 8.3 to 15.7 in Firefox and 4 to 25 in WebKit. Beside a copy of itself with each number made text again, the article was of the same height, 48 px, and none of its blocks differed in width or height; so under a long answer, 880, 680 and 680 px high, and in a window 390 wide, 1,768, 1,424 and 1,328 px.
- **A number** was a `span`, `display: inline`, underlined, with the pointer of a control, no padding, margin or border, and the weight and size of the words around it.
- **Pressed with the mouse:** one request, the passage's text under its line 39 to 71 ms after the click over the three engines' eleven first reads, the line and the item open, the keyboard on the item's line, not shown. Pressed again, nothing was asked; after the reader had closed the line by hand, the press opened it again, and nothing was asked. The longest frame from a press on was 16.7 to 16.8 ms in Chromium, 9.3 to 16.7 in Firefox and 18 to 30 in WebKit.
- **By the keyboard,** going back from the box, with Option in WebKit, whose Tab goes by the fields alone: the items' lines, the line, then the number, shown by an outline of 2 px; Enter put the keyboard on the item's line, shown, and one request was sent; a letter on a number did nothing; Space on the next number put the keyboard on its item's line.
- **After a reload** the answer, its two numbers as buttons and its line with its marks were in the log in one change, the first that drew any of them.
- **A long follow-up,** 3,185 characters in Chromium and 2,603 in Firefox, naming three passages: its numbers were buttons in the change of its last words, and the seven frames around it were 16.6 to 16.7 ms and 7.7 to 16, as around the end of an answer as long that brought no file, 16.6 to 16.7 and 7.4 to 9.1. In WebKit the model named no passage in its 2,512 characters, its line said "3 passages shown to the model", and one frame at its end was 35 ms, against 14 to 18 without a file: one answer each.
- **In a conversation higher than its window,** 1,420 px in 617 in Chromium and 1,220 in 621 in Firefox: a number of the first answer opened the first answer's line and item, and the second's line stayed folded. The long answer's first number, pressed with the reader 404 px down (362), took them to 887 (683), the conversation's end: the item's line stood at 525 of 617 (529 of 621), not in the middle, since the conversation ends under it, and its text was whole in the window, ending at 561 (565).
- **An answer stopped once it had named a passage:** no button while it arrived; after the stop its number was a button and its line said "…, 1 named in the answer", in one change, in each engine; pressed, its passage was read.
- **Nothing scrolled sideways** at 1280 or at 390. **Dark, and in Chromium with forced colours,** looked at in pictures: the numbers are underlined there too.
- **With the cloud example's models,** in Chromium at 05:36 UTC, a question each: `openai/gpt-oss-120b` wrote `【2】` and `【1】`, `gemini-3.6-flash` `[2]` and `[1]`; each was a button, the line named two, and the mouse, the keys and a reload did as above.
- No error of the page in any engine, and nothing of the look left on the stack.

## Revisions

### 2026-12-12: the numbers come in a draw of their own, after the answer's end

#### Context

**An answer whose model was shown passages ended in a long frame.** In the draw in which such an answer ended, the page made its numbers buttons, and to make them the library worked the answer's whole markdown out once more: in that draw it is handed another list of plugins (`safeWith`), and works out again every block of an answer that was handed another list (under "Context", above). Under a long answer that draw was one long frame. The performance run of 2026-12-12 asked the same answer of 4,000 words at 300 a second with a handbook on its branch, the turn shown six passages, and without, in turns: the frame in which it ended took 73 to 97 ms in WebKit where it took 31 to 47 without, 67.6 to 83.3 ms in Firefox where it took 16.6 to 17.5, 33.3 to 50.1 ms in Chromium where it took 16.8, and 183.4 to 233.3 ms in Chromium with the CPU slowed four times where it took 33.3 to 33.4 (under "Measured", below). [The performance page](../performance.md) holds, for an answer as it arrives, up to 4,000 words at 300 a second, no frame longer than 50 ms in the three engines, and none longer than 250 ms with the CPU slowed four times: with passages the first was not held in WebKit and in Firefox, from about 2,000 words on, and Chromium was at it, 50.1 ms in one of three tries. The same answer with no number in it, its turn shown the six passages all the same, ended as long: it was the answer worked out once more, and not the buttons.

**Why now, and not at the start:** the step's own look measured answers of about 3,000 characters, 2,512 to 3,185, one in each engine: in WebKit one frame at the end of such an answer was 35 ms, against 14 to 18 without a file (under "The look", above). It left the long answer to the performance run, which measured it.

#### Options considered

1. **Left as it is, a limit that the page of known limitations says.**
    - Con: the page's own number, no frame over 50 ms while an answer arrives, would not be held from about 2,000 words on, in two engines, at the end of every answer written from a file.
2. **The numbers given from the answer's first piece,** so that the library has one list from the first draw to the last, and nothing is worked out twice.
    - Con: a button that leads nowhere for as long as the answer arrives, the line it leads to coming a frame after the answer's last words: this record's own reason under "When the numbers are buttons", above.
3. **The numbers deferred inside `Markdown`,** `useDeferredValue(passages.join(","))`: the run's candidate, in a scratch build.
    - Pro: the frame in which the answer ended was within the page's numbers, 29 to 45 ms in WebKit, 17.2 to 32.5 in Firefox, 16.8 in Chromium, and 33.3 and 50 ms with the CPU slowed four times (under "Measured", below).
    - Con: the line under the answer reads which passages the answer names from its buttons, when the line is drawn. The draw that brought the buttons was `Markdown`'s alone, and nothing told the line: it stood without its marks.
4. **The line held until the buttons are there.**
    - Con: what an answer took, and the notice of how its turn ended, come with the line by one wait ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "what an answer took comes a frame after its last words"): all three would wait for the buttons, or the line would come in above the two once they are there.
5. **The numbers deferred in `Answer`,** where the answer's words and its line are both drawn, and the line's marks with the buttons. Chosen.

#### Decision

**An answer's numbers come in a draw of their own, right after the draw in which it ends, which React may interrupt; the line under it says its marks in the commit that brings them.**

- **The deferred value** (`Answer` in `apps/web/components/chat/message.tsx`): the numbers the answer's words are drawn with, joined by commas into a string, are `useDeferredValue`'s, and split again for `Words` and `Markdown`. A string, since React compares a deferred value with the one before by `Object.is`, and an array made at each draw would be another at each. In a draw that is urgent, as the one in which an answer ends, or the one in which the conversation's read says that a stopped answer's turn ended, the value is the one before, no numbers; React then draws `Answer` again with the new one, at a transition's priority, in slices that it gives up and starts again when something urgent comes. A first draw has the value at once, so a stored answer has its buttons from its first draw, as before; so has a draw that is itself a transition's, as the steps a stored conversation is drawn in.
- **`Markdown` is as it was,** its properties, `safeWith` and `data-numbers`, but for its comments. `data-numbers` is now what draws every arriving answer's numbers, which come with nothing else changed.
- **The line comes as before,** a frame after the answer's last words, by `useSettled` in `Took`, with what the answer took, whether or not the buttons are there by then. `Took`, its wait, the figures and the notice of how a turn ended are untouched.
- **The marks come with the buttons.** The draw that brings them is `Answer`'s own, which draws `Took` again, not memoized; `Took` says the passages anew in it (`passagesOf`), and `Passages` reads the article again in its layout effect, in that draw's commit, before its paint. So the marks are painted with the buttons, never before them nor a paint after them; a line that came before the buttons stands without its marks until then.
- **Unchanged:** no button while an answer arrives, nor once its `finish` chunk is in and its stream hasn't ended; none in a thought; a stopped or cut-off answer's numbers once the conversation's read says the turn ended; the press, the keys, the items, the article's text.
- **Nothing is built for an answer on the page whose numbers go from some to none:** a new answer is a new message, with a key of its own.
- **Two sentences of this record's decision are replaced by this revision,** and stay as they were written: under "When", "an arriving one at its end, in the render that draws its words whole", and under "The marks", "so that the line is never painted without its marks".

#### Tests

- **the page** (`apps/web/components/chat/passages.test.tsx`), what it shows read at each of its changes by an observer of the document (`atEachChange`, in the test file), each state once: an arriving answer's number text in the change in which the answer ends, Stop gone and its words whole, and a button in a later change; an answer stopped on the page whose conversation's read is held until after the frame the line waits for, which the test gives (`holdFrames`), the line saying "3 passages shown to the model" with no button, then, in one change, the button and "3 passages shown to the model, 1 named in the answer", the named item marked, and no other state with the line; a stored answer's number a button, and its line marked, in the first change that shows the answer, and in no change without them.
- Two names of tests said what is no longer true, an arriving answer's number "a button at its end", and its marks "in the frame its line comes in, a frame after its last words": the first says "a button once it has ended" now, and the second goes on "where its numbers were buttons by then".
- The page is read at each change since a test that waits with Testing Library looks a task after the change it waited for: its `asyncWrapper` lets one pass (read in `apps/web/node_modules/@testing-library/react/dist/pure.js`), and what a change showed for that task alone, it doesn't see. The tests of the stopped answer and of the stored answer fail where the marks are read in an effect that runs after the paint, tried once on this revision's tree: the item of the list of what no test holds, above, "that the marks are read in a layout effect and not an effect", is held now.
- **What no test holds, and a review reads for:** that the draw that brings the numbers is one React may interrupt, since the simulated page has no frames to be long, so that numbers set a moment later by a timer would pass the three tests: the frames are measured, under "Measured", below; and that what is deferred is a string and not an array made at each draw, which changes nothing the page shows: planted, it failed none of the web app's tests.

#### Consequences

- **Easier:** the draw in which an answer ends is the same with passages as without, and the line under it says its marks with the buttons.
- **Harder:** an answer that arrived on the page is drawn once more after its end, and a test of what the page shows as an answer ends reads it at each change.
- **What it leaves:**
    - **the numbers are text for a moment after the answer's last words,** and a press there does nothing: under 4,000 words they were buttons 65 to 109 ms after the frame of the answer's end on the development machine, 167 ms in one try, and 250 and 283 ms after it with the CPU slowed four times (under "Measured", below);
    - **the line stands without its marks until then,** where it comes before the buttons: two to five frames at the machine's speed, and 11 and 14 with the CPU slowed;
    - **in a window narrower than about 350 px the line folds onto a second row when its marks come,** and what the answer took moves down by that row, 16 px: "6 passages shown to the model, 6 named in the answer" is 314 px wide, and the conversation has 288 px for it in a window of 320. Before this revision the line came with its marks, on its two rows;
    - **a draw of the numbers that urgent draws keep interrupting for 5 seconds is then made at once,** in one frame, as before this revision: React's own rule for a transition that waits (read, under "Measured"). Nothing was seen to bring it about: a turn of the wheel draws nothing unless the reader leaves the conversation's end or comes back to it (`away` in `apps/web/components/chat/follow.ts`), and the box's text is the browser's own;
    - **seen once, and not explained:** in one of 18 tries in Firefox, the first after a launch, two frames after the end's were 83.4 and 41.7 ms long, and not in the twelve tries made to see it again (under "Measured");
    - **the answer is still worked out a second time,** whole, in slices that React may set aside: the work is the same, and only when it is done changed. This answers the item of this record's "What it leaves", "at the end of an answer whose model was shown passages, its markdown is worked out once more, whole", which stays as it was written.
- **How to reverse it:** in `Answer` (`apps/web/components/chat/message.tsx`), the numbers back to the record's, `numbersOf(turn)`, without `useDeferredValue`; the comments of `Answer`, `Took`, `Passages`, `toThePassageOf` and `Markdown`; in `apps/web/components/chat/passages.test.tsx`, the three tests, `atEachChange` and `theAnswer`, and the two names; what `conventions/web/answers.md` says of when the numbers are buttons and when the line says its marks; and the pages: `docs/known-limitations.md`, `docs/performance.md`, `docs/development.md`.

#### Measured

The supervisor's, 2026-12-12, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository.

**The run,** on a scratch stack of `0565dd9`, its production build, the fake's quiet model paced through a proxy, in Playwright's Chromium, Firefox and WebKit: the same answer asked with a handbook on its branch, the turn shown six passages, and without, shown none, in turns, a conversation of its own each try. The frame in which the answer ends, in ms:

| 4,000 words at 300 a second (19,729 characters, 31 numbers, 37 buttons), three tries each | With passages | Without |
|---|---|---|
| WebKit | 73, 83, 97 | 31, 34, 47 |
| Firefox | 83.3, 67.6, 75.7 | 16.6, 16.7, 17.5 |
| Chromium | 50.1, 33.3, 33.4 | 16.8, 16.8, 16.8 |
| Chromium, the CPU slowed four times | 233.2, 183.4, 233.3 | 33.3, 33.3, 33.4 |

- **By length,** with / without, two tries each: 1,000 words, WebKit 43, 39 / 20, 24, Firefox 25, 15.8 / 9.3, 10.7; 2,000 words, WebKit 48, 55 / 26, 40, Firefox 57.5, 41.5 / 9.3, 16; 8,000 words, at 600 a second, WebKit 118, 134 / 65, 52, Firefox 108.7, 109.2 / 16.8, 16.7. Over 50 ms from about 2,000 words on.
- **The same 4,000 words with no number in them,** the turn shown six passages all the same: WebKit 71, 97, Firefox 66, 58.6. So it is the answer worked out once more, not the buttons: the turn's record alone hands the library the other list of plugins.
- **An answer of 1,500 lines of code** ends as without passages: WebKit 187, 210 / 173, 192.

**The candidate,** `const numbers = useDeferredValue(passages.join(","))` inside `Markdown`, in a scratch build of the web app. The frame of the end, with / without: WebKit 29, 33, 45 / 38, 37, 33; Firefox 32.5, 25, 17.2 / 15.8, 16.7, 16.2; Chromium 16.8 three times / 16.8 three times; Chromium with the CPU slowed four times 33.3, 50 / 16.8, 16.8. The numbers were buttons 68 to 73 ms after the end's frame in WebKit, 83.7 to 100.8 in Firefox, 66.7 to 83.4 in Chromium, and 233 to 300 with the CPU slowed; the folded line came before them, 21 to 27, 50.4 to 58.4 and 16.7 to 33.4 ms after the end's frame. The line reads which passages the answer names from the answer's buttons when it is drawn, so it stood without its marks, and nothing told it when the buttons came.

**React 19.3.1, `useDeferredValue`,** read in `apps/web/node_modules/react-dom/cjs/react-dom-client.development.js` (`mountDeferredValueImpl`, `updateDeferredValueImpl`): at a component's first draw it gives the value itself; at an update drawn urgently it gives the value before, and asks for one more draw with the new value, at a transition's priority, which React works in slices, and gives up and starts again when something urgent comes; in a draw that is itself a transition's, as the steps a stored conversation is drawn in (`apps/web/components/chat/chat.tsx`, `startTransition`), it gives the new value at once. It compares with `Object.is`: a value made anew at each draw, as an array, is deferred again at each draw. That copy, 19.3.1, is the one the component tests run. The page as built runs the copy Next.js 16.4.5 brings, `apps/web/node_modules/next/dist/compiled/react-dom`, 19.3.0-canary-278794d7-20261002 (`create-compiler-aliases.js` points `react-dom` there): the two functions are the same lines in it. Read there too: the draw it asks for is in one of the lanes of a transition (`requestDeferredLane`), worked in slices of 5 ms between which the browser may paint (`workLoopConcurrentByScheduler`, the scheduler's `frameInterval`), a slice ending only between two components; and such a lane is drawn at once, without slices, when it has waited 5 seconds (`computeExpirationTime`).

**Streamdown 2.7.1,** read in `apps/web/node_modules/streamdown/dist/chunk-7TTQLYRW.js`: each block of an answer is a memoized component of its own (`Block`), which compares `rehypePlugins` by identity, so React can stop between two blocks; the library starts no transition of its own.

**A throwaway of this design, in a scratch copy,** the deferred value in `Answer` and nothing else changed: all 1,314 tests of the web app passed unchanged. What the simulated page showed at each of its changes, read by a `MutationObserver` on the document's body (`subtree`, `childList`, `attributes`, `characterData`), each state said once:

- **an answer that ends,** the recorded `passages.sse`, its last piece naming the first passage: a change with the answer over, no Stop, its words whole and no button, then a change with the button, then the line with its marks. On the tree before, the first change in which the answer is over has the button;
- **an answer stopped on the page,** the conversation's read held back until 100 ms after the Stop, so that the frame of `useSettled` has passed: a change with the line "3 passages shown to the model" and no button, then one change with the button and the line saying "3 passages shown to the model, 1 named in the answer". On the tree before, one change with all three;
- **a stored answer:** on both, the article, its button and the line with its marks in one change.

So the simulated page tells the draw of the end from the draw that brings the numbers: Testing Library waits outside React's `act`, where the deferred draw is a task of its own, and an observer's callback runs between the two.

**This revision as built,** on the same scratch stack with this revision's tree as its web app, and `0565dd9` swapped in between two rounds of it, 10:59 to 11:27 UTC, the machine's load 3.5 to 8.0, by the run's probe, which here also notes the frame in which the line says its marks: the same 4,000 words at 300 a second, with passages and without in turns, a conversation of its own each try. The longest frame from 100 ms before the frame of the answer's end to 700 ms after it, which holds the draw that brings the numbers too, in ms:

| | With passages | Without |
|---|---|---|
| WebKit, six tries | 30, 38, 29, 24, 31, 35 | 38, 39, 33, 37, 29, 24 |
| Firefox, 18 tries | 16.7 to 42 in 17 of them, 83.4 in one | 9.3 to 24.3 |
| Chromium, two tries | 16.8, 16.8 | 16.7, 16.8 |
| Chromium, the CPU slowed four times, two tries | 33.4, 33.3 | 33.4, 16.8 |
| `0565dd9` between the rounds, WebKit, two tries | 85, 79 | 34, 38 |
| `0565dd9` between the rounds, Firefox, two tries | 125, 50.7 | 9.3, 15.9 |

- **The frame of the end itself,** with passages: 24 to 38 ms in WebKit, 7.4 to 24.8 in Firefox, 16.7 in Chromium, also slowed.
- **The numbers were buttons** 65 to 71 ms after the end's frame in WebKit, 74.3 to 108.6 in Firefox in 17 tries, 66.7 and 83.3 in Chromium, and 250 and 283.2 with the CPU slowed. **The line came before them,** 15 to 21, 16.3 to 66.6, 33.3 and 33.4, and 50 and 66.7 ms after the end's frame, and stood without its marks for two to five frames, 11 and 14 slowed. **In each of the 34 tries with passages, these and those below, the buttons and the line's marks came in one frame:** none had the line with the one and without the other.
- **8,000 words at 600 a second,** two tries each, with / without: WebKit 47, 39 / 48, 34, where it was 118, 134 / 65, 52; Firefox 34, 33.3 / 17, 16, where it was 108.7, 109.2 / 16.8, 16.7. The numbers were buttons 103 and 111, and 142.3 and 150 ms after the end's frame.
- **An answer of 1,500 lines of code** ends as it did, with passages or without: WebKit 181, 171 / 149, 156.
- **The one try in Firefox,** the first after a launch: the end's frame 24.8 ms, the next 16.8, then one of 83.4 in which the line came, one of 41.7, and one of 25 in which the numbers were buttons and the line said its marks, 166.9 ms after the end's frame. Followed with twelve tries more, four launches of three, with a chain of timers in the page that says when one task held its thread for over 30 ms: the longest frame around the end 16.7 to 42 ms, and in the one of 42 one task of 41 ms, in the frame the line came in. That afternoon Firefox had frames as long while an answer arrived, with passages and without, 75.6 ms 2.1 s into one, and 66.7 and 59.2 ms into another: the try may be the machine's, and what held that frame is not known.

**The look,** in the page as built, on the running stack (`make up` with this revision's tree, 127.0.0.1:8080, whose scripts are the very ones measured above), 11:35 to 11:38 UTC, in Playwright's Chromium 158, Firefox 159 and WebKit 27.2, each a new guest, the window 1280 by 800, with the shipped models; what the log held was noted at each change, with the number of frames drawn until then:

- **A short answer,** two sentences that name two passages: its numbers were buttons a frame before its line came, or in that frame, and the line said "3 passages shown to the model, 2 named in the answer" from its first change, in each engine.
- **A long follow-up,** 2,257 characters in Firefox and 3,351 in WebKit, naming three passages: in Firefox the numbers were buttons a frame before the line, which came with its marks; in WebKit the line came first, without them, and the buttons and the marks in a change of their own within the same frame. In Chromium the model named none in its 3,292 characters, and the line said "3 passages shown to the model".
- **An answer stopped once it had named a passage:** no button while it arrived; after the stop the line came saying "3 passages shown to the model", and the button and "…, 1 named in the answer" in the next change, a frame later in Firefox and within the same frame in Chromium and WebKit.
- **In every change in which an answer had its buttons and its line, the line had its marks;** the element the answer's words are drawn in said the numbers it was given, `data-numbers="1,2,3"`, from the change that brought the buttons, also where the answer named none; the article was of one height before and after it, 872 px under the long answer in WebKit, and what the answer took stood at the same place under it.
- **After a reload** the answer, its two buttons and the line with its marks were in the first change that drew any of them. A press on a number had its passage's text under its line 34 to 91 ms later, over the three engines' twenty presses, and no frame from a press on was longer than 23 ms.
- **The line's sentence at narrow widths,** laid out beside the line as the line is styled: "6 passages shown to the model" one row of 16 px at every width; "6 passages shown to the model, 6 named in the answer", 314 px wide, one row in a window of 360, 390 and 1280, and two rows, 32 px, in a window of 320, where the conversation leaves it 288 px.
- No error of the page in any engine, and nothing of the look left on the stack.

**Planted mistakes,** in a scratch copy, each run against the tests of the page that should notice: 9 of 10. A test failed for the deferred value taken out, for a first draw deferred too, for a line that reads its answer's buttons once, for the marks read after the paint, for the deferred value inside `Markdown`, for the passages said once a turn and not anew at each draw of `Took`, for the numbers given while the answer still arrives, for no `data-numbers`, and for the numbers never given. None failed for an array deferred in the string's place, in the page's tests or in all of the web app's.

### 2026-12-12: a press draws the line's list first

Since [ADR 0062](0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md)'s revision "the list under a line is drawn once the line is opened", a line that nothing opened holds no item for a press to find. So a press no longer finds the line as the article's next sibling: `Answer` holds a ref, which `Took` hands down to the line, and the line gives it a handle (`useImperativeHandle`). The article's handlers find the number as before (`numberAt`, `keyedNumber`), and call the handle with the passage's number, which draws the line's list at once, in the press's own handler (`flushSync`), and then does what the press did, in its order (`toThePassageOf`, which takes the line and the number now): the line's `open`, the item's, the keyboard on the item's `summary`, and the item to the middle of the window. With no line on the page yet the ref is empty, and nothing happens, nor throws, as before. No longer as written, and staying as they were: under "Context", that the line has no `onToggle`, which it has now, by which a line opened another way than by a click on its `summary` draws its list, and which changes nothing after a press on a number; and under "The press", that a press "finds the line of this answer, the `details` that is the article's next sibling". "No state of React's for either" still holds of the line's and the item's open state, which a press sets by their own `open`: the state the line has now is whether its list is drawn, which a press sets first. A press still draws nothing of the answer again: the list is the line's own draw.
