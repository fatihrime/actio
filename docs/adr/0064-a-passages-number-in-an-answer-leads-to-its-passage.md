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
