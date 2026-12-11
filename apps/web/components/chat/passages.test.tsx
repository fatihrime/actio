// Under an answer whose model was shown passages of documents, one folded line says how
// many, and opens to the list of them: each by its number, as the answer names it, its
// document's name and where in the document it is from, as the turn's record says them
// (ADR 0062). Each item is a folded line of its own, which opens to its passage's text,
// read from the API when it is opened (ADR 0063). The words are lib/chat/passages.ts's,
// and tested there; here, when the line is on the page, where, how a person and a
// screen reader find it, and what an item opened asks and says. When what the answer
// took comes, which the line comes with, is figures.test.tsx's.
import { act, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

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

/** The folded line, whatever it says: the first `details` on the page, since no answer
 * here thought before it answered, and the items' own stand inside it. */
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
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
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

    // A question that isn't taken: the page reads the conversation again, and every
    // message of it is the read's anew.
    await ask(user, "And how tight is the saddle clamp?");
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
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
    // it, and no item has a live region of its own.
    expect(details).toHaveAttribute("aria-live", "off");
    expect(first.querySelector("[aria-live], [role='status']")).toBeNull();
  });
});
