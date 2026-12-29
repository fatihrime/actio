// Where a question that is sent goes (`placeOf`): which messages it follows, and whose
// place it takes. Which answers the question at the conversation's end has beside, the
// newest of which it follows instead (`otherAnswers`). What the page then asks and shows is
// components/chat/edit.test.tsx's. And whose place it would take, before it is sent
// (`earlierQuestion`), whose files the box then shows, which is
// components/chat/attached.test.tsx's.
import { describe, expect, it } from "vitest";

import type { Turn } from "@/lib/api/client";
import { turn } from "@/tests/fake-api";

import type { ChatMessage } from "./messages";
import { earlierQuestion, otherAnswers, placeOf } from "./sending";

/** A question or an answer that says something, by its id: `q…` or `a…`. */
function message(id: string): ChatMessage {
  return {
    id,
    role: id.startsWith("q") ? "user" : "assistant",
    parts: [{ type: "text", text: `This is ${id}.` }],
  };
}

/** The answer `a9`, of these parts. */
function answerOf(...parts: ChatMessage["parts"]): ChatMessage {
  return { id: "a9", role: "assistant", parts };
}

/** An answer of which nothing arrived: its stream had begun. */
const EMPTY = answerOf({ type: "step-start" }, { type: "text", text: "" });

/** One whose model called a tool, which ran, and wrote no word after it. */
const CALLED = answerOf({
  type: "dynamic-tool",
  toolCallId: "call-0",
  toolName: "current_time",
  state: "output-available",
  input: {},
  output: { timezone: "UTC" },
});

/** One of blank space alone. */
const BLANK = answerOf({ type: "text", text: "\n\n" });

/** One whose model thought, and then wrote nothing. */
const THOUGHT = answerOf({ type: "reasoning", text: "Something to sit on." });

/** `answer`, its versions said to be `versions`, by their ids. */
function among(answer: ChatMessage, versions: string[]): ChatMessage {
  return { ...answer, metadata: { versions } };
}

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
    // The server stores these two, and there is as little to read in them.
    {
      where: "after an answer of a tool's call alone",
      messages: [...LEFT_OPEN, CALLED],
      before: ["q1", "a1"],
      replaced: "q2",
    },
    {
      where: "after an answer of blank space alone",
      messages: [...LEFT_OPEN, BLANK],
      before: ["q1", "a1"],
      replaced: "q2",
    },
    // Its other versions change nothing here: they are `otherAnswers`' to say.
    {
      where: "after one of several answers, which has nothing to read",
      messages: [...LEFT_OPEN, among(BLANK, ["a8", "a9"])],
      before: ["q1", "a1"],
      replaced: "q2",
    },
    // A thought is there to be read.
    {
      where: "after an answer of a thought alone",
      messages: [...LEFT_OPEN, THOUGHT],
      before: ["q1", "a1", "q2", "a9"],
      replaced: null,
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

describe("the other answers of the question at the conversation's end", () => {
  const VERSIONS = ["a7", "a8", "a9", "a10"];

  it.each([
    { of: "a tool's call alone", last: CALLED },
    { of: "blank space alone", last: BLANK },
    { of: "nothing at all", last: EMPTY },
  ])(
    "are the other versions of a last answer of $of, oldest first, whatever the server said of a question there",
    ({ last }) => {
      const messages = [...LEFT_OPEN, among(last, VERSIONS)];

      expect(otherAnswers(messages, [])).toEqual(["a7", "a8", "a10"]);
      expect(otherAnswers(messages, ["a1"])).toEqual(["a7", "a8", "a10"]);
    },
  );

  it.each([
    { how: "it is the one answer", last: among(CALLED, ["a9"]) },
    { how: "the page knows of no versions", last: CALLED },
    // As the stream of a turn that kept nothing says them: the page takes such an answer
    // for the one there is.
    { how: "its versions don't name it", last: among(EMPTY, ["a7", "a8"]) },
  ])(
    "are none after a last answer with nothing to read where $how",
    ({ last }) => {
      expect(otherAnswers([...LEFT_OPEN, last], [])).toEqual([]);
    },
  );

  it("are none while the page last heard of that answer's turn as running, as its stream's first piece says it, and are there once it heard how the turn ended", () => {
    // The first piece of an answer's stream names it among its question's answers, before
    // anything of it is stored: one whose reading broke off there may still be being
    // written.
    const heardAs = (status: Turn["status"]): ChatMessage => ({
      ...EMPTY,
      metadata: { versions: VERSIONS, turn: turn({ status }), documents: [] },
    });

    expect(otherAnswers([...LEFT_OPEN, heardAs("running")], [])).toEqual([]);
    expect(otherAnswers([...LEFT_OPEN, heardAs("running")], ["a1"])).toEqual(
      [],
    );
    for (const status of [
      "completed",
      "failed",
      "stopped",
      "interrupted",
    ] as const) {
      expect(otherAnswers([...LEFT_OPEN, heardAs(status)], [])).toEqual([
        "a7",
        "a8",
        "a10",
      ]);
    }
  });

  it("are none after a last answer that has something to read, words or a thought, whatever versions it has", () => {
    for (const last of [message("a9"), THOUGHT]) {
      const messages = [...LEFT_OPEN, among(last, VERSIONS)];

      expect(otherAnswers(messages, [])).toEqual([]);
      // Nor those the server said of a question there: this is no question.
      expect(otherAnswers(messages, ["a1"])).toEqual([]);
    }
  });

  it("are those the server said of a question there, which the page hasn't got", () => {
    expect(otherAnswers(LEFT_OPEN, ["a7", "a8"])).toEqual(["a7", "a8"]);
    expect(otherAnswers(LEFT_OPEN, [])).toEqual([]);
    expect(otherAnswers([], [])).toEqual([]);
  });
});

describe("the question whose place the box's question would take", () => {
  const LEFT = [...LEFT_OPEN, EMPTY];

  it.each([
    // The one at the end that got no answer, while the page goes by it.
    { messages: LEFT_OPEN, known: true, answers: [], is: "q2" },
    { messages: LEFT, known: true, answers: [], is: "q2" },
    { messages: [message("q1")], known: true, answers: [], is: "q1" },
    { messages: [message("q1"), BLANK], known: true, answers: [], is: "q1" },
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
