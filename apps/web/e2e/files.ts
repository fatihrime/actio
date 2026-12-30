// What the tests of files attached to a question share: choosing one in the chooser that
// "Attach files" opens, the rows of the box, the files under a question, and what the API
// keeps of them.
import type { Locator } from "@playwright/test";

import type { Chat } from "./chat";

/** How long a short file takes to be read and embedded, at the most: a second or two,
 * once the stack's worker takes its job, as e2e/documents.spec.ts waits for it, inside
 * the 30 seconds Playwright gives a whole test. */
export const READ_WITHIN = { timeout: 20_000 };

/** A file of two sections, a passage each, under a heading each: a question about the
 * chain shares its words with the second, whose sentence it doesn't hold. */
export const CARE = Buffer.from(
  "# Saddle\n\nThe saddle clamp of the Tern takes five newton metres.\n\n" +
    "# Chain\n\nOil the chain of the Tern every month with a dry lubricant.\n",
);

/** Press "Attach files", and choose a file of `name` holding `content` in the chooser
 * it opens. */
export async function attach(
  chat: Chat,
  name: string,
  content: Buffer,
  mimeType = "text/markdown",
): Promise<void> {
  const chooser = chat.page.waitForEvent("filechooser");
  await chat.page.getByRole("button", { name: "Attach files" }).click();
  await (await chooser).setFiles({ name, mimeType, buffer: content });
}

/** The row of the file called `name`, among those attached to the question in the box. */
export function row(chat: Chat, name: string): Locator {
  return chat.page
    .getByRole("list", { name: "Files attached" })
    .getByRole("listitem")
    .filter({ hasText: name });
}

/** The files under the questions on the page, each by its name. */
export function brought(chat: Chat): Locator {
  return chat.page
    .getByRole("list", { name: "Files with this question" })
    .getByRole("listitem");
}

/** How many documents this page's guest has, as the API lists them, with the page's own
 * session. */
export async function kept(chat: Chat): Promise<number> {
  const listed = (await (
    await chat.page.request.get("/api/documents")
  ).json()) as { documents: unknown[] };
  return listed.documents.length;
}
