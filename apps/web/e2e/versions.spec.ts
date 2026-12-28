// The versions of a message, and the way between them (ADR 0091), through the whole
// stack, in the ways the page makes them: a question that takes the place of one that got
// no answer, and "Try again" under an answer, one that was stopped with words kept and a
// good one (ADR 0092). What only the stack or a real browser shows: that the server keeps
// which version is shown, also over a reload; that an answer just written says its versions
// by its own stream's word; that a question left at the end by a try that wrote nothing
// says the answer it has, as the server knows it, and leads back to it; and that what was
// pressed stays where it was in the window, at every frame, though the message above it
// became longer or shorter. The cases of a press, of its failures and of when none can be
// made are components/chat/versions.test.tsx's and components/chat/try-again.test.tsx's,
// and the rules of the place, with sizes made up, components/chat/follow.test.tsx's.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

/** The control under a question that has versions. */
function ofTheQuestion(page: Page): Locator {
  return page.getByRole("group", { name: "Versions of this question" });
}

/** The control under an answer that has versions. */
function ofTheAnswer(page: Page): Locator {
  return page.getByRole("group", { name: "Versions of this answer" });
}

function previous(control: Locator): Locator {
  return control.getByRole("button", { name: "Previous version" });
}

function next(control: Locator): Locator {
  return control.getByRole("button", { name: "Next version" });
}

/** What the page says under an answer, or a question, that was stopped. */
function stopped(page: Page): Locator {
  return page.getByText("This answer was stopped before it was finished.");
}

/** The page's ways to ask for another answer: never more than one. */
function tryAgain(page: Page): Locator {
  return page.getByRole("button", { name: "Try again" });
}

test("a question that takes another's place is the second of two, and the server keeps which of them is shown", async ({
  chat,
  page,
}) => {
  await chat.open();
  // The model waits five seconds before it writes: the stop reaches its turn first. Kept
  // to the model asked, by its name on its server: the one that names conversations reads
  // the first question of the branch that is shown, which is this one again below.
  const first = "[[only: fake-chat]] [[delay: 5]] Which tyre fits?";
  await chat.ask(first);
  // The conversation has its address once its answer's stream has begun: the server has
  // the question.
  await expect(page).toHaveURL(/\/c\//);
  await chat.stop.click();
  await expect(stopped(page)).toBeVisible();
  await expect(chat.answers).toHaveCount(0);
  await expect(ofTheQuestion(page)).toHaveCount(0);

  const second = "Which tyre fits the Tern 3?";
  await chat.ask(second);

  await expect(ofTheQuestion(page)).toContainText("2 of 2");
  await expect(chat.answers).toHaveText(`Echo: ${second}`);
  await chat.answered();
  await expect(next(ofTheQuestion(page))).toBeDisabled();

  await previous(ofTheQuestion(page)).click();

  // The first question, with how its turn ended, and no answer.
  await expect(chat.questions).toHaveText([first]);
  await expect(ofTheQuestion(page)).toContainText("1 of 2");
  await expect(stopped(page)).toBeVisible();
  await expect(chat.answers).toHaveCount(0);
  // Nothing comes before it: the keyboard is on the way that is left.
  await expect(previous(ofTheQuestion(page))).toBeDisabled();
  await expect(next(ofTheQuestion(page))).toBeFocused();
  await expect(chat.box).toHaveValue("");

  // The server shows it now, not the page alone.
  await page.reload();
  await expect(chat.questions).toHaveText([first]);
  await expect(ofTheQuestion(page)).toContainText("1 of 2");

  await next(ofTheQuestion(page)).click();

  await expect(chat.questions).toHaveText([second]);
  await expect(chat.answers).toHaveText(`Echo: ${second}`);
  await expect(ofTheQuestion(page)).toContainText("2 of 2");
  await expect(stopped(page)).toBeHidden();

  await page.reload();
  await expect(chat.questions).toHaveText([second]);
  await expect(chat.answers).toHaveText(`Echo: ${second}`);
  await expect(ofTheQuestion(page)).toContainText("2 of 2");
});

/** In the page: from now on, note at each of its changes whether the answer has the list
 * of what it took under it, and whether it has the control of its versions, each pair
 * once in a row. */
function watchWhatIsSaid(): void {
  const seen: { took: boolean; versions: boolean }[] = [];
  Reflect.set(window, "saidOfTheAnswer", seen);
  const look = () => {
    const now = {
      took:
        document.querySelector('[aria-label="What this answer took"]') !== null,
      versions:
        document.querySelector('[aria-label="Versions of this answer"]') !==
        null,
    };
    const last = seen.at(-1);
    if (last?.took !== now.took || last.versions !== now.versions) {
      seen.push(now);
    }
  };
  look();
  new MutationObserver(look).observe(document.body, {
    childList: true,
    subtree: true,
  });
}

test("an answer asked for again is the second of two once it has ended, by its stream's word, and the stopped one is a press away", async ({
  chat,
  page,
}) => {
  await chat.open();
  const words =
    "one two three four five six seven eight nine ten eleven twelve";
  // A word every 0.4 s: each look below, at the answer's first words and for the Stop
  // and the watcher that follow it, has seconds before the answer's last word, also where
  // an assertion looks again only after a second.
  await chat.ask(`[[pace: 0.4]] ${words}`);
  await expect(chat.answers).toContainText("Echo: one two");
  await chat.stop.click();
  await expect(stopped(page)).toBeVisible();
  const kept = await chat.answers.innerText();
  expect(kept).not.toContain("twelve");
  await expect(ofTheAnswer(page)).toHaveCount(0);

  await tryAgain(page).click();

  // The new answer stands where the stopped one stood, and arrives.
  await expect(stopped(page)).toBeHidden();
  await expect(chat.stop).toBeVisible();
  await expect(chat.answers).toContainText("Echo: one");
  await page.evaluate(watchWhatIsSaid);
  await expect(chat.answers).toHaveText(`Echo: ${words}`);
  await chat.answered();

  await expect(ofTheAnswer(page)).toContainText("2 of 2");
  await expect(next(ofTheAnswer(page))).toBeDisabled();
  // Nothing of it while the answer arrived, and then with what the answer took, in one
  // change of the page.
  expect(
    await page.evaluate(
      () => Reflect.get(window, "saidOfTheAnswer") as unknown,
    ),
  ).toEqual([
    { took: false, versions: false },
    { took: true, versions: true },
  ]);

  await previous(ofTheAnswer(page)).click();

  await expect(chat.answers).toHaveText(kept);
  await expect(ofTheAnswer(page)).toContainText("1 of 2");
  await expect(stopped(page)).toBeVisible();
  await expect(next(ofTheAnswer(page))).toBeFocused();

  await next(ofTheAnswer(page)).click();

  await expect(chat.answers).toHaveText(`Echo: ${words}`);
  await expect(stopped(page)).toBeHidden();
});

test("another answer to a good one is the second of two, the first a press away, each asked again from under it, and the server keeps which is shown", async ({
  chat,
  page,
}) => {
  await chat.open();
  const question = "Which tyre fits the Tern 3?";
  await chat.ask(question);
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await chat.answered();
  await expect(tryAgain(page)).toHaveCount(1);
  await expect(ofTheAnswer(page)).toHaveCount(0);
  // The two answers say the same, as the fake writes them: each is told by its id.
  const shown = () => chat.answers.getAttribute("data-message-id");
  const first = await shown();

  await tryAgain(page).click();

  await expect(ofTheAnswer(page)).toContainText("2 of 2");
  await expect(chat.box).toBeFocused();
  await expect(chat.questions).toHaveText([question]);
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  expect(await shown()).not.toBe(first);
  await expect(tryAgain(page)).toHaveCount(1);

  await previous(ofTheAnswer(page)).click();

  await expect(ofTheAnswer(page)).toContainText("1 of 2");
  expect(await shown()).toBe(first);
  // The last message of its branch, as the other was of its own: under it the one way to
  // ask again, below the control of its versions.
  await expect(tryAgain(page)).toHaveCount(1);
  const control = await ofTheAnswer(page).boundingBox();
  const again = await tryAgain(page).boundingBox();
  expect(again?.y).toBeGreaterThanOrEqual(
    (control?.y ?? NaN) + (control?.height ?? NaN),
  );

  await page.reload();

  await expect(ofTheAnswer(page)).toContainText("1 of 2");
  expect(await shown()).toBe(first);
  await expect(tryAgain(page)).toHaveCount(1);
});

test("another answer stopped before its first word leaves the question at the end, with the way back to the answer it had, also after a reload", async ({
  chat,
  page,
}) => {
  await chat.open();
  // The model waits five seconds before it writes, each time it is asked: the stop below
  // reaches the second turn first. Kept to the model asked, as in the first test.
  const question = "Which tyre fits?";
  await chat.ask(`[[only: fake-chat]] [[delay: 5]] ${question}`);
  await expect(chat.answers).toHaveText(`Echo: ${question}`, {
    timeout: 20_000,
  });
  await chat.answered();
  const back = page.getByRole("button", { name: "Earlier answer" });
  await expect(back).toHaveCount(0);

  await tryAgain(page).click();
  await chat.stop.click();

  await expect(stopped(page)).toBeVisible();
  await expect(chat.answers).toHaveCount(0);
  await expect(tryAgain(page)).toBeVisible();
  await expect(back).toBeVisible();

  // By the server's word, and not the page's memory of the answer.
  await page.reload();
  await expect(stopped(page)).toBeVisible();
  await expect(chat.questions).toHaveCount(1);
  await expect(chat.answers).toHaveCount(0);
  await expect(tryAgain(page)).toBeVisible();

  await back.click();

  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await expect(stopped(page)).toBeHidden();
  await expect(back).toHaveCount(0);
  await expect(tryAgain(page)).toHaveCount(1);
  // The question has one answer, and so no control to go on to: the keyboard is on the
  // box.
  await expect(ofTheAnswer(page)).toHaveCount(0);
  await expect(chat.box).toBeFocused();

  // The server shows it again, not the page alone.
  await page.reload();
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await expect(tryAgain(page)).toHaveCount(1);
});

/** Lines enough to fill the window, in a question and in the answer that echoes it. */
const FILLER = Array.from(
  { length: 40 },
  (_, line) => `Line ${String(line + 1)} of forty.`,
).join("\n\n");

/** Three wordings of one question: a line, a dozen lines, and a line. */
const WORDINGS = [
  "Which tyre?",
  Array.from(
    { length: 12 },
    (_, line) => `Which tyre, in line ${String(line + 1)}?`,
  ).join("\n"),
  "Which tyre fits?",
];

/** Make a conversation whose second question was asked in each of `WORDINGS`, with more
 * than a window of messages before it, and after each of them, and hand back its id. The
 * last wording's branch is the one shown. It is made through the API, from the page's own
 * session, with what the page posts for a question (lib/chat/turns.ts): the page has no
 * way yet to ask an answered question in other words. */
async function askedInThreeWordings(chat: Chat): Promise<string> {
  await chat.open();
  await expect(chat.box).toBeVisible(); // the page has its session
  return chat.page.evaluate(
    async ({ filler, wordings }) => {
      const conversation = crypto.randomUUID();
      const ask = async (text: string, parent: string | null) => {
        const response = await fetch(
          `/api/conversations/${conversation}/turns`,
          {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              message: {
                id: crypto.randomUUID(),
                parts: [{ type: "text", text }],
              },
              parent_id: parent,
              thinking: false,
            }),
          },
        );
        // Read to its end: the turn is over then. The answer's id is in its first event.
        const stream = await response.text();
        const answer = /"type":"start","messageId":"([^"]+)"/.exec(stream)?.[1];
        if (!response.ok || answer === undefined) {
          throw new Error(
            `A turn was refused (${String(response.status)}): ${stream}`,
          );
        }
        return answer;
      };
      const before = await ask(filler, null);
      for (const wording of wordings) {
        await ask(filler, await ask(wording, before));
      }
      return conversation;
    },
    { filler: FILLER, wordings: WORDINGS },
  );
}

/** In the page: from now on, note at the start of each frame how far the control under
 * the question is below the top edge of what scrolls, in pixels. */
function watchTheControl(): void {
  const seen: number[] = [];
  Reflect.set(window, "controlAt", seen);
  const look = () => {
    const control = document.querySelector(
      '[aria-label="Versions of this question"]',
    );
    const scroller = document.querySelector('[role="log"]')?.parentElement;
    if (control !== null && scroller !== null && scroller !== undefined) {
      seen.push(
        control.getBoundingClientRect().top -
          scroller.getBoundingClientRect().top,
      );
    }
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
}

test("what was pressed stays where it was in the window, at every frame, for a longer version and for a shorter one, with the keyboard on it", async ({
  chat,
  page,
}) => {
  const id = await askedInThreeWordings(chat);
  await chat.open(`/c/${id}`);
  const control = ofTheQuestion(page);
  await expect(control).toContainText("3 of 3");
  const question = chat.questions.nth(1);
  await expect(question).toHaveText(WORDINGS[2] ?? "");
  // The reader goes up to it, and has it in the middle of the window.
  await control.evaluate((element) => {
    const scroller = element.closest('[role="log"]')?.parentElement;
    if (scroller === null || scroller === undefined) {
      throw new Error("The conversation has no element that scrolls it.");
    }
    scroller.scrollTop +=
      element.getBoundingClientRect().top -
      scroller.getBoundingClientRect().top -
      scroller.clientHeight / 2;
  });
  await expect(
    page.getByRole("button", { name: "Go to the newest message" }),
  ).toBeVisible();
  const top = async () => (await control.boundingBox())?.y ?? NaN;
  const height = async () => (await question.boundingBox())?.height ?? NaN;
  const was = await top();
  const short = await height();
  await page.evaluate(watchTheControl);

  await previous(control).click();

  await expect(control).toContainText("2 of 3");
  // It would have moved: this version is longer by far, all of it above the control.
  expect(await height()).toBeGreaterThan(short + 100);
  expect(Math.abs((await top()) - was)).toBeLessThanOrEqual(1);
  await expect(previous(control)).toBeFocused();

  // By the keyboard, which is on it.
  await page.keyboard.press("Enter");

  await expect(control).toContainText("1 of 3");
  expect(await height()).toBeLessThan(short + 1);
  expect(Math.abs((await top()) - was)).toBeLessThanOrEqual(1);
  // There is none before it: the keyboard is on the other.
  await expect(previous(control)).toBeDisabled();
  await expect(next(control)).toBeFocused();

  // At every frame, and not only once the page had come to rest.
  const frames = await page.evaluate(
    () => Reflect.get(window, "controlAt") as number[],
  );
  const [first] = frames;
  expect(frames.length).toBeGreaterThan(1);
  expect(frames.filter((at) => Math.abs(at - (first ?? NaN)) > 1)).toEqual([]);
});
