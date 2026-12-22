// The inbox: the chats of the installation's channels that asked for a person, as the API
// last said them, and what is done to one of them (ADR 0088).
//
// The server is the truth about them, as about the list of conversations. The page reads
// the list, or the one chat that is open, again and again while it is on the page, and at
// once after everything it does to a chat, and shows what it read: it never inserts,
// takes out, sorts or marks a chat or a line itself. Everything of the inbox goes through
// this file, and only for an account: a guest has no inbox to read.
import { useCallback, useRef, useState } from "react";
import useSWR, { useSWRConfig } from "swr";

import {
  answerInChat,
  ApiProblem,
  getInbox,
  getInboxChat,
  handChatBack,
  takeChatOver,
} from "@/lib/api/client";
import type {
  HandedBack,
  Inbox,
  InboxChat,
  InboxChatLines,
  InboxLine,
  TakenOver,
} from "@/lib/api/client";
import { WHOLE } from "@/lib/chat/figures";
import { isSessionEnd } from "@/lib/chat/outcomes";

/** How often the list, or the chat that is open, is read again: nothing is pushed to the
 * page. */
export const READ_AGAIN_MS = 5000;

/** The longest answer the API takes (`InboxAnswer` in its description), in UTF-16 code
 * units, which is what a string's `length` counts. A test holds this to the API's own
 * number. */
export const ANSWER_MAX = 4096;

/** How both are read. SWR asks again only while the window is seen and online, and reads
 * again when it is returned to; and it asks nothing by its timer while its last read
 * failed. So a chat that isn't there, or an inbox the plan doesn't include, isn't asked
 * for every five seconds, and a failure is shown, with a button, and nothing is asked
 * behind the person's back.
 *
 * SWR leaves out a reading that comes within `dedupingInterval` of the last one's end,
 * two seconds by its own measure: then the one due right after an action would be left
 * out, and a chat go unread for seven seconds; and the list, opened again a moment after
 * it was left, would be shown as it was. With none, only a reading that is still under
 * way is shared. */
const READING = {
  refreshInterval: READ_AGAIN_MS,
  shouldRetryOnError: false,
  dedupingInterval: 0,
};

/** The chats that asked, as the page holds them. */
export interface HeldInbox {
  /** The list, as the API last said it. Nothing until it has. */
  read: Inbox | null;
  /** What went wrong the last time it was read, if anything did. */
  error: unknown;
  /** Read it again. */
  refresh: () => void;
}

/** The chats that asked for a person. `holder` is what the session's data is held under
 * (`Session.holder`): nothing read for one session is shown in the next. Only the inbox's
 * own place asks, and only for an account. */
export function useInbox(holder: string | null): HeldInbox {
  const { data, error, mutate } = useSWR<Inbox, unknown>(
    holder === null ? null : listKey(holder),
    getInbox,
    READING,
  );
  const refresh = useCallback(() => {
    void mutate();
  }, [mutate]);
  return { read: data ?? null, error: error ?? null, refresh };
}

/** One of the chats, as the page holds it, and what can be done to it. Each of the three
 * throws what the API refused it with; and once one of them, or a reading, was told that
 * the chat isn't there, nothing more is asked for the chat, and `error` says so. */
export interface HeldChat {
  /** The chat with its lines, as the API last said them. Nothing until it has. */
  read: InboxChatLines | null;
  /** What went wrong the last time it was read, if anything did. */
  error: unknown;
  /** Read it again, until the reading is over. */
  refresh: () => Promise<void>;
  /** Read it again, for whoever has to know what this very reading says: that is handed
   * back, and shown. Thrown, when the reading failed. */
  readNow: () => Promise<InboxChatLines>;
  takeOver: () => Promise<TakenOver>;
  /** Send `text` to the chat, once. */
  answer: (text: string) => Promise<InboxLine>;
  handBack: () => Promise<HandedBack>;
}

/** The chat `id`, under the session's `holder`, as `useInbox`. */
export function useInboxChat(holder: string | null, id: string): HeldChat {
  const { mutate: mutateAny } = useSWRConfig();
  // The refusal by which a reading or an action learned that the chat isn't there: held
  // here, and the chat isn't read any more, by the timer or when the window is returned
  // to. SWR's own note of it goes with the key it was read under.
  const [gone, setGone] = useState<unknown>(null);
  const noteWhereGone = useCallback((refusal: unknown) => {
    if (isNotThere(refusal)) {
      setGone(refusal);
    }
  }, []);
  // Whether the chat is being taken over or handed back just now. The API changes who has
  // it and then tells the chat, which can take seconds, and answers only after that. So
  // nothing is read by the timer meanwhile: it would say of a chat that is being handed
  // back here that it isn't there, before the page has heard that it was handed back.
  const changing = useRef(false);
  const { data, error, mutate } = useSWR<InboxChatLines, unknown>(
    holder === null || gone !== null
      ? null
      : ([...listKey(holder), id] as const),
    () => getInboxChat(id),
    {
      ...READING,
      isPaused: () => changing.current,
      // Not of a reading that ends while it is paused, whose failure SWR lets go of.
      onError: noteWhereGone,
    },
  );

  const refresh = useCallback(async () => {
    await mutate();
  }, [mutate]);

  /** What `asked` comes to, once it has. */
  const heard = useCallback(
    async <Answer>(asked: Promise<Answer>): Promise<Answer> => {
      try {
        return await asked;
      } catch (refusal) {
        noteWhereGone(refusal);
        throw refusal;
      }
    },
    [noteWhereGone],
  );

  const readNow = useCallback(async () => {
    const reading = getInboxChat(id);
    // What is held is this reading's, and one that was under way before it comes to
    // nothing.
    await heard(mutate(reading, { revalidate: false }));
    return reading;
  }, [id, heard, mutate]);

  /** As `heard`, of a request that changes who has the chat. */
  const changed = useCallback(
    async <Answer>(asked: Promise<Answer>): Promise<Answer> => {
      changing.current = true;
      try {
        return await heard(asked);
      } finally {
        changing.current = false;
      }
    },
    [heard],
  );

  /** The list that was read before isn't shown again as it was: it says of this chat what
   * is no longer so, that it waits for a person, or, once it was handed back, that it is
   * there at all, with a row that leads to nothing. It is read anew when it is next on the
   * page. */
  const forgetList = useCallback(() => {
    if (holder !== null) {
      void mutateAny(listKey(holder), undefined);
    }
  }, [holder, mutateAny]);

  const takeOver = useCallback(async () => {
    const taken = await changed(takeChatOver(id));
    forgetList();
    return taken;
  }, [id, changed, forgetList]);
  const answer = useCallback(
    (text: string) => heard(answerInChat(id, text)),
    [id, heard],
  );
  const handBack = useCallback(async () => {
    const handed = await changed(handChatBack(id));
    forgetList();
    return handed;
  }, [id, changed, forgetList]);

  return {
    read: data ?? null,
    error: gone ?? error ?? null,
    refresh,
    readNow,
    takeOver,
    answer,
    handBack,
  };
}

function listKey(holder: string) {
  return ["inbox", holder] as const;
}

/** Whether an error says that a chat isn't in the inbox: it was handed back, or never
 * asked for a person, or never was. */
export function isNotThere(error: unknown): boolean {
  return error instanceof ApiProblem && error.status === 404;
}

/** Whether an error means that nothing of the inbox is this session's to see: its plan
 * doesn't include the inbox, or it has ended. */
export function isShut(error: unknown): boolean {
  return (
    isSessionEnd(error) || (error instanceof ApiProblem && error.status === 403)
  );
}

// --- In words -----------------------------------------------------------------------

/** The channel a chat is on, by its name. */
export const CHANNELS: Record<InboxChat["channel"], string> = {
  telegram: "Telegram",
  whatsapp: "WhatsApp",
};

/** Who wrote a line. */
export const SIDES: Record<InboxLine["by"], string> = {
  person: "Person",
  assistant: "Assistant",
  staff: "Staff",
};

/** Who has a chat: nobody, whoever has the session, or another account. */
export type Holds = "nobody" | "you" | "another";

export function whoHas({
  taken_at: takenAt,
  taken_by_you: byYou,
}: Pick<InboxChat, "taken_at" | "taken_by_you">): Holds {
  if (takenAt === null) {
    return "nobody";
  }
  return byYou ? "you" : "another";
}

/** What is wrong with an answer as it was typed, if anything: said before it is sent. */
export function answerProblem(text: string): string | null {
  if (text.trim() === "") {
    return "Write an answer.";
  }
  // As the API counts: without the white space at the ends, and as a string's `length`
  // does.
  const { length } = text.trim();
  return length > ANSWER_MAX
    ? `An answer has ${WHOLE.format(ANSWER_MAX)} characters at the most, and an emoji counts as two or more. This one has ${WHOLE.format(length)}.`
    : null;
}

/** Said of an answer the API refused for its length all the same (422). Without a count,
 * since the page's own was within it: what is white space at an answer's ends the API
 * and the browser say differently of a few characters, so that one may be empty by the
 * API's measure, or longer than by the page's. */
export const ANSWER_NOT_TAKEN = `The API didn’t take this answer: it takes 1 to ${WHOLE.format(ANSWER_MAX)} characters, and an emoji counts as two or more.`;

// --- A chat's lines -----------------------------------------------------------------

/** Whether `read` holds a line of the person's that isn't among `shown`, the lines that
 * were on the page. Not only one after the newest of those: what a chat writes while the
 * bot is still sending an answer is kept once that is sent, dated by when it came in, and
 * so may stand before a line that was shown already (ADR 0087). */
export function wroteSince(
  shown: readonly InboxLine[],
  read: readonly InboxLine[],
): boolean {
  const known = new Set(keysOf(shown));
  const keys = keysOf(read);
  return read.some(
    (line, place) => line.by === "person" && !known.has(keys[place] ?? ""),
  );
}

/** A key for each line, which has no id of its own: when it was written and by whom, and
 * which of those alike it is. Not its place in the list: the API says a chat's newest
 * 200 lines, so past those each new one moves every other up a place. Keyed by its
 * place, every line would then be written anew: under the eyes of a reader who has
 * scrolled up, and for a screen reader as 200 lines of news. */
export function keysOf(lines: readonly InboxLine[]): string[] {
  const alike = new Map<string, number>();
  return lines.map(({ at, by }) => {
    const written = `${at} ${by}`;
    const before = alike.get(written) ?? 0;
    alike.set(written, before + 1);
    return `${written} ${String(before)}`;
  });
}
