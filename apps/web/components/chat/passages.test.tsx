// Under an answer whose model was shown passages of documents, one folded line says how
// many, and opens to the list of them: each by its number, as the answer names it, its
// document's name and where in the document it is from, as the turn's record says them
// (ADR 0062). The words are lib/chat/passages.ts's, and tested there; here, when the
// line is on the page, where, and how a person and a screen reader find it. When what
// the answer took comes, which the line comes with, is figures.test.tsx's.
import { act, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Conversation, StoredMessage, Turn } from "@/lib/api/client";
import {
  answer,
  conversation,
  fakeApi,
  json,
  question,
  sentByHand,
  turn,
} from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";

/** What the list is called, for a screen reader, and what its line says. */
const LIST = "Passages shown to the model";
const THREE = "3 passages shown to the model";
/** What the answer took, under it: the line after this one. */
const TOOK = "What this answer took";
/** The files under a question. */
const FILES = "Files with this question";

/** What each item says of the recorded turn's three passages. */
const SHOWN = [
  "[1] Tern 3 manual.pdf, page 3, Tern 3 > Chain care",
  "[2] notes.md, passage 1",
  "[3] Tern 3 manual.pdf, page 4, Tern 3 > Saddle",
];

// The recorded turn of `passages.sse`: its question brought two documents, and its
// model was shown three passages of them. Its events: `start`, `start-step`,
// `text-start`, the pieces of its words, then `text-end`, `finish-step` and `finish`,
// and the line that ends the stream.
const UP_TO_THE_WORDS = 64;
const UP_TO_THE_FINISH = 67;
/** How the fake model's echo ends: the question, after the passages it was shown. */
const QUESTION = "How often do I oil the chain?";

/** The recorded conversation whose question brought two documents, and whose answer's
 * model was shown three passages of them. */
function withDocuments(): Conversation {
  return JSON.parse(recorded("with_documents.json")) as Conversation;
}

/** Its question and its answer. */
function recordedExchange(): [StoredMessage, StoredMessage] {
  const [asked, answered] = withDocuments().messages;
  if (asked === undefined || answered === undefined) {
    throw new Error("with_documents.json holds no question and answer");
  }
  return [asked, answered];
}

/** The recorded answer's turn: what it was shown, what it took. */
function recordedTurn(): Turn {
  const turned = recordedExchange()[1].metadata.turn;
  if (turned === undefined || turned === null) {
    throw new Error("with_documents.json's answer has no turn");
  }
  return turned;
}

/** The folded line, whatever it says: the one `details` on the page, since no answer
 * here thought before it answered. */
function folded(): HTMLDetailsElement | null {
  return document.querySelector("details");
}

/** What each item of the list says. */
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

describe("the passages an answer's model was shown", () => {
  it("are one folded line under the answer, closed, which opens to each of them by its number, its document and where it is from", async () => {
    fakeApi().on(CONVERSATION, () => json(200, withDocuments()));
    const user = open(`/c/${RECORDED.conversation}`);

    const line = await screen.findByText(THREE);
    const details = line.closest("details");
    const shown = screen.getByRole("article", { name: "Actio" });
    expect(details).not.toBeNull();
    // Its open state is the browser's alone: nothing of the page's opens it.
    expect(details).not.toHaveAttribute("open");
    // After the answer, never in it: the article is the model's words and nothing else.
    expect(shown).not.toContainElement(details);
    expect(shown.textContent).toContain(QUESTION);
    expect(shown.textContent).not.toContain("shown to the model");
    expect(shown.textContent).not.toContain(SHOWN[0]);
    // The answer, the passages, what the answer took: in that order.
    expect(shown.nextElementSibling).toBe(details);
    expect(details?.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );
    // The log says what is added to it, and this is no news.
    expect(details).toHaveAttribute("aria-live", "off");

    await user.click(line);

    expect(details).toHaveAttribute("open");
    const list = screen.getByRole("list", { name: LIST });
    expect(details).toContainElement(list);
    expect(said(list)).toEqual(SHOWN);
    // One line, for the one answer: a question says nothing of the sort.
    expect(screen.getAllByText(THREE)).toHaveLength(1);
  });

  it("are said of a stored answer at once, with no frame to wait for", async () => {
    // No frame comes in this test: a stored answer never arrived on this page.
    holdFrames();
    fakeApi().on(CONVERSATION, () => json(200, withDocuments()));

    open(`/c/${RECORDED.conversation}`);

    const line = await screen.findByText(THREE);
    expect(
      screen.getByRole("article", { name: "Actio" }).nextElementSibling,
    ).toBe(line.closest("details"));
    // And what the answer took with them.
    expect(line.closest("details")?.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );
  });

  it("says one passage as one", async () => {
    const [asked] = recordedExchange();
    const one = recordedTurn().passages.slice(0, 1);
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          asked,
          answer(
            RECORDED.answer,
            "Oil it every month [1].",
            RECORDED.question,
            turn({ passages: one }),
          ),
        ]),
      ),
    );
    const user = open(`/c/${RECORDED.conversation}`);

    await user.click(await screen.findByText("1 passage shown to the model"));

    expect(said(screen.getByRole("list", { name: LIST }))).toEqual([SHOWN[0]]);
  });

  it("are not said of an answer whose model was shown none: what it took is the answer's next sibling", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Why is the sky blue?"),
          answer(
            RECORDED.answer,
            "Echo: Why is the sky blue?",
            RECORDED.question,
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const took = await screen.findByRole("list", { name: TOOK });
    expect(
      screen.getByRole("article", { name: "Actio" }).nextElementSibling,
    ).toBe(took);
    expect(folded()).toBeNull();
    expect(screen.queryByText(/shown to the model/)).not.toBeInTheDocument();
  });

  it("are said of an answer whose record has no figure to say, with nothing after them", async () => {
    // Given up on, a minute after its server was last heard from: what it had written
    // is its answer, and it cost nothing. Its model had been shown the passages.
    const [asked] = recordedExchange();
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          asked,
          answer(
            RECORDED.answer,
            "Oil the chain every",
            RECORDED.question,
            turn({
              status: "interrupted",
              finish_reason: null,
              input_tokens: null,
              cached_input_tokens: null,
              output_tokens: null,
              credits: null,
              first_word_at: null,
              passages: recordedTurn().passages,
            }),
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const details = (await screen.findByText(THREE)).closest("details");
    expect(
      screen.getByRole("article", { name: "Actio" }).nextElementSibling,
    ).toBe(details);
    expect(screen.queryByRole("list", { name: TOOK })).not.toBeInTheDocument();
  });

  it("are not said of an answer that is over with nothing in it to read", async () => {
    const [asked] = recordedExchange();
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          asked,
          answer(RECORDED.answer, "\n", RECORDED.question, recordedTurn()),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText("The model gave no answer.")).toBeVisible();
    await afterAMoment();
    expect(folded()).toBeNull();
    expect(screen.queryByText(THREE)).not.toBeInTheDocument();
  });

  it("name a document deleted since as the record names it, which the question's files no longer do", async () => {
    // The manual was deleted after the turn: its attachment went with it, and the
    // question says the notes alone. The turn's record names it still.
    const stored = withDocuments();
    const [asked, answered] = recordedExchange();
    fakeApi().on(CONVERSATION, () =>
      json(200, {
        ...stored,
        messages: [
          {
            ...asked,
            metadata: {
              ...asked.metadata,
              documents: asked.metadata.documents?.filter(
                ({ id }) => id !== RECORDED.manual,
              ),
            },
          },
          answered,
        ],
      } satisfies Conversation),
    );
    const user = open(`/c/${RECORDED.conversation}`);

    const files = await screen.findByRole("list", { name: FILES });
    expect(said(files)).toEqual(["notes.md"]);

    await user.click(screen.getByText(THREE));

    expect(said(screen.getByRole("list", { name: LIST }))).toEqual(SHOWN);
  });
});

describe("the passages of an answer that arrives", () => {
  it("are not said while it arrives, nor once its last chunk is in before the stream has ended", async () => {
    const answering = sentByHand("passages.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();

    await ask(user, QUESTION);
    answering.send(UP_TO_THE_WORDS);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(QUESTION);
    });
    expect(folded()).toBeNull();
    // The turn as it was recorded, with every passage: the answer is still arriving.
    answering.send(UP_TO_THE_FINISH - UP_TO_THE_WORDS);
    await afterAMoment();
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
    expect(folded()).toBeNull();

    answering.end();

    const line = await screen.findByText(THREE);
    expect(shown.nextElementSibling).toBe(line.closest("details"));
  });

  // In the frame in which an answer ends, all of its words are drawn once more. The
  // passages come with the next one, as what the answer took does, and in the same
  // frame as that.
  it("come a frame after the last words, in the same frame as what the answer took", async () => {
    const answering = sentByHand("passages.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, QUESTION);
    answering.send(UP_TO_THE_FINISH);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(QUESTION);
    });
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();

    answering.end();

    expect(
      await screen.findByRole("button", { name: "Send" }),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(folded()).toBeNull();
    expect(screen.queryByRole("list", { name: TOOK })).not.toBeInTheDocument();

    act(() => {
      nextFrame();
    });

    // Both at once, in the order the page draws them: no frame came between.
    const details = (await screen.findByText(THREE)).closest("details");
    expect(shown.nextElementSibling).toBe(details);
    expect(details?.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );
  });
});
