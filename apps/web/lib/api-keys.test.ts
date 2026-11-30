import { describe, expect, it } from "vitest";

import { spentInWords } from "./api-keys";

describe("spentInWords", () => {
  it("says nothing spent of a key that has no request counted", () => {
    expect(spentInWords({ credits: 0, requests: 0 })).toBe("Spent nothing");
  });

  it("says the requests that a model answered for nothing, one and more", () => {
    expect(spentInWords({ credits: 0, requests: 1 })).toBe(
      "Spent nothing in 1 answered request",
    );
    expect(spentInWords({ credits: 0, requests: 3 })).toBe(
      "Spent nothing in 3 answered requests",
    );
  });

  it("says the credits and the requests, each one and more", () => {
    expect(spentInWords({ credits: 1, requests: 1 })).toBe(
      "Spent 1 credit in 1 answered request",
    );
    expect(spentInWords({ credits: 1, requests: 2 })).toBe(
      "Spent 1 credit in 2 answered requests",
    );
    expect(spentInWords({ credits: 9, requests: 1 })).toBe(
      "Spent 9 credits in 1 answered request",
    );
    expect(spentInWords({ credits: 9, requests: 2 })).toBe(
      "Spent 9 credits in 2 answered requests",
    );
  });

  it("groups the thousands, as the page writes a whole number", () => {
    expect(spentInWords({ credits: 1_234_567, requests: 1_234 })).toBe(
      "Spent 1,234,567 credits in 1,234 answered requests",
    );
    expect(spentInWords({ credits: 0, requests: 12_345 })).toBe(
      "Spent nothing in 12,345 answered requests",
    );
  });
});
