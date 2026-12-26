// A diagram's drawing holds no link (ADR 0016). The drawings here are written by hand, a
// link at a time: what Mermaid draws of each kind of diagram, only a real browser shows
// (e2e/answers.spec.ts).
import { afterEach, describe, expect, test, vi } from "vitest";

import { withoutLinks } from "./drawings";

const ADDRESS = "https://evil.example/?said=everything";

/** The `a`s in what the browser makes of `markup` where the page sets it. */
function linksOnThePage(markup: string): Element[] {
  const drawing = document.createElement("div");
  drawing.innerHTML = markup;
  return [...drawing.querySelectorAll("a")];
}

describe("a link in a drawing becomes an element that leads nowhere", () => {
  test.each([
    {
      what: "around a node, which it puts in its place",
      drawn: `<svg><g>before</g><a xlink:href="${ADDRESS}" data-look="classic" transform="translate(76, 35)"><rect></rect><text>Press me</text></a><g>after</g></svg>`,
      given: `<svg><g>before</g><g transform="translate(76, 35)"><rect></rect><text>Press me</text></g><g>after</g></svg>`,
    },
    {
      what: "with SVG 2's name for its address",
      drawn: `<svg><a href="${ADDRESS}"><text>Press me</text></a></svg>`,
      given: `<svg><g><text>Press me</text></g></svg>`,
    },
    {
      what: "with a class, a target and a title",
      drawn: `<svg><a class="kanban-ticket-link" xlink:href="${ADDRESS}" target="_blank" title="A tip"><text>K-1</text></a></svg>`,
      given: `<svg><g><text>K-1</text></g></svg>`,
    },
    {
      what: "in a label's HTML",
      drawn: `<svg><foreignObject><p>see <a href="${ADDRESS}" target="_blank" class="link">the <b>words</b></a> here</p></foreignObject></svg>`,
      given: `<svg><foreignObject><p>see <span>the <b>words</b></span> here</p></foreignObject></svg>`,
    },
    {
      what: "in another link",
      drawn: `<svg><a xlink:href="${ADDRESS}" transform="translate(1, 2)"><text>outer</text><a xlink:href="${ADDRESS}" transform="translate(3, 4)"><text>inner</text></a></a></svg>`,
      given: `<svg><g transform="translate(1, 2)"><text>outer</text><g transform="translate(3, 4)"><text>inner</text></g></g></svg>`,
    },
    {
      what: "in a label's HTML, in another link",
      drawn: `<svg><a xlink:href="${ADDRESS}"><foreignObject><p><a>words</a></p></foreignObject></a></svg>`,
      given: `<svg><g><foreignObject><p><span>words</span></p></foreignObject></g></svg>`,
    },
  ])("$what", ({ drawn, given }) => {
    expect(linksOnThePage(drawn)).not.toEqual([]);

    expect(withoutLinks(drawn)).toBe(given);
  });
});

test("a drawing without a link is given back as it was, to the character", () => {
  // Read and written anew, this would be other text: its quotes, its empty element, its
  // ampersand and its tag in capitals.
  const drawn = `<svg viewBox='0 0 9 9'><path d="M0 0"/><text>This & that</text><G>a link</G></svg>`;
  const anew = document.createElement("div");
  anew.innerHTML = drawn;
  expect(anew.innerHTML).not.toBe(drawn);

  expect(withoutLinks(drawn)).toBe(drawn);
});

test("a link that is there only once the drawing was written anew is taken out too", () => {
  // The second link is the text of a style when this is read. Written anew, the second
  // form stands inside the first and is dropped, so that the style is MathML's, whose
  // text is read as markup.
  const drawn = `<svg><a xlink:href="${ADDRESS}"><text>one</text></a></svg><form><math><mtext></form><form><mglyph><style></math><a href="${ADDRESS}">two</a></style></mglyph></form></mtext></math></form>`;
  expect(linksOnThePage(drawn)).toHaveLength(1);

  const given = withoutLinks(drawn);

  expect(linksOnThePage(given)).toEqual([]);
  expect(given).not.toContain("evil.example");
  expect(given).toContain("two");
});

describe("a `noscript` is taken out, in which the page reads a link where none was read", () => {
  // The page runs scripts, so what a `noscript` holds is text to it, up to the first
  // text that ends one, here inside an attribute's value. The drawing is read where no
  // script runs: there the attribute is an attribute, and there is no link to find.
  test.each([
    {
      what: "by itself",
      hidden: `<noscript><p title="</noscript><a href='${ADDRESS}'>two</a>"></p></noscript>`,
    },
    {
      // What a `template` holds is not among its children, where a `noscript` is looked
      // for: so the `template` goes too.
      what: "in a `template`",
      hidden: `<template><noscript><p title="</noscript></template><a href='${ADDRESS}'>two</a>"></p></noscript></template>`,
    },
  ])("$what", ({ hidden }) => {
    const drawn = `<svg><text>one</text><foreignObject>${hidden}</foreignObject></svg>`;
    expect(linksOnThePage(drawn)).toHaveLength(1);

    const given = withoutLinks(drawn);

    expect(given).toBe(
      `<svg><text>one</text><foreignObject></foreignObject></svg>`,
    );
    expect(linksOnThePage(given)).toEqual([]);
  });
});

describe("the drawing is read where it can do nothing, as the page reads it", () => {
  // What a browser makes of the other choices, a simulated page can't show: it fetches
  // nothing, and reads a piece of markup by the newer rules whatever its document's
  // (ADR 0016, revision "a diagram's drawing holds no link", has what three browsers
  // did). So these hold the choices themselves.
  const drawn = `<svg><a xlink:href="${ADDRESS}"><image href="${ADDRESS}"></image></a><foreignObject><a>words</a></foreignObject></svg>`;

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("in documents of its own, each with a doctype as the page has", () => {
    const read = vi.spyOn(DOMParser.prototype, "parseFromString");

    withoutLinks(drawn);

    // Read, and read again once it was written anew.
    const documents = read.mock.results.map(({ value }) => value as Document);
    expect(documents).toHaveLength(2);
    expect(document.compatMode).toBe("CSS1Compat");
    for (const one of documents) {
      expect(one).not.toBe(document);
      expect(one.compatMode).toBe(document.compatMode);
    }
  });

  test("with no element of the page's own document, into which what a link held would move", () => {
    const made = [
      vi.spyOn(document, "createElement"),
      vi.spyOn(document, "createElementNS"),
    ];

    const given = withoutLinks(drawn);

    expect(given).toBe(
      `<svg><g><image href="${ADDRESS}"></image></g><foreignObject><span>words</span></foreignObject></svg>`,
    );
    for (const one of made) {
      expect(one).not.toHaveBeenCalled();
    }
  });
});
