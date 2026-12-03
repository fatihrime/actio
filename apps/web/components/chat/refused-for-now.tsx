"use client";

import { useEffect, useEffectEvent, useRef } from "react";

import { Notice, NoticeButton } from "@/components/notice";
import { atTime, saidInHours, timeLeft, useNow } from "@/lib/time";

const SECOND_MS = 1000;

/** Said where questions are written when a question was refused for now: no model of
 * those that could answer it, the model asked and those that stand in for it, has
 * budget left for it, by Actio's count of what its models' providers take
 * (`refusedForNow` in `lib/chat/outcomes.ts`). The time left counts down, and the
 * notice goes by itself when the wait is over. Nothing is sent then, or kept from being
 * sent before: the question waits in the box for its writer, and a shorter one may be
 * taken sooner.
 *
 * It names the model it refused, by its title, and says "a limit", one model's
 * provider's: another model on offer may answer the same question at once. So where
 * the picker is on the page, it says that another can be chosen, by what the page
 * offers alone, and never by what the list says of the other models (ADR 0021,
 * revision "a refusal for now names the model asked"). The model named is the one
 * refused, whichever is chosen meanwhile.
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
 * 2026-11-30). The advice comes after the timer, outside it: "Try again in 12 minutes,
 * or choose another model." */
export function RefusedForNow({
  until,
  title,
  choice,
  onDismiss,
  onOver,
}: {
  /** When the wait is over, by this browser's clock. */
  until: number;
  /** The title of the model the refusal refused, or nothing when the page has no
   * model of its id. */
  title: string | null;
  /** Whether another model can be chosen: the picker is on the page. */
  choice: boolean;
  onDismiss: () => void;
  /** The wait is over. `hadKeyboard` says whether the keyboard was on the notice's
   * button, which goes with it. */
  onOver: (hadKeyboard: boolean) => void;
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
          {title ?? "The model"} can’t take this message right now.
        </p>
        <p>
          This installation has reached a limit of its models’ providers. Try
          again{" "}
          {saidInHours(left) && `${atTime(new Date(until), new Date(now))}, `}
          <span role="timer">in {timeLeft(left)}</span>
          {choice && ", or choose another model"}.
        </p>
      </Notice>
    </div>
  );
}
