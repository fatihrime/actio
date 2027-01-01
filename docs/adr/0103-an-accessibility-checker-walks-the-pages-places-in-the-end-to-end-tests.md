# 0103. An accessibility checker walks the page's places in the end-to-end tests

- **Status:** accepted
- **Date:** 2027-01-01

## Context

The web app had no accessibility checker. What its page owes to somebody who doesn't see it, or sees it badly, was held piece by piece: the tests find its parts by their roles and names, a survey of its own holds what a finger presses ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "under a finger, and in a window as narrow as a phone's"), another what forced colours leave (the same record, revision "with forced colours, what stood apart by its ground has a line"), and 28 things were named at the hand-overs of earlier steps and left for later. Nothing computed the contrast of its words.

The usual checker is axe-core, which `@axe-core/playwright` runs inside a page that Playwright drives. Both are under the MPL-2.0, a license the project's rules didn't allow.

Measured on 2027-01-01, on `0cda6cb`, before anything was written: axe-core 4.14.1 over 26 states of the page on the end-to-end stack, with every rule that it ships turned on, and `target-size`, in Playwright's Chromium 158, WebKit 27.2 and Firefox 159, at 1280 and 390 px, light and dark.

1. **In the dark the checker took the page's ground for white.** The page named no ground of its own: `html` and `body` computed to `rgba(0, 0, 0, 0)`, and the browser painted its own, `Canvas`. The checker reads grounds from the elements, and white is what it takes where none is named: so the words of the dark page failed against a ground they never stand on, the quiet ones at 2.62:1. With the root told its ground by name, `background-color: Canvas`, the dark page had no finding. That changes nothing that is seen: of 72 pairs of pictures, three engines, the system light and dark, the reader's choice against the system's, forced colours, two places, 64 were the same byte for byte, and 8, all Chromium's of a light page, differed in 12 to 28 dots of 700,000, by 1 of 255, at rounded corners.
2. **The quiet words had 4.39:1 on the muted ground in the light,** where WCAG 2.2 requires 4.5 (1.4.3). They were zinc-500, `#71717b`: 4.39 on the muted ground, zinc-100, 4.62 on the list's, zinc-50, and 4.83 on white. It was found at three places: the price in the row of the menu of models that the keyboard is on, the second line of a file's row in the box, and a file's name under its question. In the dark, zinc-400 on zinc-800 has 5.68.
3. **The line that waits faded below what words need.** "Waiting for the model…" pulsed by Tailwind's own animation, which takes the opacity to a half and back. The checker met it at 3.33 to 3.47:1, and at its faintest it had 1.98 on white, and 2.5 to 2.7 in the dark.
4. **The folded lines under an answer were 16 px high,** with room for a circle of 16.6 px around them, where 2.5.8 asks for 24 px, of themselves or with the room around them: the line of the passages its model was shown, and each passage's own in it.
5. **The dialog that shows a link's address** is a `role="button"` around three buttons (`nested-interactive`). It is the markdown library's own element.
6. **A block of code whose line is wider than it** scrolls sideways by itself, and nothing in it can have the keyboard (`scrollable-region-focusable`). Seen at 390 px.
7. **Chromium and WebKit agreed on every finding. Playwright's Firefox died under the checker:** at once under each of two rules alone, `hidden-content` and `landmark-unique`, and with those two off, at the first thing typed after the checker's second run, in four walks of four. The same steps ran in it without the checker in an earlier survey. The cause was not found.
8. **What the checker couldn't decide,** which it lists apart, was mostly a ground it can't work out where something lies over something else, a formula's letters, and two kinds of buttons whose names it wasn't sure match their words.

Tools under the MPL-2.0 were in the tree already, by the installed packages' own metadata: `axe-core` 4.14.0 itself, through `eslint-plugin-jsx-a11y`, which `eslint-config-next` brings; `lightningcss` 1.33.0, through Tailwind's and Vite's builds; and in Python `hypothesis`, `pathspec`, through mypy and Zensical, and `certifi`, through `httpx`, the older test fixtures' client. None of them is among what Actio puts into an image. The base Python image's own pip carries a copy of `certifi`, as that image ships it.

## Options considered

**Where the checker runs:**

1. **After every end-to-end test,** by the fixture that already fails a test when a script of the page breaks (`e2e/chat.ts`).
    - Pro: no walk to write, and every state that a test ends in is checked.
    - Con: a test ends in the middle of an animation, on a page broken on purpose, or on no page at all. What is checked is where tests happen to end, and not the page's states, and a failure names a test that is about something else.
2. **In the component tests,** in the simulated page.
    - Pro: fast, and each component by itself.
    - Con: the simulated page lays nothing out and has no colours. Of the six findings above it could have shown one, the dialog's.
3. **In a spec of its own, which brings the page into each of its states** (chosen).
    - Pro: a failure names the state and the element, and the list of states is there to read.
    - Con: a state that nobody adds isn't checked.

**What is done with a finding that stays:**

1. **Its rule is turned off, or its element left out of the checker's reading.**
    - Con: what else that rule would find, or that element would hold, is never heard of. And nobody learns that it was mended.
2. **It is named where it is expected, a rule and an element, and has to be found** (chosen).

## Decision

**`e2e/accessibility.spec.ts` brings the page into each of its states and has axe-core read it there. A state where the checker is sure of something wrong fails, whatever the rule. Six things that it found are mended, and two are named exceptions, which fail too once they aren't found any more.**

- **The rules:** every one that the checker ships turned on, its "best practices" among them, and `target-size`, the one rule of WCAG 2.2 at AA that it ships turned off.
- **The walk:** 27 states in the light and in the dark at a desktop's width, in 16 tests, and 3 in a window 390 px wide. A new chat; the menu of models; the line that waits, at both ends of its pulse; an answer of markdown, with a thought folded and opened, and once more in a window that it scrolls in; the dialog that shows a link's address; an answer with two versions, said to be good; a question being edited; what an answer's tools did; a turn that failed; a file in the box, and the passages under its question's answer; the list of conversations, a title being written in it, the question before a delete, and a search that found something and one that found nothing; the instructions; the form that signs up, as it is found and refused, and a login refused; an account's place, a new key in it, its new chat and its inbox. And narrow: the list over the chat, the menu, and a block of code wider than its box.
- **A state is read once it has settled:** the page's animations and transitions that have an end are waited for, by the browser's own word, and not by a time. The one without an end, the line that waits, is held still by its test, at its beginning and at its middle: caught wherever it is, a pulse that fades would fail now and then.
- **The window is 3,000 px high,** so that nothing of a state is scrolled out of sight. The checker can't work out the ground of words that are: of an answer with headings, a table, code, a formula and a diagram it left 16 to 28 things undecided in a window 720 px high, and 5 in one 2,400 px high. In a window that high nothing scrolls down, and what the checker says of a box that scrolls it would never say: so the answer of markdown is read once more in a window 720 px high, where most of the conversation is out of sight, and the checker is sure of nothing wrong there either.
- **A state that fails doesn't end its test** (`expect.soft`): one run says everything that is wrong, and where.
- **An exception is a rule and a selector that the element found has to match,** named at the one state it is expected in, with its reason. So the day the library mends its dialog, the walk says to take the exception out. There are two: the dialog, whose markup the page can't write, and the block of code, which the next step mends together with the table and the formula that scroll the same way. That needs a design of its own.
- **What the checker can't decide isn't asserted.** It is a list for a person to look through, and changes with what lies over what.
- **Chromium alone,** as every end-to-end test.

**What was mended:**

- **The root names its ground,** `bg-background` on `<html>` (`app/layout.tsx`), which is `Canvas`, the one it had.
- **The quiet words are a shade darker in the light:** zinc-500 with 20 % of zinc-600 mixed in, `#6b6b75`. They have 4.79:1 on the muted ground, which decides, 5.04 on the list's and 5.26 on white, as the checker reads them. With 15 % they had 4.71 on the muted ground, and with 25 % 4.93. The dark colour stays.
    - **A colour made of one that isn't there passes the checker.** Tailwind writes a theme colour's variable into the styles only where something names it, and nothing named zinc-600 before. A `var()` of a variable that isn't there makes the whole colour invalid, the words then take the colour of the words around them, and those have contrast enough. So both greys are named whole in `app/globals.css`, and the walk holds, in the light and in the dark, that a quiet line hasn't the colour of the page's words.
- **The line that waits pulses by its colour:** from the quiet words' to the page's words' and back, as long as before and by the same easing. So it is never fainter than quiet words are, and more to be read at its middle, not less. It stands still, as before, for whoever asked their system for less motion.
    - **A colour is drawn anew at each frame, by the page's own thread,** where a browser can leave an opacity to its compositor. Measured in Chromium, three rounds of five seconds each, in another order each round, by a probe that itself asks for every frame: a second of the pulse by its colour took that thread 31 to 53 ms, a second of one by its opacity 17 to 26, and a second of a line that stands still 11 to 18. Each drew 60 frames a second. The line is there while an answer waits for its first words, and no longer.
- **The folded lines under an answer are 24 px high,** that of what its tools did, that of its passages, and each passage's own: 4 px of padding around the words, taken back by a margin. Their outline is drawn inside those 4 px, where it stood around the words alone. With the keyboard brought to each of the three lines by its own key, a picture of the line as built and one of it with the size, the corner and the outline it had were the same byte for byte in Firefox and in WebKit, and in Chromium but for one dot of the passages' line, by 4 of 255.
    - **Folded, nothing moves for it.** An opened list of passages has 8 px between two items' words where it had 2, and 8 over the first where it had 4: 10 px more for two passages, 34 for six. An opened list of what the tools did is as high as it was. Measured in Chromium, Firefox and WebKit, at 1280 and 390 px, the same in each, but for the six, which are worked out.
    - The checker lets a lower line be where there is room around it, as it let the one of what the tools did. So the walk measures the three by itself: 24 px each.
    - The addresses that a call read or found are a line high still, and so are the links "Back to the inbox" and "How to set up a model". None of them is in a state of the walk: the stack's tools reach no page, its inbox has no chat, and its models can answer.
- **The box of a task list has a name, `Done`,** one for every box and the page's own, whose state says whether it is (`taskBoxes` in `lib/chat/markdown.ts`). Not the item's words: they are read after the box all the same, and would be read twice, and an attribute would hold what a model wrote. Every box to tick in an answer gets it, wherever it stands: the parser makes no other, and a model's HTML is never made into elements. A guard for another kind was built first and taken out: planted as a mistake, its absence failed nothing, since no answer can reach it.
    - **Mended, and no exception:** the library draws the box from the parsed answer, where the page has a step of its own already, the one that makes a passage's number a button ([ADR 0016](0016-answers-shown-as-markdown.md), revision "a passage's number is a button the page makes"). The name is given at the same place, after the library's cleaning and before `harden`, with nothing loosened for it. The dialog's markup is made by the library itself, where the page has no such step.
- **Code is coloured in the pair of themes that GitHub uses today,** `github-light-default` and `github-dark-default`, where it was `github-light` and `github-dark`, the markdown library's own choice. A block of code stands on the page's ground, the browser's, and never on the theme's: white in the light, and in the dark `#121212` in Chromium, `#1c1b22` in Firefox and `#1e1e1e` in WebKit.
    - **The pair before had a colour too faint in each theme,** by the themes' own files and WCAG's formula: in the light `#e36209`, a function's parameter in TypeScript and Go or the mark of an item in Markdown, 3.49:1; in the dark `#6a737d`, a comment, 3.89 in Chromium, 3.55 in Firefox and 3.46 in WebKit.
    - **Every colour that the new pair gives a word has 4.5 or more there.** The least are the comments': 4.55 in the light, and in the dark 6.09, 5.55 and 5.42. `lib/chat/colouring.test.ts` holds the whole palette of whichever pair the page names, on those four grounds, since the walk shows a few of its colours.
    - **Three kinds are left out of that,** by the themes' names for them: `carriage-return`, `markup.ignored` and `markup.untracked`. Theirs are colours for a ground of their own, which Shiki doesn't draw: `#f6f8fa` and `#eaeef2` on white, `#161b22` in the dark. No word is drawn in one: of Shiki's languages MDX alone names any of the three, `carriage-return`, for the spaces that a line ends with.
    - **Mended, and no exception:** the themes are the page's to choose, and there is a pair whose colours pass. `github-dark-dimmed` doesn't, with comments at 4.41 in Firefox and 4.30 in WebKit. GitHub's two themes of high contrast do, and look like something else.

**The license.** The maintainer said yes on 2027-01-01 to axe-core as a tool of the tests alone. The rule in the root `AGENTS.md` now says it of any tool that only the build, the checks or the tests run: it may be under the MPL-2.0, used as its project publishes it, when nothing of it reaches a container image or what a page is sent. Such tools are listed in `THIRD_PARTY_NOTICES.md`. The license asks that changes to its own files be shared, and Actio changes none and ships none.

**Both packages are pinned to an exact version.** The checker's version decides which rules run, so an upgrade is a change to check, as `ai`'s is.

### Found while the walk was written

The look above asked for its answer of markdown with a directive in the question, for which the fake model joins all of the question's lines into one. So what it checked was a paragraph, and never a table, a block of code or a list. The walk's answer is laid out, and the checker is sure of two things more in it, in Chromium and in WebKit:

- **`label`: a box to tick in an answer's list had no name.** `- [ ] a box to tick` is drawn as a disabled checkbox with its words beside it, and nothing tied the two together.
- **`color-contrast`: a comment in a block of code had 3.89:1 in the dark,** and 3.46 in WebKit. The themes' own files then showed the light one's colour too faint as well, which the walk's first code, a few lines of Python, had no word in.

Both are mended, the last two above. The walk's code is TypeScript now, with a parameter and a comment in it: the two kinds of word that were too faint, each in its scheme.

The review then found that answer short of five kinds still: a picture, whose place is quiet words on the muted ground by the page's own classes, a fourth place of that pair; a note at the foot; HTML, which is shown as it was written; a formula within a line; and words struck through. With them in it, the checker is sure of nothing more.

**Measured on what was built,** on 2027-01-01:

- **The walk's time:** `make e2e` ran 224 tests in 2.4 minutes of Playwright's, 3 minutes 4 seconds in all, where 207 took 2.3 minutes before. The walk's 17 took 104 seconds among the others, the longest 9.3 of Playwright's 30.
- **In the three engines,** on a stack built from the tree, in the light and in the dark:
    - the root's ground is white in the light, and in the dark `rgb(18, 18, 18)` in Chromium, `rgb(28, 27, 34)` in Firefox and `rgb(30, 30, 30)` in WebKit;
    - the line that waits has one animation, 2 s long, and an opacity of 1 at its beginning, a quarter in and at its middle; its colour is the quiet words' at the beginning and the page's words' at the middle. In Firefox the read a quarter in met the line as it was drawn anew, and gave nothing;
    - each folded line, of a tool's call and of passages, is 24 px high;
    - the checker, in Chromium and in WebKit, was sure of nothing at the menu of models, the line that waits, a tool's call and the passages.
- **Through a real model,** the shipped one, one guest and one question with a file, in Chromium: the line that waited for the model pulsed by its colour with an opacity of 1; the answer's three folded lines were 24 px high; and the checker was sure of nothing, in the light and in the dark.
- **Mistakes planted** in a copy of the tree, to see the checks fail:
    - **nine in the component tests, one at a time, each failed one:** the root without its ground; the box without its name, named before the library's cleaning, under a turn shown passages and one shown none, and not named where passages are shown; each theme of before; a theme that the worker wasn't made with; and `github-dark-dimmed`;
    - **ten in the page or in the spec, in three stacks built from the copy, each failed the walk:** the quiet words as they were, at seven states, the picture's place among them; the quiet words mixed of a colour that the styles don't have, in the light, where in the dark the build keeps that scheme's colour apart and it stayed sound; the pulse by its opacity, at its middle in both schemes and never at its beginning; a passage's line 16 px high, by the walk's own measure, since the checker let it be with the room the list gives it now; the box without its name; the themes of before; the root without its ground, 194 lines in the dark; an exception named where nothing of it is found; the narrow window's exception not named; and a button with neither a label nor a title;
    - **two planted changes failed nothing, and neither was a mistake:** the same button without its label alone, which its title names still, and the guard for a box to tick outside a task list, which came out of the source.
- **The images:** the web image built from this tree holds no `axe-core` and no `lightningcss`, and the API image's own packages none of the three Python tools.

## Consequences

- **Easier:**
    - a change that takes a word's contrast, a control's name or its size fails a test, which names the element and the reason;
    - a finding that stays is written down where it is expected, and is heard of when it goes.
- **Harder:**
    - a new place of the page, or a new state of one, owes its place in the walk, and nothing but a review notices one that was forgotten;
    - an upgrade of the checker may bring a rule that the page fails;
    - another pair of themes for code has to pass the test of its whole palette, and an upgrade of Shiki that changes this one's too;
    - 17 tests more in `make e2e`.
- **Code looks a little other than it did:** its keywords, names and strings are in GitHub's colours of today, near those of before.

### What it leaves

- **Nobody has listened to the page.** The checker computes contrast and sizes, and reads roles, names and how they are nested. It doesn't say what a screen reader makes of the page, nor whether that makes sense, and no screen reader was used here ([known limitations](../known-limitations.md#the-chat-with-other-eyes-ears-and-hands)).
- **What the checker can't decide is asserted by nothing.**
- **Chromium alone.** WebKit was looked at by hand, once. Firefox's death under the checker is unexplained.
- **The two exceptions.** A block of code, a table or a formula that is wider than its box scrolls sideways by itself, and in Safari's engine the keyboard can't be put on any of the three. Chromium and Firefox put it there by themselves, as a look at 390 px showed, which the checker doesn't take into account.
- **A state is checked only once it is in the walk.** Among those not in it: a usage limit that is reached, a question refused for now, with its countdown, the notice while the server can't be reached, a tool's call under way, a diagram that can't be drawn, a key that was revoked, a chat of the inbox, which the stack has none of, the narrow window in the dark, and the pages with forced colours.
- **The pulse is the page's own thread's to draw,** at about twice what the one by its opacity took it, as measured above: while that thread is busy, as when the code that draws markdown arrives, the line's colour stands still for as long.
- **A rule that breaks inside the checker is listed with what it can't decide,** and fails nothing.

**Why now, and not at the start:** the page was never held to a checker. Its colours and its sizes were looked at by eye, place by place as each was built, and by surveys written for one question each. Each of the findings above was there to be seen for weeks: 4.39 looks like 4.5, and nobody looks at a pulsing line at its faintest.

### How to reverse it

Take out `apps/web/e2e/accessibility.spec.ts`, the two packages, and the rule in `conventions/web/interface.md` with its line in `apps/web/AGENTS.md`. Nothing of the page stands on them: the six mends can stay, each by itself. The bullet about the MPL-2.0 in the root `AGENTS.md` and the list in `THIRD_PARTY_NOTICES.md` are true without axe-core as well.

## Revisions

### 2027-01-01: what scrolls sideways by itself in an answer takes the keyboard

What no longer holds: that a block of code wider than its box is one of the two exceptions, which the next step mends, and, under "What it leaves", that in Safari's engine the keyboard can't be put on a block of code, a table or a formula that is wider than its box. And a diagram that can't be drawn is in the walk now.

#### Context

**Measured** on 2027-01-01, on the end-to-end stack built from `8fe7d37`, in Playwright's Chromium, Firefox and WebKit, at 390 and at 1280 px, with real keys. The answer held a formula that stands alone, two tables, one of them with a link in a cell, three blocks of code, alone, in a quote and in a list's item, and a diagram that can't be drawn, each wider than its box, and one of each that fits.

- **Four kinds of box scroll sideways by themselves,** seven boxes in that answer, at both widths: the element inside KaTeX's block, which the page's own rule makes scroll; the markdown library's box around a table; its box of a block of code; and the page's own, in which a diagram that can't be drawn is shown as it was written.
- **Tab stopped** in Chromium at six of the seven, and not at the table that holds a link: it makes such a box a stop only where nothing in it takes the keyboard. In Firefox it stopped at all seven. In WebKit at none, by Tab or by Option+Tab, and a script's `focus()` took no hold on any of them either: so in Safari's engine nobody scrolled one without a pointer.
- **The checker** was sure of six `scrollable-region-focusable` there, in Chromium and in WebKit alike, at every one but the table with the link. It reads the markup, and not what an engine does.
- **On the full screen the library draws a table** from its rows alone, in a box of its own that scrolls, by 754 px sideways at 390 px, with nothing in it that takes the keyboard. The checker is sure of the same rule there.

#### Decision

**Each of the four is a stop of the Tab key, always, by attributes that the page writes, and the arrow keys scroll it there.**

1. **A table** is given `tabindex="0"`, and nothing else: it has its role, and no name is made up for it. The library puts what the parsed answer says of a table on the `<table>` itself, and with the keyboard on that the arrow keys scroll the box around it.
2. **A block of code's box, a formula that stands alone and a diagram shown as written** are each given `tabindex="0"`, `role="group"` and a name, "Code", "Formula" and "The diagram as written". The names are the page's words, the same whatever the answer says or the block's language is called. A formula in a link's words has none of the three: the library draws a link as a button, and the keyboard would stop on that and again inside it, where Enter opens nothing.
3. **The attributes are written on the parsed answer,** where the box of a task list is given its name, after the library's cleaning and before `harden` (`keyboardStops` in `lib/chat/markdown.ts`). A formula's are written once KaTeX has drawn it, since it is drawn after both: the library's plugin for formulas is run inside one of the page's own (`withFormulaStops` in `components/chat/markdown.tsx`, `formulaStops`), which fails as its module loads where an upgrade gives something else than a plugin with its options. What an answer may do is as it was ([ADR 0016](0016-answers-shown-as-markdown.md), the revision of the same day).
4. **Each shows that the keyboard is on it** as the list's region and `main` do, by an outline of 2 px in the ring's colour, inside its edge, where the browser says that the keyboard is to be shown. A table's goes around its box: on the `<table>` itself the box cut it off wherever the table was wider, and its top and bottom lines alone were seen. The box is asked for it by its own `:has(> table:focus-visible)`, a form that [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the keyboard's place is never asked of an element around it", had not measured: in Safari's engine, on a page of 22,793 elements with 185 tables, a move of the keyboard took 0 to 1 ms of style in the middle of sixteen, for each of five pairs of controls, with no rule, with the table's own outline and with the box's, in two spellings. In the same probe the two forms that were found to cost took 6 to 7 ms and 30 to 46. And it costs nothing while an answer arrives, when elements are added and nothing moves the keyboard: on the same page, a row added to a table, a table added to an answer and a paragraph added to it, sixteen times each, took 0 to 1 ms of style in the middle with no rule and with each of the others, those two forms among them, and the layout after it 15 to 18 ms with all of them alike.
5. **The walk has no exception for code any more.** The narrow window's answer holds all four, each wider than its box, and the checker is sure of nothing there. The table on the full screen is a state of the walk, with the library's box as a named exception: the page can't write that markup. So there are two still, that one and the dialog that shows a link's address.

**The candidate was measured first,** the attributes set by hand on the page's elements:

- in the three engines Tab, Option+Tab in WebKit, stopped at each, the browser said that the keyboard is to be shown, ArrowRight scrolled its box and ArrowLeft back, and the keyboard stayed on it: in Chromium to 200 px after five presses and 120 after two back, in Firefox to 203 to 232 and 122 to 139, in WebKit to 78 to 80 and 38 to 40;
- with the keyboard on one, PageDown, Space and ArrowDown scrolled the conversation, the three engines alike, by 441 to 445 px for a page and 40 to 60 for the arrow;
- a press of the pointer on the code, on a table's cell and on the formula put the keyboard on that element with no outline shown, and PageDown then scrolled the conversation by a page. `main`, with a `tabindex` of its own, once took those keys away from what is in it: here the conversation's box is around the element, and scrolls;
- the checker was sure of nothing, in Chromium and in WebKit.

**Tests:** of the components, `components/chat/markdown.test.tsx`: which elements have the attributes, by the page's words, that nothing else has them, under a turn shown passages and one shown none, that the keyboard on a block of code stays there while the answer arrives, ends and is given its passages' numbers, and that the module fails at another kind of plugin. End to end, `e2e/sideways.spec.ts`, with real keys in Chromium: Tab comes to each of the four, each shows it, the arrow scrolls it, and after a press of the pointer on the code PageDown scrolls the conversation. And the walk.

**Not chosen:**

- **A stop only where a box really scrolls.** The page can't know that without measuring each box at each draw of an answer that arrives, and an attribute that a script sets is gone when the library draws the element anew.
- **The keyboard on a table's box,** as on the others'. The library gives that element nothing of what the parsed answer says.
- **A table of the page's own in the library's place.** Its look and its three buttons would be the page's to keep up with.
- **A WebKit project in the end-to-end tests.** The checker reads the same markup in any engine, and the suite runs in Chromium alone ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)). What the keys do in Safari's engine is looked at by hand.
- **`role="region"`.** Each would be a landmark of the page, and several of one name fail the checker's `landmark-unique`.

**Measured on what was built,** on 2027-01-01, on the end-to-end stack built from the tree, in the three engines, at 390 and at 1280 px, with real keys and nothing set by hand. The answer held two formulas that stand alone, three tables, one of them with a link, two blocks of code and a diagram as written, one of each kind fitting its box:

- **each of the eight is a stop,** with the attributes above and no others, and code between words, a formula between words and the `pre` inside a block's box have none. From the question's button to the box a question is written in there were 29 stops in Chromium, 31 in Firefox and 29 in WebKit, and one more in Chromium where the button that leads to the newest message stood on the page;
- **each shows the keyboard** by an outline of 2 px, 2 px inside its edge: on itself, and for each table on the box around it, with none on the table. After a press of the pointer on the code, on a table's cell, on the formula and on the diagram's text the keyboard was on that element and no outline was drawn;
- **the arrow keys scrolled each one that is wider than its box,** as with the candidate: at 390 px, five presses of ArrowRight to 200 px in Chromium, to 203 to 232 in Firefox and to 80 in WebKit, and two of ArrowLeft back to 120, to 122 to 139, and to 16 to 40. At 1280 px the same, but for the one table that had 179 px to scroll, which went to its end in Chromium and Firefox. The keyboard stayed on each;
- **PageDown, Space and ArrowDown scrolled the conversation** with the keyboard on one of each kind, by 441 to 445 px for a page and 40 to 60 for the arrow, and PageDown did after each press of the pointer. In one run of four in WebKit, on a machine doing other work, ArrowDown on a block's box had scrolled nothing half a second later;
- **the checker was sure of nothing** with that answer on the page, in Chromium and in WebKit, at both widths. With a table on the full screen it was sure of the library's box at 390 px, and of nothing at 1280, where the table fits the window;
- **nothing moved for the diagram's text:** the answer was as high with the `pre` as built as with the classes it had, 1,209.7 px in Chromium, 1,210.1 in Firefox and 1,209.4 in WebKit, and its letters began where they had. The `pre` is 8 px higher and begins 4 px further left, which its margin takes back;
- **a formula in a link's words is no stop:** Tab went from the link's button to the next button, the three engines alike. On the first build it was one, inside that button, which the review read in the code;
- **through a real model,** the shipped one, one guest and one question, in Chromium: the answer's block of code and its table were stops, with their attributes, a formula between words was none, and the checker was sure of nothing, in the light and in the dark at 1280 px, and at 390 px, where the code's box and the table's scrolled sideways. The keyboard put on the code's box 4.9 s into the answer was on nothing 1.2 s later: it was the page's first block of code, and the library had drawn its body anew for the colours. Put on that body, it was there still when the answer had ended;
- **mistakes planted** in a copy of the tree, to see the checks fail, with nothing planted first, which passed:
    - **twelve in the component tests, one at a time, each failed one:** a table, a block's box, a formula that stands alone and a diagram as written each no stop; code between words, a formula between words and a formula in a link's words each a stop; a block's name taken from its fence; a region's role; the attributes written before the library's cleaning; none under a turn that was shown passages; and another kind of plugin for formulas taken in silence;
    - **seven in three stacks built from the copy, each failed a test:** a formula, a block's box and a diagram as written no stop, which the walk named one by one and both tests with real keys failed at; a table no stop, at the walk and at the keys' test; the table's box asked by the wrapper around it, which the stylesheet's check refused; no outline around a table's box, at the keys' test; and the code's outline at a press of the pointer too, at the pointer's test.

#### Consequences

- **More stops.** Every block of code, every table and every formula that stands alone is a stop of the Tab key, also one that fits its box. In an answer of two formulas, three tables, two blocks of code and a diagram as written, the stops from the question's button to the box a question is written in went from 25 to 29 in Chromium, from 26 to 31 in Firefox and from 21 to 29 in WebKit.
- **In Firefox a table wider than its box is two stops,** the box, which Firefox makes one by itself, and the table.
- **A press of the pointer on one of them puts the keyboard on it,** where it was on nothing.
- **What "Copy table" puts on the clipboard as HTML has the table's `tabindex` in it:** the library copies the `<table>` as it stands on the page. Read in its source.

**What it leaves:**

- **The library's own boxes, which the page can't reach:** the table on the full screen, the walk's exception; and the box of an address longer than 100 characters in the dialog that shows a link's address, which scrolls down and holds nothing that takes the keyboard. Looked at on what was built, with an address of 733 characters, which its box scrolls by 356 px: in Chromium and in Firefox Tab stops at either box, and the arrow keys scroll it there; in WebKit at neither. The checker is sure of `scrollable-region-focusable` at the address's box too, in Chromium and in WebKit, and no state of the walk has so long an address.
- **A formula in a link's words that is wider than its line** is scrolled by no key: the keyboard is on the link's button around it. And of a link whose only words are a formula the checker is sure that it has no name (`button-name`), in Chromium and in WebKit: seen in the look at such a link, which is drawn as it was before this step, and is in no state of the walk.
- **Nobody has listened** to what a screen reader says of a group named "Code".
- **The keyboard on a block's box while the library draws a page's first block of code a second time** goes with the first body: the plain one and the coloured one are two elements. Seen through the real model, above; a later block of the page is drawn once.

**Why now, and not at the start:** Chromium and Firefox put the keyboard on most such boxes by themselves, and the tests run in Chromium. The checker, which reads the markup and not what the engine at hand makes of it, was the first to say so, and this was left for a step of its own then, since it needed a design.

### 2027-01-01: the addresses a call read, and the two links, have their 24 px

"The addresses that a call read or found are a line high still, and so are the links "Back to the inbox" and "How to set up a model"", in the decision, under the folded lines, no longer holds: each is 24 px high, by [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the last of what is pressed has 24 px, and 44 px was weighed and not built". The place of a chat of the inbox that isn't there, where the first of the two links stands, is in the walk of `e2e/phone.spec.ts` since then; it is in no state of this walk. And the sentence after it says too much of the stack: its search engine is cut off, but its tool read a page of the web in a look of that step. No test asks the web for one, so an address is in no state of either walk still.

### 2027-01-01: one exception left, a chat of the inbox that isn't there in the walk, and a screen reader's part read in the engines' trees

- **The walk has one exception, where it had two:** the box that a table stands in on the full screen. The dialog that shows a link's address was the other, `nested-interactive`, as markup that the page can't write. It can: the library asks for a dialog of the page's own, and has one ([ADR 0016](0016-answers-shown-as-markdown.md), revision "the dialog that shows a link's address is the page's own, and a formula in a link is named"). Its state stays in the walk, in the light and in the dark, and holds with nothing named. With the library's dialog went its box for an address of more than 100 characters, which no key scrolled in Safari's engine: the page's dialog scrolls as a whole, with the keyboard it has as it opens.
- **A link that is a formula alone is in the walk's answer of markdown.** The checker was sure that it had no name (`button-name`); the page gives it one.
- **The place of a chat of the inbox that isn't there is in the walk,** after the inbox, in the light and in the dark. A chat that is there still isn't, since the stack has none.
- **What a screen reader is told was read for the first time,** in the accessibility tree that each of the three engines makes of the page. The checker reads the markup, and says nothing of that: it was sure of the dialog's role, and not that Safari's engine leaves the three buttons out for it. What was found there is mended by that revision of ADR 0016 and by two more, of [ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md), on the line that tells of attached files, and of [ADR 0063](0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md), on a passage that can't be read. Nobody has listened to the page still.
- **One thing read there is left as it is, for ears to settle.** The line of an answer that waits, "Waiting for the model…", which "Stopping…" and a tool's line take the place of, is a status inside the conversation's log, and the log says that it is busy (`aria-busy`) from the question until the answer is over. Chromium takes the line for a region of its own, which isn't busy; Firefox says the line's words busy with the log (`container-busy`), and Safari's engine the line itself. A screen reader may wait with what is busy, and NVDA drops a change of an object that says so (read in its source, `nvdaHelper/remote/ia2LiveRegions.cpp`, on 2027-01-01): whether the line is said, nobody has heard. `aria-busy="false"` on the line, tried by hand, took the mark from its words in Firefox and changed nothing in Safari's engine, so it wasn't built. The other things read in the trees said what the page means them to: the two buttons under an answer, a passage's number and the lines of passages, the styles and the notice of a save in the instructions' place, the message a search led to, and the rows of the menu of models.
