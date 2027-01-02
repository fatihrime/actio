// What the API streams, read by the library the browser will read it with.
//
// The files in apps/api/tests/fixtures/turns/ are recorded from the API, and a Python
// test fails when the API stops producing exactly them. Here the real `ai` package
// reads the same files, the way `useChat` would: through its transport, which parses
// the events and checks every chunk, and its reader, which builds the message to show.
// So a chunk the library wouldn't accept, or would understand differently, fails here.
import {
  DefaultChatTransport,
  readUIMessageStream,
  safeValidateUIMessages,
} from "ai";
import type { UIMessage } from "ai";
import { describe, expect, it } from "vitest";

import { recorded, RECORDED, streamed } from "../recorded";

/** What a turn's record says of a passage its model was shown. */
interface ShownPassage {
  number: number;
  document_id: string;
  document_name: string;
  document_kind: string;
  position: number;
  page: number | null;
  heading: string | null;
}

/** The part of a message's metadata these tests look at. */
interface Metadata {
  parent_id: string | null;
  versions: string[];
  /** A question's: the documents it brought. */
  documents?: { id: string; name: string; kind: string }[];
  turn: {
    model: string;
    answered_by: string | null;
    passed_over: string | null;
    status: string;
    finish_reason: string | null;
    error: string | null;
    input_tokens: number | null;
    output_tokens: number | null;
    context_tokens: number | null;
    generation_ms: number | null;
    credits: number | null;
    capped_by_usage: boolean;
    started_at: string;
    first_word_at: string | null;
    first_word_tokens: number | null;
    finished_at: string | null;
    passages: ShownPassage[];
  };
}

type Message = UIMessage<Metadata>;

/** Replays a recorded stream through the library. Returns the message as it stood
 * after each chunk, and the errors the library reported on the way. */
async function replay(
  name: string,
): Promise<{ states: Message[]; errors: string[] }> {
  const transport = new DefaultChatTransport<Message>({
    api: "http://actio.test/api/conversations/c1/turns",
    fetch: () => Promise.resolve(streamed(name)),
  });
  const stream = await transport.sendMessages({
    trigger: "submit-message",
    chatId: "c1",
    messageId: undefined,
    messages: [],
    abortSignal: undefined,
  });
  const states: Message[] = [];
  const errors: string[] = [];
  const reading = readUIMessageStream<Message>({
    stream,
    onError: (error) =>
      errors.push(error instanceof Error ? error.message : String(error)),
  });
  for await (const message of reading) {
    states.push(structuredClone(message));
  }
  return { states, errors };
}

/** The chunks of a recorded stream, as the library's transport hands them on after
 * checking each against its own description of a chunk. */
async function chunksOf(name: string): Promise<{ type: string }[]> {
  const transport = new DefaultChatTransport<Message>({
    api: "http://actio.test/api/conversations/c1/turns",
    fetch: () => Promise.resolve(streamed(name)),
  });
  const stream = await transport.sendMessages({
    trigger: "submit-message",
    chatId: "c1",
    messageId: undefined,
    messages: [],
    abortSignal: undefined,
  });
  const chunks: { type: string }[] = [];
  const reader = stream.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      return chunks;
    }
    chunks.push(value);
  }
}

function last(states: Message[]): Message {
  const message = states.at(-1);
  if (message === undefined) {
    throw new Error("the library made no message of the stream");
  }
  return message;
}

const ANSWER_ID = RECORDED.answer;
const QUESTION_ID = RECORDED.question;

/** The passages the model of `passages.sse` and `with_documents.json` was shown, as its
 * turn's record says them: a PDF's two, each with its page and its headings, and a
 * note's, with neither. */
const SHOWN: ShownPassage[] = [
  {
    number: 1,
    document_id: RECORDED.manual,
    document_name: "Tern 3 manual.pdf",
    document_kind: "pdf",
    position: 0,
    page: 3,
    heading: "Tern 3 > Chain care",
  },
  {
    number: 2,
    document_id: RECORDED.notes,
    document_name: "notes.md",
    document_kind: "text",
    position: 0,
    page: null,
    heading: null,
  },
  {
    number: 3,
    document_id: RECORDED.manual,
    document_name: "Tern 3 manual.pdf",
    document_kind: "pdf",
    position: 1,
    page: 4,
    heading: "Tern 3 > Saddle",
  },
];

describe("a recorded turn, read by the ai package", () => {
  it("becomes the assistant's message, growing piece by piece", async () => {
    const { states, errors } = await replay("answer.sse");

    expect(errors).toEqual([]);
    const message = last(states);
    expect(message.id).toBe(ANSWER_ID);
    expect(message.role).toBe("assistant");
    expect(message.parts).toEqual([
      { type: "step-start" },
      { type: "text", text: "Echo: Why is the sky blue?", state: "done" },
    ]);
    // The text grew while the answer was written: more than one state was shown.
    const lengths = states.map((state) =>
      state.parts.reduce(
        (sum, part) => sum + (part.type === "text" ? part.text.length : 0),
        0,
      ),
    );
    expect(new Set(lengths).size).toBeGreaterThan(3);
    expect(lengths).toEqual([...lengths].sort((a, b) => a - b));
  });

  it("carries what the API says about the turn as the message's metadata", async () => {
    const { states } = await replay("answer.sse");

    const first = states[0]?.metadata;
    const final = last(states).metadata;
    expect(first?.turn.status).toBe("running");
    expect(first?.turn.context_tokens).toBeNull();
    expect(final?.parent_id).toBe(QUESTION_ID);
    expect(final?.versions).toEqual([ANSWER_ID]);
    expect(final?.turn).toMatchObject({
      status: "completed",
      finish_reason: "stop",
      error: null,
      output_tokens: 6,
      // How much of the window the conversation takes after it: 61 read, 6 written.
      context_tokens: 67,
    });
  });

  it("says the question's answers in the metadata of a second one, the first's id and then its own, from its first chunk to its last", async () => {
    // The question of `answer.sse`, answered there, asked again.
    const { states, errors } = await replay("again.sse");

    expect(errors).toEqual([]);
    const message = last(states);
    expect(message.id).toBe(RECORDED.secondAnswer);
    expect(message.metadata?.parent_id).toBe(QUESTION_ID);
    for (const state of [states[0], message]) {
      expect(state?.metadata?.versions).toEqual([
        ANSWER_ID,
        RECORDED.secondAnswer,
      ]);
    }
    expect(states[0]?.metadata?.turn.status).toBe("running");
    expect(message.metadata?.turn.status).toBe("completed");
  });

  it("keeps reasoning apart from the answer", async () => {
    const { states, errors } = await replay("reasoning.sse");

    expect(errors).toEqual([]);
    // What the model thought isn't kept for the next question, nor counted.
    expect(last(states).metadata?.turn).toMatchObject({
      input_tokens: 66,
      output_tokens: 10,
      context_tokens: 71,
    });
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      // The library keeps the id the API gave the reasoning part.
      {
        type: "reasoning",
        id: "reasoning-0",
        text: "Blue light scatters most.",
        state: "done",
      },
      { type: "text", text: "Echo: Why is the sky blue?", state: "done" },
    ]);
  });

  it("says in the metadata when an answer was cut off at the limit", async () => {
    const { states, errors } = await replay("cut_off.sse");

    expect(errors).toEqual([]);
    expect(last(states).parts.at(-1)).toEqual({
      type: "text",
      text: "One, two, three",
      state: "done",
    });
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      finish_reason: "length",
    });
  });

  it("reads an answer cut at the time its server is given as an answer that ended, and says which limit in the metadata", async () => {
    const { states, errors } = await replay("took_too_long.sse");

    // Not an error: the library has no word for this limit, and says "other".
    expect(errors).toEqual([]);
    expect((await chunksOf("took_too_long.sse")).at(-1)).toMatchObject({
      type: "finish",
      finishReason: "other",
    });
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      { type: "text", text: "One, two, three", state: "done" },
    ]);
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      finish_reason: "time_limit",
      error: null,
      // A stream that was closed sends no count: what it wrote is counted by guess.
      output_tokens: null,
      context_tokens: null,
    });
    expect(last(states).metadata?.turn.credits).toBeGreaterThan(0);
  });

  it("says in the metadata what the turn cost", async () => {
    const { states } = await replay("answer.sse");

    expect(states[0]?.metadata?.turn).toMatchObject({
      credits: null,
      capped_by_usage: false,
    });
    // The fake model read 61 tokens and wrote 6, at a credit each.
    expect(last(states).metadata?.turn.credits).toBe(67);
  });

  it("carries in the metadata what the page says an answer took", async () => {
    // Recorded with a model that says how long it took to write, and a clock that
    // moved between the question, the first word and the end.
    const { states, errors } = await replay("figures.sse");

    expect(errors).toEqual([]);
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      {
        type: "text",
        text: "Thirty-four tokens, in four seconds.",
        state: "done",
      },
    ]);
    expect(states[0]?.metadata?.turn).toMatchObject({
      status: "running",
      first_word_at: null,
    });
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      output_tokens: 34,
      generation_ms: 4000,
      started_at: "2026-11-10T12:00:00Z",
      first_word_at: "2026-11-10T12:00:01.200000Z",
      // Its model's server said its own time, and nothing of a count by the first word.
      first_word_tokens: null,
      finished_at: "2026-11-10T12:00:03.200000Z",
      credits: 1234,
    });
  });

  it("carries in the metadata what the model's server had counted by the first word, of a model that thought unseen", async () => {
    // Recorded with a model whose server says no time of its own, and counts as it
    // writes: by its first piece it had counted most of what it wrote.
    const { states, errors } = await replay("thought_unseen.sse");

    expect(errors).toEqual([]);
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      {
        type: "text",
        text: "Most of it was thought, and never shown.",
        state: "done",
      },
    ]);
    expect(states[0]?.metadata?.turn).toMatchObject({
      status: "running",
      first_word_at: null,
      first_word_tokens: null,
    });
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      output_tokens: 1678,
      generation_ms: null,
      started_at: "2026-11-10T12:00:00Z",
      first_word_at: "2026-11-10T12:00:04.100000Z",
      first_word_tokens: 1444,
      finished_at: "2026-11-10T12:00:05Z",
      credits: 1700,
    });
  });

  it("carries in the metadata which model wrote an answer, when one stood in for the model asked, and why, from before its first words", async () => {
    // The model asked failed before its first word, and the one it names to stand in
    // for it answered, with a window of its own.
    const { states, errors } = await replay("stood_in.sse");
    const chunks = await chunksOf("stood_in.sse");

    expect(errors).toEqual([]);
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      { type: "text", text: "From the model that stood in.", state: "done" },
    ]);
    // Nobody had answered when the turn began.
    expect(states[0]?.metadata?.turn).toMatchObject({
      model: "standard",
      answered_by: null,
      passed_over: null,
      status: "running",
    });
    // Said once, before the answer's own chunks, by a chunk of a kind the library has: it
    // merges it into the message's metadata, and hands the message on.
    expect(chunks.map((chunk) => chunk.type).slice(0, 4)).toEqual([
      "start",
      "start-step",
      "message-metadata",
      "text-start",
    ]);
    const named = states.findIndex(
      (state) => state.metadata?.turn.answered_by === "second",
    );
    expect(named).toBeGreaterThan(0);
    expect(states[named]?.parts).toEqual([{ type: "step-start" }]);
    for (const state of states.slice(named)) {
      expect(state.metadata?.turn).toMatchObject({
        model: "standard",
        answered_by: "second",
        passed_over: "model_unavailable",
      });
    }
    // And nothing else of the metadata is changed by it: the turn runs on.
    expect(states[named]?.metadata).toEqual({
      ...states[0]?.metadata,
      turn: {
        ...states[0]?.metadata?.turn,
        answered_by: "second",
        passed_over: "model_unavailable",
      },
    });
    // The turn is the asked model's, and its record names the one that answered, whose
    // figure the window's is: 1,500 tokens read and 36 written.
    expect(last(states).metadata?.turn).toMatchObject({
      model: "standard",
      answered_by: "second",
      passed_over: "model_unavailable",
      status: "completed",
      finish_reason: "stop",
      context_tokens: 1536,
    });
  });

  it("says in the metadata that the model asked wrote its own answer", async () => {
    const { states } = await replay("answer.sse");

    expect(last(states).metadata?.turn).toMatchObject({
      model: "standard",
      answered_by: "standard",
      passed_over: null,
    });
  });

  it("takes a usage warning as a chunk of the stream, and keeps it out of the message", async () => {
    const { states, errors } = await replay("usage_warning.sse");
    const chunks = await chunksOf("usage_warning.sse");

    expect(errors).toEqual([]);
    expect(chunks.filter((chunk) => chunk.type.startsWith("data-"))).toEqual([
      {
        type: "data-usage-warning",
        data: { window: "session", percent: 50 },
        transient: true,
      },
    ]);
    // It is for the page to show once, not something the model said.
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      { type: "text", text: "That was half of it.", state: "done" },
    ]);
  });

  it("keeps what an answer that waited its turn was told as one part of the message, whose number is replaced in place", async () => {
    // Recorded behind two answers at its model's gate, then one, then its turn came.
    const { states, errors } = await replay("waited.sse");
    const chunks = await chunksOf("waited.sse");

    expect(errors).toEqual([]);
    expect(chunks.filter((chunk) => chunk.type.startsWith("data-"))).toEqual([
      { type: "data-waits", id: "waits", data: { behind: 2 } },
      { type: "data-waits", id: "waits", data: { behind: 1 } },
      { type: "data-waits", id: "waits", data: { behind: 0 } },
    ]);
    // Never more than one such part, whose number goes as the stream said it.
    const told = states.map((state) =>
      state.parts.flatMap((part) =>
        part.type === "data-waits" ? [part.data] : [],
      ),
    );
    expect(told.every((parts) => parts.length <= 1)).toBe(true);
    expect(
      told
        .flat()
        .filter(
          (data, index, all) =>
            index === 0 ||
            JSON.stringify(data) !== JSON.stringify(all[index - 1]),
        ),
    ).toEqual([{ behind: 2 }, { behind: 1 }, { behind: 0 }]);
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      { type: "data-waits", id: "waits", data: { behind: 0 } },
      { type: "text", text: "Your turn came.", state: "done" },
    ]);
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      answered_by: "standard",
    });
  });

  it("reads an answer that was stopped as an answer that ended, and says so in the metadata", async () => {
    const { states, errors } = await replay("stopped.sse");

    // Not an error: the stream ends as a whole answer's does, with a reason of its own.
    expect(errors).toEqual([]);
    expect((await chunksOf("stopped.sse")).at(-1)).toMatchObject({
      type: "finish",
      finishReason: "other",
    });
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      { type: "text", text: "One, two, three", state: "done" },
    ]);
    expect(last(states).metadata?.turn).toMatchObject({
      status: "stopped",
      finish_reason: null,
      error: null,
      output_tokens: null,
    });
    // What it had written is paid for, by the API's guess.
    expect(last(states).metadata?.turn.credits).toBeGreaterThan(0);
  });

  it("skips the line that keeps a silent connection open", async () => {
    // The API sends it while a model says nothing: after `start-step` in this
    // recording, where the model was held.
    expect(recorded("keep_alive.sse")).toContain("\n\n: keep-alive\n\n");

    const { states, errors } = await replay("keep_alive.sse");
    const chunks = await chunksOf("keep_alive.sse");

    expect(errors).toEqual([]);
    expect(chunks.map((chunk) => chunk.type)).toEqual([
      "start",
      "start-step",
      "text-start",
      "text-delta",
      "text-delta",
      "text-end",
      "finish-step",
      "finish",
    ]);
    expect(last(states).parts).toEqual([
      { type: "step-start" },
      { type: "text", text: "Sorry to keep you waiting.", state: "done" },
    ]);
  });

  it("reports a model that can't be reached as an error, with the turn's outcome", async () => {
    const { states, errors } = await replay("model_unavailable.sse");

    expect(errors).toEqual([
      "The model's server can't be reached, or is too busy. Try again in a moment.",
    ]);
    const message = last(states);
    expect(message.parts.filter((part) => part.type === "text")).toEqual([]);
    expect(message.metadata?.turn).toMatchObject({
      status: "failed",
      error: "model_unavailable",
      // No model wrote anything.
      answered_by: null,
    });
    expect(message.metadata?.versions).toEqual([]); // no answer was written
  });

  it("reports a stream that is gone as an error, in the API's words, with nothing of the answer", async () => {
    // What someone who reads along is sent when the turn runs on, and its stream can't
    // be read any more. The page reads the conversation instead.
    const { states, errors } = await replay("lost.sse");

    expect(errors).toEqual([
      "The connection to this answer was lost. It may still be being written.",
    ]);
    expect(states.flatMap((state) => state.parts)).toEqual([]);
  });

  it("reports an answer that ended after the server gave up on it as an error, and no ending of its own", async () => {
    // What arrived isn't what the server kept: the page reads the conversation.
    const { states, errors } = await replay("given_up.sse");

    expect(errors).toEqual([
      "This answer was given up on before it ended. The conversation shows what was kept of it.",
    ]);
    expect(
      (await chunksOf("given_up.sse")).map((chunk) => chunk.type),
    ).not.toContain("finish");
    // The metadata is the turn as it started, and says nothing of how it ended.
    expect(last(states).metadata?.turn.status).toBe("running");
  });

  it("keeps the part of an answer that arrived before it broke off", async () => {
    const { states, errors } = await replay("broke_off.sse");

    expect(errors).toEqual([
      "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
    ]);
    const message = last(states);
    expect(message.parts.at(-1)).toMatchObject({
      type: "text",
      text: "Echo: one two ",
    });
    expect(message.metadata?.turn).toMatchObject({
      status: "failed",
      error: "answer_interrupted",
    });
    expect(message.metadata?.versions).toEqual([ANSWER_ID]); // the half answer was kept
  });

  it("reports a model that called a tool as an error that says it was counted, with the turn's outcome and its credits", async () => {
    // Its model thought, then called a tool, which a turn never offers, and its server
    // refused the answer: the thought is kept, and counted by guess.
    const { states, errors } = await replay("tool_not_offered.sse");

    expect(errors).toEqual([
      "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words. What the model wrote was counted against your usage.",
    ]);
    const message = last(states);
    expect(message.parts).toEqual([
      { type: "step-start" },
      {
        type: "reasoning",
        id: "reasoning-0",
        text: "They want the news. A web search would do.",
        state: "done",
      },
    ]);
    expect(message.metadata?.turn).toMatchObject({
      status: "failed",
      error: "tool_not_offered",
      answered_by: "standard",
      // A stream that is closed sends no count: what was written is counted by guess.
      output_tokens: null,
      context_tokens: null,
    });
    expect(message.metadata?.turn.credits).toBeGreaterThan(0);
    expect(message.metadata?.versions).toEqual([ANSWER_ID]); // the thought was kept
  });

  it("keeps each call of the chat's tools as a part of its own, between the model's two steps, as the conversation's read keeps it", async () => {
    // Recorded with the shipped `current_time`, at the test's fixed clock: the fake
    // model thought, called it twice, for a zone there is none of and for Tokyo, and
    // asked again with the results, echoed the last. The call that failed keeps the
    // sentence a person is shown, without what its model was told to do next.
    const { states, errors } = await replay("tools.sse");

    expect(errors).toEqual([]);
    const message = last(states);
    expect(message.parts.map((part) => part.type)).toEqual([
      "step-start",
      "reasoning",
      "dynamic-tool",
      "dynamic-tool",
      "step-start",
      "text",
    ]);
    const calls = message.parts.filter((part) => part.type === "dynamic-tool");
    expect(calls).toEqual([
      {
        type: "dynamic-tool",
        toolCallId: "call-1",
        toolName: "current_time",
        state: "output-error",
        input: { timezone: "Mars/Olympus_Mons" },
        errorText: "No time zone is called that.",
      },
      {
        type: "dynamic-tool",
        toolCallId: "call-2",
        toolName: "current_time",
        state: "output-available",
        input: { timezone: "Asia/Tokyo" },
        output: { time: "2026-11-10T21:00:00+09:00", timezone: "Asia/Tokyo" },
      },
    ]);
    expect(message.parts.at(-1)).toEqual({
      type: "text",
      text: "Echo: Tuesday, 10 November 2026, 21:00 in Asia/Tokyo (UTC+09:00)",
      state: "done",
    });

    // The same answer read back: stream and store agree, member for member, and the
    // read is the library's own kind of message.
    const conversation = JSON.parse(recorded("with_tools.json")) as {
      messages: unknown;
    };
    const checked = await safeValidateUIMessages<Message>({
      messages: conversation.messages,
    });
    expect(checked.success).toBe(true);
    if (!checked.success) {
      return;
    }
    const stored = checked.data[1]?.parts.filter(
      (part) => part.type === "dynamic-tool",
    );
    expect(stored).toEqual(calls);
    expect(checked.data[1]?.parts.map((part) => part.type)).toEqual([
      "reasoning",
      "dynamic-tool",
      "dynamic-tool",
      "text",
    ]);
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      // Every time the model was asked, together.
      credits: checked.data[1]?.metadata?.turn.credits,
    });
  });

  it("keeps a search's call with its results, and a page's read and one not read, each a part of its own, across three steps, as the conversation's read keeps them", async () => {
    // Recorded with the shipped `search_web` and `read_page`, through a searcher and a
    // fetcher of the test's own, at the test's fixed clock: a scripted model searched
    // the web, which found three results, then read one of them, looking for words,
    // and couldn't read another, then answered in words. What the page says of them
    // under the answer is made of these parts (ADR 0071).
    const { states, errors } = await replay("sources.sse");

    expect(errors).toEqual([]);
    const message = last(states);
    expect(message.parts.map((part) => part.type)).toEqual([
      "step-start",
      "dynamic-tool",
      "step-start",
      "dynamic-tool",
      "dynamic-tool",
      "step-start",
      "text",
    ]);
    const calls = message.parts.filter((part) => part.type === "dynamic-tool");
    expect(calls).toEqual([
      {
        type: "dynamic-tool",
        toolCallId: "call-0",
        toolName: "search_web",
        state: "output-available",
        input: { query: "velora tern 3 saddle height" },
        output: {
          query: "velora tern 3 saddle height",
          results: [
            {
              url: "https://www.example.com/reviews/velora-tern-3",
              title: "Velora Tern 3, ridden for a year",
            },
            {
              url: "http://example.org/velora/saddle-height",
              title: "Saddle height | Velora Cycles",
            },
            {
              url: "https://forum.example.net/t/tern-3-saddle",
              title: "Tern 3 saddle: too high?",
            },
          ],
        },
      },
      {
        type: "dynamic-tool",
        toolCallId: "call-1",
        toolName: "read_page",
        state: "output-available",
        input: {
          url: "http://example.org/velora/saddle-height",
          find: "saddle height",
        },
        output: {
          url: "http://example.org/velora/saddle-height",
          title: "Saddle height | Velora Cycles",
        },
      },
      {
        type: "dynamic-tool",
        toolCallId: "call-2",
        toolName: "read_page",
        state: "output-error",
        input: { url: "https://forum.example.net/t/tern-3-saddle" },
        errorText: "No site was found at that address.",
      },
    ]);
    // The first call with its input and no end, as each chunk came: what the line that
    // waits says what it does by. The second twice: the third is said before the second
    // has run, and waits for it; then the second's end comes, and the third is the first
    // without one.
    expect(
      states.flatMap((state) => {
        const running = state.parts.find(
          (part) =>
            part.type === "dynamic-tool" && part.state === "input-available",
        );
        return running?.type === "dynamic-tool" ? [running.toolCallId] : [];
      }),
    ).toEqual(["call-0", "call-1", "call-1", "call-2"]);
    expect(message.parts.at(-1)).toEqual({
      type: "text",
      text: "Set the saddle so that your leg is almost straight at the bottom of a turn.",
      state: "done",
    });

    // The same answer read back: stream and store agree, member for member, and the
    // read is the library's own kind of message.
    const conversation = JSON.parse(recorded("with_sources.json")) as {
      messages: unknown;
    };
    const checked = await safeValidateUIMessages<Message>({
      messages: conversation.messages,
    });
    expect(checked.success).toBe(true);
    if (!checked.success) {
      return;
    }
    expect(
      checked.data[1]?.parts.filter((part) => part.type === "dynamic-tool"),
    ).toEqual(calls);
    expect(checked.data[1]?.parts.map((part) => part.type)).toEqual([
      "dynamic-tool",
      "dynamic-tool",
      "dynamic-tool",
      "text",
    ]);
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      // Every time the model was asked, together.
      credits: checked.data[1]?.metadata?.turn.credits,
    });
  });

  it("carries in the metadata the passages the turn's model was shown, from before its first word to the end, and no part of its own", async () => {
    // Recorded with a question that brought two documents, whose model was shown
    // passages of both, each line of their text quoted, after the outline of the one
    // with headings: the fake model echoes what it was shown.
    const { states, errors } = await replay("passages.sse");
    const chunks = await chunksOf("passages.sse");

    expect(errors).toEqual([]);
    const first = states[0];
    expect(first?.metadata?.turn.status).toBe("running");
    expect(first?.parts.filter((part) => part.type === "text")).toEqual([]);
    expect(first?.metadata?.turn.passages).toEqual(SHOWN);
    expect(
      states.filter(
        (state) =>
          JSON.stringify(state.metadata?.turn.passages) !==
          JSON.stringify(SHOWN),
      ),
    ).toEqual([]);
    expect(last(states).metadata?.turn).toMatchObject({
      status: "completed",
      passages: SHOWN,
    });
    // No chunk of a kind the other recordings haven't, and the message's parts are the
    // answer's.
    expect([...new Set(chunks.map((chunk) => chunk.type))]).toEqual([
      "start",
      "start-step",
      "text-start",
      "text-delta",
      "text-end",
      "finish-step",
      "finish",
    ]);
    expect(last(states).parts.map((part) => part.type)).toEqual([
      "step-start",
      "text",
    ]);
    const answer = last(states).parts.at(-1);
    expect(answer?.type === "text" ? answer.text : "").toMatch(
      /^Echo: <outline document="Tern 3 manual\.pdf" passages="2">\nTern 3\n- Chain care\n- Saddle\n<\/outline>\n\n<passage number="1" document="Tern 3 manual\.pdf" page="3" under="Tern 3 > Chain care">\n> Oil the chain every month/,
    );
  });
});

describe("a recorded conversation, read by the ai package", () => {
  it("is a list of the library's own kind of message", async () => {
    const conversation = JSON.parse(recorded("conversation.json")) as {
      messages: unknown;
    };

    const checked = await safeValidateUIMessages<Message>({
      messages: conversation.messages,
    });

    expect(checked.success).toBe(true);
    if (!checked.success) {
      return;
    }
    expect(checked.data.map((message) => message.role)).toEqual([
      "user",
      "assistant",
    ]);
    expect(checked.data[1]?.parts).toEqual([
      { type: "reasoning", text: "Blue light scatters most." },
      { type: "text", text: "Echo: Why is the sky blue?" },
    ]);
    expect(checked.data[1]?.id).toBe(ANSWER_ID);
  });

  it("is a list of the library's own kind of message when its question brought documents, which the question's metadata says, and its answer's the passages its model was shown", async () => {
    const conversation = JSON.parse(recorded("with_documents.json")) as {
      messages: unknown;
    };

    const checked = await safeValidateUIMessages<Message>({
      messages: conversation.messages,
    });

    expect(checked.success).toBe(true);
    if (!checked.success) {
      return;
    }
    const [question, answer] = checked.data;
    expect(question?.role).toBe("user");
    expect(
      question?.metadata?.documents?.map(({ id, name, kind }) => ({
        id,
        name,
        kind,
      })),
    ).toEqual([
      { id: RECORDED.manual, name: "Tern 3 manual.pdf", kind: "pdf" },
      { id: RECORDED.notes, name: "notes.md", kind: "text" },
    ]);
    expect(answer?.role).toBe("assistant");
    expect(answer?.metadata?.documents).toEqual([]);
    expect(answer?.metadata?.turn.passages).toEqual(SHOWN);
    expect(answer?.parts.map((part) => part.type)).toEqual(["text"]);
  });
});
