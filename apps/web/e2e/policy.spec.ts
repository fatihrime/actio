// Nothing the app itself does is refused by the policy its pages are sent with
// (next.config.ts; ADR 0016, revision "the chat library's validator is told not to try to
// compile"). The policy is there for what a model's words may ask for (answers.spec.ts). A
// refusal of the app's own costs time at every load, and writes an error into Firefox's
// console, and nothing on the page looks wrong for it: the chat library's validator tried
// to compile at each page's load, and was refused. What only a real browser shows.
import type { Page } from "@playwright/test";

import { expect, test } from "./chat";

/** From before the page's first script runs, and in every page loaded after, note what
 * the policy refuses: the directive that did, and what was refused, an address or a kind
 * such as `eval`. */
async function watchRefusals(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const refused: string[] = [];
    document.addEventListener("securitypolicyviolation", (refusal) => {
      refused.push(`${refusal.effectiveDirective} ${refusal.blockedURI}`);
    });
    Reflect.set(window, "refused", refused);
  });
}

/** What `watchRefusals` noted in the page that is open now, since its load began. */
async function refused(page: Page): Promise<string[]> {
  return page.evaluate(() => Reflect.get(window, "refused") as string[]);
}

test("no page of the app has anything refused by its policy", async ({
  chat,
  page,
}) => {
  await watchRefusals(page);

  // A first visit, with an answer, each piece of whose stream the library validates.
  await chat.open();
  await chat.ask("Is anything refused?");
  await expect(chat.answers).toHaveText("Echo: Is anything refused?");
  await chat.answered();
  await expect(page).toHaveURL(/\/c\//);
  expect(await refused(page), "refused at a first visit").toEqual([]);

  // The other places, each loaded by its address.
  await chat.open(new URL(page.url()).pathname);
  await expect(chat.answers).toHaveText("Echo: Is anything refused?");
  expect(await refused(page), "refused at a stored conversation").toEqual([]);

  await chat.open("/login");
  await expect(chat.email).toBeEditable();
  expect(await refused(page), "refused at the login").toEqual([]);

  await chat.open("/instructions");
  await expect(
    chat.main.getByLabel("Instructions", { exact: true }),
  ).toBeEditable();
  expect(await refused(page), "refused at the instructions").toEqual([]);

  await chat.open("/inbox");
  await expect(
    chat.main.getByText("The inbox is for an account whose plan includes it."),
  ).toBeVisible();
  expect(await refused(page), "refused at the inbox").toEqual([]);

  // The control: a refusal is heard. The policy lets no page have an `object`, one of the
  // app's own files among them, so nothing is asked for.
  await page.evaluate(() => {
    const object = document.createElement("object");
    object.data = "/icon.svg";
    document.body.append(object);
  });
  await expect
    .poll(() => refused(page))
    .toEqual([`object-src ${new URL("/icon.svg", page.url()).href}`]);
});
