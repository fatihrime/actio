import { describe, expect, it } from "vitest";

import { roomLeft } from "./instructions";

describe("roomLeft", () => {
  it.each([
    [0, "2,000 characters left"],
    [1, "1,999 characters left"],
    [1_998, "2 characters left"],
    [1_999, "1 character left"],
    [2_000, "No characters left"],
    [2_001, "1 character too many"],
    [2_012, "12 characters too many"],
    [5_000, "3,000 characters too many"],
  ])("says of a text of %i characters: %s", (length, words) => {
    expect(roomLeft("a".repeat(length))).toBe(words);
  });

  it("counts characters as the API does, not as JavaScript stores them", () => {
    // One to the API, and two to `length`.
    expect("😀").toHaveLength(2);
    expect(roomLeft("😀")).toBe("1,999 characters left");
    expect(roomLeft("😀".repeat(2_001))).toBe("1 character too many");
    // An emoji made of several, a family of three, is as many, with what joins them.
    expect(roomLeft("👨‍👩‍👧")).toBe("1,995 characters left");
  });

  it("counts the white space at the ends", () => {
    expect(roomLeft("  a\n")).toBe("1,996 characters left");
  });
});
