// A document uploaded and kept, through the whole stack (ADR 0055): the file is the
// request's body, and its name a header, `Document-Name`, percent-encoded as UTF-8, as a
// page's encodeURIComponent writes it. The proxy takes the body up to 10 MB at the
// upload's path alone, where every other path takes 2 MB (turns.spec.ts and
// gateway.spec.ts hold that), and refuses past it in the API's own words, before any of
// it reaches the API. Then the stack's worker reads it, in a process of its own, and the
// document says so (ADR 0056): `embedding`, while the fake model embeds its passages, a
// batch a job, then `ready` (ADR 0057); or `failed` and why. Asked as a program would,
// with this test's own guest session: no page reads documents yet. What each route
// answers, case by case, is the API's tests' (apps/api/tests/test_documents_api.py), how
// a file is read theirs too (test_reading.py), and what the proxy answers, spelling by
// spelling, deploy/tests/test_proxy.py's.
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
