// The chat's tools (ADR 0068), asked for through the page's own switch, "Use tools" (ADR
// 0072), as a person asks: the switch turned on, the question typed and sent. What only
// the whole stack shows: the page's request, which names `tools` only where the switch
// says so; the fake model's call, read by the real model client; the tool, run by the
// API's own process, at the stack's own time; the model asked again with what it said,
// which the fake echoes; and under the answer the folded line that says what the tools
// did, which opens to each call (ADR 0071). The tool that reads a web page (ADR 0069),
// asked for the stack's own entry point: the API's fetcher, in its container, refuses the
// address as one inside. The tool that searches the web (ADR 0070), asked of the stack's
// own SearXNG, whose way out is internal there: it answers that none of its search
// engines did, the model is told so in the words measured, and a person is shown a
// sentence of their own. Then what the switch does where tools aren't asked for: off, as
// a fresh browser has it, and in a conversation with a file, where it shows off; and the
// line it stands in, under the box, in a narrow window. Nothing here reaches the web.
// The rule's variants are the API's tests (apps/api/tests/test_turns_tools_api.py,
// test_tools.py) and the component tests' (components/chat/tools.test.tsx,
// components/chat/tools-switch.test.tsx).
import type { Locator, Page, Request } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { lastTurn, stored } from "./turns";

/** The switch for the chat's tools, in the line under the box. */
function toolsSwitch(page: Page): Locator {
  return page.getByRole("checkbox", { name: "Use tools" });
}

/** The page's next request for an answer. */
function nextTurn(page: Page): Promise<Request> {
  return page.waitForRequest(
    (request) =>
      request.method() === "POST" &&
      /^\/api\/conversations\/[^/]+\/turns$/.test(
        new URL(request.url()).pathname,
      ),
  );
}

/** What a request for an answer asked of the chat's tools: `true`, or `"none"` where it
 * names no `tools` at all. */
function askedForTools(request: Request): boolean | "none" {
  const body = request.postDataJSON() as Record<string, unknown>;
  return "tools" in body ? (body.tools as boolean) : "none";
}

/** Open a new chat and turn the switch on, as a person does. */
async function withTools(chat: Chat): Promise<void> {
  await chat.open();
  await toolsSwitch(chat.page).check();
  await expect(toolsSwitch(chat.page)).toBeChecked();
}

/** Ask `question` as a person does, and wait until its answer has ended: what the page
 * asked of the tools for it. */
async function asked(chat: Chat, question: string): Promise<boolean | "none"> {
  const request = nextTurn(chat.page);
  await chat.ask(question);
  const tools = askedForTools(await request);
  await chat.answered();
  return tools;
}

/** The folded line under the answer that says `summary` of what its tools did, opened by
 * a click on it: the list of its calls, which is drawn once it is opened. */
async function whatTheToolsDid(page: Page, summary: string): Promise<Locator> {
  const line = page.getByText(summary, { exact: true });
  await expect(line).toBeVisible();
  await line.click();
  return page.getByRole("list", { name: "What the tools did" });
}

/** What the page says of how the last answer's turn ended, in the conversation: a notice,
 * and nothing for a turn that completed well. Looked for once the answer has ended. */
function saidOfItsEnd(page: Page): Locator {
  return page.getByRole("log").getByRole("status");
}

/** The question: the fake calls the tool for Tokyo's time, and after its result
 * echoes that. */
const QUESTION =
  '[[call: current_time {"timezone": "Asia/Tokyo"}]] What time is it in Tokyo?';

/** How the time the tool told the model ends, whenever the test runs. */
const IN_TOKYO = "in Asia/Tokyo (UTC+09:00)";

test("an answer whose model called the tool that tells the time, asked for with the switch, shows its words after the call, and what the tool did under them", async ({
  chat,
  page,
}) => {
  await withTools(chat);

  expect(await asked(chat, QUESTION)).toBe(true);

  await expect(chat.answers).toHaveCount(1);
  await expect(chat.answers).toHaveText(
    /^Echo: \w+day, \d{1,2} \w+ \d{4}, \d{2}:\d{2} in Asia\/Tokyo \(UTC\+09:00\)$/,
  );
  await expect(chat.answers).toContainText(IN_TOKYO);
  await expect(saidOfItsEnd(page)).toHaveCount(0);
  const turn = await lastTurn(page);
  expect([turn.status, turn.error]).toEqual(["completed", null]);
  // What the tool did, under the answer, and none of it in the answer's words.
  const calls = await whatTheToolsDid(page, "1 look at the time");
  await expect(calls).toHaveText("Looked at the time in Asia/Tokyo");
  await expect(chat.answers).not.toContainText("Looked at the time");
});

/** The address the fake has the tool read: the stack's own entry point, by its name on
 * the network the API shares with the proxy. */
const INSIDE = "http://caddy/";

/** What the tool says of an address that isn't on the public web (`NOT_FETCHED` in
 * apps/api/src/actio/chat/tools.py): to the model and to a person alike. */
const INSIDE_SAID = "That address isn't on the public web, and isn't read.";

/** A call of a tool, as a stored answer keeps it, as far as this test reads it. */
interface StoredCall {
  type: string;
  toolName?: string;
  state?: string;
  input?: unknown;
  errorText?: string;
}

/** The calls of tools the last answer of the conversation on the page keeps, as the API
 * says it to this page's session. */
async function storedCalls(page: Page): Promise<StoredCall[]> {
  await expect(page).toHaveURL(/\/c\//);
  const path = new URL(page.url()).pathname.replace(
    /^\/c\//,
    "/api/conversations/",
  );
  const read = await page.request.get(path);
  expect(read.status()).toBe(200);
  const stored = (await read.json()) as {
    messages: { parts: StoredCall[] }[];
  };
  return (stored.messages.at(-1)?.parts ?? []).filter(
    (part) => part.type === "dynamic-tool",
  );
}

test("an answer whose model asked to read the stack's own address shows the tool's refusal in its words, and under them as text, never a link", async ({
  chat,
  page,
}) => {
  await withTools(chat);

  expect(
    await asked(
      chat,
      `[[call: read_page {"url": "${INSIDE}"}]] What does the stack's own page say?`,
    ),
  ).toBe(true);

  await expect(chat.answers).toHaveCount(1);
  await expect(chat.answers).toHaveText(`Echo: ${INSIDE_SAID}`);
  await expect(saidOfItsEnd(page)).toHaveCount(0);
  const turn = await lastTurn(page);
  expect([turn.status, turn.error]).toEqual(["completed", null]);
  expect(await storedCalls(page)).toEqual([
    expect.objectContaining({
      toolName: "read_page",
      state: "output-error",
      input: { url: INSIDE },
      errorText: INSIDE_SAID,
    }),
  ]);
  // What the tool couldn't do, under the answer: the address as text, never a link.
  const said = await whatTheToolsDid(page, "1 call that failed");
  await expect(said).toHaveText(`Couldn't read ${INSIDE}. ${INSIDE_SAID}`);
  await expect(said.getByRole("link")).toHaveCount(0);
});

/** What the tool tells its model when no search engine answered, as the stack's
 * SearXNG, cut off from the web, says of every search (`NOT_SEARCHED` in
 * apps/api/src/actio/chat/tools.py): the words measured, the last of them for the model
 * alone. */
const NO_ENGINE_TOLD =
  "The search engines aren't answering now. Say that you couldn't search, and answer from what you know if you can.";

/** What a person is shown of the same search (`NOT_SEARCHED_SHOWN`). */
const NO_ENGINE_SHOWN = "The search engines aren't answering now.";

test("an answer whose model searched the web, which no engine answered, echoes what the model was told, and says under it what a person is shown", async ({
  chat,
  page,
}) => {
  await withTools(chat);

  expect(
    await asked(
      chat,
      '[[call: search_web {"query": "velora cycles"}]] Who sells Velora bicycles?',
    ),
  ).toBe(true);

  // The fake echoes what its model was told, whole: the words for the model among them.
  await expect(chat.answers).toHaveCount(1);
  await expect(chat.answers).toHaveText(`Echo: ${NO_ENGINE_TOLD}`);
  await expect(saidOfItsEnd(page)).toHaveCount(0);
  const turn = await lastTurn(page);
  expect([turn.status, turn.error]).toEqual(["completed", null]);
  // The call was made, of the tool the stack offers, and keeps the person's sentence.
  expect(await storedCalls(page)).toEqual([
    expect.objectContaining({
      toolName: "search_web",
      state: "output-error",
      input: { query: "velora cycles" },
      errorText: NO_ENGINE_SHOWN,
    }),
  ]);
  // What was searched for, and why nothing was found, under the answer: the person's
  // sentence alone.
  const said = await whatTheToolsDid(page, "1 call that failed");
  await expect(said).toHaveText(
    `Couldn't search the web for “velora cycles”. ${NO_ENGINE_SHOWN}`,
  );
});

/** What the page says of a turn whose model called a tool it wasn't offered (ADR 0037,
 * revision "a turn whose model called a tool says so, and is counted"; ADR 0072). */
const NOT_OFFERED =
  "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words.";

/** Why the conversation's last turn failed, as the API says it: of its last answer, or
 * of the question that stands open where none was kept. */
async function failedAs(page: Page): Promise<string | null> {
  const read = await stored(page);
  const last = read.messages.at(-1);
  const turn =
    last?.role === "assistant" ? last.metadata.turn : read.unanswered;
  return turn?.error ?? null;
}

test("with the switch off, as a fresh browser has it, a question asks for no tools, and a call the model makes all the same is no call that ran", async ({
  chat,
  page,
}) => {
  await chat.open();
  await expect(toolsSwitch(page)).not.toBeChecked();

  expect(await asked(chat, QUESTION)).toBe("none");

  // The fake calls whatever it was offered: the API reads that as a model that called a
  // tool it wasn't offered, and the turn fails so, counted. Its call alone, and no
  // words: no answer is kept, and the question stands open.
  await expect(page.getByText(NOT_OFFERED)).toBeVisible();
  expect(await failedAs(page)).toBe("tool_not_offered");
  await expect(page.getByText("1 look at the time")).toHaveCount(0);
  await expect(
    page.getByRole("list", { name: "What the tools did" }),
  ).toHaveCount(0);
  await expect(page.getByText(/^Looked at the time/)).toHaveCount(0);
});

/** How long a short file takes to be read and embedded, at the most, as
 * e2e/attach.spec.ts waits for it. */
const READ_WITHIN = { timeout: 20_000 };

test("with a file attached, the switch shows off though it was on, and the question asks for no tools", async ({
  chat,
  page,
}) => {
  await withTools(chat);

  // As e2e/attach.spec.ts attaches one: in the browser's own chooser.
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Attach files" }).click();
  await (
    await chooser
  ).setFiles({
    name: "Velora Tern care.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(
      "# Chain\n\nOil the chain of the Tern every month with a dry lubricant.\n",
    ),
  });
  await expect(
    page
      .getByRole("list", { name: "Files attached" })
      .getByRole("listitem")
      .filter({ hasText: "Velora Tern care.md" }),
  ).toContainText("Ready", READ_WITHIN);

  await expect(toolsSwitch(page)).not.toBeChecked();
  await expect(toolsSwitch(page)).toHaveAttribute("aria-disabled", "true");
  // Never `disabled`: the keyboard reaches it. (Playwright takes `aria-disabled` for
  // disabled, so it is asked of the attribute.)
  await expect(toolsSwitch(page)).not.toHaveAttribute("disabled");
  await toolsSwitch(page).focus();
  await expect(toolsSwitch(page)).toBeFocused();

  // It says why in sight too, after its own words, and is named by those alone. In a window
  // as narrow as a phone's as well, where the line stays the one line it is, and nothing on
  // the page is anywhere else than without the words.
  const label = page.locator("label").filter({ has: toolsSwitch(page) });
  const SAID = "Use tools · not with files";
  await expect(label).toHaveText(SAID, { useInnerText: true });
  await expect(toolsSwitch(page)).toHaveAccessibleName("Use tools");
  const wide = page.viewportSize();
  await page.setViewportSize({ width: 320, height: 640 });
  await expect(label).toHaveText(SAID, { useInnerText: true });
  const form = chat.box.locator("xpath=ancestor::form[1]");
  const line = form.locator("xpath=following-sibling::*[1]");
  const stands = async () => ({
    form: await form.boundingBox(),
    line: await line.boundingBox(),
    conversation: await chat.scroller.boundingBox(),
    sideways: await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    ),
    // One line of words in the 24 px that a finger has, and nothing past the line's end.
    label: (await label.boundingBox())?.height,
    past: await line.evaluate(
      (element) => element.scrollWidth - element.clientWidth,
    ),
  });
  const withWords = await stands();
  expect(withWords).toMatchObject({ sideways: 0, label: 24, past: 0 });
  expect(withWords.line).toMatchObject({ x: 16, width: 288, height: 16 });
  // With letters a little larger the line has less than 17rem, and the words are gone: the
  // switch is as it is without documents, the meter's place has their room, and nothing
  // else changed for it.
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "18px";
  });
  await expect(label).toHaveText("Use tools", { useInnerText: true });
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "";
  });
  await expect(label).toHaveText(SAID, { useInnerText: true });
  const hidden = await page.addStyleTag({
    content: 'label [aria-hidden="true"] { display: none !important }',
  });
  await expect(label).toHaveText("Use tools", { useInnerText: true });
  expect(await stands()).toEqual(withWords);
  await hidden.evaluate((style) => {
    (style as Element).remove();
  });
  await page.setViewportSize(wide ?? { width: 1280, height: 720 });

  expect(await asked(chat, `${QUESTION} How often must I oil my chain?`)).toBe(
    "none",
  );

  // The model was offered no tool, as a turn shown passages never is, and the call it
  // made all the same ran nothing.
  await expect(page.getByText(NOT_OFFERED)).toBeVisible();
  expect(await failedAs(page)).toBe("tool_not_offered");
  await expect(page.getByText("1 look at the time")).toHaveCount(0);
  await expect(
    page.getByRole("list", { name: "What the tools did" }),
  ).toHaveCount(0);
  // The conversation has a document now, and the switch stays off; what it was set to
  // is kept for a conversation without one.
  await expect(toolsSwitch(page)).not.toBeChecked();
  await chat.newChat.click();
  await expect(toolsSwitch(page)).toBeChecked();
});

test("in a window 320 px wide the line under the box is one line, the meter and the switch side by side inside it, and nothing is wider than the window", async ({
  chat,
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await chat.open();
  await chat.ask("Name a bike part.");
  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();
  await expect(page.getByRole("meter", { name: "Context" })).toBeVisible();

  const line = chat.box.locator(
    "xpath=ancestor::form[1]/following-sibling::*[1]",
  );
  const meter = line.locator("xpath=*[1]/*[1]");
  const label = page.locator("label").filter({ has: toolsSwitch(page) });
  const place = async (of: Locator) => {
    const box = await of.boundingBox();
    if (box === null) {
      throw new Error("Something of the line under the box isn't drawn.");
    }
    return { ...box, middle: box.y + box.height / 2, right: box.x + box.width };
  };
  const whole = await place(line);
  const gauge = await place(meter);
  const toggle = await place(label);
  // One line, as high as the meter's own place: the two at one height, side by side,
  // the switch at the line's end, inside it.
  expect(whole.height).toBe(gauge.height);
  expect(Math.abs(gauge.middle - toggle.middle)).toBeLessThan(2);
  expect(gauge.x).toBeGreaterThanOrEqual(whole.x);
  expect(gauge.right).toBeLessThanOrEqual(toggle.x);
  expect(toggle.right).toBeLessThanOrEqual(whole.right);
  // Neither the line, the meter's place nor the switch's words are cut or wrapped. The
  // switch's label is higher than the line, 24 px for a finger with one line of words in
  // it, and reaches over the line and under it by as much (ADR 0015, revision "under a
  // finger, and in a window as narrow as a phone's"): wrapped, it would be higher still.
  expect(
    await line.evaluate((element) => element.scrollWidth - element.clientWidth),
  ).toBeLessThanOrEqual(0);
  expect(toggle.height).toBe(24);
  expect(
    await line.evaluate((element) =>
      [
        element.firstElementChild?.firstElementChild,
        element.querySelector("label"),
      ].every(
        (part) =>
          part !== null &&
          part !== undefined &&
          part.scrollWidth <= part.clientWidth &&
          part.scrollHeight <= part.clientHeight,
      ),
    ),
  ).toBe(true);
  await expect(label).toHaveText("Use tools", { useInnerText: true });
  // And the page is no wider than the window.
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
});
