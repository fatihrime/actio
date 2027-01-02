// How full the context window of the model that answers is, in this conversation, in
// words. The server says how many tokens of the window a conversation takes after each
// turn (`context_tokens`): what goes back to a model with the next question, and what
// doesn't, is its rule, and the page doesn't copy it. The page takes the newest figure
// there is, divides it by the room of the model that answers, and adds up nothing (ADR
// 0015, revision "the page says how full the model's window is"). The room is what the
// list of models says as `context_window`: the model's context window, or what its server
// takes from this installation's account in a minute, when that is less (ADR 0029). The
// figure is the count of the model that answered its turn, which may be another one: each
// counts tokens its own way, so the share is then an estimate, and says "about" (ADR
// 0015, revision "the line under the box is of the model that answers, whoever counted,
// and its bar gives way before its words").
import type { Model, Turn } from "@/lib/api/client";
import { shareOf } from "@/lib/usage";

import { answeredBy, WHOLE } from "./figures";
import { turnOf } from "./messages";
import type { ChatMessage } from "./messages";

/** From this share of the room on, the meter says that a new chat is due soon. */
export const NEARLY_FULL = 90;

/** What the meter says of a conversation. */
export interface ContextFill {
  /** How full the room is, for a bar: from 0 to 100. */
  percent: number;
  /** The same in words: "39% full", "under 1% full", never more than "100% full", and
   * "about 39% full" where another model counted the tokens. */
  share: string;
  /** The tokens the conversation takes, of those the room holds: "3,214 of 8,192
   * tokens". */
  count: string;
  /** Whether the share is `NEARLY_FULL` or more. */
  nearlyFull: boolean;
}

/** What the meter says of the conversation `messages`, which `open` stands after when
 * it ends with a question (the turn that last tried to answer it), for `model`, the
 * model that answers: the reader's choice, or the one that costs nothing while a usage
 * limit is reached.
 *
 * The newest figure, whichever model counted it, over the room of `model`, and never over
 * that of a model that stood in for it, or of whichever answered last: the reader sees
 * which model they chose, and not which one a line is about. Where another model than
 * `model` counted the figure (`answeredBy`), the share says "about", but for "under 1%",
 * a bound that is loose already. Nothing while no turn has a figure, or before the models
 * are known. A turn that is running, was stopped or failed has no figure, and the one
 * before it stands. */
export function contextFill(
  messages: ChatMessage[],
  open: Turn | null,
  model: Model | null,
): ContextFill | null {
  const counted = newestCounted(messages, open);
  if (counted === null || model === null) {
    return null;
  }
  const { tokens } = counted;
  const window = model.context_window;
  const { percent, label } = shareOf(tokens, window);
  const about = counted.model !== model.id && !label.startsWith("under");
  return {
    percent,
    share: `${about ? "about " : ""}${label} full`,
    count: `${WHOLE.format(tokens)} of ${WHOLE.format(window)} tokens`,
    nearlyFull: percent >= NEARLY_FULL,
  };
}

/** A turn's figure: the tokens its conversation takes, as `model`, the one that answered
 * it, counts them. */
interface Figure {
  model: string;
  tokens: number;
}

/** The newest figure of the conversation: `open`'s when the conversation ends with a
 * question, then each answer's from the newest back. */
function newestCounted(
  messages: ChatMessage[],
  open: Turn | null,
): Figure | null {
  const asked = messages.at(-1)?.role === "user" ? figureOf(open) : null;
  if (asked !== null) {
    return asked;
  }
  for (let index = messages.length - 1; index >= 0; index--) {
    const message = messages[index];
    const figure = message === undefined ? null : figureOf(turnOf(message));
    if (figure !== null) {
      return figure;
    }
  }
  return null;
}

/** A turn's figure, if it has one: a turn that runs, was stopped or failed has none. */
function figureOf(turn: Turn | null): Figure | null {
  return turn !== null && typeof turn.context_tokens === "number"
    ? { model: answeredBy(turn), tokens: turn.context_tokens }
    : null;
}
