// The models on offer, where the page shows them: the picker in the box's row, by which
// a test chooses the model that answers (ADR 0032), and the line under an answer, whose
// last item names the model that wrote it. And the list of models, as the API says it.
import type { Page } from "@playwright/test";

import { expect } from "./chat";

/** The picker: its button, its menu, and a row of the menu by its model's title. */
export function pickerOf(page: Page) {
  const menu = page.getByRole("menu", { name: "Model" });
  return {
    button: page.getByRole("button", { name: /^Model: / }),
    menu,
    row: (name: string) => menu.getByRole("menuitemradio", { name }),
  };
}

/** The line under the last answer that says what it took. */
export function figuresOf(page: Page) {
  return page
    .getByRole("list", { name: "What this answer took" })
    .last()
    .getByRole("listitem");
}

/** What `GET /api/models` says a question to a model would meet now, as far as these
 * tests read it. */
export interface Meets {
  /** The model the shortest question to it would be given to first: itself, one that
   * stands in for it, or `null`. */
  asked_first: string | null;
  /** Whether that one keeps failing, by its breaker (ADR 0031). */
  failing: boolean;
}

/** What the shortest question to the model `id` would meet right now, as
 * `GET /api/models` says it, both members from one read of the list. Read with this
 * page's session, as the page reads the list. */
export async function meets(page: Page, id: string): Promise<Meets> {
  const response = await page.request.get("/api/models");
  expect(response.status()).toBe(200);
  const listed = (await response.json()) as {
    models: ({ id: string } & Meets)[];
  };
  const model = listed.models.find((offered) => offered.id === id);
  if (model === undefined) {
    throw new Error(`the list of models has no ${id}`);
  }
  return { asked_first: model.asked_first, failing: model.failing };
}

/** The model the shortest question to the model `id` would be given to first, right
 * now, as `GET /api/models` says it (`asked_first`): itself, one that stands in for it,
 * or `null`. Read with this page's session, as the page reads the list. */
export async function askedFirst(
  page: Page,
  id: string,
): Promise<string | null> {
  return (await meets(page, id)).asked_first;
}

/** Wait until the list says that a question to the model `id` is given to it first.
 * On a fresh stack it says so at once. On a stack kept running, a run of the same test
 * that was cut off may have left the model's breaker open, for its first 30 seconds,
 * or its provider's wait running, for 10: either is over within 45 seconds, which is
 * this wait's longest, with seconds for a slow machine. A breaker that opened a second
 * time, a minute, as after runs in which the model's own plain questions failed, is
 * not waited out: the test fails here, and says what the list never said. */
export async function untilAskedFirstItself(
  page: Page,
  id: string,
): Promise<void> {
  await expect
    .poll(() => askedFirst(page, id), {
      message: `the list of models never said that ${id} is asked first`,
      timeout: 45_000,
    })
    .toBe(id);
}
