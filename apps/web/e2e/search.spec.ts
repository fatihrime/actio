// The search of one's conversations, through the whole stack: what is typed into the box
// over the list, what Postgres finds by it in messages that were really asked and answered,
// and what the page marks of it. The box itself, what stays while an answer is on its way
// and what ends a search are the component tests' (components/sidebar/search.test.tsx);
// how words are matched, and what an excerpt is, the API's own.
import type { Locator } from "@playwright/test";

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
