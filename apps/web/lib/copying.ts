// Putting a text on the clipboard at a press, and saying what came of it: an API key that
// was just made (components/account/api-keys.tsx), and the address of a link in an answer
// (components/chat/link-dialog.tsx).
import { useEffect, useRef, useState } from "react";

import { afterPaint } from "./after-paint";

/** What the page says of a copy, and how one is made. */
export interface Copying {
  /** What became of the last press, for a `role="status"` line that is on the page, and
   * empty, from the first: a screen reader is told what comes into it. */
  said: string;
  /** Put `text` on the clipboard, and have the line say what became of it. Whether it is
   * there: where it isn't, whoever asked selects the text, as the line then says it is. */
  copy: (text: string) => Promise<boolean>;
}

export function useCopying(): Copying {
  const [said, setSaid] = useState("");
  // The words of a press that wait for the line to have been painted empty, called off by
  // the next press, or when the line leaves the page first. Words planned for a line that
  // left while the clipboard was still asked come to nothing by themselves: it is gone.
  const saying = useRef<() => void>(() => undefined);
  useEffect(
    () => () => {
      saying.current();
    },
    [],
  );

  /** Say `words` in the line once the browser has painted it empty: a screen reader
   * says what comes into the line, and words that were there already, as "Copied." at a
   * second press, would come into it from nothing else. */
  function say(words: string) {
    saying.current();
    saying.current = afterPaint(() => {
      setSaid(words);
    });
  }

  async function copy(text: string): Promise<boolean> {
    // Emptied at once, at every press.
    saying.current();
    setSaid("");
    const there = await copied(text);
    say(
      there
        ? "Copied."
        : "It couldn’t be copied for you. It is selected: copy it with your keyboard.",
    );
    return there;
  }

  return { said, copy };
}

/** Whether `text` was put on the clipboard. A page at a plain http address other than
 * localhost has no clipboard to write to, and a browser may refuse to. */
async function copied(text: string): Promise<boolean> {
  const clipboard = navigator.clipboard as Clipboard | undefined;
  if (clipboard === undefined) {
    return false;
  }
  try {
    await clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
