// A choice between two that this browser remembers: reasoning on or off, the chat's tools
// asked for or not, the list of conversations shown or hidden. Kept in the browser's own
// storage, so it is the browser's and not the account's, and in the page's memory, so that
// it lasts as long as the page where the storage is off limits (./kept.ts).
import { useCallback } from "react";

import { keep, useKept } from "./kept";

/** A switch that is remembered in this browser, off until someone turns it on.
 *
 * Turned in another tab, it turns here too, unless it is this window's own matter
 * (`followed: false`): then a tab that is open keeps what it was set to here. */
export function useStoredSwitch(
  key: string,
  { followed = true }: { followed?: boolean } = {},
): [boolean, (on: boolean) => void] {
  const on = useKept(key, followed) === "on";
  const set = useCallback(
    (next: boolean) => {
      keep(key, next ? "on" : "off");
    },
    [key],
  );
  return [on, set];
}
