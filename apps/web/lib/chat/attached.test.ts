// The files attached to a question, as plain values: what each row says, which keep the
// question from being sent, what a choice and a look make of the rows, what is kept of them
// when their conversation leaves the page (ADR 0096), what a screen reader is told, and
// whether the conversation has documents. And the documents of the
// question whose place it takes (ADR 0094): the rows of the box's list with them, what was
// taken off, and what the question then names. What the page does with them is
// components/chat/attached.test.tsx's.
import { describe, expect, it } from "vitest";

import { ApiProblem } from "@/lib/api/client";
import type { UploadedDocument } from "@/lib/api/client";
import { documentList, uploaded } from "@/tests/fake-api";

import {
  announced,
  asLeft,
  ATTACHED_AT_MOST,
  blockedBy,
  boxRows,
  brought,
  byName,
  comingAlong,
  conditionOf,
  deletable,
  followed,
  hasDocuments,
  idsOf,
  LOOK_EVERY_MS,
  namesOf,
  offAgain,
  refusalOf,
  returned,
  saidOf,
  withChosen,
} from "./attached";
import type { Attached, Earlier, Refusal, Row, Stage } from "./attached";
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

/** The question whose place the box's question takes, `e1`, with `count` documents, by
 * their ids `D1`, `D2`… and their names `earlier 1.md`, `earlier 2.md`…, as the
 * conversation's read says them. */
function earlier(count: number): ChatMessage {
  return {
    id: "e1",
    role: "user",
    parts: [{ type: "text", text: "How often?" }],
    metadata: {
      documents: Array.from({ length: count }, (_, at) =>
        uploaded(`D${String(at + 1)}`, `earlier ${String(at + 1)}.md`, {
          state: "ready",
        }),
      ),
    },
  };
}

/** The rows of that question's documents alone, of which none was taken off. */
function along(count: number, of: Earlier = "edited"): readonly Row[] {
  return boxRows(earlier(count), of, null, []);
}

/** `count` files of the box's own, each ready, by their documents' ids `F0`, `F1`… */
function ownReady(count: number): Attached[] {
  return Array.from({ length: count }, (_, at) =>
    kept(`f${String(at)}`, `F${String(at)}`, { state: "ready" }),
  );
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
      "Not uploaded: your plan keeps 3 files at once. Take a file off a question you haven’t sent, or delete a conversation whose questions brought files.",
    );
    expect(saidOf(refused("a", { why: "plan", atMost: 1 }))).toBe(
      "Not uploaded: your plan keeps 1 file at once. Take a file off a question you haven’t sent, or delete a conversation whose questions brought files.",
    );
  });

  it("of a file not uploaded before its conversation was left, and of one attached before the page was loaded again", () => {
    expect(saidOf(refused("a", { why: "left" }))).toBe(
      "Not uploaded: you left before it was. Attach it again.",
    );
    expect(saidOf(refused("a", { why: "loaded-again" }))).toBe(
      "No longer attached: files aren’t kept when the page is loaded again. Attach it again.",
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

  it.each([
    ["edited", "From the question you’re editing"],
    ["unanswered", "From your last question, which got no answer"],
  ] as const)(
    "of a document of the question whose place this one takes, which question it is from: one that is %s",
    (of, words) => {
      expect(along(1, of).map(saidOf)).toEqual([words]);
    },
  );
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
      refused("l", { why: "left" }),
      refused("n", { why: "loaded-again" }),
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

  it("counts the documents of the question whose place this one takes among them, after the reasons before", () => {
    const eleven = boxRows(earlier(3), "edited", null, ownReady(8));

    expect(blockedBy(eleven)).toBe(
      "A question brings 10 files at the most: take some off.",
    );
    expect(blockedBy(eleven.slice(1))).toBeNull();
    expect(blockedBy([...eleven, kept("w", A, { state: "waiting" })])).toBe(
      "Your files are still being read.",
    );
    expect(blockedBy([...eleven, refused("x", { why: "no-answer" })])).toBe(
      "Take off the file that can’t be sent.",
    );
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

  it("lets it delete none of the question's whose place this one takes, whichever that is", () => {
    expect(along(2, "edited").map(deletable)).toEqual([null, null]);
    expect(along(2, "unanswered").map(deletable)).toEqual([null, null]);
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
      refused("l", { why: "left" }),
      refused("n", { why: "loaded-again" }),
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

  it("counts the rows of the question's whose place this one takes among them", () => {
    const rows = withChosen(
      [...ownReady(6), row("g", { is: "gone" })],
      [file("tenth.md"), file("eleventh.md")],
      documentList(),
      keys(),
      3,
    );

    expect(rows.slice(-2).map(({ name, stage }) => [name, stage.is])).toEqual([
      ["tenth.md", "queued"],
      ["eleventh.md", "refused"],
    ]);
    // They are the list's, and none of the box's own.
    expect(rows).toHaveLength(9);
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

  it("has said what is so of a file that came back with its conversation, whatever that is, from the first look on", () => {
    const back = asLeft([
      kept("a", A, { state: "ready" }, 5),
      kept("b", B, { state: "waiting" }, 5),
    ]);
    const list = documentList([uploaded(A, "a.md", { state: "ready" })]);

    const after = followed(back, list, 1);

    // As it was, and nothing more is to be looked at for it.
    expect(after).toEqual([
      kept("a", A, { state: "ready" }),
      row("b", { is: "gone" }),
    ]);
    expect(followed(after, list, 2)).toBe(after);
  });
});

describe("the rows of a conversation that leaves the page", () => {
  it("are kept as they are, in their order, but for a file that isn't uploaded yet, which never will be", () => {
    const rows = [
      row("q", { is: "queued", file: file("q.md") }),
      { ...kept("a", A, { state: "embedding" }, 5), maybeSent: true },
      row("u", { is: "uploading", stop: new AbortController() }),
      row("g", { is: "gone" }),
      refused("x", { why: "too-many" }),
    ];

    const left = asLeft(rows);

    expect(left).toEqual([
      refused("q", { why: "left" }),
      {
        ...row("a", {
          is: "kept",
          document: uploaded(A, "a.md", { state: "embedding" }),
          // No look of the box that has it next has begun.
          looksBefore: 0,
          unseen: true,
        }),
        maybeSent: true,
      },
      refused("u", { why: "left" }),
      row("g", { is: "gone" }),
      refused("x", { why: "too-many" }),
    ]);
    // Left again with nothing done since, they are as they were.
    expect(asLeft(left)).toEqual(left);
    expect(asLeft([])).toEqual([]);
  });

  it("are told by their names, whatever became of each, and made of them again as files that are no longer attached, each a row of its own", () => {
    const names = namesOf([
      row("q", { is: "queued", file: file("q.md") }),
      kept("a", A, { state: "ready" }),
      row("g", { is: "gone" }),
      row("a2", { is: "gone" }, "a.md"),
    ]);

    expect(names).toEqual(["q.md", "a.md", "g.md", "a.md"]);
    const rows = byName(names, keys());
    expect(rows).toEqual([
      { ...refused("k1", { why: "loaded-again" }), name: "q.md" },
      { ...refused("k2", { why: "loaded-again" }), name: "a.md" },
      { ...refused("k3", { why: "loaded-again" }), name: "g.md" },
      { ...refused("k4", { why: "loaded-again" }), name: "a.md" },
    ]);
    // No document of any is the page's to delete, or a question's to name.
    expect(rows.map(deletable)).toEqual([null, null, null, null]);
    expect(idsOf(rows)).toEqual([]);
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
      "a.md, file 1 of 3, is ready.",
      "b.md, file 2 of 3, can’t be sent. Can’t be read: the file may be damaged.",
    ]);
    expect(announced(after, after)).toEqual([]);
  });

  it("says nothing of which file it is where it is the one there is", () => {
    expect(
      announced(
        [kept("a", A, { state: "waiting" })],
        [kept("a", A, { state: "ready" })],
      ),
    ).toEqual(["a.md is ready."]);
    expect(
      announced(
        [kept("a", A, { state: "waiting" })],
        [kept("a", A, { state: "failed", failed_for: "locked" })],
      ),
    ).toEqual([
      "a.md can’t be sent. Can’t be read: this PDF needs a password to open.",
    ]);
  });

  it("tells two files of one name apart by their places in the list, which count the earlier question's before them", () => {
    const named = (key: string, state: "waiting" | "ready") => ({
      ...kept(key, key === "k1" ? A : B, { state }),
      name: "care.md",
    });
    const none = [named("k1", "waiting"), named("k2", "waiting")];
    const first = [named("k1", "ready"), named("k2", "waiting")];
    const both = [named("k1", "ready"), named("k2", "ready")];

    expect(announced(none, first)).toEqual(["care.md, file 1 of 2, is ready."]);
    expect(announced(first, both)).toEqual(["care.md, file 2 of 2, is ready."]);
    expect(announced(first, both, 2)).toEqual([
      "care.md, file 4 of 4, is ready.",
    ]);
    // And one alone among the box's own, where others stand before it.
    expect(announced(none.slice(0, 1), first.slice(0, 1), 1)).toEqual([
      "care.md, file 2 of 2, is ready.",
    ]);
  });

  it("tells of a file that can't be sent as it comes, and of nothing that is still coming", () => {
    const before = [row("q", { is: "queued", file: file("q.md") })];
    const after = [
      row("q", { is: "uploading", stop: new AbortController() }),
      refused("big", { why: "too-large", bytesAtMost: 10_000_000 }),
      row("next", { is: "queued", file: file("next.md") }),
    ];

    expect(announced(before, after)).toEqual([
      "big.md, file 2 of 3, can’t be sent. Too large: a file may be 10 MB at the most.",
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

describe("the rows of the box's list", () => {
  /** What each row says it is, and where from, from the top. */
  function said(rows: readonly Row[]): string[][] {
    return rows.map((each) => [each.name, saidOf(each)]);
  }

  it("are the box's own alone, the very same, where its question takes no question's place", () => {
    const own = [
      kept("b", B, { state: "waiting" }),
      refused("x", { why: "no-answer" }),
    ];

    expect(boxRows(null, "unanswered", null, own)).toBe(own);
    // What was taken off a question is nothing to it.
    expect(
      boxRows(
        null,
        "unanswered",
        { question: "e1", documents: ["D1", B] },
        own,
      ),
    ).toBe(own);
  });

  it("begin with the documents of the question whose place it takes, in their order, each by its name and where it is from, and then the box's own, as they are", () => {
    const own = [
      kept("a", A, { state: "waiting" }),
      row("q", { is: "queued", file: file("q.md") }),
    ];
    const rows = boxRows(earlier(2), "edited", null, own);

    expect(said(rows)).toEqual([
      ["earlier 1.md", "From the question you’re editing"],
      ["earlier 2.md", "From the question you’re editing"],
      ["a.md", "Reading…"],
      ["q.md", "Waiting to upload…"],
    ]);
    expect(rows.slice(2)).toEqual(own);
    // Each has a key of its own.
    expect(new Set(rows.map(({ key }) => key)).size).toBe(4);
    expect(rows.slice(0, 2).map(conditionOf)).toEqual(["ready", "ready"]);
  });

  it("leave out what was taken off that very question, and nothing for what was taken off another", () => {
    expect(
      idsOf(
        boxRows(
          earlier(3),
          "edited",
          { question: "e1", documents: ["D3", "D1"] },
          [kept("a", A, { state: "ready" })],
        ),
      ),
    ).toEqual(["D2", A]);
    expect(
      idsOf(
        boxRows(
          earlier(3),
          "edited",
          { question: "e2", documents: ["D3", "D1"] },
          [],
        ),
      ),
    ).toEqual(["D1", "D2", "D3"]);
  });

  it("have a document that a file of the box's own has too once, as that file's row", () => {
    const both = row("b", {
      is: "kept",
      document: uploaded("D2", "b.md", { state: "ready" }),
      looksBefore: 0,
    });

    const rows = boxRows(earlier(3), "unanswered", null, [
      kept("a", A, { state: "ready" }),
      both,
    ]);

    expect(said(rows)).toEqual([
      ["earlier 1.md", "From your last question, which got no answer"],
      ["earlier 3.md", "From your last question, which got no answer"],
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);
    expect(rows.at(-1)).toBe(both);
  });
});

describe("offAgain", () => {
  const sent = { id: "q2", off: { question: "e1", documents: ["D1"] } };

  it("is what was taken off when the question was sent, where nothing was since", () => {
    expect(offAgain(null, sent)).toEqual({ question: "e1", documents: ["D1"] });
    // It took no question's place.
    expect(offAgain(null, { id: "q2", off: null })).toBeNull();
  });

  it("is what was taken off another question since, as in an edit begun meanwhile, where something was", () => {
    const since = { question: "e7", documents: ["D8"] };

    expect(offAgain(since, sent)).toBe(since);
    expect(offAgain(since, { id: "q2", off: null })).toBe(since);
  });

  it("is both, off the question whose place it took, where something was taken off the very question that was sent", () => {
    expect(offAgain({ question: "q2", documents: ["D2"] }, sent)).toEqual({
      question: "e1",
      documents: ["D1", "D2"],
    });
  });

  it("leaves out nothing more for an own file of the question that was sent, which is no document of the other's", () => {
    const both = offAgain({ question: "q2", documents: ["D2", "F0"] }, sent);

    expect(idsOf(boxRows(earlier(3), "edited", both, ownReady(1)))).toEqual([
      "D3",
      // The box's own again: that it is taken off too is the page's to do.
      "F0",
    ]);
  });
});

describe("brought", () => {
  /** The ids of what a question sent with `rows` names. */
  function named(rows: readonly Row[]): string[] {
    return brought(rows).map(({ id }) => id);
  }

  it("is the documents of the rows, whole, in the rows' order: the earlier question's, then the box's own files'", () => {
    const own = [
      kept("b", B, { state: "ready" }),
      kept("a", A, { state: "ready" }),
    ];

    expect(brought(own)).toEqual([
      uploaded(B, "b.md", { state: "ready" }),
      uploaded(A, "a.md", { state: "ready" }),
    ]);
    expect(brought([])).toEqual([]);
    const rows = boxRows(earlier(2), "edited", null, own);
    expect(brought(rows).slice(0, 2)).toEqual(
      earlier(2).metadata?.documents ?? [],
    );
    expect(named(rows)).toEqual(["D1", "D2", B, A]);
    expect(named(rows)).toEqual(idsOf(rows));
  });

  it("is no more than a question brings, where a question is sent with more: every one of its own, and the last of the earlier question's left out", () => {
    expect(named(boxRows(earlier(3), "unanswered", null, ownReady(8)))).toEqual(
      ["D1", "D2", ...idsOf(ownReady(8))],
    );
    expect(
      named(
        boxRows(earlier(2), "unanswered", null, ownReady(ATTACHED_AT_MOST)),
      ),
    ).toEqual(idsOf(ownReady(ATTACHED_AT_MOST)));
    expect(named(along(12))).toHaveLength(ATTACHED_AT_MOST);
  });
});

describe("comingAlong", () => {
  it.each([
    ["edited", 1, "1 file of the question you’re editing comes along."],
    ["edited", 2, "2 files of the question you’re editing come along."],
    [
      "unanswered",
      1,
      "1 file of your last question, which got no answer, comes along.",
    ],
    [
      "unanswered",
      2,
      "2 files of your last question, which got no answer, come along.",
    ],
  ] as const)(
    "tells a screen reader of the documents of a question that is %s, %d of them, whatever files the box has",
    (of, count, words) => {
      expect(comingAlong(along(count, of))).toBe(words);
      expect(comingAlong(boxRows(earlier(count), of, null, ownReady(3)))).toBe(
        words,
      );
    },
  );

  it("says nothing where there is none: no question whose place is taken, one that brought none, and one whose every document was taken off", () => {
    expect(comingAlong([])).toBe("");
    expect(comingAlong(ownReady(2))).toBe("");
    expect(comingAlong(along(0))).toBe("");
    expect(
      comingAlong(
        boxRows(
          earlier(1),
          "edited",
          { question: "e1", documents: ["D1"] },
          ownReady(2),
        ),
      ),
    ).toBe("");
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
        ...along(1),
      ].map(conditionOf),
    ).toEqual([
      "coming",
      "coming",
      "coming",
      "ready",
      "stuck",
      "stuck",
      "stuck",
      "ready",
    ]);
  });
});
