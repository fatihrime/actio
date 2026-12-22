"use client";

import { InAppLink } from "@/components/in-app-link";
import { Notice } from "@/components/notice";
import type { InboxChat } from "@/lib/api/client";
import { CHANNELS, isShut, useInbox, whoHas } from "@/lib/inbox";
import type { Holds } from "@/lib/inbox";
import { inboxChatPath } from "@/lib/location";
import { atTime } from "@/lib/time";

import { Shut, Unread, useTryAgain } from "./unread";

/** Who has a chat, as its row says it. */
const HELD: Record<Holds, string> = {
  nobody: "Waiting for a person",
  you: "Taken over by you",
  another: "Taken over by another account",
};

/** The inbox's list: the chats that asked for a person, in the API's order, each a link
 * that opens it. */
export function Chats({
  holder,
  now,
  said,
  onStartOver,
  keyboardToMain,
}: {
  holder: string | null;
  now: number;
  /** What came of handing a chat back just now, if one was. */
  said: string | null;
  onStartOver: () => void;
  keyboardToMain: () => void;
}) {
  const { read, error, refresh } = useInbox(holder);
  const shut = isShut(error);
  const unread = error !== null && !shut;
  const tryAgain = useTryAgain(unread, refresh, keyboardToMain);

  if (shut) {
    return <Shut error={error} onStartOver={onStartOver} />;
  }
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      {/* Spaced by the gap of a column, and no margin of one child after another: what
          comes after the rows is there from when they are, and hidden until it is said
          (ADR 0015, revision "nothing is added after an element that holds much"). */}
      <section
        aria-labelledby="inbox-heading"
        className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-10"
      >
        <h2
          id="inbox-heading"
          className="text-2xl font-semibold tracking-tight"
        >
          Inbox
        </h2>
        <p className="text-sm text-muted-foreground">
          The chats on your channels that asked for a person, the one that asked
          first at the top.
        </p>
        {said !== null && <Notice>{said}</Notice>}
        {unread && <Unread error={error} onTryAgain={tryAgain} />}
        {read === null ? (
          !unread && (
            <p role="status" className="text-sm text-muted-foreground">
              Loading the inbox…
            </p>
          )
        ) : read.chats.length === 0 ? (
          <p>No chat is waiting for a person.</p>
        ) : (
          <>
            <ul aria-label="Chats that asked for a person">
              {read.chats.map((chat) => (
                <ChatRow
                  key={chat.id}
                  chat={chat}
                  now={now}
                  onFollow={keyboardToMain}
                />
              ))}
            </ul>
            <p hidden={!read.more} className="text-sm text-muted-foreground">
              More chats asked than are listed here: they asked later than
              these.
            </p>
          </>
        )}
      </section>
    </div>
  );
}

/** One chat of the list: its channel, when it asked, who has it, and the beginning of
 * what it wrote to ask, a stranger's words, as text. */
function ChatRow({
  chat,
  now,
  onFollow,
}: {
  chat: InboxChat;
  now: number;
  onFollow: () => void;
}) {
  return (
    <li className="border-t border-border py-1">
      <InAppLink
        href={inboxChatPath(chat.id)}
        onFollow={onFollow}
        className="block space-y-1 rounded-lg px-3 py-2 text-sm hover:bg-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <div className="flex flex-wrap justify-between gap-x-4">
          <p className="font-medium">{CHANNELS[chat.channel]}</p>
          <p className="text-muted-foreground">
            Asked {atTime(new Date(chat.asked_at), new Date(now))}
          </p>
        </div>
        <p className="text-muted-foreground">{HELD[whoHas(chat)]}</p>
        {chat.request === null ? (
          <p className="text-muted-foreground">
            What it wrote to ask wasn’t kept.
          </p>
        ) : (
          <p className="wrap-break-word">{chat.request}</p>
        )}
      </InAppLink>
    </li>
  );
}
