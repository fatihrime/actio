// A document uploaded and kept, through the whole stack (ADR 0055): the file is the
// request's body, and its name a header, `Document-Name`, percent-encoded as UTF-8, as a
// page's encodeURIComponent writes it. The proxy takes the body up to 10 MB at the
// upload's path alone, where every other path takes 2 MB (turns.spec.ts and
// gateway.spec.ts hold that), and refuses past it in the API's own words, before any of
// it reaches the API. Asked as a program would, with this test's own guest session: no
// page reads documents yet. What each route answers, case by case, is the API's tests'
// (apps/api/tests/test_documents_api.py), and what the proxy answers, spelling by
// spelling, deploy/tests/test_proxy.py's.
import { expect, test } from "./chat";

/** The headers of an upload of a file called `name`. */
function sent(name: string): Record<string, string> {
  return {
    "Content-Type": "application/octet-stream",
    "Document-Name": encodeURIComponent(name),
  };
}

/** A file of `length` bytes that begins as a PDF does: all that its kind is told by. */
function aPdf(length: number): Buffer {
  const header = Buffer.from("%PDF-1.7\n% Velora Cycles: the owner's manual\n");
  return Buffer.concat([header, Buffer.alloc(length - header.length, 0x20)]);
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
  });

  const listed = await request.get("/api/documents");
  expect(await listed.json()).toEqual({
    documents: [document],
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
