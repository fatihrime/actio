import { fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { keyboardTo, repeatsAPress } from "./keyboard";

/** An element that can't take the keyboard by itself, on the page, with a button in it
 * and another after it. */
function aPlace(): {
  place: HTMLElement;
  inside: HTMLElement;
  after: HTMLElement;
} {
  const place = document.createElement("main");
  const inside = document.createElement("button");
  const after = document.createElement("button");
  place.append(inside);
  document.body.append(place, after);
  return { place, inside, after };
}

afterEach(() => {
  document.body.replaceChildren();
});

describe("repeatsAPress", () => {
  /** What the function says of a keydown on a new element of `markup`, or on what
   * `inside` finds in it. */
  function saidOf(
    markup: string,
    key: KeyboardEventInit,
    inside?: string,
  ): boolean {
    document.body.innerHTML = markup;
    const element = document.body.firstElementChild;
    const target =
      inside === undefined ? element : element?.querySelector(inside);
    let said = false;
    target?.addEventListener("keydown", (event) => {
      said = repeatsAPress(event as KeyboardEvent);
    });
    target?.dispatchEvent(new KeyboardEvent("keydown", key));
    return said;
  }

  const HELD = { key: "Enter", repeat: true };

  it.each([
    ["a button", "<button>Stop</button>"],
    ["a link", '<a href="/c/1">A conversation</a>'],
    ["a folded line", "<details><summary>3 passages</summary></details>"],
    ["what has a button's role", '<span role="button" tabindex="0">3</span>'],
  ])("says so of the repeat of an Enter on %s", (_, markup) => {
    const inside = markup.startsWith("<details") ? "summary" : undefined;
    expect(saidOf(markup, HELD, inside)).toBe(true);
    // The key's own keydown is the press.
    expect(saidOf(markup, { key: "Enter" }, inside)).toBe(false);
  });

  it("says so of one on what is inside a button or a link, as its icon", () => {
    expect(saidOf("<button><svg><path /></svg></button>", HELD, "path")).toBe(
      true,
    );
  });

  it.each([
    ["in a box of several lines", "<textarea></textarea>", HELD],
    ["in a box of one line", "<input />", HELD],
    ["on the page's body", "<p>Words</p>", HELD],
    [
      "of another key on a button",
      "<button>Stop</button>",
      { key: " ", repeat: true },
    ],
    ["on a link that leads nowhere", "<a>No address</a>", HELD],
  ])("says no of a repeat %s", (_, markup, key) => {
    expect(saidOf(markup, key)).toBe(false);
  });
});

describe("keyboardTo", () => {
  it("puts the keyboard on an element that can't take it otherwise, for as long as it has it", () => {
    const { place, after } = aPlace();
    expect(place).not.toHaveAttribute("tabindex");

    keyboardTo(place);

    expect(place).toHaveFocus();
    expect(place).toHaveAttribute("tabindex", "-1");

    after.focus();

    expect(place).not.toHaveAttribute("tabindex");
  });

  it("takes it away at a press of the pointer inside the element, before the press has its effect", () => {
    const { place, inside } = aPlace();
    keyboardTo(place);
    const seen: (string | null)[] = [];
    // The press as the element's own listener hears it, after the capture phase.
    inside.addEventListener("pointerdown", () => {
      seen.push(place.getAttribute("tabindex"));
    });

    fireEvent.pointerDown(inside);

    expect(seen).toEqual([null]);
    expect(place).not.toHaveAttribute("tabindex");
  });

  it.each([
    {
      until: "the keyboard leaves it",
      then: ({ after }: ReturnType<typeof aPlace>) => {
        after.focus();
      },
    },
    {
      until: "a press of the pointer inside it",
      then: ({ inside }: ReturnType<typeof aPlace>) => {
        fireEvent.pointerDown(inside);
      },
    },
  ])(
    "leaves it on the element when the window itself loses the keyboard, until $until",
    ({ then }) => {
      const its = aPlace();
      const { place } = its;
      keyboardTo(place);
      // Another window comes in front: the browser tells the element, which has the
      // keyboard again once this one is back.
      const windowHas = vi.spyOn(document, "hasFocus").mockReturnValue(false);

      fireEvent.blur(place);

      expect(place).toHaveAttribute("tabindex", "-1");
      expect(place).toHaveFocus();

      windowHas.mockReturnValue(true);
      then(its);

      expect(place).not.toHaveAttribute("tabindex");
    },
  );

  it("listens with one pair at a time, which goes at the first of the two, and comes anew with the next call", () => {
    const { place, after } = aPlace();
    const added = vi.spyOn(place, "addEventListener");
    const removed = vi.spyOn(place, "removeEventListener");

    keyboardTo(place);
    keyboardTo(place);

    expect(added.mock.calls.map(([type]) => type)).toEqual([
      "blur",
      "pointerdown",
    ]);
    expect(place).toHaveFocus();

    fireEvent.pointerDown(place);

    expect(removed.mock.calls.map(([type]) => type)).toEqual([
      "blur",
      "pointerdown",
    ]);
    // Gone: the keyboard leaving afterwards takes nothing away a second time.
    after.focus();
    expect(removed).toHaveBeenCalledTimes(2);

    keyboardTo(place);

    expect(added).toHaveBeenCalledTimes(4);
    expect(place).toHaveAttribute("tabindex", "-1");
  });
});
