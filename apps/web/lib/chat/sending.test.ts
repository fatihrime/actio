// Where a question that is sent goes (`placeOf`): which messages it follows, and whose
// place it takes. What the page then asks and shows is components/chat/edit.test.tsx's.
import { describe, expect, it } from "vitest";

import type { ChatMessage } from "./messages";
import { placeOf } from "./sending";

/** A question or an answer that says something, by its id: `q…` or `a…`. */
function message(id: string): ChatMessage {
  return {
    id,
    role: id.startsWith("q") ? "user" : "assistant",
    parts: [{ type: "text", text: `This is ${id}.` }],
  };
}

/** An answer of which nothing arrived: its stream had begun. */
const EMPTY: ChatMessage = {
  id: "a9",
  role: "assistant",
  parts: [{ type: "step-start" }, { type: "text", text: "" }],
};

const ANSWERED = ["q1", "a1", "q2", "a2"].map(message);
const LEFT_OPEN = ["q1", "a1", "q2"].map(message);

/** The place, by the messages' ids. */
function placed(...asked: Parameters<typeof placeOf>) {
  const { before, replaced } = placeOf(...asked);
  return {
    before: before.map(({ id }) => id),
    replaced: replaced?.id ?? null,
  };
}

describe("a question that is sent", () => {
  it.each([
    {
      where: "in a conversation without messages",
      messages: [],
      before: [],
      replaced: null,
    },
    {
      where: "after an answer",
      messages: ANSWERED,
      before: ["q1", "a1", "q2", "a2"],
      replaced: null,
    },
    {
      where: "after a question that got no answer",
      messages: LEFT_OPEN,
      before: ["q1", "a1"],
      replaced: "q2",
    },
    {
      where: "after a first question that got no answer",
      messages: [message("q1")],
      before: [],
      replaced: "q1",
    },
    {
      where: "after an answer of which nothing arrived",
      messages: [...LEFT_OPEN, EMPTY],
      before: ["q1", "a1"],
      replaced: "q2",
    },
  ])(
    "$where goes at the end, or in the place of the question there",
    ({ messages, before, replaced }) => {
      expect(placed(messages)).toEqual({ before, replaced });
    },
  );

  it.each([
    { edited: "q1", messages: ANSWERED, before: [] },
    { edited: "q2", messages: ANSWERED, before: ["q1", "a1"] },
    { edited: "q2", messages: LEFT_OPEN, before: ["q1", "a1"] },
    { edited: "q2", messages: [...LEFT_OPEN, EMPTY], before: ["q1", "a1"] },
  ])(
    "as the edit of $edited takes its place, whatever followed it",
    ({ edited, messages, before }) => {
      expect(placed(messages, { edited })).toEqual({
        before,
        replaced: edited,
      });
      // The edit comes before an answer to follow.
      expect(placed(messages, { edited, after: "a1" })).toEqual({
        before,
        replaced: edited,
      });
    },
  );

  it.each([
    { after: "a2", before: ["q1", "a1", "q2", "a2"] },
    // The answer's branch went on.
    { after: "a1", before: ["q1", "a1"] },
  ])("after $after follows that answer, and takes no place", (asked) => {
    expect(placed(ANSWERED, { after: asked.after })).toEqual({
      before: asked.before,
      replaced: null,
    });
  });

  it("goes at the end where no message has the id it is given", () => {
    expect(placed(LEFT_OPEN, { edited: "q7", after: "a7" })).toEqual({
      before: ["q1", "a1"],
      replaced: "q2",
    });
  });

  it("follows the very list it was given where every message stays", () => {
    expect(placeOf(ANSWERED).before).toBe(ANSWERED);
    expect(placeOf(ANSWERED, { after: "a2" }).before).toBe(ANSWERED);
  });
});
