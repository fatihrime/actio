import { describe, expect, it } from "vitest";

import type { ShownPassage } from "@/lib/api/client";
import { turn } from "@/tests/fake-api";
import { RECORDED } from "@/tests/recorded";

import { passagesOf } from "./passages";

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
          name: "Tern 3 manual.pdf",
          from: "page 3, Tern 3 > Chain care",
        },
        { number: "[2]", name: "notes.md", from: "passage 1" },
        {
          number: "[3]",
          name: "Tern 3 manual.pdf",
          from: "page 4, Tern 3 > Saddle",
        },
      ],
    });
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
