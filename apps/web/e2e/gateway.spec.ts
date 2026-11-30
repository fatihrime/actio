// The developer gateway through the whole stack (ADR 0034, ADR 0035, ADR 0036, ADR 0037,
// ADR 0039, ADR 0040, ADR 0041, ADR 0042): a key made in the account's place on the page
// lists the models with OpenAI's own JavaScript SDK, pointed at the stack's address with
// /v1 and trying nothing twice, and is given answers by the fake model, whole and
// streamed through the proxy as they are written, which the account's usage counts, and
// so does the key itself, which the account's place says, revoked too, and the fake's
// calls of the program's own tools, as often as its pace allows and as many at once as
// it may have under way; and the gateway's refusals are OpenAI's errors, which the SDK
// reads, the proxy's refusal of a body too large among them. What each route answers,
// member by member, is the API's tests'
// (apps/api/tests/test_gateway_api.py, apps/api/tests/test_gateway_pace_api.py,
// apps/api/tests/test_gateway_at_once_api.py).
import { randomInt } from "node:crypto";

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

test("a key made in the page is given a whole answer with OpenAI's SDK, which the account's usage counts", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  const answered = await sdk.chat.completions.create({
    model: "standard",
    messages: question("Name a bike part."),
  });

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

  const nobodyOffers = await refusal(
    sdk.chat.completions.create({
      model: "zeppelin",
      messages: question("Who answers?"),
    }),
  );
  expect(nobodyOffers).toBeInstanceOf(NotFoundError);
  expect(nobodyOffers).toMatchObject({ status: 404, code: "model_not_found" });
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
    message: "The answer broke off: the connection to the model was lost.",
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

test("a key that asks for more chat completions at once than its plan's pace is refused the rest, each with how long to wait", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The stack's plan for accounts gives each key 20 chat completions a minute, 20 at
  // once and then one every 3 seconds, and 10 under way at once
  // (deploy/e2e/config/plans.toml). These are this key's first, of the model that costs
  // nothing and waits at no gate. The pace is asked first: two of the 22 are refused
  // for it, and each of the twenty past it has taken its token, whether it is answered
  // or is one more than the key may have under way, which the next test is about.
  const asked = await Promise.allSettled(
    Array.from({ length: 22 }, () =>
      sdk.chat.completions.create({
        model: "local",
        messages: question("Name a bike part."),
      }),
    ),
  );

  const answered = asked.filter((one) => one.status === "fulfilled");
  const refused = asked
    .flatMap((one) =>
      one.status === "rejected" ? [one.reason as unknown] : [],
    )
    .filter((reason) => reason instanceof RateLimitError);
  expect(answered.length + refused.length).toBe(22);
  for (const refusal of refused) {
    expect(refusal).toMatchObject({
      status: 429,
      type: "rate_limit_error",
      code: "rate_limit_exceeded",
      param: null,
    });
  }
  const tooFast = refused.filter((refusal) =>
    refusal.message.includes("asks faster"),
  );
  expect(tooFast).toHaveLength(2);
  for (const refusal of tooFast) {
    expect(refusal.message).toMatch(
      /^429 This key asks faster than the plan of its account, "Free", allows: 20 chat completions a minute\. Try again in (1 second|[23] seconds)\.$/,
    );
    const wait = Number(refusal.headers.get("retry-after"));
    expect(wait).toBeGreaterThanOrEqual(1);
    expect(wait).toBeLessThanOrEqual(3);
  }
  // The twenty past the pace: the first ten to come were answered, and any that came
  // after one of those had ended; the rest were one more than the key had under way.
  expect(answered.length).toBeGreaterThanOrEqual(10);
  for (const refusal of refused.filter((one) => !tooFast.includes(one))) {
    expect(refusal.message).toBe(
      '429 This key asks for more chat completions at once than the plan of its account, "Free", allows: 10. Wait for one to finish.',
    );
    expect(refusal.headers.get("retry-after")).toBeNull();
  }
});

test("a key that asks for more chat completions at once than its plan lets it have under way is refused the rest, with no wait said, and answered once they are over", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = gateway(await make(keys, "SDK"), baseURL);

  // The stack's plan for accounts lets each key have 10 chat completions under way at
  // once (deploy/e2e/config/plans.toml). Each of these takes a few seconds, the fake
  // writing its pieces half a second apart, so that all twelve reach the API while ten
  // are under way: this key's first, of the model that costs nothing and waits at no
  // gate.
  const asked = await Promise.allSettled(
    Array.from({ length: 12 }, () =>
      sdk.chat.completions.create({
        model: "local",
        messages: question("[[pace: 0.5]] Name a bike part."),
      }),
    ),
  );

  const answered = asked.flatMap((one) =>
    one.status === "fulfilled" ? [one.value] : [],
  );
  const refused = asked.flatMap((one) =>
    one.status === "rejected" ? [one.reason as unknown] : [],
  );
  expect(answered).toHaveLength(10);
  for (const one of answered) {
    expect(one.choices[0]?.message.content).toBe("Echo: Name a bike part.");
  }
  expect(refused).toHaveLength(2);
  for (const refusal of refused) {
    expect(refusal).toBeInstanceOf(RateLimitError);
    expect(refusal).toMatchObject({
      status: 429,
      type: "rate_limit_error",
      code: "rate_limit_exceeded",
      param: null,
      message:
        '429 This key asks for more chat completions at once than the plan of its account, "Free", allows: 10. Wait for one to finish.',
    });
    // Nobody knows when an answer ends: the SDK would try again after its own pause.
    expect((refusal as RateLimitError).headers.get("retry-after")).toBeNull();
    expect(
      (refusal as RateLimitError).headers.get("x-should-retry"),
    ).toBeNull();
  }

  // Once they are over, the key has its places back.
  const after = await sdk.chat.completions.create({
    model: "local",
    messages: question("Name a bike part."),
  });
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
  });

  // Two and a half million bytes: more than the proxy lets through in one request, which
  // it refuses before any of it reaches the API.
  const tooLarge = await request.post("/v1/models", {
    data: "a".repeat(2_500_000),
    headers: { "Content-Type": "application/json" },
  });
  expect(tooLarge.status()).toBe(413);
  expect(tooLarge.headers()["content-type"]).toBe("application/json");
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
