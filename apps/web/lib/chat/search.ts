// The search of the caller's conversations, by the words of their messages and of their
// titles: what is searched for, and what was found, a page at a time, in the list's order.
//
// The server finds and says what was found, in pieces to put side by side (ADR 0097): the
// page works out nothing about words, letters or places. What is found is always what the
// words last asked for found. Until that is answered, the rows on the page stay, so that
// they don't go and come at every pause in the typing. But an emptied box and a search
// that failed end them: no other words bring them back (ADR 0018, revision "a box over the
// list searches the conversations").
//
// Held by the page around the list, and not by the list, which is put away and brought
// back: the words and what they found are there again then. Kept nowhere else, so that they
// end with the session, and with the page.
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import useSWRInfinite from "swr/infinite";

import { searchConversations } from "@/lib/api/client";
import type { FoundConversation, FoundConversations } from "@/lib/api/client";

import { eachOnce } from "./list";

/** The longest search the API takes (`ConversationSearch` in its description). A test
 * holds this to the API's own number. */
export const QUERY_MAX = 200;

/** How long after the box's text last changed its words are asked for, unless Enter asks
 * for them before. */
export const ASKS_AFTER_MS = 300;

/** The rows a search has on the page. */
export interface FoundRows {
  /** The conversations found, as far as they were read. */
  items: FoundConversation[];
  /** Whether there are older ones that haven't been read yet. */
  more: boolean;
  /** Which of the page's searches found them, by its number: another one's rows are seen
   * from their beginning, wherever the reader was in these. */
  by: number;
}

export interface Search {
  /** The session it is held under. Another one's box is a new box, and an empty one. */
  holder: string | null;
  /** What is searched for, without the blank space around it. Empty while nothing is:
   * then the list of conversations is on the page. */
  words: string;
  /** What to show of what was found. Nothing while a first answer is on its way, or once
   * the search failed. */
  found: FoundRows | null;
  /** Whether `found` is the search's before, while the answer for `words` is on its way. */
  busy: boolean;
  /** Why the search couldn't be made, if it couldn't. */
  error: unknown;
  /** Whether older ones are being read right now. */
  readingMore: boolean;
  /** Read the next page of older ones. */
  showMore: () => void;
  /** Read again what was found, as far as it was read. Asks nothing while nothing is
   * searched for. The same function for as long as the page is there. */
  refresh: () => void;
  /** Search for what the box holds. The words that are searched for already ask for
   * nothing, unless their search failed: then they are asked for again, as by "Try
   * again". A box of blank space alone ends the search. The same function for as long as
   * the session lasts. */
  searchFor: (text: string) => void;
  /** Search for the same words once more, after a failure. */
  tryAgain: () => void;
}

/** A search the page made. */
interface Asked {
  holder: string | null;
  words: string;
  /** Its number among the page's searches. What it finds is held under it, so that words
   * searched for a second time are asked for anew: a conversation deleted since, or an
   * earlier failure of the same words, isn't shown for a moment first. */
  number: number;
  /** The rows that were on the page when it was made, which stay until it is answered. */
  before: FoundRows | null;
}

const NONE: Asked = { holder: null, words: "", number: 0, before: null };

/** A page of what was found is held under the session it was read in, the search with its
 * words, and where the page before it ended, as a page of the list is (./list.ts). */
type Page = readonly [
  what: "search",
  holder: string,
  number: number,
  words: string,
  after: string | null,
];

/** The search of whoever has the session (`Session.holder`). A new one starts without
 * words. */
export function useSearch(holder: string | null): Search {
  const [last, setLast] = useState(NONE);
  // What was searched for in another session is no search of this one's.
  const { words, number, before } = last.holder === holder ? last : NONE;

  const { data, error, size, setSize, mutate, isValidating } = useSWRInfinite<
    FoundConversations,
    unknown
  >(
    (index: number, page: FoundConversations | null): Page | null => {
      if (holder === null || words === "") {
        return null;
      }
      if (index === 0) {
        return ["search", holder, number, words, null];
      }
      const after = page?.next_cursor ?? null;
      return after === null ? null : ["search", holder, number, words, after];
    },
    ([, , , asked, after]: Page) => searchConversations(asked, after),
    // A failure is shown, with a button, as the list's is.
    { shouldRetryOnError: false },
  );

  const found = useMemo((): FoundRows | null => {
    if (words === "" || error !== undefined) {
      return null;
    }
    if (data !== undefined) {
      return {
        items: eachOnce(data),
        more: data.at(-1)?.next_cursor != null,
        by: number,
      };
    }
    // Rows stay, and not the word that there are none.
    return before !== null && before.items.length > 0 ? before : null;
  }, [words, error, data, number, before]);

  // What the page shows, for the search that comes after it, whether the search failed,
  // and how to read it again: by functions that stay the same, since the conversation on
  // the page calls the last from its effects, which a new one would run again.
  const onPage = useRef(found);
  const failed = useRef(false);
  const readAgain = useRef(mutate);
  useLayoutEffect(() => {
    onPage.current = found;
    failed.current = error !== undefined;
    readAgain.current = mutate;
  });

  const searchFor = useCallback(
    (text: string) => {
      const next = text.trim();
      const shown = onPage.current;
      const again = failed.current;
      setLast((now) => {
        const current = now.holder === holder ? now.words : "";
        if (next === current) {
          // Asked for already. But words whose search failed are asked for once more by
          // whatever asks for them, Enter in the box among it: a key that did nothing
          // beside a notice that the search couldn't be made would be a dead one.
          return again && next !== ""
            ? { ...now, number: now.number + 1, before: null }
            : now;
        }
        return {
          holder,
          words: next,
          number: now.number + 1,
          // After an emptied box nothing is on the page to keep, so `shown` is nothing
          // then: said here all the same, for two calls that came with no draw between
          // them, which no key or press makes. No test reaches it.
          before: current === "" ? null : shown,
        };
      });
    },
    [holder],
  );

  const tryAgain = useCallback(() => {
    setLast((now) => ({ ...now, number: now.number + 1, before: null }));
  }, []);

  const refresh = useCallback(() => {
    void readAgain.current();
  }, []);

  const read = data?.length ?? 0;

  const showMore = useCallback(() => {
    void setSize(read + 1);
  }, [read, setSize]);

  return {
    holder,
    words,
    found,
    busy: found !== null && data === undefined,
    error: error ?? null,
    readingMore: isValidating && size > read && read > 0,
    showMore,
    refresh,
    searchFor,
    tryAgain,
  };
}
