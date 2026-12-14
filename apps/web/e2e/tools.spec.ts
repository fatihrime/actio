// A turn that asks for the chat's tools (ADR 0068), through the API from the page's own
// session, since the page has no switch for them yet. What only the whole stack shows:
// the fake model's call of `current_time`, read by the real model client; the tool,
// run by the API's own process, at the stack's own time; the model asked again with
// what it said, which the fake echoes; and the page, opened on that conversation,
// showing the words after the call, which the stored answer keeps as a part of its own.
// The rule's variants are the API's tests (apps/api/tests/test_turns_tools_api.py) and
// the component tests' (components/chat/tools.test.tsx).
import { expect, test } from "./chat";
import { lastTurn } from "./turns";

/** The question: the fake calls the tool for Tokyo's time, and after its result
 * echoes that. */
const QUESTION =
  '[[call: current_time {"timezone": "Asia/Tokyo"}]] What time is it in Tokyo?';

/** How the time the tool told the model ends, whenever the test runs. */
const IN_TOKYO = "in Asia/Tokyo (UTC+09:00)";

test("an answer whose model called the tool that tells the time shows its words after the call, and no error", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(chat.box).toBeVisible(); // the page has its session
  const asked = await page.evaluate(async (text) => {
    const conversation = crypto.randomUUID();
    const response = await fetch(`/api/conversations/${conversation}/turns`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        message: { id: crypto.randomUUID(), parts: [{ type: "text", text }] },
        tools: true,
      }),
    });
    // Read to its end: the turn is over then.
    await response.text();
    return { conversation, status: response.status };
  }, QUESTION);
  expect(asked.status).toBe(200);

  await chat.open(`/c/${asked.conversation}`);

  await expect(chat.answers).toHaveCount(1);
  await expect(chat.answers).toHaveText(
    /^Echo: \w+day, \d{1,2} \w+ \d{4}, \d{2}:\d{2} in Asia\/Tokyo \(UTC\+09:00\)$/,
  );
  await expect(chat.answers).toContainText(IN_TOKYO);
  await chat.answered();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
  const turn = await lastTurn(page);
  expect([turn.status, turn.error]).toEqual(["completed", null]);
});
