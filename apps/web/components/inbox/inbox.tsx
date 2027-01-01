"use client";

import { useCallback, useLayoutEffect, useRef, useState } from "react";

import { Panel, TEXT_LINK } from "@/components/account/form";
import { InAppLink } from "@/components/in-app-link";
import { SessionStatus } from "@/components/session-status";
import type { HandedBack } from "@/lib/api/client";
import { keyboardLost } from "@/lib/keyboard";
import { go, INBOX, LOGIN } from "@/lib/location";
import type { Session } from "@/lib/session";
import { useNow } from "@/lib/time";

import { OneChat } from "./chat";
import { Chats } from "./chats";

/** How often the inbox looks at the clock: whether something was today is the only thing
 * in it that depends on it. */
const MINUTE_MS = 60_000;

/** The inbox (ADR 0088): the chats of the installation's channels that asked for a
 * person, or the one of them the address names.
 *
 * What stands there depends on whose session this browser has:
 *
 * - nobody's yet: what stands anywhere then;
 * - a guest's: that the inbox is for an account. Nothing of it is asked of the API;
 * - an account's: the inbox. It is asked for whatever the plan is taken to say, since the
 *   API alone knows who may: one whose plan doesn't include it is told so in its words.
 */
export function Inbox({
  session,
  chat,
  onStartOver,
  keyboardToMain,
}: {
  session: Session;
  /** The chat the address names, or nothing for the list. */
  chat: string | null;
  /** Called when this browser's session turns out to have ended. */
  onStartOver: () => void;
  /** Put the keyboard on the page's `main`, which this stands in. */
  keyboardToMain: () => void;
}) {
  const { me, holder } = session;
  if (me === undefined) {
    return <SessionStatus session={session} keyboardToMain={keyboardToMain} />;
  }
  if (me.is_guest) {
    return (
      <Panel title="Inbox">
        <p>The inbox is for an account whose plan includes it.</p>
        <p>
          <InAppLink
            href={LOGIN}
            onFollow={keyboardToMain}
            className={TEXT_LINK}
          >
            Log in
          </InAppLink>{" "}
          if you have one.
        </p>
      </Panel>
    );
  }
  // One session's: nothing of it outlives the session it was read in.
  return (
    <AccountsInbox
      key={holder}
      holder={holder}
      chat={chat}
      onStartOver={onStartOver}
      keyboardToMain={keyboardToMain}
    />
  );
}

/** The inbox of an account: the list, or one chat. What came of handing a chat back is
 * held here, above both, since the list says it and the chat learns it. */
function AccountsInbox({
  holder,
  chat,
  onStartOver,
  keyboardToMain,
}: {
  holder: string | null;
  chat: string | null;
  onStartOver: () => void;
  keyboardToMain: () => void;
}) {
  // One reading of the clock for everything in the place, so that two times on it never
  // say "today" of two days.
  const now = useNow(MINUTE_MS);
  const [said, setSaid] = useState<string | null>(null);
  // Said once: gone when another chat is opened.
  const [last, setLast] = useState(chat);
  if (last !== chat) {
    setLast(chat);
    if (chat !== null) {
      setSaid(null);
    }
  }

  const handedBack = useRef(false);
  const onHandedBack = useCallback(({ told }: HandedBack) => {
    handedBack.current = true;
    setSaid(
      told
        ? "The chat was handed back to the AI assistant."
        : "The chat was handed back, but it couldn’t be told that the AI assistant answers again.",
    );
    go(INBOX, { replace: true });
  }, []);
  // The chat goes whole, and with it what the keyboard was on, if it was on anything of
  // it: then it goes on `main`. Put elsewhere while the chat was handed back, as on a
  // title in the list of conversations, it stays there.
  useLayoutEffect(() => {
    if (chat === null && handedBack.current) {
      handedBack.current = false;
      if (keyboardLost()) {
        keyboardToMain();
      }
    }
  }, [chat, keyboardToMain]);

  return chat === null ? (
    <Chats
      holder={holder}
      now={now}
      said={said}
      onStartOver={onStartOver}
      keyboardToMain={keyboardToMain}
    />
  ) : (
    // Keyed by the chat: what was typed or said in one is never another's.
    <OneChat
      key={chat}
      holder={holder}
      id={chat}
      now={now}
      onHandedBack={onHandedBack}
      onStartOver={onStartOver}
      keyboardToMain={keyboardToMain}
    />
  );
}
