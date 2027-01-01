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
