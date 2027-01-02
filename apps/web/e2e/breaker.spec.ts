// A model that keeps failing is asked after the model that stands in for it, for a while,
// and in its place again once that while is over (ADR 0031, the circuit breaker), and the
// picker's row says so meanwhile (ADR 0032, revision "the list says what a question to a
// model would meet now, and the menu's rows say it"). A model that nothing stands in for
// is given its questions all the same, also while its breaker is open: its row says
// meanwhile that it keeps failing, a failure changes nothing, and its own answer closes
// the breaker (ADR 0031, rule 3). What only the whole stack shows: the fake's real 503
// under one model's name on its server, while the model that stands in for it, asked the
// same question under its own, answers; the breaker kept in the API's process and opened
// by those failures; a plain question then answered by the stand-in, where the model
// itself answered it before; the line the list of models says of it, in the picker's
// row; and the breaker's wait ending by the real clock, after which the model answers
// itself again, which closes it. And of a model alone in its chain: its failing
// questions given to it while its breaker is open, "Keeps failing" in its row, and its
// own answer closing the breaker before the wait could have ended by itself. The
// variants are the API's tests (packages/llm/tests/test_breaker.py,
// apps/api/tests/test_turns_breaker_api.py, test_catalog.py) and the page's component
// tests (lib/chat/outcomes.test.ts, components/chat/model-picker.test.tsx).
//
// Each test needs its model to itself, which no other test asks
// (deploy/e2e/config/models.toml): the first "frail", the fake under a name of its own on
// its server, which the default model stands in for; the second "lone", the fake under a
// name of its own there, which nothing stands in for. A run that passes leaves its
// model's breaker closed, with the answer that closed it kept. A breaker that a run of
// the first test cut off left open is waited out before that test begins. The second
// waits for nothing: its first question, a plain one, is given to its model whether or
// not the breaker is open, and the answer closes it. But two runs of one test side by
// side count in one breaker: one's opening has the other's plain questions answered by
// the stand-in, or one's answer closes the breaker that the other opened. They are not
// written to hold there, so a repeat of them runs one at a time:
// `make e2e args="breaker --repeat-each 5 --workers 1"`.
import { expect, test } from "./chat";
import {
  askedFirst,
  figuresOf,
  meets,
  pickerOf,
  untilAskedFirstItself,
} from "./models";
import { isTurn, lastTurn, unansweredTurn } from "./turns";

/** The stack's model whose breaker the test opens. */
const FRAIL = "frail";

/** The model that stands in for it, the stack's default one. */
const STANDARD = "standard";

/** A question the model answers itself. */
const PLAIN = "Name a bike part.";

/** The same question, which the fake fails under Frail's name on its server alone, with
 * a 503, which the walk doesn't ask again: so each is one failed call in the breaker,
 * and the default model, asked it under its own name, answers it. */
const FAILING = `[[only: fake-frail]] [[fail: 503]] ${PLAIN}`;

/** What the fake answers to either, whoever answers. */
const ECHO = `Echo: ${PLAIN}`;

/** How many failing questions each test asks at the most before its model's breaker
 * opens: half of the 20 calls a breaker keeps (packages/llm/src/actio_llm/breaker.py).
 * With the last ten of them failures, half or more of the calls it keeps have failed,
 * whatever else it kept, and it opens at the tenth at the latest. On a fresh stack the
 * fourth opens it, after the one answer before; after a run that passed in the half hour
 * before, whose last answer it still keeps, the third. On a stack kept running it may
 * have kept other calls, so the test requires no least number. */
const FAILING_AT_MOST = 10;

/** The least time from the list's first word of the stand-in to its first word of the
 * model again, by the test's own clock: the breaker's first wait is 30 seconds, and the
 * first read comes a moment after the opening. Ten seconds are for a slow machine. */
const OPEN_AT_LEAST_MS = 20_000;

/** The most, from the same read: those 30 seconds, and ten for a slow machine. Past it,
 * a breaker that keeps a model last for too long fails the test. */
const BACK_WITHIN_MS = 40_000;

/** The stack's model that nothing stands in for, whose breaker the second test opens. */
const LONE = "lone";

/** The plain question, which the fake fails with a 503 whatever name it is asked under.
 * Lone is its chain's only model, so no other model is asked it, and the walk doesn't
 * ask a 503 again: each is one failed call in Lone's breaker. */
const FAILING_LONE = `[[fail: 503]] ${PLAIN}`;

/** The most time from the moment the failing question that opened Lone's breaker was
 * sent, by the test's clock, to the answer of the read of the list that says, after
 * Lone's own answer, that it no longer keeps failing. The read of the list before that
 * question said that Lone wasn't failing, so the breaker opened after that moment, for
 * its first wait of 30 seconds: within 20, the wait can't have ended by itself, and the
 * answer closed the breaker. Ten seconds to spare: the wait is counted by the server's
 * clock, from the moment that question ended there. What the test holds of the breaker
 * while it is open is held to the same time: past it, the wait may have ended, and a
 * list or a row that no longer says "failing" would tell nothing of the breaker. */
const CLOSED_WITHIN_MS = 20_000;

test("a model whose questions keep failing is asked after the model that stands in for it until its breaker's wait is over, its row says so meanwhile, and then it answers itself again", async ({
  chat,
  page,
}) => {
  test.setTimeout(180_000);
  const picker = pickerOf(page);
  const lines = page.getByRole("list", { name: "What this answer took" });
  /** The answers the conversation has, oldest first: all of the test's questions go in
   * one conversation, whose first question is a plain one, quoted by its title's
   * request. */
  const answers: string[] = [];
  /** Ask `question`, wait until its answer is on the page with what it took, and read
   * the turn's record. */
  const ask = async (question: string) => {
    await chat.ask(question);
    answers.push(ECHO);
    await expect(chat.answers).toHaveText(answers);
    await chat.answered();
    await expect(lines).toHaveCount(answers.length);
    return lastTurn(page);
  };
  await chat.open();
  await picker.button.click();
  await picker.row("Frail").click();
  await expect(picker.button).toHaveAccessibleName("Model: Frail");
  await untilAskedFirstItself(page, FRAIL);

  // The control: a plain question, which the model answers itself.
  const control = await ask(PLAIN);
  expect([control.model, control.answered_by]).toEqual([FRAIL, FRAIL]);
  await expect(figuresOf(page).last()).toHaveText("answered by Frail");

  // Questions the fake fails under Frail's name alone, each answered by the default
  // model in its place, until the list says that a question to Frail is given to the
  // default model first: its breaker has opened.
  let openedAt: number | undefined;
  for (
    let tries = 0;
    tries < FAILING_AT_MOST && openedAt === undefined;
    tries++
  ) {
    const failed = await ask(FAILING);
    expect([failed.model, failed.answered_by]).toEqual([FRAIL, STANDARD]);
    expect(failed.passed_over).toBe("model_unavailable");
    await expect(figuresOf(page).last()).toHaveText(
      "answered by Fake model in place of Frail, which couldn't be reached, or was too busy",
    );
    if ((await askedFirst(page, FRAIL)) === STANDARD) {
      openedAt = Date.now();
    }
  }
  if (openedAt === undefined) {
    throw new Error(
      `${String(FAILING_AT_MOST)} failures, and the list still gives a question to ${FRAIL} to ${FRAIL} first`,
    );
  }

  // While it is open, which is 30 seconds, and what follows takes a few: Frail's row
  // says, before its cost, that it keeps failing and that the default model answers for
  // now, as the list says it, read again as the menu opens. The full stop is a screen
  // reader's alone.
  await picker.button.click();
  const row = picker.row("Frail");
  await expect(row).toHaveAccessibleName("Frail");
  await expect(row).toHaveAccessibleDescription(
    "Keeps failing: Fake model answers for now. 1 credit a token",
  );
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();
  // And a plain question is answered by the default model in Frail's place: the same
  // question that Frail answered itself above. That is the breaker: the fake fails
  // nothing here, and Frail, asked after the default model, isn't asked at all once
  // that one has answered (worked out, from the walk's rule).
  const meanwhile = await ask(PLAIN);
  expect([meanwhile.model, meanwhile.answered_by]).toEqual([FRAIL, STANDARD]);
  expect(meanwhile.passed_over).toBe("failing");
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Frail, which kept failing",
  );

  // The wait ends by itself: the list says Frail again, no sooner than `OPEN_AT_LEAST_MS`
  // after it first said the default model, and no later than `BACK_WITHIN_MS` after it:
  // the looks end then, however long the row and the question above took. Each read
  // below is timed as it is sent, and the one above as its answer came: a slow read
  // makes the least time held shorter than the server's, never longer (worked out).
  const readings: { at: number; first: string | null }[] = [];
  const looksEndAt = openedAt + BACK_WITHIN_MS;
  await expect
    .poll(
      async () => {
        const at = Date.now();
        const first = await askedFirst(page, FRAIL);
        readings.push({ at, first });
        return first;
      },
      {
        message: `the list kept giving a question to ${FRAIL} to another model first`,
        // Never 0, which would be no limit of the looks' own.
        timeout: Math.max(1, looksEndAt - Date.now()),
      },
    )
    .toBe(FRAIL);
  const back = readings.find(({ first }) => first === FRAIL);
  if (back === undefined) {
    throw new Error("the list never said Frail again");
  }
  expect(back.at - openedAt).toBeGreaterThanOrEqual(OPEN_AT_LEAST_MS);

  // A plain question is answered by Frail itself, and the list still says Frail after
  // it: the answer closed the breaker. Its row says its cost alone.
  const after = await ask(PLAIN);
  expect([after.model, after.answered_by]).toEqual([FRAIL, FRAIL]);
  await expect(figuresOf(page).last()).toHaveText("answered by Frail");
  expect(await askedFirst(page, FRAIL)).toBe(FRAIL);
  await picker.button.click();
  await expect(picker.row("Frail")).toHaveAccessibleDescription(
    "1 credit a token",
  );
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();
});

test("a model that nothing stands in for is given its questions while its breaker is open, its row says that it keeps failing, a failure then changes nothing, and its own answer closes the breaker", async ({
  chat,
  page,
}) => {
  // Eleven failing questions at the most, two answers and four looks at the menu. On a
  // machine busy with other work the page's first load took 4.5 s and each failing
  // question 2 to 6 s, and the test ran out of Playwright's own 30 with five of them
  // asked. At the slowest of that, eleven and the rest are about 80 seconds: so the
  // first test's 180.
  test.setTimeout(180_000);
  const picker = pickerOf(page);
  const row = picker.row("Lone");
  const lines = page.getByRole("list", { name: "What this answer took" });
  const failed = page.getByText(/can't be reached, or is too busy/);
  /** The answers the conversation has, oldest first: all of the test's questions go in
   * one conversation, whose first question is a plain one, quoted by its title's
   * request. A failing question adds none. */
  const answers: string[] = [];
  /** The turns that got no answer, by their ids, oldest first. */
  const unanswered: string[] = [];
  /** Ask the plain question, wait until its answer is on the page with what it took,
   * and read the turn's record. */
  const ask = async () => {
    const turn = page.waitForResponse(isTurn);
    await chat.ask(PLAIN);
    expect((await turn).status()).toBe(200);
    answers.push(ECHO);
    await expect(chat.answers).toHaveText(answers);
    await chat.answered();
    await expect(lines).toHaveCount(answers.length);
    return lastTurn(page);
  };
  /** Ask the failing question, and hold that its turn failed and left no answer: the
   * turn's record is a new one, since the page's notice says the same of every failed
   * turn. Says when the question was sent, by the test's clock, taken right before. */
  const fail = async (): Promise<number> => {
    const turn = page.waitForResponse(isTurn);
    const sentAt = Date.now();
    await chat.ask(FAILING_LONE);
    // A breaker refuses nothing: the question is taken, and its turn fails.
    expect((await turn).status()).toBe(200);
    await chat.answered();
    await expect(failed).toBeVisible();
    await expect(chat.answers).toHaveText(answers);
    const record = await unansweredTurn(page);
    expect(unanswered).not.toContain(record.id);
    unanswered.push(record.id);
    expect(record).toMatchObject({
      model: LONE,
      answered_by: null,
      status: "failed",
      error: "model_unavailable",
    });
    return sentAt;
  };
  /** Fail a run too slow to tell anything of the open breaker, saying so: one in which
   * `CLOSED_WITHIN_MS` have passed since `openedAt`, when the question that opened it
   * was sent, so that its wait may have ended by itself. */
  const inTime = (openedAt: number) => {
    const after = Date.now() - openedAt;
    expect(
      after,
      `${String(after)} ms after the question that opened ${LONE}'s breaker was sent: too slow a run to tell what its open breaker does, whose wait may have ended by itself`,
    ).toBeLessThanOrEqual(CLOSED_WITHIN_MS);
  };
  await chat.open();
  await picker.button.click();
  await row.click();
  await expect(picker.button).toHaveAccessibleName("Model: Lone");

  // The control: a plain question, which the model answers itself. Nothing is waited for
  // before it: the list gives a question to Lone to Lone first also while its breaker is
  // open, as one look says, and an answer closes a breaker that a run cut off left open.
  // So what the list and the row say from here on is this run's doing. (The look fails
  // at once on a stack whose fake isn't started to serve Lone's name: the page sends no
  // question to a model that isn't ready, and the test would wait for one to its end.)
  expect((await meets(page, LONE)).asked_first).toBe(LONE);
  const control = await ask();
  expect([control.model, control.answered_by]).toEqual([LONE, LONE]);
  await expect(figuresOf(page).last()).toHaveText("answered by Lone");
  expect(await meets(page, LONE)).toEqual({
    asked_first: LONE,
    failing: false,
  });
  await picker.button.click();
  await expect(row).toHaveAccessibleName("Lone");
  await expect(row).toHaveAccessibleDescription("1 credit a token");
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();

  // Failing questions, each given to Lone all the same and failed, until the list says
  // that Lone keeps failing: its breaker has opened. The read of the list before each
  // said that it didn't, the control's for the first: so the breaker opened after the
  // question that opened it was sent.
  let openedAt: number | undefined;
  for (
    let tries = 0;
    tries < FAILING_AT_MOST && openedAt === undefined;
    tries++
  ) {
    const sentAt = await fail();
    const said = await meets(page, LONE);
    expect(said.asked_first).toBe(LONE);
    if (said.failing) {
      openedAt = sentAt;
    }
  }
  if (openedAt === undefined) {
    throw new Error(
      `${String(FAILING_AT_MOST)} failures, and the list still says that ${LONE} isn't failing`,
    );
  }

  // While it is open, which is 30 seconds, and what follows takes a few: Lone's row
  // says, before its cost, that it keeps failing, as the list says it, read again as the
  // menu opens. The full stop is a screen reader's alone. The menu is opened in time:
  // the row is then given 5 seconds to say it, which end before the wait does.
  inTime(openedAt);
  await picker.button.click();
  await expect(row).toHaveAccessibleName("Lone");
  await expect(row).toHaveAccessibleDescription(
    "Keeps failing. 1 credit a token",
  );
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();

  // A failure while it is open changes nothing (ADR 0031, rule 3): the question is given
  // to Lone all the same, and fails as the ones before it did, and the breaker stays
  // open, as the list says in time: read later, a list that no longer says "failing"
  // would be the wait's end, and not that failure's doing.
  await fail();
  const still = await meets(page, LONE);
  inTime(openedAt);
  expect(still).toEqual({ asked_first: LONE, failing: true });

  // An answer closes it: a plain question, given to Lone with its breaker open, is
  // answered by Lone itself, and the list read right after says that it no longer keeps
  // failing, `CLOSED_WITHIN_MS` at the most after the question that opened the breaker
  // was sent, well before the breaker's wait could have ended by itself. A run slower
  // than that can't tell the two apart, and fails saying so.
  const after = await ask();
  expect([after.model, after.answered_by]).toEqual([LONE, LONE]);
  await expect(figuresOf(page).last()).toHaveText("answered by Lone");
  const closed = await meets(page, LONE);
  const readAfter = Date.now() - openedAt;
  expect(closed.asked_first).toBe(LONE);
  expect(
    closed.failing,
    `the list still says that ${LONE} keeps failing after its own answer`,
  ).toBe(false);
  expect(
    readAfter,
    `the list said that ${LONE} no longer keeps failing ${String(readAfter)} ms after the question that opened its breaker was sent: too slow a run to tell whether the answer closed the breaker or its wait ended by itself`,
  ).toBeLessThanOrEqual(CLOSED_WITHIN_MS);
  // Its row says its cost alone.
  await picker.button.click();
  await expect(row).toHaveAccessibleDescription("1 credit a token");
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();
});
