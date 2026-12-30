// What the page says above the box of a question the API refused with a wait (ADR 0021,
// revision of 2026-12-30), in a real browser: that no frame shows the refusal beside the
// question as a message, or an empty box, however long the conversation's read after it
// takes; that too many messages in a short time are counted down by the browser's own
// clock and timers; and that a countdown is there again, with less left, once the page was
// loaded again, from the browser's own storage.
//
// The refusals are the API's own, given in its place by a route: a real one of too many
// messages takes 120 questions, and one of a budget is e2e/no-budget.spec.ts's, which holds
// that the API's real refusal is what the page takes these for. The variants are the
// component tests' (components/chat/refusal-said.test.tsx, components/chat/
// refused-for-now.test.tsx, components/chat/draft.test.tsx).
import type { Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

const EARLIER = "Name a bike part.";
const QUESTION = "And another one?";

const FOR_NOW = "Fake model can’t take this message right now.";
const TOO_SOON = "Too many messages in a short time.";

/** From now on, every request for an answer is refused in the API's place, with a 429 in
 * its form: `detail`, and a wait of `seconds`, in the header and the body alike. */
async function refuse(
  page: Page,
  detail: string,
  seconds: number,
  extra: Record<string, unknown>,
): Promise<void> {
  await page.route("**/api/conversations/*/turns", async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 429,
      contentType: "application/problem+json",
      headers: { "retry-after": String(seconds) },
      body: JSON.stringify({
        type: "about:blank",
        title: "Too Many Requests",
        status: 429,
        detail,
        retry_after: seconds,
        ...extra,
      }),
    });
  });
}

/** Refuse for now, for so long: no model that could answer has budget left. */
function forNow(page: Page, seconds: number): Promise<void> {
  return refuse(
    page,
    `Fake model can't take this message right now: this installation has reached a limit of its models' providers. Try again in ${String(seconds)} seconds.`,
    seconds,
    { model: "standard" },
  );
}

/** A conversation with an answered question, on the page. */
async function begun(chat: Chat): Promise<void> {
  await chat.open();
  await chat.ask(EARLIER);
  await expect(chat.answers).toHaveText(`Echo: ${EARLIER}`);
  await chat.answered();
}

/** The seconds the timer says are left. */
async function secondsLeft(page: Page): Promise<number> {
  const said = (await page.getByRole("timer").textContent()) ?? "";
  return Number(/^in (\d+) seconds?$/.exec(said)?.[1] ?? NaN);
}

/** What the page showed at the start of one frame. */
interface Frame {
  /** Whether the refusal was said. */
  said: boolean;
  /** Whether the question stood in the conversation, as one that was sent. */
  asked: boolean;
  /** What the box held. */
  box: string;
}

/** In the page: from now on, note at the start of each frame what it shows of `question`
 * and of the refusal that says `words`. */
function watchTheRefusal({
  words,
  question,
}: {
  words: string;
  question: string;
}): void {
  const seen: Frame[] = [];
  Reflect.set(window, "framesSeen", seen);
  const look = () => {
    seen.push({
      said: document.body.innerText.includes(words),
      asked: [...document.querySelectorAll("article")].some(
        (message) => message.textContent === question,
      ),
      box:
        document.querySelector<HTMLTextAreaElement>(
          'textarea[aria-label="Message"]',
        )?.value ?? "",
    });
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
}

test("a refusal comes with the question back in the box and its message gone, at every frame, though the conversation's read after it takes a while", async ({
  chat,
  page,
}) => {
  await begun(chat);
  await forNow(page, 60);
  // As over a real network: the page asks how the conversation stands, and hears 300 ms
  // later.
  await page.route("**/api/conversations/*", async (route) => {
    if (route.request().method() === "GET") {
      await new Promise((done) => setTimeout(done, 300));
    }
    await route.continue();
  });
  await page.evaluate(watchTheRefusal, { words: FOR_NOW, question: QUESTION });

  await chat.ask(QUESTION);

  await expect(page.getByText(FOR_NOW, { exact: true })).toBeVisible();
  await expect(chat.box).toHaveValue(QUESTION);
  await expect(chat.questions).toHaveText(EARLIER);
  await expect(chat.answers).toHaveText(`Echo: ${EARLIER}`);
  const frames = await page.evaluate(
    () => Reflect.get(window, "framesSeen") as Frame[],
  );
  // The control: for some frames the question stood in the conversation, unrefused as far
  // as the page said, and in the last it is refused.
  expect(frames.filter(({ asked }) => asked).length).toBeGreaterThan(3);
  expect(frames.at(-1)?.said).toBe(true);
  expect(
    frames.filter(
      ({ said, asked, box }) => said && (asked || box !== QUESTION),
    ),
  ).toEqual([]);
});

test("too many messages in a short time are counted down, and the notice goes when the wait is over, the question in the box", async ({
  chat,
  page,
}) => {
  await begun(chat);
  await refuse(page, `${TOO_SOON} Try again in 4 seconds.`, 4, {
    limit: "turn_pace",
  });

  await chat.ask(QUESTION);

  const said = page.getByText(TOO_SOON, { exact: true });
  const timer = page.getByRole("timer");
  await expect(said).toBeVisible();
  await expect(timer).toHaveText(/^in [1-4] seconds?$/);
  await expect(timer.locator("xpath=..")).toHaveText(
    /^Try again in [1-4] seconds?\.$/,
  );
  await expect(chat.box).toHaveValue(QUESTION);
  await expect(chat.send).toBeEnabled();
  const reading = (await timer.textContent()) ?? "";
  await expect(timer).not.toHaveText(reading);

  // Nothing is pressed.
  await expect(said).toBeHidden({ timeout: 10_000 });
  await expect(timer).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Dismiss" })).toHaveCount(0);
  await expect(chat.box).toHaveValue(QUESTION);
  await expect(chat.questions).toHaveText(EARLIER);
});

test("a countdown is there again with its question once the page was loaded again, with less of the wait left", async ({
  chat,
  page,
}) => {
  await begun(chat);
  await forNow(page, 50);
  await chat.ask(QUESTION);
  await expect(page.getByText(FOR_NOW, { exact: true })).toBeVisible();
  // Long enough for a wait that began anew to say more than what was left.
  await expect.poll(() => secondsLeft(page)).toBeLessThanOrEqual(47);
  const before = await secondsLeft(page);

  await page.reload();

  await expect(chat.answers).toHaveText(`Echo: ${EARLIER}`);
  await expect(chat.box).toHaveValue(QUESTION);
  await expect(page.getByText(FOR_NOW, { exact: true })).toBeVisible();
  // One look: a wait that began anew would come down to it too.
  const after = await secondsLeft(page);
  expect(after).toBeLessThanOrEqual(before);
  expect(after).toBeGreaterThan(before - 20);
  await expect(chat.send).toBeEnabled();
});
