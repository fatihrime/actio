// Where a question that is sent goes in its conversation: which messages it follows, and
// whose place it takes, if it takes one's (ADR 0093). And before it is sent, which answers
// the question at the end has beside, the newest of which it follows instead (ADR 0091), and
// whose place it would take, whose files are rows of the box until then (ADR 0094).
import { isBlank, turnOf, versionsOf } from "./messages";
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
 * - else at the end. An answer there that has nothing to read (`isBlank`) is left out, as
 *   one that wasn't given, whether the server stores it, as one of blank space alone or of
 *   a tool's call and no word, or not, as one of which nothing arrived: its stream began,
 *   so the page holds it until the conversation is read again. And where a question is last
 *   then, the new one takes its place. Where that one has other answers, the page asks for
 *   the newest of them first, and gives it as `after` (`otherAnswers`).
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
    answer?.role === "assistant" && isBlank(answer)
      ? messages.slice(0, -1)
      : messages;
  const last = before.at(-1);
  return last?.role === "user"
    ? { before: before.slice(0, -1), replaced: last }
    : { before, replaced: null };
}

/** The answers that the question at the conversation's end has, where the page shows
 * `messages`, and that aren't there to be read, by their ids, oldest first: a question sent
 * there follows the newest of them, which the server is asked to show first, and takes no
 * place (ADR 0093):
 *
 * - where the conversation ends with an answer that has nothing to read, that one's other
 *   versions, as the page has them (`versionsOf`): none where the page knows of no other,
 *   as where the turn kept nothing (ADR 0091, revision "an answer with nothing to read says
 *   which of its versions it is"). And none while the page last heard of that answer's turn
 *   as running: its stream's first piece names it among the versions, before anything of it
 *   is stored, so an answer whose reading broke off, or was just stopped, may still be
 *   being written, and the server, asked to show another, would no longer say so. The
 *   control isn't there then either (`Took` in components/chat/message.tsx);
 * - where it ends with the question, those the server last said that one has, `earlier`;
 * - none where it ends with an answer that has something to read, which a question sent
 *   there follows. */
export function otherAnswers(
  messages: readonly ChatMessage[],
  earlier: readonly string[],
): readonly string[] {
  const last = messages.at(-1);
  if (last?.role !== "assistant") {
    return earlier;
  }
  return isBlank(last) && turnOf(last)?.status !== "running"
    ? versionsOf(last).filter((version) => version !== last.id)
    : [];
}

/** The question whose place the box's question would take if it were sent while the page
 * shows `messages`, as far as the page knows. Whose place that is, is `placeOf`'s to say, as
 * when the question is sent:
 *
 * - `edited`, the question that is being edited, by its id, whatever else is going on;
 * - else the one at the end, while the page goes by it (`known`): while nobody is answering
 *   it, as far as the page knows, no read that says so is under way, and the box's question
 *   doesn't wait to follow an answer. And where it has no answers to follow: `answers`,
 *   their ids (`otherAnswers`). A question sent there follows the newest of those, and takes
 *   no place (ADR 0093).
 *
 * `null` where there is none, and while the page doesn't go by the one at the end. */
export function earlierQuestion(
  messages: ChatMessage[],
  {
    edited = null,
    known,
    answers,
  }: { edited?: string | null; known: boolean; answers: readonly string[] },
): ChatMessage | null {
  const { replaced } = placeOf(messages, { edited });
  return replaced?.id === edited || (known && answers.length === 0)
    ? replaced
    : null;
}
