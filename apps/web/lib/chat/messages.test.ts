import { describe, expect, it } from "vitest";

import type { Conversation } from "@/lib/api/client";
import { recorded } from "@/tests/recorded";

import {
  feedbackOf,
  forkOf,
  fromStored,
  hasWords,
  isBlank,
  keepUnchanged,
  versionsOf,
  withFeedback,
} from "./messages";
import type { ChatMessage, ChatMetadata } from "./messages";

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

describe("versionsOf", () => {
  const asked = (metadata?: ChatMetadata): ChatMessage => ({
    id: "q2",
    role: "user",
    metadata,
    parts: [{ type: "text", text: "Which tyre?" }],
  });

  it("is the ids of the message's versions, as its metadata has them, oldest first", () => {
    expect(versionsOf(asked({ versions: ["q1", "q2", "q3"] }))).toEqual([
      "q1",
      "q2",
      "q3",
    ]);
  });

  it("is the message alone where the page knows none", () => {
    expect(versionsOf(asked())).toEqual(["q2"]);
    // As of a question just sent that follows an answer.
    expect(versionsOf(asked({ documents: [] }))).toEqual(["q2"]);
  });

  it("is the message alone where the list doesn't hold the message itself", () => {
    // As an answer's stream says of a turn that kept nothing of it: the answers the
    // question had before.
    expect(versionsOf(asked({ versions: ["q1", "q3"] }))).toEqual(["q2"]);
    expect(versionsOf(asked({ versions: [] }))).toEqual(["q2"]);
  });
});

describe("withFeedback", () => {
  it("says of the one answer what the server keeps, as the next read of it would, and leaves every other message the object it was", () => {
    const stored = withTools().messages;
    const shown = fromStored(stored);
    const id = stored[1]?.id ?? "";
    expect(shown.map(feedbackOf)).toEqual([null, null]);

    const good = withFeedback(shown, id, "good");
    const none = withFeedback(good, id, null);

    expect(good.map(feedbackOf)).toEqual([null, "good"]);
    expect(none.map(feedbackOf)).toEqual([null, null]);
    expect(good[0]).toBe(shown[0]);
    // To the letter: a read that says it draws nothing again (`keepUnchanged`).
    const read = withTools().messages;
    if (read[1] !== undefined) {
      read[1].metadata.feedback = "good";
    }
    expect(keepUnchanged(good, fromStored(read))[1]).toBe(good[1]);
  });

  it("changes nothing where the answer isn't among the messages", () => {
    const shown = fromStored(withTools().messages);

    const now = withFeedback(shown, "a9", "bad");

    expect(now.map((message, at) => message === shown[at])).toEqual([
      true,
      true,
    ]);
  });
});

describe("keepUnchanged", () => {
  it("keeps the page's own object for a message the read says the same of, and takes the read's for any other", () => {
    const shown = fromStored(withTools().messages);
    const [question, answered] = shown;
    // Read again: one version more of the answer, and a question after it.
    const stored = withTools().messages;
    stored[1]?.metadata.versions.push("01900000-0000-7000-8000-000000000009");
    const read = [
      ...fromStored(stored),
      { id: "q2", role: "user" as const, parts: [] },
    ];

    const kept = keepUnchanged(shown, read);

    expect(kept).toEqual(read);
    expect(kept[0]).toBe(question);
    expect(kept[1]).toBe(read[1]);
    expect(kept[1]).not.toBe(answered);
    expect(kept[2]).toBe(read[2]);
  });

  it("takes the read's where the words are others, and leaves out what the read hasn't got", () => {
    const shown = [
      answer({ type: "text", text: "It is noon." }),
      { id: "q9", role: "user" as const, parts: [] },
    ];
    const read = [answer({ type: "text", text: "It is one o'clock." })];

    const kept = keepUnchanged(shown, read);

    expect(kept).toHaveLength(1);
    expect(kept[0]).toBe(read[0]);
  });
});

describe("forkOf", () => {
  const ids = (...each: string[]) => each.map((id) => ({ id }));

  it("is the first place at which the two have messages of other ids", () => {
    expect(forkOf(ids("q1", "a1", "q2"), ids("q1", "a1", "q3"))).toBe(2);
    expect(forkOf(ids("q1", "a1"), ids("q2", "a1"))).toBe(0);
  });

  it("is where the shorter one ends, where the other goes on from it", () => {
    expect(forkOf(ids("q1"), ids("q1", "a1", "q2"))).toBe(1);
    expect(forkOf(ids("q1", "a1", "q2"), ids("q1", "a1"))).toBe(2);
    expect(forkOf([], ids("q1"))).toBe(0);
  });

  it("is the end of both where they are the same messages, whatever is said of them", () => {
    const read = fromStored(withTools().messages);
    // As the page has an answer that it read from its stream: with more in it.
    const shown = read.map((message) => ({
      ...message,
      parts: [{ type: "step-start" as const }, ...message.parts],
    }));

    expect(forkOf(shown, read)).toBe(read.length);
  });
});

describe("what an answer with calls of the chat's tools says", () => {
  it("is its words and its thought: a call is neither", () => {
    expect(hasWords(answer(CALL))).toBe(false);
    expect(isBlank(answer(CALL))).toBe(true);

    const words = answer(CALL, { type: "text", text: "It is noon." });
    expect(hasWords(words)).toBe(true);
    expect(isBlank(words)).toBe(false);
  });
});
