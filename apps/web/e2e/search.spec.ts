// The search of one's conversations, through the whole stack: what is typed into the box
// over the list, what Postgres finds by it in messages that were really asked and answered,
// what the page marks of it, and where a press on what was found leads: in a page that is
// laid out, to the message that was found, near the top of the window, and to the version of
// a question that it answers, which the server keeps as the one shown. The box itself, what
// stays while an answer is on its way and what ends a search are the component tests'
// (components/sidebar/search.test.tsx), and so is every other case of a press
// (components/chat/found.test.tsx); how words are matched, and what an excerpt is, the
// API's own.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

function box(chat: Chat): Locator {
  return chat.list.getByRole("searchbox", { name: "Search the conversations" });
}

/** The rows of what was found, from the top. */
function found(chat: Chat): Locator {
  return chat.list
    .getByRole("list", { name: "Conversations found" })
    .getByRole("link");
}

/** The lines of a found row: its title, and the message found. */
function lines(row: Locator): Locator {
  return row.locator("p");
}

test("a conversation is found by the beginning of a word that was said in it, and opened from there", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.converse("Bikes: how to fix a flat tyre?");
  await chat.converse("Bread without yeast?");
  await expect(chat.listed).toHaveCount(2);

  await box(chat).fill("tyr");

  // That one alone, in the list's place: found by its title, and by its newest message
  // that holds the word, which is the answer.
  await expect(chat.list.getByRole("status")).toHaveText(
    "1 conversation found.",
  );
  await expect(chat.listed).toHaveCount(1);
  await expect(lines(found(chat))).toHaveText([
    "Bikes: how to fix a flat tyre?",
    "Answer: Echo: Bikes: how to fix a flat tyre?",
  ]);
  await expect(found(chat).locator("mark")).toHaveText(["tyr", "tyr"]);
  await expect(found(chat)).not.toHaveAttribute("aria-current");

  await found(chat).click();

  await expect(chat.answers).toHaveText("Echo: Bikes: how to fix a flat tyre?");
  await expect(found(chat)).toHaveAttribute("aria-current", "page");
  await expect(page).toHaveURL((await found(chat).getAttribute("href")) ?? "");
  await expect(box(chat)).toHaveValue("tyr");

  // Words that no message of theirs holds together, and the way back to the list.
  await box(chat).fill("tyre yeast");
  await expect(chat.list.getByRole("status")).toHaveText(
    "Nothing found. Every word has to begin a word of one message, or of the title.",
  );
  await expect(chat.listed).toHaveCount(0);

  await chat.list.getByRole("button", { name: "Clear the search" }).click();

  await expect(chat.listed).toHaveText([
    "Bread without yeast?",
    "Bikes: how to fix a flat tyre?",
  ]);
  await expect(box(chat)).toHaveValue("");
  await expect(box(chat)).toBeFocused();
});

test("a conversation with another title is found by a word of what was asked in it", async ({
  chat,
}) => {
  // The model that names conversations here says what the question tells it to, and the
  // answer's model leaves that out of its echo. The title takes a moment, and the worker
  // writes one at a time: waited for as long as the page looks.
  await chat.open();
  await chat.ask("[[say: Flat tyres]] How do I fix a puncture?");
  await expect(chat.answers).toHaveText("Echo: How do I fix a puncture?");
  await chat.answered();
  await expect(chat.listed).toHaveText(["Flat tyres"], { timeout: 15_000 });

  await box(chat).fill("punct");

  await expect(lines(found(chat))).toHaveText([
    "Flat tyres",
    "Answer: Echo: How do I fix a puncture?",
  ]);
  // The excerpt's word is marked, and nothing of the title is.
  await expect(lines(found(chat)).first().locator("mark")).toHaveCount(0);
  await expect(lines(found(chat)).last().locator("mark")).toHaveText("punct");
});

test("a Turkish word is found however its i is written, and marked in its own letters", async ({
  chat,
}) => {
  await chat.open();
  await chat.converse("Isı pompası nasıl çalışır?");

  await box(chat).fill("isi");

  await expect(lines(found(chat))).toHaveText([
    "Isı pompası nasıl çalışır?",
    "Answer: Echo: Isı pompası nasıl çalışır?",
  ]);
  await expect(found(chat).locator("mark")).toHaveText(["Isı", "Isı"]);
});

/** A question that begins with `first` and goes on for thirty paragraphs: neither it nor its
 * echo fits in the window. */
function long(first: string): string {
  return [
    first,
    ...Array.from(
      { length: 30 },
      (_, index) => `Line ${String(index + 1)} of it.`,
    ),
  ].join("\n\n");
}

/** What is set apart in the conversation. */
function setApart(page: Page): Locator {
  return page.getByRole("log").locator("[aria-current]");
}

/** How far the top edge of `message` is below the top edge of the element that scrolls the
 * conversation, in pixels: less than nothing for one that begins above it. */
async function belowTheEdge(message: Locator): Promise<number> {
  return message.evaluate((element) => {
    const scrolling = element.closest('[role="log"]')?.parentElement;
    if (scrolling === null || scrolling === undefined) {
      throw new Error("The message is in no conversation that scrolls.");
    }
    return (
      element.getBoundingClientRect().top -
      scrolling.getBoundingClientRect().top
    );
  });
}

test("a press on what was found leads to the message, from its own conversation and from another", async ({
  chat,
  page,
}) => {
  const toTheEnd = page.getByRole("button", {
    name: "Go to the newest message",
  });
  await chat.open();
  await chat.ask(long("What torque does the stem bolt take?"));
  await expect(chat.answers).toHaveCount(1);
  await chat.answered();
  for (const [at, first] of [
    "Which chain fits?",
    "Which tyre fits?",
    "Which saddle fits?",
  ].entries()) {
    await chat.ask(long(first));
    await expect(chat.answers).toHaveCount(at + 2);
    await chat.answered();
  }
  await box(chat).fill("torq");
  await expect(lines(found(chat)).last().locator("mark")).toHaveText("torq");
  // Its reader is at its end, several windows below its first answer.
  await expect(toTheEnd).toBeHidden();
  expect(await belowTheEdge(chat.answers.first())).toBeLessThan(-1000);

  /** The first answer is set apart, its top in view near the window's, and the end isn't. */
  async function isAtTheAnswer(): Promise<void> {
    const answer = chat.answers.first();
    await expect(answer).toHaveAttribute("aria-current", "true");
    await expect(answer).toContainText(
      "Echo: What torque does the stem bolt take?",
    );
    await expect(setApart(page)).toHaveCount(1);
    await expect(toTheEnd).toBeVisible();
    const below = await belowTheEdge(answer);
    expect(below).toBeGreaterThanOrEqual(0);
    expect(below).toBeLessThanOrEqual(40);
  }

  await found(chat).click();
  await isAtTheAnswer();

  // From another conversation, to one that its reader left at its end.
  await toTheEnd.click();
  await expect(toTheEnd).toBeHidden();
  await chat.converse("Bread without yeast?");
  await expect(setApart(page)).toHaveCount(0);
  await found(chat).click();
  await isAtTheAnswer();
});

test("a press on what was found on another version of a question shows that version, and the server keeps it", async ({
  chat,
  page,
}) => {
  const versions = page.getByRole("group", {
    name: "Versions of this question",
  });
  const first = "Where is the pedal wrench?";
  const second = "Where is the chain tool?";
  await chat.open();
  await chat.converse(first);
  await page.getByRole("button", { name: "Edit this question" }).click();
  await chat.ask(second);
  await expect(chat.answers).toHaveText(`Echo: ${second}`);
  await chat.answered();
  await expect(versions).toContainText("2 of 2");

  await box(chat).fill("pedal");
  await expect(lines(found(chat)).last()).toHaveText(`Answer: Echo: ${first}`);
  await found(chat).click();

  await expect(chat.questions).toHaveText([first]);
  await expect(chat.answers).toHaveText([`Echo: ${first}`]);
  await expect(versions).toContainText("1 of 2");
  await expect(setApart(page)).toHaveText([`Echo: ${first}`]);
  await expect(chat.answers).toHaveAttribute("aria-current", "true");

  await page.reload();

  await expect(chat.questions).toHaveText([first]);
  await expect(chat.answers).toHaveText([`Echo: ${first}`]);
  await expect(versions).toContainText("1 of 2");
  // What set the answer apart was the page's alone.
  await expect(setApart(page)).toHaveCount(0);
});
