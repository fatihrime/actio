// The ways an answer can end other than well, through the whole stack: stopped by the
// reader, also before the server had answered its question's request, refused by the
// model's server, broken off half-way. After each, the page shows what the server kept,
// and a reload shows the same. And the one thing that doesn't end an answer: its reader
// going away. Whoever comes back reads along, or where that can't be, looks for its end and
// can stop it, and goes on by itself after a while in which the server couldn't be reached.
// And the conversation that is deleted in another window while its answer is written.
//
// Then what is refused before an answer begins: one answer more than a guest may have
// written at once, and a request too large for the proxy in front of the API.
import { randomUUID } from "node:crypto";

import { Chat, expect, test } from "./chat";
import { lastTurn, stored } from "./turns";

/** Twenty words: at half a second each, an answer still on its way after a reload
 * or a second window, with seconds to spare. */
const TWENTY =
  "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty";

test("Stop ends an answer, and what was written is kept", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(page.getByText(/Answered by/)).toBeVisible();
  // The box where a question is written, with Send in it.
  const form = chat.box.locator("xpath=ancestor::form[1]");
  const idle = await form.boundingBox();

  await chat.ask(
    "[[pace: 0.2]] one two three four five six seven eight nine ten eleven twelve",
  );
  await expect(chat.answers).toContainText("three");
  // With Stop in it the box is where and as large as it was: nothing moves when an
  // answer begins.
  await expect(chat.stop).toBeVisible();
  expect(await form.boundingBox()).toEqual(idle);

  await chat.stop.click();

  const stopped = page.getByText(
    "This answer was stopped before it was finished.",
  );
  await expect(stopped).toBeVisible();
  // Nor when it ends.
  await expect(chat.send).toBeVisible();
  expect(await form.boundingBox()).toEqual(idle);
  await expect(chat.answers).toContainText("Echo: one two three");
  await expect(chat.answers).not.toContainText("twelve");
  const kept = await chat.answers.innerText();

  // The model was stopped too: nothing more arrives, here or on the server.
  await page.reload();
  await expect(chat.answers).toHaveText(kept);
  await expect(stopped).toBeVisible();
});

test("Stop with words in the box stops the answer, and sends nothing", async ({
  chat,
  page,
}) => {
  // What the server is asked for an answer, by what it says to each request.
  const asked: number[] = [];
  page.on("response", (response) => {
    const request = response.request();
    if (
      request.method() === "POST" &&
      new URL(request.url()).pathname.endsWith("/turns")
    ) {
      asked.push(response.status());
    }
  });
  await chat.open();
  await chat.ask(
    "[[pace: 0.2]] one two three four five six seven eight nine ten eleven twelve",
  );
  await expect(chat.answers).toContainText("three");
  // The next question, written while the answer arrives.
  await chat.box.fill("And the next question");

  await chat.stop.click();

  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeVisible();
  await chat.answered();
  // Stop and Send are one element, and it is Send by the time the browser carries out
  // the press, which then submitted the form: the words were sent, and refused, since
  // the answer was still being written, with a notice of that over the box.
  await expect(chat.send).toBeEnabled();
  await expect(chat.box).toHaveValue("And the next question");
  await expect(
    page.getByText("This conversation is still being answered."),
  ).toHaveCount(0);
  await expect(chat.questions).toHaveCount(1);
  expect(asked).toEqual([200]);
});

test("Stop pressed before the server has answered a question stops it there, its file kept with it", async ({
  chat,
  page,
}) => {
  await chat.open();
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Attach files" }).click();
  await (
    await chooser
  ).setFiles({
    name: "Velora chain.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Chain\n\nOil the chain every month.\n"),
  });
  const files = page
    .getByRole("list", { name: "Files attached" })
    .getByRole("listitem");
  // A short file is read in a second or two, once the stack's worker takes its job.
  await expect(files).toContainText("Ready", { timeout: 20_000 });
  // The question's request is held back on its way to the server until the test has
  // seen the page say that it is stopping, so that Stop is pressed before the server has
  // answered whatever the machine's pace: the page gives the request up only once the
  // server has answered it (ADR 0022, revision "a question's request is given up only
  // once the server has answered it").
  let letThrough: () => void = () => undefined;
  const seenStopping = new Promise<void>((resolve) => {
    letThrough = resolve;
  });
  await page.route("**/api/conversations/*/turns", async (route) => {
    if (route.request().method() === "POST") {
      await seenStopping;
    }
    await route.continue();
  });

  // The model waits five seconds before it writes: the stop reaches its turn first.
  await chat.ask("[[delay: 5]] How often must I oil the chain?");
  await chat.stop.click();

  await expect(page.getByText("Stopping…")).toBeVisible();
  // Nothing has come back meanwhile: the question waits for the server's word.
  await expect(chat.box).toHaveValue("");
  await expect(files).toHaveCount(0);
  letThrough();

  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeVisible();
  await expect(chat.questions).toContainText("How often must I oil the chain?");
  await expect(chat.answers).toHaveCount(0);
  await expect(chat.box).toHaveValue("");
  // The file is that question's from now on: the one row of the box, which says so, and
  // none that came back (ADR 0094).
  await expect(files).toHaveText([
    /^Velora chain\.mdFrom your last question, which got no answer/,
  ]);
  // As the API says it: the question's turn stopped, no answer, the file kept.
  const conversation = await stored(page);
  expect(conversation.unanswered?.status).toBe("stopped");
  expect(conversation.messages.map((message) => message.role)).toEqual([
    "user",
  ]);
  const documents = (await (
    await page.request.get("/api/documents")
  ).json()) as {
    documents: { name: string }[];
  };
  expect(documents.documents.map((document) => document.name)).toEqual([
    "Velora chain.md",
  ]);
});

test("an answer is written to its end when the page that asked is gone", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(`[[pace: 0.5]] ${TWENTY}`);
  await expect(chat.answers).toContainText("three");

  // A reload ends the page, and with it the reading. Nothing stops the answer.
  await page.reload();

  // The page that comes back reads along with it: what was written so far at once,
  // and the rest as it is written.
  await expect(chat.questions).toHaveCount(1);
  await expect(chat.stop).toBeVisible();
  await expect(chat.answers).toContainText("Echo: one two three");
  await expect(chat.answers).not.toContainText("twenty");
  await expect(page.getByText(/still being written/)).toBeHidden();
  await expect(chat.answers).toHaveText(`Echo: ${TWENTY}`, {
    timeout: 20_000,
  });
  await chat.answered();
  await expect(page.getByText(/stopped before it was finished/)).toBeHidden();
});

test("a second window reads along, and Stop there ends the answer in both", async ({
  chat,
  page,
  context,
}) => {
  await chat.open();
  await chat.ask(`[[pace: 0.5]] ${TWENTY}`);
  await expect(chat.answers).toContainText("three");
  await expect(page).toHaveURL(/\/c\//);

  // The same browser, so the same session: another tab at the conversation's address.
  const other = new Chat(await context.newPage());
  const broken: string[] = [];
  other.page.on("pageerror", (error) => broken.push(error.message));
  await other.open(page.url());
  await expect(other.stop).toBeVisible();
  await expect(other.answers).toContainText("Echo: one two three");

  await other.stop.click();

  const stopped = (window: Chat) =>
    window.page.getByText("This answer was stopped before it was finished.");
  await expect(stopped(other)).toBeVisible();
  await expect(stopped(chat)).toBeVisible();
  await expect(other.send).toBeVisible();
  await expect(chat.send).toBeVisible();
  const kept = await other.answers.innerText();
  expect(kept).toMatch(/^Echo: one two three/);
  expect(kept).not.toContain("twenty");
  await expect(chat.answers).toHaveText(kept);

  await page.reload();
  await expect(chat.answers).toHaveText(kept);
  await expect(stopped(chat)).toBeVisible();
  expect(broken, "errors in the second window's scripts").toEqual([]);
});

test("an answer that the page can only look for is stopped from there, and what was written is kept", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(`[[pace: 0.5]] ${TWENTY}`);
  await expect(chat.answers).toContainText("three");
  // The page that comes back can't read along: its request for the answer's stream gets
  // no answer.
  await page.route("**/api/conversations/*/turns/*/stream", (route) =>
    route.abort(),
  );
  await page.reload();
  const looking = page.getByText(/still being written/);
  await expect(looking).toBeVisible();
  await expect(chat.send).toBeHidden();

  await chat.stop.click();

  const stopped = page.getByText(
    "This answer was stopped before it was finished.",
  );
  await expect(stopped).toBeVisible();
  await expect(looking).toBeHidden();
  await expect(chat.send).toBeVisible();
  await expect(chat.answers).toContainText("Echo: one two three");
  await expect(chat.answers).not.toContainText("twenty");
  const kept = await chat.answers.innerText();
  expect((await lastTurn(page)).status).toBe("stopped");

  await page.reload();
  await expect(chat.answers).toHaveText(kept);
  await expect(stopped).toBeVisible();
});

test("a page that can't reach the server keeps trying, and goes on by itself once it answers", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(`[[pace: 0.5]] ${TWENTY}`);
  await expect(chat.answers).toContainText("three");
  // The page that comes back can't read along, and looks.
  await page.route("**/api/conversations/*/turns/*/stream", (route) =>
    route.abort(),
  );
  await page.reload();
  const looking = page.getByText(/still being written/);
  await expect(looking).toBeVisible();

  // Then no read of the conversation is answered, until the page has said so.
  let away = true;
  await page.route("**/api/conversations/*", (route) =>
    away && route.request().method() === "GET"
      ? route.abort()
      : route.continue(),
  );
  const trying = page.getByText(
    "Actio's server can't be reached. The page keeps trying, and goes on once it answers.",
  );
  await expect(trying).toBeVisible();
  await expect(looking).toBeVisible();
  away = false;

  // Nothing is pressed, and nothing loaded again.
  await expect(trying).toBeHidden();
  await expect(chat.answers).toHaveText(`Echo: ${TWENTY}`, {
    timeout: 20_000,
  });
  await expect(looking).toBeHidden();
  await chat.answered();
});

test("a conversation deleted elsewhere while its answer is written is gone from the page, which says so, and a question asked there starts a new one", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask("Flat tyres");
  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await chat.answered();
  const question = `[[pace: 0.5]] ${TWENTY}`;
  await chat.ask(question);
  await expect(chat.answers.last()).toContainText("three");

  // As another window of this session does: the API stops the answer first.
  const id = new URL(page.url()).pathname.replace(/^\/c\//, "");
  const deleted = await page.request.delete(`/api/conversations/${id}`);
  expect(deleted.status()).toBe(204);

  const gone = page.getByText(
    "This conversation was deleted. A question asked here starts a new one.",
    { exact: true },
  );
  await expect(gone).toBeVisible();
  await expect(chat.questions).toHaveCount(0);
  await expect(chat.answers).toHaveCount(0);
  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeHidden();
  // The question whose answer was being written isn't lost.
  await expect(chat.box).toHaveValue(question);

  await chat.ask("Name a bike part.");

  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await expect(chat.questions).toHaveText("Name a bike part.");
  await chat.answered();
  await expect(gone).toBeHidden();
  // The server has it so.
  expect((await stored(page)).messages.map(({ role }) => role)).toEqual([
    "user",
    "assistant",
  ]);
});

test("a model that fails is said so, and the question can be tried again or reworded", async ({
  chat,
  page,
}) => {
  const failed = page.getByText(/can't be reached, or is too busy/);
  await chat.open();
  await chat.ask("[[fail: 503]] Hello?");
  await expect(failed).toBeVisible();
  await expect(chat.answers).toHaveCount(0);

  // Try again asks the model for the same question once more. This model fails on
  // it every time.
  const again = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith("/turns"),
  );
  await page.getByRole("button", { name: "Try again" }).click();
  expect((await again).status()).toBe(200);
  await expect(failed).toBeVisible();
  await expect(chat.questions).toHaveCount(1);

  // A new question takes the place of the one that got no answer.
  await chat.ask("Hello again.");
  await expect(chat.answers).toHaveText("Echo: Hello again.");
  await chat.answered();
  await expect(chat.questions).toHaveText("Hello again.");
  await expect(failed).toBeHidden();

  await page.reload();
  await expect(chat.questions).toHaveText("Hello again.");
  await expect(chat.answers).toHaveText("Echo: Hello again.");
});

test("an answer that breaks off keeps what had arrived", async ({
  chat,
  page,
}) => {
  await chat.open();
  // The model's server sends three words, and then the connection is gone.
  await chat.ask("[[drop: 3]] one two three four five");

  const brokeOff = page.getByText(
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  );
  await expect(brokeOff).toBeVisible();
  await expect(chat.answers).toHaveText("Echo: one two");

  await page.reload();
  await expect(chat.answers).toHaveText("Echo: one two");
  await expect(brokeOff).toBeVisible();
});

test("reasoning shows while it is written, then folds away", async ({
  chat,
  page,
}) => {
  await chat.open();
  await page.getByLabel("Think before answering").check();
  await chat.ask(
    "[[think: Blue light scatters most, and red light least.]] [[pace: 0.25]] Why is the sky blue?",
  );
  const thought = chat.answers.locator("details");

  await expect(thought.locator("summary")).toHaveText("Thinking…");
  await expect(thought).toHaveAttribute("open");
  await expect(thought).toContainText("Blue light");

  await expect(chat.answers).toContainText("Echo: Why is the sky blue?");
  await chat.answered();
  await expect(thought.locator("summary")).toHaveText(
    "Thought before answering",
  );
  await expect(thought).not.toHaveAttribute("open");

  // Folded away, and there to read.
  await thought.locator("summary").click();
  await expect(
    thought.getByText("Blue light scatters most, and red light least."),
  ).toBeVisible();
});

test("a third answer at once is refused, and is answered once one of the two is stopped", async ({
  chat,
  page,
}) => {
  // Two answers in two conversations, at a word a second: twenty seconds each, which
  // leaves the rest of the test room to spare. A guest may have two written at once
  // (deploy/e2e/config/plans.toml).
  await chat.open();
  await chat.ask(`[[pace: 1]] First: ${TWENTY}`);
  await expect(chat.answers).toContainText("one");
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await chat.ask(`[[pace: 1]] Second: ${TWENTY}`);
  await expect(chat.answers).toContainText("one");

  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await chat.ask("And a third, meanwhile?");

  await expect(
    page.getByText(
      "2 answers are already being written for you, as many as your plan allows at once. Wait for one to finish, or stop one.",
    ),
  ).toBeVisible();
  await expect(chat.box).toHaveValue("And a third, meanwhile?");
  await expect(chat.questions).toHaveCount(0);

  // Stop the second, from its conversation.
  await chat.listed.filter({ hasText: "Second:" }).click();
  await chat.stop.click();
  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeVisible();

  await chat.converse("And a third, meanwhile?");

  // The first was still being written all the while: the stop made the room.
  await chat.listed.filter({ hasText: "First:" }).click();
  await expect(chat.stop).toBeVisible();
  await expect(chat.answers).not.toContainText("twenty");
  await chat.stop.click();
  await chat.answered();
});

test("a request too large for the proxy is refused there, and a long one reaches the API", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(chat.box).toBeVisible(); // there is a session now
  // As the page asks, with this browser's session.
  const ask = (characters: number) =>
    page.request.post(`/api/conversations/${randomUUID()}/turns`, {
      data: {
        message: {
          id: randomUUID(),
          parts: [{ type: "text", text: "a".repeat(characters) }],
        },
        parent_id: null,
        thinking: false,
      },
    });

  // Two million characters: more than the proxy lets through in one request.
  const tooLarge = await ask(2_000_000);
  expect(tooLarge.status()).toBe(413);
  expect(tooLarge.headers()["content-type"]).toBe("application/problem+json");
  expect(((await tooLarge.json()) as { detail: string }).detail).toBe(
    "This is too much to send at once: Actio takes at most 2 MB in one request. Shorten the message, and send it again.",
  );

  // One character more than a question may have: the proxy lets it through, and the
  // API says what is wrong with it.
  const tooLong = await ask(100_001);
  expect(tooLong.status()).toBe(422);
  expect(await tooLong.text()).toContain(
    "a message has at most 100000 characters",
  );
});
