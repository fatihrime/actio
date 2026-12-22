"use client";

// What the inbox says when it couldn't be read, its list or one of its chats.
import { useLayoutEffect, useRef } from "react";

import { Notice, NoticeButton } from "@/components/notice";
import { explain, isSessionEnd } from "@/lib/chat/outcomes";
import { keyboardLost } from "@/lib/keyboard";

/** What stands in the inbox's place while nothing of it is this session's to see
 * (`isShut`): the plan doesn't include it, in the API's words, or the session has
 * ended. Nothing that was read before stays. */
export function Shut({
  error,
  onStartOver,
}: {
  error: unknown;
  onStartOver: () => void;
}) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-10">
      <h2 className="text-2xl font-semibold tracking-tight">Inbox</h2>
      <Notice
        tone="warning"
        actions={
          isSessionEnd(error) ? (
            <NoticeButton onClick={onStartOver}>
              Start a new session
            </NoticeButton>
          ) : undefined
        }
      >
        {explain(error)}
      </Notice>
    </div>
  );
}

/** The notice of a reading that failed. What was read before stays on the page under it,
 * and nothing is read again until the button is pressed, or the window is returned
 * to. */
export function Unread({
  error,
  onTryAgain,
}: {
  error: unknown;
  onTryAgain: () => void;
}) {
  return (
    <Notice
      tone="warning"
      actions={<NoticeButton onClick={onTryAgain}>Try again</NoticeButton>}
    >
      <p className="font-medium">The inbox couldn’t be read.</p>
      <p>{explain(error)}</p>
    </Notice>
  );
}

/** What the button of `Unread` does: it reads again, and once its notice has gone with
 * what that brought, puts the keyboard on `main` where it would be on nothing. While it
 * still can't be read, the notice and its button stay, with the keyboard. `unread` is
 * whether the notice is on the page. */
export function useTryAgain(
  unread: boolean,
  readAgain: () => void,
  keyboardToMain: () => void,
): () => void {
  const triedAgain = useRef(false);
  useLayoutEffect(() => {
    if (!unread && triedAgain.current) {
      triedAgain.current = false;
      if (keyboardLost()) {
        keyboardToMain();
      }
    }
  }, [unread, keyboardToMain]);
  return () => {
    triedAgain.current = true;
    readAgain();
  };
}
