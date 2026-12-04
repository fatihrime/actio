// @vitest-environment node
//
// The developer gateway's messages, whole and streamed, read by Anthropic's JavaScript
// SDK, which a program written for Anthropic's Messages API reads them with (ADR 0044,
// ADR 0045).
//
// The files in apps/api/tests/fixtures/gateway/ are recorded from the API, and a Python
// test fails when the gateway stops answering exactly them. Here the SDK reads the same
// files, at a `fetch` that answers with one: a whole message through `messages.create()`,
// and a stream through `create({ stream: true })`, which hands on each event, and through
// its helper, whose `finalMessage()` makes the whole message of them. So a message the
// SDK would read otherwise fails here.
//
// In Node, as a program runs: in the simulated page the SDK refuses to run, taking it for
// a browser.
import Anthropic, { APIError } from "@anthropic-ai/sdk";
import { describe, expect, it } from "vitest";

import { answeredAtTheGateway } from "../recorded";

const QUESTION = [{ role: "user" as const, content: "Name three bike parts." }];

/** The SDK, answered with the recorded file `name` whatever it asks: no API, and no key
 * of anyone's. */
function replaying(name: string): Anthropic {
  return new Anthropic({
    apiKey: "nobody's",
    baseURL: "http://actio.test",
    maxRetries: 0,
    fetch: () => Promise.resolve(answeredAtTheGateway(name)),
  });
}

/** What the SDK made of a recorded message, block by block: each its type and its
 * text, and a thought's signature beside it. */
async function read(name: string): Promise<{
  message: Anthropic.Messages.Message;
  blocks: { type: string; text: string; signature?: string }[];
}> {
  const message = await replaying(name).messages.create({
    model: "standard",
    max_tokens: 64,
    messages: QUESTION,
  });
  const blocks = message.content.map((block) => {
    switch (block.type) {
      case "thinking":
        return {
          type: block.type,
          text: block.thinking,
          signature: block.signature,
        };
      case "text":
        return { type: block.type, text: block.text };
      default:
        throw new Error(`A block the gateway never writes: ${block.type}`);
    }
  });
  return { message, blocks };
}

/** The tokens the recorded messages were counted by. */
const USAGE = {
  input_tokens: 12,
  output_tokens: 5,
  cache_creation_input_tokens: 0,
  cache_read_input_tokens: 0,
};

it("message.json is read as a message of one block of words", async () => {
  const { message, blocks } = await read("message.json");

  expect(message.id).toMatch(/^msg_/);
  expect(message.type).toBe("message");
  expect(message.role).toBe("assistant");
  expect(message.model).toBe("standard");
  expect(blocks).toEqual([
    { type: "text", text: "A chain, a crank and a saddle." },
  ]);
  expect(message.stop_reason).toBe("end_turn");
  expect(message.stop_sequence).toBeNull();
  expect(message.usage).toEqual(USAGE);
});

it("message_thought.json is read as a block of the thought, with no signature, then one of the words", async () => {
  const { message, blocks } = await read("message_thought.json");

  expect(blocks).toEqual([
    { type: "thinking", text: "Two and two.", signature: "" },
    { type: "text", text: "Four." },
  ]);
  expect(message.stop_reason).toBe("end_turn");
  expect(message.usage).toEqual(USAGE);
});

/** What the SDK made of a recorded message's stream, event by event. */
interface Streamed {
  /** Each block's place and type, as its start said them. */
  blocks: [number, string][];
  words: string;
  thought: string;
  /** The model, and the tokens it reads, as `message_start` said them. */
  model: string;
  guessed: number;
  /** Why the model stopped, and the tokens counted, as `message_delta` said them. */
  reasons: (string | null)[];
  counted: unknown;
  /** The error it raised, with no status, when it raised one. */
  error: {
    status: number | undefined;
    type: string | undefined;
    apiMessage: string | undefined;
  } | null;
}

async function streamed(name: string): Promise<Streamed> {
  const found: Streamed = {
    blocks: [],
    words: "",
    thought: "",
    model: "",
    guessed: -1,
    reasons: [],
    counted: null,
    error: null,
  };
  try {
    const stream = await replaying(name).messages.create({
      model: "standard",
      max_tokens: 64,
      messages: QUESTION,
      stream: true,
    });
    for await (const event of stream) {
      switch (event.type) {
        case "message_start":
          found.model = event.message.model;
          found.guessed = event.message.usage.input_tokens;
          break;
        case "content_block_start":
          found.blocks.push([event.index, event.content_block.type]);
          break;
        case "content_block_delta":
          if (event.delta.type === "text_delta")
            found.words += event.delta.text;
          if (event.delta.type === "thinking_delta") {
            found.thought += event.delta.thinking;
          }
          break;
        case "message_delta":
          found.reasons.push(event.delta.stop_reason);
          found.counted = event.usage;
          break;
        default:
          break;
      }
    }
  } catch (raised) {
    if (!(raised instanceof APIError)) throw raised;
    found.error = {
      // `instanceof` leaves its type parameter, the status's, as anything.
      status: raised.status as number | undefined,
      type: raised.type ?? undefined,
      apiMessage: raised.apiMessage ?? undefined,
    };
  }
  return found;
}

/** Actio's guess at the question the recorded streams were asked, which `message_start`
 * says, as the count says it; and at the one `message_stood_in.sse` was asked. */
const GUESS = 22;
const GUESS_STOOD_IN = 20;

function answered(words: string, more: Partial<Streamed> = {}): Streamed {
  return {
    blocks: [[0, "text"]],
    words,
    thought: "",
    model: "standard",
    guessed: GUESS,
    reasons: ["end_turn"],
    counted: USAGE,
    error: null,
    ...more,
  };
}

/** A stream that began with "Half an ", and then ended with an error of this type. */
function brokeOff(type: string, apiMessage: string): Streamed {
  return answered("Half an ", {
    reasons: [],
    counted: null,
    error: { status: undefined, type, apiMessage },
  });
}

/** What each recorded stream of a message says, read whole. */
const STREAMS: Record<string, Streamed> = {
  "message.sse": answered("A chain, a crank and a saddle."),
  "message_thought.sse": answered("Four.", {
    blocks: [
      [0, "thinking"],
      [1, "text"],
    ],
    thought: "Two and two.",
  }),
  "message_stood_in.sse": answered("From the model that stood in.", {
    model: "second",
    guessed: GUESS_STOOD_IN,
  }),
  "message_cut_off.sse": answered("One, two, three", {
    reasons: ["max_tokens"],
  }),
  "message_nothing.sse": answered("", {
    blocks: [],
    counted: { ...USAGE, output_tokens: 0 },
  }),
  "message_broke_off.sse": brokeOff(
    "api_error",
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  ),
  "message_stopping.sse": brokeOff(
    "overloaded_error",
    "This server is stopping, and the answer wasn't finished. Try again in a moment.",
  ),
};

describe("a recorded stream of a message", () => {
  for (const [name, expected] of Object.entries(STREAMS)) {
    it(`${name} is read event by event as it was meant`, async () => {
      expect(await streamed(name)).toEqual(expected);
    });
  }
});

/** What the gateway answers of a message, member by member, as the SDK read it. */
function answers(message: Anthropic.Messages.Message): unknown {
  const { id, type, role, model, content, stop_reason, stop_sequence, usage } =
    message;
  return {
    id,
    type,
    role,
    model,
    content,
    stop_reason,
    stop_sequence,
    usage,
  };
}

for (const [stream, whole] of [
  ["message.sse", "message.json"],
  ["message_thought.sse", "message_thought.json"],
] as const) {
  it(`the helper makes of ${stream} the message ${whole} is`, async () => {
    // The helper takes all four counters of `message_delta` over those `message_start`
    // said: its final message has the tokens counted, and not the guess.
    const final = await replaying(stream)
      .messages.stream({
        model: "standard",
        max_tokens: 64,
        messages: QUESTION,
      })
      .finalMessage();
    const asked = await replaying(whole).messages.create({
      model: "standard",
      max_tokens: 64,
      messages: QUESTION,
    });

    expect(answers(final)).toEqual(answers(asked));
  });
}

it("the helper raises an error's stream as the SDK's error, with no status", async () => {
  await expect(
    replaying("message_broke_off.sse")
      .messages.stream({
        model: "standard",
        max_tokens: 64,
        messages: QUESTION,
      })
      .finalMessage(),
  ).rejects.toMatchObject({
    status: undefined,
    type: "api_error",
    apiMessage:
      "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  });
});
