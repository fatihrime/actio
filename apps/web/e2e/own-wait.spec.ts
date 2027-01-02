// A model whose provider refused a request with 429 and named a wait longer than the 2
// seconds the walk waits out itself has no budget left until that wait is over (ADR 0030,
// revision "a provider's own wait is kept, and until it is over its model has no
// budget"): a question to it meanwhile is refused for now, and the page counts the wait
// down (ADR 0021, revision "the wait counted down may be a provider's own"), or, where a
// model stands in for it, that model answers in its place, the model told to wait being
// asked after those that have budget. What only the whole stack shows: the fake's real
// 429 and its `Retry-After`, read by the real model client; the wait kept in the API's
// process; the next question refused before any model is asked, or answered by the
// stand-in; the line the list of models says of it, in the picker's row; the page's
// countdown to the wait's end; and the model's own answer after it. The variants are the
// API's tests (apps/api/tests/test_turns_own_wait_api.py, test_catalog.py) and the
// page's component tests (components/chat/refused-for-now.test.tsx).
//
// Each test needs its model to itself, which no other test asks
// (deploy/e2e/config/models.toml): the first "throttled", the fake on a provider of its
// own, with nothing to stand in for it; the second "limited", the fake under a name of
// its own on its server, which the default model stands in for, and which the fake
// refuses under that name alone (`[[only: fake-limited]]`). A run that passes leaves no
// wait behind, having waited its own out, and a wait a failed run left is waited out
// before the test brings its own about. But two runs of one test side by side meet each
// other's waits: the second's refusal replaces the first's wait, and an answer of one can
// end the other's. They are not written to hold there, so a repeat of them runs one at a
// time: `make e2e args="own-wait --repeat-each 5 --workers 1"`.
import { expect, test } from "./chat";
import {
  askedFirst,
  figuresOf,
  pickerOf,
  untilAskedFirstItself,
} from "./models";
import { isTurn, lastTurn } from "./turns";

/** The stack's model on a provider of its own, which nothing stands in for. */
const THROTTLED = "throttled";

/** The stack's model under a name of its own on the fake's server, which the default
 * model stands in for. */
const LIMITED = "limited";

/** The default model, which stands in for Limited. */
const STANDARD = "standard";

/** The wait the fake names. Actio keeps a wait only when it is longer than the 2 seconds
 * the walk waits out itself, and each test's next question has to arrive while it runs:
 * ten leave seconds of margin on a slow machine, and cost each test about twelve seconds
 * of one worker. */
const WAIT_S = 10;

/** The question that has the fake refuse with that wait. */
const TOLD = `[[fail: 429]] [[retry-after: ${String(WAIT_S)}]] Name a bike part.`;

/** The question asked while the wait runs, and again once it is over. */
const QUESTION = "Name another bike part.";

/** How many times the first test asks `TOLD` at the most: the second is asked of the
 * fake at the latest (below). */
const TRIES = 3;

/** The question that has the fake refuse with that wait under Limited's name on its
 * server alone: the default model, asked the same question under its own, answers it. */
const TOLD_LIMITED = `[[only: fake-limited]] [[fail: 429]] [[retry-after: ${String(WAIT_S)}]] ${QUESTION}`;

/** A question Limited answers itself, and the conversation's first, which its title's
 * request quotes. */
const PLAIN = "Name a bike part.";

test("a question to a model whose provider said to wait is refused for what is left of the wait, the model's row says so, and once the wait is over the question is answered", async ({
  chat,
  page,
}) => {
  test.setTimeout(90_000);
  const picker = pickerOf(page);
  // The notice names the model it refused, by its title in the stack's models file.
  const refused = page.getByText(
    "Throttled can’t take this message right now.",
    {
      exact: true,
    },
  );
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

test("a question to a model whose provider said to wait is answered by the model that stands in for it until the wait is over, the model's row says so, and then the model answers itself", async ({
  chat,
  page,
}) => {
  test.setTimeout(90_000);
  const picker = pickerOf(page);
  const lines = page.getByRole("list", { name: "What this answer took" });
  /** The answers the conversation has, oldest first: all of the test's questions go in
   * one conversation. */
  const answers: string[] = [];
  /** Ask `question`, wait until its answer is on the page with what it took, and read
   * the turn's record. The request for the turn is answered 200: a stand-in's answer
   * is the turn's as the model's own is. */
  const ask = async (question: string, echoed: string) => {
    const response = page.waitForResponse(isTurn);
    await chat.ask(question);
    expect((await response).status()).toBe(200);
    answers.push(`Echo: ${echoed}`);
    await expect(chat.answers).toHaveText(answers);
    await chat.answered();
    await expect(lines).toHaveCount(answers.length);
    return lastTurn(page);
  };
  await chat.open();
  await picker.button.click();
  await picker.row("Limited").click();
  await expect(picker.button).toHaveAccessibleName("Model: Limited");
  await untilAskedFirstItself(page, LIMITED);

  // The control: a plain question, which the model answers itself. Twice, for its
  // breaker's sake: the refusal below is a failed call there too, and with two answers
  // before each refusal the breaker doesn't open, over any number of runs of this test
  // whose plain questions the model answered, one at a time, those cut off after the
  // refusal too. With one answer before it, the third run in a row that was cut off
  // there would open the breaker (both worked out from
  // packages/llm/src/actio_llm/breaker.py, and played through it: ADR 0017).
  const itself = async () => {
    const control = await ask(PLAIN, PLAIN);
    expect([control.model, control.answered_by]).toEqual([LIMITED, LIMITED]);
    await expect(figuresOf(page).last()).toHaveText("answered by Limited");
  };
  await itself();
  await itself();

  // The fake refuses the question with 429 under Limited's name alone, naming `WAIT_S`,
  // and the default model, asked it next, answers it: the turn is Limited's, and the API
  // keeps the wait for that model from the moment it heard it.
  const told = await ask(TOLD_LIMITED, QUESTION);
  expect([told.model, told.answered_by]).toEqual([LIMITED, STANDARD]);
  // Its own failure: a server too busy, whatever wait it named.
  expect(told.passed_over).toBe("model_unavailable");
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Limited, which couldn't be reached, or was too busy",
  );

  // Right after, the list gives a question to Limited to the default model first. Timed
  // as the read's answer came, so that a slow read makes the time held below shorter.
  expect(await askedFirst(page, LIMITED)).toBe(STANDARD);
  const waitSaidAt = Date.now();

  // A plain question while the wait runs is answered by the default model in Limited's
  // place: without the wait kept, Limited would answer it, as it did the first. It comes
  // a second or two after the fake's refusal, inside the `WAIT_S` seconds.
  const meanwhile = await ask(QUESTION, QUESTION);
  expect([meanwhile.model, meanwhile.answered_by]).toEqual([LIMITED, STANDARD]);
  // A limit that was known before anybody was asked.
  expect(meanwhile.passed_over).toBe("limit");
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Limited, which was at its provider's limit",
  );

  // The list says so too, read again as the menu opens: Limited's row says, before its
  // cost, that its model is at its provider's limit, for "under a minute", a wait said
  // roughly, and that the default model answers for now. The last of what has to come inside
  // the wait: the menu opens a few seconds after the refusal, and a list read once the
  // wait was over would say the cost alone, and the test would fail. The full stop is a
  // screen reader's alone.
  await picker.button.click();
  const row = picker.row("Limited");
  await expect(row).toHaveAccessibleName("Limited");
  await expect(row).toHaveAccessibleDescription(
    "At its provider's limit for under a minute: Fake model answers for now. 1 credit a token",
  );
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();

  // The wait ends by itself: the list says Limited again, `WAIT_S - 5` seconds or more
  // after it first said the default model, as the first test holds the wait's least,
  // and within `WAIT_S + 5` seconds of it: the wait, and five for a slow machine. The
  // looks end then, however long the question and the row above took: a wait kept much
  // longer than the fake named fails the test. Each read is timed as it is sent: a slow
  // read makes the least time held shorter than the server's, never longer (worked out).
  const readings: { at: number; first: string | null }[] = [];
  const looksEndAt = waitSaidAt + (WAIT_S + 5) * 1000;
  await expect
    .poll(
      async () => {
        const at = Date.now();
        const first = await askedFirst(page, LIMITED);
        readings.push({ at, first });
        return first;
      },
      {
        message: `the list kept giving a question to ${LIMITED} to another model first`,
        // Never 0, which would be no limit of the looks' own.
        timeout: Math.max(1, looksEndAt - Date.now()),
      },
    )
    .toBe(LIMITED);
  const back = readings.find(({ first }) => first === LIMITED);
  if (back === undefined) {
    throw new Error("the list never said Limited again");
  }
  expect(back.at - waitSaidAt).toBeGreaterThanOrEqual((WAIT_S - 5) * 1000);

  // A plain question is then answered by Limited itself.
  const after = await ask(QUESTION, QUESTION);
  expect([after.model, after.answered_by]).toEqual([LIMITED, LIMITED]);
  await expect(figuresOf(page).last()).toHaveText("answered by Limited");
});
