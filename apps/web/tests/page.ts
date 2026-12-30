// One page after another in one test file: what a page that is gone no longer hears.
import { vi } from "vitest";

/** What a browser tells a page of as it is left, hidden, or comes back from the
 * back/forward cache. */
const TOLD = ["pagehide", "pageshow", "visibilitychange"];

/** What the pages before the next one listen for still, each as the way to end it. */
let heard: (() => void)[] = [];
let hearing: { mockRestore: () => void }[] = [];

/** The page that was there is gone, and the next one is about to be opened, from modules
 * loaded anew: from here on, what the one before listened for as it is left hears nothing
 * more, as in a browser. Its modules are there still, and would hear that the page after
 * them is left: they would write or remove the tab's copy of the drafts before that page's
 * own module does, so that a test of what that one does with it passed whatever it did,
 * and delete the files of drafts of their own (lib/chat/drafts.ts). */
export function thePageBeforeIsGone(): void {
  for (const end of heard) {
    end();
  }
  heard = [];
  for (const spy of hearing) {
    spy.mockRestore();
  }
  hearing = [window, document].map((target: EventTarget) => {
    const add = target.addEventListener.bind(target);
    return vi
      .spyOn(target, "addEventListener")
      .mockImplementation((type, listener, options) => {
        add(type, listener, options);
        if (TOLD.includes(type)) {
          heard.push(() => {
            target.removeEventListener(type, listener, options);
          });
        }
      });
  });
}
