// Where a question that is sent goes (`placeOf`): which messages it follows, and whose
// place it takes. What the page then asks and shows is components/chat/edit.test.tsx's. And
// whose place it would take, before it is sent (`earlierQuestion`), whose files the box
// then shows, which is components/chat/attached.test.tsx's.
import { describe, expect, it } from "vitest";

import type { ChatMessage } from "./messages";
import { earlierQuestion, placeOf } from "./sending";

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

describe("the question whose place the box's question would take", () => {
  const LEFT = [...LEFT_OPEN, EMPTY];

  it.each([
    // The one at the end that got no answer, while the page goes by it.
    { messages: LEFT_OPEN, known: true, answers: [], is: "q2" },
    { messages: LEFT, known: true, answers: [], is: "q2" },
    { messages: [message("q1")], known: true, answers: [], is: "q1" },
    // None while it doesn't: one may be answered, or a question waits to follow an answer.
    { messages: LEFT_OPEN, known: false, answers: [], is: null },
    { messages: LEFT, known: false, answers: [], is: null },
    // Nor where it was answered before: a question sent there follows an answer.
    { messages: LEFT_OPEN, known: true, answers: ["a7"], is: null },
    { messages: LEFT_OPEN, known: false, answers: ["a7"], is: null },
    // Nor after an answer, or in a conversation without messages.
    { messages: ANSWERED, known: true, answers: [], is: null },
    { messages: [], known: true, answers: [], is: null },
  ])(
    "is $is, no edit under way, after $messages.length messages, known: $known, answered before by $answers",
    ({ messages, known, answers, is }) => {
      expect(earlierQuestion(messages, { known, answers })?.id ?? null).toBe(
        is,
      );
      expect(
        earlierQuestion(messages, { edited: null, known, answers })?.id ?? null,
      ).toBe(is);
    },
  );

  it.each([
    { edited: "q1", messages: ANSWERED },
    { edited: "q2", messages: ANSWERED },
    { edited: "q1", messages: LEFT_OPEN },
    { edited: "q2", messages: LEFT },
  ])(
    "is $edited while that one is edited, whatever else is going on",
    ({ edited, messages }) => {
      for (const known of [true, false]) {
        for (const answers of [[], ["a7"]]) {
          expect(
            earlierQuestion(messages, { edited, known, answers })?.id,
          ).toBe(edited);
        }
      }
    },
  );
});
