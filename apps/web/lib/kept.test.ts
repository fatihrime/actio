// What this browser keeps of its reader's choices, in the page's memory and in its storage
// (./kept.ts), by the two hooks that go through it (./chat/chosen.ts, ./stored-switch.ts):
// what the first draw has, what a storage that refuses to write leaves the page with, when
// the storage is asked again, and that nothing is listened for once nothing reads. What the
// page does with it is components/chat/kept.test.tsx's.
//
// Each test loads the modules anew, as a page that was just opened: the memory is empty then.
import { act, renderHook } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type * as Chosen from "./chat/chosen";
import type * as Kept from "./kept";
import type * as Switch from "./stored-switch";

const MODEL = "actio.model";
const TOOLS = "actio.tools";

let kept: typeof Kept;
let useChosen: typeof Chosen.useChosen;
let useStoredSwitch: typeof Switch.useStoredSwitch;

beforeEach(async () => {
  vi.resetModules();
  kept = await import("./kept");
  ({ useChosen } = await import("./chat/chosen"));
  ({ useStoredSwitch } = await import("./stored-switch"));
});

/** The browser refuses these uses of its storage from now on, as a private window may. */
function refuses(...uses: ("getItem" | "setItem" | "removeItem")[]): void {
  for (const use of uses) {
    vi.spyOn(Storage.prototype, use).mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
  }
}

/** What the page listens for on its window from now on, by name, as it stands at each
 * look. */
function listening(): () => string[] {
  const heard: [string, unknown][] = [];
  const add = window.addEventListener.bind(window);
  const remove = window.removeEventListener.bind(window);
  vi.spyOn(window, "addEventListener").mockImplementation(
    (type, listener, options) => {
      heard.push([type, listener]);
      add(type, listener, options);
    },
  );
  vi.spyOn(window, "removeEventListener").mockImplementation(
    (type, listener, options) => {
      const at = heard.findIndex(
        ([name, its]) => name === type && its === listener,
      );
      if (at !== -1) {
        heard.splice(at, 1);
      }
      remove(type, listener, options);
    },
  );
  return () =>
    heard
      .map(([type]) => type)
      .filter((type) => ["storage", "pageshow"].includes(type))
      .sort();
}

describe("the browser's first draw", () => {
  it.each([
    ["the model chosen", MODEL, "local", () => useChosen()[0], "local"],
    [
      "the switch for reasoning",
      "actio.thinking",
      "on",
      () => useStoredSwitch("actio.thinking")[0],
      true,
    ],
    [
      "the switch for tools",
      TOOLS,
      "on",
      () => useStoredSwitch(TOOLS)[0],
      true,
    ],
    [
      "the list put away",
      "actio.conversations.hidden",
      "on",
      () =>
        useStoredSwitch("actio.conversations.hidden", { followed: false })[0],
      true,
    ],
  ])(
    "has %s as it is stored, while React takes the page over too",
    (_, name, stored, useIt: () => unknown, expected) => {
      window.localStorage.setItem(name, stored);

      for (const hydrate of [false, true]) {
        const drawn: unknown[] = [];
        const { unmount } = renderHook(
          () => {
            const value = useIt();
            drawn.push(value);
          },
          { hydrate },
        );

        expect(drawn[0]).toBe(expected);
        expect(new Set(drawn).size).toBe(1);
        unmount();
      }
    },
  );
});

describe("a choice that the browser refuses to write", () => {
  it("lasts as long as the page, whoever reads it next, though its storage has an older one", () => {
    window.localStorage.setItem(MODEL, "second");
    const first = renderHook(() => useChosen());
    expect(first.result.current[0]).toBe("second");
    refuses("setItem");

    act(() => {
      first.result.current[1]("local");
    });

    expect(first.result.current[0]).toBe("local");
    // Nothing reads it for a while, as at the form that logs in.
    first.unmount();
    expect(window.localStorage.getItem(MODEL)).toBe("second");
    expect(renderHook(() => useChosen()).result.current[0]).toBe("local");
  });

  it("is kept when the page comes back from the browser's cache, and gives way to one that another tab wrote", () => {
    window.localStorage.setItem(MODEL, "second");
    const { result } = renderHook(() => useChosen());
    refuses("setItem");
    act(() => {
      result.current[1]("local");
    });

    act(() => {
      window.dispatchEvent(
        new PageTransitionEvent("pageshow", { persisted: true }),
      );
    });
    expect(result.current[0]).toBe("local");

    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: MODEL }));
    });
    expect(result.current[0]).toBe("second");
  });

  it("is forgotten in the page where the browser refuses to take it out of its storage", () => {
    window.localStorage.setItem(MODEL, "gone");
    const { result, unmount } = renderHook(() => useChosen());
    refuses("removeItem");

    act(() => {
      kept.keep(MODEL, null);
    });

    expect(result.current[0]).toBeNull();
    unmount();
    expect(kept.kept(MODEL)).toBeNull();
  });
});

describe("the browser's storage", () => {
  it("is asked anew when something begins to read a name that nothing was reading", () => {
    const first = renderHook(() => useStoredSwitch(TOOLS));
    act(() => {
      first.result.current[1](true);
    });
    first.unmount();
    // Another tab turns it off while nothing here listens.
    window.localStorage.setItem(TOOLS, "off");

    const drawn: boolean[] = [];
    const { result } = renderHook(() => {
      const now = useStoredSwitch(TOOLS);
      drawn.push(now[0]);
      return now;
    });

    expect(result.current[0]).toBe(false);
    // From its very first draw: what the page had before is never drawn, not for a moment
    // before the listening begins.
    expect(drawn).not.toContain(true);
  });

  it("is asked once more as the page begins to listen: what another tab wrote since the draw is followed", () => {
    const { result } = renderHook(() => {
      // Runs after the draw, and before the effect that listens.
      useLayoutEffect(() => {
        window.localStorage.setItem(TOOLS, "on");
      }, []);
      return useStoredSwitch(TOOLS);
    });

    expect(result.current[0]).toBe(true);
  });

  it("is written at each choice, which every reader of it has at once", () => {
    const one = renderHook(() => useStoredSwitch(TOOLS));
    const other = renderHook(() => useStoredSwitch(TOOLS));

    act(() => {
      one.result.current[1](true);
    });

    expect(other.result.current[0]).toBe(true);
    expect(window.localStorage.getItem(TOOLS)).toBe("on");
    act(() => {
      other.result.current[1](false);
    });
    expect(one.result.current[0]).toBe(false);
    expect(window.localStorage.getItem(TOOLS)).toBe("off");
  });
});

describe("what is kept elsewhere", () => {
  it("is listened for while something reads it, and no longer", () => {
    const heard = listening();
    const one = renderHook(() => useChosen());
    expect(heard()).toEqual(["pageshow", "storage"]);
    const other = renderHook(() => useChosen());

    one.unmount();
    expect(heard()).toEqual(["pageshow", "storage"]);
    window.localStorage.setItem(MODEL, "local");
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: MODEL }));
    });
    expect(other.result.current[0]).toBe("local");

    other.unmount();
    expect(heard()).toEqual([]);
  });

  it("is never listened for where it is one window's own, nor taken at a later draw", () => {
    const LIST = "actio.conversations.hidden";
    const heard = listening();
    const { result, rerender } = renderHook(() =>
      useStoredSwitch(LIST, { followed: false }),
    );
    expect(heard()).toEqual([]);

    window.localStorage.setItem(LIST, "on");
    rerender();
    expect(result.current[0]).toBe(false);

    // And what is set here is this window's from then on, and the storage's.
    act(() => {
      result.current[1](true);
    });
    window.localStorage.setItem(LIST, "off");
    rerender();
    expect(result.current[0]).toBe(true);
  });

  it("is another name's matter where the event names one", () => {
    const { result } = renderHook(() => useStoredSwitch(TOOLS));
    window.localStorage.setItem(TOOLS, "on");

    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: MODEL }));
    });
    expect(result.current[0]).toBe(false);

    act(() => {
      window.dispatchEvent(
        new PageTransitionEvent("pageshow", { persisted: false }),
      );
    });
    expect(result.current[0]).toBe(false);
  });
});
