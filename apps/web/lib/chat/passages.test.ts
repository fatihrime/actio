import { describe, expect, it } from "vitest";

import { ApiProblem } from "@/lib/api/client";
import type { ShownPassage } from "@/lib/api/client";
import { turn } from "@/tests/fake-api";
import { RECORDED } from "@/tests/recorded";

import {
  NAMED_IN_THE_ANSWER,
  namedInTheAnswer,
  numbersOf,
  PASSAGE_GONE,
  PASSAGE_NOT_READ,
  passagesOf,
  READING_PASSAGE,
  whyUnread,
} from "./passages";

/** A passage of a PDF, the first a turn's model was shown, of which `changes` says what
 * differs. */
function passage(changes: Partial<ShownPassage> = {}): ShownPassage {
  return {
    number: 1,
    document_id: RECORDED.manual,
    document_name: "Tern 3 manual.pdf",
    document_kind: "pdf",
    position: 0,
    page: 3,
    heading: "Tern 3 > Chain care",
    ...changes,
  };
}

/** What each item says, its parts as the page sets them one after the other. */
function items(...passages: ShownPassage[]): string[] {
  return (
    passagesOf(turn({ passages }))?.items.map(
      ({ number, name, from }) => `${number} ${name}, ${from}`,
    ) ?? []
  );
}

describe("passagesOf", () => {
  it("says how many passages the model was shown, and each by its number, its document's name and where it is from, in the record's order", () => {
    // As the recorded turn of `passages.sse` and `with_documents.json` says them.
    const said = passagesOf(
      turn({
        passages: [
          passage(),
          passage({
            number: 2,
            document_id: RECORDED.notes,
            document_name: "notes.md",
            document_kind: "text",
            page: null,
            heading: null,
          }),
          passage({
            number: 3,
            position: 1,
            page: 4,
            heading: "Tern 3 > Saddle",
          }),
        ],
      }),
    );

    expect(said).toEqual({
      summary: "3 passages shown to the model",
      items: [
        {
          number: "[1]",
          passage: 1,
          mark: null,
          name: "Tern 3 manual.pdf",
          from: "page 3, Tern 3 > Chain care",
          documentId: RECORDED.manual,
          position: 0,
        },
        {
          number: "[2]",
          passage: 2,
          mark: null,
          name: "notes.md",
          from: "passage 1",
          documentId: RECORDED.notes,
          position: 0,
        },
        {
          number: "[3]",
          passage: 3,
          mark: null,
          name: "Tern 3 manual.pdf",
          from: "page 4, Tern 3 > Saddle",
          documentId: RECORDED.manual,
          position: 1,
        },
      ],
    });
  });

  it("holds what an item's text is read by, its document's id and its position, as the record has them, also of a document deleted since", () => {
    // A document no question lists any more: the record names it by the id it had, and
    // the item asks by it, to be told that it is gone (ADR 0063).
    const deleted = "01900000-0000-7000-8000-0000000000d9";

    const said = passagesOf(
      turn({
        passages: [
          passage({ document_id: deleted, position: 41, page: 12 }),
          passage({ number: 2, position: 7 }),
        ],
      }),
    );

    expect(
      said?.items.map(({ documentId, position }) => [documentId, position]),
    ).toEqual([
      [deleted, 41],
      [RECORDED.manual, 7],
    ]);
  });

  it("says one passage as one", () => {
    expect(passagesOf(turn({ passages: [passage()] }))?.summary).toBe(
      "1 passage shown to the model",
    );
  });

  it("says where a passage is from by its page and headings, each alone, and with neither by which of its document's passages it is", () => {
    expect(items(passage())).toEqual([
      "[1] Tern 3 manual.pdf, page 3, Tern 3 > Chain care",
    ]);
    expect(items(passage({ heading: null }))).toEqual([
      "[1] Tern 3 manual.pdf, page 3",
    ]);
    // Headings of no words are none: nothing follows the page, and without a page
    // either, the passage is said by its position.
    expect(items(passage({ heading: "" }))).toEqual([
      "[1] Tern 3 manual.pdf, page 3",
    ]);
    expect(items(passage({ page: null, heading: "" }))).toEqual([
      "[1] Tern 3 manual.pdf, passage 1",
    ]);
    // A Word file's, which has no pages.
    expect(
      items(
        passage({
          document_name: "Tern 3 service.docx",
          document_kind: "docx",
          page: null,
          heading: "Service > Brakes",
        }),
      ),
    ).toEqual(["[1] Tern 3 service.docx, Service > Brakes"]);
    // A plain text without headings: its position, counted from 0, and one.
    expect(
      items(
        passage({
          number: 4,
          document_name: "notes.txt",
          document_kind: "text",
          position: 12,
          page: null,
          heading: null,
        }),
      ),
    ).toEqual(["[4] notes.txt, passage 13"]);
  });

  it("says the headings as stored, a ` > ` of a heading's own among them, and the name as the record has it", () => {
    expect(
      items(
        passage({
          document_name: 'Velora <draft> "2027".pdf',
          heading: "Tern 3 > Gears > 1 > 2 shifts",
        }),
      ),
    ).toEqual([
      '[1] Velora <draft> "2027".pdf, page 3, Tern 3 > Gears > 1 > 2 shifts',
    ]);
  });

  it("says why a passage's text isn't there: its file deleted at the API's 404, and that it couldn't be read at anything else", () => {
    const refused = (status: number) =>
      new ApiProblem({ type: "about:blank", title: "", status, detail: "No." });

    expect(whyUnread(refused(404))).toBe(PASSAGE_GONE);
    // A fault of the server's, the session's end, and no answer at all.
    for (const error of [
      refused(500),
      refused(502),
      refused(401),
      refused(422),
      new TypeError("fetch failed"),
    ]) {
      expect(whyUnread(error)).toBe(PASSAGE_NOT_READ);
    }
    expect(PASSAGE_GONE).toBe(
      "This passage can’t be read any more: its file was deleted.",
    );
    expect(PASSAGE_NOT_READ).toBe(
      "This passage couldn’t be read. Close it and open it again to try once more.",
    );
    expect(READING_PASSAGE).toBe("Reading the passage…");
  });

  it("says nothing of a turn shown none, and of one still being written", () => {
    expect(passagesOf(turn({ passages: [] }))).toBeNull();
    expect(
      passagesOf(
        turn({
          status: "running",
          finish_reason: null,
          passages: [passage()],
        }),
      ),
    ).toBeNull();
  });
});

/** Six passages, the most a turn's model is shown, numbered from 1: a guide's, each a
 * page of its own. */
function six(): ShownPassage[] {
  return Array.from({ length: 6 }, (_, at) =>
    passage({
      number: at + 1,
      document_name: "Velora handbook.md",
      document_kind: "text",
      position: at,
      page: null,
      heading: `Chapter ${String(at + 1)}`,
    }),
  );
}

describe("namedInTheAnswer", () => {
  it("marks each passage the answer names, and says how many in the line's sentence", () => {
    const said = passagesOf(turn({ passages: six() }));
    if (said === null) {
      throw new Error("six passages say nothing");
    }

    const marked = namedInTheAnswer(said, [2, 5]);

    expect(marked.summary).toBe(
      "6 passages shown to the model, 2 named in the answer",
    );
    expect(
      marked.items.map(
        ({ number, name, from, mark }) =>
          `${number} ${name}, ${from}${mark === null ? "" : ` ${mark}`}`,
      ),
    ).toEqual([
      "[1] Velora handbook.md, Chapter 1",
      "[2] Velora handbook.md, Chapter 2 (named in the answer)",
      "[3] Velora handbook.md, Chapter 3",
      "[4] Velora handbook.md, Chapter 4",
      "[5] Velora handbook.md, Chapter 5 (named in the answer)",
      "[6] Velora handbook.md, Chapter 6",
    ]);
    expect(NAMED_IN_THE_ANSWER).toBe("(named in the answer)");
  });

  it("says one named as one, and of one passage shown", () => {
    const said = passagesOf(turn({ passages: [passage()] }));
    if (said === null) {
      throw new Error("one passage says nothing");
    }

    expect(namedInTheAnswer(said, [1]).summary).toBe(
      "1 passage shown to the model, 1 named in the answer",
    );
  });

  it("names nothing for a number the record doesn't have, and says the passages as they were where the answer names none of them", () => {
    const said = passagesOf(turn({ passages: six() }));
    if (said === null) {
      throw new Error("six passages say nothing");
    }

    for (const named of [[], [0], [7, 9]]) {
      expect(namedInTheAnswer(said, named)).toBe(said);
    }
    expect(namedInTheAnswer(said, [9, 3]).summary).toBe(
      "6 passages shown to the model, 1 named in the answer",
    );
  });
});

describe("numbersOf", () => {
  it("gives the numbers of the passages a turn's model was shown, as its record has them, once it has ended", () => {
    expect(numbersOf(turn({ passages: six() }))).toEqual([1, 2, 3, 4, 5, 6]);
    // Stopped or cut off, with words: as a completed one.
    expect(
      numbersOf(turn({ status: "interrupted", passages: [passage()] })),
    ).toEqual([1]);
  });

  it("gives none for a turn shown none, and for one still being written", () => {
    expect(numbersOf(turn({ passages: [] }))).toEqual([]);
    expect(
      numbersOf(
        turn({
          status: "running",
          finish_reason: null,
          passages: six(),
        }),
      ),
    ).toEqual([]);
  });
});
