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
import { expect, it } from "vitest";

import type { ModelTitle } from "@/lib/api/client";

import { models, titlesOf } from "../fake-api";
import { recorded } from "../recorded";

it("the recorded conversation names the models as the fake API's own list does", () => {
  const conversation = JSON.parse(recorded("conversation.json")) as {
    models: ModelTitle[];
  };

  // By their ids and their titles, in the list's order.
  expect(conversation.models).toEqual(titlesOf(models()));
});
