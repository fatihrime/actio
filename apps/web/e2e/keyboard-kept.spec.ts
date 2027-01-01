// Where the keyboard goes on once the page has turned off, or taken away, what it was on
// (ADR 0015, revision "the keyboard goes on where what it was on is turned off or leaves the
// page"). In a real browser, with real keys: it is the browser that takes the keyboard off a
// button that is turned off, two frames later, and off one that is gone at once, and leaves
// it on nothing. Each other place the page does so in is the component tests', which say
// where the keyboard is put, by the simulated page's own rules for what can have it.
import { randomUUID } from "node:crypto";

import type { Page } from "@playwright/test";

import { expect, test } from "./chat";

/** Wait until the browser has drawn a few frames more: by then it has taken the keyboard
 * off whatever can't have it any more. */
async function aFewFrames(page: Page): Promise<void> {
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        const frames = (left: number) => {
          requestAnimationFrame(() => {
            if (left > 1) {
              frames(left - 1);
            } else {
              setTimeout(resolve, 0);
            }
          });
        };
        frames(4);
      }),
  );
}

test("Stop pressed by a key leaves the keyboard on the box", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(
    "[[pace: 0.2]] one two three four five six seven eight nine ten eleven twelve",
  );
  await expect(chat.answers).toContainText("three");
  await chat.stop.focus();

  await page.keyboard.press("Enter");

  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeVisible();
  await expect(chat.send).toBeDisabled();
  await aFewFrames(page);
  await expect(chat.box).toBeFocused();
  // And the key that was pressed on the button wrote nothing there.
  await expect(chat.box).toHaveValue("");
});

test("an answer that ends leaves the keyboard on the box, where it was on the button that had sent its question", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.box.fill("[[pace: 0.2]] one two three four five six");
  await chat.send.focus();

  await page.keyboard.press("Enter");

  // The button is Stop now, and keeps the keyboard for as long as the answer is written.
  await expect(chat.answers).toContainText("two");
  await expect(chat.stop).toBeFocused();

  await expect(chat.answers).toHaveText("Echo: one two three four five six");
  await chat.answered();
  await expect(chat.send).toBeDisabled();
  await aFewFrames(page);
  await expect(chat.box).toBeFocused();
  await expect(chat.box).toHaveValue("");
});

// A key that is held down repeats, and its repeats come to wherever the keyboard has gone
// meanwhile. `keyboard.down` on a key that is down already is such a repeat.
test("Enter held down on the way to the newest message sends nothing of what the box holds", async ({
  chat,
  page,
}) => {
  await chat.open();
  // An answer long enough to be away from its end.
  await chat.ask(
    Array.from(
      { length: 40 },
      (_, at) => `Line ${String(at + 1)} of forty.`,
    ).join("\n\n"),
  );
  await expect(chat.answers).toContainText("Line 40 of forty.");
  await chat.answered();
  await chat.box.fill("Half a question");
  await chat.scroller.evaluate((scroller) => {
    scroller.scrollTop = 0;
  });
  const newest = page.getByRole("button", { name: "Go to the newest message" });
  await expect(newest).toBeVisible();
  await newest.focus();

  await page.keyboard.down("Enter");
  // The press has put the keyboard on the box, where the repeats come to.
  await expect(chat.box).toBeFocused();
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");

  await aFewFrames(page);
  await expect(chat.box).toHaveValue("Half a question");
  await expect(chat.questions).toHaveCount(1);
});

test("Enter held down on Send sends the question once, and leaves its answer to be written", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.box.fill("[[pace: 0.2]] one two three four five six");
  await chat.send.focus();

  await page.keyboard.down("Enter");
  // The button is Stop now, and has the keyboard: the repeats come to it.
  await expect(chat.stop).toBeFocused();
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");

  await expect(chat.answers).toHaveText("Echo: one two three four five six");
  await chat.answered();
  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toHaveCount(0);
  await expect(chat.questions).toHaveCount(1);
});

test("Enter held down on Stop stops the answer, and sends nothing of what the box holds", async ({
  chat,
  page,
}) => {
  // What the server is asked for an answer, by what it says to each request: words that
  // are sent while the answer is still being stopped are refused, and are back in the box
  // as if they had never left it.
  const asked: number[] = [];
  page.on("response", (response) => {
    const request = response.request();
    if (
      request.method() === "POST" &&
      new URL(request.url()).pathname.endsWith("/turns")
    ) {
      asked.push(response.status());
    }
  });
  await chat.open();
  await chat.ask(
    "[[pace: 0.2]] one two three four five six seven eight nine ten eleven twelve",
  );
  await expect(chat.answers).toContainText("three");
  await chat.box.fill("And the next question");
  await chat.stop.focus();

  await page.keyboard.down("Enter");
  // The button is Send by now, which the words in the box turn on: the repeats come to it.
  await expect(chat.send).toBeEnabled();
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");

  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeVisible();
  await chat.answered();
  await expect(chat.box).toHaveValue("And the next question");
  await expect(chat.questions).toHaveCount(1);
  await expect(
    page.getByText("This conversation is still being answered."),
  ).toHaveCount(0);
  expect(asked).toEqual([200]);
});

test("older conversations read by a key leave the keyboard on their button meanwhile, and then on the first of them", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(chat.box).toBeVisible(); // there is a session now
  // One more than a page of the list holds, made the way the page makes them.
  for (let number = 1; number <= 31; number++) {
    const made = await page.request.post(
      `/api/conversations/${randomUUID()}/turns`,
      {
        data: {
          message: {
            id: randomUUID(),
            parts: [{ type: "text", text: `Conversation ${String(number)}` }],
          },
          parent_id: null,
          thinking: false,
        },
      },
    );
    expect(made.status()).toBe(200);
  }
  await page.reload();
  await expect(chat.listed).toHaveCount(30);
  // The second page of the list is held back until the test lets it through.
  let letThrough: () => void = () => undefined;
  const seen = new Promise<void>((resolve) => {
    letThrough = resolve;
  });
  await page.route(
    (url) =>
      url.pathname === "/api/conversations" && url.searchParams.has("cursor"),
    async (route) => {
      await seen;
      await route.continue();
    },
  );
  await chat.list
    .getByRole("button", { name: "Show older conversations" })
    .focus();

  await page.keyboard.press("Enter");

  const reading = chat.list.getByRole("button", { name: "Loading…" });
  await expect(reading).toHaveAttribute("aria-disabled", "true");
  await aFewFrames(page);
  await expect(reading).toBeFocused();

  letThrough();

  await expect(chat.listed).toHaveCount(31);
  await aFewFrames(page);
  await expect(chat.listed.last()).toHaveText("Conversation 1");
  await expect(chat.listed.last()).toBeFocused();
});

test.describe("in a narrow window", () => {
  test.use({ viewport: { width: 390, height: 780 } });

  test("a conversation opened by a key leaves the keyboard on the page's main, since the list goes with its row", async ({
    chat,
    page,
  }) => {
    await chat.open();
    await chat.converse("The first one.");
    await chat.converse("The second one.");
    await chat.listButton.click();
    await chat.listed.filter({ hasText: "The first one." }).focus();

    await page.keyboard.press("Enter");

    await expect(chat.list).toBeHidden();
    await expect(chat.answers).toHaveText("Echo: The first one.");
    await aFewFrames(page);
    await expect(chat.main).toBeFocused();
  });

  test("the conversation on the page deleted by a key leaves the keyboard on the page's main, since the list goes with it", async ({
    chat,
    page,
  }) => {
    await chat.open();
    await chat.converse("The first one.");
    await chat.converse("The second one.");
    await chat.listButton.click();
    await chat.list
      .getByRole("button", { name: "Delete “The second one.”" })
      .focus();

    await page.keyboard.press("Enter");
    const question = chat.list.getByRole("group", { name: /^Delete/ });
    await expect(
      question.getByRole("button", { name: "Cancel" }),
    ).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");

    // A new chat is in its place, with the list away.
    await expect(chat.list).toBeHidden();
    await expect(chat.questions).toHaveCount(0);
    await aFewFrames(page);
    await expect(chat.main).toBeFocused();

    // Under the list, which is there again at its button, the other one is left.
    await chat.listButton.click();
    await expect(chat.listed).toHaveText(["The first one."]);
  });
});
