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
  /** Its own, which no other turn has. */
  id: string;
  model: string;
  answered_by: string | null;
  /** Why `model` didn't write the answer, as a code, where another did. */
  passed_over: string | null;
  /** `running`, `completed`, `stopped`, `failed` or `interrupted`. */
  status: string;
  /** For a failed turn, what went wrong, as a code, such as `model_unavailable`. */
  error: string | null;
  /** How many tokens its model read: everything it was sent. */
  input_tokens: number | null;
  context_tokens: number | null;
  /** What it cost, at the price of `model`, whoever answered. */
  credits: number | null;
  /** When the turn was asked, by the server's clock. */
  started_at: string;
  /** When the first piece of its answer came, by the same clock. */
  first_word_at: string | null;
}

/** What the API says of a conversation, as far as these tests read it. */
interface Stored {
  /** The branch it shows, oldest first: each a question (`user`) or an answer
   * (`assistant`). */
  messages: { role: string; metadata: { turn?: Turn | null } }[];
  /** When its last message is a question: the turn that last tried to answer it. */
  unanswered: Turn | null;
}

/** The conversation on the page, as the API says it: read with this page's session. */
export async function stored(page: Page): Promise<Stored> {
  await expect(page).toHaveURL(/\/c\//);
  const path = new URL(page.url()).pathname.replace(
    /^\/c\//,
    "/api/conversations/",
  );
  const response = await page.request.get(path);
  expect(response.status()).toBe(200);
  return (await response.json()) as Stored;
}

/** The turn of the conversation's last answer, as the API says it: the conversation is
 * read with this page's session. */
export async function lastTurn(page: Page): Promise<Turn> {
  const turn = (await stored(page)).messages.at(-1)?.metadata.turn;
  if (turn === undefined || turn === null) {
    throw new Error("the conversation ends with no answer");
  }
  return turn;
}

/** The turn that last tried to answer the conversation's last question, which has no
 * answer, as the API says it (`unanswered`): the conversation is read with this page's
 * session. */
export async function unansweredTurn(page: Page): Promise<Turn> {
  const turn = (await stored(page)).unanswered;
  if (turn === null) {
    throw new Error("the conversation's last question has an answer");
  }
  return turn;
}
