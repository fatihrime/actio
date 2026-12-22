// The timers a test moves by hand (`timersByHand` in ./clock.ts): which waits they take
// over, which they leave to themselves, and that the browser's own are back afterwards.
// The tests of the picker and of the inbox stand on them.
import { getConfig } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { SECOND, timersByHand, timersPass } from "./clock";

/** The browser's own timer, as it is before any test takes the timers over. */
const byItself = globalThis.setTimeout;

/** A moment of real time: long enough for a wait that runs by itself to come. */
function aMoment(): Promise<void> {
  return new Promise((over) => {
    byItself(over, 50);
  });
}

/** A wait of `ms` as the page would plan it now, and whether it has come. */
function waitOf(ms: number): {
  come: boolean;
  wait: ReturnType<typeof setTimeout>;
} {
  const planned = {
    come: false,
    wait: setTimeout(() => {
      planned.come = true;
    }, ms),
  };
  return planned;
}

it("moves a wait of a second or longer by hand alone, to the millisecond", async () => {
  timersByHand();
  const read = waitOf(5 * SECOND);
  const second = waitOf(SECOND);

  await aMoment();
  expect([read.come, second.come]).toEqual([false, false]);

  await timersPass(SECOND - 1);
  expect(second.come).toBe(false);
  await timersPass(1);
  expect([read.come, second.come]).toEqual([false, true]);

  await timersPass(4 * SECOND);
  expect(read.come).toBe(true);
});

it("leaves a shorter wait to itself, which no move of the hand brings sooner", async () => {
  timersByHand();
  const short = waitOf(SECOND - 1);

  await timersPass(10 * SECOND);
  expect(short.come).toBe(false);
  clearTimeout(short.wait);

  const soon = waitOf(10);
  await aMoment();
  expect(soon.come).toBe(true);
});

it("leaves a wait that is no number to itself, as a browser takes it for none", async () => {
  // SWR hands its timer the event of a window's return as its wait. Node, whose timer
  // this is, says so in a warning, which is kept off the tests' output here.
  const warned = vi
    .spyOn(process, "emitWarning")
    .mockImplementation(() => undefined);
  timersByHand();
  const event = waitOf(new Event("focus") as unknown as number);
  const none = waitOf(Number.NaN);

  await aMoment();

  expect([event.come, none.come]).toEqual([true, true]);
  warned.mockRestore();
});

it("leaves the longest a look may take to itself, whoever plans it", async () => {
  timersByHand();
  const look = waitOf(getConfig().asyncUtilTimeout);

  // Far past it by hand, and not by the clock: it hasn't come.
  await timersPass(10 * SECOND);

  expect(look.come).toBe(false);
  clearTimeout(look.wait);
});

it("gives up a wait that was called off, by hand or by itself", async () => {
  timersByHand();
  const read = waitOf(5 * SECOND);
  const soon = waitOf(10);

  clearTimeout(read.wait);
  clearTimeout(soon.wait);
  await timersPass(10 * SECOND);
  await aMoment();

  expect([read.come, soon.come]).toEqual([false, false]);
});

it("has the browser's own timers back once a test is over", () => {
  timersByHand();
  expect(globalThis.setTimeout).not.toBe(byItself);

  vi.useRealTimers(); // as tests/setup.ts does after every test

  expect(globalThis.setTimeout).toBe(byItself);
});
