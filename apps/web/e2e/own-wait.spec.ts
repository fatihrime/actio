// A model whose provider refused a request with 429 and named a wait longer than the 2
// seconds the walk waits out itself has no budget left until that wait is over (ADR 0030,
// revision "a provider's own wait is kept, and until it is over its model has no
// budget"): a question to it meanwhile is refused for now, and the page counts the wait
// down (ADR 0021, revision "the wait counted down may be a provider's own"). What only
// the whole stack shows: the fake's real 429 and its `Retry-After`, read by the real
// model client; the wait kept in the API's process; the next question refused before any
// model is asked; the line the list of models says of it, in the picker's row; the page's
// countdown to the wait's end; and the answer after it. The variants are the API's tests
// (apps/api/tests/test_turns_own_wait_api.py, test_catalog.py) and the page's component
// tests (components/chat/refused-for-now.test.tsx).
//
// The test needs its model to itself: "throttled", the fake on a provider of its own,
// with nothing to stand in for it (deploy/e2e/config/models.toml), which no other test
// asks. A run that passes leaves no wait behind, having waited its own out, and a wait a
// failed run left is waited out before the test brings its own about. But two runs of it
// side by side meet each other's waits: the second's refusal replaces the first's wait,
// and an answer of one can end the other's. It is not written to hold there, so a repeat
// of it runs one at a time: `make e2e args="own-wait --repeat-each 5 --workers 1"`.
import { expect, test } from "./chat";
import { pickerOf } from "./models";
import { isTurn, lastTurn } from "./turns";

/** The stack's model on a provider of its own, which nothing stands in for. */
const THROTTLED = "throttled";

/** The wait the fake names. Actio keeps a wait only when it is longer than the 2 seconds
 * the walk waits out itself, and the test's next question has to arrive while it runs:
 * ten leave seconds of margin on a slow machine, and cost the suite about twelve seconds
 * of one worker. */
const WAIT_S = 10;

/** The question that has the fake refuse with that wait. */
const TOLD = `[[fail: 429]] [[retry-after: ${String(WAIT_S)}]] Name a bike part.`;

/** The question asked while the wait runs, and again once it is over. */
const QUESTION = "Name another bike part.";

/** How many times the test asks `TOLD` at the most: the second is asked of the fake at
 * the latest (below). */
const TRIES = 3;

test("a question to a model whose provider said to wait is refused for what is left of the wait, the model's row says so, and once the wait is over the question is answered", async ({
  chat,
  page,
}) => {
  test.setTimeout(90_000);
  const picker = pickerOf(page);
  const refused = page.getByText("No model can take this message right now.", {
    exact: true,
  });
  const timer = page.getByRole("timer");
  await chat.open();
  await picker.button.click();
  await picker.row("Throttled").click();
  await expect(picker.button).toHaveAccessibleName("Model: Throttled");

  // Bring the wait about: the fake refuses the question with 429, naming `WAIT_S`, and
  // the API keeps that wait for the model from the moment it heard it. On a stack kept
  // running, a wait that a failed run left may still run, `WAIT_S` at the most: then
  // the question is refused for now before the fake is asked, and asked again once the
  // notice has gone by itself, `seconds` after the refusal arrived and within the second
  // the page looks again, with five more for a slow machine. The wait is over by then,
  // so the second question is asked of the fake. A suite on a fresh stack meets none.
  let told = false;
  for (let tries = 0; tries < TRIES && !told; tries++) {
    const turn = page.waitForResponse(isTurn);
    await chat.ask(TOLD);
    const came = await turn;
    if (came.status() === 200) {
      told = true;
      continue;
    }
    expect(came.status()).toBe(429);
    const seconds = Number(came.headers()["retry-after"]);
    expect(seconds).toBeLessThanOrEqual(WAIT_S);
    await expect(refused).toBeVisible();
    await expect(refused).toBeHidden({ timeout: (seconds + 5) * 1000 });
  }
  if (!told) {
    throw new Error(
      `the fake was never asked: ${String(TRIES)} questions to ${THROTTLED} were refused for now`,
    );
  }
  // The fake was asked, and refused: the turn failed.
  await expect(
    page.getByText(/can't be reached, or is too busy/),
  ).toBeVisible();

  // A new chat: the next question is then a conversation's first, and a first question
  // that is refused leaves nothing behind, no conversation and no address of one, which
  // the page and the guest's list show below.
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);

  // The next question is refused for now, before any model is asked, for what is left of
  // the wait. It can't come before the wait began, which the API noted before the page
  // could say that the turn failed: so `WAIT_S` at the most is left. It comes a second or
  // so later, and a slow machine has five: later than that the least below fails, and
  // later than `WAIT_S` the question is answered, and the status fails.
  const refusal = page.waitForResponse(isTurn);
  await chat.ask(QUESTION);
  const response = await refusal;
  expect(response.status()).toBe(429);
  const header = response.headers()["retry-after"] ?? "";
  expect(header).toMatch(/^\d+$/);
  const wait = Number(header);
  expect(wait).toBeLessThanOrEqual(WAIT_S);
  expect(wait).toBeGreaterThanOrEqual(WAIT_S - 5);
  const body = (await response.json()) as Record<string, unknown>;
  expect(body).toMatchObject({ retry_after: wait, model: THROTTLED });
  expect(body).not.toHaveProperty("window");

  // The page's words, with the time left: read within a second of the refusal's
  // arrival, with `WAIT_S - 5` seconds or more of it left, it is several seconds. The
  // question was never asked: it is back in the box, the conversation is empty, and the
  // page has no conversation's address.
  await expect(refused).toBeVisible();
  await expect(timer).toHaveText(/^in \d{1,2} seconds$/);
  await expect(chat.box).toHaveValue(QUESTION);
  await expect(chat.questions).toHaveCount(0);
  await expect(chat.answers).toHaveCount(0);
  await expect(page).not.toHaveURL(/\/c\//);
  // And the API kept nothing of it: the guest has the one conversation, of the question
  // that failed.
  const listed = await page.request.get("/api/conversations");
  expect(listed.status()).toBe(200);
  const kept = (await listed.json()) as { items: unknown[] };
  expect(kept.items).toHaveLength(1);

  // The time left goes down: the page looks at the clock every second. Looked at here,
  // right after the refusal, where about four seconds of the wait are left even when the
  // refusal came five seconds late: the words change within a second, and the timer is
  // still there with its new ones.
  const reading = (await timer.textContent()) ?? "";
  await expect(timer).not.toHaveText(reading);
  await expect(timer).toHaveText(/^in \d{1,2} seconds?$/);

  // The list says so too, read again as the menu opens: Throttled's row says, before its
  // cost, that its model is at its provider's limit, for "under a minute", a wait said
  // roughly. The menu opens a second or so after the refusal, with eight seconds or so of
  // the wait left, and with three or so where the refusal came five seconds late; a list
  // read once the wait was over would say nothing before the cost, and the test would
  // fail. The full stop is a screen reader's alone.
  await picker.button.click();
  const row = picker.row("Throttled");
  await expect(row).toHaveAccessibleName("Throttled");
  await expect(row).toHaveAccessibleDescription(
    "At its provider's limit for under a minute. 1 credit a token",
  );
  await expect(row.getByText(/^At its provider's limit for /)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();

  // The notice goes by itself once the wait is over: `wait` seconds after the refusal
  // arrived, by the page's clock, within the second it looks again. It can't go sooner,
  // and a slow machine has five seconds more. Nothing is pressed: the question waits in
  // the box.
  await expect(refused).toBeHidden({ timeout: (wait + 5) * 1000 });
  await expect(timer).toHaveCount(0);
  await expect(chat.box).toHaveValue(QUESTION);

  // Sent now, it is answered, by the model itself. It can't be sent too early: the page
  // counted the API's wait, in whole seconds rounded up, from the moment the refusal
  // arrived, which is after the API judged it, so the wait the API keeps is over by then.
  const answered = page.waitForResponse(isTurn);
  await chat.box.press("Enter");
  expect((await answered).status()).toBe(200);
  await expect(chat.answers).toHaveText(`Echo: ${QUESTION}`);
  await chat.answered();
  const turn = await lastTurn(page);
  expect([turn.model, turn.answered_by]).toEqual([THROTTLED, THROTTLED]);
});
