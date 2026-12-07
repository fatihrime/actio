// @vitest-environment node
//
// The developer gateway's responses, whole and streamed, read by OpenAI's JavaScript SDK,
// which a program written for OpenAI's Responses API reads them with (ADR 0052), their
// calls of a program's functions among them.
//
// The files in apps/api/tests/fixtures/gateway/ are recorded from the API, and a Python
// test fails when the gateway stops answering exactly them. Here the SDK reads the same
// files, at a `fetch` that answers with one: a whole response through
// `responses.create()`, and a stream through `create({ stream: true })`, which hands on
// each event, and through its helper, whose `finalResponse()` makes the whole response of
// them. So a response the SDK would read otherwise fails here. Only the files whose name
// starts with `response` are read: those are this form's.
//
// In Node, as a program runs: in the simulated page the SDK refuses to run, taking it for
// a browser.
import OpenAI from "openai";
import type { Response } from "openai/resources/responses/responses";
import { describe, expect, it } from "vitest";

import { answeredAtTheGateway } from "../recorded";

/** The SDK, answered with the recorded file `name` whatever it asks: no API, and no key
 * of anyone's. */
function replaying(name: string): OpenAI {
  return new OpenAI({
    apiKey: "nobody's",
    baseURL: "http://actio.test/v1",
    maxRetries: 0,
    fetch: () => Promise.resolve(answeredAtTheGateway(name)),
  });
}

const ASKED = { model: "standard", input: "Name three bike parts." };

/** An item of a response, as the SDK read it: its type, its status, and its text, or of
 * a call its name, arguments and what its model's server gave beside it. */
function itemsOf(response: Response): unknown[] {
  return response.output.map((item) => {
    switch (item.type) {
      case "message":
        return {
          type: item.type,
          status: item.status,
          text: item.content
            .map((part) => (part.type === "output_text" ? part.text : ""))
            .join(""),
        };
      case "reasoning":
        return {
          type: item.type,
          text: (item.content ?? []).map((part) => part.text).join(""),
        };
      case "function_call": {
        // A member of the gateway's own, which the SDK's types don't name: kept all the
        // same, to be sent back with the call.
        const beside: unknown = (item as unknown as Record<string, unknown>)
          .extra_content;
        const { type, status, call_id, name, arguments: given } = item;
        const call = { type, status, call_id, name, arguments: given };
        return beside === undefined ? call : { ...call, beside };
      }
      default:
        throw new Error(`An item the gateway never writes: ${item.type}`);
    }
  });
}

/** The tokens the recorded responses were counted by. */
const USAGE = {
  input_tokens: 12,
  input_tokens_details: { cached_tokens: 0, cache_write_tokens: 0 },
  output_tokens: 5,
  output_tokens_details: { reasoning_tokens: 0 },
  total_tokens: 17,
};

const IZMIR = {
  type: "function_call",
  status: "completed",
  call_id: "call_1",
  name: "get_weather",
  arguments: '{"city":"Izmir"}',
};

const WHOLE: Record<string, [string, unknown, unknown[]]> = {
  "response.json": [
    "completed",
    null,
    [
      {
        type: "message",
        status: "completed",
        text: "A chain, a crank and a saddle.",
      },
    ],
  ],
  "response_thought.json": [
    "completed",
    null,
    [
      { type: "reasoning", text: "Two and two." },
      { type: "message", status: "completed", text: "Four." },
    ],
  ],
  "response_cut_off.json": [
    "incomplete",
    { reason: "max_output_tokens" },
    [{ type: "message", status: "incomplete", text: "One, two, three" }],
  ],
  "response_called.json": [
    "completed",
    null,
    [
      { type: "reasoning", text: "The weather is a tool's to say." },
      { type: "message", status: "completed", text: "Let me look. " },
      IZMIR,
    ],
  ],
  "response_called_signed.json": [
    "completed",
    null,
    [
      {
        ...IZMIR,
        beside: { google: { thought_signature: "made-up-signature" } },
      },
    ],
  ],
};

describe("a recorded response", () => {
  for (const [name, [status, incomplete, items]] of Object.entries(WHOLE)) {
    it(`${name} is read item by item as it was meant`, async () => {
      const response = await replaying(name).responses.create(ASKED);

      expect(response.id).toMatch(/^resp_/);
      expect(response.object).toBe("response");
      expect(response.model).toBe("standard");
      expect(response.status).toBe(status);
      expect(response.incomplete_details).toEqual(incomplete);
      expect(itemsOf(response)).toEqual(items);
      expect(response.usage).toEqual(USAGE);
    });
  }
});

/** What the SDK made of a recorded stream, event by event. */
interface Streamed {
  sequence: number[];
  words: string;
  thought: string;
  /** Each call, whole in its `response.output_item.done`. */
  calls: string[];
  /** The last event's type, the response's status and its error. */
  last: string;
  status: string | undefined;
  error: unknown;
  models: string[];
}

async function streamed(name: string): Promise<Streamed> {
  const found: Streamed = {
    sequence: [],
    words: "",
    thought: "",
    calls: [],
    last: "",
    status: undefined,
    error: null,
    models: [],
  };
  const stream = await replaying(name).responses.create({
    ...ASKED,
    stream: true,
  });
  for await (const event of stream) {
    found.sequence.push(event.sequence_number);
    found.last = event.type;
    switch (event.type) {
      case "response.output_text.delta":
        found.words += event.delta;
        break;
      case "response.reasoning_text.delta":
        found.thought += event.delta;
        break;
      case "response.output_item.done":
        if (event.item.type === "function_call") {
          found.calls.push(`${event.item.name} ${event.item.arguments}`);
        }
        break;
      case "response.created":
      case "response.completed":
      case "response.incomplete":
      case "response.failed":
        found.status = event.response.status;
        found.error = event.response.error;
        if (!found.models.includes(event.response.model)) {
          found.models.push(event.response.model);
        }
        break;
      default:
        break;
    }
  }
  return found;
}

function answered(words: string, more: Partial<Streamed> = {}): Streamed {
  return {
    sequence: [],
    words,
    thought: "",
    calls: [],
    last: "response.completed",
    status: "completed",
    error: null,
    models: ["standard"],
    ...more,
  };
}

/** A stream that began with "Half an ", and then failed with these words. */
function brokeOff(message: string): Streamed {
  return answered("Half an ", {
    last: "response.failed",
    status: "failed",
    error: { code: "server_error", message },
  });
}

const STREAMS: Record<string, Streamed> = {
  "response.sse": answered("A chain, a crank and a saddle."),
  "response_thought.sse": answered("Four.", { thought: "Two and two." }),
  "response_stood_in.sse": answered("From the model that stood in.", {
    models: ["second"],
  }),
  "response_cut_off.sse": answered("One, two, three", {
    last: "response.incomplete",
    status: "incomplete",
  }),
  "response_nothing.sse": answered(""),
  "response_broke_off.sse": brokeOff(
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  ),
  "response_stopping.sse": brokeOff(
    "This server is stopping, and the answer wasn't finished. Try again in a moment.",
  ),
  "response_called.sse": answered("Let me look. ", {
    thought: "The weather is a tool's to say.",
    calls: ['get_weather {"city":"Izmir"}'],
  }),
  "response_called_twice.sse": answered("", {
    calls: ['get_weather {"city":"Izmir"}', "get_time {}"],
  }),
  "response_called_signed.sse": answered("", {
    calls: ['get_weather {"city":"Izmir"}'],
  }),
};

describe("a recorded stream of a response", () => {
  for (const [name, expected] of Object.entries(STREAMS)) {
    it(`${name} is read event by event as it was meant`, async () => {
      const read = await streamed(name);

      // Every event numbered, from 0, in its order.
      expect(read.sequence).toEqual(
        read.sequence.map((_number, place) => place),
      );
      expect({ ...read, sequence: [] }).toEqual(expected);
    });
  }
});

for (const [stream, whole] of [
  ["response.sse", "response.json"],
  ["response_thought.sse", "response_thought.json"],
  ["response_called.sse", "response_called.json"],
  ["response_called_signed.sse", "response_called_signed.json"],
] as const) {
  it(`the helper makes of ${stream} the response ${whole} is`, async () => {
    const final = await replaying(stream)
      .responses.stream(ASKED)
      .finalResponse();
    const asked = await replaying(whole).responses.create(ASKED);

    expect(final.id).toBe(asked.id);
    expect(final.status).toBe(asked.status);
    expect(final.output_text).toBe(asked.output_text);
    expect(itemsOf(final)).toEqual(itemsOf(asked));
    expect(final.usage).toEqual(asked.usage);
  });
}

it("the helper ends a stream that ends in response.failed, after its first words, with the failed response", async () => {
  // This SDK's helper, unlike the Python one, gives the last response it was told,
  // where the Python one raises for want of `response.completed`.
  let words = "";
  const helper = replaying("response_broke_off.sse").responses.stream(ASKED);
  helper.on("response.output_text.delta", (event) => {
    words += event.delta;
  });

  const final = await helper.finalResponse();

  expect(words).toBe("Half an ");
  expect(final.status).toBe("failed");
  expect(final.error).toEqual({
    code: "server_error",
    message:
      "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  });
  expect(final.output).toEqual([]);
  expect(final.usage).toBeNull();
});

it("the helper ends a stream of an answer cut at its longest with the incomplete response", async () => {
  // As for a failed one: the last response it was told, where the Python helper raises.
  const final = await replaying("response_cut_off.sse")
    .responses.stream(ASKED)
    .finalResponse();
  const asked = await replaying("response_cut_off.json").responses.create(
    ASKED,
  );

  expect(final.status).toBe("incomplete");
  expect(final.incomplete_details).toEqual({ reason: "max_output_tokens" });
  expect(itemsOf(final)).toEqual(itemsOf(asked));
  expect(final.usage).toEqual(asked.usage);
});
