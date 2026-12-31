import { createContext, use } from "react";

import { ThumbIcon } from "@/components/icons";
import type { Rating } from "@/lib/api/client";
import { feedbackOf } from "@/lib/chat/messages";
import type { ChatMessage } from "@/lib/chat/messages";

/** What a press on one of the two buttons under an answer does: has the server keep
 * `rating` as what is said of `answer`, a message's id, or, with `null`, nothing any more,
 * from `pressed`, the button that was pressed. */
export type GiveFeedback = (
  answer: string,
  rating: Rating | null,
  pressed: HTMLButtonElement,
) => void;

/** What a press on the buttons does (ADR 0100). Given to the conversation's messages by
 * `Chat`, and read by `Feedback` alone. A context, and no property of `Message`, as
 * `ShowsVersion` is, but there while an answer is being written in the conversation too: a
 * press asks for nothing that waits for that. `null` where nobody gives one: a press then
 * does nothing. */
export const GivesFeedback = createContext<GiveFeedback | null>(null);

/** "Good answer" and "Bad answer", two thumbs, under an answer: a press says it of the
 * answer, and a press on the one that is pressed takes it back. Which is pressed is what
 * the server last said (`feedbackOf`), so a press shows once the server keeps it, and not
 * before (`Chat`).
 *
 * They stand under their answer, never in its article, which is the model's words alone,
 * after which of its versions it is and in one line with that, quiet as that is (`Took` in
 * message.tsx). No group is around the two: each one's name says what it does, and every
 * answer of a long conversation has them. Pressed, a thumb is filled, and has the colour of
 * the page's words: told apart by its shape, and never by a colour or a ground alone, where
 * a system's colours take the place of the page's.
 *
 * Never disabled, also while the server hasn't answered: a button that is loses the
 * keyboard. A press meanwhile asks nothing (`Chat`). */
export function Feedback({ answer }: { answer: ChatMessage }) {
  return (
    <>
      <Thumb answer={answer} rating="good" name="Good answer" />
      <Thumb answer={answer} rating="bad" name="Bad answer" />
    </>
  );
}

function Thumb({
  answer,
  rating,
  name,
}: {
  answer: ChatMessage;
  rating: Rating;
  name: string;
}) {
  const give = use(GivesFeedback);
  const said = feedbackOf(answer) === rating;
  return (
    <button
      type="button"
      aria-label={name}
      title={name}
      aria-pressed={said}
      onClick={(event) => {
        give?.(answer.id, said ? null : rating, event.currentTarget);
      }}
      className="flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring aria-pressed:text-foreground"
    >
      <ThumbIcon down={rating === "bad"} filled={said} />
    </button>
  );
}
