// The inbox, through the whole stack: the link that an account finds under the list of
// conversations, by what the API says of its plan, and what the real route answers it
// there; and a guest, who has neither (ADR 0088).
//
// No chat is listed: the stack has no channel, so no chat of one ever asked for a person.
// What the list and a chat show, and what is done to one, is the component tests'
// (components/inbox/). Every account here may open the inbox (deploy/e2e/config/plans.toml).
import { randomUUID } from "node:crypto";

import { expect, test } from "./chat";

const PASSWORD = "correct horse battery";

test("an account finds the inbox under the list of conversations, and no chat waiting in it", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.signUp(`${randomUUID()}@example.com`, PASSWORD);

  const link = page.getByRole("link", { name: "Inbox", exact: true });
  await link.click();

  await expect(page).toHaveURL(/\/inbox$/);
  await expect(page).toHaveTitle("Inbox · Actio");
  const none = chat.main.getByText("No chat is waiting for a person.");
  await expect(none).toBeVisible();
  await expect(link).toHaveAttribute("aria-current", "page");
  // The list of conversations holds none of it.
  await expect(chat.listed).toHaveCount(0);

  await page.reload();

  await expect(page).toHaveTitle("Inbox · Actio");
  await expect(none).toBeVisible();
  await expect(link).toHaveAttribute("aria-current", "page");
});

test("a guest has no link to the inbox, and is told there that it is for an account", async ({
  chat,
  page,
}) => {
  await chat.open();
  // The usage is read, by which the link would be there.
  await expect(chat.usage).toContainText("Guest plan");
  await expect(page.getByRole("link", { name: "Inbox" })).toHaveCount(0);

  await chat.open("/inbox");

  await expect(
    chat.main.getByText("The inbox is for an account whose plan includes it."),
  ).toBeVisible();
  await expect(chat.usage).toContainText("Guest plan");
  await expect(page.getByRole("link", { name: "Inbox" })).toHaveCount(0);

  await chat.main.getByRole("link", { name: "Log in" }).click();

  await expect(page).toHaveURL(/\/login$/);
});
