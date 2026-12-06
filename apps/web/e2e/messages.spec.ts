// The developer gateway's messages' paths through the whole stack (ADR 0043, ADR 0044,
// ADR 0045, ADR 0046): a key made in the account's place on the page counts a request's
// tokens with Anthropic's own JavaScript SDK, pointed at the stack's address and trying
// nothing twice, which costs the account nothing, and is given a message by the fake
// model, whole and streamed through the proxy as it is written, which the account's
// usage counts, and so does the key itself, and which says the key's pace in Anthropic's
// headers (ADR 0048), and the account's usage in Actio's own (ADR 0049), and names its
// request by the id the SDK reads (ADR 0050); a program's loop
// of tools runs through it,
// streamed; a stream that breaks off is the SDK's error; and the refusals there are
// Anthropic's errors, which the SDK reads, and the proxy's refusal of a body too large,
// which is in the form the API answers the same path in. What the routes answer, member
// by member, and the guess the count says, are the API's tests'
// (apps/api/tests/test_messages_api.py).
import { randomInt } from "node:crypto";

import Anthropic, { APIError, AuthenticationError } from "@anthropic-ai/sdk";

import { anAccountsKeys, make } from "./api-keys";
import { expect, test } from "./chat";

// The SDK reads its settings from the environment too: a token, an address, headers to
// add to every request. None of the shell's may reach the stack, or change what a test
// sends: each is taken out of this process, as the API's own test of the Python SDK
// takes them out of its own.
for (const name of Object.keys(process.env)) {
  if (name.startsWith("ANTHROPIC_")) {
    Reflect.deleteProperty(process.env, name);
  }
}

/** Anthropic's SDK with `key`, at the stack at `baseURL`: the SDK adds `/v1/messages`
 * itself. Never without the stack's address: given none, or an empty one, the SDK asks
 * Anthropic's own servers, and would send them the key. */
function messagesAt(key: string, baseURL: string | undefined): Anthropic {
  if (!baseURL) {
    throw new Error(
      "The stack's address is missing: nothing is asked without it.",
    );
  }
  return new Anthropic({ apiKey: key, baseURL, maxRetries: 0 });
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

/** One question, as Anthropic's API takes a conversation of it. */
function question(text: string): { role: "user"; content: string }[] {
  return [{ role: "user", content: text }];
}

/** The proxy's refusal of a body too large, as the API's routes have it said. */
const TOO_MUCH =
  "This is too much to send at once: Actio takes at most 2 MB in one request.";

/** Two and a half million bytes: more than the proxy lets through in one request, which
 * it refuses before any of it reaches the API. */
const TOO_LARGE = {
  data: "a".repeat(2_500_000),
  headers: { "Content-Type": "application/json" },
};

test("a key made in the page counts a request's tokens with Anthropic's SDK, through the proxy, and the count costs nothing", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = messagesAt(await make(keys, "SDK"), baseURL);

  const count = await sdk.messages.countTokens({
    model: "standard",
    messages: question("Name a bike part."),
  });
  const again = await sdk.messages.countTokens({
    model: "standard",
    messages: question("Name a bike part."),
  });
  const withInstructions = await sdk.messages.countTokens({
    model: "standard",
    system: "Answer in one word.",
    messages: question("Name a bike part."),
  });

  expect(Object.keys(count)).toEqual(["input_tokens"]);
  expect(Number.isInteger(count.input_tokens)).toBe(true);
  expect(count.input_tokens).toBeGreaterThan(0);
  // Each count names its request, which the SDK reads from `request-id` as the
  // answer's `_request_id`, not enumerated with its members (ADR 0050).
  expect(count._request_id).toMatch(REQUEST_ID);
  expect(again._request_id).toMatch(REQUEST_ID);
  expect(again._request_id).not.toBe(count._request_id);
  // A guess, the same each time, and the instructions are counted too.
  expect(again.input_tokens).toBe(count.input_tokens);
  expect(withInstructions.input_tokens).toBeGreaterThan(count.input_tokens);
  // What the page reads, with its session: nothing used, and nothing held.
  const usage = await page.request.get("/api/usage");
  expect(usage.status()).toBe(200);
  const { windows } = (await usage.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  expect(windows.find((window) => window.name === "session")).toMatchObject({
    used: 0,
    reserved: 0,
  });
});

test("a key made in the page is given a whole message with Anthropic's SDK, which the account's usage and the key's spent count", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = messagesAt(await make(keys, "SDK"), baseURL);

  const sent = Date.now();
  const {
    data: answered,
    response,
    request_id: requestId,
  } = await sdk.messages
    .create({
      model: "standard",
      max_tokens: 64,
      messages: question("Name a bike part."),
    })
    .withResponse();
  const received = Date.now();

  // The SDK reads the request's id from `request-id`, through the proxy: the one the
  // message's own id ends with, and the API's log names the request by (ADR 0050).
  expect(requestId).toMatch(REQUEST_ID);
  expect(answered.id).toBe(`msg_${requestId ?? ""}`);
  expect(response.headers.get("x-request-id")).toBeNull();

  // Through the proxy, what the message's take left of the key's pace, in Anthropic's
  // names alone: the stack's 20 a minute, this key's first, so 19 left, and the bucket
  // full again a token's 3 seconds later, said as a moment, at whole seconds rounded up.
  expect(response.headers.get("anthropic-ratelimit-requests-limit")).toBe("20");
  expect(response.headers.get("anthropic-ratelimit-requests-remaining")).toBe(
    "19",
  );
  const reset = response.headers.get("anthropic-ratelimit-requests-reset");
  expect(reset).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
  // The stack's clock is the machine's, by a few seconds either way at the most.
  const fullAgain = Date.parse(reset ?? "");
  expect(fullAgain).toBeGreaterThanOrEqual(sent - 5_000);
  expect(fullAgain).toBeLessThanOrEqual(received + 10_000);
  expect(response.headers.get("x-ratelimit-limit-requests")).toBeNull();
  // And the account's usage once the message is counted, by the names a chat
  // completion's says it in (ADR 0049): the stack's 500 credits a session and 5,000 a
  // week, a credit a word, less what the message's own usage says it cost, this new
  // account's first; the session it opened starting over five hours on.
  const cost = answered.usage.input_tokens + answered.usage.output_tokens;
  expect(response.headers.get("x-usage-cost")).toBe(String(cost));
  expect(response.headers.get("x-usage-session-limit")).toBe("500");
  expect(response.headers.get("x-usage-session-remaining")).toBe(
    String(500 - cost),
  );
  expect(response.headers.get("x-usage-week-limit")).toBe("5000");
  expect(response.headers.get("x-usage-week-remaining")).toBe(
    String(5000 - cost),
  );
  const fiveHours = 5 * 60 * 60 * 1_000;
  const startsOver = Date.parse(
    response.headers.get("x-usage-session-reset") ?? "",
  );
  expect(startsOver).toBeGreaterThanOrEqual(sent + fiveHours - 5_000);
  expect(startsOver).toBeLessThanOrEqual(received + fiveHours + 10_000);
  expect(response.headers.get("x-usage-week-reset")).toMatch(
    /^\d{4}-\d{2}-\d{2}T00:00:00Z$/,
  );

  expect(answered.id).toMatch(/^msg_/);
  expect(answered.type).toBe("message");
  expect(answered.role).toBe("assistant");
  expect(answered.model).toBe("standard");
  expect(answered.content).toEqual([
    { type: "text", text: "Echo: Name a bike part." },
  ]);
  expect(answered.stop_reason).toBe("end_turn");
  expect(answered.stop_sequence).toBeNull();
  // The fake counts a word as a token: four read, five written.
  expect(answered.usage).toEqual({
    input_tokens: 4,
    output_tokens: 5,
    cache_creation_input_tokens: 0,
    cache_read_input_tokens: 0,
  });
  // What the page reads, with its session: a credit a word here, counted once for the
  // account and once for its key, one request.
  const usage = await page.request.get("/api/usage");
  expect(usage.status()).toBe(200);
  const { windows } = (await usage.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  expect(windows.find((window) => window.name === "session")).toMatchObject({
    used: 9,
    reserved: 0,
  });
  const listed = await page.request.get("/api/keys");
  expect(listed.status()).toBe(200);
  const { keys: spent } = (await listed.json()) as {
    keys: { name: string; spent: unknown }[];
  };
  expect(spent.map((key) => ({ name: key.name, spent: key.spent }))).toEqual([
    { name: "SDK", spent: { credits: 9, requests: 1 } },
  ]);
});

test("a streamed message arrives through the proxy as it is written, as an event stream, with its usage, which the account's usage and the key's spent count", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = messagesAt(await make(keys, "SDK"), baseURL);
  const asked = question("[[pace: 0.25]] Name three bike parts.");

  // The fake writes a piece every quarter of a second: five pieces of words.
  const { data: stream, response } = await sdk.messages
    .create({
      model: "standard",
      max_tokens: 64,
      messages: asked,
      stream: true,
    })
    .withResponse();
  let words = "";
  const arrived: number[] = [];
  let guessed: unknown = null;
  let counted: unknown = null;
  for await (const event of stream) {
    if (event.type === "message_start") guessed = event.message.usage;
    if (
      event.type === "content_block_delta" &&
      event.delta.type === "text_delta"
    ) {
      words += event.delta.text;
      arrived.push(Date.now());
    }
    if (event.type === "message_delta") counted = event.usage;
  }
  const count = await sdk.messages.countTokens({
    model: "standard",
    messages: asked,
  });

  expect(response.headers.get("content-type")).toBe(
    "text/event-stream; charset=utf-8",
  );
  // Asked for gzip, as Node's fetch asks for every request of the SDK's, a streamed one
  // too, and passed on as it is: each piece at once.
  expect(response.headers.get("content-encoding")).toBeNull();
  expect(words).toBe("Echo: Name three bike parts.");
  expect(arrived).toHaveLength(5);
  // The fake wrote its first piece and its last a second apart: an answer cut up once it
  // was whole would have come all at once.
  expect((arrived.at(-1) ?? 0) - (arrived[0] ?? 0)).toBeGreaterThan(500);
  // At its start, Actio's guess at what the model reads, the count's; at its end, what
  // was counted: the fake counts a word as a token, its directive's two among them, six
  // read and five written.
  expect(guessed).toEqual({
    input_tokens: count.input_tokens,
    output_tokens: 0,
    cache_creation_input_tokens: 0,
    cache_read_input_tokens: 0,
  });
  expect(counted).toEqual({
    input_tokens: 6,
    output_tokens: 5,
    cache_creation_input_tokens: 0,
    cache_read_input_tokens: 0,
  });
  // What the page reads, with its session: a credit a word here, counted once for the
  // account and once for its key, one request.
  const usage = await page.request.get("/api/usage");
  expect(usage.status()).toBe(200);
  const { windows } = (await usage.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  expect(windows.find((window) => window.name === "session")).toMatchObject({
    used: 11,
    reserved: 0,
  });
  const listed = await page.request.get("/api/keys");
  expect(listed.status()).toBe(200);
  const { keys: spent } = (await listed.json()) as {
    keys: { name: string; spent: unknown }[];
  };
  expect(spent.map((key) => ({ name: key.name, spent: key.spent }))).toEqual([
    { name: "SDK", spent: { credits: 11, requests: 1 } },
  ]);
});

/** A program's own tool, which the fake calls when a question says `[[call: …]]`. */
const WEATHER = {
  name: "get_weather",
  description: "The weather in a city, now.",
  input_schema: {
    type: "object" as const,
    properties: { city: { type: "string" } },
    required: ["city"],
  },
};

test("a program's loop of tools runs through the proxy streamed: the call read whole by the SDK's helper, and its result sent back, answered", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = messagesAt(await make(keys, "SDK"), baseURL);
  const asked = question('[[call: get_weather {"city": "Izmir"}]] Weather?');

  // The fake streams the arguments in fragments: the call comes whole, in one block,
  // its input in one delta, which the helper makes an object of.
  const called = await sdk.messages
    .stream({
      model: "standard",
      max_tokens: 64,
      messages: asked,
      tools: [WEATHER],
    })
    .finalMessage();
  expect(called.stop_reason).toBe("tool_use");
  expect(called.content).toEqual([
    {
      type: "tool_use",
      id: "call_fake_000001",
      name: "get_weather",
      input: { city: "Izmir" },
    },
  ]);

  // The program runs the tool, and sends back the answer that called it, as the SDK
  // gave it, and the result: the fake echoes a tool's result.
  const answered = await sdk.messages
    .stream({
      model: "standard",
      max_tokens: 64,
      tools: [WEATHER],
      messages: [
        ...asked,
        { role: "assistant", content: called.content },
        {
          role: "user",
          content: [
            {
              type: "tool_result",
              tool_use_id: "call_fake_000001",
              content: "18 degrees",
            },
          ],
        },
      ],
    })
    .finalMessage();
  expect(answered.content).toEqual([
    { type: "text", text: "Echo: 18 degrees" },
  ]);
  expect(answered.stop_reason).toBe("end_turn");
});

test("a streamed message that breaks off after its first words is the SDK's error, with no status", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = messagesAt(await make(keys, "SDK"), baseURL);

  // The fake streams two pieces, and its stream ends without finishing.
  const stream = await sdk.messages.create({
    model: "standard",
    max_tokens: 64,
    messages: question("[[drop: 2]] Name three bike parts."),
    stream: true,
  });
  let words = "";
  const brokeOff = await refusal(
    (async () => {
      for await (const event of stream) {
        if (
          event.type === "content_block_delta" &&
          event.delta.type === "text_delta"
        ) {
          words += event.delta.text;
        }
      }
    })(),
  );

  expect(words).toBe("Echo: Name ");
  expect(brokeOff).toBeInstanceOf(APIError);
  expect(brokeOff).toMatchObject({
    status: undefined,
    type: "api_error",
    apiMessage:
      "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
    // The stream's `error` event says no id: the SDK reads the stream's `request-id`
    // header for it (ADR 0050).
    requestID: expect.stringMatching(REQUEST_ID),
  });
});

test("a key no row has is the SDK's authentication error, and a body too large for the proxy is Anthropic's error", async ({
  baseURL,
  request,
}) => {
  const unknown = await refusal(
    messagesAt(neverMade(), baseURL).messages.countTokens({
      model: "standard",
      messages: question("Name a bike part."),
    }),
  );
  expect(unknown).toBeInstanceOf(AuthenticationError);
  expect(unknown).toMatchObject({
    status: 401,
    type: "authentication_error",
    apiMessage: "This API key isn't known: it may be mistyped, or revoked.",
    // Named as it came in, before its key was looked at (ADR 0050).
    requestID: expect.stringMatching(REQUEST_ID),
  });

  // The proxy refuses it before any of it reaches the API: it names no request.
  const tooLarge = await request.post("/v1/messages/count_tokens", TOO_LARGE);
  expect(tooLarge.status()).toBe(413);
  expect(tooLarge.headers()["content-type"]).toBe("application/json");
  expect(tooLarge.headers()["request-id"]).toBeUndefined();
  expect(await tooLarge.json()).toEqual({
    type: "error",
    error: { type: "request_too_large", message: TOO_MUCH },
  });
});

test("the proxy refuses a body too large in the form the API answers the same path in: OpenAI's at /v1/Messages/ and /v1//messages/, and Anthropic's below /v1/messages/", async ({
  baseURL,
  request,
}) => {
  // The proxy sends all three to the API, and the API takes a path for the messages' by
  // its text: neither of the first two is, and each is the rest of the gateway's.
  const origin = new URL(baseURL ?? "").origin;
  for (const path of [
    "/v1/Messages/count_tokens",
    "/v1//messages/count_tokens",
  ]) {
    const missing = await request.get(`${origin}${path}`);
    expect(missing.status(), path).toBe(404);
    expect(missing.headers()["content-type"], path).toBe("application/json");
    expect(await missing.json(), path).toEqual({
      error: {
        message: "Not Found",
        type: "invalid_request_error",
        param: null,
        code: null,
      },
    });
    const refused = await request.post(`${origin}${path}`, TOO_LARGE);
    expect(refused.status(), path).toBe(413);
    expect(refused.headers()["content-type"], path).toBe("application/json");
    expect(await refused.json(), path).toEqual({
      error: {
        message: TOO_MUCH,
        type: "invalid_request_error",
        param: null,
        code: null,
      },
    });
  }

  const nowhere = `${origin}/v1/messages/nothing/here`;
  const missing = await request.get(nowhere);
  expect(missing.status()).toBe(404);
  expect(missing.headers()["content-type"]).toBe("application/json");
  // The API's own answer names its request, in its header and its body (ADR 0050).
  const named = missing.headers()["request-id"];
  expect(named).toMatch(REQUEST_ID);
  expect(await missing.json()).toEqual({
    type: "error",
    error: { type: "not_found_error", message: "Not Found" },
    request_id: named,
  });
  const refused = await request.post(nowhere, TOO_LARGE);
  expect(refused.status()).toBe(413);
  expect(refused.headers()["content-type"]).toBe("application/json");
  expect(await refused.json()).toEqual({
    type: "error",
    error: { type: "request_too_large", message: TOO_MUCH },
  });
});
