// Files attached to a question in the page (ADR 0061), through the whole stack: chosen in
// the browser's own chooser, which "Attach files" opens, uploaded as the file itself,
// read by the stack's worker, and sent with the question, whose answer is written from
// them; or taken off, and deleted at the API. What only a real browser and the whole
// stack show: that the chooser opens, that a file's bytes arrive, which no component
// test can read (a file of the simulated page reaches its requests as "[object File]"),
// and that the worker's word reaches the row. Every other case of a row, of Send and of
// the deletes is components/chat/attached.test.tsx's. Then what the page shows of them
// once they are sent (ADR 0062): the file under its question and the passages its
// answer's model was shown under the answer, as the stack's turn recorded them, and read
// again after a reload, each of which the keyboard opens to its text, read from the API,
// until the file is deleted (ADR 0063); a passage's number in the answer, which the
// keyboard presses to open that passage under it, named there (ADR 0064); and a
// question that takes the place of one stopped before its first word, or of one that was
// answered and is edited (ADR 0093), whose box has that one's files as rows, and which
// names those that weren't taken off again (ADR 0094): the server keeps the others with
// the earlier question. The other cases of those are components/chat/attached.test.tsx's,
// components/chat/passages.test.tsx's and components/chat/markdown.test.tsx's.
// Each test is a guest of its own, whom the stack lets keep 3 documents.
import type { Locator } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

/** How long a short file takes to be read and embedded, at the most: a second or two,
 * once the stack's worker takes its job, as e2e/documents.spec.ts waits for it, inside
 * the 30 seconds Playwright gives a whole test. */
const READ_WITHIN = { timeout: 20_000 };

/** A file of two sections, a passage each, under a heading each: a question about the
 * chain shares its words with the second, whose sentence it doesn't hold. */
const CARE = Buffer.from(
  "# Saddle\n\nThe saddle clamp of the Tern takes five newton metres.\n\n" +
    "# Chain\n\nOil the chain of the Tern every month with a dry lubricant.\n",
);

/** Press "Attach files", and choose a file of `name` holding `content` in the chooser
 * it opens. */
async function attach(
  chat: Chat,
  name: string,
  content: Buffer,
  mimeType = "text/markdown",
): Promise<void> {
  const chooser = chat.page.waitForEvent("filechooser");
  await chat.page.getByRole("button", { name: "Attach files" }).click();
  await (await chooser).setFiles({ name, mimeType, buffer: content });
}

/** The row of the file called `name`, among those attached to the question in the box. */
function row(chat: Chat, name: string): Locator {
  return chat.page
    .getByRole("list", { name: "Files attached" })
    .getByRole("listitem")
    .filter({ hasText: name });
}

/** The files under the questions on the page, each by its name. */
function brought(chat: Chat): Locator {
  return chat.page
    .getByRole("list", { name: "Files with this question" })
    .getByRole("listitem");
}

/** How many documents this page's guest has, as the API lists them, with the page's own
 * session. */
async function kept(chat: Chat): Promise<number> {
  const listed = (await (
    await chat.page.request.get("/api/documents")
  ).json()) as { documents: unknown[] };
  return listed.documents.length;
}

test("a file attached in the page is read, sent with the question, and its answer is written from it, the file under the question and the passages under the answer, each of which opens to its text, also after a reload, until the file is deleted", async ({
  chat,
}) => {
  await chat.open();
  await attach(chat, "Velora Tern care.md", CARE);
  // The keyboard is where the question is written.
  await expect(chat.box).toBeFocused();
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "Ready",
    READ_WITHIN,
  );

  await chat.ask("How often must I oil my chain?");

  // The fake model echoes what it was shown, the passages before the question. Of the
  // first one's lines the page leaves the passage's own sentence, in words: what its
  // tags open and close is HTML, which an answer never draws (components/chat/
  // markdown.tsx).
  await expect(chat.answers).toContainText(
    "Oil the chain of the Tern every month with a dry lubricant.",
  );
  await expect(chat.answers).toContainText("How often must I oil my chain?");
  await chat.answered();
  // The file went with its question.
  await expect(
    chat.page.getByRole("list", { name: "Files attached" }),
  ).toBeHidden();

  // It stands under its question, and under the answer one folded line says how many
  // passages of it the model was shown, which opens to each: its number, as the answer
  // names it, the file's name and the heading it is under. As the page sent the
  // question, and as the server says it after a reload.
  const line = chat.page.getByText("2 passages shown to the model", {
    exact: true,
  });
  const passages = chat.page
    .getByRole("list", { name: "Passages shown to the model" })
    .getByRole("listitem");
  for (const reloaded of [false, true]) {
    if (reloaded) {
      await chat.page.reload();
      await expect(chat.answers).toContainText(
        "How often must I oil my chain?",
      );
    }
    await expect(brought(chat)).toHaveText(["Velora Tern care.md"]);
    await expect(passages).toHaveCount(0);

    await line.click();

    await expect(passages).toHaveText([
      "[1] Velora Tern care.md, Chain",
      "[2] Velora Tern care.md, Saddle",
    ]);

    // An item is a folded line of its own, which the keyboard opens: under it, the
    // passage's text, the section's own sentence, read from the API (ADR 0063).
    const chain = passages.filter({ hasText: "Chain" });
    await chain.locator("summary").focus();
    await chat.page.keyboard.press("Enter");

    await expect(chain).toContainText(
      "Oil the chain of the Tern every month with a dry lubricant.",
    );
    // Nothing moved the keyboard: it is on the line that opened the passage still.
    await expect(chain.locator("summary")).toBeFocused();
  }

  // The file deleted, by the page's own session as a program would: a passage of it not
  // opened before can't be read, and says so.
  const listed = (await (
    await chat.page.request.get("/api/documents")
  ).json()) as { documents: { id: string }[] };
  const [file] = listed.documents;
  expect(
    (
      await chat.page.request.delete(`/api/documents/${String(file?.id)}`)
    ).status(),
  ).toBe(204);
  const saddle = passages.filter({ hasText: "Saddle" });

  await saddle.locator("summary").click();

  await expect(saddle).toContainText(
    "This passage can’t be read any more: its file was deleted.",
  );
});

test("a passage's number in an answer is a button, which the keyboard presses to open the passage under the answer, named there", async ({
  chat,
}) => {
  await chat.open();
  await attach(chat, "Velora Tern care.md", CARE);
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "Ready",
    READ_WITHIN,
  );

  // The fake model echoes the question after the passages it was shown: its answer
  // names the first passage by its number.
  await chat.ask("How often must I oil my chain [1]?");

  await expect(chat.answers).toContainText(
    "How often must I oil my chain [1]?",
  );
  await chat.answered();
  const number = chat.answers.getByRole("button", { name: "Passage 1" });
  await expect(number).toHaveText("[1]");
  // The line under the answer says that the answer names one of the two, and is closed.
  const said = chat.page.getByText(
    "2 passages shown to the model, 1 named in the answer",
    { exact: true },
  );
  const line = said.locator("xpath=..");
  await expect(said).toBeVisible();
  await expect(line).not.toHaveAttribute("open");

  await number.focus();
  await chat.page.keyboard.press("Enter");

  // The line and the passage's item open, the item's text read by its own toggle, and
  // the keyboard on the item's line.
  const passages = chat.page
    .getByRole("list", { name: "Passages shown to the model" })
    .getByRole("listitem");
  const chain = passages.filter({ hasText: "Chain" });
  await expect(line).toHaveAttribute("open", "");
  await expect(chain.locator("details")).toHaveAttribute("open", "");
  await expect(chain).toContainText(
    "Oil the chain of the Tern every month with a dry lubricant.",
  );
  await expect(chain.locator("summary")).toBeFocused();
  await expect(chain.locator("summary")).toHaveText(
    "[1] Velora Tern care.md, Chain (named in the answer)",
  );
  await expect(
    passages.filter({ hasText: "Saddle" }).locator("summary"),
  ).toHaveText("[2] Velora Tern care.md, Saddle");
  // The answer's words are as the model wrote them, its number among them.
  await expect(chat.answers).toContainText(
    "How often must I oil my chain [1]?",
  );
});

test("a question with a file stopped before its first word keeps the file under it, which is a row of the box then, and the question that takes its place names it again, and is answered from it", async ({
  chat,
  page,
}) => {
  await chat.open();
  await attach(chat, "Velora Tern care.md", CARE);
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "Ready",
    READ_WITHIN,
  );
  // The model waits five seconds before it writes: the stop reaches its turn first.
  await chat.ask("[[delay: 5]] How often must I oil my chain?");
  // The conversation has its address once its answer's stream has begun: the server
  // has the question.
  await expect(page).toHaveURL(/\/c\//);

  await chat.stop.click();

  await expect(
    page.getByText("This answer was stopped before it was finished."),
  ).toBeVisible();
  await expect(chat.answers).toHaveCount(0);
  await expect(chat.questions).toHaveCount(1);
  await expect(brought(chat)).toHaveText(["Velora Tern care.md"]);
  // The file is the stopped question's, and the one row of the box, which says so: it comes
  // along with the question that takes that one's place.
  await expect(row(chat, "")).toHaveCount(1);
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "From your last question, which got no answer",
  );

  // Nothing attached: the question takes the other's place, and brings its file.
  await chat.ask("How often must I oil my chain?");

  // The fake model echoes the passage it was shown.
  await expect(chat.answers).toContainText(
    "Oil the chain of the Tern every month with a dry lubricant.",
  );
  await chat.answered();
  await expect(chat.questions).toHaveText(["How often must I oil my chain?"]);
  await expect(brought(chat)).toHaveText(["Velora Tern care.md"]);

  // The server attached it to the new question.
  await page.reload();
  await expect(chat.questions).toHaveText(["How often must I oil my chain?"]);
  await expect(brought(chat)).toHaveText(["Velora Tern care.md"]);
});

test("a question that brought two files, edited once it was answered, has them as rows of the box, names the one that wasn't taken off, and is answered from it alone, and the earlier question keeps both", async ({
  chat,
  page,
}) => {
  const both = ["Velora Tern care.md", "Velora bell.md"];
  const bell = "Strike the bell of the Tern with your thumb.";
  await chat.open();
  await attach(chat, "Velora Tern care.md", CARE);
  await attach(chat, "Velora bell.md", Buffer.from(`# Bell\n\n${bell}\n`));
  for (const name of both) {
    await expect(row(chat, name)).toContainText("Ready", READ_WITHIN);
  }
  await chat.ask("How often must I oil my chain?");
  // The fake model echoes the passages it was shown, and then the question.
  await expect(chat.answers).toContainText("How often must I oil my chain?");
  await expect(chat.answers).toContainText(bell);
  await chat.answered();

  await page.getByRole("button", { name: "Edit this question" }).click();
  await expect(row(chat, "")).toHaveCount(2);
  for (const name of both) {
    await expect(row(chat, name)).toContainText(
      "From the question you’re editing",
    );
  }
  await page.getByRole("button", { name: "Remove Velora bell.md" }).click();
  await expect(row(chat, "")).toHaveCount(1);
  await expect(chat.box).toBeFocused();
  await chat.ask("How tight must I set my saddle clamp?");

  await expect(chat.answers).toContainText(
    "How tight must I set my saddle clamp?",
  );
  await expect(chat.answers).toContainText(
    "The saddle clamp of the Tern takes five newton metres.",
  );
  await chat.answered();
  await expect(chat.answers).not.toContainText(bell);
  const versions = page.getByRole("group", {
    name: "Versions of this question",
  });
  // By the server's word too, which attached that one file to the new question.
  for (const reloaded of [false, true]) {
    if (reloaded) {
      await page.reload();
    }
    await expect(chat.questions).toHaveText([
      "How tight must I set my saddle clamp?",
    ]);
    await expect(brought(chat)).toHaveText(["Velora Tern care.md"]);
    await expect(versions).toContainText("2 of 2");
  }

  // And the earlier question has both: the one that was taken off is the server's still.
  await versions.getByRole("button", { name: "Previous version" }).click();
  for (const reloaded of [false, true]) {
    if (reloaded) {
      await page.reload();
    }
    await expect(chat.questions).toHaveText(["How often must I oil my chain?"]);
    await expect(brought(chat)).toHaveText(both);
    await expect(versions).toContainText("1 of 2");
  }
});

test("a file taken off is deleted at the API", async ({ chat }) => {
  await chat.open();
  await attach(
    chat,
    "Velora chain.md",
    Buffer.from("# Chain\n\nOil the chain every month.\n"),
  );
  await expect(row(chat, "Velora chain.md")).toContainText(/Reading…|Ready/);
  expect(await kept(chat)).toBe(1);

  await chat.page
    .getByRole("button", { name: "Remove Velora chain.md" })
    .click();

  await expect(row(chat, "Velora chain.md")).toHaveCount(0);
  await expect(chat.box).toBeFocused();
  // Its delete isn't waited for by the page.
  await expect.poll(() => kept(chat)).toBe(0);
});

test("a file that begins as a PDF and is none is read by the stack's worker, and its row says it can't be read", async ({
  chat,
}) => {
  await chat.open();
  const header = Buffer.from(
    "%PDF-1.7\n% Velora Cycles: the owner's manual\n",
    "ascii",
  );
  await attach(
    chat,
    "Velora brochure.pdf",
    Buffer.concat([header, Buffer.alloc(10_000 - header.length, 0x20)]),
    "application/pdf",
  );

  await expect(row(chat, "Velora brochure.pdf")).toContainText(
    "Can’t be read: the file may be damaged.",
    READ_WITHIN,
  );
  await chat.box.fill("What does the brochure say?");
  await expect(chat.send).toBeDisabled();
  await expect(chat.send).toHaveAttribute(
    "title",
    "Take off the file that can’t be sent.",
  );
});
