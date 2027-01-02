// Where a model runs, in words (lib/chat/where.ts): the rule, apart from the page. What the
// menu does with it is in components/chat/model-picker.test.tsx, and what the empty
// conversation does in components/chat/chat-app.test.tsx.
import { describe, expect, it } from "vitest";

import type { Model } from "@/lib/api/client";
import { freeModel, model, secondModel } from "@/tests/fake-api";

import { answeredWhere, whereInShort, whereItRuns } from "./where";

/** A model whose server is outside the installation. */
const cloud = (changes: Partial<Model> = {}) =>
  model({
    id: "cloud",
    title: "GPT-OSS 120B (Groq)",
    outside: true,
    ...changes,
  });

describe("whereItRuns", () => {
  it("says outside of a model whose own server is, whatever stands in for it", () => {
    expect(whereItRuns(cloud(), [cloud(), freeModel()])).toBe("outside");
    const stoodInFor = cloud({ then: ["local"] });
    expect(whereItRuns(stoodInFor, [stoodInFor, freeModel()])).toBe("outside");
  });

  it("says outside at times of one here that a model outside is asked in the place of, whichever of its stand-ins that is", () => {
    const first = model({ then: ["cloud", "local"] });
    const last = model({ then: ["local", "cloud"] });
    const others = [freeModel(), cloud()];

    expect(whereItRuns(first, [first, ...others])).toBe("outside at times");
    expect(whereItRuns(last, [last, ...others])).toBe("outside at times");
  });

  it("says here of one that no model outside is asked in the place of, though the list has one", () => {
    const alone = model();
    const stoodInFor = model({ then: ["local"] });

    expect(whereItRuns(alone, [alone, freeModel(), cloud()])).toBe("here");
    expect(whereItRuns(stoodInFor, [stoodInFor, freeModel(), cloud()])).toBe(
      "here",
    );
  });

  it("counts a stand-in that the list doesn't have for nothing", () => {
    const stoodInFor = model({ then: ["cloud"] });

    expect(whereItRuns(stoodInFor, [stoodInFor, freeModel()])).toBe("here");
    expect(whereItRuns(stoodInFor, [])).toBe("here");
  });

  it("doesn't follow a stand-in's own stand-ins, which the API doesn't ask", () => {
    const stoodInFor = model({ then: ["second"] });
    const second = secondModel({ then: ["cloud"] });
    const listed = [stoodInFor, second, cloud()];

    expect(whereItRuns(stoodInFor, listed)).toBe("here");
    // The control: a question to the stand-in itself may leave.
    expect(whereItRuns(second, listed)).toBe("outside at times");
  });
});

describe("the words for where a model runs", () => {
  const here = model();
  const atTimes = model({ then: ["cloud"] });
  const listed = [here, cloud()];

  it("are a line of the menu where a question leaves the installation, and none where it doesn't", () => {
    expect(whereInShort(cloud(), listed)).toBe(
      "Runs outside this installation",
    );
    expect(whereInShort(atTimes, listed)).toBe(
      "A model outside this installation answers when it can't",
    );
    expect(whereInShort(here, listed)).toBeNull();
  });

  it("are a sentence of the empty conversation's in each case", () => {
    expect(answeredWhere(here, listed)).toBe(
      "Answered by Qwen 3.5 4B, which runs on this installation.",
    );
    expect(answeredWhere(cloud(), listed)).toBe(
      "Answered by GPT-OSS 120B (Groq), which runs outside this installation: what you write is sent to its server.",
    );
    expect(answeredWhere(atTimes, listed)).toBe(
      "Answered by Qwen 3.5 4B, which runs on this installation, or by a model outside it when this one can't answer.",
    );
  });
});
