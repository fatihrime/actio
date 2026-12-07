// The developer gateway's responses through the whole stack (ADR 0052): a key made in the
// account's place on the page is given a response of the fake model's with OpenAI's own
// JavaScript SDK, pointed at the stack's address with /v1 and trying nothing twice, as
// OpenAI's Responses API gives one, whole and streamed through the proxy as it is
// written, which the account's usage counts, and which says the key's pace in OpenAI's
// headers and names its request by the id the SDK reads; and a program's loop of a
// function runs through it, the fake's `[[call: …]]` read as the SDK's item and sent back
// with its result. What the route answers, member by member, is the API's tests'
// (apps/api/tests/test_responses_api.py).
import OpenAI from "openai";

import { anAccountsKeys, make } from "./api-keys";
import { expect, test } from "./chat";

// The SDK reads its settings from the environment too: a key, an address, a project.
// None of the shell's may reach the stack, or change what a test sends: each is taken out
// of this process.
for (const name of Object.keys(process.env)) {
  if (name.startsWith("OPENAI_")) {
    Reflect.deleteProperty(process.env, name);
  }
}

/** OpenAI's SDK with `key`, at the gateway of the stack at `baseURL`. Never without the
 * stack's address: given none, the SDK asks OpenAI's own servers, and would send them
 * the key. */
function responsesAt(key: string, baseURL: string | undefined): OpenAI {
  if (!baseURL) {
    throw new Error(
      "The stack's address is missing: nothing is asked without it.",
    );
  }
  return new OpenAI({ apiKey: key, baseURL: `${baseURL}/v1`, maxRetries: 0 });
}

/** A request's id, as every answer under `/v1/` names its request (ADR 0050). */
const REQUEST_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

test("a key made in the page is given a whole response with OpenAI's SDK, which the account's usage counts", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = responsesAt(await make(keys, "SDK"), baseURL);

  const {
    data: answered,
    response,
    request_id: requestId,
  } = await sdk.responses
    .create({ model: "standard", input: "Name a bike part." })
    .withResponse();

  // Through the proxy, the request's id the response's own id ends with, and what its
  // take left of the key's pace, in OpenAI's names: the stack's 20 a minute, 19 left.
  expect(requestId).toMatch(REQUEST_ID);
  expect(answered.id).toBe(`resp_${requestId ?? ""}`);
  expect(response.headers.get("x-ratelimit-limit-requests")).toBe("20");
  expect(response.headers.get("x-ratelimit-remaining-requests")).toBe("19");
  expect(response.headers.get("anthropic-ratelimit-requests-limit")).toBeNull();

  expect(answered.object).toBe("response");
  expect(answered.status).toBe("completed");
  expect(answered.model).toBe("standard");
  expect(answered.output_text).toBe("Echo: Name a bike part.");
  expect(answered.output.map((item) => item.type)).toEqual(["message"]);
  const usage = answered.usage;
  expect(usage?.total_tokens).toBe(
    (usage?.input_tokens ?? 0) + (usage?.output_tokens ?? 0),
  );
  const cost = usage?.total_tokens ?? 0;
  expect(cost).toBeGreaterThan(0);
  expect(response.headers.get("x-usage-cost")).toBe(String(cost));

  // What the page reads, with its session: a credit a word here.
  const read = await page.request.get("/api/usage");
  expect(read.status()).toBe(200);
  const { windows } = (await read.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  expect(windows.find((window) => window.name === "session")).toMatchObject({
    used: cost,
    reserved: 0,
  });
});

test("a streamed response arrives through the proxy as it is written, its events numbered, and ends whole and counted", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = responsesAt(await make(keys, "SDK"), baseURL);

  // The fake writes a piece every quarter of a second: five pieces of words.
  const { data: stream, response } = await sdk.responses
    .create({
      model: "standard",
      input: "[[pace: 0.25]] Name three bike parts.",
      stream: true,
    })
    .withResponse();
  let words = "";
  const arrived: number[] = [];
  const kinds: string[] = [];
  const numbered: number[] = [];
  let last: OpenAI.Responses.Response | null = null;
  for await (const event of stream) {
    kinds.push(event.type);
    numbered.push(event.sequence_number);
    if (event.type === "response.output_text.delta") {
      words += event.delta;
      arrived.push(Date.now());
    }
    if (event.type === "response.completed") last = event.response;
  }

  expect(response.headers.get("content-type")).toBe(
    "text/event-stream; charset=utf-8",
  );
  expect(response.headers.get("content-encoding")).toBeNull();
  expect(words).toBe("Echo: Name three bike parts.");
  expect(arrived).toHaveLength(5);
  // The fake wrote its first piece and its last a second apart: an answer cut up once it
  // was whole would have come all at once.
  expect((arrived.at(-1) ?? 0) - (arrived[0] ?? 0)).toBeGreaterThan(500);
  expect(numbered).toEqual(numbered.map((_number, place) => place));
  expect(kinds.slice(0, 2)).toEqual([
    "response.created",
    "response.in_progress",
  ]);
  expect(kinds.at(-1)).toBe("response.completed");
  expect(last?.status).toBe("completed");
  // The response as the event has it, its items' words: `output_text` is the SDK's own,
  // which a raw event's response doesn't have.
  const whole = (last?.output ?? [])
    .flatMap((item) => (item.type === "message" ? item.content : []))
    .map((part) => (part.type === "output_text" ? part.text : ""))
    .join("");
  expect(whole).toBe("Echo: Name three bike parts.");
  const cost = last?.usage?.total_tokens ?? 0;
  expect(cost).toBeGreaterThan(0);

  const read = await page.request.get("/api/usage");
  const { windows } = (await read.json()) as {
    windows: { name: string; used: number; reserved: number }[];
  };
  expect(windows.find((window) => window.name === "session")).toMatchObject({
    used: cost,
    reserved: 0,
  });
});

/** A program's own function, which the fake calls when a question says `[[call: …]]`. */
const WEATHER = {
  type: "function" as const,
  name: "get_weather",
  description: "The weather in a city, now.",
  parameters: {
    type: "object",
    properties: { city: { type: "string" } },
    required: ["city"],
  },
  strict: false,
};

test("a program's loop of a function runs through the proxy: the call read as the SDK's item, and its result sent back, answered", async ({
  chat,
  page,
  baseURL,
}) => {
  const { keys } = await anAccountsKeys(chat, page);
  const sdk = responsesAt(await make(keys, "SDK"), baseURL);
  const asked = [
    {
      role: "user" as const,
      content: '[[call: get_weather {"city": "Izmir"}]] Weather?',
    },
  ];

  // Streamed, read whole by the SDK's helper: the fake streams the arguments in
  // fragments, and the call comes whole, an item of its own.
  const called = await sdk.responses
    .stream({ model: "standard", input: asked, tools: [WEATHER] })
    .finalResponse();
  const calls = called.output.filter((item) => item.type === "function_call");
  expect(calls).toHaveLength(1);
  const [call] = calls;
  expect(call).toMatchObject({
    type: "function_call",
    status: "completed",
    call_id: "call_fake_000001",
    name: "get_weather",
  });
  expect(JSON.parse(call?.arguments ?? "")).toEqual({ city: "Izmir" });

  // The program runs the function, and sends back the answer's items as the SDK gave
  // them, and the result: the fake echoes a function's result.
  const sentBack = called.output.flatMap((item) =>
    item.type === "message" || item.type === "function_call" ? [item] : [],
  );
  expect(sentBack).toHaveLength(called.output.length);
  const answered = await sdk.responses.create({
    model: "standard",
    tools: [WEATHER],
    input: [
      ...asked,
      ...sentBack,
      {
        type: "function_call_output",
        call_id: call?.call_id ?? "",
        output: "18 degrees",
      },
    ],
  });
  expect(answered.output_text).toBe("Echo: 18 degrees");
  expect(answered.status).toBe("completed");
});
