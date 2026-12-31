// The instructions' place, through the whole stack (ADR 0098, revision "the instructions'
// place in the page"): what only the pieces together show. That what a guest saves there is
// kept, and reaches the model of its next questions, which the fake model tells without
// being asked: it counts one token a word of everything it is sent, its system text among
// it (packages/fakellm). So with the style chosen there (ADR 0099). And that the page and
// the real API count characters alike. What the place says and does otherwise is the
// component tests' (components/account/instructions.test.tsx).
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { lastTurn } from "./turns";

const QUESTION = "Name a bike part.";

function link(page: Page): Locator {
  return page.getByRole("link", { name: "Instructions", exact: true });
}

function box(chat: Chat): Locator {
  return chat.main.getByLabel("Instructions", { exact: true });
}

/** Put `text` in the box, save it, and wait until the page says `said`. */
async function save(chat: Chat, text: string, said: string): Promise<void> {
  await box(chat).fill(text);
  // A "saved" from before went with the change.
  await expect(chat.main.getByRole("status")).toHaveCount(0);
  await chat.main.getByRole("button", { name: "Save" }).click();
  await expect(chat.main.getByRole("status")).toHaveText(said);
}

const SAVED = "Your instructions are saved. They hold from your next question.";

/** A style's radio button, by the page's name for it. */
function style(chat: Chat, name: "Default" | "Concise"): Locator {
  return chat.main
    .getByRole("group", { name: "Style" })
    .getByRole("radio", { name: `${name}:` });
}

/** Choose the style `name`, save it, and wait until the page says `said`. */
async function choose(
  chat: Chat,
  name: "Default" | "Concise",
  said: string,
): Promise<void> {
  await style(chat, name).check();
  await chat.main.getByRole("button", { name: "Save" }).click();
  await expect(chat.main.getByRole("status")).toHaveText(said);
}

/** How many words the paragraph has that a turn is told of the style "Concise", each a
 * token to the fake model: `IN_STYLE["concise"]` in apps/api/src/actio/chat/context.py.
 * Count them again when a word of it changes. */
const CONCISE_WORDS = 36;

/** Ask the one question in a new chat: how many tokens its model read, as the API
 * recorded it. */
async function tokensRead(chat: Chat, page: Page): Promise<number> {
  await chat.converse(QUESTION);
  const { input_tokens: read } = await lastTurn(page);
  if (read === null) {
    throw new Error("the turn says nothing of what its model read");
  }
  return read;
}

test("what a guest saves is there after a reload, and is part of what the model reads of every question from then on, until it is taken away", async ({
  chat,
  page,
}) => {
  await chat.open();
  const none = await tokensRead(chat, page);

  await link(page).click();

  await expect(page).toHaveURL(/\/instructions$/);
  await expect(page).toHaveTitle("Your instructions · Actio");
  await expect(link(page)).toHaveAttribute("aria-current", "page");
  await expect(box(chat)).toHaveValue("");
  const four = "Answer in short sentences.";
  await save(chat, `  ${four}  `, SAVED);
  await expect(box(chat)).toHaveValue(four);

  // A page of its own to the server, too.
  await page.reload();

  await expect(page).toHaveTitle("Your instructions · Actio");
  await expect(box(chat)).toHaveValue(four);

  const withFour = await tokensRead(chat, page);
  await link(page).click();
  await save(
    chat,
    "Answer in short sentences, and name the tools I need.",
    SAVED,
  );
  const withTen = await tokensRead(chat, page);
  await link(page).click();
  await save(chat, "", "You have no instructions now.");
  const noneAgain = await tokensRead(chat, page);

  // Six words more are six tokens more: the text itself is what the model was sent. And
  // the first text came with a sentence of Actio's, whose length is Actio's own.
  expect(withTen - withFour).toBe(6);
  expect(withFour - none).toBeGreaterThan(4);
  expect(noneAgain).toBe(none);
});

test("the style a guest chooses is there after a reload, and is part of what the model reads of every question from then on, until the default is chosen again", async ({
  chat,
  page,
}) => {
  await chat.open();
  const none = await tokensRead(chat, page);

  await link(page).click();
  await expect(style(chat, "Default")).toBeChecked();
  await choose(
    chat,
    "Concise",
    "Your style is saved. It holds from your next question.",
  );

  await page.reload();
  await expect(style(chat, "Concise")).toBeChecked();
  await expect(box(chat)).toHaveValue("");

  const concise = await tokensRead(chat, page);
  await link(page).click();
  await choose(chat, "Default", "You have no instructions now.");
  const noneAgain = await tokensRead(chat, page);

  // The style's paragraph is all that is told of it, and all of it is told.
  expect(concise - none).toBe(CONCISE_WORDS);
  expect(noneAgain).toBe(none);
});

test("two thousand emoji fit, and one more is said before anything is sent", async ({
  chat,
  page,
}) => {
  let saves = 0;
  page.on("request", (request) => {
    if (
      request.method() === "PUT" &&
      new URL(request.url()).pathname === "/api/instructions"
    ) {
      saves += 1;
    }
  });
  const longest = "😀".repeat(2_000);
  await chat.open("/instructions");
  await box(chat).fill(longest);
  await expect(chat.main.getByText("No characters left")).toBeVisible();

  await save(chat, longest, SAVED);

  // The control: a save is counted.
  expect(saves).toBe(1);
  await page.reload();
  await expect(box(chat)).toHaveValue(longest);

  await box(chat).fill(`${longest}😀`);
  await expect(chat.main.getByText("1 character too many")).toBeVisible();
  await chat.main.getByRole("button", { name: "Save" }).click();

  await expect(
    chat.main.getByText("Use at most 2,000 characters."),
  ).toBeVisible();
  await expect(box(chat)).toBeFocused();
  // Nothing went out for it: the save after it is the second.
  await save(chat, "Answer in Turkish.", SAVED);
  expect(saves).toBe(2);
});
