// The developer gateway's messages' paths through the whole stack (ADR 0043): a key made
// in the account's place on the page counts a request's tokens with Anthropic's own
// JavaScript SDK, pointed at the stack's address and trying nothing twice, which costs
// the account nothing; and the refusals there are Anthropic's errors, which the SDK
// reads, the proxy's refusal of a body too large among them, which is in the form the
// API answers the same path in. What the route answers, member by member, and the guess
// it says, are the API's tests' (apps/api/tests/test_messages_api.py).
import { randomInt } from "node:crypto";

import Anthropic, { AuthenticationError } from "@anthropic-ai/sdk";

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
    requestID: null,
  });

  const tooLarge = await request.post("/v1/messages/count_tokens", TOO_LARGE);
  expect(tooLarge.status()).toBe(413);
  expect(tooLarge.headers()["content-type"]).toBe("application/json");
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
  expect(await missing.json()).toEqual({
    type: "error",
    error: { type: "not_found_error", message: "Not Found" },
  });
  const refused = await request.post(nowhere, TOO_LARGE);
  expect(refused.status()).toBe(413);
  expect(refused.headers()["content-type"]).toBe("application/json");
  expect(await refused.json()).toEqual({
    type: "error",
    error: { type: "request_too_large", message: TOO_MUCH },
  });
});
