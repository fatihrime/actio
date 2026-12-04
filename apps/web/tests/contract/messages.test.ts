// @vitest-environment node
//
// The developer gateway's messages, read by Anthropic's JavaScript SDK, which a program
// written for Anthropic's Messages API reads them with (ADR 0044).
//
// The files in apps/api/tests/fixtures/gateway/ are recorded from the API, and a Python
// test fails when the gateway stops answering exactly them. Here the SDK reads the same
// files, at a `fetch` that answers with one, through `messages.create()`: so a message
// the SDK would read otherwise fails here.
//
// In Node, as a program runs: in the simulated page the SDK refuses to run, taking it for
// a browser.
import Anthropic from "@anthropic-ai/sdk";
import { expect, it } from "vitest";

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
