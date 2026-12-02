// A turn, as the API answers the page's request for one, and as it records it.
import type { Page, Response } from "@playwright/test";

import { expect } from "./chat";

/** Whether `response` is the API's answer to a request for a turn. */
export function isTurn(response: Response): boolean {
  return (
    response.request().method() === "POST" &&
    /^\/api\/conversations\/[^/]+\/turns$/.test(
      new URL(response.url()).pathname,
    )
  );
}

/** What the API records of a turn, as far as these tests read it. */
export interface Turn {
  model: string;
  answered_by: string | null;
  context_tokens: number | null;
  /** When the turn was asked, by the server's clock. */
  started_at: string;
  /** When the first piece of its answer came, by the same clock. */
  first_word_at: string | null;
}

/** The turn of the conversation's last answer, as the API says it: the conversation is
 * read with this page's session. */
export async function lastTurn(page: Page): Promise<Turn> {
  await expect(page).toHaveURL(/\/c\//);
  const path = new URL(page.url()).pathname.replace(
    /^\/c\//,
    "/api/conversations/",
  );
  const response = await page.request.get(path);
  expect(response.status()).toBe(200);
  const stored = (await response.json()) as {
    messages: { metadata: { turn?: Turn | null } }[];
  };
  const turn = stored.messages.at(-1)?.metadata.turn;
  if (turn === undefined || turn === null) {
    throw new Error("the conversation ends with no answer");
  }
  return turn;
}
