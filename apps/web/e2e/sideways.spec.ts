// What is wider than its line in an answer scrolls sideways by itself, and is a stop of the
// Tab key, where the arrow keys scroll it (ADR 0103, revision "what scrolls sideways by
// itself in an answer takes the keyboard"): a formula that stands alone, a table, a block of
// code, and a diagram shown as it was written. What only a real browser shows, with real
// keys: that Tab comes to each, how each shows that the keyboard is on it, that the keys
// scroll it, and that a press of the pointer on one takes no key from the conversation.
//
// In Chromium alone, as every test here, which makes most such boxes a stop by itself, but
// for one that holds something the keyboard can be on already, as the table here. What each
// is called, and that Safari's engine, which makes none of them a stop, has the same
// attributes to go by, is the component tests' (components/chat/markdown.test.tsx).
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

test.use({ viewport: { width: 390, height: 780 } });

/** The four, each wider than this window, with a link in the table, and lines enough after
 * them that the conversation scrolls. The fake model echoes it. */
const WIDE_THINGS = [
  "this:",
  "",
  String.raw`$$p = \frac{m_{rider} + m_{bicycle} + m_{luggage}}{w_{tyre} \cdot d_{rim}} + \frac{a_1 + a_2 + a_3 + a_4 + a_5 + a_6 + a_7 + a_8}{b}$$`,
  "",
  "| Model | Tyre | Pressure in bar | What it is for |",
  "|---|---|---|---|",
  "| Tern 3 | 28 x 1.75 | 4.5 to 6.0 | [Commuting on paved roads](https://velora.example/tern) |",
  "",
  "```python",
  "def pressure(rider_kilograms: float, tyre_width_millimetres: float) -> float:",
  "    return 0.5",
  "```",
  "",
  "```mermaid",
  "flowchart TD",
  "  A[Pump (to the pressure that is written on the side of the tyre)] --> B[Ride]",
  "```",
  "",
  ...Array.from({ length: 30 }, (_, at) => `Line ${String(at + 1)} of 30.\n`),
  "the last line",
].join("\n");

/** Ask for the answer with the four in it, and wait until each is there as it stays: the
 * code in its colours, whose body the library draws a second time for them, and the diagram
 * as it was written, which takes a large library to find out. */
async function converse(chat: Chat): Promise<void> {
  await chat.open();
  await chat.ask(WIDE_THINGS);
  await expect(chat.answers).toContainText("the last line");
  await chat.answered();
  await chat.answers
    .locator('[data-streamdown="mermaid-block"]')
    .scrollIntoViewIfNeeded();
  await expect(
    chat.answers.getByText("This diagram can't be drawn as it was written."),
  ).toBeVisible({ timeout: 20_000 });
  await expect(
    chat.answers.locator('pre span[style*="--shiki-dark"]'),
  ).not.toHaveCount(0, { timeout: 20_000 });
}

/** Press Tab until the keyboard is on `target`, or 20 times: each of the things between two
 * of the four has a few buttons. */
async function tabTo(page: Page, target: Locator): Promise<void> {
  const there = () =>
    target.evaluate((element) => element === document.activeElement);
  for (let press = 0; press < 20 && !(await there()); press++) {
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

function scrolled(box: Locator): Promise<number> {
  return box.evaluate((element) => element.scrollLeft);
}

test("Tab comes to a formula, a table, a block of code and a diagram as written that are wider than the window, each shows it, and the arrow keys scroll each", async ({
  chat,
  page,
}) => {
  await converse(chat);
  const table = chat.answers.getByRole("table");
  // Each as a person meets it, by its role and its name, with the box that scrolls: the
  // thing itself, and for the table the one around it.
  const four = [
    chat.answers.getByRole("group", { name: "Formula", exact: true }),
    table,
    chat.answers.getByRole("group", { name: "Code", exact: true }),
    chat.answers.getByRole("group", {
      name: "The diagram as written",
      exact: true,
    }),
  ];
  await page.getByRole("button", { name: "Edit this question" }).focus();

  for (const stop of four) {
    await tabTo(page, stop);

    const box = stop === table ? table.locator("xpath=..") : stop;
    await expect(box).toHaveCSS("outline-style", "solid");
    await expect(box).toHaveCSS("outline-width", "2px");
    await expect(box).toHaveCSS("outline-offset", "-2px");
    if (stop === table) {
      await expect(table).toHaveCSS("outline-style", "none");
    }

    expect(await scrolled(box)).toBe(0);
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => scrolled(box)).toBeGreaterThan(0);
    await expect(stop).toBeFocused();
  }
});

test("a press of the pointer on a block of code puts the keyboard on it without showing it, and PageDown scrolls the conversation", async ({
  chat,
  page,
}) => {
  await converse(chat);
  const code = chat.answers.locator('[data-streamdown="code-block-body"]');

  await code.click();

  await expect(code).toBeFocused();
  await expect(code).toHaveCSS("outline-style", "none");
  // The conversation goes on under the code, by more than a page.
  const before = await chat.scroller.evaluate((element) => element.scrollTop);
  expect(await chat.below()).toBeGreaterThan(780);

  await page.keyboard.press("PageDown");

  await expect
    .poll(() => chat.scroller.evaluate((element) => element.scrollTop))
    .toBeGreaterThan(before + 200);
});
