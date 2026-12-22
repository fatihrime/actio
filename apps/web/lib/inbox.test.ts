import { describe, expect, it } from "vitest";

import { askedChat, inboxLine } from "@/tests/fake-api";

import { ANSWER_MAX, answerProblem, keysOf, whoHas, wroteSince } from "./inbox";

const EARLIER = "2026-11-10T11:58:00Z";
const BETWEEN = "2026-11-10T11:59:00Z";
const THEN = "2026-11-10T12:00:00Z";
const LATER = "2026-11-10T12:00:00.250000Z";

describe("whoHas", () => {
  it("says who has a chat by when it was taken and whether by you", () => {
    expect(whoHas(askedChat())).toBe("nobody");
    expect(whoHas(askedChat({ taken_at: THEN, taken_by_you: true }))).toBe(
      "you",
    );
    expect(whoHas(askedChat({ taken_at: THEN }))).toBe("another");
  });
});

describe("answerProblem", () => {
  it("asks for some text", () => {
    expect(answerProblem("")).toBe("Write an answer.");
    expect(answerProblem(" \n\t ")).toBe("Write an answer.");
    expect(answerProblem("Yes.")).toBeNull();
  });

  it("counts as the API does, without the white space at the ends", () => {
    expect(answerProblem("a".repeat(ANSWER_MAX))).toBeNull();
    expect(answerProblem(`  ${"a".repeat(ANSWER_MAX)}\n`)).toBeNull();
    expect(answerProblem("a".repeat(ANSWER_MAX + 1))).toBe(
      "An answer has 4,096 characters at the most, and an emoji counts as two or more. This one has 4,097.",
    );
    // An emoji is two UTF-16 code units: 2,048 of them fit, and one more doesn't.
    expect(answerProblem("🚲".repeat(ANSWER_MAX / 2))).toBeNull();
    expect(answerProblem("🚲".repeat(ANSWER_MAX / 2 + 1))).toBe(
      "An answer has 4,096 characters at the most, and an emoji counts as two or more. This one has 4,098.",
    );
  });
});

describe("wroteSince", () => {
  const shown = [
    inboxLine("person", "Can I talk to a person?", EARLIER),
    inboxLine("staff", "Good morning.", THEN),
  ];

  it("finds a line of the person's that came after those that were shown", () => {
    expect(wroteSince(shown, shown)).toBe(false);
    expect(
      wroteSince(shown, [...shown, inboxLine("person", "Hello!", LATER)]),
    ).toBe(true);
  });

  it("finds one that was kept late, and stands before the newest that was shown", () => {
    const [asked, answered] = shown;
    if (asked === undefined || answered === undefined) {
      throw new Error("two lines");
    }
    expect(
      wroteSince(shown, [
        asked,
        inboxLine("person", "It is urgent!", BETWEEN),
        answered,
      ]),
    ).toBe(true);
  });

  it("passes over what the installation's own side wrote since, wherever it stands", () => {
    const [asked, answered] = shown;
    if (asked === undefined || answered === undefined) {
      throw new Error("two lines");
    }
    expect(
      wroteSince(shown, [
        asked,
        inboxLine("assistant", "Hello! How can I help?", BETWEEN),
        answered,
        inboxLine("staff", "Which bike is it?", LATER),
      ]),
    ).toBe(false);
  });

  it("finds nothing where the oldest of the API's 200 lines went for a new one of the staff's", () => {
    const full = Array.from({ length: 200 }, (_, count) =>
      inboxLine(
        count % 2 === 0 ? "person" : "staff",
        `Line ${String(count)}`,
        new Date(Date.parse(EARLIER) + count * 100).toISOString(),
      ),
    );
    const slid = [...full.slice(1), inboxLine("staff", "Good morning.", LATER)];

    expect(wroteSince(full, slid)).toBe(false);
    // And one of the person's in the staff's place is found.
    expect(
      wroteSince(full, [
        ...full.slice(1),
        inboxLine("person", "Hello!", LATER),
      ]),
    ).toBe(true);
  });

  it("tells two lines of one moment apart, and finds the second", () => {
    const one = inboxLine("person", "Hello?", THEN);
    const two = inboxLine("person", "Anyone?", THEN);

    expect(wroteSince([one], [one, two])).toBe(true);
    expect(wroteSince([one, two], [one, two])).toBe(false);
    // The first of the two gone, as the oldest line said: the second is no news.
    expect(wroteSince([one, two], [two])).toBe(false);
  });

  it("finds any line of the person's where none was shown", () => {
    expect(wroteSince([], [])).toBe(false);
    expect(wroteSince([], [inboxLine("person", "Hello!", EARLIER)])).toBe(true);
  });
});

describe("keysOf", () => {
  it("gives each line a key of its own, two of one moment and side too", () => {
    const keys = keysOf([
      inboxLine("person", "Hello?", THEN),
      inboxLine("person", "Anyone?", THEN),
      inboxLine("staff", "Good morning.", THEN),
      inboxLine("person", "Hello?", LATER),
    ]);

    expect(new Set(keys).size).toBe(4);
  });

  it("gives a line the same key once the oldest is no longer said", () => {
    const lines = [
      inboxLine("person", "Can I talk to a person?", EARLIER),
      inboxLine("staff", "Good morning.", THEN),
      inboxLine("person", "Hello!", LATER),
    ];

    expect(keysOf(lines.slice(1))).toEqual(keysOf(lines).slice(1));
  });
});
