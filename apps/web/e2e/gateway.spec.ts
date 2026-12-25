// The developer gateway through the whole stack (ADR 0034, ADR 0035, ADR 0036, ADR 0037,
// ADR 0038, ADR 0039, ADR 0040, ADR 0041, ADR 0042): a key made in the account's place on
// the page lists the models with OpenAI's own JavaScript SDK, pointed at the stack's
// address with /v1 and trying nothing twice, and is given answers by the fake model,
// whole and streamed through the proxy as they are written, which the account's usage
// counts, and so does the key itself, which the account's place says, revoked too, and
// the fake's calls of the program's own tools, with the thought's signature a call comes
// with, which goes back with it to the server of a model that is sent it, as often as
// its pace allows, which each answer says in OpenAI's headers (ADR 0048), beside the
// account's usage in Actio's own (ADR 0049) and its request's id, which the SDK reads
// (ADR 0050), and as many at
// once as it may have under way; and the gateway's
// refusals are OpenAI's errors, which the SDK reads, the proxy's refusal of a body too
// large among them, and so is a model's server's refusal of an answer for its use of
// tools, and a model's call of a tool where it was offered none, which is counted all the
// same; and the proxy's refusal is in the form the API answers the same path in, odd
// paths that aren't the gateway's among them. What each route answers, member by
// member, is the API's tests'
// (apps/api/tests/test_gateway_api.py, apps/api/tests/test_gateway_pace_api.py,
// apps/api/tests/test_gateway_at_once_api.py).
import { randomInt } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";

import type { Page } from "@playwright/test";
import OpenAI, {
  APIError,
  AuthenticationError,
  InternalServerError,
  NotFoundError,
  RateLimitError,
} from "openai";

import { anAccountsKeys, make } from "./api-keys";
import { expect, test } from "./chat";

/** OpenAI's SDK with `key`, at the gateway of the stack at `baseURL`. */
function gateway(key: string, baseURL: string | undefined): OpenAI {
  return new OpenAI({
    apiKey: key,
    baseURL: `${baseURL ?? ""}/v1`,
    maxRetries: 0,
  });
}

/** A text of a key's form that no key has: drawn now, as a key is. */
function neverMade(): string {
  const drawn =
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
  const run = (length: number) =>
    Array.from({ length }, () => drawn.charAt(randomInt(drawn.length))).join(
      "",
    );
  return `act_${run(8)}_${run(43)}`;
}

/** A request's id, as every answer under `/v1/` names its request (ADR 0050): a UUID, in
 * lower case, with its hyphens, as the API's log writes it. */
const REQUEST_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** What `asked` was refused with: the test fails if it was answered. */
async function refusal(asked: Promise<unknown>): Promise<unknown> {
  try {
    await asked;
  } catch (error) {
    return error;
  }
  throw new Error("It was answered, where it was to be refused.");
}

test("a key made in the page lists the models with OpenAI's SDK, as the page's own list names them", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  const listed: string[] = [];
  for await (const model of sdk.models.list()) {
    listed.push(model.id);
  }
  const one = await sdk.models.retrieve("standard");
  // What the page reads, with its session.
  const forThePage = await page.request.get("/api/models");
  expect(forThePage.status()).toBe(200);
  const { models } = (await forThePage.json()) as { models: { id: string }[] };

  expect(listed).toEqual(models.map((model) => model.id));
  expect(one).toEqual({
    id: "standard",
    object: "model",
    created: 0,
    owned_by: "actio",
  });

  // Also an id with a slash in it, which the SDK sends as one id, the slash encoded, and
  // the proxy passes on as it came.
  for (const asked of ["zeppelin", "openai/gpt-oss-20b"]) {
    const nobodyOffers = await refusal(sdk.models.retrieve(asked));
    expect(nobodyOffers, asked).toBeInstanceOf(NotFoundError);
    expect(nobodyOffers, asked).toMatchObject({
      status: 404,
      type: "invalid_request_error",
      code: "model_not_found",
      param: null,
      message: "404 No model is called that. GET /v1/models lists them.",
    });
  }
});

/** One question, as OpenAI's API takes a conversation of it. */
function question(text: string): { role: "user"; content: string }[] {
  return [{ role: "user", content: text }];
}

/** About 80 words of plain text, which the fake model echoes after "Echo: ": its whole
 * answer is over the 512 bytes under which the proxy compresses nothing, and the
 * question and its echo far under the 500 credits an account has a session here. */
const LONG = Array.from(
  { length: 6 },
  (_, index) =>
    `On ride ${String(index + 1)} the Velora Cycles club went along the river to the old mill.`,
).join(" ");

test("a key made in the page is given a whole answer with OpenAI's SDK, which the account's usage counts, and which says it", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  const sent = Date.now();
  const {
    data: answered,
    response,
    request_id: requestId,
  } = await sdk.chat.completions
    .create({ model: "standard", messages: question("Name a bike part.") })
    .withResponse();
  const received = Date.now();

  // The SDK reads the request's id from `x-request-id`, through the proxy: the one the
  // answer's own id ends with, and the API's log names the request by (ADR 0050).
  expect(requestId).toMatch(REQUEST_ID);
  expect(answered.id).toBe(`chatcmpl-${requestId ?? ""}`);
  expect(response.headers.get("request-id")).toBeNull();

  // Through the proxy, the account's usage once the answer is counted, in headers of
  // Actio's own (ADR 0049): the stack's 500 credits a session and 5,000 a week, a credit
  // a word, less what the answer's own usage says it cost, this new account's first; and
  // the session it opened starting over five hours on, at a whole second.
  const cost = answered.usage?.total_tokens ?? Number.NaN;
  expect(response.headers.get("x-usage-cost")).toBe(String(cost));
  expect(response.headers.get("x-usage-session-limit")).toBe("500");
  expect(response.headers.get("x-usage-session-remaining")).toBe(
    String(500 - cost),
  );
  expect(response.headers.get("x-usage-week-limit")).toBe("5000");
  expect(response.headers.get("x-usage-week-remaining")).toBe(
    String(5000 - cost),
  );
  const sessionEnds = response.headers.get("x-usage-session-reset");
  expect(sessionEnds).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
  // The stack's clock is the machine's, by a few seconds either way at the most.
  const fiveHours = 5 * 60 * 60 * 1_000;
  const startsOver = Date.parse(sessionEnds ?? "");
  expect(startsOver).toBeGreaterThanOrEqual(sent + fiveHours - 5_000);
  expect(startsOver).toBeLessThanOrEqual(received + fiveHours + 10_000);
  // The week starts over on a Monday, at its first moment in UTC.
  const weekEnds = response.headers.get("x-usage-week-reset");
  expect(weekEnds).toMatch(/^\d{4}-\d{2}-\d{2}T00:00:00Z$/);
  expect(new Date(Date.parse(weekEnds ?? "")).getUTCDay()).toBe(1);

  expect(answered.id).toMatch(/^chatcmpl-/);
  expect(answered.object).toBe("chat.completion");
  expect(answered.model).toBe("standard");
  expect(answered.choices).toHaveLength(1);
  expect(answered.choices[0]?.message).toEqual({
    role: "assistant",
    content: "Echo: Name a bike part.",
  });
  expect(answered.choices[0]?.finish_reason).toBe("stop");
  // The fake counts a word as a token: four read, five written.
  expect(answered.usage).toEqual({
    prompt_tokens: 4,
    completion_tokens: 5,
    total_tokens: 9,
    prompt_tokens_details: { cached_tokens: 0 },
  });
  // What the page reads, with its session: a credit a word here.
  const usage = await page.request.get("/api/usage");
  expect(usage.status()).toBe(200);
  const { windows } = (await usage.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  expect(windows.find((window) => window.name === "session")).toMatchObject({
    used: 9,
    reserved: 0,
  });
});

test("a long answer comes compressed through the proxy, and the SDK reads it whole", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  const { data, response } = await sdk.chat.completions
    .create({ model: "standard", messages: question(LONG) })
    .withResponse();

  expect(response.headers.get("content-encoding")).toBe("gzip");
  expect(data.choices[0]?.message.content).toBe(`Echo: ${LONG}`);
});

test("a model asked in another's place names itself, and the gateway refuses what it doesn't offer", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The server of "away" refuses the connection, and "standard" stands in for it.
  const answered = await sdk.chat.completions.create({
    model: "away",
    messages: question("Who answers?"),
  });
  expect(answered.model).toBe("standard");
  expect(answered.choices[0]?.message.content).toBe("Echo: Who answers?");
  // The answer's `_request_id`, which the SDK reads from `x-request-id`: the id its own
  // id ends with (ADR 0050).
  expect(answered._request_id).toMatch(REQUEST_ID);
  expect(answered.id).toBe(`chatcmpl-${answered._request_id ?? ""}`);

  const nobodyOffers = await refusal(
    sdk.chat.completions.create({
      model: "zeppelin",
      messages: question("Who answers?"),
    }),
  );
  expect(nobodyOffers).toBeInstanceOf(NotFoundError);
  expect(nobodyOffers).toMatchObject({
    status: 404,
    code: "model_not_found",
    requestID: expect.stringMatching(REQUEST_ID),
  });
  expect((nobodyOffers as NotFoundError).requestID).not.toBe(
    answered._request_id,
  );
});

/** What the account has used of its session, and has held, as the page's own read of
 * its usage says it, with its session. */
async function session(
  page: Page,
): Promise<{ used: number; reserved: number }> {
  const usage = await page.request.get("/api/usage");
  expect(usage.status()).toBe(200);
  const { windows } = (await usage.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  const found = windows.find((window) => window.name === "session");
  if (found === undefined) throw new Error("The usage says no session.");
  return { used: found.used, reserved: found.reserved };
}

test("each key says what its chat completions spent, in the account's place, its list and at GET /api/key, and the account's usage counts them, and a key revoked in the page goes on saying it among the revoked keys", async ({
  chat,
  page,
  baseURL,
  request,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const first = await make(keys, "First");
  await keys.getByRole("button", { name: "Done" }).click();
  await make(keys, "Second");
  const sdk = gateway(first, baseURL);

  // The fake counts a word as a token: four read and five written. A credit a word
  // here for "standard", and nothing for "local", which is counted all the same.
  for (const model of ["standard", "local"]) {
    const answered = await sdk.chat.completions.create({
      model,
      messages: question("Name a bike part."),
    });
    expect(answered.usage?.total_tokens, model).toBe(9);
  }

  // What the page reads, with its session.
  const listed = await page.request.get("/api/keys");
  expect(listed.status()).toBe(200);
  const { keys: spent } = (await listed.json()) as {
    keys: { id: string; name: string; spent: unknown }[];
  };
  expect(spent.map((key) => ({ name: key.name, spent: key.spent }))).toEqual([
    { name: "First", spent: { credits: 9, requests: 2 } },
    { name: "Second", spent: { credits: 0, requests: 0 } },
  ]);
  expect(await session(page)).toEqual({ used: 9, reserved: 0 });
  // A request of the test's own, with the first key and no cookie.
  const asked = await request.get("/api/key", {
    headers: { Authorization: `Bearer ${first}` },
  });
  expect(asked.status()).toBe(200);
  expect(((await asked.json()) as { spent: unknown }).spent).toEqual({
    credits: 9,
    requests: 2,
  });

  // The page, loaded again, says it in each key's row, as its last line, and has no
  // revoked key to show.
  await page.reload();
  const listedOnPage = keys.getByRole("list", { name: "Your API keys" });
  await expect(listedOnPage.getByRole("listitem")).toHaveCount(2);
  const rowOf = (name: string) =>
    listedOnPage
      .getByRole("listitem")
      .filter({ has: page.getByText(name, { exact: true }) });
  const firstRow = rowOf("First");
  const secondRow = rowOf("Second");
  await expect(firstRow.locator("p").last()).toHaveText(
    "Spent 9 credits in 2 counted requests",
  );
  await expect(secondRow.locator("p").last()).toHaveText("Spent nothing");
  const showRevoked = keys.getByRole("button", { name: "Revoked keys" });
  await expect(showRevoked).toHaveCount(0);

  // Revoked through the page's own button and question, the first key goes from the
  // keys, and is among the revoked ones, behind their button, saying what it spent.
  await keys.getByRole("button", { name: "Revoke “First”" }).click();
  await keys
    .getByRole("group", { name: "Revoke “First”?" })
    .getByRole("button", { name: "Revoke", exact: true })
    .click();
  await expect(listedOnPage.getByRole("listitem")).toHaveCount(1);
  await expect(listedOnPage).toContainText("Second");
  await expect(showRevoked).toHaveAttribute("aria-expanded", "false");
  await showRevoked.click();
  await expect(showRevoked).toHaveAttribute("aria-expanded", "true");
  const revokedRows = keys
    .getByRole("list", { name: "Your revoked API keys" })
    .getByRole("listitem");
  await expect(revokedRows).toHaveCount(1);
  await expect(revokedRows.locator("p").first()).toHaveText("First");
  await expect(revokedRows).toContainText(`${first.slice(0, 12)}…`);
  // "today at", by the browser's clock, which the page reads once a minute: unless
  // midnight came between its last look and the revoking, when it is the day.
  await expect(revokedRows).toContainText(/Revoked (today at|on) /);
  await expect(revokedRows.locator("p").last()).toHaveText(
    "Spent 9 credits in 2 counted requests",
  );

  // Listed by the API apart from the keys that count, saying what it spent and when it
  // was revoked, and refused from then on.
  const firstId = spent.find((key) => key.name === "First")?.id ?? "";
  const relisted = await page.request.get("/api/keys");
  expect(relisted.status()).toBe(200);
  const afterRevoking = (await relisted.json()) as {
    keys: { name: string }[];
    revoked: { id: string; name: string; spent: unknown; revoked_at: string }[];
    more_revoked: boolean;
  };
  expect(afterRevoking.keys.map((key) => key.name)).toEqual(["Second"]);
  expect(
    afterRevoking.revoked.map((key) => ({
      id: key.id,
      name: key.name,
      spent: key.spent,
    })),
  ).toEqual([
    { id: firstId, name: "First", spent: { credits: 9, requests: 2 } },
  ]);
  for (const key of afterRevoking.revoked) {
    expect(Date.parse(key.revoked_at)).not.toBeNaN();
  }
  expect(afterRevoking.more_revoked).toBe(false);
  const refused = await request.get("/api/key", {
    headers: { Authorization: `Bearer ${first}` },
  });
  expect(refused.status()).toBe(401);
});

test("a streamed answer arrives through the proxy as it is written, as an event stream, with its usage, which the account's usage counts", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The fake writes a piece every quarter of a second: five pieces of words.
  const { data: stream, response } = await sdk.chat.completions
    .create({
      model: "standard",
      messages: question("[[pace: 0.25]] Name three bike parts."),
      stream: true,
      stream_options: { include_usage: true },
    })
    .withResponse();
  let words = "";
  const arrived: number[] = [];
  let counted: unknown = null;
  for await (const chunk of stream) {
    const content = chunk.choices[0]?.delta.content;
    if (content) {
      words += content;
      arrived.push(Date.now());
    }
    if (chunk.usage) counted = chunk.usage;
  }

  expect(response.headers.get("content-type")).toBe(
    "text/event-stream; charset=utf-8",
  );
  // Asked for gzip, as the SDK asks, and passed on as it is: each piece at once.
  expect(response.headers.get("content-encoding")).toBeNull();
  expect(words).toBe("Echo: Name three bike parts.");
  expect(arrived).toHaveLength(5);
  // The fake wrote its first piece and its last a second apart: an answer cut up once it
  // was whole would have come all at once.
  expect((arrived.at(-1) ?? 0) - (arrived[0] ?? 0)).toBeGreaterThan(500);
  // The fake counts a word as a token, its directive's two among them: six read, five
  // written.
  expect(counted).toEqual({
    prompt_tokens: 6,
    completion_tokens: 5,
    total_tokens: 11,
    prompt_tokens_details: { cached_tokens: 0 },
  });
  expect(await session(page)).toEqual({ used: 11, reserved: 0 });
});

test("a streamed answer that breaks off is the SDK's error after its first words, and one whose model failed before its first is the status's error", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The fake streams two pieces, and its stream ends without finishing.
  const stream = await sdk.chat.completions.create({
    model: "standard",
    messages: question("[[drop: 2]] Name three bike parts."),
    stream: true,
  });
  let words = "";
  const brokeOff = await refusal(
    (async () => {
      for await (const chunk of stream) {
        words += chunk.choices[0]?.delta.content ?? "";
      }
    })(),
  );
  expect(words).toBe("Echo: Name ");
  expect(brokeOff).toBeInstanceOf(APIError);
  expect(brokeOff).toMatchObject({
    status: undefined,
    type: "server_error",
    code: null,
    message:
      "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  });

  const failed = await refusal(
    sdk.chat.completions.create({
      model: "standard",
      messages: question("[[fail: 503]] Name three bike parts."),
      stream: true,
    }),
  );
  expect(failed).toBeInstanceOf(InternalServerError);
  expect(failed).toMatchObject({
    status: 503,
    type: "service_unavailable_error",
  });
});

test("a stream the program gives up in the middle stops its model, and what it wrote is counted", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // A piece every second, ten of them: the program gives up after the first.
  const stream = await sdk.chat.completions.create({
    model: "standard",
    messages: question(
      "[[pace: 1]] One two three four five six seven eight nine.",
    ),
    stream: true,
  });
  for await (const chunk of stream) {
    if (chunk.choices[0]?.delta.content) {
      stream.controller.abort();
      break;
    }
  }

  // Counted, by guess, once its model was stopped, and nothing held any more: within
  // the few seconds a poll waits, where its whole answer would take ten.
  await expect
    .poll(async () => {
      const { used, reserved } = await session(page);
      return reserved === 0 && used > 0;
    })
    .toBe(true);
});

/** A program's own tool, which the fake calls when a question says `[[call: …]]`. */
const WEATHER = {
  type: "function" as const,
  function: {
    name: "get_weather",
    description: "The weather in a city, now.",
    parameters: {
      type: "object",
      properties: { city: { type: "string" } },
      required: ["city"],
    },
  },
};

/** A question the fake answers with a call of `WEATHER`, its arguments spaced as the
 * fake writes them, which the answer says compact. */
const CALLING = question('[[call: get_weather {"city": "Izmir"}]] Weather?');

test("a key made in the page is given a call of the program's own tool, and the loop's next request, with the call's result, is answered", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  const called = await sdk.chat.completions.create({
    model: "standard",
    messages: CALLING,
    tools: [WEATHER],
  });
  const [choice] = called.choices;
  expect(choice?.finish_reason).toBe("tool_calls");
  expect(choice?.message.content).toBe("");
  expect(choice?.message.tool_calls).toEqual([
    {
      id: "call_fake_000001",
      type: "function",
      function: { name: "get_weather", arguments: '{"city":"Izmir"}' },
    },
  ]);
  const message = choice?.message;
  if (message === undefined) throw new Error("The answer has no choice.");

  // The program runs the tool, and sends back the answer that called it, as the SDK
  // gave it, and the result: the fake echoes a tool's result.
  const answered = await sdk.chat.completions.create({
    model: "standard",
    messages: [
      ...CALLING,
      message,
      { role: "tool", tool_call_id: "call_fake_000001", content: "18 degrees" },
    ],
    tools: [WEATHER],
  });
  expect(answered.choices[0]?.message).toEqual({
    role: "assistant",
    content: "Echo: 18 degrees",
  });
  expect(answered.choices[0]?.finish_reason).toBe("stop");
});

/** What the account's one key has spent, as the page's own read of its keys says it,
 * with its session. */
async function spentByTheKey(
  page: Page,
): Promise<{ credits: number; requests: number }> {
  const listed = await page.request.get("/api/keys");
  expect(listed.status()).toBe(200);
  const { keys } = (await listed.json()) as {
    keys: { spent: { credits: number; requests: number } }[];
  };
  const [only] = keys;
  if (only === undefined || keys.length !== 1) {
    throw new Error("The account has no key, or more than one.");
  }
  return only.spent;
}

test("a call streamed is read whole by the SDK's helper, and a call required of a model that answers in words is the SDK's 502, which is counted and not to be tried again", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The fake streams the arguments in fragments of twelve characters: the call comes
  // whole, in one chunk, and the helper says once that its arguments are done.
  const done: string[] = [];
  const final = await sdk.chat.completions
    .stream({ model: "standard", messages: CALLING, tools: [WEATHER] })
    .on("tool_calls.function.arguments.done", (event) => {
      done.push(`${event.name} ${event.arguments}`);
    })
    .finalChatCompletion();
  expect(done).toEqual(['get_weather {"city":"Izmir"}']);
  expect(final.choices[0]?.finish_reason).toBe("tool_calls");
  expect(final.choices[0]?.message.tool_calls).toEqual([
    {
      id: "call_fake_000001",
      type: "function",
      function: { name: "get_weather", arguments: '{"city":"Izmir"}' },
    },
  ]);

  // The fake answers in words whatever `tool_choice` says. Nothing of them is handed on
  // without the call, so a stream never begins either: the 502 is the status, whole or
  // streamed. What the fake wrote is counted all the same, which the error says, and the
  // SDK is told not to try it again by itself.
  const before = await spentByTheKey(page);
  for (const stream of [false, true]) {
    const notCalled = await refusal(
      sdk.chat.completions.create({
        model: "standard",
        messages: question("Weather?"),
        tools: [WEATHER],
        tool_choice: "required",
        stream,
      }),
    );
    expect(notCalled, `stream: ${String(stream)}`).toBeInstanceOf(
      InternalServerError,
    );
    expect(notCalled, `stream: ${String(stream)}`).toMatchObject({
      status: 502,
      type: "server_error",
      code: null,
      param: "tool_choice",
      message:
        "502 The model didn't call a tool, as the request's `tool_choice` requires. Try again, or send `tool_choice` as \"auto\". What the model wrote was counted against this key's account.",
    });
    expect(
      (notCalled as InternalServerError).headers.get("x-should-retry"),
      `stream: ${String(stream)}`,
    ).toBe("false");
  }
  // The fake counts a word as a token, by its own count: one read, and two written,
  // "Echo: Weather?", for each of the two, at a credit a word.
  expect(await spentByTheKey(page)).toEqual({
    credits: before.credits + 6,
    requests: before.requests + 2,
  });
});

/** A thought's signature, made up: the fake gives a call any text it is told to as one.
 * No secret, and no key. */
const SIGNATURE = "c2lnbmF0dXJl";

/** A question the fake answers with the same call of `WEATHER` as `CALLING`, signed as
 * the Gemini API's layer signs one. */
const SIGNED_CALLING = question(
  `[[call: get_weather {"city": "Izmir"}]] [[signature: ${SIGNATURE}]] Weather?`,
);

/** The call of `WEATHER` the fake makes for `CALLING` and `SIGNED_CALLING`, its arguments
 * compact, as an answer says them. */
const IZMIR = {
  id: "call_fake_000001",
  type: "function",
  function: { name: "get_weather", arguments: '{"city":"Izmir"}' },
};

/** What a call carries beside `IZMIR`'s members when its model's server signed it, as
 * Google's layer writes it. */
const SIGNED = { extra_content: { google: { thought_signature: SIGNATURE } } };

/** A program's tool loop through `model`: `asked`, which the fake answers with a call,
 * and then the answer that called handed back as the SDK gave it, with the tool's
 * result, which the fake echoes, naming the signatures its server was sent back. The
 * calls of the first answer, and the message of the second. */
async function aLoop(
  sdk: OpenAI,
  model: string,
  asked: { role: "user"; content: string }[],
): Promise<{ calls: unknown; answered: unknown }> {
  const called = await sdk.chat.completions.create({
    model,
    messages: asked,
    tools: [WEATHER],
  });
  const message = called.choices[0]?.message;
  if (message === undefined) throw new Error("The answer has no choice.");
  const answered = await sdk.chat.completions.create({
    model,
    messages: [
      ...asked,
      message,
      { role: "tool", tool_call_id: "call_fake_000001", content: "18 degrees" },
    ],
    tools: [WEATHER],
  });
  return { calls: message.tool_calls, answered: answered.choices[0]?.message };
}

test("a call's thought signature comes to the program with the call, whole and streamed, and goes back with it to the server of a model that is sent signatures, and of no other", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // "signed" is the fake as a model that is sent its calls' signatures
  // (deploy/e2e/config/models.toml): the echo after the tool's result names the one its
  // server was sent back.
  const signed = await aLoop(sdk, "signed", SIGNED_CALLING);
  expect(signed.calls).toEqual([{ ...IZMIR, ...SIGNED }]);
  expect(signed.answered).toEqual({
    role: "assistant",
    content: `Echo: 18 degrees Signed: ${SIGNATURE}`,
  });

  // The control: "standard" isn't. Its answer's call holds the signature all the same,
  // which the model's client reads always, and the program hands it back, but its
  // server is sent none.
  const control = await aLoop(sdk, "standard", SIGNED_CALLING);
  expect(control.calls).toEqual([{ ...IZMIR, ...SIGNED }]);
  expect(control.answered).toEqual({
    role: "assistant",
    content: "Echo: 18 degrees",
  });

  // Streamed, the gateway gives a call whole, in one chunk, which holds it too.
  const stream = await sdk.chat.completions.create({
    model: "signed",
    messages: SIGNED_CALLING,
    tools: [WEATHER],
    stream: true,
  });
  const calls: unknown[] = [];
  for await (const chunk of stream) {
    calls.push(...(chunk.choices[0]?.delta.tool_calls ?? []));
  }
  expect(calls).toEqual([{ index: 0, ...IZMIR, ...SIGNED }]);
});

test("a call that came without a thought's signature goes back to the server of a model that is sent signatures with Google's stand-in for one", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  const unsigned = await aLoop(sdk, "signed", CALLING);

  expect(unsigned.calls).toEqual([IZMIR]);
  expect((unsigned.calls as unknown[])[0]).not.toHaveProperty("extra_content");
  expect(unsigned.answered).toEqual({
    role: "assistant",
    content: "Echo: 18 degrees Signed: skip_thought_signature_validator",
  });
});

/** A question the fake echoes, and then refuses its own answer for its use of tools, as
 * Groq's layer does: an error with Groq's code ends its stream in the place of its
 * finish. That code and no other: the API reads any other as an answer that broke off,
 * which counts against the breaker of "standard", the model of every other test. */
function refusedForItsTools(text: string): { role: "user"; content: string }[] {
  return question(`[[error: tool_use_failed]] ${text}`);
}

/** The sentence an error says after its own words when what the model wrote is counted
 * against the account all the same. */
const COUNTED = "What the model wrote was counted against this key's account.";

/** A check that a refusal was counted, from what the account's one key has spent now:
 * one request more, and credits more, by Actio's guess at what the model read and
 * wrote, which a refused answer has no count of. The two tests of a refusal each have an
 * account of their own: by that guess the two refusals with the tool cost 113 credits
 * each and the two without 39 each, 304 of the 500 an account has a session here, and
 * an account near its limit is refused for that instead. The test of a call by a model
 * that was offered no tools has an account of its own too, for its two requests. */
async function countingFrom(
  page: Page,
): Promise<(what: string) => Promise<void>> {
  let before = await spentByTheKey(page);
  return async (what) => {
    const after = await spentByTheKey(page);
    expect(after.requests, what).toBe(before.requests + 1);
    expect(after.credits, what).toBeGreaterThan(before.credits);
    before = after;
  };
}

test("an answer its model's server refuses for its use of tools, where a call is required, is a call not made, whole and streamed, and counted", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);
  const counted = await countingFrom(page);

  // A call required: the words the fake wrote waited for the call, and nothing was
  // handed on, so a stream never begins: the 502 of a call not made, whole or streamed,
  // which the SDK is told not to try again. Nothing of what the model wrote is in it.
  for (const stream of [false, true]) {
    const notCalled = await refusal(
      sdk.chat.completions.create({
        model: "standard",
        messages: refusedForItsTools("Weather?"),
        tools: [WEATHER],
        tool_choice: "required",
        stream,
      }),
    );
    expect(notCalled, `stream: ${String(stream)}`).toBeInstanceOf(
      InternalServerError,
    );
    expect(notCalled, `stream: ${String(stream)}`).toMatchObject({
      status: 502,
      type: "server_error",
      code: null,
      param: "tool_choice",
      message: `502 The model didn't call a tool, as the request's \`tool_choice\` requires. Try again, or send \`tool_choice\` as "auto". ${COUNTED}`,
    });
    const said = notCalled as InternalServerError;
    expect(said.headers.get("x-should-retry")).toBe("false");
    expect(JSON.stringify(said.error)).not.toContain("Echo");
    await counted(`a call required, stream: ${String(stream)}`);
  }
});

test("an answer its model's server refuses for its use of tools, where no call is required, is the model's failure, counted, and never an answer that broke off", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);
  const counted = await countingFrom(page);

  // Whole, the 502 of a model that failed, which the SDK is told not to try again.
  const failed = await refusal(
    sdk.chat.completions.create({
      model: "standard",
      messages: refusedForItsTools("Name a bike part."),
    }),
  );
  expect(failed).toBeInstanceOf(InternalServerError);
  expect(failed).toMatchObject({
    status: 502,
    type: "server_error",
    code: null,
    param: null,
    message: `502 The model's server failed. ${COUNTED}`,
  });
  expect((failed as InternalServerError).headers.get("x-should-retry")).toBe(
    "false",
  );
  expect(JSON.stringify((failed as InternalServerError).error)).not.toContain(
    "Echo",
  );
  await counted("no call required, whole");

  // Streamed, the words as far as they came, and then that error as the stream's last
  // event, which the SDK raises: never the words of an answer that broke off.
  const stream = await sdk.chat.completions.create({
    model: "standard",
    messages: refusedForItsTools("Name a bike part."),
    stream: true,
  });
  let words = "";
  const refused = await refusal(
    (async () => {
      for await (const chunk of stream) {
        words += chunk.choices[0]?.delta.content ?? "";
      }
    })(),
  );
  expect(words).toBe("Echo: Name a bike part.");
  expect(refused).toBeInstanceOf(APIError);
  expect(refused).toMatchObject({
    status: undefined,
    type: "server_error",
    code: null,
    param: null,
    message: `The model's server failed. ${COUNTED}`,
  });
  await counted("no call required, streamed");
});

test("a call by a model that was offered no tools is the model's failure, whole and streamed, and counted", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);
  const counted = await countingFrom(page);

  // The fake calls the tool its question names whether or not the request offers any,
  // and this one offers none. Nothing was handed on before the call, so a stream never
  // begins either: the 502 of a model that failed, whole or streamed, which the SDK is
  // told not to try again. Nothing of the call is in it.
  for (const stream of [false, true]) {
    const failed = await refusal(
      sdk.chat.completions.create({
        model: "standard",
        messages: CALLING,
        stream,
      }),
    );
    expect(failed, `stream: ${String(stream)}`).toBeInstanceOf(
      InternalServerError,
    );
    expect(failed, `stream: ${String(stream)}`).toMatchObject({
      status: 502,
      type: "server_error",
      code: null,
      param: null,
      message: `502 The model's server failed. ${COUNTED}`,
    });
    const said = failed as InternalServerError;
    expect(said.headers.get("x-should-retry")).toBe("false");
    expect(JSON.stringify(said.error)).not.toContain("get_weather");
    await counted(`stream: ${String(stream)}`);
  }
});

/** What a response says of its key's pace, in OpenAI's three headers: the plan's number,
 * the tokens left, and how long until the bucket is full again. */
function paceOf(headers: Headers): (string | null)[] {
  return ["limit", "remaining", "reset"].map((name) =>
    headers.get(`x-ratelimit-${name}-requests`),
  );
}

/** How long until a bucket of the stack's pace is full again, in Go's notation, as
 * OpenAI's API says it: from a millisecond up to the whole minute. */
const RESET = /^(1m0s|[1-9][0-9]{0,2}ms|[1-5]?[0-9](\.[0-9]{1,3})?s)$/;

test("a key that asks for more chat completions at once than its plan's pace is refused the rest, each with how long to wait", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The stack's plan for accounts gives each key 20 chat completions a minute, 20 at
  // once and then one every 3 seconds, and 20 under way at once
  // (deploy/e2e/config/plans.toml). These are this key's first, of the model that costs
  // nothing and waits at no gate. The pace is asked first: two of the 22 are refused
  // for it. The two rules can't meet here: no more than the 20 past the pace are ever
  // under way, which is the number, so every one of them is answered.
  const asked = await Promise.allSettled(
    Array.from({ length: 22 }, () =>
      sdk.chat.completions
        .create({
          model: "local",
          messages: question("Name a bike part."),
        })
        .withResponse(),
    ),
  );

  const answered = asked.flatMap((one) =>
    one.status === "fulfilled" ? [one.value] : [],
  );
  const refused = asked.flatMap((one) =>
    one.status === "rejected" ? [one.reason as unknown] : [],
  );
  expect(answered).toHaveLength(20);
  for (const { data, response } of answered) {
    expect(data.choices[0]?.message.content).toBe("Echo: Name a bike part.");
    // Through the proxy, what each answer's take left of the key's pace: of the 20,
    // from 19 down, and in OpenAI's names alone.
    const [limit, remaining, reset] = paceOf(response.headers);
    expect(limit).toBe("20");
    expect(Number(remaining)).toBeGreaterThanOrEqual(0);
    expect(Number(remaining)).toBeLessThanOrEqual(19);
    expect(reset).toMatch(RESET);
    expect(
      response.headers.get("anthropic-ratelimit-requests-limit"),
    ).toBeNull();
  }
  // The key's first take finds its bucket full: 19 left, full again a token later.
  expect(
    answered.map(({ response }) => paceOf(response.headers)),
  ).toContainEqual(["20", "19", "3s"]);
  expect(refused).toHaveLength(2);
  for (const refusal of refused) {
    expect(refusal).toBeInstanceOf(RateLimitError);
    expect(refusal).toMatchObject({
      status: 429,
      type: "rate_limit_error",
      code: "rate_limit_exceeded",
      param: null,
    });
    const tooFast = refusal as RateLimitError;
    expect(tooFast.message).toMatch(
      /^429 This key asks faster than the plan of its account, "Free", allows: 20 chat completions a minute\. Try again in (1 second|[23] seconds)\.$/,
    );
    const wait = Number(tooFast.headers.get("retry-after"));
    expect(wait).toBeGreaterThanOrEqual(1);
    expect(wait).toBeLessThanOrEqual(3);
    // The same wait in milliseconds, which the SDK waits out first, and the bucket as it
    // stands: none left.
    const waitMs = Number(tooFast.headers.get("retry-after-ms"));
    expect(Number.isInteger(waitMs)).toBe(true);
    expect(waitMs).toBeGreaterThan(0);
    expect(Math.ceil(waitMs / 1000)).toBe(wait);
    const [limit, remaining, reset] = paceOf(tooFast.headers);
    expect([limit, remaining]).toEqual(["20", "0"]);
    expect(reset).toMatch(RESET);
  }
});

/** A question the fake answers in thirteen pieces a second apart, twelve seconds: the
 * opening piece, ten of words, the finish and the usage, which the API always asks a
 * model's server for. */
const SLOW = question(
  "[[pace: 1]] One two three four five six seven eight nine.",
);

/** Whether `refused` is the gateway's refusal of a request for its key's pace. */
function asksFaster(refused: unknown): refused is RateLimitError {
  return (
    refused instanceof RateLimitError &&
    refused.message.startsWith("429 This key asks faster than")
  );
}

/** Ask for `count` slow answers of the model that costs nothing, streamed, at once, and
 * wait until the stream of each has begun: a stream begins with its answer's first
 * words, so each is past its key's pace by then and has its place among what the key has
 * under way. The streams, still to be read. */
async function slowOnesUnderWay(sdk: OpenAI, count: number) {
  return Promise.all(
    Array.from({ length: count }, () =>
      sdk.chat.completions.create({
        model: "local",
        messages: SLOW,
        stream: true,
      }),
    ),
  );
}

test("a key that asks for more chat completions at once than its plan lets it have under way is refused the rest, with no wait said, and answered once they are over", async ({
  chat,
  page,
  baseURL,
}) => {
  // About fourteen seconds of answers, after the account and its key are made.
  test.setTimeout(60_000);
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The stack's plan for accounts lets each key have 20 chat completions under way at
  // once, as many as its pace lets through at once, and the pace one more every 3
  // seconds after them (deploy/e2e/config/plans.toml). So the number is reached by the
  // pace's own refill. Twenty slow ones first, at once, this key's first, of the model
  // that costs nothing and waits at no gate, each under way for twelve seconds: the
  // pace's whole bucket, so all twenty pass it.
  const underWay = await slowOnesUnderWay(sdk, 20);

  // The 21st is refused for the number once it is past the pace. The twenty took the
  // pace's whole bucket, and a token comes back 3 seconds after the first of them: asked
  // before that, the 21st is refused for the pace, with how long to wait, and is asked
  // again once that wait is over, waited out for real; asked after it, on a slow run, it
  // is past the pace at once. Either way the twenty are still under way. A request
  // refused for the number has taken its token of the pace.
  const one = () =>
    sdk.chat.completions.create({
      model: "local",
      messages: question("Name a bike part."),
    });
  let tooMany = await refusal(one());
  for (let asked = 1; asked < 3 && asksFaster(tooMany); asked += 1) {
    const wait = Number(tooMany.headers.get("retry-after"));
    expect(wait).toBeGreaterThanOrEqual(1);
    expect(wait).toBeLessThanOrEqual(3);
    await sleep(wait * 1000);
    tooMany = await refusal(one());
  }
  expect(tooMany).toBeInstanceOf(RateLimitError);
  expect(tooMany).toMatchObject({
    status: 429,
    type: "rate_limit_error",
    code: "rate_limit_exceeded",
    param: null,
    message:
      '429 This key asks for more chat completions at once than the plan of its account, "Free", allows: 20. Wait for one to finish.',
  });
  // Nobody knows when an answer ends: the SDK would try again after its own pause.
  expect((tooMany as RateLimitError).headers.get("retry-after")).toBeNull();
  expect((tooMany as RateLimitError).headers.get("x-should-retry")).toBeNull();

  // The twenty are written to their ends.
  const written = await Promise.all(
    underWay.map(async (stream) => {
      let words = "";
      for await (const chunk of stream) {
        words += chunk.choices[0]?.delta.content ?? "";
      }
      return words;
    }),
  );
  expect(written).toEqual(
    Array.from(
      { length: 20 },
      () => "Echo: One two three four five six seven eight nine.",
    ),
  );

  // Once they are over, the key has its places back, and its pace has a token: the
  // twenty took the whole bucket, and the one refused for the number the token that
  // came back next; in the twelve seconds of the answers three more came back.
  const after = await one();
  expect(after.choices[0]?.message.content).toBe("Echo: Name a bike part.");
});

test("a key no row has is the SDK's authentication error, and a body too large for the proxy is OpenAI's error", async ({
  baseURL,
  request,
}) => {
  const unknown = await refusal(gateway(neverMade(), baseURL).models.list());
  expect(unknown).toBeInstanceOf(AuthenticationError);
  expect(unknown).toMatchObject({
    status: 401,
    type: "invalid_request_error",
    code: "invalid_api_key",
    param: null,
    message: "401 This API key isn't known: it may be mistyped, or revoked.",
    // Named as it came in, before its key was looked at (ADR 0050).
    requestID: expect.stringMatching(REQUEST_ID),
  });

  // Two and a half million bytes: more than the proxy lets through in one request, which
  // it refuses before any of it reaches the API, and so names no request.
  const tooLarge = await request.post("/v1/models", {
    data: "a".repeat(2_500_000),
    headers: { "Content-Type": "application/json" },
  });
  expect(tooLarge.status()).toBe(413);
  expect(tooLarge.headers()["content-type"]).toBe("application/json");
  expect(tooLarge.headers()["x-request-id"]).toBeUndefined();
  expect(await tooLarge.json()).toEqual({
    error: {
      message:
        "This is too much to send at once: Actio takes at most 2 MB in one request.",
      type: "invalid_request_error",
      param: null,
      code: null,
    },
  });
});

test("the proxy refuses a body too large in the form the API answers the same path in: a problem document at /V1/ and //v1/, and OpenAI's error under /v1/", async ({
  baseURL,
  request,
}) => {
  // The proxy sends all three to the API, and the API takes a path for the gateway's by
  // its text: neither of the first two is. Each address is built whole, since a path
  // that starts with "//" would be read as a host's name.
  const origin = new URL(baseURL ?? "").origin;
  const tooLarge = {
    data: "a".repeat(2_500_000),
    headers: { "Content-Type": "application/json" },
  };
  for (const path of ["/V1/models", "//v1/models"]) {
    const missing = await request.get(`${origin}${path}`);
    expect(missing.status(), path).toBe(404);
    expect(missing.headers()["content-type"], path).toBe(
      "application/problem+json",
    );
    expect(await missing.json(), path).toEqual({
      type: "about:blank",
      title: "Not Found",
      status: 404,
      detail: "Not Found",
    });
    const refused = await request.post(`${origin}${path}`, tooLarge);
    expect(refused.status(), path).toBe(413);
    expect(refused.headers()["content-type"], path).toBe(
      "application/problem+json",
    );
    expect(await refused.json(), path).toEqual({
      type: "about:blank",
      title: "Content Too Large",
      status: 413,
      // Neither is a path where the API takes a long body.
      detail:
        "This is too much to send at once: Actio takes at most 32 KB in this request.",
    });
  }

  const nowhere = `${origin}/v1/nothing/here`;
  const missing = await request.get(nowhere);
  expect(missing.status()).toBe(404);
  expect(missing.headers()["content-type"]).toBe("application/json");
  expect(await missing.json()).toEqual({
    error: {
      message: "Not Found",
      type: "invalid_request_error",
      param: null,
      code: null,
    },
  });
  const refused = await request.post(nowhere, tooLarge);
  expect(refused.status()).toBe(413);
  expect(refused.headers()["content-type"]).toBe("application/json");
  expect(await refused.json()).toEqual({
    error: {
      message:
        "This is too much to send at once: Actio takes at most 2 MB in one request.",
      type: "invalid_request_error",
      param: null,
      code: null,
    },
  });
});
