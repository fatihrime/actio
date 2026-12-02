// A model that keeps failing is asked after the model that stands in for it, for a while,
// and in its place again once that while is over (ADR 0031, the circuit breaker), and the
// picker's row says so meanwhile (ADR 0032, revision "the list says what a question to a
// model would meet now, and the menu's rows say it"). What only the whole stack shows: the
// fake's real 503 under one model's name on its server, while the model that stands in
// for it, asked the same question under its own, answers; the breaker kept in the API's
// process and opened by those failures; a plain question then answered by the stand-in,
// where the model itself answered it before; the line the list of models says of it, in
// the picker's row; and the breaker's wait ending by the real clock, after which the
// model answers itself again, which closes it. The variants are the API's tests
// (packages/llm/tests/test_breaker.py, apps/api/tests/test_turns_breaker_api.py,
// test_catalog.py) and the page's component tests (lib/chat/outcomes.test.ts,
// components/chat/model-picker.test.tsx).
//
// The test needs its model to itself: "frail", the fake under a name of its own on its
// server, which the default model stands in for (deploy/e2e/config/models.toml), and
// which no other test asks. A run that passes leaves the breaker closed, with the answer
// that closed it kept, and a breaker that a run cut off left open is waited out before
// the test begins. But two runs of it side by side count in one breaker, and one's
// opening has the other's plain questions answered by the stand-in: it is not written to
// hold there, so a repeat of it runs one at a time:
// `make e2e args="breaker --repeat-each 5 --workers 1"`.
import { expect, test } from "./chat";
import {
  askedFirst,
  figuresOf,
  pickerOf,
  untilAskedFirstItself,
} from "./models";
import { lastTurn } from "./turns";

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

/** How many failing questions the test asks at the most: half of the 20 calls a breaker
 * keeps (packages/llm/src/actio_llm/breaker.py). With the last ten of them failures,
 * half or more of the calls it keeps have failed, whatever else it kept, and it opens at
 * the tenth at the latest. On a fresh stack the fourth opens it, after the one answer
 * before; after a run that passed, which left an answer kept, the third. On a stack
 * kept running it may have kept other calls, so the test requires no least number. */
const FAILING_AT_MOST = 10;

/** The least time from the list's first word of the stand-in to its first word of the
 * model again, by the test's own clock: the breaker's first wait is 30 seconds, and the
 * first read comes a moment after the opening. Ten seconds are for a slow machine. */
const OPEN_AT_LEAST_MS = 20_000;

/** The most, from the same read: those 30 seconds, and ten for a slow machine. Past it,
 * a breaker that keeps a model last for too long fails the test. */
const BACK_WITHIN_MS = 40_000;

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
    await expect(figuresOf(page).last()).toHaveText(
      "answered by Fake model in place of Frail",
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
  // says, before its cost, that the default model answers for now, as the list says it,
  // read again as the menu opens. The full stop is a screen reader's alone.
  await picker.button.click();
  const row = picker.row("Frail");
  await expect(row).toHaveAccessibleName("Frail");
  await expect(row).toHaveAccessibleDescription(
    "Fake model answers for now. 1 credit a token",
  );
  await page.keyboard.press("Escape");
  await expect(picker.menu).toBeHidden();
  // And a plain question is answered by the default model in Frail's place: the same
  // question that Frail answered itself above. That is the breaker: the fake fails
  // nothing here, and Frail, asked after the default model, isn't asked at all once
  // that one has answered (worked out, from the walk's rule).
  const meanwhile = await ask(PLAIN);
  expect([meanwhile.model, meanwhile.answered_by]).toEqual([FRAIL, STANDARD]);
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Frail",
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
