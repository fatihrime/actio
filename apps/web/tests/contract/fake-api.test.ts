// What the component tests' fake API says of its own accord, held against what the API
// was recorded saying.
//
// The fake API's bodies are typed by the generated types, so a member that is missing
// or of another kind fails the compiler. What it says in them is test data, and the
// tests that rely on a value hold it themselves. But one thing is said twice: the
// recorded read of a conversation names the models on offer, and the component tests
// serve that file beside the fake API's own list of models. If the two named one model
// by two titles, a stored answer's line would name its model by one, and by the other
// once the list is read, and no test would have asked for that.
//
// And what the fake API answers every page about the documents, unless a test says
// otherwise, holds the API's description to its members, and to the largest file the
// upload's description says: a page that read a file's length against another number
// than the API's would pass its tests and be refused.
import { readFileSync } from "node:fs";

import { expect, it } from "vitest";

import type { ModelTitle } from "@/lib/api/client";

import { documentList, models, titlesOf, uploaded } from "../fake-api";
import { API_DESCRIPTION, recorded } from "../recorded";

/** A schema of the API's description, as far as these tests read it. */
interface Schema {
  properties: Record<string, { enum?: string[] }>;
  required?: string[];
}

interface Description {
  paths: Record<
    string,
    Record<string, { requestBody?: { description?: string } }>
  >;
  components: { schemas: Record<string, Schema> };
}

function description(): Description {
  return JSON.parse(readFileSync(API_DESCRIPTION, "utf8")) as Description;
}

it("the recorded conversation names the models as the fake API's own list does", () => {
  const conversation = JSON.parse(recorded("conversation.json")) as {
    models: ModelTitle[];
  };

  // By their ids and their titles, in the list's order.
  expect(conversation.models).toEqual(titlesOf(models()));
});

it("the documents the fake API lists have the members the API's description gives them, every one of them", () => {
  const { schemas } = description().components;
  const list = schemas.DocumentList;
  const document = schemas.DocumentOut;

  expect(Object.keys(documentList()).sort()).toEqual(
    Object.keys(list?.properties ?? {}).sort(),
  );
  expect([...(list?.required ?? [])].sort()).toEqual(
    Object.keys(list?.properties ?? {}).sort(),
  );
  const made = uploaded("01900000-0000-7000-8000-0000000000d1", "Velora.md");
  expect(Object.keys(made).sort()).toEqual(
    Object.keys(document?.properties ?? {}).sort(),
  );
  expect(document?.properties.state?.enum).toContain(made.state);
  expect(document?.properties.kind?.enum).toContain(made.kind);
});

it("the largest file the fake API says is taken is the one the upload's description says", () => {
  const upload =
    description().paths["/api/documents"]?.post?.requestBody?.description ?? "";
  const said = /of at most (\d+) MB/.exec(upload);

  expect(said).not.toBeNull();
  // Megabytes as the proxy and the API count them: a million bytes.
  expect(documentList().bytes_at_most).toBe(Number(said?.[1]) * 1_000_000);
});
