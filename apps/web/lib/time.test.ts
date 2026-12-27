import { afterEach, describe, expect, it, vi } from "vitest";

import {
  atTime,
  onDay,
  saidInHours,
  timeLeft,
  timeLeftRoughly,
  timeTaken,
} from "./time";

// The tests' time zone is UTC (vitest.config.mts). Between a time and its "AM" or
// "PM" the browser puts a space that doesn't break, which `\s` matches.
const NOON = new Date("2026-11-10T12:00:00Z"); // a Tuesday

describe("atTime", () => {
  it("says a moment of today by its time alone", () => {
    const later = new Date("2026-11-10T14:30:00Z");

    expect(atTime(later, NOON, "en-US")).toMatch(/^at 2:30\sPM$/);
    expect(atTime(later, NOON, "tr-TR")).toBe("at 14:30");
  });

  it("says a moment of another day with its day", () => {
    const monday = new Date("2026-11-16T00:00:00Z");
    const tonight = new Date("2026-11-11T00:30:00Z");

    expect(atTime(monday, NOON, "en-US")).toMatch(
      /^on Mon, Nov 16, 12:00\sAM$/,
    );
    expect(atTime(monday, NOON, "de-DE")).toBe("on Mon, Nov 16, 00:00");
    // After midnight is another day, however soon it is.
    expect(atTime(tonight, NOON, "en-GB")).toBe("on Wed, Nov 11, 00:30");
  });

  it("uses the words of the page and the clock of the reader", () => {
    const later = new Date("2026-11-12T09:05:00Z");

    // A Turkish reader's day isn't "Per" here: the page around it is in English.
    expect(atTime(later, NOON, "tr-TR")).toBe("on Thu, Nov 12, 09:05");
  });
});

describe("onDay", () => {
  it("says a moment of today by its time, in the reader's hours", () => {
    const earlier = new Date("2026-11-10T09:05:00Z");

    expect(onDay(earlier, NOON, "en-US")).toMatch(/^today at 9:05\sAM$/);
    expect(onDay(earlier, NOON, "tr-TR")).toBe("today at 09:05");
    expect(onDay(new Date("2026-11-10T14:30:00Z"), NOON, "de-DE")).toBe(
      "today at 14:30",
    );
  });

  it("says a moment of another day by its day and year, without its time", () => {
    // After midnight is another day, however soon it is.
    expect(onDay(new Date("2026-11-11T00:30:00Z"), NOON, "en-US")).toBe(
      "on Nov 11, 2026",
    );
    expect(onDay(new Date("2026-11-09T23:59:00Z"), NOON, "de-DE")).toBe(
      "on Nov 9, 2026",
    );
    // A day of another year says which.
    expect(onDay(new Date("2025-03-02T08:00:00Z"), NOON, "tr-TR")).toBe(
      "on Mar 2, 2025",
    );
  });
});

// What is kept is the module's, for as long as this file runs: each test here names a
// language that no other test does, whose hours nothing has asked for yet.
describe("the formatters", () => {
  const LATER = new Date("2026-11-10T16:30:00Z");
  const TOMORROW = new Date("2026-11-11T09:05:00Z");

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("are made once, however many times are said", () => {
    const made = vi.spyOn(Intl, "DateTimeFormat");
    const say = () => [
      atTime(LATER, NOON, "fr-FR"),
      atTime(TOMORROW, NOON, "fr-FR"),
      onDay(TOMORROW, NOON, "fr-FR"),
    ];
    const first = say();
    expect(first).toEqual([
      "at 16:30",
      "on Wed, Nov 11, 09:05",
      "on Nov 11, 2026",
    ]);
    // The control: one that is made is counted.
    expect(made).toHaveBeenCalled();
    made.mockClear();

    for (let time = 0; time < 200; time += 1) {
      expect(say()).toEqual(first);
    }

    expect(made).not.toHaveBeenCalled();
  });

  it("are made anew when the browser's time zone is another", () => {
    const say = () => [
      atTime(NOON, NOON, "es-ES"),
      atTime(LATER, NOON, "es-ES"),
      onDay(LATER, NOON, "es-ES"),
    ];
    const inUtc = ["at 12:00", "at 16:30", "today at 16:30"];
    expect(say()).toEqual(inUtc);
    // Kept from here on, for another day too.
    expect(atTime(TOMORROW, NOON, "es-ES")).toBe("on Wed, Nov 11, 09:05");
    expect(onDay(TOMORROW, NOON, "es-ES")).toBe("on Nov 11, 2026");

    vi.stubEnv("TZ", "Asia/Tokyo");
    // The control: the zone is Tokyo's now, nine hours ahead.
    expect(NOON.getTimezoneOffset()).toBe(-9 * 60);

    // Half past four in the afternoon is after midnight there: another day.
    expect(say()).toEqual([
      "at 21:00",
      "on Wed, Nov 11, 01:30",
      "on Nov 11, 2026",
    ]);

    vi.unstubAllEnvs();
    expect(say()).toEqual(inUtc);
  });
});

describe("timeLeft", () => {
  const SECOND = 1000;
  const MINUTE = 60 * SECOND;
  const HOUR = 60 * MINUTE;
  const DAY = 24 * HOUR;

  it.each([
    [1, "1 second"],
    [SECOND, "1 second"],
    [SECOND + 1, "2 seconds"],
    [59 * SECOND, "59 seconds"],
    [MINUTE, "1 minute"],
    [MINUTE + 1, "2 minutes"],
    [59 * MINUTE, "59 minutes"],
    [59 * MINUTE + 1, "1 hour"],
    [HOUR + MINUTE, "1 hour 1 minute"],
    [5 * HOUR, "5 hours"],
    [5 * HOUR - 1, "5 hours"],
    [5 * HOUR - MINUTE, "4 hours 59 minutes"],
    [47 * HOUR + 30 * MINUTE, "47 hours 30 minutes"],
    [48 * HOUR, "2 days"],
    [5 * DAY + 7 * HOUR, "5 days 7 hours"],
    [5 * DAY + 6 * HOUR + 1, "5 days 7 hours"],
  ])("says %d ms as %s", (ms, words) => {
    expect(timeLeft(ms)).toBe(words);
  });

  it("never says that no time is left", () => {
    expect(timeLeft(0)).toBe("1 second");
    expect(timeLeft(-5000)).toBe("1 second");
  });
});

describe("saidInHours", () => {
  const SECOND = 1000;
  const MINUTE = 60 * SECOND;
  const HOUR = 60 * MINUTE;

  it.each([
    [0, false],
    [59 * SECOND, false],
    [MINUTE, false],
    [59 * MINUTE, false],
    // Rounded up as `timeLeft` rounds it: "1 hour".
    [59 * MINUTE + 1, true],
    [59 * MINUTE + SECOND, true],
    [HOUR, true],
    [5 * HOUR - MINUTE, true],
    [48 * HOUR, true],
  ])("says of %d ms whether it is said in hours: %s", (ms, inHours) => {
    expect(saidInHours(ms)).toBe(inHours);
    // What `timeLeft` says, by its words.
    expect(/hour|day/.test(timeLeft(ms))).toBe(inHours);
  });
});

describe("timeLeftRoughly", () => {
  const SECOND = 1000;
  const MINUTE = 60 * SECOND;
  const HOUR = 60 * MINUTE;
  const DAY = 24 * HOUR;

  it.each([
    // Where `timeLeft` says seconds.
    [SECOND, "under a minute"],
    [59 * SECOND, "under a minute"],
    // From a minute on, what `timeLeft` says, rounded up as it rounds: a millisecond
    // past 59 seconds is a minute to it.
    [59 * SECOND + 1, "about 1 minute"],
    [MINUTE, "about 1 minute"],
    [MINUTE + SECOND, "about 2 minutes"],
    [59 * MINUTE + SECOND, "about 1 hour"],
    [HOUR, "about 1 hour"],
    [90 * MINUTE, "about 1 hour 30 minutes"],
    // The longest wait a provider may name that is kept as it was named.
    [DAY, "about 24 hours"],
  ])("says %d ms as %s", (ms, words) => {
    expect(timeLeftRoughly(ms)).toBe(words);
  });

  it("says a wait that is over, or less than a second, as under a minute", () => {
    expect(timeLeftRoughly(0)).toBe("under a minute");
    expect(timeLeftRoughly(1)).toBe("under a minute");
  });
});

describe("timeTaken", () => {
  it.each([
    // Under a second: milliseconds, to the nearest ten, and never none.
    [0, "10 ms"],
    [4, "10 ms"],
    [15, "20 ms"],
    [244, "240 ms"],
    [994, "990 ms"],
    // From a second to under ten: with one decimal.
    [995, "1.0 s"],
    [1000, "1.0 s"],
    [1234, "1.2 s"],
    [9949, "9.9 s"],
    // From ten seconds to under a minute: whole seconds.
    [9950, "10 s"],
    [42_400, "42 s"],
    [59_499, "59 s"],
    // From a minute on: minutes and seconds.
    [59_500, "1 min"],
    [60_000, "1 min"],
    [65_000, "1 min 5 s"],
    [125_400, "2 min 5 s"],
  ])("says %d ms as %s", (ms, words) => {
    expect(timeTaken(ms)).toBe(words);
  });
});
