// The dialog that shows where a link in an answer leads, before anything is opened (ADR 0016,
// revision "the dialog that shows a link's address is the page's own, and a formula in a link
// is named"). What only a real browser shows, with real keys and a real pointer: that a second
// Enter opens nothing, that the keyboard stays inside and what is behind is out of reach, what
// Escape and a press beside the dialog do, where the keyboard is then, and that it fits a
// narrow window. Its words and its buttons are the component tests'
// (components/chat/link-dialog.test.tsx), the tab it opens is answers.spec.ts's, and what an
// accessibility checker reads in it accessibility.spec.ts's.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

const ADDRESS = "https://velora.example/help?from=actio#chain";

/** Ask for an answer with one link in it, and hand back the link and the dialog that a press
 * on it brings up. */
async function aLink(
  chat: Chat,
  address = ADDRESS,
): Promise<{ link: Locator; dialog: Locator }> {
  await chat.open();
  await chat.ask(`Read [the help pages](${address}) first.`);
  await expect(chat.answers).toContainText("the help pages first.");
  await chat.answered();
  return {
    link: chat.answers.getByRole("button", { name: "the help pages" }),
    dialog: chat.page.getByRole("dialog", { name: "Open this link?" }),
  };
}

/** What the page opened from here on: how often it asked for a tab of its own, and how many
 * came. */
async function openings(page: Page): Promise<() => Promise<[number, number]>> {
  let came = 0;
  page.on("popup", () => {
    came += 1;
  });
  await page.evaluate(() => {
    const open = window.open.bind(window);
    document.documentElement.dataset.openings = "0";
    window.open = (...asked) => {
      const { dataset } = document.documentElement;
      dataset.openings = String(Number(dataset.openings) + 1);
      return open(...asked);
    };
  });
  return async () => [
    await page.evaluate(() =>
      Number(document.documentElement.dataset.openings),
    ),
    came,
  ];
}

/** Where something is in the window, from its edges. */
function edges(part: Locator) {
  return part.evaluate((element) => {
    const { left, right, top, bottom } = element.getBoundingClientRect();
    return { left, right, top, bottom };
  });
}

test("Enter pressed again, or held down, on a link opens no address that nobody has seen: the keyboard is on the dialog, and Tab goes through its buttons and leaves it for nothing behind it", async ({
  chat,
  page,
}) => {
  const { link, dialog } = await aLink(chat);
  const opened = await openings(page);
  await link.focus();

  await page.keyboard.press("Enter");
  await page.keyboard.press("Enter");

  await expect(dialog).toBeFocused();
  // Shown to have it, as the page's other controls show it.
  await expect(dialog).toHaveCSS("outline-style", "solid");
  await expect(dialog).toHaveCSS("outline-width", "2px");

  // Held down: a `keyboard.down` on a key that is down already is a repeat.
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(link).toBeFocused();
  await page.keyboard.down("Enter");
  await expect(dialog).toBeFocused();
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");
  await expect(dialog).toBeFocused();
  expect(await opened()).toEqual([0, 0]);

  for (const name of ["Open link", "Copy link", "Cancel"]) {
    await page.keyboard.press("Tab");
    await expect(
      dialog.getByRole("button", { name, exact: true }),
    ).toBeFocused();
  }
  // Past the last of them the browser may have the keyboard for itself, and nothing of the
  // page's has it: twice around.
  for (let press = 0; press < 8; press++) {
    await page.keyboard.press("Tab");
    expect(
      await dialog.evaluate(
        (element) =>
          element.contains(document.activeElement) ||
          document.activeElement === document.body,
      ),
    ).toBe(true);
  }
  // Nor can a script put it on what is behind.
  expect(
    await chat.box.evaluate((box) => {
      box.focus();
      return document.activeElement === box;
    }),
  ).toBe(false);
});

test("Escape, “Cancel” and a press beside the dialog close it, open nothing and leave the keyboard on the link; a press inside it, or one that only ends beside it, doesn't close it", async ({
  chat,
  page,
}) => {
  const { link, dialog } = await aLink(chat);
  const opened = await openings(page);

  await link.click();
  await expect(dialog).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(link).toBeFocused();

  await link.click();
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(link).toBeFocused();

  await link.click();
  await expect(dialog).toBeVisible();
  const { left, top, bottom } = await edges(dialog);
  // On the words, and on the room between the edge and what stands in the dialog.
  await dialog.getByText("This is where it leads:").click();
  await page.mouse.click(left + 8, (top + bottom) / 2);
  await expect(dialog).toBeVisible();

  // The address selected by drawing the pointer over it, and out of the dialog.
  const address = await edges(dialog.getByText(ADDRESS));
  await page.mouse.move(address.right - 20, address.bottom - 20);
  await page.mouse.down();
  await page.mouse.move(left - 20, address.top + 20, { steps: 5 });
  await page.mouse.up();
  await expect(dialog).toBeVisible();
  expect(
    await page.evaluate(() => window.getSelection()?.toString().length),
  ).toBeGreaterThan(0);

  await page.mouse.click(left - 20, top - 20);
  await expect(dialog).toBeHidden();
  await expect(link).toBeFocused();
  expect(await opened()).toEqual([0, 0]);
});

test("the second press of a double click on a link, which lands on “Open link” where that is under the pointer by then, opens nothing", async ({
  chat,
  page,
}) => {
  const { link, dialog } = await aLink(chat);
  const opened = await openings(page);
  const open = dialog.getByRole("button", { name: "Open link", exact: true });
  // Where "Open link" is once the dialog is there.
  await link.focus();
  await page.keyboard.press("Enter");
  const button = await edges(open);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  const pressed = await edges(link);

  // Two presses in a row, as a double click sends them, the browser counting the second as
  // the second: on the link, and then where the button has come meanwhile. A link in the
  // middle of the window is under that button.
  await page.mouse.move(pressed.left + 4, (pressed.top + pressed.bottom) / 2);
  await page.mouse.down({ clickCount: 1 });
  await page.mouse.up({ clickCount: 1 });
  await page.mouse.move(
    (button.left + button.right) / 2,
    (button.top + button.bottom) / 2,
  );
  await page.mouse.down({ clickCount: 2 });
  await page.mouse.up({ clickCount: 2 });

  // The press came, and did nothing: the keyboard is on the button it was on.
  await expect(open).toBeFocused();
  await expect(dialog).toBeVisible();
  expect(await opened()).toEqual([0, 0]);
});

test("a link in a thought, which is folded once its answer begins, leaves the keyboard on the thought's line when its dialog is closed after that", async ({
  chat,
  page,
}) => {
  await chat.open();
  // The thought arrives a piece every fifth of a second, its link among its first words,
  // and is open until the answer's first word.
  await chat.ask(
    `[[think: See [the help pages](${ADDRESS}) and then weigh the tyre and the chain and the saddle and the brakes.]] [[pace: 0.2]] Which tyre fits?`,
  );
  const link = page
    .getByRole("log")
    .getByRole("button", { name: "the help pages", exact: true });
  const dialog = page.getByRole("dialog", { name: "Open this link?" });
  await link.click();
  await expect(dialog).toBeFocused();

  const folded = page.getByText("Thought before answering");
  await expect(folded).toBeVisible();
  await expect(link).toBeHidden();
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");

  await expect(dialog).toBeHidden();
  await expect(folded).toBeFocused();
  await chat.answered();
});

test("“Copy link” puts the address on the clipboard, and selects it where the browser refuses", async ({
  chat,
  page,
  context,
  baseURL,
}) => {
  const { link, dialog } = await aLink(chat);
  const copy = dialog.getByRole("button", { name: "Copy link", exact: true });
  const said = dialog.getByRole("status");
  await link.click();

  // Headless Chromium refuses to write to the clipboard until it is allowed to.
  await copy.click();
  await expect(said).toHaveText(
    "It couldn’t be copied for you. It is selected: copy it with your keyboard.",
  );
  expect(
    await page.evaluate(() => window.getSelection()?.toString().trim()),
  ).toBe(ADDRESS);
  await expect(copy).toBeFocused();

  await context.grantPermissions(["clipboard-read", "clipboard-write"], {
    origin: baseURL,
  });
  await copy.click();
  await expect(said).toHaveText("Copied.");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    ADDRESS,
  );
  await expect(dialog).toBeVisible();
});

test("a link in a table on the full screen has its dialog over it, and Escape closes the dialog alone", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      "| Model | Read on |",
      "|---|---|",
      `| Tern 3 | [the help pages](${ADDRESS}) |`,
    ].join("\n"),
  );
  await expect(chat.answers).toContainText("the help pages");
  await chat.answered();
  await chat.answers
    .locator('[data-streamdown="table-wrapper"]')
    .getByRole("button", { name: "View fullscreen" })
    .click();
  const wide = page.locator('[data-streamdown="table-fullscreen"]');
  const link = wide.getByRole("button", { name: "the help pages" });
  const dialog = page.getByRole("dialog", { name: "Open this link?" });

  await link.click();
  await expect(dialog).toBeFocused();
  await page.keyboard.press("Escape");

  await expect(dialog).toBeHidden();
  await expect(wide).toBeVisible();
  await expect(link).toBeFocused();
});

test.describe("in a window as narrow as a phone's, and low", () => {
  test.use({ viewport: { width: 320, height: 480 } });

  test("an address of 700 characters folds inside the dialog, which is no wider than the window, and the keyboard scrolls the dialog to its buttons, each 24 px at the least", async ({
    chat,
    page,
  }) => {
    const start = "https://velora.example/help?said=";
    const long = start + "a".repeat(700 - start.length);
    const { link, dialog } = await aLink(chat, long);

    await link.click();

    await expect(dialog).toBeFocused();
    await expect(dialog).toHaveAccessibleDescription(long);
    const { left, right, top, bottom } = await edges(dialog);
    expect(left).toBeGreaterThanOrEqual(0);
    expect(right).toBeLessThanOrEqual(320);
    expect(top).toBeGreaterThanOrEqual(0);
    expect(bottom).toBeLessThanOrEqual(480);
    // Nothing of it reaches past its edge, and nothing makes the page scroll sideways.
    for (const wide of [dialog, dialog.getByText(long), page.locator("html")]) {
      expect(
        await wide.evaluate(
          (element) => element.scrollWidth - element.clientWidth,
        ),
      ).toBe(0);
    }

    // Higher than the window, it is read from its beginning, and scrolls as a whole, by the
    // keys it has from the first.
    const cancel = dialog.getByRole("button", { name: "Cancel", exact: true });
    await expect(dialog.getByRole("heading")).toBeInViewport({ ratio: 1 });
    await expect(cancel).not.toBeInViewport();
    await page.keyboard.press("End");
    await expect(cancel).toBeInViewport({ ratio: 1 });

    for (const button of await dialog.getByRole("button").all()) {
      const size = await edges(button);
      expect(size.right - size.left).toBeGreaterThanOrEqual(24);
      expect(size.bottom - size.top).toBeGreaterThanOrEqual(24);
    }
  });
});
