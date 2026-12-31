// What a guest says of an answer, that it was good, through the whole stack (ADR 0100): that
// the server keeps it, and says it again to a page that is loaded anew, and that it is taken
// back there the same way. Where the buttons stand, every other press and its failures are
// components/chat/feedback.test.tsx's.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";

function good(page: Page): Locator {
  return page.getByRole("button", { name: "Good answer", pressed: true });
}

function neither(page: Page): Locator {
  return page.getByRole("button", {
    name: /^(Good|Bad) answer$/,
    pressed: false,
  });
}

test("an answer said to be good is so after a reload, and once that is taken back it isn't", async ({
  chat,
  page,
}) => {
  const question = "Which tyre fits the Tern 3?";
  await chat.open();
  await chat.ask(question);
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await expect(neither(page)).toHaveCount(2);

  await page.getByRole("button", { name: "Good answer" }).click();

  // Pressed once the server has said that it keeps it.
  await expect(good(page)).toBeVisible();
  await page.reload();
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await expect(good(page)).toBeVisible();
  await expect(neither(page)).toHaveCount(1);

  await good(page).click();

  await expect(neither(page)).toHaveCount(2);
  await page.reload();
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await expect(neither(page)).toHaveCount(2);
});
