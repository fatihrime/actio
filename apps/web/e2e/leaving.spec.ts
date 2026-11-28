// A reader who goes elsewhere in the instant a conversation is put on the page stays
// where they went (ADR 0015, revision "a conversation gets its address in the commit
// that shows it").
//
// The page gives a conversation its address once the server has it. Done a moment
// after the conversation was drawn, that undid whatever the reader had done in the
// moment between: a press on the account's link, right after signing up, left them in
// the conversation, and "New chat", pressed as a first answer began, showed that
// conversation instead. The moment is a frame long or less, so no person presses in it
// on purpose, and a test that only goes fast meets it once in hundreds of runs: these
// press inside it, every time.
import { randomUUID } from "node:crypto";

import type { Page } from "@playwright/test";

import { expect, test } from "./chat";

const PASSWORD = "correct horse battery";

/** What is pressed: a link of the app's, by its address, or a button, by its words. */
type Pressed = { link: string } | { button: string };

/** Have the page press something in the instant it first shows `appears`: in the
 * microtask after the change that put it there, before a frame is painted or a timer
 * runs. That is sooner than a person can press, and what a press that was already on
 * its way amounts to. The press is the element's own `click()`, which the page hears
 * as it hears a person's. */
async function pressAsItAppears(
  page: Page,
  appears: string,
  pressed: Pressed,
): Promise<void> {
  await page.evaluate(
    ({ appears, pressed }) => {
      const target = (): HTMLElement | null =>
        "link" in pressed
          ? document.querySelector<HTMLElement>(`a[href="${pressed.link}"]`)
          : ([...document.querySelectorAll("button")].find(
              (button) => button.textContent.trim() === pressed.button,
            ) ?? null);
      const observer = new MutationObserver(() => {
        const found = target();
        if (document.querySelector(appears) === null || found === null) {
          return;
        }
        observer.disconnect();
        found.click();
        (
          window as unknown as { pressedAsItAppeared: boolean }
        ).pressedAsItAppeared = true;
      });
      observer.observe(document.body, { childList: true, subtree: true });
    },
    { appears, pressed },
  );
}

/** Wait until the page has pressed what `pressAsItAppears` told it to. */
async function pressedIt(page: Page): Promise<void> {
  await page.waitForFunction(
    () =>
      (window as unknown as { pressedAsItAppeared?: boolean })
        .pressedAsItAppeared === true,
  );
}

test("the account's link, pressed as a conversation is put back on the page, leads to the account", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.converse("The account's own.");
  await chat.header.getByRole("link", { name: "Sign up" }).click();
  await chat.email.fill(`${randomUUID()}@example.com`);
  await chat.password.fill(PASSWORD);
  // Signing up leads back to the conversation, which is read again and drawn: the
  // account's link is in the header by then.
  await pressAsItAppears(page, '[role="log"]', { link: "/account" });
  await chat.main.getByRole("button", { name: "Sign up" }).click();
  await pressedIt(page);

  await expect(page).toHaveURL(/\/account$/);
  await expect(
    page.getByRole("button", { name: "Log out", exact: true }),
  ).toBeVisible();
  await expect(chat.answers).toHaveCount(0);
});

test("New chat, pressed as the first answer of a conversation begins, starts a new one", async ({
  chat,
  page,
}) => {
  await chat.open();
  await pressAsItAppears(page, 'article[aria-label="Actio"]', {
    button: "New chat",
  });
  // An answer that takes its time: it is still being written when the press comes.
  await chat.ask("[[pace: 0.2]] One two three four five six seven eight.");
  await pressedIt(page);

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText("What would you like to know?")).toBeVisible();
  await expect(chat.questions).toHaveCount(0);
  await expect(chat.answers).toHaveCount(0);
});
