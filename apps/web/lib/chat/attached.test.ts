// The files attached to a question, as plain values: what each row says, which keep the
// question from being sent, what a choice and a look make of the rows, what a screen
// reader is told, and whether the conversation has documents. What the page does with
// them is components/chat/attached.test.tsx's.
import { describe, expect, it } from "vitest";

import { ApiProblem } from "@/lib/api/client";
import type { UploadedDocument } from "@/lib/api/client";
import { documentList, uploaded } from "@/tests/fake-api";

import {
  announced,
  ATTACHED_AT_MOST,
  blockedBy,
  brought,
  conditionOf,
  deletable,
  followed,
  hasDocuments,
  idsOf,
  LOOK_EVERY_MS,
  refusalOf,
  returned,
  saidOf,
  withChosen,
} from "./attached";
import type { Attached, Refusal, Stage } from "./attached";
import type { ChatMessage } from "./messages";

const A = "01900000-0000-7000-8000-0000000000d1";
const B = "01900000-0000-7000-8000-0000000000d2";

function row(key: string, stage: Stage, name = `${key}.md`): Attached {
  return { key, name, stage };
}

function kept(
  key: string,
  id: string,
  changes: Partial<UploadedDocument> = {},
  looksBefore = 0,
): Attached {
  return row(key, {
    is: "kept",
    document: uploaded(id, `${key}.md`, changes),
    looksBefore,
  });
}

function refused(key: string, refusal: Refusal): Attached {
  return row(key, { is: "refused", refusal });
}

function file(name: string, length = 10): File {
  return new File(["x".repeat(length)], name, { type: "text/markdown" });
}

/** Keys made in order: k1, k2… */
function keys(): () => string {
  let made = 0;
  return () => `k${String(++made)}`;
}

describe("what a row says", () => {
  it.each([
    [
      "waits for the upload before it",
      row("a", { is: "queued", file: file("a.md") }),
      "Waiting to upload…",
    ],
    [
      "is being uploaded",
      row("a", { is: "uploading", stop: new AbortController() }),
      "Uploading…",
    ],
    ["is waiting to be read", kept("a", A, { state: "waiting" }), "Reading…"],
    ["is being embedded", kept("a", A, { state: "embedding" }), "Reading…"],
    ["is ready", kept("a", A, { state: "ready" }), "Ready"],
    [
      "is no longer kept",
      row("a", { is: "gone" }),
      "No longer kept: a file waits an hour for its question. Attach it again.",
    ],
  ])("of a file that %s", (_, attached, words) => {
    expect(saidOf(attached)).toBe(words);
  });

  it.each([
    ["locked", "Can’t be read: this PDF needs a password to open."],
    ["unreadable", "Can’t be read: the file may be damaged."],
    [
      "no_text",
      "No text was found in it, as in a scan, whose pages are pictures.",
    ],
    ["too_long", "It holds more text than Actio reads in one file."],
    ["too_slow", "Reading it took too long."],
    [
      "error",
      "Couldn’t be read: a fault of Actio’s own, or its model for documents can’t be reached. Attaching it again may help.",
    ],
  ] as const)("of a file whose reading failed, %s", (failedFor, words) => {
    expect(
      saidOf(kept("a", A, { state: "failed", failed_for: failedFor })),
    ).toBe(words);
  });

  it("of a file whose reading failed for no reason it was told, as a fault of Actio's own", () => {
    expect(saidOf(kept("a", A, { state: "failed", failed_for: null }))).toBe(
      "Couldn’t be read: a fault of Actio’s own, or its model for documents can’t be reached. Attaching it again may help.",
    );
  });

  it.each([
    [10_000_000, "10"],
    [2_500_000, "2.5"],
    [10_485_760, "10.5"],
    [10, "0.00001"],
  ])(
    "of a file longer than %d bytes, in MB as the API counts them",
    (bytes, mb) => {
      expect(
        saidOf(refused("a", { why: "too-large", bytesAtMost: bytes })),
      ).toBe(`Too large: a file may be ${mb} MB at the most.`);
    },
  );

  it("of a file the plan had no place for, by the plan's number", () => {
    expect(saidOf(refused("a", { why: "plan", atMost: 3 }))).toBe(
      "Not uploaded: your plan keeps 3 files at once. Take a file off this question, or delete a conversation whose questions brought files.",
    );
    expect(saidOf(refused("a", { why: "plan", atMost: 1 }))).toBe(
      "Not uploaded: your plan keeps 1 file at once. Take a file off this question, or delete a conversation whose questions brought files.",
    );
  });

  it("of a file over the question's number, one that got no answer, and one refused in the API's words", () => {
    expect(saidOf(refused("a", { why: "too-many" }))).toBe(
      "Not uploaded: a question brings 10 files at the most.",
    );
    expect(saidOf(refused("a", { why: "no-answer" }))).toBe(
      "Not uploaded: the server didn’t answer. Check your connection, and attach it again.",
    );
    expect(
      saidOf(refused("a", { why: "said", words: "This file is empty." })),
    ).toBe("This file is empty.");
  });
});

describe("blockedBy", () => {
  it("says nothing of no files, or of files that are all ready", () => {
    expect(blockedBy([])).toBeNull();
    expect(
      blockedBy([
        kept("a", A, { state: "ready" }),
        kept("b", B, { state: "ready" }),
      ]),
    ).toBeNull();
  });

  it("says that the files are being read while one is coming, also beside one that can't be sent", () => {
    const coming = [
      row("q", { is: "queued", file: file("q.md") }),
      row("u", { is: "uploading", stop: new AbortController() }),
      kept("w", A, { state: "waiting" }),
      kept("e", A, { state: "embedding" }),
    ];
    for (const one of coming) {
      expect(blockedBy([kept("r", B, { state: "ready" }), one])).toBe(
        "Your files are still being read.",
      );
      expect(blockedBy([refused("x", { why: "no-answer" }), one])).toBe(
        "Your files are still being read.",
      );
    }
  });

  it("says to take off a file that can't be sent, once none is coming", () => {
    const stuck = [
      kept("f", A, { state: "failed", failed_for: "locked" }),
      row("g", { is: "gone" }),
      refused("x", { why: "too-many" }),
    ];
    for (const one of stuck) {
      expect(blockedBy([kept("r", B, { state: "ready" }), one])).toBe(
        "Take off the file that can’t be sent.",
      );
    }
  });

  it("says to take some off where more are ready than a question brings, as when a refused question's files came back beside others", () => {
    const ready = Array.from({ length: ATTACHED_AT_MOST + 1 }, (_, at) =>
      kept(`r${String(at)}`, A, { state: "ready" }),
    );

    expect(blockedBy(ready)).toBe(
      "A question brings 10 files at the most: take some off.",
    );
    expect(blockedBy(ready.slice(1))).toBeNull();
  });
});

describe("returned, and deletable", () => {
  const taken = [
    kept("a", A, { state: "ready" }),
    kept("b", B, { state: "ready" }),
  ];

  it("gives a refused question's files back as they were, the page's to delete, and the one the server no longer had gone", () => {
    const back = returned(taken, B, true);

    expect(back.map(saidOf)).toEqual([
      "Ready",
      "No longer kept: a file waits an hour for its question. Attach it again.",
    ]);
    expect(back.map(deletable)).toEqual([A, null]);
    expect(returned(taken, null, true)).toEqual(taken);
  });

  it("gives the files of a question the server wasn't heard to refuse back ready, and none the page's to delete: the server may hold it yet", () => {
    const back = returned(taken, null, false);

    expect(back.map(saidOf)).toEqual(["Ready", "Ready"]);
    expect(back.map(conditionOf)).toEqual(["ready", "ready"]);
    expect(idsOf(back)).toEqual([A, B]);
    expect(back.map(deletable)).toEqual([null, null]);
    // Sent again and refused, they stay so: the first question may be stored still.
    expect(returned(back, null, true).map(deletable)).toEqual([null, null]);
  });

  it("lets the page delete only a file the server keeps", () => {
    expect(
      [
        row("q", { is: "queued", file: file("q.md") }),
        row("u", { is: "uploading", stop: new AbortController() }),
        kept("w", A, { state: "waiting" }),
        kept("f", B, { state: "failed", failed_for: "error" }),
        row("g", { is: "gone" }),
        refused("x", { why: "no-answer" }),
      ].map(deletable),
    ).toEqual([null, null, A, B, null, null]);
  });
});

describe("the looks", () => {
  it("come a second apart: a short file is ready in under a second, and a row says so within one more", () => {
    // The page's tests move time by this constant, whatever it is: its number is held
    // here (ADR 0061, "Measured").
    expect(LOOK_EVERY_MS).toBe(1000);
  });
});

describe("withChosen", () => {
  it("adds a row for each file, after those there, in the order chosen, queued for its upload", () => {
    const there = [kept("a", A, { state: "ready" })];

    const rows = withChosen(
      there,
      [file("Velora.md"), file("Tern.md")],
      documentList(),
      keys(),
    );

    expect(rows.slice(0, 1)).toEqual(there);
    expect(
      rows.slice(1).map(({ key, name, stage }) => [key, name, stage.is]),
    ).toEqual([
      ["k1", "Velora.md", "queued"],
      ["k2", "Tern.md", "queued"],
    ]);
  });

  it("refuses at once a file longer than the API takes, and takes one exactly as long", () => {
    const rows = withChosen(
      [],
      [file("long.md", 11), file("just.md", 10)],
      documentList([], { bytes_at_most: 10 }),
      keys(),
    );

    expect(rows[0]?.stage).toEqual({
      is: "refused",
      refusal: { why: "too-large", bytesAtMost: 10 },
    });
    expect(rows[1]?.stage.is).toBe("queued");
  });

  it("refuses a file past the question's number, counting the rows that are or may become sendable, and not those that never will", () => {
    const sendable = Array.from({ length: ATTACHED_AT_MOST - 1 }, (_, at) =>
      kept(`r${String(at)}`, A, { state: at % 2 === 0 ? "ready" : "waiting" }),
    );
    const never = [
      kept("f", B, { state: "failed", failed_for: "no_text" }),
      row("g", { is: "gone" }),
      refused("x", { why: "too-large", bytesAtMost: 10 }),
    ];

    const rows = withChosen(
      [...sendable, ...never],
      [file("tenth.md"), file("eleventh.md"), file("twelfth.md")],
      documentList(),
      keys(),
    );

    expect(rows.slice(-3).map(({ name, stage }) => [name, stage.is])).toEqual([
      ["tenth.md", "queued"],
      ["eleventh.md", "refused"],
      ["twelfth.md", "refused"],
    ]);
    expect(saidOf(rows.at(-1) ?? row("none", { is: "gone" }))).toBe(
      "Not uploaded: a question brings 10 files at the most.",
    );
  });
});

describe("followed", () => {
  it("takes a document's state, and why it failed, from a look that began after it was kept", () => {
    const rows = [
      kept("a", A, { state: "waiting" }, 2),
      kept("b", B, { state: "waiting" }, 2),
    ];
    const list = documentList([
      uploaded(B, "b.md", { state: "failed", failed_for: "too_slow" }),
      uploaded(A, "a.md", { state: "ready" }),
    ]);

    const after = followed(rows, list, 3);

    expect(after.map((each) => [each.name, saidOf(each)])).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Reading it took too long."],
    ]);
  });

  it("says a document the list no longer has is gone, and leaves a file kept after the look began", () => {
    const rows = [
      kept("a", A, { state: "ready" }, 1),
      kept("b", B, { state: "waiting" }, 3),
    ];

    const after = followed(rows, documentList(), 3);

    expect(after.map(({ stage }) => stage.is)).toEqual(["gone", "kept"]);
    expect(after[1]).toBe(rows[1]);
  });

  it("gives the same rows back when nothing changed, and leaves rows that aren't kept", () => {
    const rows = [
      kept("a", A, { state: "embedding" }),
      row("q", { is: "queued", file: file("q.md") }),
      refused("x", { why: "no-answer" }),
    ];

    expect(
      followed(
        rows,
        documentList([uploaded(A, "a.md", { state: "embedding" })]),
        1,
      ),
    ).toBe(rows);
  });
});

describe("announced", () => {
  it("tells of a file that became ready, and of one that can't be sent, each once, by its name", () => {
    const before = [
      kept("a", A, { state: "waiting" }),
      kept("b", B, { state: "embedding" }),
      kept("c", A, { state: "ready" }),
    ];
    const after = [
      kept("a", A, { state: "ready" }),
      kept("b", B, { state: "failed", failed_for: "unreadable" }),
      kept("c", A, { state: "ready" }),
    ];

    expect(announced(before, after)).toEqual([
      "a.md is ready.",
      "b.md can’t be sent. Can’t be read: the file may be damaged.",
    ]);
    expect(announced(after, after)).toEqual([]);
  });

  it("tells of a file that can't be sent as it comes, and of nothing that is still coming", () => {
    const before = [row("q", { is: "queued", file: file("q.md") })];
    const after = [
      row("q", { is: "uploading", stop: new AbortController() }),
      refused("big", { why: "too-large", bytesAtMost: 10_000_000 }),
      row("next", { is: "queued", file: file("next.md") }),
    ];

    expect(announced(before, after)).toEqual([
      "big.md can’t be sent. Too large: a file may be 10 MB at the most.",
    ]);
    expect(
      announced(after.slice(0, 1), [kept("q", A, { state: "waiting" })]),
    ).toEqual([]);
  });
});

describe("refusalOf", () => {
  it("says a refusal at the plan's number by the plan's number, any other in the API's words, and anything else as no answer", () => {
    const read = documentList([], { at_most: 5 });
    const refusal = (status: number, detail: string) =>
      new ApiProblem({ type: "about:blank", title: "", status, detail });

    expect(refusalOf(refusal(409, "You have 5 documents."), read)).toEqual({
      why: "plan",
      atMost: 5,
    });
    expect(refusalOf(refusal(415, "Not a kind."), read)).toEqual({
      why: "said",
      words: "Not a kind.",
    });
    expect(refusalOf(new TypeError("Failed to fetch"), read)).toEqual({
      why: "no-answer",
    });
  });
});

describe("brought", () => {
  /** The documents of a question that got no answer, as the conversation's read says
   * them, by their ids alone: `D1`, `D2`… */
  function earlier(count: number): UploadedDocument[] {
    return Array.from({ length: count }, (_, at) =>
      uploaded(`D${String(at + 1)}`, `earlier ${String(at + 1)}.md`, {
        state: "ready",
      }),
    );
  }

  /** The ids of what a question brings. */
  function ids(documents: readonly UploadedDocument[]): string[] {
    return documents.map(({ id }) => id);
  }

  it("is a question's own files' documents, in the rows' order, where it takes no question's place", () => {
    const rows = [
      kept("b", B, { state: "ready" }),
      kept("a", A, { state: "ready" }),
    ];

    expect(brought(rows)).toEqual([
      uploaded(B, "b.md", { state: "ready" }),
      uploaded(A, "a.md", { state: "ready" }),
    ]);
    expect(brought([])).toEqual([]);
  });

  it("names again those of the question it takes the place of, in their order, after its own", () => {
    expect(ids(brought([], earlier(2)))).toEqual(["D1", "D2"]);
    expect(
      ids(brought([kept("a", A, { state: "ready" })], earlier(2))),
    ).toEqual([A, "D1", "D2"]);
  });

  it("names a document that is both its own and the earlier question's once, where its own row has it", () => {
    const both = uploaded("D2", "b.md", { state: "ready" });

    expect(
      ids(
        brought(
          [
            kept("a", A, { state: "ready" }),
            row("b", { is: "kept", document: both, looksBefore: 0 }),
          ],
          earlier(3),
        ),
      ),
    ).toEqual([A, "D2", "D1", "D3"]);
  });

  it("names no more than a question brings: its own first, and of the earlier question's as many as there is room for", () => {
    const own = Array.from({ length: ATTACHED_AT_MOST }, (_, at) =>
      kept(`f${String(at)}`, `F${String(at)}`, { state: "ready" }),
    );

    expect(ids(brought(own, earlier(2)))).toEqual(idsOf(own));
    expect(ids(brought(own.slice(0, 8), earlier(3)))).toEqual([
      ...idsOf(own.slice(0, 8)),
      "D1",
      "D2",
    ]);
    expect(brought([], earlier(12))).toHaveLength(ATTACHED_AT_MOST);
  });
});

describe("hasDocuments", () => {
  /** A message of the conversation, as the page holds it: a question that brought
   * `documents`, or an answer. */
  function said(
    id: string,
    role: "user" | "assistant",
    documents: UploadedDocument[] = [],
  ): ChatMessage {
    return {
      id,
      role,
      metadata: role === "user" ? { documents } : { turn: null },
      parts: [{ type: "text", text: "Words." }],
    };
  }

  const MANUAL = uploaded(A, "manual.md", { state: "ready" });

  it("says no of a conversation none of whose questions brought any, with no file in the box", () => {
    expect(hasDocuments([], [])).toBe(false);
    expect(
      hasDocuments([said("q1", "user"), said("a1", "assistant")], []),
    ).toBe(false);
  });

  it("says yes where a question brought some, whichever it is: the first of many, long before the last", () => {
    const messages = [
      said("q1", "user", [MANUAL]),
      ...Array.from({ length: 40 }, (_, at) =>
        said(`m${String(at)}`, at % 2 === 0 ? "assistant" : "user"),
      ),
    ];

    expect(hasDocuments(messages, [])).toBe(true);
  });

  it.each([
    ["is coming", row("a", { is: "queued", file: file("a.md") })],
    ["is ready", kept("a", A, { state: "ready" })],
    ["will never be sent", refused("a", { why: "too-large", bytesAtMost: 10 })],
  ])(
    "says yes where the box holds a file, whatever becomes of it: one that %s",
    (_, attached) => {
      expect(hasDocuments([said("q1", "user")], [attached])).toBe(true);
    },
  );
});

describe("idsOf and conditionOf", () => {
  it("names the documents of the rows, in the rows' order", () => {
    expect(
      idsOf([
        kept("b", B, { state: "ready" }),
        kept("a", A, { state: "ready" }),
      ]),
    ).toEqual([B, A]);
  });

  it("says where each stage stands for its question", () => {
    expect(
      [
        row("q", { is: "queued", file: file("q.md") }),
        row("u", { is: "uploading", stop: new AbortController() }),
        kept("w", A, { state: "waiting" }),
        kept("r", A, { state: "ready" }),
        kept("f", A, { state: "failed", failed_for: "error" }),
        row("g", { is: "gone" }),
        refused("x", { why: "no-answer" }),
      ].map(conditionOf),
    ).toEqual([
      "coming",
      "coming",
      "coming",
      "ready",
      "stuck",
      "stuck",
      "stuck",
    ]);
  });
});
