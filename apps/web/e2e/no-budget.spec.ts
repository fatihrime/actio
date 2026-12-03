// A question that no model has budget left for is refused for now (ADR 0030, revision
// of 2026-11-26), and the page counts the wait down above the box until it is over (ADR
// 0021, revision "a refusal for now is counted down"). What only the whole stack shows:
// a real count in the stack's Valkey, the API's real 429 through the proxy, and a real
// browser that counts its wait down. The count lasts a minute there, between tests too,
// and a test of the picker asks the same model: so the test requires what the count
// guarantees in any state. The question asked right after one it had answered is
// refused, not answered, for nearly the whole minute; a question refused before then,
// for the rest of a minute taken before the test began, is looked at when enough of its
// wait is left, and waited out otherwise, which a stack kept running may have it do for
// the last seconds of an earlier run's minute. The variants are the component tests'
// (components/chat/refused-for-now.test.tsx, lib/chat/outcomes.test.ts).
import type { Response } from "@playwright/test";

import { expect, test } from "./chat";
import { isTurn } from "./turns";

/** The stack's model with a budget of one request a minute
 * (deploy/e2e/config/models.toml). */
const RATIONED = "rationed";

/** A wait with this much of it left is long enough to look at: the notice is still
 * there when the test has read the time left twice and presses "Dismiss". */
const LONG_ENOUGH_S = 10;

/** The least wait of a question asked right after one this test had answered. That
 * question took the minute's one request a moment before, and a request is given back
 * only when the connection to the model's server failed, which an answered one's didn't:
 * so the next waits nearly all of the minute. The turn that took it, its answer and the
 * next question's way to the API take about a second, and a slow machine has ten. */
const NEARLY_A_MINUTE_S = 50;

/** The questions, as far as they are needed: three at the most (below), and one in
 * hand. */
const QUESTIONS = [
  "Name a bike part.",
  "Name another bike part.",
  "And a third one.",
  "And a fourth.",
];

test("a question no model has budget left for is refused for now, and the page counts the wait down", async ({
  chat,
  page,
}) => {
  // This test was written before the page could choose a model (e2e/picker.spec.ts):
  // every request for a turn it makes is given the name of the one with a budget on
  // its way out. Nothing else of a request is changed.
  await page.route("**/api/conversations/*/turns", async (route) => {
    const request = route.request();
    if (request.method() !== "POST") {
      await route.continue();
      return;
    }
    const asked = JSON.parse(request.postData() ?? "{}") as Record<
      string,
      unknown
    >;
    await route.continue({
      postData: JSON.stringify({ ...asked, model: RATIONED }),
    });
  });
  // The notice names the model it refused, by its title in the stack's models file.
  const refused = page.getByText(
    "Rationed can’t take this message right now.",
    {
      exact: true,
    },
  );
  const timer = page.getByRole("timer");
  await chat.open();

  // The model's one request a minute is counted in the stack's Valkey, which keeps the
  // count between tests: a fresh stack has the request, and a stack kept running, or a
  // run that repeats this test, finds it as the last run left it, and a test of the
  // picker that asks it beside this one may take it (e2e/picker.spec.ts). So the test
  // asks until a question is refused with enough of its wait left to look at, and holds
  // what the count guarantees whatever state it began in:
  //
  // - a question that is answered has just taken the minute's request, which stays
  //   taken unless a connection to the fake fails, when a request is given back, and
  //   the bucket goes no lower than empty, so no wait is longer than the minute. So the
  //   next, asked right after it, is refused, not answered, and for nearly the whole
  //   minute, `NEARLY_A_MINUTE_S` at the least. That is the refusal looked at;
  // - a question refused before this test had one answered waits for the rest of a
  //   minute taken before it began, by an earlier run or by the picker's test, and its
  //   wait may be anything up to the minute. With `LONG_ENOUGH_S` or more left, it is the
  //   refusal looked at. With less, its notice goes by itself, and the next is asked: on
  //   a stack kept running, that is the end of an earlier run's minute, waited out.
  //
  // That is three questions at the most: refused for a moment, answered, refused. The
  // minute's request is back once a wait is waited out, so the question after it is
  // answered, or refused for nearly a minute where the picker's test took the request
  // in that moment.
  let question = "";
  let answered = 0;
  /** Whether the question before this one was answered. */
  let afterAnAnswer = false;
  let response: Response | null = null;
  for (const next of QUESTIONS) {
    question = next;
    const turn = page.waitForResponse(isTurn);
    await chat.ask(question);
    const came = await turn;
    if (afterAnAnswer) {
      expect(
        came.status(),
        "a question asked right after one that was answered, in the minute of its one request",
      ).toBe(429);
      expect(
        Number(came.headers()["retry-after"]),
        "the wait of a question asked right after one that was answered",
      ).toBeGreaterThanOrEqual(NEARLY_A_MINUTE_S);
    }
    if (came.status() === 200) {
      answered += 1;
      afterAnAnswer = true;
      await expect(chat.answers).toHaveCount(answered);
      await expect(chat.answers.last()).toHaveText(`Echo: ${question}`);
      await chat.answered();
      continue;
    }
    expect(came.status()).toBe(429);
    const seconds = Number(came.headers()["retry-after"]);
    if (seconds >= LONG_ENOUGH_S) {
      response = came;
      break;
    }
    await expect(refused).toBeVisible();
    await expect(refused).toBeHidden({ timeout: (seconds + 5) * 1000 });
  }
  if (response === null) {
    throw new Error("no question was refused with enough of its wait left");
  }

  // The refusal itself: how long to wait, in whole seconds, and the model asked.
  const header = response.headers()["retry-after"] ?? "";
  expect(header).toMatch(/^\d+$/);
  const wait = Number(header);
  expect(wait).toBeLessThanOrEqual(60);
  expect(await response.json()).toMatchObject({
    retry_after: wait,
    model: RATIONED,
  });

  // The page's words, with the time left. The stack offers many models, so the picker
  // is on the page, and the sentence says, after the timer, that another can be chosen.
  await expect(refused).toBeVisible();
  await expect(timer).toHaveText(/^in (1 minute|\d{1,2} seconds)$/);
  await expect(timer.locator("xpath=..")).toHaveText(
    /^This installation has reached a limit of its models’ providers\. Try again in (1 minute|\d{1,2} seconds), or choose another model\.$/,
  );
  // The question was never asked: it is back in the box, and can be sent again at once.
  await expect(chat.box).toHaveValue(question);
  await expect(chat.send).toBeEnabled();
  await expect(chat.questions).toHaveCount(answered);
  await expect(chat.answers).toHaveCount(answered);

  // The time left goes down: the page looks at the clock every second.
  const reading = (await timer.textContent()) ?? "";
  await expect(timer).not.toHaveText(reading);
  await expect(timer).toHaveText(/^in \d{1,2} seconds$/);

  // Dismiss takes it away, and the keyboard goes to the question in the box.
  await page.getByRole("button", { name: "Dismiss" }).click();
  await expect(refused).toBeHidden();
  await expect(timer).toHaveCount(0);
  await expect(chat.box).toBeFocused();
  await expect(chat.box).toHaveValue(question);
});
