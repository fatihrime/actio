// The page under a finger, and in a window as narrow as a phone's (ADR 0015, revision
// "under a finger, and in a window as narrow as a phone's"). What only a real browser
// shows: what the styles make of a window 320 px wide and of a pointer that can't hover,
// where a press of a finger lands, and which key a coarse pointer leaves to the browser.
// The browser is told that it is a phone's (`isMobile`, `hasTouch`), and then says so of
// itself: nothing can hover, and the main pointer is coarse. A desktop's Chromium all the
// same, with no keyboard on its screen, and no zoom at a box with small letters.
//
// The first two tests walk the page's places and survey each: what they hold there is the
// same everywhere. The others are about one thing each. Everything is pressed by `tap()`,
// and a question is sent by its button: Enter starts a new line here. The last one is
// under a mouse, for what a finger's styles must leave as it was.
//
// Not in the walk, since this stack can't bring them about: an address that a call read or
// found, its search engine being cut off, and a page that its tool can read being one of
// the web, which a test asks nothing of; a chat of the inbox; and the notice that a model
// isn't ready.
import { randomUUID } from "node:crypto";

import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { attach, CARE, READ_WITHIN, row } from "./files";
import { pickerOf } from "./models";

test.use({
  viewport: { width: 320, height: 568 },
  hasTouch: true,
  isMobile: true,
});

const PASSWORD = "correct horse battery";

/** A word of 80 letters, far wider than a line. */
const WORD =
  "Donaudampfschifffahrtselektrizitätenhauptbetriebswerkbauunterbeamtengesellschaft";

/** What an answer can hold that is wider than its line: a heading, a quote, a word and
 * code within a line, none with a place to fold; and a formula, a table and a block of
 * code, which scroll sideways by themselves. The fake model echoes it. */
const WIDE_THINGS = [
  "this:",
  "",
  `# ${WORD.slice(0, 44)}`,
  "",
  `> ${WORD.slice(0, 50)}`,
  "",
  `A word: ${WORD}.`,
  "",
  "Code: `velora.tyres.pressure_for_rider_kilograms_and_tyre_width_millimetres()`.",
  "",
  String.raw`$$p = \frac{m_{rider} + m_{bicycle} + m_{luggage}}{w_{tyre} \cdot d_{rim}} + \frac{a_1 + a_2 + a_3 + a_4 + a_5 + a_6 + a_7 + a_8}{b}$$`,
  "",
  "| Model | Tyre | Pressure in bar | What it is for |",
  "|---|---|---|---|",
  `| Tern 3 | 28 x 1.75 | 4.5 to 6.0 | ${WORD.slice(0, 30)} |`,
  "",
  "```python",
  "def pressure(rider_kilograms: float, tyre_width_millimetres: float) -> float:",
  "    return 0.5",
  "```",
  "",
  "the last line",
].join("\n");

/** Write a question and send it, as with a finger. */
async function ask(chat: Chat, question: string): Promise<void> {
  await chat.box.fill(question);
  await chat.send.tap();
}

/** Ask a question, and wait for its answer, which ends in `last`. */
async function converse(
  chat: Chat,
  question: string,
  last: string,
): Promise<void> {
  await ask(chat, question);
  await expect(chat.answers.last()).toContainText(last);
  await chat.answered();
}

/** Make the guest of this browser an account, by the form's own address: in a window this
 * narrow the header has no link to it. */
async function signUp(chat: Chat): Promise<string> {
  const email = `${randomUUID()}@example.com`;
  await chat.open("/signup");
  await chat.email.fill(email);
  await chat.password.fill(PASSWORD);
  await chat.main.getByRole("button", { name: "Sign up" }).tap();
  await expect(chat.accountLink(email)).toBeVisible();
  return email;
}

/** What is wrong with a place for a finger, or in a window this narrow. */
interface Faults {
  /** How far the page itself scrolls sideways, and down, in pixels. */
  sideways: number;
  down: number;
  /** What scrolls sideways by itself and isn't meant to: the conversation, or a place
   * that stands in a box of its own, as the forms, the list and the inbox do. */
  scrolling: string[];
  /** What a finger presses without seeing it. */
  unseen: string[];
  /** What is pressed and is under 24 px in a direction, but for a link in a sentence. */
  small: string[];
  /** The boxes to type in whose letters are under 16 px. */
  letters: string[];
}

const NONE: Faults = {
  sideways: 0,
  down: 0,
  scrolling: [],
  unseen: [],
  small: [],
  letters: [],
};

/** Runs in the page: what is wrong with the place that is on it. */
function survey(): Faults {
  const shown = (element: Element): DOMRect | null => {
    const box = element.getBoundingClientRect();
    return box.width > 0 &&
      box.height > 0 &&
      getComputedStyle(element).visibility === "visible"
      ? box
      : null;
  };
  /** An element as a person would name it, with its size. */
  const say = (element: Element, { width, height }: DOMRect): string => {
    const name =
      element.getAttribute("aria-label") ??
      element.getAttribute("title") ??
      (element instanceof HTMLInputElement
        ? element.labels?.[0]?.textContent
        : element.textContent) ??
      "";
    return `${element.tagName.toLowerCase()} “${name.trim().slice(0, 40)}”, ${width.toFixed(1)} x ${height.toFixed(1)} px`;
  };
  const opacity = (element: Element | null): number =>
    element === null
      ? 1
      : Number(getComputedStyle(element).opacity) *
        opacity(element.parentElement);
  // Its size is the line's around it, which WCAG 2.2 leaves out too (2.5.8).
  const inASentence = (element: Element): boolean =>
    element instanceof HTMLAnchorElement &&
    getComputedStyle(element).display === "inline" &&
    (element.parentElement?.textContent.trim().length ?? 0) >
      element.textContent.trim().length;

  const unseen: string[] = [];
  const small: string[] = [];
  for (const element of document.querySelectorAll(
    'a[href], button:enabled, input:enabled, textarea:enabled, summary, [role="button"]',
  )) {
    // A box to tick is pressed by its label.
    const pressed =
      element instanceof HTMLInputElement &&
      (element.type === "checkbox" || element.type === "radio")
        ? (element.closest("label") ?? element)
        : element;
    const box = shown(pressed);
    if (box === null) {
      continue;
    }
    if (Math.min(box.width, box.height) < 24 && !inASentence(element)) {
      small.push(say(element, box));
    }
    // What a finger would meet there. Out of the window nothing can be asked: it counts,
    // since it is scrolled to as it is.
    const under = document.elementFromPoint(
      box.left + box.width / 2,
      box.top + box.height / 2,
    );
    if (opacity(element) === 0 && (under === null || element.contains(under))) {
      unseen.push(say(element, box));
    }
  }

  // Whatever scrolls sideways by itself, a place's own box as much as the conversation's:
  // one whose content is too wide scrolls under the finger while the page itself says
  // that nothing does. But for what is meant to, in an answer: a table, a block of code
  // and a formula that stands alone.
  const scrolling = Array.from(document.querySelectorAll("body *")).flatMap(
    (element) => {
      const { overflowX } = getComputedStyle(element);
      const box = shown(element);
      return box !== null &&
        (overflowX === "auto" || overflowX === "scroll") &&
        element.scrollWidth > element.clientWidth &&
        element.closest(
          '[data-streamdown="table-wrapper"], [data-streamdown="code-block"], .katex-display',
        ) === null
        ? [say(element, box)]
        : [];
    },
  );

  const letters = Array.from(
    document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
      'input:not([type="checkbox"], [type="radio"], [type="file"]), textarea',
    ),
  ).flatMap((element) => {
    const box = element.readOnly ? null : shown(element);
    const { fontSize } = getComputedStyle(element);
    return box === null || Number.parseFloat(fontSize) >= 16
      ? []
      : [`${say(element, box)}, letters of ${fontSize}`];
  });

  const page = document.documentElement;
  return {
    sideways: page.scrollWidth - page.clientWidth,
    down: Math.max(0, page.scrollHeight - window.innerHeight),
    scrolling,
    unseen,
    small,
    letters,
  };
}

/** Survey the place that is on the page now. Looked at again until it is as it should be:
 * what has just come may still be moving. */
function walkOf(page: Page): (place: string) => Promise<void> {
  return (place) =>
    expect.poll(() => page.evaluate(survey), place).toEqual(NONE);
}

test("no place of the page scrolls sideways or down, has a button that a finger presses unseen or can hardly hit, or a box that would have a phone zoom", async ({
  chat,
  page,
}) => {
  const holds = walkOf(page);
  const picker = pickerOf(page);

  await chat.open();
  await expect(picker.button).toBeVisible();
  await expect(chat.logInLink).toBeVisible();
  // What the page goes by here, or this test looks at a desktop's.
  expect(
    await page.evaluate(() =>
      ["(hover: none)", "(pointer: coarse)"].map(
        (query) => matchMedia(query).matches,
      ),
    ),
  ).toEqual([true, true]);
  await holds("a new chat");

  await picker.button.tap();
  await expect(picker.menu).toBeVisible();
  await holds("the menu of models");
  await picker.button.tap();
  await expect(picker.menu).toBeHidden();

  await converse(chat, WIDE_THINGS, "the last line");
  await page.getByRole("button", { name: "Try again" }).tap();
  await expect(
    page.getByRole("group", { name: "Versions of this answer" }),
  ).toBeVisible();
  await chat.answered();
  await holds("an answer with wide things in it, the second of two versions");

  await page.getByRole("button", { name: "Edit this question" }).tap();
  await expect(page.getByText(/^Editing your question/)).toBeVisible();
  await holds("a question being edited");
  await page.getByRole("button", { name: "Cancel the edit" }).tap();

  await chat.newChat.tap();
  await expect(chat.questions).toHaveCount(0);
  await converse(chat, "Which tyre fits?", "Which tyre fits?");
  await chat.listButton.tap();
  await expect(chat.listed).toHaveCount(2);
  await expect(chat.meter("Session")).toBeVisible();
  await holds("the list over the chat");

  await chat.list
    .getByRole("button", { name: /^Rename/ })
    .last()
    .tap();
  await expect(page.getByRole("textbox", { name: "Title" })).toBeFocused();
  await holds("a conversation being renamed");

  await page.getByRole("link", { name: "Instructions", exact: true }).tap();
  await expect(
    chat.main.getByLabel("Instructions", { exact: true }),
  ).toBeVisible();
  await holds("the instructions");

  await chat.open("/login");
  await expect(chat.email).toBeVisible();
  await holds("the form that logs in");

  await chat.open("/signup");
  await expect(chat.email).toBeVisible();
  await holds("the form that signs up");

  const email = await signUp(chat);
  await expect(picker.button).toBeVisible();
  await holds("an account's new chat");

  await chat.accountLink(email).tap();
  const keys = page.getByRole("region", { name: "API keys" });
  await keys.getByLabel("Name", { exact: true }).fill("Deploy script");
  await keys.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await holds("an account's place");
  await keys.getByRole("button", { name: "Make a key" }).tap();
  await expect(keys.getByRole("textbox", { name: /Your new key/ })).toHaveValue(
    /^act_/,
  );
  await holds("a new key");

  await chat.open("/inbox");
  await expect(
    chat.main.getByText("No chat is waiting for a person."),
  ).toBeVisible();
  await holds("the inbox");

  await chat.open(`/inbox/${randomUUID()}`);
  await expect(
    chat.main.getByText(/^This chat isn’t in the inbox any more/),
  ).toBeVisible();
  await expect(
    chat.main.getByRole("link", { name: "Back to the inbox" }),
  ).toBeVisible();
  await holds("a chat of the inbox that isn't there");
});

test("nor do an answer whose model called a tool, and one whose model was shown passages, each opened", async ({
  chat,
  page,
}) => {
  const holds = walkOf(page);
  await chat.open();
  const tools = page.getByRole("checkbox", { name: "Use tools" });
  await tools.tap();
  await expect(tools).toBeChecked();
  await converse(
    chat,
    '[[call: current_time {"timezone": "Asia/Tokyo"}]] What time is it in Tokyo?',
    "in Asia/Tokyo",
  );
  await page.getByText("1 look at the time", { exact: true }).tap();
  await expect(
    page.getByRole("list", { name: "What the tools did" }),
  ).toBeVisible();
  await holds("what an answer's tools did, opened");

  await chat.newChat.tap();
  await expect(chat.questions).toHaveCount(0);
  await attach(chat, "Velora Tern care.md", CARE);
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "Ready",
    READ_WITHIN,
  );
  // No passage's number in the question, which the answer would have as a button: that
  // one stands within a line of words, and the survey lets only a link be as high as its.
  const question = "How often must I oil my chain?";
  await converse(chat, question, question);
  await page.getByText("2 passages shown to the model", { exact: true }).tap();
  const passage = page
    .getByRole("list", { name: "Passages shown to the model" })
    .getByRole("listitem")
    .first();
  await passage.locator("summary").tap();
  await expect(passage).toContainText(
    "Oil the chain of the Tern every month with a dry lubricant.",
  );
  await holds("the passages under an answer, one of them opened");
});

test("every row of the list shows its two buttons and keeps their room, and a finger at a row's right end presses one that is seen", async ({
  chat,
  page,
}) => {
  const other = "Which tyre fits the Tern 3 in every weather?";
  const current = "Which saddle fits a bike ridden in the rain?";
  await chat.open();
  await converse(chat, other, other);
  await chat.newChat.tap();
  await expect(chat.questions).toHaveCount(0);
  await converse(chat, current, current);
  await chat.listButton.tap();
  const rows = chat.list.getByRole("listitem");
  await expect(rows).toHaveCount(2);

  // The conversation on the page and the other one: the opacity of the buttons, and how
  // far the title, which ends in "…", stays clear of the first of them.
  const read = await rows.evaluateAll((all) =>
    all.map((row) => {
      const link = row.querySelector("a");
      const button = row.querySelector("button");
      if (link === null || button?.parentElement == null) {
        throw new Error("A row of the list has no link or no button.");
      }
      return {
        current: link.getAttribute("aria-current"),
        opacity: getComputedStyle(button.parentElement).opacity,
        cut: link.scrollWidth > link.clientWidth,
        clear:
          button.getBoundingClientRect().left -
            (link.getBoundingClientRect().right -
              Number.parseFloat(getComputedStyle(link).paddingRight)) >=
          0,
      };
    }),
  );
  const shows = { opacity: "1", cut: true, clear: true };
  expect(read).toEqual([
    { current: "page", ...shows },
    { current: null, ...shows },
  ]);

  // In a window this low the list has room for one row over what stands under it, and
  // scrolls by itself: the other row is scrolled to, as a finger would.
  await rows.last().scrollIntoViewIfNeeded();
  const row = await boxOf(rows.last());
  await page.touchscreen.tap(row.x + row.width - 20, row.y + row.height / 2);

  await expect(
    chat.list.getByRole("group", { name: `Delete “${other}”?` }),
  ).toBeVisible();
});

async function boxOf(part: Locator) {
  const box = await part.boundingBox();
  if (box === null) {
    throw new Error("Something this test looks at isn't drawn.");
  }
  return box;
}

test("a model's words fold inside a word, in an answer and in a thought, while a formula, a table and a block of code scroll sideways by themselves", async ({
  chat,
  page,
}) => {
  const conversation = () =>
    chat.scroller.evaluate(
      (element) => element.scrollWidth - element.clientWidth,
    );
  await chat.open();
  // Alone first: a thought's directive would have the fake write the answer in one line.
  await converse(
    chat,
    `[[think: A thought with ${WORD} in it.]] Hello`,
    "Hello",
  );
  await chat.answers.getByText("Thought before answering").tap();
  await expect(chat.answers.getByText("A thought with")).toBeVisible();
  expect(await conversation()).toBe(0);

  await converse(chat, WIDE_THINGS, "the last line");
  expect(await conversation()).toBe(0);

  // Each of the three that scroll: how wide what is in it is, and how wide it is itself.
  const answer = chat.answers.last();
  const scrollers = {
    formula: answer.locator(".katex-display > .katex"),
    table: answer.locator('[data-streamdown="table"]').locator("xpath=.."),
    code: answer.locator('[data-streamdown="code-block-body"]'),
  };
  // The library draws the body of a page's first block of code twice: plain at once, and
  // anew, in the first one's place, once its own part that takes the colours is loaded,
  // which React holds back until the first is 300 ms old. A read finds its element and
  // then asks it, and one that found the first body as it was taken off the page was told
  // 0 and 0, on CI. The colours come to the second body alone: so they are waited for.
  await expect(
    scrollers.code.locator('pre span[style*="--shiki-dark"]'),
  ).not.toHaveCount(0);
  const widths = async () => {
    const read: Record<string, number[]> = {};
    for (const [name, scroller] of Object.entries(scrollers)) {
      read[name] = await scroller.evaluate((element) => [
        element.scrollWidth,
        element.clientWidth,
      ]);
    }
    return read;
  };
  const folding = await widths();
  for (const [name, [content = 0, own = 0]] of Object.entries(folding)) {
    expect(content, `the ${name} scrolls by itself`).toBeGreaterThan(own);
  }

  // And none is narrower for it: a table's cells are as wide as where no word folds.
  await page.addStyleTag({
    content: "article * { overflow-wrap: normal !important }",
  });
  expect(await conversation()).toBeGreaterThan(0);
  expect(await widths()).toEqual(folding);
});

/** Formulas that fit a window 320 px wide, and whose signs reach past their lines above or
 * below: a fraction within a fraction, limits, a matrix and cases. */
const TALL = [
  String.raw`\frac{\frac{a}{b} + \frac{c}{d}}{\frac{e}{f} + \frac{g}{\frac{h}{i}}}`,
  String.raw`\sum_{i=1}^{n} \int_{0}^{\infty} \frac{x_i^2}{\sqrt{1 + x_i^4}} \, dx`,
  String.raw`\begin{pmatrix} a & b & c \\ d & e & f \\ g & h & i \end{pmatrix}`,
  String.raw`f(x) = \begin{cases} x^2 & x > 0 \\ -x & x \le 0 \\ 0 & \text{otherwise} \end{cases}`,
];

test("an answer whose formulas fit is as high as if they didn't scroll, and nothing of them is cut off", async ({
  chat,
  page,
}) => {
  await chat.open();
  await converse(
    chat,
    ["this:", ...TALL.map((formula) => `$$${formula}$$`), "ends here"].join(
      "\n\n",
    ),
    "ends here",
  );
  const formulas = chat.answers.locator(".katex-display > .katex");
  await expect(formulas).toHaveCount(TALL.length);
  const height = async () => (await boxOf(chat.answers)).height;

  // What its box doesn't show of it, sideways and down.
  const hidden = await formulas.evaluateAll((all) =>
    all.map((each) => [
      each.scrollWidth - each.clientWidth,
      each.scrollHeight - each.clientHeight,
    ]),
  );
  expect(hidden).toEqual(TALL.map(() => [0, 0]));
  const scrolling = await height();

  // A box says what it hides of its lower edge and its right one alone, and one that
  // scrolls cuts off over it too. So the answer's picture, as it is and with the boxes
  // made to cut nothing: the same, dot for dot.
  const cutting = await chat.answers.screenshot();
  await page.addStyleTag({
    content: ".katex-display > .katex { overflow: visible !important }",
  });
  expect((await chat.answers.screenshot()).equals(cutting)).toBe(true);

  await page.addStyleTag({
    content:
      ".katex-display > .katex { padding: 0 !important; margin: 0 !important }",
  });
  expect(await height()).toBeCloseTo(scrolling, 1);
});

/** How the header stands: how far the page scrolls sideways, whether the group at the
 * right is in one row with the list's button, and how far it ends from the header's right
 * edge, inside its padding. */
async function headerOf(chat: Chat) {
  const list = await boxOf(chat.listButton);
  const last = await boxOf(chat.newChat);
  const { right, sideways } = await chat.header.evaluate((header) => ({
    right:
      header.getBoundingClientRect().right -
      Number.parseFloat(getComputedStyle(header).paddingRight),
    sideways:
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  }));
  return {
    sideways,
    // The two aren't as high as each other: a row has its middles in line.
    oneRow: Math.abs(list.y + list.height / 2 - (last.y + last.height / 2)) < 1,
    fromTheRight: Math.round(right - (last.x + last.width)),
  };
}

/** The page with the reader's letters this large: the size that everything on it goes by. */
async function lettersOf(page: Page, size: string): Promise<void> {
  await page.evaluate((to) => {
    document.documentElement.style.fontSize = to;
  }, size);
}

test("the header folds where large letters leave it no room, a guest's and an account's, and the page never scrolls sideways for it", async ({
  chat,
  page,
}) => {
  const stands = async (whose: string) => {
    const header = () => headerOf(chat);
    const fine = { sideways: 0, fromTheRight: 0 };
    // At ordinary letters it is one row here in this machine's letters, with 17 px to
    // spare, and 3 in wide ones: how many rows it is at 320 px is the letters' to say, so
    // the row is held in a wider window, below.
    expect(await header(), whose).toMatchObject(fine);
    for (const size of ["24px", "32px"]) {
      await lettersOf(page, size);
      expect(await header(), `${whose}, letters of ${size}`).toEqual({
        ...fine,
        oneRow: false,
      });
    }
    await lettersOf(page, "");
  };

  await chat.open();
  await expect(chat.logInLink).toBeVisible();
  await stands("a guest's");

  const email = await signUp(chat);
  await stands("an account's");
  await chat.accountLink(email).tap();
  await expect(page.getByRole("region", { name: "API keys" })).toBeVisible();
  await stands("an account's, in its place");
});

/** How the box's row stands, with the picker and the switch for reasoning in it: which of
 * its four parts lie on each other, and which reach out of the form's box, by their
 * rectangles; how far the page scrolls sideways; on how many lines the parts stand, by
 * their middles; and how high the row is. */
async function boxsRowOf(chat: Chat) {
  const { page } = chat;
  const reasoning = page.getByRole("checkbox", {
    name: "Think before answering",
    exact: true,
  });
  const parts = {
    picker: pickerOf(page).button,
    switch: page.locator("label").filter({ has: reasoning }),
    attach: page.getByRole("button", { name: "Attach files" }),
    send: chat.send,
  };
  const form = chat.box.locator("xpath=ancestor::form[1]");
  const around = await boxOf(form);
  const boxes = await Promise.all(
    Object.entries(parts).map(async ([name, part]) => ({
      name,
      ...(await boxOf(part)),
    })),
  );
  // Half a pixel is a rounding's.
  const over = (from: number, to: number, start: number, end: number) =>
    Math.min(to, end) - Math.max(from, start) > 0.5;
  const onEachOther = boxes.flatMap((one, at) =>
    boxes
      .slice(at + 1)
      .filter(
        (two) =>
          over(one.x, one.x + one.width, two.x, two.x + two.width) &&
          over(one.y, one.y + one.height, two.y, two.y + two.height),
      )
      .map((two) => `${one.name} and ${two.name}`),
  );
  const outside = boxes
    .filter(
      ({ x, y, width, height }) =>
        x < around.x ||
        y < around.y ||
        x + width > around.x + around.width ||
        y + height > around.y + around.height,
    )
    .map(({ name }) => name);
  const middles = boxes
    .map(({ y, height }) => y + height / 2)
    .sort((one, two) => one - two);
  const sideways = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  const wrong = { onEachOther, outside, sideways };
  return {
    wrong,
    lines: middles.filter(
      (middle, at) => at === 0 || middle - (middles[at - 1] ?? 0) > 4,
    ).length,
    height: await form.evaluate(
      (element) => element.lastElementChild?.getBoundingClientRect().height,
    ),
  };
}

/** The sizes of the root's letters at which the box's row is looked at, 16 px the
 * ordinary one. */
const LETTERS = [16, 18, 20, 22, 24, 28, 32];

/** Hold the box's row at each size of the letters, with a short title and with a long one:
 * nothing of it lies on anything else or reaches out of the form, and the page doesn't
 * scroll sideways. At ordinary letters it is the one line, 34 px high, that it was before
 * it could fold, and with the largest it has folded, onto as many lines as `atTheLargest`
 * says: two where "Attach files" and Send are under the picker and the switch, and three
 * where the switch is under the picker too, which then has a line for its title. */
async function theBoxsRowHolds(
  chat: Chat,
  width: number,
  atTheLargest: 2 | 3,
): Promise<void> {
  const { page } = chat;
  const picker = pickerOf(page);
  const fine = { onEachOther: [], outside: [], sideways: 0 };
  await chat.open();
  for (const title of ["Fake model", "Hurried, in 3 seconds"]) {
    await picker.button.tap();
    await picker.row(title).tap();
    await expect(picker.button).toHaveAccessibleName(`Model: ${title}`);
    const lines: number[] = [];
    for (const size of LETTERS) {
      await lettersOf(page, `${String(size)}px`);
      const row = await boxsRowOf(chat);
      expect(
        row.wrong,
        `${title}, letters of ${String(size)} px, ${String(width)} px wide`,
      ).toEqual(fine);
      lines.push(row.lines);
      if (size === 16) {
        expect(row.height).toBe(34);
      }
    }
    expect(lines[0], `${title}, at ordinary letters`).toBe(1);
    expect(lines.at(-1), `${title}, at the largest`).toBe(atTheLargest);
    await lettersOf(page, "");
  }
}

test("the box's row folds where large letters leave it no room, and nothing in it lies under anything else", async ({
  chat,
}) => {
  await theBoxsRowHolds(chat, 320, 3);
});

test("a model that can't reason has the picker's place to itself: its title is whole where the line has room for it", async ({
  chat,
}) => {
  const { page } = chat;
  const picker = pickerOf(page);
  await chat.open();
  await picker.button.tap();
  await picker.row("Local").tap();
  await expect(picker.button).toHaveAccessibleName("Model: Local");
  await expect(
    page.getByRole("checkbox", { name: "Think before answering" }),
  ).toHaveCount(0);

  // With the largest letters the row has folded, and the picker has a line to share with
  // nothing: room kept there for a switch that isn't on the page would cut its title.
  await lettersOf(page, "32px");
  const title = picker.button.locator("span").first();
  await expect(title).toHaveText("Local");
  await expect
    .poll(() =>
      title.evaluate((words) => words.scrollWidth - words.clientWidth),
    )
    .toBe(0);
  await lettersOf(page, "");
});

test("Enter starts a new line, and Send sends both", async ({ chat, page }) => {
  await chat.open();
  await chat.box.tap();
  await page.keyboard.type("Why is");

  await page.keyboard.press("Enter");
  await page.keyboard.type("the sky blue?");

  await expect(chat.box).toHaveValue("Why is\nthe sky blue?");
  await expect(chat.questions).toHaveCount(0);

  await chat.send.tap();

  await expect(chat.answers).toHaveText("Echo: Why is the sky blue?");
  // The line's end is in it: `toHaveText` reads any white space as one space.
  expect(await chat.questions.textContent()).toBe("Why is\nthe sky blue?");
  await expect(chat.box).toHaveValue("");
});

test.describe("in a window with room beside the list", () => {
  test.use({ viewport: { width: 390, height: 664 } });

  test("the header is one row at ordinary letters, a guest's and an account's", async ({
    chat,
  }) => {
    const row = { sideways: 0, fromTheRight: 0, oneRow: true };
    await chat.open();
    await expect(chat.logInLink).toBeVisible();
    expect(await headerOf(chat)).toEqual(row);

    await signUp(chat);
    expect(await headerOf(chat)).toEqual(row);
  });

  test("the box's row folds here with larger letters still, and nothing in it lies under anything else", async ({
    chat,
  }) => {
    await theBoxsRowHolds(chat, 390, 2);
  });

  test("a table's open menu is under the shade that the list lays over the chat", async ({
    chat,
    page,
  }) => {
    await chat.open();
    await converse(
      chat,
      "this:\n\n| Model | Tyre |\n|---|---|\n| Tern 3 | 28 x 1.75 |\n\nends here",
      "ends here",
    );
    await page.getByRole("button", { name: "Download table" }).tap();
    // The menu's first row, whose words are its name.
    const row = page.getByTitle("Download table as CSV");
    await expect(row).toBeVisible();
    /** What a press on the menu's right end meets. */
    const met = async () => {
      const box = await boxOf(row);
      return page.evaluate(
        ([x, y]) => {
          const at = document.elementFromPoint(x, y)?.closest("button");
          return at?.getAttribute("aria-label") ?? at?.title;
        },
        [box.x + box.width - 8, box.y + box.height / 2] as const,
      );
    };
    expect(await met()).toBe("Download table as CSV");

    // By a key: the press of a finger outside the menu closes it.
    await chat.listButton.press("Enter");

    await expect(chat.list).toBeVisible();
    // The menu is open still, and reaches past the list.
    await expect(row).toBeVisible();
    const menu = await boxOf(row);
    const list = await boxOf(page.getByRole("complementary"));
    expect(menu.x + menu.width - 8).toBeGreaterThan(list.x + list.width);
    expect(await met()).toBe("Close the conversations");
  });
});

test.describe("on its side", () => {
  test.use({ viewport: { width: 844, height: 390 } });

  test("a long question being edited leaves the conversation some room, and the page itself doesn't scroll", async ({
    chat,
    page,
  }) => {
    const lines = Array.from(
      { length: 14 },
      (_, at) => `Line ${String(at + 1)} of a question.`,
    ).join("\n");
    await chat.open();
    await converse(chat, lines, "Line 14 of a question.");

    await page.getByRole("button", { name: "Edit this question" }).tap();

    await expect(chat.box).toHaveValue(lines);
    // The control: the box holds more than it shows.
    expect(
      await chat.box.evaluate((box) => box.scrollHeight - box.clientHeight),
    ).toBeGreaterThan(0);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollHeight - window.innerHeight,
      ),
    ).toBeLessThanOrEqual(0);
    expect((await boxOf(chat.scroller)).height).toBeGreaterThan(0);
  });
});

test.describe("under a mouse", () => {
  test.use({
    viewport: { width: 1280, height: 720 },
    hasTouch: false,
    isMobile: false,
  });

  test("the list's two boxes keep the letters they had, of 14 px", async ({
    chat,
    page,
  }) => {
    await chat.open();
    // The control: this browser's pointer is a fine one, which hovers.
    expect(
      await page.evaluate(() =>
        ["(hover: hover)", "(pointer: fine)"].map(
          (query) => matchMedia(query).matches,
        ),
      ),
    ).toEqual([true, true]);
    await chat.converse("Which tyre fits?");
    const letters = (box: Locator) =>
      box.evaluate((element) => getComputedStyle(element).fontSize);

    expect(
      await letters(
        page.getByRole("searchbox", { name: "Search the conversations" }),
      ),
    ).toBe("14px");
    await chat.listed.first().hover();
    await chat.list.getByRole("button", { name: /^Rename/ }).click();
    const title = page.getByRole("textbox", { name: "Title" });
    await expect(title).toBeFocused();
    expect(await letters(title)).toBe("14px");
  });
});
