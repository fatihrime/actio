"use client";

import { useEffectEvent, useLayoutEffect, useRef } from "react";
import type { RefObject } from "react";

import { Notice, NoticeButton } from "@/components/notice";
import type { Model, Usage } from "@/lib/api/client";
import { atTime, timeLeft, useNow } from "@/lib/time";
import type { Passed, Reached } from "@/lib/usage";

const SECOND_MS = 1000;
const MINUTE_MS = 60_000;

/** Said where questions are written, while a usage limit is reached: which limit,
 * when it starts over and how long that is, and the models that cost nothing and can
 * answer until then. Once one of those answers, it says that instead.
 *
 * It goes by itself, when the limit's window starts over, or when a read of the usage
 * names another plan, and its buttons go with it: the keyboard then goes on the box, and
 * from one of them alone. */
export function LimitReached({
  reached,
  standIn,
  offers,
  onCarryOn,
  boxRef,
}: {
  reached: Reached;
  /** The model that costs nothing and answers meanwhile, once one was chosen. */
  standIn: Model | null;
  /** The models that cost nothing, to choose from. */
  offers: Model[];
  onCarryOn: (model: Model) => void;
  /** The box questions are written in, where a refused one waits. */
  boxRef: RefObject<HTMLTextAreaElement | null>;
}) {
  // Whether the keyboard is on a button is asked of the notice, in which they are the one
  // thing that can have it, as it goes and while it is still on the page. Both elements
  // are asked for then, and not as the notice comes: in a conversation that is opened at
  // the limit the box comes after it.
  const here = useRef<HTMLDivElement>(null);
  const going = useEffectEvent(() => {
    if (here.current?.contains(document.activeElement) === true) {
      boxRef.current?.focus();
    }
  });
  useLayoutEffect(
    () => () => {
      going();
    },
    [],
  );
  const limit = `You’ve reached your usage limit for this ${reached.window}.`;
  if (standIn !== null) {
    return (
      <Notice changing>
        <p role="status" className="font-medium">
          {standIn.title} is answering, at no cost.
        </p>
        <p>
          {limit} <Resets at={reached.resetsAt} />
        </p>
      </Notice>
    );
  }
  return (
    <Notice
      ref={here}
      tone="warning"
      changing
      actions={
        offers.length === 0
          ? undefined
          : offers.map((model) => (
              <NoticeButton
                key={model.id}
                onClick={() => {
                  onCarryOn(model);
                }}
              >
                Use {model.title} (free)
              </NoticeButton>
            ))
      }
    >
      <p role="status" className="font-medium">
        {limit}
      </p>
      <p>
        <Resets at={reached.resetsAt} />
      </p>
    </Notice>
  );
}

/** "It resets at 2:30 PM, in 4 hours 59 minutes." The time left changes every second:
 * it is a timer, which a screen reader reads when asked and not at every change. */
function Resets({ at }: { at: Date }) {
  const now = useNow(SECOND_MS);
  return (
    <>
      It resets {atTime(at, new Date(now))},{" "}
      <span role="timer">in {timeLeft(at.getTime() - now)}</span>.
    </>
  );
}

/** Said once when a share of a usage limit has been passed: the API's warning, kept
 * until it is dismissed or the next question is sent. */
export function UsagePassed({
  passed,
  read,
  onDismiss,
}: {
  passed: Passed[];
  /** The counts as last read: they say when each window starts over. */
  read: Usage | null;
  onDismiss: () => void;
}) {
  const now = useNow(MINUTE_MS);
  if (passed.length === 0) {
    return null;
  }
  return (
    <Notice
      tone={passed.some((one) => one.percent >= 90) ? "warning" : "plain"}
      actions={<NoticeButton onClick={onDismiss}>Dismiss</NoticeButton>}
    >
      {passed.map((one) => {
        const resetsAt =
          read?.windows.find((window) => window.name === one.window)
            ?.resets_at ?? null;
        return (
          <p key={one.window}>
            You’ve used over {one.percent}% of your usage limit for this{" "}
            {one.window}.
            {resetsAt !== null &&
              ` It resets ${atTime(new Date(resetsAt), new Date(now))}.`}
          </p>
        );
      })}
    </Notice>
  );
}
