// An account's API keys, as the API last listed them, and what each has spent, in words
// (ADR 0033, revisions "an account's keys in its place on the page" and "the page says
// what each key spent, and lists the revoked keys").
//
// The server is the truth about them, as about the list of conversations: after
// anything that may have changed them, the page reads them again, and shows what it
// read. It never inserts, takes out or sorts a key itself, and adds up nothing of what
// they spent.
import { useCallback } from "react";
import useSWR from "swr";

import { listKeys } from "@/lib/api/client";
import type { KeyList, KeySpent } from "@/lib/api/client";
import { WHOLE } from "@/lib/chat/figures";

export interface ApiKeys {
  /** The account's keys and how many its plan allows, and the keys it revoked, as the
   * API last said. Nothing until it has. */
  read: KeyList | null;
  /** What went wrong the last time they were read, if anything did. */
  error: unknown;
  /** Read them again. Once the reading is over, the keys as they are held then: the
   * ones read, or those read before when the reading failed. */
  refresh: () => Promise<KeyList | null>;
}

/** The API keys of whoever has the session. `holder` is what the session's data is held
 * under (`Session.holder`): nothing read for one session is shown in the next. Nothing
 * is read while there is no session. Only an account's own place asks: a guest has no
 * keys to read. */
export function useApiKeys(holder: string | null): ApiKeys {
  const { data, error, mutate } = useSWR<KeyList, unknown>(
    holder === null ? null : (["keys", holder] as const),
    listKeys,
    // A failure is shown, with a button. They are also read again whenever the window
    // is returned to, which is how a key used meanwhile, or one made or revoked in
    // another window, comes in.
    { shouldRetryOnError: false },
  );

  const refresh = useCallback(async () => (await mutate()) ?? null, [mutate]);

  return { read: data ?? null, error: error ?? null, refresh };
}

/** What a key has spent, as the API said it, in words: "Spent nothing"; "Spent nothing in
 * 3 counted requests", of requests a model answered for nothing; and otherwise "Spent 9
 * credits in 2 counted requests". The requests are the ones counted, as the API says
 * them: those a model answered, and the three failures that are counted for what the
 * model wrote, a call of a tool required and not made, an answer refused for the model's
 * use of tools, and a call of a tool by a model that was offered none. One that was
 * refused, or whose model failed in another way, cost nothing and isn't among them. So
 * "counted", and not "answered" (ADR 0033, revision "the
 * requests a key's row says are the counted ones"). */
export function spentInWords({ credits, requests }: KeySpent): string {
  if (credits === 0 && requests === 0) {
    return "Spent nothing";
  }
  const counted = `${WHOLE.format(requests)} counted ${requests === 1 ? "request" : "requests"}`;
  if (credits === 0) {
    return `Spent nothing in ${counted}`;
  }
  return `Spent ${WHOLE.format(credits)} ${credits === 1 ? "credit" : "credits"} in ${counted}`;
}
