// A turn that asks for the chat's tools (ADR 0068), through the API from the page's own
// session, since the page has no switch for them yet. What only the whole stack shows:
// the fake model's call of `current_time`, read by the real model client; the tool,
// run by the API's own process, at the stack's own time; the model asked again with
// what it said, which the fake echoes; and the page, opened on that conversation,
// showing the words after the call, which the stored answer keeps as a part of its own.
// And the tool that reads a web page (ADR 0069), asked for the stack's own entry point:
// the API's fetcher, in its container, refuses the address as one inside, and the model
// is told so in the tool's words. Nothing here reaches the web.
// The rule's variants are the API's tests (apps/api/tests/test_turns_tools_api.py,
// test_tools.py) and the component tests' (components/chat/tools.test.tsx).
import type { Page } from "@playwright/test";

import { expect, test } from "./chat";
import { lastTurn } from "./turns";

/** The question: the fake calls the tool for Tokyo's time, and after its result
 * echoes that. */
const QUESTION =
  '[[call: current_time {"timezone": "Asia/Tokyo"}]] What time is it in Tokyo?';

/** How the time the tool told the model ends, whenever the test runs. */
const IN_TOKYO = "in Asia/Tokyo (UTC+09:00)";

/** Ask `text` with the chat's tools, from the page's session, in a conversation of its
 * own, and read the answer to its end. */
async function askWithTools(
  page: Page,
  text: string,
): Promise<{ conversation: string; status: number }> {
  return page.evaluate(async (question) => {
    const conversation = crypto.randomUUID();
    const response = await fetch(`/api/conversations/${conversation}/turns`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        message: {
          id: crypto.randomUUID(),
          parts: [{ type: "text", text: question }],
        },
        tools: true,
      }),
    });
    // Read to its end: the turn is over then.
    await response.text();
    return { conversation, status: response.status };
  }, text);
}

test("an answer whose model called the tool that tells the time shows its words after the call, and no error", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(chat.box).toBeVisible(); // the page has its session
  const asked = await askWithTools(page, QUESTION);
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

/** The address the fake has the tool read: the stack's own entry point, by its name on
 * the network the API shares with the proxy. */
const INSIDE = "http://caddy/";

/** What the tool says of an address that isn't on the public web (`NOT_FETCHED` in
 * apps/api/src/actio/chat/tools.py). */
const INSIDE_SAID = "That address isn't on the public web, and isn't read.";

/** A call of a tool, as a stored answer keeps it, as far as this test reads it. */
interface StoredCall {
  type: string;
  toolName?: string;
  state?: string;
  input?: unknown;
  errorText?: string;
}

test("an answer whose model asked to read the stack's own address shows the tool's refusal in its words", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(chat.box).toBeVisible(); // the page has its session
  const asked = await askWithTools(
    page,
    `[[call: read_page {"url": "${INSIDE}"}]] What does the stack's own page say?`,
  );
  expect(asked.status).toBe(200);

  await chat.open(`/c/${asked.conversation}`);

  await expect(chat.answers).toHaveCount(1);
  await expect(chat.answers).toHaveText(`Echo: ${INSIDE_SAID}`);
  await chat.answered();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
  const turn = await lastTurn(page);
  expect([turn.status, turn.error]).toEqual(["completed", null]);
  const read = await page.request.get(
    `/api/conversations/${asked.conversation}`,
  );
  const conversation = (await read.json()) as {
    messages: { parts: StoredCall[] }[];
  };
  const calls = (conversation.messages.at(-1)?.parts ?? []).filter(
    (part) => part.type === "dynamic-tool",
  );
  expect(calls).toEqual([
    expect.objectContaining({
      toolName: "read_page",
      state: "output-error",
      input: { url: INSIDE },
      errorText: INSIDE_SAID,
    }),
  ]);
});
