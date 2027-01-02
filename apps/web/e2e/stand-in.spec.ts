// A model whose server can't answer is answered for by one that it names to stand in for
// it (ADR 0028), and the page says under the answer which model wrote it (revision "a
// turn says which model answered, and the page says so"), and why, while the answer arrives
// and after (revision "a turn says why its model didn't answer, and the page says so from
// the stand-in's first piece on"). Two servers that can't: one
// that refuses the connection, whose model is never ready and is passed over without
// being asked, and one that takes the question and doesn't begin its answer, whose model
// is given the seconds its provider states to begin (`begins_within_seconds`, revision
// "a model is asked once more, and a server says how long it may take to begin") before
// the model that stands in is asked. What only the whole stack shows: real servers that
// do so, the model that stands in asked through the real walk, a turn's record that names
// the one that answered and says why, with the moments of the server's clock, its stream
// that says both while it is written, through the proxy, the line under the box
// of the model that answers on the page, whichever a turn asked, and the same after a
// reload. The rule's variants are the API's tests
// (apps/api/tests/test_turns_stand_ins_api.py, test_catalog.py) and the component tests'
// (lib/chat/figures.test.ts, lib/chat/context.test.ts,
// components/chat/answered-by.test.tsx).
//
// The second test needs its model to itself: "stuck", the fake under a name of its own
// on its server, which the default model stands in for (deploy/e2e/config/models.toml),
// and which no other test asks. Each run of it is two answers, a failed call and an
// answer in its model's breaker, which doesn't open on them, one run after another,
// whether or not a run was cut off, so long as the model answered its plain questions
// (worked out: ADR 0017, revision "servers that fail are tested here too"); but two runs
// side by side are a breaker's calls in another order, which it is not written for, so
// a repeat of it runs one at a time:
// `make e2e args="stand-in --repeat-each 5 --workers 1"`.
import { expect, test } from "./chat";
import { figuresOf, pickerOf, untilAskedFirstItself } from "./models";
import { lastTurn } from "./turns";

/** The window of the model that answers on the page, the stack's default one, which nobody
 * changes in the first test (deploy/e2e/config/models.toml), as the page words it. */
const WINDOW = "8,192";

/** The stack's model whose server is given 3 seconds to begin an answer, under a name of
 * its own on the fake's server, which the default model stands in for. */
const STUCK = "stuck";

/** A question Stuck answers itself, and the conversation's first, which its title's
 * request quotes. */
const PLAIN = "Name a bike part.";

/** The question the fake holds back its answer to for 30 seconds under Stuck's name on
 * its server alone: the default model, asked it under its own, answers at once. */
const HELD = "[[only: fake-stuck]] [[delay: 30]] Name another bike part.";

/** The least time from the turn's start to its first word, by the server's clock. Stuck's
 * server is given 3 seconds by the model client's own clock, which isn't the one the two
 * moments are taken by: less than this, and the model wasn't given its seconds, or wasn't
 * asked first. */
const GIVEN_AT_LEAST_MS = 2_500;

/** The most: the 3 seconds, and ten for a slow machine. Past it, the server was given
 * longer than its provider states. */
const GIVEN_AT_MOST_MS = 13_000;

/** What the line under an answer says, last, of one that the default model wrote in the
 * place of Away, whose server isn't there. */
const IN_PLACE_OF_AWAY =
  "answered by Fake model in place of Away, which couldn't be reached";

test("an answer written in the place of a model whose server isn't there says which model wrote it and why, and the line under the box is of the model that answers on the page, also after a reload", async ({
  chat,
  page,
}) => {
  // The stack's "away" is a model on a server that refuses every connection, which
  // names the fake under the default name to stand in for it. This test was written
  // before the page could choose a model (e2e/picker.spec.ts, which chooses "away"
  // there), so the first request for an answer is given it on its way out. The
  // requests after that go as the page made them.
  let toTheModelAway = true;
  await page.route("**/api/conversations/*/turns", async (route) => {
    const request = route.request();
    if (!toTheModelAway || request.method() !== "POST") {
      await route.continue();
      return;
    }
    toTheModelAway = false;
    const asked = JSON.parse(request.postData() ?? "{}") as Record<
      string,
      unknown
    >;
    await route.continue({
      postData: JSON.stringify({ ...asked, model: "away" }),
    });
  });
  const figures = page
    .getByRole("list", { name: "What this answer took" })
    .getByRole("listitem");
  const meter = page.getByRole("meter", { name: "Context" });
  await chat.open();

  await chat.ask("Name a bike part.");

  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();
  // The turn is the model asked's, and its record names the one that wrote the answer.
  const turn = await lastTurn(page);
  expect([turn.model, turn.answered_by]).toEqual(["away", "standard"]);
  expect(turn.context_tokens).not.toBeNull();
  const tokens = new Intl.NumberFormat("en").format(turn.context_tokens ?? 0);
  // Last in the line under the answer, by its title in the models file, and the model
  // asked by its own, with why that one didn't write it, as the record says it. Before
  // it, what the answer cost, at the price of the model asked, by which the API counted
  // the question: a credit a word, on this stack (deploy/e2e/config/plans.toml).
  expect(turn.passed_over).toBe("unreachable");
  expect(turn.credits).toBeGreaterThan(0);
  await expect(figures.last()).toHaveText(IN_PLACE_OF_AWAY);
  const credits = new Intl.NumberFormat("en").format(turn.credits ?? 0);
  await expect(figures.nth(-2)).toHaveText(
    `${credits} credits at the asked model's price`,
  );
  // The model that answers on the page is the default one, since nobody chose: the line is
  // of its window, and not of the 4,096 of the model this turn asked. It counted the
  // figure itself, as the one that stood in, so nothing says "about". What the line says
  // with "away" chosen is e2e/context.spec.ts's.
  await expect(meter).toHaveAttribute(
    "aria-valuetext",
    new RegExp(`^(under 1%|\\d+%) full: ${tokens} of ${WINDOW} tokens$`),
  );
  const took = await figures.allTextContents();
  const full = await meter.getAttribute("aria-valuetext");

  await page.reload();

  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await expect(figures).toHaveText(took);
  await expect(meter).toHaveAttribute("aria-valuetext", full ?? "");
});

test("a model whose server takes a question and doesn't begin its answer is given the seconds its provider states, and the model that stands in for it answers", async ({
  chat,
  page,
}) => {
  test.setTimeout(60_000);
  const picker = pickerOf(page);
  const lines = page.getByRole("list", { name: "What this answer took" });
  await chat.open();
  await picker.button.click();
  await picker.row("Stuck").click();
  await expect(picker.button).toHaveAccessibleName("Model: Stuck");
  await untilAskedFirstItself(page, STUCK);
  /** The answers the conversation has, oldest first: all of the test's questions go in
   * one conversation. */
  const answers: string[] = [];
  /** Ask `question`, wait `within` for its answer, the echo of `echoed`, to be on the
   * page with what it took, and read the turn's record. */
  const ask = async (question: string, echoed: string, within?: number) => {
    await chat.ask(question);
    answers.push(`Echo: ${echoed}`);
    await expect(chat.answers).toHaveText(answers, { timeout: within });
    await chat.answered();
    await expect(lines).toHaveCount(answers.length);
    return lastTurn(page);
  };

  // The control: a plain question, which the model answers itself. Twice, for its
  // breaker's sake: the question held back below is a failed call there, and with two
  // answers before each the breaker doesn't open, over any number of runs of this test
  // whose plain questions the model answered, one at a time, those cut off after the
  // failed call too. With one answer before it, the third run in a row that was cut off
  // there would open the breaker (both worked out from
  // packages/llm/src/actio_llm/breaker.py, and played through it: ADR 0017).
  for (const question of [PLAIN, "Name a second bike part."]) {
    const control = await ask(question, question);
    expect([control.model, control.answered_by]).toEqual([STUCK, STUCK]);
    await expect(figuresOf(page).last()).toHaveText("answered by Stuck");
  }

  // The fake takes the question under Stuck's name and holds its answer back: once the
  // 3 seconds its server is given are over, the default model is asked, and answers. The
  // answer comes after those 3 seconds, so it is waited for longer than Playwright's own
  // look waits, for a slow machine: 15 seconds, half of the 30 the fake holds its answer
  // back under Stuck's name.
  const held = await ask(HELD, "Name another bike part.", 15_000);
  expect([held.model, held.answered_by]).toEqual([STUCK, "standard"]);
  // A server that hasn't begun within its seconds counts as one that can't be reached: the
  // model's client raises the same kind of error for both, and a failed turn says it so
  // too.
  expect(held.passed_over).toBe("model_unavailable");
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Stuck, which couldn't be reached, or was too busy",
  );
  // The turn's record says when it began and when its first word came, both by the
  // server's clock: the first word, the stand-in's, after the seconds Stuck was given.
  expect(held.first_word_at).not.toBeNull();
  const waited =
    Date.parse(held.first_word_at ?? "") - Date.parse(held.started_at);
  expect(waited).toBeGreaterThanOrEqual(GIVEN_AT_LEAST_MS);
  expect(waited).toBeLessThan(GIVEN_AT_MOST_MS);

  // A plain question is answered by Stuck itself again.
  const after = await ask("Name a last bike part.", "Name a last bike part.");
  expect([after.model, after.answered_by]).toEqual([STUCK, STUCK]);
  await expect(figuresOf(page).last()).toHaveText("answered by Stuck");
});

test("which model writes an answer in another's place, and why, is said while the answer arrives, and last in the whole line once it has ended", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  await chat.open();
  await picker.button.click();
  await picker.row("Away").click();
  await expect(picker.button).toHaveAccessibleName("Model: Away");

  // Ten words, a second apart: long enough to look at while they come. Kept to the model
  // that answers, by its name on its server: the one that names conversations would take
  // as long over this one's title.
  await chat.ask(
    "[[only: fake-chat]] [[pace: 1]] one two three four five six seven eight nine ten",
  );

  await expect(figuresOf(page)).toHaveText([IN_PLACE_OF_AWAY]);
  // The answer is being written still, and its last word hasn't come.
  await expect(chat.stop).toBeVisible();
  await expect(chat.answers).not.toContainText("ten");

  await expect(chat.answers).toContainText("ten", { timeout: 20_000 });
  await chat.answered();
  await expect(figuresOf(page)).toHaveText([
    /^(\d\.\d|\d[\d,]*) tokens a second$/,
    /^first word after (\d+ ms|\d\.\d s|\d+ s)$/,
    /^\d[\d,]* credits at the asked model's price$/,
    IN_PLACE_OF_AWAY,
  ]);
});
