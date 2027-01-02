// Under an answer that has ended, one quiet line says what it took: how fast the model
// wrote, how long its first word took, and what it cost (ADR 0015, revision "an answer
// says what it took"). The rules and the words are lib/chat/figures.ts's, and tested
// there; here, when the line is on the page, and how a person and a screen reader find
// it. That it waits for the code that draws markdown is in renderer.test.tsx.
import { act, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Conversation, MessageMetadata, Turn } from "@/lib/api/client";
import {
  answer,
  conversation,
  fakeApi,
  json,
  question,
  sentByHand,
  streamed,
  turn,
} from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const CONVERSATION = "GET /api/conversations/*";

/** What the line is called, for a screen reader. */
const LINE = "What this answer took";

// The recorded answer of `figures.sse`, and what its turn took, as the API's test
// that records it chose it: 34 tokens in the model's own 4 seconds, the first word
// 1.2 seconds after the question, 1,234 credits.
const WORDS = "Thirty-four tokens, in four seconds.";
const TOOK = ["8.5 tokens a second", "first word after 1.2 s", "1,234 credits"];
// Its events: `start`, `start-step`, `text-start` and the two pieces of its words,
// then `text-end`, `finish-step` and `finish`, and the line that ends the stream.
const UP_TO_THE_WORDS = 5;
const UP_TO_THE_FINISH = 8;
// What the page says under an answer that reached the longest an answer may be, as
// `cut_off.sse` does, whose events are as many.
const CUT_OFF =
  "The answer reached the longest a single answer may be, and stops here.";

// The recorded answer of `thought_unseen.sse`: a model that thought unseen before its
// first word, whose server said nothing of how long it took to write, and had counted
// 1,444 of its 1,678 tokens by that first word, which came 4.1 seconds after the
// question; the end 0.9 seconds after it. 22 tokens read, at a credit a token.
const UNSEEN_WORDS = "Most of it was thought, and never shown.";
const UNSEEN_TOOK = [
  "260 tokens a second",
  "first word after 4.1 s",
  "1,700 credits",
];
/** What the page said of it before it counted from the first word on: all of its
 * tokens over those 0.9 seconds. */
const ALL_OVER_THE_TAIL = "1,864 tokens a second";

/** The turn a recorded stream ends with: what the conversation says of it once it is
 * stored. */
function recordedTurn(name: string): Turn {
  const chunks = recorded(name)
    .split("\n\n")
    .map((event) => event.replace(/^data: /, ""))
    .filter((payload) => payload.startsWith("{"))
    .map(
      (payload) =>
        JSON.parse(payload) as {
          type: string;
          messageMetadata?: MessageMetadata;
        },
    );
  const ended = chunks.find((chunk) => chunk.type === "finish")?.messageMetadata
    ?.turn;
  if (ended === undefined || ended === null) {
    throw new Error(`${name} ends with no turn`);
  }
  return ended;
}

/** The line under the answer, as a screen reader finds it. */
function line(): HTMLElement | null {
  return screen.queryByRole("list", { name: LINE });
}

/** What each item of the line says. */
function said(list: HTMLElement): string[] {
  return within(list)
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

/** Give the page a moment with what has just arrived, when nothing is to change for
 * it: whatever it does with an answer takes it milliseconds. */
async function afterAMoment(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, 100);
      }),
  );
}

describe("what an answer took", () => {
  it("is said under the answer once it has ended, a figure an item, as its turn's record has it", async () => {
    fakeApi().on(TURNS, () => streamed("figures.sse"));
    const user = open();

    await ask(user, "How fast was that?");

    const took = await screen.findByRole("list", { name: LINE });
    const shown = screen.getByRole("article", { name: "Actio" });
    // After the answer, not in it: the article is the model's words and nothing else.
    expect(shown).not.toContainElement(took);
    expect(shown.nextElementSibling).toBe(took);
    expect(shown.textContent).toBe(WORDS);
    // Only the figures: what stands between them says nothing to anyone.
    expect(said(took)).toEqual(TOOK);
    // A dot before each of them, the first too: whichever item begins a row in a narrow
    // window has one that the list cuts off (ADR 0032, revision "an answer's line has no
    // dot where a row begins"), which a real browser shows (e2e/figures.spec.ts). Each is
    // drawn, and hidden from a screen reader.
    for (const item of within(took).getAllByRole("listitem")) {
      expect(item.children).toHaveLength(1);
      const [dot] = item.children;
      expect(item.firstChild).toBe(dot);
      expect(dot).toHaveAttribute("aria-hidden", "true");
      expect(dot).toBeEmptyDOMElement();
    }
    // The log says what is added to it, and this is no news: a screen reader finds it
    // after the answer, and isn't told of it when it appears.
    expect(took).toHaveAttribute("aria-live", "off");
    // A question says nothing of the sort: one line, for the one answer, and after the
    // question's own, with the button that edits it, comes the answer.
    expect(screen.getAllByRole("list", { name: LINE })).toHaveLength(1);
    expect(
      screen.getByRole("article", { name: "You" }).nextElementSibling
        ?.nextElementSibling,
    ).toBe(shown);
  });

  it("is not said while the answer arrives, nor once its last chunk is in before the stream has ended", async () => {
    const answering = sentByHand("figures.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();

    await ask(user, "How fast was that?");
    answering.send(UP_TO_THE_WORDS);
    expect(await screen.findByText(WORDS)).toBeVisible();
    expect(line()).not.toBeInTheDocument();
    // The turn as it was recorded, with every figure: the answer is still arriving.
    answering.send(UP_TO_THE_FINISH - UP_TO_THE_WORDS);
    await afterAMoment();
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
    expect(line()).not.toBeInTheDocument();

    answering.end();

    const took = await screen.findByRole("list", { name: LINE });
    expect(said(took)).toEqual(TOOK);
  });

  // In the frame in which an answer ends, all of its words are drawn once more. The
  // line comes with the next one: drawn in the same frame, it took Safari's engine
  // past what a frame may take at the end of a long answer (ADR 0015, revision "what
  // an answer took comes a frame after its last words").
  it("comes a frame after the last words of an answer that arrived, not in the frame that draws them", async () => {
    const answering = sentByHand("figures.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, "How fast was that?");
    answering.send(UP_TO_THE_FINISH);
    expect(await screen.findByText(WORDS)).toBeVisible();
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();

    answering.end();

    // The answer has ended, with every word of it on the page: the line is not there.
    expect(
      await screen.findByRole("button", { name: "Send" }),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(screen.getByRole("article", { name: "Actio" }).textContent).toBe(
      WORDS,
    );
    expect(line()).not.toBeInTheDocument();

    act(() => {
      nextFrame();
    });

    const took = await screen.findByRole("list", { name: LINE });
    expect(said(took)).toEqual(TOOK);
  });

  it("has the notice of how the turn ended wait for the same frame: neither is there before it", async () => {
    // An answer that reached the longest an answer may be: counted, and stopped there.
    const answering = sentByHand("cut_off.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, "Count to a hundred.");
    answering.send(UP_TO_THE_FINISH);
    expect(await screen.findByText("One, two, three")).toBeVisible();
    const nextFrame = holdFrames();

    answering.end();

    expect(
      await screen.findByRole("button", { name: "Send" }),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(line()).not.toBeInTheDocument();
    expect(screen.queryByText(CUT_OFF)).not.toBeInTheDocument();

    act(() => {
      nextFrame();
    });

    const took = await screen.findByRole("list", { name: LINE });
    const notice = await screen.findByText(CUT_OFF);
    // Both are there now, the line right after its answer and the notice after the
    // line: where the page draws them, whenever each comes.
    expect(
      screen.getByRole("article", { name: "Actio" }).nextElementSibling,
    ).toBe(took);
    expect(
      took.compareDocumentPosition(notice) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).not.toBe(0);
  });

  it("is said of a stored answer at once, with no frame to wait for", async () => {
    // No frame comes in this test: a stored answer never arrived on this page.
    holdFrames();
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "How fast was that?"),
          answer(
            RECORDED.answer,
            WORDS,
            RECORDED.question,
            recordedTurn("figures.sse"),
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const took = await screen.findByRole("list", { name: LINE });
    expect(said(took)).toEqual(TOOK);
  });

  it("is said of a stored answer in the same words as of the same answer that arrived", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "How fast was that?"),
          answer(
            RECORDED.answer,
            WORDS,
            RECORDED.question,
            recordedTurn("figures.sse"),
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const took = await screen.findByRole("list", { name: LINE });
    expect(said(took)).toEqual(TOOK);
  });

  // ADR 0015, revision "how fast a model wrote is counted from its first piece on".
  it("says how fast a model that thought unseen wrote after its first word, as the answer arrives", async () => {
    expect(recordedTurn("thought_unseen.sse")).toMatchObject({
      generation_ms: null,
      output_tokens: 1678,
      first_word_tokens: 1444,
    });
    fakeApi().on(TURNS, () => streamed("thought_unseen.sse"));
    const user = open();

    await ask(user, "How fast was that, after the thinking?");

    const took = await screen.findByRole("list", { name: LINE });
    expect(screen.getByRole("article", { name: "Actio" }).textContent).toBe(
      UNSEEN_WORDS,
    );
    expect(said(took)).toEqual(UNSEEN_TOOK);
    expect(said(took)).not.toContain(ALL_OVER_THE_TAIL);
  });

  it("says the same of that answer stored", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "How fast was that, after the thinking?"),
          answer(
            RECORDED.answer,
            UNSEEN_WORDS,
            RECORDED.question,
            recordedTurn("thought_unseen.sse"),
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const took = await screen.findByRole("list", { name: LINE });
    expect(said(took)).toEqual(UNSEEN_TOOK);
    expect(said(took)).not.toContain(ALL_OVER_THE_TAIL);
  });

  it("says of an answer that was stopped only what its record has", async () => {
    // Its model never said how many tokens it wrote: there is no rate. What it wrote is
    // paid for, by the server's guess, and its first word came. The recording's clock
    // stands still, so that was at the moment of the question.
    const record = recordedTurn("stopped.sse");
    const api = fakeApi().on(TURNS, () => streamed("stopped.sse"));
    // Another window stopped it: the page asks whether the conversation is there still.
    api.on(CONVERSATION, (call) => {
      const { message } = api.to(TURNS)[0]?.body as { message: { id: string } };
      return json(
        200,
        conversation(call.path.split("/")[3] ?? "", [
          question(message.id, "Count to a hundred."),
          answer(RECORDED.answer, "One, two, three", message.id, record),
        ]),
      );
    });
    const user = open();

    await ask(user, "Count to a hundred.");

    const took = await screen.findByRole("list", { name: LINE });
    expect(record.status).toBe("stopped");
    expect(said(took)).toEqual([
      "first word after 10 ms",
      `${String(record.credits)} credits`,
    ]);
  });

  it("is no list at all for an answer whose record has no figure", async () => {
    // Given up on, a minute after its server was last heard from: what it had written
    // is its answer, and it cost nothing.
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Name a bike part."),
          answer(
            RECORDED.answer,
            "The saddle, which",
            RECORDED.question,
            turn({
              status: "interrupted",
              finish_reason: null,
              input_tokens: null,
              cached_input_tokens: null,
              output_tokens: null,
              credits: null,
              first_word_at: null,
            }),
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const shown = await screen.findByRole("article", { name: "Actio" });
    expect(await within(shown).findByText("The saddle, which")).toBeVisible();
    await afterAMoment();
    // Not an empty one: nothing follows the answer but the buttons that say it was good or
    // bad (ADR 0100), and the last element of its step, which is never displayed and holds
    // nothing (ADR 0091, revision of 2026-12-29).
    expect(line()).not.toBeInTheDocument();
    const buttons = shown.nextElementSibling;
    expect(buttons?.children).toHaveLength(2);
    expect(buttons).toContainElement(
      screen.getByRole("button", { name: "Good answer" }),
    );
    const after = buttons?.nextElementSibling;
    expect(after).toBe(shown.parentElement?.lastElementChild);
    expect(after).not.toBeVisible();
    expect(after?.childElementCount).toBe(0);
    expect(after?.textContent).toBe("");
  });

  it("is not said of an answer that has no words, though its turn was counted", async () => {
    // Its model answered with nothing, and said what it had read: that is paid for.
    // An answer with nothing in it isn't drawn, so there is nothing to say it under:
    // the page says that the model gave no answer.
    expect(recordedTurn("no_words.sse")).toMatchObject({
      status: "completed",
      credits: 30,
    });
    fakeApi().on(TURNS, () => streamed("no_words.sse"));
    const user = open();

    await ask(user, "Say nothing.");

    expect(await screen.findByText("The model gave no answer.")).toBeVisible();
    expect(
      screen.queryByRole("article", { name: "Actio" }),
    ).not.toBeInTheDocument();
    expect(line()).not.toBeInTheDocument();
  });

  // Of an answer whose model called the chat's tools, the record is its last request's,
  // and by the clock the time from the first word to the end is the whole turn's, its
  // tools' runs among it (ADR 0071).
  describe("of an answer that called a tool", () => {
    // The recorded answer of `with_sources.json`, which searched the web and read a
    // page, its record's figures changed: 37 tokens written, the first word a second
    // after the question and the end a second after that.
    const CLOCKED = {
      output_tokens: 37,
      first_word_at: "2026-11-10T12:00:01Z",
      finished_at: "2026-11-10T12:00:02Z",
    } satisfies Partial<Turn>;
    const SOURCES_WORDS =
      "Set the saddle so that your leg is almost straight at the bottom of a turn.";

    /** That conversation, its answer's record changed by `changes`, and with its calls
     * or its words alone. */
    function withSources(changes: Partial<Turn>, calls: boolean): Conversation {
      const stored = JSON.parse(recorded("with_sources.json")) as Conversation;
      const [asked, answered] = stored.messages;
      const recordedTurn = answered?.metadata.turn;
      if (
        asked === undefined ||
        answered === undefined ||
        recordedTurn === undefined ||
        recordedTurn === null
      ) {
        throw new Error("with_sources.json holds no question and answer");
      }
      return {
        ...stored,
        messages: [
          asked,
          {
            ...answered,
            parts: calls
              ? answered.parts
              : answered.parts.filter((part) => part.type === "text"),
            metadata: {
              ...answered.metadata,
              turn: { ...recordedTurn, ...changes },
            },
          },
        ],
      };
    }

    it("says no rate where its model's server said no time of its own, and the rest as ever", async () => {
      fakeApi().on(CONVERSATION, () => json(200, withSources(CLOCKED, true)));

      open(`/c/${RECORDED.conversation}`);

      const took = await screen.findByRole("list", { name: LINE });
      expect(
        within(screen.getByRole("article", { name: "Actio" })).getByText(
          SOURCES_WORDS,
        ),
      ).toBeVisible();
      expect(said(took)).toEqual(["first word after 1.0 s", "2,556 credits"]);
    });

    it("says the same record's rate by the clock where the answer called nothing", async () => {
      fakeApi().on(CONVERSATION, () => json(200, withSources(CLOCKED, false)));

      open(`/c/${RECORDED.conversation}`);

      const took = await screen.findByRole("list", { name: LINE });
      expect(said(took)).toEqual([
        "37 tokens a second",
        "first word after 1.0 s",
        "2,556 credits",
      ]);
    });

    it("says its rate by its model's server's own time", async () => {
      fakeApi().on(CONVERSATION, () =>
        json(200, withSources({ ...CLOCKED, generation_ms: 4000 }, true)),
      );

      open(`/c/${RECORDED.conversation}`);

      const took = await screen.findByRole("list", { name: LINE });
      expect(said(took)).toEqual([
        "9.3 tokens a second",
        "first word after 1.0 s",
        "2,556 credits",
      ]);
    });
  });

  it("is not said of an answer the conversation says is still being written, until it has ended", async () => {
    // Another window asked, and this page reads along with the answer.
    const answering = sentByHand("figures.sse");
    fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(
            RECORDED.conversation,
            [question(RECORDED.question, "How fast was that?")],
            turn({
              status: "running",
              finish_reason: null,
              input_tokens: null,
              cached_input_tokens: null,
              output_tokens: null,
              credits: null,
              first_word_at: null,
              finished_at: null,
            }),
          ),
        ),
      )
      .on(STREAM, answering.answer);

    open(`/c/${RECORDED.conversation}`);
    answering.send(UP_TO_THE_FINISH);

    expect(await screen.findByText(WORDS)).toBeVisible();
    await afterAMoment();
    expect(line()).not.toBeInTheDocument();

    answering.end();

    const took = await screen.findByRole("list", { name: LINE });
    expect(said(took)).toEqual(TOOK);
  });
});
