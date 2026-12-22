// The browser's clock, for a test that shows a time of day or waits for a moment, and its
// timers, for one that waits for what the page plans by them.
import { act, getConfig } from "@testing-library/react";
import { vi } from "vitest";

/** The moment the recorded turns happened at, and the fake API's answers are dated:
 * a Tuesday, at noon in the tests' time zone (UTC, see vitest.config.mts). */
export const NOON = "2026-11-10T12:00:00Z";

export interface Clock {
  /** Move the clock on by so many milliseconds. */
  advance: (ms: number) => void;
}

/** Set the clock for the running test. Only what the page reads off the clock
 * changes: timers run as ever, in real time, so the page is still driven as a person
 * would drive it. A page that waits for a moment notices that the clock was moved
 * when it next looks, which is after a second at most. */
export function clockAt(moment: string = NOON): Clock {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(moment));
  return {
    advance: (ms) => {
      vi.setSystemTime(Date.now() + ms);
    },
  };
}

/** From now on, the page's waits of a second or longer (`setTimeout`) are the test's to
 * move, by `timersPass` alone: for a wait the page plans by a timer and by no clock, as
 * SWR plans the reads of the models and of the inbox every five seconds. Before the page
 * is opened, so that whatever it plans, it plans by them. The clock is as ever.
 *
 * No real time moves them, so what a test says of them holds on a machine of any speed.
 * The shorter waits run by themselves, as ever: Testing Library waits for one of its own
 * at the end of every look, and the person it drives for one between two keys, and
 * neither would come back otherwise. So does a wait of exactly the longest a look may take
 * (`asyncUtilTimeout`, 3 seconds, tests/setup.ts), by which a look that finds nothing says
 * so: whoever plans it, so the page's own of that length too, as the longest an answer
 * waits for the code that shows it (`RENDERER_WAIT_MS`), which no test moves by these.
 *
 * And a look that is given another limit of its own, of a second or longer, never comes to
 * it by itself: one that finds nothing then runs into the longest a test may take, and
 * says nothing of what it looked for. So a look is given none here. */
export function timersByHand(): void {
  const byThemselves = {
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
  };
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const byHand = {
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
  };
  const { asyncUtilTimeout } = getConfig();
  const moved = new Set<unknown>();
  // Put over the stand-ins that Vitest put there, and gone with them after the test
  // (`vi.useRealTimers`, tests/setup.ts), which puts the browser's own back.
  globalThis.setTimeout = ((
    does: (...given: unknown[]) => void,
    ms = 0,
    ...given: unknown[]
  ) => {
    // Not "under a second": a wait that is no number is none, as a browser takes it, and
    // SWR hands its timer the event of a window's return as its wait.
    if (!(ms >= SECOND) || ms === asyncUtilTimeout) {
      return byThemselves.setTimeout(does, ms, ...given);
    }
    const wait = byHand.setTimeout(does, ms, ...given);
    moved.add(wait);
    return wait;
  }) as typeof setTimeout;
  globalThis.clearTimeout = (wait) => {
    (moved.has(wait) ? byHand : byThemselves).clearTimeout(wait);
  };
}

/** Move those waits on by so many milliseconds, and give the page what that brings. */
export async function timersPass(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

export const SECOND = 1000;
export const MINUTE = 60 * SECOND;
export const HOUR = 60 * MINUTE;
