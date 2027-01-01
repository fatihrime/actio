// What the page writes on what an answer is drawn as, where the markdown library can't bring
// about the case: the rest is components/chat/markdown.test.tsx's, which reads the page.
import { describe, expect, it } from "vitest";

import { formulaNames } from "./markdown";

type Drawn = Parameters<typeof formulaNames>[0];

/** A link whose words are a formula as KaTeX draws it, with `beside` what it drew. */
function aLink(...beside: Drawn[]): Drawn {
  return {
    type: "root",
    children: [
      {
        type: "element",
        tagName: "a",
        children: [
          {
            type: "element",
            tagName: "math",
            children: [
              { type: "element", tagName: "mi", children: [] },
              ...beside,
            ],
          },
        ],
      },
    ],
  };
}

function annotation(encoding: string): Drawn {
  return {
    type: "element",
    tagName: "annotation",
    properties: { encoding },
    children: [{ type: "text", value: "x" }],
  };
}

describe("formulaNames", () => {
  it("names a formula in a link by what KaTeX says was written", () => {
    const tree = aLink(annotation("application/x-tex"));

    formulaNames(tree);

    expect(tree.children?.[0]?.children?.[0]?.properties).toEqual({
      ariaLabel: "x",
    });
  });

  it.each([
    ["nothing beside it", []],
    ["an annotation of another kind", [annotation("application/mathml")]],
  ])("leaves one with %s as it is", (_, beside) => {
    const tree = aLink(...beside);

    formulaNames(tree);

    expect(tree).toEqual(aLink(...beside));
  });
});
