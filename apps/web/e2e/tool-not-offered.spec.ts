// A model that tried to use a tool, which it wasn't offered: the turn fails in words of its
// own, and what the model wrote is counted all the same (ADR 0037, revision of
// 2026-12-03). What only the whole stack shows: the refusal as a provider streams it,
// read by the real model client after the model's words, the turn's record and its row
// of the usage ledger, and the page's notice, the line of what the answer took and the
// usage meter, the same after a reload. The rule's variants are the API's tests
// (apps/api/tests/test_turns_api.py) and the component tests'
// (lib/chat/outcomes.test.ts, components/chat/chat-app.test.tsx).
import { expect, test } from "./chat";
import { figuresOf } from "./models";

/** The question, and the fake's words for it. The fake echoes it, and then ends its
 * stream with the error a provider refuses an answer with for its use of tools, as
 * Groq's layer does: that code and no other, since the API reads any other as an answer
 * that broke off, which counts against the breaker of the model every test asks. */
const QUESTION = "Search the web for news about bicycles.";
const ECHO = `Echo: ${QUESTION}`;

/** What the page says of the turn: the failure's words, and that the server counted
 * what the model wrote. */
const SAID =
  "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words. What the model wrote was counted against your usage.";

test("a model that tried to use a tool says so, under its words, with what they cost, also after a reload", async ({
  chat,
  page,
}) => {
  const said = page.getByText(SAID);
  const tryAgain = page.getByRole("button", { name: "Try again" });
  const credits = figuresOf(page).filter({ hasText: /^\d[\d,]* credits?$/ });
  await chat.open();
  await expect(chat.meter("Session")).toHaveAttribute(
    "aria-valuetext",
    "0% used",
  );

  await chat.ask(`[[error: tool_use_failed]] ${QUESTION}`);

  await expect(said).toBeVisible();
  await chat.answered();
  await expect(chat.answers).toHaveText(ECHO);
  await expect(tryAgain).toBeVisible();
  await expect(credits).toHaveCount(1);
  const cost = await credits.textContent();
  // A guest's few dozen credits, counted by Actio's guess: no longer nothing.
  await expect(chat.meter("Session")).not.toHaveAttribute(
    "aria-valuetext",
    "0% used",
  );

  await page.reload();

  await expect(chat.answers).toHaveText(ECHO);
  await expect(said).toBeVisible();
  await expect(tryAgain).toBeVisible();
  await expect(credits).toHaveText(cost ?? "");
  await expect(chat.meter("Session")).not.toHaveAttribute(
    "aria-valuetext",
    "0% used",
  );
});
