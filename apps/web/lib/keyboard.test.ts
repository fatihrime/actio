import { fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { keyboardTo } from "./keyboard";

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
