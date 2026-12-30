// The list of the caller's conversations: read a page at a time, most recently active
// first, and kept in step with what the page does to them.
//
// The server is the truth about the list, as about a conversation. After a turn the
// list is read again, instead of being rearranged here: the server decides the order.
// A rename or a delete changes what is held only once the server has done it. While the
// server says that a conversation's title is on its way, the list is read again every
// second, until it no longer says so.
import { useCallback, useMemo } from "react";
import useSWRInfinite from "swr/infinite";

import {
  ApiProblem,
  deleteConversation,
  listConversations,
  renameConversation,
} from "@/lib/api/client";
import type { ConversationList, ConversationSummary } from "@/lib/api/client";

/** A page of the list is held under the session it was read in, and where the page
 * before it ended. So a list never outlives its session, and the pages follow from
 * each other: when the first one changes, the ones after it are read from its new
 * end. */
type Page = readonly [
  what: "conversations",
  holder: string,
  after: string | null,
];

/** How often the list is read again while the server says that a conversation's title
 * is on its way (`title_pending`). A model writes one in about half a second. */
export const TITLE_LOOK_MS = 1000;

export interface Conversations {
  /** The conversations read so far. Nothing until the first page has arrived. */
  items: ConversationSummary[] | null;
  /** What went wrong the last time the list was read, if anything did. */
  error: unknown;
  /** Whether there are older conversations that haven't been read yet. */
  more: boolean;
  /** Whether older ones are being read right now. */
  readingMore: boolean;
  /** Read the next page of older conversations. */
  showMore: () => void;
  /** Read the list again, as far as it was read. */
  refresh: () => void;
  /** Give a conversation a title. Throws what the API refused it with. */
  rename: (id: string, title: string) => Promise<void>;
  /** Delete a conversation. One that is already gone counts as deleted. Throws what
   * the API refused it with. */
  remove: (id: string) => Promise<void>;
}

/** The conversations of whoever has the session. `holder` is what the session's data
 * is held under (`Session.holder`): it changes with every session the page has, even
 * when the same account logs in again, so nothing read earlier is shown as today's.
 * Nothing is read while there is no session. */
export function useConversations(holder: string | null): Conversations {
  const { data, error, size, setSize, mutate, isValidating } = useSWRInfinite<
    ConversationList,
    unknown
  >(
    (index: number, before: ConversationList | null): Page | null => {
      if (holder === null) {
        return null;
      }
      if (index === 0) {
        return ["conversations", holder, null];
      }
      const after = before?.next_cursor ?? null;
      return after === null ? null : ["conversations", holder, after];
    },
    ([, , after]: Page) => listConversations(after),
    {
      // A failure is shown, with a button. The list is also read again whenever the
      // window is returned to, which is retry enough.
      shouldRetryOnError: false,
      // While a title is on its way, by what the server said last of the first page:
      // a conversation that was just answered is there, and a look that nobody asked
      // for reads the first page alone. A title on its way further down would never be
      // read again by a look, and the looks would never end. Written here, so that it
      // is a new function at every render: SWR starts its looks again only when this
      // option changes, and one made once would never start them after the first
      // reading.
      refreshInterval: (pages: ConversationList[] | undefined) =>
        pages?.[0]?.items.some((item) => item.title_pending)
          ? TITLE_LOOK_MS
          : 0,
      // SWR leaves out a look that comes within this long of the last answer: two
      // seconds by its own measure, which would make every other look none.
      dedupingInterval: TITLE_LOOK_MS / 2,
    },
  );

  const items = useMemo(
    () => (data === undefined ? null : eachOnce(data)),
    [data],
  );

  const read = data?.length ?? 0;

  const showMore = useCallback(() => {
    // When the page asked for last time never arrived, ask for it again; one more
    // page otherwise.
    void (size > read ? mutate() : setSize(read + 1));
  }, [mutate, read, setSize, size]);

  const refresh = useCallback(() => {
    void mutate();
  }, [mutate]);

  const rename = useCallback(
    async (id: string, title: string) => {
      const renamed = await renameConversation(id, title);
      await mutate(
        (pages) => each(pages, (item) => (item.id === id ? renamed : item)),
        {
          revalidate: false,
        },
      );
    },
    [mutate],
  );

  const remove = useCallback(
    async (id: string) => {
      try {
        await deleteConversation(id);
      } catch (error) {
        if (!(error instanceof ApiProblem && error.status === 404)) {
          throw error;
        }
        // Deleted already, in another window. Gone is what was asked for.
      }
      await mutate(
        (pages) => each(pages, (item) => (item.id === id ? null : item)),
        {
          revalidate: false,
        },
      );
    },
    [mutate],
  );

  return {
    items,
    error: error ?? null,
    more: data?.at(-1)?.next_cursor != null,
    readingMore: isValidating && size > read && read > 0,
    showMore,
    refresh,
    rename,
    remove,
  };
}

/** The conversations of `pages`, of the list's or of a search's (./search.ts), each once.
 * Pages are read one after another, and a conversation can move between two readings.
 * Shown twice, it would be two rows under one name. */
export function eachOnce<Item extends { id: string }>(
  pages: { items: Item[] }[],
): Item[] {
  const seen = new Set<string>();
  const once: Item[] = [];
  for (const item of pages.flatMap((page) => page.items)) {
    if (!seen.has(item.id)) {
      seen.add(item.id);
      once.push(item);
    }
  }
  return once;
}

/** The pages with every conversation replaced by what `change` makes of it, or left
 * out where it makes nothing. */
function each(
  pages: ConversationList[] | undefined,
  change: (item: ConversationSummary) => ConversationSummary | null,
): ConversationList[] | undefined {
  return pages?.map((page) => ({
    ...page,
    items: page.items.flatMap((item) => change(item) ?? []),
  }));
}
