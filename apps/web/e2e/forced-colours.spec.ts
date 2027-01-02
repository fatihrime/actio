// Where a system's own few colours take the place of the page's (`forced-colors`, as
// Windows' contrast themes do), every ground on the page is the system's one ground.
// What the page sets apart by its ground alone gets a line around it there, which the
// system colours, and a meter's bar the colour of the words (ADR 0015, revision "with
// forced colours, what stood apart by its ground has a line"). A line takes room, so every
// row of the list has one, seen around the current one's alone, and what the pointer is
// over has an outline (the same record, revision "with forced colours, no row moves, what
// the pointer is over has an outline, and code within a line has a line"). What only a real
// browser shows: what the styles make of it. The browser is told that colours are forced
// (Playwright's `forcedColors`), and the styles are read as it computed them.
//
// The theme's own choice, underlined there, is in scheme.spec.ts.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { pickerOf } from "./models";

test.use({ forcedColors: "active" });

/** The width of the line around something: "0px" where it has none. */
function line(part: Locator): Promise<string> {
  return part.evaluate((element) => getComputedStyle(element).borderTopWidth);
}

/** What the line around a row or a link is: its width, and whose colour it is in. In the
 * colour of its own words it is seen; in that of the page's ground it only takes the
 * room. Both colours are read from the page, so that one that is neither is said as it
 * is. */
function edge(part: Locator): Promise<string> {
  return part.evaluate((element) => {
    const { borderTopWidth, borderTopColor, color } = getComputedStyle(element);
    const { backgroundColor } = getComputedStyle(document.documentElement);
    const whose =
      borderTopColor === color
        ? "its words'"
        : borderTopColor === backgroundColor
          ? "the ground's"
          : borderTopColor;
    return `${borderTopWidth}, ${whose}`;
  });
}

const SEEN = "1px, its words'";
const UNSEEN = "1px, the ground's";

/** The outline around something, with how far from its edge it is drawn, and "none"
 * where it has none. */
function outline(part: Locator): Promise<string> {
  return part.evaluate((element) => {
    const { outlineWidth, outlineStyle, outlineColor, outlineOffset } =
      getComputedStyle(element);
    return outlineStyle === "none"
      ? "none"
      : `${outlineWidth} ${outlineStyle} ${outlineColor} at ${outlineOffset}`;
  });
}

/** The outline around something once it no longer changes: a button of the markdown
 * library's changes over a moment, its outline too, and a read in that moment is of
 * neither end. Read again until two reads in a row say the same. */
async function settled(part: Locator): Promise<string> {
  let last = "";
  await expect
    .poll(
      async () => {
        const now = await outline(part);
        const same = now === last;
        last = now;
        return same;
      },
      { intervals: [200] },
    )
    .toBe(true);
  return last;
}

/** Put the pointer over something, which the browser then says it is over. What is turned
 * off is under the pointer as well. */
async function over(part: Locator): Promise<void> {
  await part.hover();
  expect(await part.evaluate((element) => element.matches(":hover"))).toBe(
    true,
  );
}

/** The colour the browser makes of the system's `Highlight` on this page. */
function highlight(page: Page): Promise<string> {
  return page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.outlineColor = "Highlight";
    document.body.append(probe);
    const { outlineColor } = getComputedStyle(probe);
    probe.remove();
    return outlineColor;
  });
}

function ground(part: Locator): Promise<string> {
  return part.evaluate((element) => getComputedStyle(element).backgroundColor);
}

/** The colour of the page's words: the product's name at the top. */
function words(chat: Chat): Promise<string> {
  return chat.title.evaluate((title) => getComputedStyle(title).color);
}

/** A meter's bar, and what it is filled with. */
function barOf(meter: Locator): { bar: Locator; filled: Locator } {
  return { bar: meter, filled: meter.locator("> div") };
}

test("what stood apart by its ground has a line around it, and a meter's bar the colour of the words", async ({
  chat,
  page,
}) => {
  // Two conversations, the second one on the page: its row is the current one.
  await chat.open();
  await chat.ask("Which saddle fits a road bike?");
  await expect(chat.answers).toHaveText("Echo: Which saddle fits a road bike?");
  await chat.answered();
  await chat.converse("And which tyres?");
  await expect(chat.listed).toHaveCount(2);

  const question = chat.questions.locator("> div");
  const current = chat.list.locator('a[aria-current="page"]');
  const other = chat.list.locator("a:not([aria-current])");
  const usage = barOf(chat.meter("Session"));
  const context = barOf(page.getByRole("meter", { name: "Context" }));
  await expect(current).toHaveCount(1);
  await expect(other).toHaveCount(1);
  await expect(context.bar).toBeVisible();

  const lines = async () => ({
    question: await line(question),
    "the current conversation": await line(current),
    "another conversation": await line(other),
    "the usage meter's bar": await line(usage.bar),
    "the context meter's bar": await line(context.bar),
  });
  expect(await lines()).toEqual({
    question: "1px",
    "the current conversation": "1px",
    // Nobody sees this one: the next test says why it is there.
    "another conversation": "1px",
    "the usage meter's bar": "1px",
    "the context meter's bar": "1px",
  });
  // What is a ground and nothing else, a bar's filling and the dot between an
  // answer's figures, is in the colour of the words, on the ground of the page: with
  // a colour of the page's own, the system gives it that ground, and it isn't seen.
  // The second item's dot: the first one's is cut off, as of any item that begins a row.
  const dot = page
    .getByRole("list", { name: "What this answer took" })
    .locator("span[aria-hidden]")
    .nth(1);
  const inWords = await words(chat);
  for (const { bar, filled } of [usage, context]) {
    expect(await ground(filled)).toBe(inWords);
    expect(await ground(bar)).not.toBe(inWords);
  }
  expect(await ground(dot)).toBe(inWords);

  // The two buttons that are a filled ground and nothing else: without a line they
  // are words, there.
  const askToDelete = async () => {
    await current.hover();
    await page
      .getByRole("button", { name: "Delete “And which tyres?”" })
      .click();
    return page
      .getByRole("group", { name: "Delete “And which tyres?”?" })
      .getByRole("button", { name: "Delete", exact: true });
  };
  expect(await line(await askToDelete())).toBe("1px");
  await page.keyboard.press("Escape");
  await chat.logInLink.click();
  const logIn = chat.main.getByRole("button", { name: "Log in" });
  expect(await line(logIn)).toBe("1px");

  // With the page's own colours, none of these lines is drawn: the grounds say it.
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(() => line(logIn)).toBe("0px");
  await page.goBack();
  await expect(context.bar).toBeVisible();
  expect(await lines()).toEqual({
    question: "0px",
    "the current conversation": "0px",
    "another conversation": "0px",
    "the usage meter's bar": "0px",
    "the context meter's bar": "0px",
  });
  const inOwnWords = await words(chat);
  for (const { filled } of [usage, context]) {
    expect(await ground(filled)).not.toBe(inOwnWords);
  }
  expect(await ground(dot)).not.toBe(inOwnWords);
  expect(await line(await askToDelete())).toBe("0px");
});

test("every row of the list has a line, seen around the current conversation's alone, and no row moves when another conversation becomes the current one", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.converse("Which saddle fits a road bike?");
  await chat.converse("And which tyres?");
  await chat.converse("And which pedals?");
  await expect(chat.listed).toHaveCount(3);
  const newest = chat.listed.nth(0);
  const middle = chat.listed.nth(1);
  const oldest = chat.listed.nth(2);
  await expect(newest).toHaveAttribute("aria-current", "page");
  const tops = () =>
    chat.listed.evaluateAll((rows) =>
      rows.map((row) => row.getBoundingClientRect().top),
    );

  expect([await edge(newest), await edge(middle), await edge(oldest)]).toEqual([
    SEEN,
    UNSEEN,
    UNSEEN,
  ]);
  const stood = await tops();

  await oldest.click();

  await expect(oldest).toHaveAttribute("aria-current", "page");
  expect([await edge(newest), await edge(middle), await edge(oldest)]).toEqual([
    UNSEEN,
    UNSEEN,
    SEEN,
  ]);
  expect(await tops()).toEqual(stood);

  // With the page's own colours the current one's ground says it, and no row has a line.
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(() => line(oldest)).toBe("0px");
  expect([await line(newest), await line(middle)]).toEqual(["0px", "0px"]);
});

test("what was searched for is underlined, and the line around a found row is seen once its conversation is the one on the page", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.converse("Which saddle fits a road bike?");
  await chat.converse("And which tyres?");

  await chat.list.getByRole("searchbox").fill("saddle");

  // In the title and in the answer. Whatever ground the system gives a mark there, the
  // underline is the page's.
  const mark = chat.list.locator("mark").first();
  const underline = () =>
    mark.evaluate((element) => getComputedStyle(element).textDecorationLine);
  await expect(chat.list.locator("mark")).toHaveText(["saddle", "saddle"]);
  expect(await underline()).toBe("underline");
  const row = chat.listed;
  expect(await edge(row)).toBe(UNSEEN);
  await row.click();
  await expect(row).toHaveAttribute("aria-current", "page");
  expect(await edge(row)).toBe(SEEN);

  // With the page's own colours, their grounds say it.
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(underline).toBe("none");
  expect(await line(row)).toBe("0px");
  expect(await ground(mark)).not.toBe(await ground(row));
});

test("the line around the link to the instructions is seen at their place, as the current conversation's row's is, and nowhere else", async ({
  chat,
  page,
}) => {
  await chat.open();
  const link = page.getByRole("link", { name: "Instructions", exact: true });
  await expect(link).toBeVisible();
  expect(await edge(link)).toBe(UNSEEN);

  await link.click();

  await expect(link).toHaveAttribute("aria-current", "page");
  expect(await edge(link)).toBe(SEEN);

  // With the page's own colours, its ground says it: the current page's, and not the one
  // a link has under the pointer, which the press left there.
  await page.mouse.move(0, 0);
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(() => line(link)).toBe("0px");
  expect(await ground(link)).not.toBe("rgba(0, 0, 0, 0)");
});

test("the dialog that shows a link's address has a line around it, around the address and around the button that opens it", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(
    ["this:", "", "Read [the bank's page](https://bank.example/rates)."].join(
      "\n",
    ),
  );
  await chat.answers.getByRole("button", { name: "the bank's page" }).click();
  const dialog = page.getByRole("dialog", { name: "Open this link?" });
  const address = dialog.getByText("https://bank.example/rates");
  const open = dialog.getByRole("button", { name: "Open link", exact: true });
  const copy = dialog.getByRole("button", { name: "Copy link", exact: true });
  await expect(open).toBeVisible();
  const lines = async () => ({
    dialog: await line(dialog),
    address: await line(address),
    open: await line(open),
    copy: await line(copy),
  });

  expect(await lines()).toEqual({
    dialog: "1px",
    address: "1px",
    open: "1px",
    copy: "1px",
  });

  // With the page's own colours the address and the button that opens it are each a ground
  // again, and have no line; the dialog and the other button have their own, as ever.
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(() => line(open)).toBe("0px");
  expect(await lines()).toEqual({
    dialog: "1px",
    address: "0px",
    open: "0px",
    copy: "1px",
  });
});

test("code within a line, and the place of a picture that isn't fetched, have a line around them", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(
    "Set `tyre_pressure` as in ![a chart](https://velora.example/chart.png).",
  );
  // The markdown library's own element, and the page's classes on one of its own.
  const code = chat.answers.getByText("tyre_pressure", { exact: true });
  const picture = chat.answers.getByText("[Image blocked: a chart]");
  await expect(code).toBeVisible();
  await expect(picture).toBeVisible();

  expect([await line(code), await line(picture)]).toEqual(["1px", "1px"]);

  // With the page's own colours their grounds say it.
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(() => line(code)).toBe("0px");
  expect(await line(picture)).toBe("0px");
});

test("what the pointer is over has an outline, a control of the markdown library's too, but not what is turned off, and the keyboard's own is drawn where both are", async ({
  chat,
  page,
}) => {
  // Two conversations, the second one, whose answer has a table, on the page.
  await chat.open();
  await chat.converse("Which saddle fits a road bike?");
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await chat.ask(
    [
      "this:",
      "",
      "| Model | Tyre |",
      "|---|---|",
      "| Tern 3 | 28 x 1.75 |",
      "",
      "ends here",
    ].join("\n"),
  );
  await expect(chat.answers).toContainText("ends here");
  await chat.answered();
  await expect(chat.listed).toHaveCount(2);

  const edit = page.getByRole("button", { name: "Edit this question" });
  const good = page.getByRole("button", { name: "Good answer" });
  const row = chat.list.locator("a:not([aria-current])");
  // The library's button changes over a moment, its outline too: each is looked at
  // until it is as it should be.
  const library = chat.answers.getByRole("button", { name: "Copy table" });
  const picked = `1px solid ${await highlight(page)} at -1px`;
  const pointed: [string, Locator][] = [
    ["a button that is words", edit],
    ["a button that is a picture", good],
    ["another conversation's row", row],
    ["a button of the library's", library],
  ];
  for (const [what, part] of pointed) {
    await over(part);
    await expect.poll(() => outline(part), what).toBe(picked);
    await page.mouse.move(0, 0);
    await expect.poll(() => outline(part), `${what}, left`).toBe("none");
  }

  // Not what is turned off. The box is empty: there is nothing to send.
  await expect(chat.send).toBeDisabled();
  await over(chat.send);
  expect(await outline(chat.send)).toBe("none");
  // Nor what says so by the attribute, as the buttons of the question before a delete do
  // for the moment in which the server is asked: written on a button of the page's here,
  // by hand.
  await good.evaluate((button) => {
    button.setAttribute("aria-disabled", "true");
  });
  await over(good);
  expect(await settled(good)).toBe("none");
  await page.mouse.move(0, 0);
  await good.evaluate((button) => {
    button.removeAttribute("aria-disabled");
  });

  // Where the keyboard is shown, its outline is what it is with the pointer away: the
  // page's own, which for a row's small button names no place of its own; and on the
  // library's button, which names none, the browser's.
  const rename = page.getByRole("button", {
    name: "Rename “Which saddle fits a road bike?”",
  });
  for (const [what, part] of [
    ["a button that is words", edit],
    ["a row's small button", rename],
    ["a button of the library's", library],
  ] as const) {
    await part.focus();
    expect(
      await part.evaluate((button) => button.matches(":focus-visible")),
      what,
    ).toBe(true);
    const shown = await settled(part);
    expect(shown, what).not.toBe("none");
    expect(shown, what).not.toBe(picked);
    await over(part);
    expect(await settled(part), `${what}, the pointer over it`).toBe(shown);
    await page.mouse.move(0, 0);
  }
  // And an outline that a class draws around what hasn't the keyboard itself is the one
  // that is drawn under the pointer too: the theme's choice shows the keyboard, which is
  // on the button in it, around its label.
  await chat.theme.getByRole("radio", { name: "System" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(chat.theme.getByRole("radio", { name: "Light" })).toBeFocused();
  const label = chat.theme.getByText("Light", { exact: true });
  const around = await settled(label);
  expect(around).toMatch(/^2px solid /);
  await over(label);
  expect(await settled(label)).toBe(around);
  await page.mouse.move(0, 0);

  // Opened by a press, the menu has the keyboard on a row of which the browser says
  // nothing until a key is used.
  const picker = pickerOf(page);
  const answers = picker.row("Fake model");
  const other = picker.row("Local");
  await picker.button.click();
  await expect(answers).toBeFocused();
  expect([await outline(answers), await outline(other)]).toEqual([
    picked,
    "none",
  ]);
  await over(other);
  expect([await outline(answers), await outline(other)]).toEqual([
    picked,
    picked,
  ]);
  await page.mouse.move(0, 0);
  await page.keyboard.press("ArrowDown");
  await expect(other).toBeFocused();
  expect(await outline(other)).toMatch(/^2px solid /);
  expect(await outline(answers)).toBe("none");
  // Closed by a press outside it, and not by a key: after that, the browser shows the
  // keyboard on the row of the next opening too, though it is opened by a press.
  await chat.title.click();
  await expect(picker.menu).toBeHidden();

  // With the page's own colours the grounds say it, and there is no outline: not under
  // the pointer, nor where a press put the keyboard.
  await page.emulateMedia({ forcedColors: "none" });
  await expect.poll(() => line(row)).toBe("0px");
  for (const [what, part] of pointed) {
    await over(part);
    expect(await outline(part), what).toBe("none");
  }
  await picker.button.click();
  await expect(answers).toBeFocused();
  expect(await outline(answers)).toBe("none");
});
