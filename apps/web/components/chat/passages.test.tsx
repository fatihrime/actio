// Under an answer whose model was shown passages of documents, one folded line says how
// many, and opens to the list of them: each by its number, as the answer names it, its
// document's name and where in the document it is from, as the turn's record says them
// (ADR 0062). Each item is a folded line of its own, which opens to its passage's text,
// read from the API when it is opened (ADR 0063). A passage's number in the answer is a
// button that opens its item, and the items the answer names say so (ADR 0064). The
// words are lib/chat/passages.ts's, and tested there; here, when the line is on the
// page, where, how a person and a screen reader find it, what an item opened asks and
// says, and what a press on a number does. When what the answer took comes, which the
// line comes with, is figures.test.tsx's.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, onTestFinished } from "vitest";

import type {
  Conversation,
  DocumentPassage,
  StoredMessage,
  Turn,
} from "@/lib/api/client";
import {
  PASSAGE_GONE,
  PASSAGE_NOT_READ,
  READING_PASSAGE,
} from "@/lib/chat/passages";
import {
  answer,
  conversation,
  fakeApi,
  freeModel,
  json,
  later,
  model,
  problem,
  question,
  sentByHand,
  turn,
  unanswered,
} from "@/tests/fake-api";
import type { Answer, FakeApi } from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";
const MODELS = "GET /api/models";
const PASSAGE = "GET /api/documents/*/passages/*";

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
/** What an item says after its words where the answer names it. */
const NAMED = "(named in the answer)";

// The recorded turn of `passages.sse`: its question brought two documents, and its
// model was shown three passages of them. Its events: `start`, `start-step`,
// `text-start`, the pieces of its words, then `text-end`, `finish-step` and `finish`,
// and the line that ends the stream.
const UP_TO_THE_WORDS = 80;
const UP_TO_THE_FINISH = 83;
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

/** The folded line, whatever it says: the first `details` on the page, since no answer
 * here thought before it answered, and the items' own stand inside it. */
function folded(): HTMLDetailsElement | null {
  return document.querySelector("details");
}

/** What a folded line holds, its elements by their names: its `summary` alone until it
 * is first opened, and its list after it from then on. */
function heldBy(line: HTMLDetailsElement): string[] {
  return Array.from(line.children, (child) => child.tagName);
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

/** The text of the manual's first passage, the recorded turn's [1], as the fake API
 * answers its read: words of its own, a line break and a blank line among them, which
 * the answer's echo doesn't hold. */
const CHAIN_CARE =
  "Clean the chain before you oil it.\nWipe off what is left.\n\nOnce a month is enough.";

/** What the API answers a read of the passage the call names, with `text`: where the
 * recorded turn says that passage is from. */
function readAs(text: string): Answer {
  return ({ path }) => {
    // /api/documents/{document_id}/passages/{position}
    const parts = path.split("/");
    const documentId = parts[3] ?? "";
    const position = Number(parts[5]);
    const shown = recordedTurn().passages.find(
      (passage) =>
        passage.document_id === documentId && passage.position === position,
    );
    const read: DocumentPassage = {
      document_id: documentId,
      position,
      page: shown?.page ?? null,
      heading: shown?.heading ?? null,
      text,
    };
    return json(200, read);
  };
}

/** The address a passage's text is read at. */
function passageAt(documentId: string, position: number): string {
  return `/api/documents/${documentId}/passages/${String(position)}`;
}

/** The passages the page has asked the API for, in the order it asked. */
function asked(api: FakeApi): string[] {
  return api.to(PASSAGE).map(({ path }) => path);
}

/** Open the line under the recorded answer, and hand back its items. */
async function openTheLine(user: UserEvent): Promise<HTMLElement[]> {
  await user.click(await screen.findByText(THREE));
  return items();
}

/** The items of the opened line's list. */
function items(): HTMLElement[] {
  return within(screen.getByRole("list", { name: LIST })).getAllByRole(
    "listitem",
  );
}

/** An item's own folded line: the `details` it holds, and nothing else. */
function lineOf(item: HTMLElement): HTMLDetailsElement {
  const [line, ...more] = Array.from(item.children);
  if (!(line instanceof HTMLDetailsElement) || more.length > 0) {
    throw new Error("an item is no folded line of its own");
  }
  return line;
}

/** What an item's own line says, which opens and closes it. */
function summaryOf(item: HTMLElement): HTMLElement {
  const summary = lineOf(item).firstElementChild;
  if (!(summary instanceof HTMLElement) || summary.tagName !== "SUMMARY") {
    throw new Error("an item's line has no summary first");
  }
  return summary;
}

/** What stands under an item's line, in its text's place: nothing for an item never
 * opened. */
function underLine(item: HTMLElement): Element | null {
  return summaryOf(item).nextElementSibling;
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

  // Drawn under every folded line, the lists were most of the elements a long
  // conversation's documents added to the page (ADR 0062, revision "the list under a line
  // is drawn once the line is opened").
  it("hold nothing under their line but its sentence until it is first opened: no list, and no item", async () => {
    fakeApi().on(CONVERSATION, () => json(200, withDocuments()));
    const user = open(`/c/${RECORDED.conversation}`);

    const line = await screen.findByText(THREE);
    const details = line.closest("details");
    if (details === null) {
      throw new Error("the line is no folded line");
    }
    expect(heldBy(details)).toEqual(["SUMMARY"]);
    expect(details.textContent).toBe(THREE);
    // Hidden or not, there is none on the page, and nothing draws one a moment later.
    await afterAMoment();
    expect(heldBy(details)).toEqual(["SUMMARY"]);
    expect(
      screen.queryByRole("list", { name: LIST, hidden: true }),
    ).not.toBeInTheDocument();

    await user.click(line);

    expect(heldBy(details)).toEqual(["SUMMARY", "UL"]);
    expect(said(screen.getByRole("list", { name: LIST }))).toEqual(SHOWN);
  });

  // Drawn at the line's toggle alone, which a browser fires in a task after it has
  // opened the line, the list came two frames after the line opened in Chromium (ADR
  // 0062, the revision's "Measured"). The simulated page fires its toggle in a task of
  // its own too, which hasn't run when the click is over.
  it("have their list in the very click on the line that opens it, before the line's toggle", async () => {
    fakeApi().on(CONVERSATION, () => json(200, withDocuments()));
    open(`/c/${RECORDED.conversation}`);
    const line = await screen.findByText(THREE);
    const details = line.closest("details");
    if (details === null) {
      throw new Error("the line is no folded line");
    }
    const toggles: string[] = [];
    details.addEventListener("toggle", () => toggles.push("toggle"));

    fireEvent.click(line);

    expect(toggles).toEqual([]);
    expect(details).toHaveAttribute("open");
    expect(heldBy(details)).toEqual(["SUMMARY", "UL"]);
    expect(said(screen.getByRole("list", { name: LIST }))).toEqual(SHOWN);
    // And the toggle that follows changes nothing.
    await waitFor(() => {
      expect(toggles).toEqual(["toggle"]);
    });
    expect(heldBy(details)).toEqual(["SUMMARY", "UL"]);
  });

  it("have their list at the line's own toggle where the line was opened another way than by a press on it", async () => {
    fakeApi().on(CONVERSATION, () => json(200, withDocuments()));
    open(`/c/${RECORDED.conversation}`);
    const line = await screen.findByText(THREE);
    const details = line.closest("details");
    if (details === null) {
      throw new Error("the line is no folded line");
    }

    // As a script would open it, or a browser by itself: no click on its sentence.
    act(() => {
      details.open = true;
    });

    await waitFor(() => {
      expect(heldBy(details)).toEqual(["SUMMARY", "UL"]);
    });
    expect(said(screen.getByRole("list", { name: LIST }))).toEqual(SHOWN);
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

    // The answer names it, and the line says so (ADR 0064).
    await user.click(
      await screen.findByText(
        "1 passage shown to the model, 1 named in the answer",
      ),
    );

    expect(said(screen.getByRole("list", { name: LIST }))).toEqual([
      `${SHOWN[0] ?? ""} ${NAMED}`,
    ]);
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

  it("hold nothing under their line but its sentence until it is first opened, as a stored answer's do", async () => {
    const answering = sentByHand("passages.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, QUESTION);

    answering.end();

    const line = await screen.findByText(THREE);
    const details = line.closest("details");
    if (details === null) {
      throw new Error("the line is no folded line");
    }
    expect(heldBy(details)).toEqual(["SUMMARY"]);
    await afterAMoment();
    expect(heldBy(details)).toEqual(["SUMMARY"]);
    expect(details.textContent).toBe(THREE);
    expect(
      screen.queryByRole("list", { name: LIST, hidden: true }),
    ).not.toBeInTheDocument();

    await user.click(line);

    expect(said(screen.getByRole("list", { name: LIST }))).toEqual(SHOWN);
  });

  it("open to their texts once its line is there, as a stored answer's do", async () => {
    const answering = sentByHand("passages.sse");
    const api = fakeApi()
      .on(TURNS, answering.answer)
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open();
    await ask(user, QUESTION);
    answering.end();

    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await user.click(summaryOf(first));

    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });
});

describe("a passage under an answer", () => {
  it("is an item that is a folded line of its own, closed, which says what the item says, and nothing is read before it is opened", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);

    const opened = await openTheLine(user);

    expect(opened).toHaveLength(3);
    for (const [at, item] of opened.entries()) {
      // Its open state is the browser's alone, as the line around it is.
      expect(lineOf(item)).not.toHaveAttribute("open");
      expect(summaryOf(item).textContent).toBe(SHOWN[at]);
      // Never opened, it draws nothing beyond its line: its whole text is its line.
      expect(underLine(item)).toBeNull();
      expect(item.textContent).toBe(SHOWN[at]);
    }
    await afterAMoment();
    expect(asked(api)).toEqual([]);
  });

  it("opened, asks for its own passage once, says that it is being read until the answer comes, and then shows its text", async () => {
    // In React's StrictMode, which draws everything twice and runs an effect twice when
    // its component comes onto the page: one opening is one request all the same, and
    // none is made by a draw. That the toggle's handler asks, and no effect, a review
    // reads for: an item comes onto the page closed, so the mode can't tell the two apart.
    const reading = later(readAs(CHAIN_CARE));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, reading.answer);
    const user = open(`/c/${RECORDED.conversation}`, { strict: true });
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    expect(lineOf(first)).not.toHaveAttribute("open");

    await user.click(summaryOf(first));

    expect(lineOf(first)).toHaveAttribute("open");
    expect(await within(first).findByText(READING_PASSAGE)).toBeVisible();
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);

    reading.release();

    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    expect(within(first).queryByText(READING_PASSAGE)).not.toBeInTheDocument();
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });

  it("shows its text as written, never as markdown or HTML", async () => {
    const written =
      "Torque **five** newton metres, <b>no more</b>.\nSee [the guide](https://example.com).";
    fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, readAs(written));
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }

    await user.click(summaryOf(first));

    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(written);
    });
    expect(first.querySelector("strong, b, a, em")).toBeNull();
  });

  it("keeps its text, folded and opened again, and drawn again by the models' arrival, and never asks twice", async () => {
    // The models come after the text, two of them: what the answer took then names its
    // model, which draws the line and its items again.
    const models = later(() =>
      json(200, { default: "standard", models: [model(), freeModel()] }),
    );
    const api = fakeApi()
      .on(MODELS, models.answer)
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });

    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(lineOf(first)).not.toHaveAttribute("open");
    });
    await user.click(summaryOf(first));
    await afterAMoment();

    expect(lineOf(first)).toHaveAttribute("open");
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);

    models.release();

    expect(
      await screen.findByText("answered by Qwen 3.5 4B"),
    ).toBeInTheDocument();
    expect(items()[0]).toBe(first);
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    await afterAMoment();
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });

  // The list stays drawn once it was, the line folded or open: an item's text is its own
  // state, which would go with it at each fold.
  it("keeps its text while the line around the list is folded, and has it when the line is opened again, with nothing more asked", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    const line = screen.getByText(THREE);
    const details = line.closest("details");

    // Folded: the item is under it still, open, with its text.
    await user.click(line);
    await waitFor(() => {
      expect(details).not.toHaveAttribute("open");
    });
    await afterAMoment();
    expect(details).toContainElement(first);
    expect(lineOf(first)).toHaveAttribute("open");
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);

    await user.click(line);
    await afterAMoment();

    expect(details).toHaveAttribute("open");
    expect(items()[0]).toBe(first);
    expect(lineOf(first)).toHaveAttribute("open");
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });

  it("folded and opened again while its text is still being read asks once, and shows the text when it comes", async () => {
    const reading = later(readAs(CHAIN_CARE));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, reading.answer);
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await user.click(summaryOf(first));
    expect(await within(first).findByText(READING_PASSAGE)).toBeVisible();

    // Folded, with its read under way, and nothing asked by the fold.
    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(lineOf(first)).not.toHaveAttribute("open");
    });
    await afterAMoment();
    expect(asked(api)).toHaveLength(1);
    // Opened again: the read under way is the one it waits for.
    await user.click(summaryOf(first));
    await afterAMoment();

    expect(lineOf(first)).toHaveAttribute("open");
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);

    reading.release();

    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });

  it("keeps its text, open, when the conversation is read again, as after a question the server refused", async () => {
    // Read again, it says one version more of the answer, as when another window asked for
    // one: said the same of, the answer would be the page's own still, and nothing of it
    // drawn again.
    const grown = withDocuments();
    const answered = grown.messages.at(-1);
    answered?.metadata.versions.push("01900000-0000-7000-8000-000000000003");
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, withDocuments()),
        () => json(200, grown),
      )
      .on(PASSAGE, readAs(CHAIN_CARE))
      .on(TURNS, () =>
        problem(
          500,
          "Something went wrong on the server. Its log says what happened.",
        ),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });

    // A question that isn't taken: the page reads the conversation again, and its answer
    // is the read's anew.
    await ask(user, "And how tight is the saddle clamp?");
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    expect(await screen.findByText("1 of 2")).toBeVisible();
    await afterAMoment();

    expect(items()[0]).toBe(first);
    expect(lineOf(first)).toHaveAttribute("open");
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });

  it("of one document is asked for by its own position, and neither opening another item nor the line around them asks anything more", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const [first, , third] = await openTheLine(user);
    if (first === undefined || third === undefined) {
      throw new Error("the line has no three items");
    }
    const line = screen.getByText(THREE);

    // The line around them closed and opened again, with no item read.
    await user.click(line);
    await user.click(line);
    await afterAMoment();
    expect(asked(api)).toEqual([]);

    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);

    // And with one read.
    await user.click(line);
    await user.click(line);
    await afterAMoment();
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);

    await user.click(summaryOf(third));

    await waitFor(() => {
      expect(underLine(third)?.textContent).toBe(CHAIN_CARE);
    });
    expect(asked(api)).toEqual([
      passageAt(RECORDED.manual, 0),
      passageAt(RECORDED.manual, 1),
    ]);
    // The second item, never opened, read nothing and says nothing more.
    expect(underLine(items()[1] ?? first)).toBeNull();
  });

  it("whose file was deleted says so, and opened again asks again", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, () =>
        problem(
          404,
          "You have no document with this id, or it has no passage at this position.",
        ),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }

    await user.click(summaryOf(first));

    expect(await within(first).findByText(PASSAGE_GONE)).toBeVisible();
    expect(asked(api)).toHaveLength(1);
    // No button: folding the item and opening it again is how it is asked again.
    expect(within(first).queryByRole("button")).not.toBeInTheDocument();

    // Folded, it asks nothing.
    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(lineOf(first)).not.toHaveAttribute("open");
    });
    await afterAMoment();
    expect(asked(api)).toHaveLength(1);

    // Opened again, it asks again.
    await user.click(summaryOf(first));

    await waitFor(() => {
      expect(asked(api)).toHaveLength(2);
    });
    expect(await within(first).findByText(PASSAGE_GONE)).toBeVisible();
  });

  it("that couldn't be read, with no answer at all or a fault of the server's, says so, and opened again asks again until it has its text", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(
        PASSAGE,
        () => {
          throw new TypeError("Failed to fetch");
        },
        () =>
          problem(
            500,
            "Something went wrong on the server. Its log says what happened.",
          ),
        readAs(CHAIN_CARE),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }

    await user.click(summaryOf(first));
    expect(await within(first).findByText(PASSAGE_NOT_READ)).toBeVisible();
    expect(within(first).queryByRole("button")).not.toBeInTheDocument();

    for (const times of [2, 3]) {
      await user.click(summaryOf(first));
      await user.click(summaryOf(first));
      await waitFor(() => {
        expect(asked(api)).toHaveLength(times);
      });
    }

    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    expect(within(first).queryByText(PASSAGE_NOT_READ)).not.toBeInTheDocument();
    expect(asked(api)).toEqual(
      Array.from({ length: 3 }, () => passageAt(RECORDED.manual, 0)),
    );
  });

  it("tells a screen reader that it can't be read, at each read that came to nothing, and nothing else that comes under its line", async () => {
    const reads = [
      later(() => problem(500, "Something went wrong on the server.")),
      later(() => problem(500, "Something went wrong on the server.")),
      later(readAs(CHAIN_CARE)),
    ] as const;
    fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, reads[0].answer, reads[1].answer, reads[2].answer);
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }

    await user.click(summaryOf(first));
    await within(first).findByText(READING_PASSAGE);
    // On the page before anything is said in it, and the wait is none of it.
    const said = within(first).getByRole("status");
    expect(said).toBeEmptyDOMElement();

    reads[0].release();
    await waitFor(() => {
      expect(said).toHaveTextContent(PASSAGE_NOT_READ);
    });

    // Opened again, it says nothing until the next read came to nothing too.
    await user.click(summaryOf(first));
    await user.click(summaryOf(first));
    await within(first).findByText(READING_PASSAGE);
    expect(within(first).getByRole("status")).toBe(said);
    expect(said).toBeEmptyDOMElement();
    reads[1].release();
    await waitFor(() => {
      expect(said).toHaveTextContent(PASSAGE_NOT_READ);
    });

    await user.click(summaryOf(first));
    await user.click(summaryOf(first));
    reads[2].release();
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    expect(first.querySelector("[aria-live], [role='status']")).toBeNull();
  });

  it("being read when its conversation leaves the page is given up, and nothing is said after", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, unanswered());
    const user = open(`/c/${RECORDED.conversation}`);
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(asked(api)).toHaveLength(1);
    });
    const [reading] = api.to(PASSAGE);
    expect(reading?.signal?.aborted).toBe(false);

    await user.click(screen.getByRole("button", { name: "New chat" }));

    await waitFor(() => {
      expect(reading?.signal?.aborted).toBe(true);
    });
    await afterAMoment();
    expect(screen.queryByText(PASSAGE_NOT_READ)).not.toBeInTheDocument();
    expect(screen.queryByText(READING_PASSAGE)).not.toBeInTheDocument();
    expect(asked(api)).toHaveLength(1);
  });

  it("opened and read is no part of the answer's article, and what the answer took is still the line's next sibling", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const shown = await screen.findByRole("article", { name: "Actio" });
    const words = shown.textContent;
    const [first] = await openTheLine(user);
    if (first === undefined) {
      throw new Error("the line has no item");
    }

    await user.click(summaryOf(first));
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });

    const details = screen.getByText(THREE).closest("details");
    expect(shown.textContent).toBe(words);
    expect(shown.textContent).not.toContain(
      "Clean the chain before you oil it.",
    );
    expect(shown).not.toContainElement(first);
    expect(shown.nextElementSibling).toBe(details);
    expect(details?.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );
    // The line around the items says nothing to a screen reader of what is added in
    // it, and nor does an item of its text, which is no status: what says that it can't be
    // read is one (above).
    expect(details).toHaveAttribute("aria-live", "off");
    expect(first.querySelector("[aria-live], [role='status']")).toBeNull();
  });
});

// A passage's number in an answer is a button that leads to the passage under it, and
// the items the answer names say so (ADR 0064). Here, when the buttons are there, what a
// press does, and the marks; which numbers become buttons, and where in the markdown, is
// markdown.test.tsx's.

/** A second exchange's ids, for a conversation of two answers shown passages. */
const SECOND_QUESTION = "01900000-0000-7000-8000-0000000000a3";
const SECOND_ANSWER = "01900000-0000-7000-8000-000000000004";

/** The recorded answer's last piece, the end of the question it echoes, and that piece
 * as a model writes it that names the first passage: no recorded answer names one. */
const NAMING: [string, string] = ["chain?", "chain [1]?"];
/** How the answer that names the first passage ends. */
const NAMED_QUESTION = "How often do I oil the chain [1]?";

/** That answer's words whole, as its model wrote them: the recorded stream's pieces
 * joined, the one of `NAMING` as it names the passage. */
function namingWords(): string {
  return recorded("passages.sse")
    .split("\n\n")
    .flatMap((event) => {
      if (!event.startsWith("data: {")) {
        return [];
      }
      const chunk = JSON.parse(event.slice("data: ".length)) as {
        type: string;
        delta?: string;
      };
      if (chunk.type !== "text-delta" || chunk.delta === undefined) {
        return [];
      }
      return [chunk.delta === NAMING[0] ? NAMING[1] : chunk.delta];
    })
    .join("");
}

/** The recorded conversation, its answer's words `text`, its turn the recorded one,
 * whose model was shown three passages, or `by`. */
function answeredWith(text: string, by: Turn = recordedTurn()): Conversation {
  const [asked] = recordedExchange();
  return conversation(RECORDED.conversation, [
    asked,
    answer(RECORDED.answer, text, RECORDED.question, by),
  ]);
}

/** The buttons the page made of passages' numbers in an answer, found by their role and
 * their number: each by its name for a screen reader, and its words. */
function numbersIn(shown: HTMLElement): [string | null, string][] {
  return [...shown.querySelectorAll(NUMBER)].map((number) => [
    number.getAttribute("aria-label"),
    number.textContent,
  ]);
}

/** A passage's number in an answer, as the page makes it: a span with a button's role. */
const NUMBER = '[role="button"][data-passage]';

/** Whether the page prevented each key's default as it was pressed, in order, until the
 * test ends: heard on the window, after the page's own handlers. */
function keysPrevented(): boolean[] {
  const prevented: boolean[] = [];
  const heard = (event: KeyboardEvent) => {
    prevented.push(event.defaultPrevented);
  };
  window.addEventListener("keydown", heard);
  onTestFinished(() => {
    window.removeEventListener("keydown", heard);
  });
  return prevented;
}

/** The button of a passage's number in an answer. */
function numberIn(shown: HTMLElement, passage: number): HTMLElement {
  return within(shown).getByRole("button", {
    name: `Passage ${String(passage)}`,
  });
}

/** The folded line under an answer: the article's next sibling. */
function lineUnder(shown: HTMLElement): HTMLDetailsElement {
  const line = shown.nextElementSibling;
  if (!(line instanceof HTMLDetailsElement)) {
    throw new Error("no folded line under the answer");
  }
  return line;
}

/** The items of the list in a line under an answer, open or not. */
function itemsOf(line: HTMLElement): HTMLElement[] {
  return within(line).getAllByRole("listitem");
}

/** What the page asks the browser to bring into view, each element with what it said,
 * kept until the test ends: the simulated page has no `scrollIntoView` of its own. */
function broughtIntoView(): { element: Element; options: unknown }[] {
  const asked: { element: Element; options: unknown }[] = [];
  const own = Object.getOwnPropertyDescriptor(
    Element.prototype,
    "scrollIntoView",
  );
  Object.defineProperty(Element.prototype, "scrollIntoView", {
    configurable: true,
    writable: true,
    value(this: Element, options?: unknown) {
      asked.push({ element: this, options });
    },
  });
  onTestFinished(() => {
    if (own === undefined) {
      Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    } else {
      Object.defineProperty(Element.prototype, "scrollIntoView", own);
    }
  });
  return asked;
}

/** What the page's scripts leave uncaught until the test ends, as a press's handler
 * that throws. */
function uncaught(): unknown[] {
  const thrown: unknown[] = [];
  const heard = (event: ErrorEvent) => {
    thrown.push(event.error);
  };
  window.addEventListener("error", heard);
  onTestFinished(() => {
    window.removeEventListener("error", heard);
  });
  return thrown;
}

/** What `look` finds on the page after each of its changes, until the test ends: each
 * state once, however many changes in a row leave it as it was. Heard by an observer of
 * the whole page, whose callback comes once the script that changed it is done, before
 * anything else runs: so two draws of React's in tasks of their own are two changes
 * here, as the draw in which an answer ends and the one that brings its numbers, which
 * React draws apart outside a test's `act`, where Testing Library waits; and a draw and
 * what its layout effects draw again before the paint are one. */
function atEachChange<T>(look: () => T): T[] {
  const seen: T[] = [];
  const observer = new MutationObserver(() => {
    const now = look();
    if (JSON.stringify(now) !== JSON.stringify(seen.at(-1))) {
      seen.push(now);
    }
  });
  observer.observe(document.body, {
    subtree: true,
    childList: true,
    attributes: true,
    characterData: true,
  });
  onTestFinished(() => {
    observer.disconnect();
  });
  return seen;
}

/** The answer on the page, found anew at each look, since a conversation read again may
 * draw it anew. */
function theAnswer(): HTMLElement | null {
  return document.querySelector<HTMLElement>('article[aria-label="Actio"]');
}

describe("a passage's number in an answer", () => {
  it("is a button for each passage its turn's record has, in a stored answer, and the article's text is the model's words", async () => {
    const text = "Oil the chain every month [1]【3】, not [9].";
    fakeApi().on(CONVERSATION, () => json(200, answeredWith(text)));

    open(`/c/${RECORDED.conversation}`);

    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(numbersIn(shown)).toEqual([
        ["Passage 1", "[1]"],
        ["Passage 3", "【3】"],
      ]);
    });
    expect(shown.textContent).toBe(text);
  });

  // A first draw is never deferred: a stored answer has its numbers in the draw that
  // shows it, and its line reads them there.
  it("is a button in a stored answer, and its line marked, in the first change that shows the answer", async () => {
    const text = "See [2].";
    fakeApi().on(CONVERSATION, () => json(200, answeredWith(text)));
    const seen = atEachChange(() => {
      const shown = theAnswer();
      return shown === null
        ? null
        : {
            words: shown.textContent,
            numbers: numbersIn(shown),
            line:
              shown.nextElementSibling?.querySelector("summary")?.textContent ??
              null,
          };
    });

    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText(
        "3 passages shown to the model, 1 named in the answer",
      ),
    ).toBeInTheDocument();
    // No change with the answer and without them.
    expect(seen.filter((state) => state !== null)).toEqual([
      {
        words: text,
        numbers: [["Passage 2", "[2]"]],
        line: "3 passages shown to the model, 1 named in the answer",
      },
    ]);
  });

  it("is text in an answer whose model was shown none, as before", async () => {
    const text = "Oil the chain every month [1].";
    fakeApi().on(CONVERSATION, () => json(200, answeredWith(text, turn())));

    open(`/c/${RECORDED.conversation}`);

    const shown = await screen.findByRole("article", { name: "Actio" });
    await screen.findByRole("list", { name: TOOK });
    expect(shown.textContent).toBe(text);
    expect(numbersIn(shown)).toEqual([]);
    expect(within(shown).queryByRole("button")).not.toBeInTheDocument();
  });

  it("is text while the answer arrives, and once its last chunk is in before its stream has ended, and a button once it has ended, the text the same", async () => {
    const answering = sentByHand("passages.sse", NAMING);
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, QUESTION);

    answering.send(UP_TO_THE_WORDS);

    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(NAMED_QUESTION);
    });
    expect(numbersIn(shown)).toEqual([]);
    // The turn as it was recorded, its record ended: the answer is still arriving.
    answering.send(UP_TO_THE_FINISH - UP_TO_THE_WORDS);
    await afterAMoment();
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
    expect(numbersIn(shown)).toEqual([]);
    const arrived = shown.textContent;

    answering.end();

    await waitFor(() => {
      expect(numbersIn(shown)).toEqual([["Passage 1", "[1]"]]);
    });
    expect(shown.textContent).toBe(arrived);
    expect(shown.textContent.endsWith(NAMED_QUESTION)).toBe(true);
  });

  // To make its numbers buttons, the renderer works an answer's whole markdown out once
  // more: done in the draw in which a long answer ends, that took one long frame (ADR
  // 0064, revision "the numbers come in a draw of their own, after the answer's end").
  it("is text in the change in which the answer ends, its words whole, and a button in a later change", async () => {
    const answering = sentByHand("passages.sse", NAMING);
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, QUESTION);
    answering.send(UP_TO_THE_FINISH);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(NAMED_QUESTION);
    });
    const arrived = shown.textContent;
    const seen = atEachChange(() => ({
      over: screen.queryByRole("button", { name: "Stop" }) === null,
      words: shown.textContent,
      numbers: numbersIn(shown),
    }));

    answering.end();

    await waitFor(() => {
      expect(numbersIn(shown)).toEqual([["Passage 1", "[1]"]]);
    });
    const ended = seen.findIndex(({ over }) => over);
    expect(seen[ended]).toEqual({ over: true, words: arrived, numbers: [] });
    expect(seen.slice(ended + 1)).toContainEqual({
      over: true,
      words: arrived,
      numbers: [["Passage 1", "[1]"]],
    });
  });

  // A stopped answer's record ends after its words stopped arriving: the read that
  // follows a Stop says the turn stopped, with the words the page has. Nothing of the
  // answer but its numbers changes then, and the library that draws it doesn't draw
  // again for a list of plugins alone (components/chat/markdown.tsx).
  it("is a button in an answer stopped on this page, once the conversation's read says its turn ended, its words the same, and the line names it", async () => {
    const answering = sentByHand("passages.sse", NAMING);
    const api = fakeApi();
    api.on(TURNS, answering.answer).on(CONVERSATION, (call) => {
      const sent = api.to(TURNS)[0]?.body as { message: { id: string } };
      return json(
        200,
        conversation(call.path.split("/")[3] ?? "", [
          question(sent.message.id, QUESTION),
          answer(
            RECORDED.answer,
            namingWords(),
            sent.message.id,
            turn({
              status: "stopped",
              finish_reason: null,
              passages: recordedTurn().passages,
            }),
          ),
        ]),
      );
    });
    const user = open();
    await ask(user, QUESTION);
    answering.send(UP_TO_THE_WORDS);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(NAMED_QUESTION);
    });
    const arrived = shown.textContent;
    expect(numbersIn(shown)).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Stop" }));

    await screen.findByText("This answer was stopped before it was finished.");
    const stopped = screen.getByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(numbersIn(stopped)).toEqual([["Passage 1", "[1]"]]);
    });
    expect(stopped.textContent).toBe(arrived);
    expect(lineUnder(stopped).querySelector("summary")).toHaveTextContent(
      "3 passages shown to the model, 1 named in the answer",
    );
  });

  it("is text in what the model thought before it answered", async () => {
    const [asked] = recordedExchange();
    const thought = "Passage [1] says once a month.";
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          asked,
          {
            ...answer(
              RECORDED.answer,
              "",
              RECORDED.question,
              turn({ thinking: true, passages: recordedTurn().passages }),
            ),
            parts: [
              { type: "reasoning", text: thought },
              { type: "text", text: "Once a month [1]." },
            ],
          },
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(numbersIn(shown)).toEqual([["Passage 1", "[1]"]]);
    });
    const reasoning = shown.querySelector("details");
    expect(reasoning).toHaveTextContent(thought);
    expect(reasoning?.querySelector("[data-passage], [tabindex]")).toBeNull();
  });

  it.each([
    ["clicked", null],
    ["pressed with Enter", "{Enter}"],
    ["pressed with Space", "[Space]"],
  ])(
    "%s, opens the line under its answer and its passage's item, which reads its text once, puts the keyboard on the item's line, and brings the item to the middle of the window",
    async (_, key) => {
      const intoView = broughtIntoView();
      const prevented = keysPrevented();
      const api = fakeApi()
        .on(CONVERSATION, () =>
          json(200, answeredWith("Oil it every month [1]【3】.")),
        )
        .on(PASSAGE, readAs(CHAIN_CARE));
      const user = open(`/c/${RECORDED.conversation}`);
      const shown = await screen.findByRole("article", { name: "Actio" });
      const number = await waitFor(() => numberIn(shown, 1));
      const line = lineUnder(shown);
      // Never opened: its sentence alone, no item to open yet.
      expect(line).not.toHaveAttribute("open");
      expect(heldBy(line)).toEqual(["SUMMARY"]);

      if (key === null) {
        await user.click(number);
      } else {
        // The keyboard stops at it.
        expect(number).toHaveAttribute("tabindex", "0");
        number.focus();
        await user.keyboard(key);
        // The key did what a click does, and nothing else: Space would scroll the page.
        expect(prevented).toEqual([true]);
      }

      // The press drew the line's list in its own handler, before it looked for the item
      // to open: drawn once the handler was over, the item wasn't there to be opened.
      const [first, second, third] = itemsOf(line);
      if (first === undefined || second === undefined || third === undefined) {
        throw new Error("the line has no three items");
      }
      expect(line).toHaveAttribute("open");
      expect(lineOf(first)).toHaveAttribute("open");
      expect(summaryOf(first)).toHaveFocus();
      expect(intoView).toEqual([
        { element: lineOf(first), options: { block: "center" } },
      ]);
      await waitFor(() => {
        expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
      });
      expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
      // The others as they were: closed, and not read.
      for (const other of [second, third]) {
        expect(lineOf(other)).not.toHaveAttribute("open");
        expect(underLine(other)).toBeNull();
      }
      // The answer as it was: its words, its buttons.
      expect(shown.textContent).toBe("Oil it every month [1]【3】.");
      expect(numberIn(shown, 1)).toBe(number);
    },
  );

  // The press puts the keyboard on the item's line: a key acted on while it is down
  // would hand the rest of its press to that line, which a held Space folds again.
  it.each([["Enter"], ["Space"]])(
    "held down, %s leads nowhere until it is let go, however often it repeats, and does nothing of its own meanwhile",
    async (key) => {
      const intoView = broughtIntoView();
      const prevented = keysPrevented();
      const api = fakeApi()
        .on(CONVERSATION, () =>
          json(200, answeredWith("Oil it every month [1]【3】.")),
        )
        .on(PASSAGE, readAs(CHAIN_CARE));
      const user = open(`/c/${RECORDED.conversation}`);
      const shown = await screen.findByRole("article", { name: "Actio" });
      const number = await waitFor(() => numberIn(shown, 1));
      const line = lineUnder(shown);
      number.focus();

      // Down, and twice more, as a key that is held repeats.
      await user.keyboard(`[${key}>3]`);
      await afterAMoment();

      expect(prevented).toEqual([true, true, true]);
      expect(line).not.toHaveAttribute("open");
      expect(number).toHaveFocus();
      expect(intoView).toEqual([]);
      expect(asked(api)).toEqual([]);

      await user.keyboard(`[/${key}]`);

      const [first] = itemsOf(line);
      if (first === undefined) {
        throw new Error("the line has no item");
      }
      expect(line).toHaveAttribute("open");
      expect(lineOf(first)).toHaveAttribute("open");
      expect(summaryOf(first)).toHaveFocus();
      expect(intoView).toEqual([
        { element: lineOf(first), options: { block: "center" } },
      ]);
      await waitFor(() => {
        expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
      });
      expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
    },
  );

  it("does nothing for another key, and leaves a key on anything else in the answer alone, as on its link", async () => {
    const intoView = broughtIntoView();
    const prevented = keysPrevented();
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          answeredWith(
            "Oil it every month [1]. Read [the handbook](https://example.org/handbook).",
          ),
        ),
      )
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const shown = await screen.findByRole("article", { name: "Actio" });
    const number = await waitFor(() => numberIn(shown, 1));
    const line = lineUnder(shown);

    number.focus();
    await user.keyboard("a{ArrowDown}{Shift}");
    await afterAMoment();

    expect(line).not.toHaveAttribute("open");
    expect(number).toHaveFocus();
    expect(prevented).toEqual([false, false, false]);

    // The link's own button: Enter on it opens the dialog that shows its address, as
    // the library has it do, and nothing of the passages.
    within(shown).getByRole("button", { name: "the handbook" }).focus();
    await user.keyboard("{Enter}");

    expect(
      await screen.findByText("https://example.org/handbook"),
    ).toBeVisible();
    expect(prevented).toEqual([false, false, false, false]);
    expect(line).not.toHaveAttribute("open");
    expect(intoView).toEqual([]);
    await afterAMoment();
    expect(asked(api)).toEqual([]);
  });

  it("pressed again, or for an item the reader opened before, asks nothing more, and the item stays open with its text", async () => {
    broughtIntoView();
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(200, answeredWith("Oil it [1], and the saddle [3].")),
      )
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const shown = await screen.findByRole("article", { name: "Actio" });
    // The third opened by the reader, and read.
    await user.click(
      await screen.findByText(
        "3 passages shown to the model, 2 named in the answer",
      ),
    );
    const [, , third] = items();
    if (third === undefined) {
      throw new Error("the line has no three items");
    }
    await user.click(summaryOf(third));
    await waitFor(() => {
      expect(underLine(third)?.textContent).toBe(CHAIN_CARE);
    });

    await user.click(numberIn(shown, 3));
    await afterAMoment();

    expect(lineOf(third)).toHaveAttribute("open");
    expect(underLine(third)?.textContent).toBe(CHAIN_CARE);
    expect(summaryOf(third)).toHaveFocus();
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 1)]);

    // The first, pressed twice.
    await user.click(numberIn(shown, 1));
    const [first] = items();
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });
    await user.click(numberIn(shown, 1));
    await afterAMoment();

    expect(lineOf(first)).toHaveAttribute("open");
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    expect(summaryOf(first)).toHaveFocus();
    expect(asked(api)).toEqual([
      passageAt(RECORDED.manual, 1),
      passageAt(RECORDED.manual, 0),
    ]);
  });

  it("pressed after the reader opened and closed the line opens it again", async () => {
    broughtIntoView();
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredWith("Oil it [1].")))
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await user.click(await waitFor(() => numberIn(shown, 1)));
    const line = lineUnder(shown);
    const [first] = itemsOf(line);
    if (first === undefined) {
      throw new Error("the line has no item");
    }
    await waitFor(() => {
      expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    });

    // Closed by the reader, by its own line.
    await user.click(
      screen.getByText("3 passages shown to the model, 1 named in the answer"),
    );
    await waitFor(() => {
      expect(line).not.toHaveAttribute("open");
    });

    await user.click(numberIn(shown, 1));

    expect(line).toHaveAttribute("open");
    expect(lineOf(first)).toHaveAttribute("open");
    expect(summaryOf(first)).toHaveFocus();
    await afterAMoment();
    expect(underLine(first)?.textContent).toBe(CHAIN_CARE);
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);
  });

  it("of each of two answers that name the same passage opens that answer's line and item alone", async () => {
    broughtIntoView();
    const [firstQuestion] = recordedExchange();
    const shownThree = recordedTurn();
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(RECORDED.conversation, [
            firstQuestion,
            answer(
              RECORDED.answer,
              "Oil it every month [1].",
              RECORDED.question,
              shownThree,
            ),
            question(SECOND_QUESTION, "And the saddle clamp?", RECORDED.answer),
            answer(
              SECOND_ANSWER,
              "Five newton metres [3], after oiling [1].",
              SECOND_QUESTION,
              shownThree,
            ),
          ]),
        ),
      )
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open(`/c/${RECORDED.conversation}`);
    await waitFor(() => {
      expect(screen.getAllByRole("article", { name: "Actio" })).toHaveLength(2);
    });
    const [firstAnswer, secondAnswer] = screen.getAllByRole("article", {
      name: "Actio",
    });
    if (firstAnswer === undefined || secondAnswer === undefined) {
      throw new Error("no two answers");
    }

    const firstLine = lineUnder(firstAnswer);
    const secondLine = lineUnder(secondAnswer);

    // The second answer's first: the first answer's line stays as it was.
    await user.click(await waitFor(() => numberIn(secondAnswer, 1)));

    const [firstOfSecond] = itemsOf(secondLine);
    if (firstOfSecond === undefined) {
      throw new Error("the second answer's line has no item");
    }
    expect(secondLine).toHaveAttribute("open");
    expect(lineOf(firstOfSecond)).toHaveAttribute("open");
    expect(summaryOf(firstOfSecond)).toHaveFocus();
    // Never opened, it holds its sentence alone: no item of it is drawn, let alone open.
    expect(firstLine).not.toHaveAttribute("open");
    expect(heldBy(firstLine)).toEqual(["SUMMARY"]);
    await waitFor(() => {
      expect(underLine(firstOfSecond)?.textContent).toBe(CHAIN_CARE);
    });
    expect(asked(api)).toEqual([passageAt(RECORDED.manual, 0)]);

    // Then the first answer's: its own item, which asks for itself.
    await user.click(numberIn(firstAnswer, 1));

    const [firstOfFirst] = itemsOf(firstLine);
    if (firstOfFirst === undefined) {
      throw new Error("the first answer's line has no item");
    }
    expect(firstLine).toHaveAttribute("open");
    expect(lineOf(firstOfFirst)).toHaveAttribute("open");
    expect(summaryOf(firstOfFirst)).toHaveFocus();
    await waitFor(() => {
      expect(underLine(firstOfFirst)?.textContent).toBe(CHAIN_CARE);
    });
    expect(asked(api)).toEqual([
      passageAt(RECORDED.manual, 0),
      passageAt(RECORDED.manual, 0),
    ]);
    // The second answer's as the press left it.
    expect(lineOf(firstOfSecond)).toHaveAttribute("open");
    expect(underLine(firstOfSecond)?.textContent).toBe(CHAIN_CARE);
  });

  it("pressed in the frame before the line is there opens nothing, asks nothing, and throws nothing", async () => {
    const intoView = broughtIntoView();
    const thrown = uncaught();
    const answering = sentByHand("passages.sse", NAMING);
    const api = fakeApi()
      .on(TURNS, answering.answer)
      .on(PASSAGE, readAs(CHAIN_CARE));
    const user = open();
    await ask(user, QUESTION);
    answering.send(UP_TO_THE_FINISH);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(NAMED_QUESTION);
    });
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();
    answering.end();
    const number = await waitFor(() => numberIn(shown, 1));
    expect(folded()).toBeNull();

    await user.click(number);
    await afterAMoment();

    expect(folded()).toBeNull();
    expect(intoView).toEqual([]);
    expect(thrown).toEqual([]);

    act(() => {
      nextFrame();
    });

    // The line comes as it would have: closed, and never opened, its sentence alone, with
    // no item drawn, let alone open.
    const line = await waitFor(() => lineUnder(shown));
    expect(line).not.toHaveAttribute("open");
    expect(heldBy(line)).toEqual(["SUMMARY"]);
    await afterAMoment();
    expect(asked(api)).toEqual([]);
    expect(thrown).toEqual([]);
  });
});

describe("the passages an answer names", () => {
  it("are marked, each in its item's line, and the line says how many", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(200, answeredWith("Oil it every month [1], and the saddle [3][1].")),
    );
    const user = open(`/c/${RECORDED.conversation}`);

    await user.click(
      await screen.findByText(
        "3 passages shown to the model, 2 named in the answer",
      ),
    );

    expect(said(screen.getByRole("list", { name: LIST }))).toEqual([
      `${SHOWN[0] ?? ""} ${NAMED}`,
      SHOWN[1],
      `${SHOWN[2] ?? ""} ${NAMED}`,
    ]);
  });

  it("are each answer's own: beside an answer that names two, one that names none says what it said", async () => {
    const [firstQuestion] = recordedExchange();
    const shownThree = recordedTurn();
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          firstQuestion,
          answer(
            RECORDED.answer,
            "Oil it every month [1], and the saddle [3].",
            RECORDED.question,
            shownThree,
          ),
          question(SECOND_QUESTION, "And the tyres?", RECORDED.answer),
          answer(
            SECOND_ANSWER,
            "The passages don't say.",
            SECOND_QUESTION,
            shownThree,
          ),
        ]),
      ),
    );
    const user = open(`/c/${RECORDED.conversation}`);
    await waitFor(() => {
      expect(screen.getAllByRole("article", { name: "Actio" })).toHaveLength(2);
    });
    const [namesTwo, namesNone] = screen.getAllByRole("article", {
      name: "Actio",
    });
    if (namesTwo === undefined || namesNone === undefined) {
      throw new Error("no two answers");
    }

    expect(lineUnder(namesTwo).querySelector("summary")?.textContent).toBe(
      "3 passages shown to the model, 2 named in the answer",
    );
    expect(lineUnder(namesNone).querySelector("summary")?.textContent).toBe(
      THREE,
    );
    // Its items, which it draws once it is opened.
    await user.click(within(lineUnder(namesNone)).getByText(THREE));
    expect(said(lineUnder(namesNone))).toEqual(SHOWN);
  });

  it("say one named as one", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(200, answeredWith("Pump them to four bar [2, 9].")),
    );
    const user = open(`/c/${RECORDED.conversation}`);

    await user.click(
      await screen.findByText(
        "3 passages shown to the model, 1 named in the answer",
      ),
    );

    expect(said(screen.getByRole("list", { name: LIST }))).toEqual([
      SHOWN[0],
      `${SHOWN[1] ?? ""} ${NAMED}`,
      SHOWN[2],
    ]);
  });

  it("are none where a number stands in code alone, or is one the record doesn't have: the line and its items say what they said", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(200, answeredWith("Run `[1]` first, then see [9] and [0].")),
    );
    const user = open(`/c/${RECORDED.conversation}`);
    const shown = await screen.findByRole("article", { name: "Actio" });

    await user.click(await screen.findByText(THREE));

    expect(numbersIn(shown)).toEqual([]);
    expect(said(screen.getByRole("list", { name: LIST }))).toEqual(SHOWN);
  });

  // The line is looked at the first moment it is on the page, as the page changes: the
  // marks are there then, and not a moment after.
  it("of a stored answer are marked in its first paint, with no frame to wait for", async () => {
    // No frame comes in this test: a stored answer never arrived on this page.
    holdFrames();
    fakeApi().on(CONVERSATION, () => json(200, answeredWith("See [2].")));

    open(`/c/${RECORDED.conversation}`);

    await waitFor(() => {
      expect(folded()).not.toBeNull();
    });
    expect(folded()?.querySelector("summary")?.textContent).toBe(
      "3 passages shown to the model, 1 named in the answer",
    );
    expect(
      screen.getByRole("article", { name: "Actio" }).nextElementSibling,
    ).toBe(folded());
  });

  it("of an answer that arrives are marked in the frame its line comes in, a frame after its last words, where its numbers were buttons by then", async () => {
    const answering = sentByHand("passages.sse", NAMING);
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, QUESTION);
    answering.send(UP_TO_THE_FINISH);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(NAMED_QUESTION);
    });
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();
    answering.end();
    await waitFor(() => {
      expect(numbersIn(shown)).toEqual([["Passage 1", "[1]"]]);
    });
    await afterAMoment();
    expect(folded()).toBeNull();

    act(() => {
      nextFrame();
    });

    // With the line, with no other frame to wait for.
    await waitFor(() => {
      expect(folded()).not.toBeNull();
    });
    expect(lineUnder(shown).querySelector("summary")?.textContent).toBe(
      "3 passages shown to the model, 1 named in the answer",
    );
    // And its items, which it draws once it is opened.
    await user.click(
      screen.getByText("3 passages shown to the model, 1 named in the answer"),
    );
    expect(said(screen.getByRole("list", { name: LIST }))).toEqual([
      `${SHOWN[0] ?? ""} ${NAMED}`,
      SHOWN[1],
      SHOWN[2],
    ]);
  });

  // An answer's numbers become buttons in a draw of their own after its end, which may
  // come after the frame its line comes in: the line then stands without its marks
  // until they are. Here a stopped answer's, whose numbers come once the conversation's
  // read says its turn ended, a read held back until that frame has passed.
  it("of an answer whose line stood before its buttons are marked in the change that brings the buttons, and in no other", async () => {
    const answering = sentByHand("passages.sse", NAMING);
    const api = fakeApi();
    const reading = later((call) => {
      const sent = api.to(TURNS)[0]?.body as { message: { id: string } };
      return json(
        200,
        conversation(call.path.split("/")[3] ?? "", [
          question(sent.message.id, QUESTION),
          answer(
            RECORDED.answer,
            namingWords(),
            sent.message.id,
            turn({
              status: "stopped",
              finish_reason: null,
              passages: recordedTurn().passages,
            }),
          ),
        ]),
      );
    });
    api.on(TURNS, answering.answer).on(CONVERSATION, reading.answer);
    const user = open();
    await ask(user, QUESTION);
    answering.send(UP_TO_THE_WORDS);
    const shown = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(shown.textContent).toContain(NAMED_QUESTION);
    });
    // The line comes with the read, and nothing opens it, so that its items are not
    // drawn: its sentence says the marks, which are the same words' as the items' would
    // be (`namedInTheAnswer`).
    const seen = atEachChange(() => {
      const answered = theAnswer();
      const line = answered?.nextElementSibling;
      return answered === null || !(line instanceof HTMLDetailsElement)
        ? null
        : {
            numbers: numbersIn(answered),
            line: line.querySelector("summary")?.textContent ?? null,
          };
    });
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();
    await user.click(screen.getByRole("button", { name: "Stop" }));
    expect(
      await screen.findByRole("button", { name: "Send" }),
    ).toBeInTheDocument();
    // The frame the line waits for, a frame after the answer's last words, and the
    // moment after it.
    act(() => {
      nextFrame();
    });
    await afterAMoment();

    reading.release();

    await waitFor(() => {
      expect(
        theAnswer()?.nextElementSibling?.querySelector("summary"),
      ).toHaveTextContent(
        "3 passages shown to the model, 1 named in the answer",
      );
    });
    // The line, its marks with the button: never the one without the other.
    expect(seen.filter((state) => state !== null)).toEqual([
      { numbers: [], line: THREE },
      {
        numbers: [["Passage 1", "[1]"]],
        line: "3 passages shown to the model, 1 named in the answer",
      },
    ]);
  });
});
