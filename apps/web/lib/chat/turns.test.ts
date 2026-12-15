import { describe, expect, it, vi } from "vitest";

import { ApiProblem } from "@/lib/api/client";

import type { ChatMessage } from "./messages";
import { GIVEN_UP_AFTER_MS, turnRequest, turnTransport } from "./turns";
import type { JoinOptions, Turns } from "./turns";

function message(
  id: string,
  role: "user" | "assistant",
  text: string,
): ChatMessage {
  return { id, role, parts: [{ type: "text", text }] };
}

/** The browser's `fetch`, in the test's hands, for one request: it keeps what it was
 * handed, answers when the test says, and fails as the browser's does, with its signal's
 * reason, when that signal is aborted before it answered. */
function aBrowser() {
  const handed: { url: string; init: RequestInit | undefined }[] = [];
  let answer: (response: Response) => void = () => undefined;
  let fail: (error: Error) => void = () => undefined;
  let tell: () => void = () => undefined;
  const reached = new Promise<void>((resolve) => {
    tell = resolve;
  });
  const fetching = vi.fn((url: string, init?: RequestInit) => {
    handed.push({ url, init });
    tell();
    return new Promise<Response>((resolve, reject) => {
      answer = resolve;
      fail = reject;
      const signal = init?.signal;
      signal?.addEventListener("abort", () => {
        reject(signal.reason as Error);
      });
    });
  });
  vi.stubGlobal("fetch", fetching);
  return {
    fetching,
    handed,
    /** Kept once the request has been handed to the browser. */
    reached,
    /** The signal the browser's request was handed. */
    signal: () => handed[0]?.init?.signal ?? undefined,
    answer: (response: Response) => {
      answer(response);
    },
    fail: (error: Error) => {
      fail(error);
    },
  };
}

/** What the API answers to a turn's request that it takes: the stream, as yet unread. */
function aStream(): Response {
  return new Response("data: [DONE]\n\n", {
    headers: {
      "content-type": "text/event-stream",
      "x-vercel-ai-ui-message-stream": "v1",
    },
  });
}

/** What the API answers to one it refuses, before it keeps anything of it. */
function aRefusal(): Response {
  return new Response(
    JSON.stringify({
      type: "about:blank",
      title: "",
      status: 429,
      detail: "Too many messages in a short time. Try again in 40 seconds.",
      retry_after: 40,
    }),
    {
      status: 429,
      headers: { "content-type": "application/problem+json" },
    },
  );
}

/** Ask `turns` for an answer to a first question, as the library asks, with `signal`:
 * its own, which it aborts to give the request up. Hands back how that ended: the
 * stream, or what it failed with. */
function askFor(
  turns: Turns,
  signal: AbortSignal,
): Promise<{ stream: unknown } | { failed: unknown }> {
  return turns.transport
    .sendMessages({
      chatId: "c1",
      messages: [message("q1", "user", "Why is the sky blue?")],
      trigger: "submit-message",
      messageId: undefined,
      abortSignal: signal,
    })
    .then(
      (stream) => ({ stream }),
      (error: unknown) => ({ failed: error }),
    );
}

describe("turnRequest", () => {
  it("sends a first question with nothing before it", () => {
    const request = turnRequest({
      messages: [message("q1", "user", "Why is the sky blue?")],
      trigger: "submit-message",
      thinking: false,
    });

    expect(request).toEqual({
      message: {
        id: "q1",
        parts: [{ type: "text", text: "Why is the sky blue?" }],
      },
      parent_id: null,
      thinking: false,
    });
  });

  it("sends a later question as following the answer before it", () => {
    const request = turnRequest({
      messages: [
        message("q1", "user", "Why is the sky blue?"),
        message("a1", "assistant", "Because of scattering."),
        message("q2", "user", "And at sunset?"),
      ],
      trigger: "submit-message",
      thinking: true,
    });

    expect(request).toMatchObject({
      message: { id: "q2" },
      parent_id: "a1",
      thinking: true,
    });
  });

  it("sends only the question's text, never the whole conversation", () => {
    const question: ChatMessage = {
      id: "q1",
      role: "user",
      // What the page reads of a question: no turn, and the documents it brought.
      metadata: { turn: null, documents: [] },
      parts: [
        { type: "text", text: "Hello", state: "done" },
        { type: "reasoning", text: "not the sender's to send" },
      ],
    };

    const request = turnRequest({
      messages: [question],
      trigger: "submit-message",
      thinking: false,
    });

    expect(request.message).toEqual({
      id: "q1",
      parts: [{ type: "text", text: "Hello" }],
    });
    expect(Object.keys(request).sort()).toEqual([
      "message",
      "parent_id",
      "thinking",
    ]);
  });

  it("asks for another answer to a question that is already stored", () => {
    const request = turnRequest({
      messages: [
        message("q1", "user", "Why is the sky blue?"),
        message("a1", "assistant", "Because of scattering."),
        message("q2", "user", "And at sunset?"),
      ],
      trigger: "regenerate-message",
      thinking: false,
    });

    expect(request).toEqual({ answer_to: "q2", thinking: false });
  });

  it("names the model only when another than the default one is to answer", () => {
    const messages = [message("q1", "user", "Why is the sky blue?")];

    const asked = turnRequest({
      messages,
      trigger: "submit-message",
      thinking: false,
      model: "local",
    });
    const again = turnRequest({
      messages,
      trigger: "regenerate-message",
      thinking: false,
      model: "local",
    });

    expect(asked).toMatchObject({ message: { id: "q1" }, model: "local" });
    expect(again).toEqual({ answer_to: "q1", thinking: false, model: "local" });
  });

  it("names the documents a new question brings, in their order, and none for another answer", () => {
    const messages = [message("q1", "user", "How often do I oil the chain?")];

    const asked = turnRequest({
      messages,
      trigger: "submit-message",
      thinking: false,
      documents: ["d2", "d1"],
    });
    const again = turnRequest({
      messages,
      trigger: "regenerate-message",
      thinking: false,
      documents: ["d2", "d1"],
    });

    expect(asked).toEqual({
      message: {
        id: "q1",
        parts: [{ type: "text", text: "How often do I oil the chain?" }],
        documents: ["d2", "d1"],
      },
      parent_id: null,
      thinking: false,
    });
    expect(again).toEqual({ answer_to: "q1", thinking: false });
  });

  it("says nothing of documents for a question that brings none", () => {
    const request = turnRequest({
      messages: [message("q1", "user", "Why is the sky blue?")],
      trigger: "submit-message",
      thinking: false,
      documents: [],
    });

    expect(request).toEqual({
      message: {
        id: "q1",
        parts: [{ type: "text", text: "Why is the sky blue?" }],
      },
      parent_id: null,
      thinking: false,
    });
  });

  it("asks for the chat's tools where they are asked for, for a new question and for another answer", () => {
    const messages = [message("q1", "user", "What time is it in Tokyo?")];

    const asked = turnRequest({
      messages,
      trigger: "submit-message",
      thinking: false,
      tools: true,
    });
    const again = turnRequest({
      messages,
      trigger: "regenerate-message",
      thinking: false,
      model: "local",
      tools: true,
    });

    expect(asked).toEqual({
      message: {
        id: "q1",
        parts: [{ type: "text", text: "What time is it in Tokyo?" }],
      },
      parent_id: null,
      thinking: false,
      tools: true,
    });
    expect(again).toEqual({
      answer_to: "q1",
      thinking: false,
      model: "local",
      tools: true,
    });
  });

  it.each([
    { how: "asked not to", tools: false },
    { how: "not asked", tools: undefined },
  ])(
    "says nothing of tools where they are $how: the request is the one sent before the page had a switch for them, to the byte",
    ({ tools }) => {
      const messages = [message("q1", "user", "Why is the sky blue?")];

      const asked = turnRequest({
        messages,
        trigger: "submit-message",
        thinking: true,
        model: "local",
        tools,
      });
      const again = turnRequest({
        messages,
        trigger: "regenerate-message",
        thinking: false,
        tools,
      });

      // No member at all: one that is there and undefined would pass `toEqual`.
      expect(JSON.stringify(asked)).toBe(
        '{"message":{"id":"q1","parts":[{"type":"text","text":"Why is the sky blue?"}]},"parent_id":null,"thinking":true,"model":"local"}',
      );
      expect(JSON.stringify(again)).toBe('{"answer_to":"q1","thinking":false}');
      expect(asked).not.toHaveProperty("tools");
      expect(again).not.toHaveProperty("tools");
    },
  );

  it("refuses to ask for an answer to an answer", () => {
    expect(() =>
      turnRequest({
        messages: [
          message("q1", "user", "Why is the sky blue?"),
          message("a1", "assistant", "Because of scattering."),
        ],
        trigger: "regenerate-message",
        thinking: false,
      }),
    ).toThrow("Only a question can be answered");
  });
});

describe("turnTransport", () => {
  it("reads along with a turn at that turn's stream", async () => {
    const asked: { url: string; method: string | undefined }[] = [];
    // The library hands `fetch` the address as text.
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
      asked.push({ url, method: init?.method });
      // The turn has ended: there is nothing to read along with.
      return Promise.resolve(new Response(null, { status: 204 }));
    });
    const turn: JoinOptions = { turn: "t?1" };

    const stream = await turnTransport("c 1/2").transport.reconnectToStream({
      chatId: "c 1/2",
      metadata: turn,
    });

    expect(stream).toBeNull();
    // Each id is a single segment of the address, however it is written.
    expect(asked).toEqual([
      { url: "/api/conversations/c%201%2F2/turns/t%3F1/stream", method: "GET" },
    ]);
  });

  it("refuses to read along without being told which turn", async () => {
    const fetching = vi.fn();
    vi.stubGlobal("fetch", fetching);

    await expect(
      turnTransport("c1").transport.reconnectToStream({ chatId: "c1" }),
    ).rejects.toThrow("Only a turn can be read along with");
    expect(fetching).not.toHaveBeenCalled();
  });

  it("gives up a join at once, with the library's own signal: its turn exists already", async () => {
    const browser = aBrowser();
    const library = new AbortController();
    const joined: JoinOptions = { turn: "t1" };

    const joining = turnTransport("c1")
      .transport.reconnectToStream({
        chatId: "c1",
        metadata: joined,
        abortSignal: library.signal,
      })
      .catch((error: unknown) => error);
    await browser.reached;
    expect(browser.signal()).toBe(library.signal);
    library.abort();

    expect(await joining).toBe(library.signal.reason);
  });
});

// The request that asks for an answer is given up only once the server has answered
// it, whoever asks for it to be given up (ADR 0022, revision "a question's request is
// given up only once the server has answered it").
describe("a turn's request for an answer", () => {
  it("never given up, is the browser's own request: its stream handed on, a refusal thrown as the problem it is, and kept for nobody", async () => {
    const browser = aBrowser();
    const turns = turnTransport("c1");
    const library = new AbortController();

    const answered = askFor(turns, library.signal);
    await browser.reached;
    // A signal of its own: the library's never reaches the browser.
    expect(browser.signal()).toBeDefined();
    expect(browser.signal()).not.toBe(library.signal);
    expect(browser.handed[0]?.init?.method).toBe("POST");
    browser.answer(aStream());

    expect(await answered).toHaveProperty("stream");
    expect(browser.signal()?.aborted).toBe(false);

    const refused = aBrowser();
    const asking = askFor(turns, new AbortController().signal);
    await refused.reached;
    refused.answer(aRefusal());

    const { failed } = (await asking) as { failed: unknown };
    expect(failed).toBeInstanceOf(ApiProblem);
    expect((failed as ApiProblem).status).toBe(429);
    // The library reports this one itself.
    expect(turns.unheard()).toBeNull();
  });

  it("given up before it is sent, is never sent", async () => {
    const browser = aBrowser();
    const library = new AbortController();
    library.abort();

    const { failed } = (await askFor(turnTransport("c1"), library.signal)) as {
      failed: unknown;
    };

    expect(failed).toBe(library.signal.reason);
    expect(failed).toMatchObject({ name: "AbortError" });
    expect(browser.fetching).not.toHaveBeenCalled();
  });

  it("given up before its answer, waits for it, and is given up once the stream comes, nothing of it read", async () => {
    const browser = aBrowser();
    const turns = turnTransport("c1");
    const library = new AbortController();
    const asking = askFor(turns, library.signal);
    await browser.reached;

    library.abort();

    expect(browser.signal()?.aborted).toBe(false);

    const stream = aStream();
    browser.answer(stream);
    const { failed } = (await asking) as { failed: unknown };

    // As an aborted `fetch` fails: the connection closes, and the API's reader leaves.
    expect(failed).toBe(library.signal.reason);
    expect(failed).toMatchObject({ name: "AbortError" });
    expect(browser.signal()?.aborted).toBe(true);
    expect(stream.bodyUsed).toBe(false);
    expect(turns.unheard()).toBeNull();
  });

  it("given up before its answer, and refused: the refusal is kept, handed back once, and thrown on", async () => {
    const browser = aBrowser();
    const turns = turnTransport("c1");
    const library = new AbortController();
    const asking = askFor(turns, library.signal);
    await browser.reached;

    library.abort();
    browser.answer(aRefusal());
    const { failed } = (await asking) as { failed: unknown };

    expect(failed).toBeInstanceOf(ApiProblem);
    expect((failed as ApiProblem).status).toBe(429);
    expect(turns.unheard()).toBe(failed);
    expect(turns.unheard()).toBeNull();
  });

  it("given up before its answer, and unanswered, fails as the browser's request did, and keeps nothing", async () => {
    const browser = aBrowser();
    const turns = turnTransport("c1");
    const library = new AbortController();
    const asking = askFor(turns, library.signal);
    await browser.reached;

    library.abort();
    const lost = new TypeError("Failed to fetch");
    browser.fail(lost);

    expect(await asking).toEqual({ failed: lost });
    expect(turns.unheard()).toBeNull();
  });

  it("given up before its answer, is given up as it is once there is no answer for so long after that", async () => {
    // The number itself: the page of known limitations says 20 seconds, and it is above
    // the 15 the API gives a question to be embedded before it refuses it.
    expect(GIVEN_UP_AFTER_MS).toBe(20_000);
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const browser = aBrowser();
    const library = new AbortController();
    const asking = askFor(turnTransport("c1"), library.signal);
    await browser.reached;
    // The time before Stop counts for nothing.
    vi.advanceTimersByTime(5_000);

    library.abort();
    vi.advanceTimersByTime(GIVEN_UP_AFTER_MS - 1);

    expect(browser.signal()?.aborted).toBe(false);

    vi.advanceTimersByTime(1);

    expect(browser.signal()?.aborted).toBe(true);
    expect(await asking).toEqual({
      failed: library.signal.reason as unknown,
    });
    expect(vi.getTimerCount()).toBe(0);
  });

  it("leaves no timer once it has ended: a request refused after it was given up is not aborted later", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const browser = aBrowser();
    const library = new AbortController();
    const asking = askFor(turnTransport("c1"), library.signal);
    await browser.reached;
    library.abort();
    browser.answer(aRefusal());
    await asking;

    expect(vi.getTimerCount()).toBe(0);
    vi.advanceTimersByTime(GIVEN_UP_AFTER_MS);
    expect(browser.signal()?.aborted).toBe(false);
  });

  it("given up after its answer began, is given up at once, and no timer is set for it", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const browser = aBrowser();
    const library = new AbortController();
    const asking = askFor(turnTransport("c1"), library.signal);
    await browser.reached;
    browser.answer(aStream());
    expect(await asking).toHaveProperty("stream");

    library.abort();

    expect(browser.signal()?.aborted).toBe(true);
    expect(browser.signal()?.reason).toBe(library.signal.reason);
    expect(vi.getTimerCount()).toBe(0);
  });
});
