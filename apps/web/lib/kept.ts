// What this browser keeps of its reader's choices, a short text under a name of its own
// each: the model that answers (./chat/chosen.ts), and the switches for reasoning, for the
// chat's tools and for the list of conversations (./stored-switch.ts). The two modules go
// through this one, and nothing else does.
//
// What the page has in its memory is the truth while the page lives, and the browser's
// storage is the copy of it: every write goes to the memory first. So where the storage is
// off limits, as in some private windows, a choice lasts as long as the page, over whatever
// leaves it and comes back. Any other page finds the copy, and begins with it.
//
// The memory is filled from the storage when something on the page begins to read a name
// that nothing was reading, and again when a choice was made where this page can't see it:
// in another tab of this browser, which the browser tells of, and while it kept this page
// away in its back/forward cache, where it tells of nothing. The listeners for the two are
// there while something reads the name. Meanwhile a tab that reads it nowhere, as at the
// form that logs in, hears of nothing, and so asks the storage when it next reads. Only what
// the browser refused to write is never looked for there: the page has all there is of it.
import { useCallback, useSyncExternalStore } from "react";

/** What is kept under one name, as the page has it. */
interface Kept {
  /** As it was written, or nothing. */
  text: string | null;
  /** Whether the browser refused to write it: what its storage has is older, if it has
   * anything. */
  unwritten: boolean;
}

const memory = new Map<string, Kept>();

/** Whatever on the page reads each name now, to be told when it changes. */
const readers = new Map<string, Set<() => void>>();

/** What the browser's storage has under `name`, or what the page has where the storage
 * can't be read, as while the server prepares the page, which has nothing. */
function inStorage(name: string): Kept {
  try {
    return { text: window.localStorage.getItem(name), unwritten: false };
  } catch {
    return memory.get(name) ?? { text: null, unwritten: false };
  }
}

/** What is kept under `name`, or nothing. Changes nothing: it is asked as the page is
 * drawn. */
export function kept(name: string): string | null {
  const here = memory.get(name);
  return here !== undefined && (readers.has(name) || here.unwritten)
    ? here.text
    : inStorage(name).text;
}

/** Keep `text` under `name`, or nothing: for whatever on the page reads it, at once, and in
 * this browser where its storage can be written. */
export function keep(name: string, text: string | null): void {
  const now: Kept = { text, unwritten: false };
  memory.set(name, now);
  try {
    if (text === null) {
      window.localStorage.removeItem(name);
    } else {
      window.localStorage.setItem(name, text);
    }
  } catch {
    now.unwritten = true;
  }
  tell(name);
}

function tell(name: string): void {
  for (const changed of readers.get(name) ?? []) {
    changed();
  }
}

/** Have what the storage says now. */
function fill(name: string): void {
  memory.set(name, inStorage(name));
  tell(name);
}

/** The same, but for what the browser refused to write. */
function fillUnlessUnwritten(name: string): void {
  if (memory.get(name)?.unwritten !== true) {
    fill(name);
  }
}

/** Tell `changed` whenever what is kept under `name` changes, and, where it is `followed`,
 * hear of what is kept there elsewhere. Hands back what ends both. */
function read(
  name: string,
  followed: boolean,
  changed: () => void,
): () => void {
  const reading = readers.get(name) ?? new Set();
  const first = reading.size === 0;
  reading.add(changed);
  readers.set(name, reading);
  if (first) {
    // Another tab may have written since the page was drawn, before anything here listened.
    fillUnlessUnwritten(name);
  }
  function stored(event: StorageEvent) {
    // A storage that was cleared says so with no key.
    if (event.key === name || event.key === null) {
      fill(name);
    }
  }
  function shownAgain(event: PageTransitionEvent) {
    if (event.persisted) {
      fillUnlessUnwritten(name);
    }
  }
  if (followed) {
    window.addEventListener("storage", stored);
    window.addEventListener("pageshow", shownAgain);
  }
  return () => {
    window.removeEventListener("storage", stored);
    window.removeEventListener("pageshow", shownAgain);
    reading.delete(changed);
    if (reading.size === 0) {
      readers.delete(name);
    }
  };
}

/** What is kept under `name`, or nothing, kept current: whenever this page writes it, and,
 * where it is `followed`, when another tab does.
 *
 * The browser's first draw has it, also while React takes over what the server sent, which
 * can't know it: whatever is drawn by then must not depend on it (lib/frame.ts). */
export function useKept(name: string, followed: boolean): string | null {
  const subscribe = useCallback(
    (changed: () => void) => read(name, followed, changed),
    [name, followed],
  );
  const now = () => kept(name);
  return useSyncExternalStore(subscribe, now, now);
}
