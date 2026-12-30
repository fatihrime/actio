"use client";

import { useEffect, useEffectEvent, useRef } from "react";

import { Notice, NoticeButton } from "@/components/notice";
import { atTime, saidInHours, timeLeft, useNow } from "@/lib/time";

const SECOND_MS = 1000;

/** What the notice of a wait is given, whichever refusal it is of. */
interface Waits {
  /** When the wait is over, by this browser's clock. */
  until: number;
  onDismiss: () => void;
  /** The wait is over. `hadKeyboard` says whether the keyboard was on the notice's
   * button, which goes with it. */
  onOver: (hadKeyboard: boolean) => void;
}

/** Said where questions are written when a question was refused for now: no model of
 * those that could answer it, the model asked and those that stand in for it, has
 * budget left for it, by Actio's count of what its models' providers take
 * (`waitOf` in `lib/chat/outcomes.ts`). The wait counts down (`CountedDown`).
 *
 * It names the model it refused, by its title, and says "a limit", one model's
 * provider's: another model on offer may answer the same question at once. So where
 * the picker is on the page, it says that another can be chosen, by what the page
 * offers alone, and never by what the list says of the other models (ADR 0021,
 * revision "a refusal for now names the model asked"). The model named is the one
 * refused, whichever is chosen meanwhile. The advice comes after the timer, outside it:
 * "Try again in 12 minutes, or choose another model." */
export function RefusedForNow({
  title,
  choice,
  ...waits
}: Waits & {
  /** The title of the model the refusal refused, or nothing when the page has no
   * model of its id. */
  title: string | null;
  /** Whether another model can be chosen: the picker is on the page. */
  choice: boolean;
}) {
  return (
    <CountedDown
      {...waits}
      says={`${title ?? "The model"} can’t take this message right now.`}
      why="This installation has reached a limit of its models’ providers. "
      advice={choice ? ", or choose another model" : ""}
    />
  );
}

/** Said in the same place when a question was one of too many in a short time: the pace
 * of its account refused it, whichever model was asked, so no model is named, and none is
 * advised (ADR 0021, revision of 2026-12-30). In the API's own first words for it, which
 * the channels say too. The wait counts down as a refusal's for now does. */
export function TooManyMessages(waits: Waits) {
  return <CountedDown {...waits} says="Too many messages in a short time." />;
}

/** The notice of a refused question whose wait counts down, in the place of the API's
 * words, whose wait would stand still. It goes by itself when the wait is over. Nothing is
 * sent then, or kept from being sent before: the question waits in the box for its writer,
 * and where it is a model's budget that it waits for, a shorter one may be taken sooner.
 *
 * The clock is read here, every second, and not by the conversation around the notice,
 * which would be drawn again with it. It is looked at, not counted: after a computer
 * slept, the next look is right.
 *
 * A screen reader says the first sentence once, as a status. The time left is a timer
 * beside it, which it reads when asked for, and not at every second (ADR 0021). While
 * the time left is said in hours or days, as of a model with a budget for the day, the
 * time of day stands before it, outside the timer, as at a usage limit: "Try again at
 * 2:30 PM, in 4 hours 59 minutes." While it is said in minutes or seconds, the time of
 * day isn't: "Try again in 12 minutes." The two change together (ADR 0021, revision of
 * 2026-11-30). */
function CountedDown({
  until,
  says,
  why = "",
  advice = "",
  onDismiss,
  onOver,
}: Waits & {
  /** What a screen reader is told: that the question was refused. */
  says: string;
  /** Why, before what to do, where the first sentence doesn't say it, with the space that
   * parts the two. */
  why?: string;
  /** What can be done besides waiting, after the time left. */
  advice?: string;
}) {
  const now = useNow(SECOND_MS);
  const over = now >= until;
  const left = until - now;
  // `NoticeButton` takes no ref: whether the keyboard is on it is asked of what holds
  // the notice, in which it is the one thing that can have the keyboard.
  const here = useRef<HTMLDivElement>(null);
  const end = useEffectEvent(() => {
    onOver(here.current?.contains(document.activeElement) ?? false);
  });
  useEffect(() => {
    if (over) {
      end();
    }
  }, [over]);
  return (
    <div ref={here}>
      <Notice
        tone="warning"
        changing
        actions={<NoticeButton onClick={onDismiss}>Dismiss</NoticeButton>}
      >
        <p role="status" className="font-medium">
          {says}
        </p>
        <p>
          {why}Try again{" "}
          {saidInHours(left) && `${atTime(new Date(until), new Date(now))}, `}
          <span role="timer">in {timeLeft(left)}</span>
          {advice}.
        </p>
      </Notice>
    </div>
  );
}
