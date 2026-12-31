// How a component test starts: the whole app, at an address, in a browser with
// nothing remembered, and a person in front of it.
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserEvent } from "@testing-library/user-event";
import { Profiler, StrictMode, Suspense } from "react";
import type { ReactElement } from "react";
import { SWRConfig } from "swr";
import { vi } from "vitest";

import { ChatApp } from "@/components/chat/chat-app";
import { FRAME_SCRIPT } from "@/lib/frame";
import { WIDE } from "@/lib/media";

/** The whole app, as each of its pages shows it, with a cache of its own: what one
 * test read from the API isn't the next one's. */
export function app(): ReactElement {
  return (
    <SWRConfig value={{ provider: () => new Map() }}>
      <ChatApp />
    </SWRConfig>
  );
}

/** What stands in the page's place when something on it waits outside a transition,
 * under `open(path, { suspense: true })`. */
export const SUSPENDED = "The page is waiting.";

/** Open the app at `path`, and hand back the person who uses it. Set up the fake API
 * first (./fake-api.ts): the page asks it at once.
 *
 * `strict` renders it in React's StrictMode, as Next.js does in development
 * (`make dev`): each component's effects are run, undone and run again when it
 * appears.
 *
 * `suspense` renders it inside a Suspense boundary. When something on the page waits
 * for a promise (`use`), the boundary puts `SUSPENDED` in the page's place, unless the
 * update that drew it was a transition: React then leaves the page as it was until
 * the promise is kept. Without a boundary, it leaves the page as it was either way.
 *
 * `onCommit` is called at each commit in which React drew something of the app, once the
 * page has it: for what has to be there in one draw. Every one of them, also of several in
 * one task, of which a `MutationObserver` tells once, after the last. */
export function open(
  path = "/",
  {
    strict = false,
    suspense = false,
    onCommit,
  }: { strict?: boolean; suspense?: boolean; onCommit?: () => void } = {},
): UserEvent {
  window.history.replaceState(null, "", path);
  const whole = suspense ? (
    <Suspense fallback={<p>{SUSPENDED}</p>}>{app()}</Suspense>
  ) : (
    app()
  );
  const page =
    onCommit === undefined ? (
      whole
    ) : (
      <Profiler id="app" onRender={onCommit}>
        {whole}
      </Profiler>
    );
  render(strict ? <StrictMode>{page}</StrictMode> : page);
  return userEvent.setup();
}

/** What the browser does before a page's first paint: run the script at the start of
 * its body, which marks the page's root by what this browser remembers (lib/frame.ts).
 * `open` doesn't, so that a test of what the page itself does with the marks starts
 * without them. */
export function runFrameScript(): void {
  const script = document.createElement("script");
  script.textContent = FRAME_SCRIPT;
  document.body.prepend(script);
  script.remove();
}

/** Type a question into the box, and send it. */
export async function ask(user: UserEvent, text: string): Promise<void> {
  await user.type(await screen.findByLabelText("Message"), text);
  await user.click(screen.getByRole("button", { name: "Send" }));
}

/** Whether the page's window is seen, or hidden as behind another tab: what the browser
 * says of it from now on, until the test is over. It tells nobody that it changed. */
export function windowIs(seen: "visible" | "hidden"): void {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(seen);
}

/** The window is returned to, as the browser tells of it: on the document and on the
 * window. SWR reads again what is on the page then, if five seconds have passed on the
 * clock since it last did: a test moves the clock on first (`clockAt`). Whatever it asks
 * for by that has been asked for once this is over: SWR asks from a timer, planned before
 * the one waited for here. It hands that timer the event as its wait, which a browser
 * takes for none; Node, whose timer the tests run on, says once a test file that the wait
 * is no number (`TimeoutNaNWarning`), and waits a millisecond. */
export async function returnToWindow(): Promise<void> {
  fireEvent(document, new Event("visibilitychange"));
  fireEvent.focus(window);
  await act(
    () =>
      new Promise<void>((asked) => {
        setTimeout(asked, 0);
      }),
  );
}

/** A screen whose main pointer is `coarse`, as a finger on a phone is, or `fine`, as a
 * mouse, in a window wide enough for the list to stand beside the chat. Without this a
 * test's page can't say, as in a browser that has no `matchMedia`. */
export function mainPointerIs(pointer: "coarse" | "fine"): void {
  vi.stubGlobal("matchMedia", (query: string) => ({
    media: query,
    matches: query === WIDE || query === `(pointer: ${pointer})`,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}

/** A window too narrow for the list to stand beside the chat. */
export function narrowWindow(): void {
  vi.stubGlobal("matchMedia", (query: string) => ({
    media: query,
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}
