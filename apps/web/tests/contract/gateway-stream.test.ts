// @vitest-environment node
//
// The developer gateway's chat completions, read by OpenAI's JavaScript SDK, which a
// program written for OpenAI's API reads them with (ADR 0036).
//
// The files in apps/api/tests/fixtures/gateway/ are recorded from the API, and a Python
// test fails when the gateway stops answering exactly them. Here the SDK reads the same
// files, at a `fetch` that answers with one: through `create({ stream: true })`, which
// hands on each chunk, and through its helper, whose `finalChatCompletion()` makes the
// whole answer of them, the calls of a program's tools among them (ADR 0037), with the
// thought's signature a call may have beside its function (ADR 0038). So a stream the
// SDK would read otherwise fails here.
//
// In Node, as a program runs: in the simulated page the SDK refuses to run, taking it for
// a browser.
import OpenAI, { APIError } from "openai";
import { LengthFinishReasonError } from "openai/core/error";
import type { CompletionUsage } from "openai/resources/completions";
import { describe, expect, it } from "vitest";

import { answeredAtTheGateway } from "../recorded";

const QUESTION = [{ role: "user" as const, content: "Name three bike parts." }];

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

/** What the SDK made of a recorded stream, chunk by chunk. */
interface Read {
  words: string;
  thought: string;
  reasons: string[];
  models: string[];
  usage: CompletionUsage | null;
  withoutAChoice: number;
  /** The error it raised, with no status, when it raised one. */
  error: {
    message: string;
    type: string | undefined;
    code: string | null | undefined;
    status: number | undefined;
  } | null;
  /** Each call of a tool, as its chunk had it, whole. */
  calls: Call[];
}

interface Call {
  index: number;
  id: string | undefined;
  type: string | undefined;
  name: string | undefined;
  arguments: string | undefined;
}

async function read(name: string): Promise<Read> {
  const found: Read = {
    words: "",
    thought: "",
    reasons: [],
    models: [],
    usage: null,
    withoutAChoice: 0,
    error: null,
    calls: [],
  };
  try {
    const stream = await replaying(name).chat.completions.create({
      model: "standard",
      messages: QUESTION,
      stream: true,
    });
    for await (const chunk of stream) {
      if (!found.models.includes(chunk.model)) found.models.push(chunk.model);
      if (chunk.usage) found.usage = chunk.usage;
      const [choice] = chunk.choices;
      if (choice === undefined) {
        found.withoutAChoice += 1;
        continue;
      }
      found.words += choice.delta.content ?? "";
      // A member of the gateway's own, which the SDK hands on as it came.
      const { reasoning } = choice.delta as { reasoning?: string };
      found.thought += reasoning ?? "";
      for (const call of choice.delta.tool_calls ?? []) {
        found.calls.push({
          index: call.index,
          id: call.id,
          type: call.type,
          name: call.function?.name,
          arguments: call.function?.arguments,
        });
      }
      if (choice.finish_reason) found.reasons.push(choice.finish_reason);
    }
  } catch (raised) {
    if (!(raised instanceof APIError)) throw raised;
    found.error = {
      message: raised.message,
      type: raised.type,
      code: raised.code,
      // `instanceof` leaves its type parameter, the status's, as anything.
      status: raised.status as number | undefined,
    };
  }
  return found;
}

const WORDS = "A chain, a crank and a saddle.";
const USAGE = {
  prompt_tokens: 12,
  completion_tokens: 5,
  total_tokens: 17,
  prompt_tokens_details: { cached_tokens: 0 },
};
/** The call of the program's tool in the recorded answers that call one, in its chunk. */
const WEATHER_CALL: Call = {
  index: 0,
  id: "call_1",
  type: "function",
  name: "get_weather",
  arguments: '{"city":"Izmir"}',
};
/** The program's tool, as it offers it. */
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

/** What each recorded stream says, read whole. */
const STREAMS: Record<string, Read> = {
  "words.sse": answer(WORDS),
  "usage.sse": { ...answer(WORDS), usage: USAGE, withoutAChoice: 1 },
  "thought.sse": { ...answer("Four."), thought: "Two and two." },
  "stood_in.sse": {
    ...answer("From the model that stood in."),
    models: ["second"],
  },
  "cut_off.sse": { ...answer("One, two, three"), reasons: ["length"] },
  "nothing.sse": answer(""),
  "broke_off.sse": brokeOff(
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
    "server_error",
  ),
  "stopping.sse": brokeOff(
    "This server is stopping, and the answer wasn't finished. Try again in a moment.",
    "service_unavailable_error",
  ),
  "called.sse": {
    ...answer("Let me look. "),
    thought: "The weather is a tool's to say.",
    reasons: ["tool_calls"],
    calls: [WEATHER_CALL],
  },
  "called_twice.sse": {
    ...answer(""),
    reasons: ["tool_calls"],
    usage: USAGE,
    withoutAChoice: 1,
    calls: [
      WEATHER_CALL,
      {
        index: 1,
        id: "call_2",
        type: "function",
        name: "get_time",
        arguments: "{}",
      },
    ],
  },
  "called_signed.sse": {
    ...answer(""),
    reasons: ["tool_calls"],
    calls: [WEATHER_CALL],
  },
};

/** What the recorded call of `called_signed.sse` and `called_signed.json` holds beside
 * its function: the thought's signature its model's server gave with it (ADR 0038). */
const SIGNED = { google: { thought_signature: "made-up-signature" } };

/** A call's member that the SDK has no field for, as it kept it. */
function extraOf(call: unknown): unknown {
  return (call as { extra_content?: unknown }).extra_content;
}

function answer(words: string): Read {
  return {
    words,
    thought: "",
    reasons: ["stop"],
    models: ["standard"],
    usage: null,
    withoutAChoice: 0,
    error: null,
    calls: [],
  };
}

/** A stream that began with "Half an ", and then ended with an error of this type. */
function brokeOff(message: string, type: string): Read {
  return {
    ...answer("Half an "),
    reasons: [],
    error: { message, type, code: null, status: undefined },
  };
}

describe("a recorded stream of the gateway's", () => {
  for (const [name, expected] of Object.entries(STREAMS)) {
    it(`${name} is read chunk by chunk as it was meant`, async () => {
      expect(await read(name)).toEqual(expected);
    });
  }
});

it("the helper makes of a stream with its usage what the same answer asked whole is", async () => {
  const final = await replaying("usage.sse")
    .chat.completions.stream({
      model: "standard",
      messages: QUESTION,
      stream_options: { include_usage: true },
    })
    .finalChatCompletion();
  const whole = await replaying("whole.json").chat.completions.create({
    model: "standard",
    messages: QUESTION,
  });

  for (const answered of [final, whole]) {
    expect(answered.model).toBe("standard");
    expect(answered.choices).toHaveLength(1);
    expect(answered.choices[0]?.message.content).toBe(WORDS);
    expect(answered.choices[0]?.finish_reason).toBe("stop");
    expect(answered.usage).toEqual(USAGE);
  }
  expect(final.id).toBe(whole.id);
});

it("the helper's final message has a thought's last piece alone, and the chunks all of it", async () => {
  // The SDK assigns a member it doesn't know, as `reasoning` is to it, from each chunk in
  // turn. The getting-started page says so, and that a program reads the whole thought
  // from the chunks: this fails when a newer SDK does otherwise. The Python SDK's helper
  // has all of it (`apps/api/tests/test_gateway_sdk.py`).
  const final = await replaying("thought.sse")
    .chat.completions.stream({ model: "standard", messages: QUESTION })
    .finalChatCompletion();
  const { reasoning } = (final.choices[0]?.message ?? {}) as {
    reasoning?: string;
  };

  expect((await read("thought.sse")).thought).toBe("Two and two.");
  expect(reasoning).toBe("and two.");
});

it("the helper gives a cut answer as it is, and throws for one only with a tool marked strict", async () => {
  // What the getting-started page says of this SDK, beside the Python one's helper, which
  // raises for every answer cut for its length.
  const cut = () => replaying("cut_off.sse").chat.completions;
  const strict = {
    ...WEATHER,
    function: {
      ...WEATHER.function,
      strict: true,
      parameters: {
        ...WEATHER.function.parameters,
        additionalProperties: false,
      },
    },
  };

  for (const tools of [undefined, [WEATHER]]) {
    const final = await cut()
      .stream({ model: "standard", messages: QUESTION, tools })
      .finalChatCompletion();
    expect(final.choices[0]?.finish_reason).toBe("length");
    expect(final.choices[0]?.message.content).toBe("One, two, three");
  }
  await expect(
    cut()
      .stream({ model: "standard", messages: QUESTION, tools: [strict] })
      .finalChatCompletion(),
  ).rejects.toBeInstanceOf(LengthFinishReasonError);
});

it("the helper makes of a stream with a call the message the same answer asked whole has", async () => {
  const done: { index: number; name: string; arguments: string }[] = [];
  const final = await replaying("called.sse")
    .chat.completions.stream({
      model: "standard",
      messages: QUESTION,
      tools: [WEATHER],
    })
    .on("tool_calls.function.arguments.done", (event) => {
      done.push({
        index: event.index,
        name: event.name,
        arguments: event.arguments,
      });
    })
    .finalChatCompletion();
  const whole = await replaying("called.json").chat.completions.create({
    model: "standard",
    messages: QUESTION,
    tools: [WEATHER],
  });

  expect(done).toEqual([
    { index: 0, name: "get_weather", arguments: '{"city":"Izmir"}' },
  ]);
  for (const answered of [final, whole]) {
    const [choice] = answered.choices;
    expect(choice?.finish_reason).toBe("tool_calls");
    expect(choice?.message.content).toBe("Let me look. ");
    expect(choice?.message.tool_calls).toEqual([
      {
        id: "call_1",
        type: "function",
        function: { name: "get_weather", arguments: '{"city":"Izmir"}' },
      },
    ]);
  }
  expect(final.id).toBe(whole.id);
});

it("a call's signature is kept chunk by chunk, by the helper's final message and whole", async () => {
  const chunked: unknown[] = [];
  const stream = await replaying("called_signed.sse").chat.completions.create({
    model: "standard",
    messages: QUESTION,
    tools: [WEATHER],
    stream: true,
  });
  for await (const chunk of stream) {
    for (const call of chunk.choices[0]?.delta.tool_calls ?? []) {
      chunked.push(extraOf(call));
    }
  }
  const final = await replaying("called_signed.sse")
    .chat.completions.stream({
      model: "standard",
      messages: QUESTION,
      tools: [WEATHER],
    })
    .finalChatCompletion();
  const whole = await replaying("called_signed.json").chat.completions.create({
    model: "standard",
    messages: QUESTION,
    tools: [WEATHER],
  });

  expect(chunked).toEqual([SIGNED]);
  for (const answered of [final, whole]) {
    const [choice] = answered.choices;
    expect(choice?.finish_reason).toBe("tool_calls");
    const [call] = choice?.message.tool_calls ?? [];
    expect(call).toMatchObject({
      id: "call_1",
      type: "function",
      function: { name: "get_weather", arguments: '{"city":"Izmir"}' },
    });
    expect(extraOf(call)).toEqual(SIGNED);
  }
  expect(final.id).toBe(whole.id);
});
