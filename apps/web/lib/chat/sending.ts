// Where a question that is sent goes in its conversation: which messages it follows, and
// whose place it takes, if it takes one's (ADR 0093).
import { hasContent } from "./messages";
import type { ChatMessage } from "./messages";

/** Where a question goes. */
export interface Place {
  /** The messages it follows, oldest first: it follows the last of them, and is the
   * conversation's first question where there is none. The messages that were given,
   * the same list, where all of them stay. */
  before: ChatMessage[];
  /** The question whose place it takes: both follow the same message, and the server
   * keeps the other as an earlier version. `null` for a question that takes none. */
  replaced: ChatMessage | null;
}

/** Where a question goes that is sent while the page shows `messages`:
 *
 * - `edited`, a question among them by its id: into that one's place. What followed it
 *   leaves the page with it;
 * - else `after`, an answer among them by its id: right after that answer;
 * - else at the end. An answer there of which nothing arrived is left out: its stream
 *   began, so the page holds it, but the server stores no empty answer. The page learns
 *   that when it reads the conversation again, and a question can be sent before then.
 *   And where a question is last then, the new one takes its place.
 *
 * An id that no message has says nothing. */
export function placeOf(
  messages: ChatMessage[],
  {
    edited = null,
    after = null,
  }: { edited?: string | null; after?: string | null } = {},
): Place {
  const taken = messages.findIndex((message) => message.id === edited);
  if (taken !== -1) {
    return {
      before: messages.slice(0, taken),
      replaced: messages[taken] ?? null,
    };
  }
  const followed = messages.findIndex((message) => message.id === after);
  if (followed !== -1) {
    return {
      before:
        followed === messages.length - 1
          ? messages
          : messages.slice(0, followed + 1),
      replaced: null,
    };
  }
  const answer = messages.at(-1);
  const before =
    answer?.role === "assistant" && !hasContent(answer)
      ? messages.slice(0, -1)
      : messages;
  const last = before.at(-1);
  return last?.role === "user"
    ? { before: before.slice(0, -1), replaced: last }
    : { before, replaced: null };
}
