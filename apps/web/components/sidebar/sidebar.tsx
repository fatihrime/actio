"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { flushSync } from "react-dom";

import { InAppLink } from "@/components/in-app-link";
import { Notice, NoticeButton } from "@/components/notice";
import { UsageMeter } from "@/components/usage/meter";
import { ApiProblem } from "@/lib/api/client";
import type { Conversations } from "@/lib/chat/list";
import { explain } from "@/lib/chat/outcomes";
import type { Search } from "@/lib/chat/search";
import { keyboardLost, keyboardTo } from "@/lib/keyboard";
import { conversationPath, INBOX, INSTRUCTIONS, SIGNUP } from "@/lib/location";
import type { Place } from "@/lib/location";
import type { UsageLimits } from "@/lib/usage";

import { OlderOnes } from "./older";
import { Row } from "./row";
import { Found, SearchBox } from "./search";
import { ThemeChoice } from "./theme";

/** The list of the caller's conversations, most recently active first: open one,
 * rename it, delete it. Over it, a box to search them, and while words are searched for,
 * what was found in the list's place. Under it, the link to the inbox, for whoever may
 * open it, how much of the usage limits is used, the link to the instructions, which are
 * a guest's too, and last, whether the page is light or dark.
 *
 * The list, the search and the usage are read by the page around it, which also knows
 * when to read them again (`lib/chat/list.ts`, `lib/chat/search.ts`, `lib/usage.ts`).
 * What is shown here is always what the server said last.
 */
export function Sidebar({
  list,
  search,
  usage,
  current,
  at,
  takesFocus = false,
  guest,
  onChosen,
  onSought,
  onDeleted,
  onKeyboardLost,
}: {
  list: Conversations;
  search: Search;
  usage: UsageLimits;
  /** The conversation on the page, if the server has it. */
  current: string | null;
  /** What is on the page: the inbox, its list or one of its chats, and the instructions
   * have their link here. */
  at: Place["kind"];
  /** Whether the keyboard goes to the list when it appears: when it was just asked
   * for, and lies over everything else. */
  takesFocus?: boolean;
  /** Whether the list is a guest's, and goes with the guest after a day. */
  guest: boolean;
  /** Called when a link in the list, or under it, has taken the page somewhere else. */
  onChosen: () => void;
  /** Called when a found row has taken the page to its conversation, with the message of it
   * that was found, where one was: the conversation is to open at that. */
  onSought: (conversation: string, message: string) => void;
  /** Called after a conversation was deleted, with its id. */
  onDeleted: (id: string) => void;
  /** Called once a delete is drawn that left the keyboard on nothing, where this list has
   * left the page by then: where the keyboard goes is the page's to say, which knows whether
   * another list is there, brought back meanwhile. */
  onKeyboardLost: () => void;
}) {
  // What went wrong with the last rename or delete. A failure to read the list is the
  // list's own (`list.error`).
  const [problem, setProblem] = useState<unknown>(null);
  const region = useRef<HTMLElement>(null);
  const rows = useRef<HTMLUListElement>(null);
  const { items } = list;

  const searchBox = useRef<HTMLInputElement>(null);
  const searching = search.words !== "";
  // What was found is seen from its first row, wherever its reader was in the list, or in
  // what other words had found, and so is the list after it.
  const scroller = useRef<HTMLDivElement>(null);
  const foundBy = search.found?.by ?? null;
  useLayoutEffect(() => {
    if (scroller.current !== null) {
      scroller.current.scrollTop = 0;
    }
  }, [foundBy]);

  useEffect(() => {
    if (takesFocus) {
      keyboardToRegion(region.current);
    }
  }, [takesFocus]);

  // "Try again" goes with its notice once the list is read: the keyboard, which was on
  // it, goes on the list's region. While the list still can't be read, the notice and
  // its button stay, and so does the keyboard.
  const triedAgain = useRef(false);
  const unread = list.error !== null;
  useLayoutEffect(() => {
    if (!unread && triedAgain.current) {
      triedAgain.current = false;
      if (keyboardLost()) {
        keyboardToRegion(region.current);
      }
    }
  }, [unread]);

  async function rename(id: string, title: string): Promise<boolean> {
    setProblem(null);
    try {
      await list.rename(id, title);
      return true;
    } catch (error) {
      setProblem(error);
      if (error instanceof ApiProblem && error.status === 404) {
        list.refresh(); // deleted meanwhile, in another window
      }
      return false;
    }
  }

  async function remove(id: string): Promise<boolean> {
    setProblem(null);
    // Where the keyboard goes when the row it is on is gone: the row that takes its
    // place, the one before it, or the list as a whole.
    const at = items?.findIndex((item) => item.id === id) ?? -1;
    const neighbour = items?.[at + 1] ?? items?.[at - 1];
    try {
      await list.remove(id);
    } catch (error) {
      setProblem(error);
      return false;
    }
    // Drawn at once, before the keyboard is asked for: the row is gone by then, and so is
    // the box of the conversation, if that was the one on the page, and what the keyboard
    // was on with either leaves it on nothing. Put elsewhere while the server was asked, as
    // in the box of another conversation, it stays there: taken from it, the rest of what
    // its reader types would go nowhere. And this list itself may be gone: over a narrow
    // window's chat it goes with the conversation on the page, and its reader may have put
    // it away meanwhile, and brought another one back. Then it is the page's to say where
    // the keyboard goes.
    flushSync(() => {
      onDeleted(id);
    });
    if (keyboardLost()) {
      const link =
        neighbour === undefined
          ? null
          : region.current?.querySelector<HTMLElement>(
              `a[href="${conversationPath(neighbour.id)}"]`,
            );
      if (region.current === null) {
        onKeyboardLost();
      } else if (link === null || link === undefined) {
        keyboardToRegion(region.current);
      } else {
        link.focus();
      }
    }
    return true;
  }

  return (
    <>
      {/* It takes the keyboard only while the page has put it there, and has no `tabindex`
          of its own, as `main` (`ChatApp`): with one it took it at every press on words in
          it, and the keys that scroll then scrolled nothing of the list (`keyboardTo`).

          Its outline, inside its edge, which what is around it would cut off, shows
          where the browser says that the keyboard is to be shown: after a key, not
          after a press of the pointer. It keeps a height of its own, for its heading, the
          search's box and a row: in a window too low for that and for what stands under
          the list, that part gives way and scrolls (below), and the heading and the box
          never lie over it. */}
      <nav
        ref={region}
        aria-labelledby="conversations-heading"
        className="flex min-h-32 flex-1 flex-col focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <h2
          id="conversations-heading"
          className="shrink-0 px-5 pt-4 pb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase"
        >
          Conversations
        </h2>
        <SearchBox
          key={search.holder}
          boxRef={searchBox}
          words={search.words}
          searchFor={search.searchFor}
        />
        <div
          ref={scroller}
          className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2 pb-3"
        >
          {problem !== null && (
            <Notice
              tone="warning"
              actions={
                <NoticeButton
                  onClick={() => {
                    setProblem(null);
                    // The button goes with its notice.
                    keyboardToRegion(region.current);
                  }}
                >
                  Dismiss
                </NoticeButton>
              }
            >
              {explain(problem)}
            </Notice>
          )}
          {searching ? (
            <Found
              search={search}
              current={current}
              onChosen={onChosen}
              onSought={onSought}
              boxRef={searchBox}
            />
          ) : (
            <>
              {list.error !== null && (
                <Notice
                  tone="warning"
                  actions={
                    <NoticeButton
                      onClick={() => {
                        triedAgain.current = true;
                        list.refresh();
                      }}
                    >
                      Try again
                    </NoticeButton>
                  }
                >
                  <p className="font-medium">The list couldn’t be read.</p>
                  <p>{explain(list.error)}</p>
                </Notice>
              )}
              {items === null ? (
                list.error === null && (
                  <p
                    role="status"
                    className="px-3 py-2 text-sm text-muted-foreground"
                  >
                    Loading…
                  </p>
                )
              ) : items.length === 0 ? (
                <p className="px-3 py-2 text-sm text-muted-foreground">
                  No conversations yet. What you ask is kept here.
                </p>
              ) : (
                <ul ref={rows} className="space-y-0.5">
                  {items.map((item) => (
                    <Row
                      key={item.id}
                      conversation={item}
                      current={item.id === current}
                      onOpen={onChosen}
                      onRename={(title) => rename(item.id, title)}
                      onDelete={() => remove(item.id)}
                    />
                  ))}
                </ul>
              )}
              {/* There from the list's first draw, before there are rows, in sight or not. */}
              <OlderOnes
                rows={rows}
                more={list.more}
                reading={list.readingMore}
                onShow={list.showMore}
              />
            </>
          )}
        </div>
      </nav>
      {/* Under the list, not in it: the list holds conversations and nothing else. As high
          as what it holds, and where the window is too low for that and for the list's own
          height, it gives way and scrolls by itself: left to run past the column, it made
          the page itself scroll, a guest's in a window under 405 px high. A box of its own
          only in a low window (the variant in app/globals.css): in a higher one its parts
          stand in the column themselves, as they did, so that no box grows upward when the
          usage arrives, which a browser counts as a shift of the layout. */}
      <div className="contents low:block low:min-h-0 low:overflow-y-auto">
        {/* The inbox's link comes with the usage's reading, as the meter does, between the
            list and the choice of a light or dark page, which is last from the first: the
            list never starts or stops being last. */}
        {usage.read?.inbox === true && (
          <PlaceLink href={INBOX} here={at === "inbox"} onFollow={onChosen}>
            Inbox
          </PlaceLink>
        )}
        <UsageMeter usage={usage} />
        {guest && (
          <p className="shrink-0 border-t border-border px-5 py-3 text-xs text-muted-foreground">
            You are a guest: these conversations are kept for a day.{" "}
            <InAppLink
              href={SIGNUP}
              onFollow={onChosen}
              className="font-medium text-foreground underline underline-offset-2"
            >
              Sign up
            </InAppLink>{" "}
            to keep them.
          </p>
        )}
        {/* There from the list's first draw, for a guest too, and under everything that
            comes later: nothing that arrives moves it. */}
        <PlaceLink
          href={INSTRUCTIONS}
          here={at === "instructions"}
          onFollow={onChosen}
        >
          Instructions
        </PlaceLink>
        <ThemeChoice />
      </div>
    </>
  );
}

/** Put the keyboard on the list's region, as it is on the page: where there is one. */
function keyboardToRegion(region: HTMLElement | null): void {
  if (region !== null) {
    keyboardTo(region);
  }
}

/** A link under the list to a place of its own beside it, which is the current page while
 * the page is there (`here`). */
function PlaceLink({
  href,
  here,
  onFollow,
  children,
}: {
  href: string;
  here: boolean;
  onFollow: () => void;
  children: ReactNode;
}) {
  return (
    <div className="shrink-0 border-t border-border px-2 py-2">
      <InAppLink
        href={href}
        onFollow={onFollow}
        aria-current={here ? "page" : undefined}
        // Its ground and its line, as a row of the list has them (row.tsx).
        className="block rounded-lg px-3 py-2 text-sm hover:bg-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring aria-[current=page]:bg-muted aria-[current=page]:font-medium forced-colors:border forced-colors:border-background forced-colors:aria-[current=page]:border-current"
      >
        {children}
      </InAppLink>
    </div>
  );
}
