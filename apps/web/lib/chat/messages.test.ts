import { describe, expect, it } from "vitest";

import type { Conversation } from "@/lib/api/client";
import { recorded } from "@/tests/recorded";

import { fromStored, hasContent, hasWords, isBlank } from "./messages";
import type { ChatMessage } from "./messages";

/** The recorded conversation whose answer called the chat's tools twice, and answered in
 * words after them (ADR 0068). */
function withTools(): Conversation {
  return JSON.parse(recorded("with_tools.json")) as Conversation;
}

/** An answer of these parts, as the library keeps one. */
function answer(...parts: ChatMessage["parts"]): ChatMessage {
  return { id: "a1", role: "assistant", parts };
}

/** A call of a tool, run, as the library keeps a call of a tool it wasn't told of. */
const CALL = {
  type: "dynamic-tool",
  toolCallId: "call-0",
  toolName: "current_time",
  state: "output-available",
  input: {},
  output: { timezone: "UTC" },
} as const;

describe("fromStored", () => {
  it("hands each call of the chat's tools to the library as it is stored, and the words as they are", () => {
    const stored = withTools().messages;

    const [question, answered] = fromStored(stored);

    expect(question?.parts).toEqual(stored[0]?.parts);
    expect(answered?.parts).toEqual(stored[1]?.parts);
    expect(answered?.parts.map((part) => part.type)).toEqual([
      "reasoning",
      "dynamic-tool",
      "dynamic-tool",
      "text",
    ]);
  });
});

describe("what an answer with calls of the chat's tools says", () => {
  it("is its words and its thought: a call is neither", () => {
    expect(hasWords(answer(CALL))).toBe(false);
    expect(isBlank(answer(CALL))).toBe(true);
    expect(hasContent(answer(CALL))).toBe(false);

    const words = answer(CALL, { type: "text", text: "It is noon." });
    expect(hasWords(words)).toBe(true);
    expect(isBlank(words)).toBe(false);
    expect(hasContent(words)).toBe(true);
  });
});
