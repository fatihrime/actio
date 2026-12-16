// A document uploaded and kept, through the whole stack (ADR 0055): the file is the
// request's body, and its name a header, `Document-Name`, percent-encoded as UTF-8, as a
// page's encodeURIComponent writes it. The proxy takes the body up to 10 MB at the
// upload's path alone, where every other path takes 2 MB (turns.spec.ts and
// gateway.spec.ts hold that), and refuses past it in the API's own words, before any of
// it reaches the API. Then the stack's worker reads it, in a process of its own, and the
// document says so (ADR 0056): `embedding`, while the fake model embeds its passages, a
// batch a job, then `ready` (ADR 0057); or `failed` and why. A question that brings a
// document is answered from its passages, and so is the next question of its branch,
// until the document is deleted (ADR 0058), searched with the questions before it too,
// so that a follow-up finds what they named, and shown the document's outline before the
// passages: the fake model echoes the question, and so what it was shown before it. The
// conversation's read says the document the question brought, and where each passage
// its answer's model was shown is from, which stays when the document is deleted (ADR
// 0059). A conversation's delete takes the documents its
// questions brought that no other conversation holds (ADR 0060). Asked as a program
// would, with this test's own guest session: what the page does with documents, files
// attached to a question in its box, is attach.spec.ts's (ADR 0061). What each route
// answers, case by case, is the API's tests' (apps/api/tests/test_documents_api.py,
// test_turns_documents_api.py, test_documents_end.py), how a file is read theirs too
// (test_reading.py), and what the proxy answers, spelling by spelling,
// deploy/tests/test_proxy.py's.
import { randomUUID } from "node:crypto";

import type { APIRequestContext } from "@playwright/test";

import { expect, test } from "./chat";

/** The headers of an upload of a file called `name`. */
function sent(name: string): Record<string, string> {
  return {
    "Content-Type": "application/octet-stream",
    "Document-Name": encodeURIComponent(name),
  };
}

/** A file of `length` bytes that begins as a PDF does, and is none: all that its kind
 * is told by. */
function aPdf(length: number): Buffer {
  const header = Buffer.from("%PDF-1.7\n% Velora Cycles: the owner's manual\n");
  return Buffer.concat([header, Buffer.alloc(length - header.length, 0x20)]);
}

/** A real PDF, written here by hand, whose one page holds `lines`, one under the other,
 * in Helvetica, which every reader has: nothing is embedded. ASCII alone. */
function aRealPdf(lines: string[]): Buffer {
  const shown = `BT /F1 12 Tf 72 770 Td 16 TL ${lines.map((line) => `(${line}) Tj T*`).join(" ")} ET`;
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
    `<< /Length ${String(shown.length)} >>\nstream\n${shown}\nendstream`,
  ];
  let written = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((body, index) => {
    offsets.push(written.length);
    written += `${String(index + 1)} 0 obj\n${body}\nendobj\n`;
  });
  const table = written.length;
  written += `xref\n0 ${String(objects.length + 1)}\n0000000000 65535 f \n`;
  written += offsets
    .map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`)
    .join("");
  written += `trailer\n<< /Size ${String(objects.length + 1)} /Root 1 0 R >>\nstartxref\n${String(table)}\n%%EOF\n`;
  return Buffer.from(written, "ascii");
}

/** What a document says of its reading and its embedding, which the stack's worker
 * changes on its own time: `state` and `failed_for`. */
type Reading = { state: string; failed_for: string | null };

/** The document as the upload's answer said it, without what its reading changes. */
function withoutItsReading(
  document: Record<string, unknown>,
): Record<string, unknown> {
  const kept = { ...document };
  delete kept.state;
  delete kept.failed_for;
  return kept;
}

/** Ask for the document `id` until it is settled, read and its passages embedded, or
 * failed, for 20 seconds at the most, inside the 30 that Playwright gives a whole test:
 * a file this small is read in a second or two, once the stack's worker takes its job,
 * and its passages embedded by the fake model in a moment, by the next job. */
async function readingOf(
  request: APIRequestContext,
  id: string,
): Promise<Reading> {
  let reading: Reading = { state: "waiting", failed_for: null };
  await expect
    .poll(
      async () => {
        const read = (await (
          await request.get(`/api/documents/${id}`)
        ).json()) as Reading;
        reading = { state: read.state, failed_for: read.failed_for };
        return ["waiting", "embedding"].includes(reading.state);
      },
      { timeout: 20_000 },
    )
    .toBe(false);
  return reading;
}

test("a guest uploads a document of 3 MB, more than any other request may be, finds it listed with its plan's number, and deletes it", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);

  const made = await request.post("/api/documents", {
    data: aPdf(3_000_000),
    headers: sent("Velora Cycles: the owner's manual, İzmir.pdf"),
  });
  expect(made.status()).toBe(201);
  const document = (await made.json()) as Record<string, unknown>;
  expect(document).toMatchObject({
    name: "Velora Cycles: the owner's manual, İzmir.pdf",
    kind: "pdf",
    byte_count: 3_000_000,
    state: "waiting",
    failed_for: null,
  });

  // The worker may have read it by now, whatever its state: the rest is as it was.
  const listed = (await (await request.get("/api/documents")).json()) as {
    documents: Record<string, unknown>[];
    at_most: number;
    bytes_at_most: number;
  };
  expect({
    ...listed,
    documents: listed.documents.map(withoutItsReading),
  }).toEqual({
    documents: [withoutItsReading(document)],
    at_most: 3,
    bytes_at_most: 10_000_000,
  });

  const deleted = await request.delete(`/api/documents/${String(document.id)}`);
  expect(deleted.status()).toBe(204);
  expect(await (await request.get("/api/documents")).json()).toEqual({
    documents: [],
    at_most: 3,
    bytes_at_most: 10_000_000,
  });
});

test("a document a byte over 10 MB is refused by the proxy, as a problem document in the API's words", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);

  const refused = await request.post("/api/documents", {
    data: aPdf(10_000_001),
    headers: sent("Velora Cycles archive.pdf"),
  });

  expect(refused.status()).toBe(413);
  expect(refused.headers()["content-type"]).toBe("application/problem+json");
  // The proxy's, which says nothing of being kept, where every answer of the API's says
  // `no-store`: the API never saw the request.
  expect(refused.headers()["cache-control"]).toBeUndefined();
  expect(await refused.json()).toEqual({
    type: "about:blank",
    title: "Content Too Large",
    status: 413,
    detail: "This file is too large: Actio takes a document of at most 10 MB.",
  });
  expect(
    ((await (await request.get("/api/documents")).json()) as { documents: [] })
      .documents,
  ).toEqual([]);
});

test("a PDF a guest uploads is read by the stack's worker, its passages embedded, and is ready", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);

  const made = await request.post("/api/documents", {
    data: aRealPdf([
      "Velora Cycles Tern 3: owner's manual",
      "The saddle clamp takes 5 Nm.",
    ]),
    headers: sent("Velora Cycles Tern 3.pdf"),
  });
  expect(made.status()).toBe(201);
  const document = (await made.json()) as { id: string; state: string };
  expect(document.state).toBe("waiting");

  expect(await readingOf(request, document.id)).toEqual({
    state: "ready",
    failed_for: null,
  });
});

test("a file that begins as a PDF and is none is read by the stack's worker, and failed as unreadable", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);

  const made = await request.post("/api/documents", {
    data: aPdf(10_000),
    headers: sent("Velora Cycles brochure.pdf"),
  });
  expect(made.status()).toBe(201);
  const document = (await made.json()) as { id: string };

  expect(await readingOf(request, document.id)).toEqual({
    state: "failed",
    failed_for: "unreadable",
  });
});

/** A turn's stream, as a page reads it: the answer's id, from its first event, and its
 * words, its text's pieces joined. */
interface Answered {
  id: string;
  said: string;
}

/** Ask `question` in the conversation `conversation`, after the answer `after`, or as
 * its first question, bringing `documents`, as a program would; and read the turn's
 * whole stream. */
async function asked(
  request: APIRequestContext,
  conversation: string,
  question: string,
  {
    after = null,
    documents = [],
  }: { after?: string | null; documents?: string[] },
): Promise<Answered> {
  const response = await request.post(
    `/api/conversations/${conversation}/turns`,
    {
      data: {
        message: {
          id: randomUUID(),
          parts: [{ type: "text", text: question }],
          ...(documents.length > 0 ? { documents } : {}),
        },
        parent_id: after,
      },
    },
  );
  expect(response.status()).toBe(200);
  const events = (await response.text())
    .split("\n\n")
    .filter((event) => event.startsWith("data: {"))
    .map(
      (event) =>
        JSON.parse(event.slice("data: ".length)) as {
          type: string;
          messageId?: string;
          delta?: string;
        },
    );
  const id = events.find((event) => event.type === "start")?.messageId;
  if (id === undefined) {
    throw new Error("the turn's stream has no start");
  }
  const said = events
    .filter((event) => event.type === "text-delta")
    .map((event) => event.delta ?? "")
    .join("");
  return { id, said };
}

/** What a conversation's read says of its messages, as far as these tests look: the
 * documents each question brought, and the passages each answer's model was shown. */
interface Read {
  messages: {
    metadata: {
      documents: { id: string; name: string }[];
      turn: {
        passages: {
          number: number;
          document_id: string;
          document_name: string;
          document_kind: string;
          position: number;
          page: number | null;
          heading: string | null;
        }[];
      } | null;
    };
  }[];
}

/** The conversation `conversation`, as its read says it. */
async function read(
  request: APIRequestContext,
  conversation: string,
): Promise<Read> {
  const response = await request.get(`/api/conversations/${conversation}`);
  expect(response.status()).toBe(200);
  return (await response.json()) as Read;
}

test("a question that brings a document is answered from its passages, and so is the next of its branch, until the document is deleted", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);
  // Two sections, a passage each: the question shares its words with the second alone.
  const made = await request.post("/api/documents", {
    data: Buffer.from(
      "# Saddle\n\nThe saddle clamp of the Tern takes five newton metres.\n\n" +
        "# Chain\n\nOil the chain of the Tern every month with a dry lubricant.\n",
    ),
    headers: sent("Velora Tern care.md"),
  });
  expect(made.status()).toBe(201);
  const document = (await made.json()) as { id: string };
  expect(await readingOf(request, document.id)).toEqual({
    state: "ready",
    failed_for: null,
  });
  const conversation = randomUUID();
  // The document's outline, its headings in the order of their passages, then both
  // passages, found by their vectors: the one that shares the question's words, found
  // by them too, first.
  const shown =
    '<outline document="Velora Tern care.md" passages="2">\n' +
    "Saddle\n" +
    "Chain\n" +
    "</outline>\n\n" +
    '<passage number="1" document="Velora Tern care.md" under="Chain">\n' +
    "> Oil the chain of the Tern every month with a dry lubricant.\n" +
    "</passage>\n\n" +
    '<passage number="2" document="Velora Tern care.md" under="Saddle">\n' +
    "> The saddle clamp of the Tern takes five newton metres.\n" +
    "</passage>";

  // The fake echoes what it was shown last: the outline, a blank line, the blocks, a
  // blank line, the question.
  const first = await asked(
    request,
    conversation,
    "How often must I oil my chain?",
    { documents: [document.id] },
  );
  expect(first.said).toBe(`Echo: ${shown}\n\nHow often must I oil my chain?`);

  // The read says the document under the question that brought it, and where the
  // answer's first passage is from: the section that shares the question's words.
  const before = await read(request, conversation);
  expect(
    before.messages.map((message) =>
      message.metadata.documents.map(({ id, name }) => ({ id, name })),
    ),
  ).toEqual([[{ id: document.id, name: "Velora Tern care.md" }], []]);
  expect(before.messages[1]?.metadata.turn?.passages[0]).toEqual({
    number: 1,
    document_id: document.id,
    document_name: "Velora Tern care.md",
    document_kind: "text",
    position: 1,
    page: null,
    heading: "Chain",
  });

  // The next question of its branch brings none, and is shown them too.
  const second = await asked(request, conversation, "And my chain in winter?", {
    after: first.id,
  });
  expect(second.said).toBe(`Echo: ${shown}\n\nAnd my chain in winter?`);

  // Deleted, the document takes its attachments with it: nothing is shown.
  const deleted = await request.delete(`/api/documents/${document.id}`);
  expect(deleted.status()).toBe(204);
  const third = await asked(request, conversation, "And my chain now?", {
    after: second.id,
  });
  expect(third.said).toBe("Echo: And my chain now?");

  // The question brings it no more, and the first answer's record names it still.
  const after = await read(request, conversation);
  expect(after.messages.map((message) => message.metadata.documents)).toEqual([
    [],
    [],
    [],
    [],
    [],
    [],
  ]);
  expect(
    after.messages[1]?.metadata.turn?.passages.map(
      ({ number, document_id, document_name }) => [
        number,
        document_id,
        document_name,
      ],
    ),
  ).toEqual([
    [1, document.id, "Velora Tern care.md"],
    [2, document.id, "Velora Tern care.md"],
  ]);
  expect(after.messages[5]?.metadata.turn?.passages).toEqual([]);
});

test("a document two conversations brought stays when the first is deleted, and goes with the second", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);
  const made = await request.post("/api/documents", {
    data: Buffer.from(
      "# Chain\n\nOil the chain of the Tern every month with a dry lubricant.\n",
    ),
    headers: sent("Velora Tern chain.md"),
  });
  expect(made.status()).toBe(201);
  const document = (await made.json()) as { id: string };
  expect(await readingOf(request, document.id)).toEqual({
    state: "ready",
    failed_for: null,
  });
  const first = randomUUID();
  const second = randomUUID();
  await asked(request, first, "How often must I oil my chain?", {
    documents: [document.id],
  });
  await asked(request, second, "And with which lubricant?", {
    documents: [document.id],
  });

  // The second conversation holds it still.
  expect((await request.delete(`/api/conversations/${first}`)).status()).toBe(
    204,
  );
  expect((await request.get(`/api/documents/${document.id}`)).status()).toBe(
    200,
  );

  // The last that held it takes it along.
  expect((await request.delete(`/api/conversations/${second}`)).status()).toBe(
    204,
  );
  expect((await request.get(`/api/documents/${document.id}`)).status()).toBe(
    404,
  );
  expect(
    ((await (await request.get("/api/documents")).json()) as { documents: [] })
      .documents,
  ).toEqual([]);
});

test("a follow-up that doesn't name its subject is shown the section the question before it named", async ({
  request,
}) => {
  expect((await request.post("/api/session/guest")).status()).toBe(201);
  // Nine sections, a passage each: five models' brakes, in the follow-up's words; the
  // Kestrel's, in none of them, which only the first question names; and three about
  // none of it. The sections of the API's own test of this, SECTIONS in
  // apps/api/tests/test_search.py, whose control shows what the follow-up alone finds.
  const sections: [string, string][] = [
    ["Tern", "Tern brake pads need changing when worn to a millimetre."],
    ["Osprey", "Osprey brake pads need changing when they squeal."],
    ["Merlin", "Merlin brake pads need changing when the wear line shows."],
    ["Harrier", "Harrier brake pads need changing when braking feels soft."],
    ["Falcon", "Falcon brake pads need changing when their grooves are gone."],
    ["Kestrel", "Kestrel: fit new blocks every spring."],
    ["Warranty", "Frames are covered for five years."],
    ["Delivery", "Bikes ship within a week of an order."],
    ["Colours", "Each model comes in red, green or grey."],
  ];
  const made = await request.post("/api/documents", {
    data: Buffer.from(
      sections.map(([heading, text]) => `# ${heading}\n\n${text}\n`).join("\n"),
    ),
    headers: sent("Velora brakes.md"),
  });
  expect(made.status()).toBe(201);
  const document = (await made.json()) as { id: string };
  expect(await readingOf(request, document.id)).toEqual({
    state: "ready",
    failed_for: null,
  });
  const conversation = randomUUID();
  const first = await asked(
    request,
    conversation,
    "Tell me about the Kestrel.",
    { documents: [document.id] },
  );

  // Searched by its own words alone, the follow-up would be shown the five sections
  // that share them and, by the fake's vectors, one of the three about none of it,
  // each nearer it than the Kestrel's: the Kestrel's shares no word with it. Searched
  // with the question before it too, which names the Kestrel, it is shown that.
  const second = await asked(
    request,
    conversation,
    "When do the brake pads need changing?",
    { after: first.id },
  );
  expect(second.said).toContain(
    '<passage number="6" document="Velora brakes.md" under="Kestrel">\n' +
      "> Kestrel: fit new blocks every spring.\n" +
      "</passage>",
  );
  expect(second.said).toMatch(
    /<\/passage>\n\nWhen do the brake pads need changing\?$/,
  );
});
