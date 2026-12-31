// The instructions of whoever has the session, what they wrote for every answer in their
// conversations to go by, as the API last said them, and how much room a text leaves
// them, in words (ADR 0098, revision "the instructions' place in the page").
import { useCallback } from "react";
import useSWR from "swr";

import { instructionsLeft } from "@/lib/account";
import { getInstructions, replaceInstructions } from "@/lib/api/client";
import type { Instructions } from "@/lib/api/client";
import { WHOLE } from "@/lib/chat/figures";

export interface HeldInstructions {
  /** The text, as the API last said it: empty for none. Nothing until it has. */
  read: string | null;
  /** What went wrong the last time it was read, if anything did. */
  error: unknown;
  /** Read it again. */
  refresh: () => void;
  /** Replace it with `text`, and answer it as it was kept, which is what is held from then
   * on. Thrown, what the API refused it with. */
  replace: (text: string) => Promise<string>;
}

/** The instructions of whoever has the session, a guest too. `holder` is what the
 * session's data is held under (`Session.holder`): nothing read for one session is shown in
 * the next. Nothing is read while there is no session. Only their own place asks. */
export function useInstructions(holder: string | null): HeldInstructions {
  const { data, error, mutate } = useSWR<Instructions, unknown>(
    holder === null ? null : (["instructions", holder] as const),
    getInstructions,
    // A failure is shown, with a button. They are also read again whenever the window is
    // returned to, which is how a text saved in another window comes in.
    { shouldRetryOnError: false },
  );

  const refresh = useCallback(() => {
    void mutate();
  }, [mutate]);
  const replace = useCallback(
    async (text: string) => {
      const asked = replaceInstructions(text);
      // What is answered is what is kept: held as it is, and not read again. It is handed
      // over while it is asked, so that a reading answered meanwhile comes to nothing, which
      // may say the text before, and so that of two saves under way, one of them begun
      // before the place was left and come back to, the one asked last is held, whichever
      // is answered last. A refusal is thrown on, and what is held stays.
      await mutate(asked, { revalidate: false });
      return asInABox((await asked).text);
    },
    [mutate],
  );

  return {
    read: data === undefined ? null : asInABox(data.text),
    error: error ?? null,
    refresh,
    replace,
  };
}

/** A text as a box of the browser's holds it, each line's end one character. A program
 * may have kept them otherwise, as `PUT /api/instructions` lets it: counted so, the text
 * would have more characters than the box it stands in. */
function asInABox(text: string): string {
  return text.replace(/\r\n?/g, "\n");
}

/** How much room `text` leaves the instructions, in words, by the characters the API
 * counts: "2,000 characters left", "No characters left", "1 character too many". */
export function roomLeft(text: string): string {
  const left = instructionsLeft(text);
  if (left === 0) {
    return "No characters left";
  }
  const count = Math.abs(left);
  const characters = `${WHOLE.format(count)} ${count === 1 ? "character" : "characters"}`;
  return left < 0 ? `${characters} too many` : `${characters} left`;
}
