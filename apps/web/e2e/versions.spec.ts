// The versions of a message, and the way between them (ADR 0091), through the whole
// stack, in the ways the page makes them: a question that takes the place of one that got
// no answer, "Try again" under an answer, one that was stopped with words kept and a good
// one (ADR 0092), and an answered question edited in the box (ADR 0093). What only the
// stack or a real browser shows: that the server keeps which version is shown, also over a
// reload; that an answer just written says its versions by its own stream's word; that a
// question left at the end by a try that wrote nothing says the answer it has, as the
// server knows it, and leads back to it, and that a question sent there follows that
// answer; that an answer that called a tool and wrote no word is stored, says which of its
// question's answers it is, and leads to the one before it, which a question sent there
// follows; that what followed an edited question is kept with it; that what was pressed
// stays where it was in the window, at every frame, though the message above it became
// longer or shorter, and while a long branch comes in below it; and that an edited question
// whose edit is refused stands where the new one stood, what followed it coming back below.
// The cases of a press, of its failures and of when none can be made are
// components/chat/versions.test.tsx's, components/chat/try-again.test.tsx's and
// components/chat/edit.test.tsx's, and the rules of the place, with sizes made up,
// components/chat/follow.test.tsx's.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { pickerOf } from "./models";
import { isTurn } from "./turns";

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

/** The button under the page's question `at`, from the top, that puts its words into the
 * box. */
function edit(page: Page, at = 0): Locator {
  return page.getByRole("button", { name: "Edit this question" }).nth(at);
}

/** What the box says while a question is being edited. */
function editing(page: Page): Locator {
  return page.getByText(
    "Editing your question. The earlier one is kept, with what followed it.",
  );
}

test("an answered question edited in the box is the second of two, answered anew, the earlier exchange a press away, and the server keeps which is shown", async ({
  chat,
  page,
}) => {
  await chat.open();
  const first = "Which tyre fits the Tern";
  await chat.ask(first);
  await expect(chat.answers).toHaveText(`Echo: ${first}`);
  await chat.answered();
  await expect(ofTheQuestion(page)).toHaveCount(0);
  await expect(editing(page)).toBeHidden();
  await chat.box.fill("And the rims?");

  // Begun, and given up: the box has its draft back.
  await edit(page).click();
  await expect(chat.box).toHaveValue(first);
  await expect(editing(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(chat.box).toHaveValue("And the rims?");
  await expect(editing(page)).toBeHidden();

  // The keyboard is in the box, after the question's last word: what is typed goes on.
  await edit(page).click();
  await page.keyboard.type(" 3?");
  await page.keyboard.press("Enter");

  const second = "Which tyre fits the Tern 3?";
  await expect(chat.questions).toHaveText([second]);
  await expect(ofTheQuestion(page)).toContainText("2 of 2");
  await expect(chat.answers).toHaveText(`Echo: ${second}`);
  await chat.answered();
  await expect(chat.box).toHaveValue("");
  await expect(editing(page)).toBeHidden();

  await previous(ofTheQuestion(page)).click();

  await expect(chat.questions).toHaveText([first]);
  await expect(chat.answers).toHaveText(`Echo: ${first}`);
  await expect(ofTheQuestion(page)).toContainText("1 of 2");
  await expect(chat.box).toHaveValue("");

  // The server has both, and shows the one shown last.
  await page.reload();
  await expect(chat.questions).toHaveText([first]);
  await expect(chat.answers).toHaveText(`Echo: ${first}`);
  await expect(ofTheQuestion(page)).toContainText("1 of 2");
  await next(ofTheQuestion(page)).click();
  await expect(chat.questions).toHaveText([second]);
  await expect(chat.answers).toHaveText(`Echo: ${second}`);
});

test("an earlier question edited takes what followed it off the page, which comes back by the control under it", async ({
  chat,
  page,
}) => {
  await chat.open();
  const asked = ["Which tyre?", "And which tube?", "How tight is the clamp?"];
  const echoes = asked.map((question) => `Echo: ${question}`);
  for (const [at, question] of asked.entries()) {
    await chat.ask(question);
    await expect(chat.answers).toHaveText(echoes.slice(0, at + 1));
    await chat.answered();
  }

  await edit(page, 1).click();
  await expect(chat.box).toHaveValue("And which tube?");
  const other = "And which valve?";
  await chat.ask(other);

  // It follows the first answer, and nothing of what came after the old one is left.
  await expect(chat.questions).toHaveText(["Which tyre?", other]);
  await expect(chat.answers).toHaveText([
    "Echo: Which tyre?",
    `Echo: ${other}`,
  ]);
  await expect(ofTheQuestion(page)).toContainText("2 of 2");
  await chat.answered();

  await previous(ofTheQuestion(page)).click();

  await expect(chat.questions).toHaveText(asked);
  await expect(chat.answers).toHaveText(echoes);
  await expect(ofTheQuestion(page)).toContainText("1 of 2");
  await expect(next(ofTheQuestion(page))).toBeFocused();
});

test("a question sent after a try that was stopped before its first word follows the answer from before it, also after a reload", async ({
  chat,
  page,
}) => {
  await chat.open();
  // As above: the stop reaches the second turn before the model writes a word.
  const question = "Which tyre fits?";
  await chat.ask(`[[only: fake-chat]] [[delay: 5]] ${question}`);
  await expect(chat.answers).toHaveText(`Echo: ${question}`, {
    timeout: 20_000,
  });
  await chat.answered();
  await tryAgain(page).click();
  await chat.stop.click();
  await expect(stopped(page)).toBeVisible();
  await expect(chat.answers).toHaveCount(0);

  const then = "And which tube?";
  await chat.ask(then);

  await expect(chat.answers).toHaveText([`Echo: ${question}`, `Echo: ${then}`]);
  await expect(chat.questions).toHaveCount(2);
  await expect(chat.questions.last()).toHaveText(then);
  await expect(stopped(page)).toBeHidden();
  await chat.answered();
  // It took no question's place.
  await expect(ofTheQuestion(page)).toHaveCount(0);

  await page.reload();
  await expect(chat.answers).toHaveText([`Echo: ${question}`, `Echo: ${then}`]);
  await expect(chat.questions.last()).toHaveText(then);
  await expect(ofTheQuestion(page)).toHaveCount(0);
});

/** Have the model `title` answer from now on, chosen in the picker. */
async function chooseModel(page: Page, title: string): Promise<void> {
  const picker = pickerOf(page);
  await picker.button.click();
  await picker.row(title).click();
  await expect(picker.button).toHaveAccessibleName(`Model: ${title}`);
}

test("another answer that calls a tool and writes nothing says that it is the second of two, also after a reload, the first a press away, and a question sent there follows the first", async ({
  chat,
  page,
}) => {
  await chat.open();
  const question = "What is a wheel?";
  // The call is kept to the stack's quiet model, by its name on the fake's server: the
  // default model echoes the question, and the quiet one, asked again below, calls the tool
  // and says nothing after it. The title's request goes to the quiet one too, which calls
  // there as well: that is no word, and the conversation keeps its first line, as any
  // other does.
  await chat.ask(
    `[[only: fake-quiet]] [[call: current_time {"timezone": "Europe/Istanbul"}]] ${question}`,
  );
  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await chat.answered();
  const first = await chat.answers.getAttribute("data-message-id");
  expect(first).not.toBeNull();
  await chooseModel(page, "Namer");
  await page.getByRole("checkbox", { name: "Use tools" }).check();

  await tryAgain(page).click();

  const notice = page
    .getByRole("log")
    .getByRole("status")
    .filter({ hasText: "The model gave no answer." });
  const control = ofTheAnswer(page);
  const expectTheEmptyOne = async () => {
    await expect(notice).toBeVisible();
    await expect(chat.answers).toHaveCount(0);
    await expect(control).toContainText("2 of 2");
    await expect(next(control)).toBeDisabled();
    await expect(tryAgain(page)).toHaveCount(1);
  };
  await expectTheEmptyOne();
  // The server stored it, and says which of its question's answers it is.
  await page.reload();
  await expectTheEmptyOne();
  // It stands where the answer would: as far under the question's line as the notice is
  // under it.
  const place = async (of: Locator) => {
    const box = await of.boundingBox();
    if (box === null) {
      throw new Error("Something of the conversation's end isn't drawn.");
    }
    return { top: box.y, bottom: box.y + box.height };
  };
  const line = await place(edit(page));
  const group = await place(control);
  const said = await place(notice);
  expect(group.top - line.bottom).toBeGreaterThan(16);
  expect(group.top - line.bottom).toBeCloseTo(said.top - group.bottom, 0);

  await previous(control).click();

  await expect(chat.answers).toHaveText(`Echo: ${question}`);
  await expect(control).toContainText("1 of 2");
  await expect(notice).toBeHidden();
  await expect(next(control)).toBeFocused();

  await next(control).click();

  await expectTheEmptyOne();
  await expect(previous(control)).toBeFocused();

  // Asked of the model that echoes again.
  await chooseModel(page, "Fake model");
  const then = "And a hub?";
  const turn = page.waitForResponse(isTurn);
  await chat.ask(then);

  // It follows the answer that was read, though the page showed the other.
  expect((await turn).request().postDataJSON()).toMatchObject({
    parent_id: first,
  });
  await expect(chat.answers).toHaveText([`Echo: ${question}`, `Echo: ${then}`]);
  await expect(chat.questions).toHaveCount(2);
  await expect(chat.questions.last()).toHaveText(then);
  await expect(notice).toBeHidden();
  await chat.answered();
  await expect(control).toContainText("1 of 2");
  // It took no question's place.
  await expect(ofTheQuestion(page)).toHaveCount(0);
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

/** A question of a conversation that is made for a test: what it says, and the question
 * whose answer it follows, by its place among those asked, or nothing for the first. */
interface Asked {
  text: string;
  after: number | null;
}

/** Make a conversation in which each of `asked` was asked and answered, in their order,
 * and hand back its id. The branch of the last one is the one shown. It is made through
 * the API, from the page's own session, with what the page posts for a question
 * (lib/chat/turns.ts). */
async function made(chat: Chat, asked: Asked[]): Promise<string> {
  await chat.open();
  await expect(chat.box).toBeVisible(); // the page has its session
  return chat.page.evaluate(async (questions) => {
    const conversation = crypto.randomUUID();
    const answers: string[] = [];
    for (const { text, after } of questions) {
      const response = await fetch(`/api/conversations/${conversation}/turns`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          message: {
            id: crypto.randomUUID(),
            parts: [{ type: "text", text }],
          },
          parent_id: after === null ? null : answers[after],
          thinking: false,
        }),
      });
      // Read to its end: the turn is over then. The answer's id is in its first event.
      const stream = await response.text();
      const answer = /"type":"start","messageId":"([^"]+)"/.exec(stream)?.[1];
      if (!response.ok || answer === undefined) {
        throw new Error(
          `A turn was refused (${String(response.status)}): ${stream}`,
        );
      }
      answers.push(answer);
    }
    return conversation;
  }, asked);
}

/** Make a conversation whose second question was asked in each of `WORDINGS`, with more
 * than a window of messages before it, and after each of them, and hand back its id. */
async function askedInThreeWordings(chat: Chat): Promise<string> {
  return made(chat, [
    { text: FILLER, after: null },
    ...WORDINGS.flatMap((text, index) => [
      { text, after: 0 },
      { text: FILLER, after: 2 * index + 1 },
    ]),
  ]);
}

/** How many questions follow the second one in a conversation made long: with their
 * answers, several steps of what the page draws at a time. They are two words each, since
 * the whole branch is sent with each of them, and counted: a guest may use 100,000 credits
 * a session there, at a credit a word (deploy/e2e/config/plans.toml), and the longest of
 * these conversations uses about a quarter of that. */
const FOLLOWING = 40;

/** A conversation made long: more than a window of messages, a second question that says
 * `wording`, and `FOLLOWING` more after it. */
function long(wording: string): Asked[] {
  return [
    { text: FILLER, after: null },
    { text: wording, after: 0 },
    ...Array.from({ length: FOLLOWING }, (_, index) => ({
      text: `Part ${String(index + 1)}?`,
      after: index + 1,
    })),
  ];
}

/** The button that leads to the conversation's newest message. */
function newest(page: Page): Locator {
  return page.getByRole("button", { name: "Go to the newest message" });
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
  await expectOnePlace(page);
});

/** Expect the control where `watchTheControl` saw it first, at every frame since. */
async function expectOnePlace(page: Page): Promise<void> {
  const frames = await page.evaluate(
    () => Reflect.get(window, "controlAt") as number[],
  );
  const [first] = frames;
  expect(frames.length).toBeGreaterThan(1);
  expect(frames.filter((at) => Math.abs(at - (first ?? NaN)) > 1)).toEqual([]);
}

/** What the page was like once it had changed. */
interface Changed {
  /** How many messages it showed. */
  messages: number;
  /** Whether it offered the way to the conversation's newest message. */
  way: boolean;
}

/** In the page: from now on, note what the page is like after each of its changes, once
 * the control under the question says `which`. A change is told of right after the task
 * that made it, before any other, so the first noted is the page as that task left it. */
function watchTheChanges(which: string): void {
  const seen: Changed[] = [];
  Reflect.set(window, "changesSeen", seen);
  new MutationObserver(() => {
    const control = document.querySelector(
      '[aria-label="Versions of this question"]',
    );
    if (control?.textContent.includes(which) === true) {
      const way = document.querySelector<HTMLElement>(
        '[aria-label="Go to the newest message"]',
      );
      seen.push({
        messages: document.querySelectorAll('[role="log"] article').length,
        way: way !== null && !way.hidden,
      });
    }
  }).observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["hidden"],
  });
}

test("a long branch that a press brings back comes in below what was pressed, which stays where it was at every frame", async ({
  chat,
  page,
}) => {
  // Making the conversation is most of it: a turn after another, 42 of them.
  test.setTimeout(90_000);
  const [short, longer] = WORDINGS;
  const id = await made(chat, [
    ...long(longer ?? ""),
    { text: short ?? "", after: 0 },
  ]);
  await chat.open(`/c/${id}`);
  const control = ofTheQuestion(page);
  await expect(control).toContainText("2 of 2");
  await expect(chat.answers).toHaveCount(2);
  await chat.answered();
  await page.evaluate(watchTheControl);
  await page.evaluate(watchTheChanges, "1 of 2");

  await previous(control).click();

  await expect(control).toContainText("1 of 2");
  await expect(next(control)).toBeFocused();
  await expect(chat.questions).toHaveCount(2 + FOLLOWING);
  await expect(chat.answers).toHaveCount(2 + FOLLOWING);
  await expect(chat.answers.last()).toHaveText(
    `Echo: Part ${String(FOLLOWING)}?`,
  );
  // As the press's task left the page, a part of the branch was there, and the way to its
  // end.
  const changes = await page.evaluate(
    () => Reflect.get(window, "changesSeen") as Changed[],
  );
  expect(changes[0]?.messages).toBeGreaterThanOrEqual(4);
  expect(changes[0]?.messages).toBeLessThan(2 * (2 + FOLLOWING));
  expect(changes[0]?.way).toBe(true);
  // The question is a dozen lines here, and one line where the press was made. And it
  // stood there while the rest came in, and does now that all of it is there.
  await expectOnePlace(page);
  await expect(newest(page)).toBeVisible();
  expect(await chat.below()).toBeGreaterThan(48);
});

/** Where the page's second question stands: which message it is, by its id, how far below
 * the top edge of what scrolls and how high it is, and how high the window is then. */
interface Stood {
  message: string;
  at: number;
  high: number;
  room: number;
}

/** In the page: from now on, note where its second question stands, at the start of each
 * frame, and again in it where the page was told that a size changed, by which it may
 * have moved its reader: the observer made here is told after the page's own. */
function watchTheSecondQuestion(): void {
  const seen: Stood[] = [];
  Reflect.set(window, "questionStood", seen);
  const log = document.querySelector('[role="log"]');
  const scroller = log?.parentElement;
  if (log === null || scroller === null || scroller === undefined) {
    throw new Error("The page has no conversation.");
  }
  const look = () => {
    const second = log.querySelectorAll<HTMLElement>(
      'article[aria-label="You"]',
    )[1];
    if (second !== undefined) {
      const { top, height } = second.getBoundingClientRect();
      seen.push({
        message: second.dataset.messageId ?? "",
        at: top - scroller.getBoundingClientRect().top,
        high: height,
        room: scroller.clientHeight,
      });
    }
  };
  const eachFrame = () => {
    look();
    requestAnimationFrame(eachFrame);
  };
  requestAnimationFrame(eachFrame);
  const sizes = new ResizeObserver(look);
  sizes.observe(log);
  sizes.observe(scroller);
}

test("an edit that is refused leaves its reader at the edited question, where the new one stood or at the edge of the window, which is lower by what is said of the refusal, and what followed it comes back below", async ({
  chat,
  page,
}) => {
  test.setTimeout(90_000);
  const id = await made(chat, long("Which tyre?"));
  await chat.open(`/c/${id}`);
  await expect(chat.questions).toHaveCount(2 + FOLLOWING);
  await edit(page, 1).click();
  await expect(chat.box).toHaveValue("Which tyre?");
  await chat.box.fill("Which tyre fits?");
  // Two answers in two other conversations, which the model holds back for eight seconds:
  // as many as a guest may have written at once. Kept to the model asked, by its name on
  // its server: the one that names conversations reads these questions too.
  await page.evaluate(async () => {
    for (const text of ["First", "Second"]) {
      const response = await fetch(
        `/api/conversations/${crypto.randomUUID()}/turns`,
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            message: {
              id: crypto.randomUUID(),
              parts: [
                {
                  type: "text",
                  text: `[[only: fake-chat]] [[delay: 8]] ${text}`,
                },
              ],
            },
            parent_id: null,
            thinking: false,
          }),
        },
      );
      if (!response.ok) {
        throw new Error(`A turn was refused: ${String(response.status)}`);
      }
    }
  });
  const old = await chat.questions.nth(1).getAttribute("data-message-id");
  await page.evaluate(watchTheSecondQuestion);

  await chat.box.press("Enter");

  await expect(
    page.getByText(
      "2 answers are already being written for you, as many as your plan allows at once. Wait for one to finish, or stop one.",
    ),
  ).toBeVisible();
  await expect(chat.box).toHaveValue("Which tyre fits?");
  await expect(editing(page)).toBeVisible();
  await expect(chat.questions).toHaveCount(2 + FOLLOWING);
  await expect(chat.answers).toHaveCount(2 + FOLLOWING);
  await expect(chat.questions.nth(1)).toHaveText("Which tyre?");
  await expect(chat.questions.nth(1)).toBeInViewport();
  await expect(newest(page)).toBeVisible();

  const stood = await page.evaluate(
    () => Reflect.get(window, "questionStood") as Stood[],
  );
  // The new question was on the page, and from the frame on that has the old one back,
  // that one stood where the new one was seen last. Or, where that is no longer in the
  // window, at the window's lower edge, all of it in view: the refusal's notice and the
  // edit's line come in the draw that has the old one back (ADR 0021, revision of
  // 2026-12-30), and the window is lower by them from then on.
  const lastOfTheNew = stood.findLastIndex(({ message }) => message !== old);
  const place = stood[lastOfTheNew]?.at ?? NaN;
  expect(lastOfTheNew).toBeGreaterThan(-1);
  const since = stood.slice(lastOfTheNew + 1);
  expect(since.length).toBeGreaterThan(1);
  expect(
    since.filter(
      ({ at, high, room }) =>
        !(Math.abs(at - (place < room ? place : room - high)) <= 1),
    ),
  ).toEqual([]);
});
