"use client";

import {
  Component,
  memo,
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { KeyboardEvent, ReactNode, RefObject } from "react";

import { CrossIcon } from "@/components/icons";
import { InAppLink } from "@/components/in-app-link";
import { Notice, NoticeButton } from "@/components/notice";
import type { FoundConversation, TextPiece } from "@/lib/api/client";
import { explain } from "@/lib/chat/outcomes";
import { ASKS_AFTER_MS, QUERY_MAX } from "@/lib/chat/search";
import type { FoundRows, Search } from "@/lib/chat/search";
import { isInputMethods, keyboardLost } from "@/lib/keyboard";
import { conversationPath } from "@/lib/location";

import { OlderOnes } from "./older";
import { labelOf } from "./row";

/** The box over the list of conversations, whose words are searched for: a moment after
 * they last changed, or at Enter.
 *
 * Its text is the browser's own, read from the element. The page writes it twice: as the
 * box comes onto the page, where words are searched for already, since the list was put
 * away and brought back; and when it is emptied, by its button or by Escape. A new session
 * has a new box: whoever draws it gives it the session as its key.
 *
 * Memoized: it is drawn again for what changes in it, and not with every draw of the page
 * around it, as when another conversation is opened. React writes some of an input's
 * attributes anew each time it draws one.
 */
export const SearchBox = memo(function SearchBox({
  boxRef,
  words,
  searchFor,
}: {
  /** The box itself, which the keyboard is put on from outside it too. */
  boxRef: RefObject<HTMLInputElement | null>;
  /** What is searched for as the box comes onto the page. */
  words: string;
  /** Search for what the box holds (`Search.searchFor`). */
  searchFor: (text: string) => void;
}) {
  // Given to the element once: what is searched for later came from it.
  const [atFirst] = useState(words);
  // Whether it holds anything, blank space too: then there is something to clear.
  const [holds, setHolds] = useState(words !== "");
  // What was typed and not asked for yet, and the timer that will ask for it.
  const waiting = useRef<{
    text: string;
    timer: ReturnType<typeof setTimeout>;
  } | null>(null);

  const ask = useCallback(
    (text: string) => {
      if (waiting.current !== null) {
        clearTimeout(waiting.current.timer);
        waiting.current = null;
      }
      searchFor(text);
    },
    [searchFor],
  );

  // A box that leaves the page asks at once for what it hasn't asked for yet: brought
  // back a moment later, it holds the words that are searched for.
  useLayoutEffect(
    () => () => {
      if (waiting.current !== null) {
        ask(waiting.current.text);
      }
    },
    [ask],
  );

  function typed(text: string) {
    setHolds(text !== "");
    if (text.trim() === "") {
      ask(text); // Nothing is asked of the server: the list is back at once.
      return;
    }
    if (waiting.current !== null) {
      clearTimeout(waiting.current.timer);
    }
    const timer = setTimeout(() => {
      ask(text);
    }, ASKS_AFTER_MS);
    waiting.current = { text, timer };
  }

  function clear() {
    const element = boxRef.current;
    if (element === null) {
      return;
    }
    // By the element's own `value`, by which React notes what the box holds: the same
    // words put into it again in one go are a change then.
    element.value = "";
    element.focus(); // the button goes with the words
    setHolds(false);
    ask("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (isInputMethods(event.nativeEvent)) {
      // Nobody else's either, as the list's that lies over a narrow window's chat, which
      // Escape puts away (`ChatApp`).
      event.stopPropagation();
      return;
    }
    if (event.key === "Enter") {
      ask(event.currentTarget.value);
    } else if (event.key === "Escape" && event.currentTarget.value !== "") {
      event.stopPropagation(); // the list itself stays as it is
      clear();
    }
  }

  return (
    <form
      role="search"
      onSubmit={(event) => {
        event.preventDefault(); // Enter has asked by then, and nothing is sent
      }}
      className="relative mx-2 mb-2 shrink-0"
    >
      <input
        ref={boxRef}
        type="text"
        // Not `type="search"`, which has a button and an Escape of its own in Chromium and
        // in Safari's engine, and neither in Firefox.
        role="searchbox"
        aria-label="Search the conversations"
        placeholder="Search"
        defaultValue={atFirst}
        maxLength={QUERY_MAX}
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="search"
        onChange={(event) => {
          typed(event.currentTarget.value);
        }}
        onKeyDown={onKeyDown}
        // The button's place is kept while it isn't there. Letters of 16 px under a
        // finger: iOS's Safari is known to zoom the page at a box with smaller ones,
        // and not to zoom back (no browser here shows it).
        className="w-full rounded-lg border border-input bg-card py-1.5 pr-9 pl-3 text-sm outline-none placeholder:text-muted-foreground focus:border-ring focus:ring-2 focus:ring-ring/30 pointer-coarse:text-base"
      />
      {holds && (
        <button
          type="button"
          onClick={clear}
          aria-label="Clear the search"
          title="Clear the search"
          className="absolute inset-y-0 right-1 my-auto h-fit rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          <CrossIcon />
        </button>
      )}
    </form>
  );
});

/** What was found, in the place of the list's rows: how the search stands, a row for each
 * conversation found, and the way to older ones; or why the search couldn't be made. */
export function Found({
  search,
  current,
  onChosen,
  onSought,
  boxRef,
}: {
  search: Search;
  /** The conversation on the page, if the server has it. */
  current: string | null;
  /** Called when a row has opened its conversation. */
  onChosen: () => void;
  /** Called with a row's conversation and the message found in it, where one was, when the
   * row was pressed: the conversation is to open at that message. */
  onSought: (conversation: string, message: string) => void;
  /** The search's box, which the keyboard goes on after "Try again", and from a row that
   * goes, or the button for older ones with the last of them. */
  boxRef: RefObject<HTMLInputElement | null>;
}) {
  const { found, busy } = search;
  const rows = useRef<HTMLUListElement>(null);
  const older = useRef<OlderOnes>(null);
  if (search.error !== null) {
    return (
      <Failed
        error={search.error}
        onTryAgain={search.tryAgain}
        boxRef={boxRef}
      />
    );
  }
  return (
    <RowsThatGo rows={rows} older={older} boxRef={boxRef}>
      <p role="status" className="px-3 py-2 text-sm text-muted-foreground">
        {standing(found)}
      </p>
      {found !== null && found.items.length > 0 && (
        <>
          <ul
            ref={rows}
            aria-label="Conversations found"
            aria-busy={busy}
            className="space-y-0.5"
          >
            {found.items.map((item) => (
              <FoundRow
                key={item.id}
                conversation={item}
                current={item.id === current}
                onOpen={onChosen}
                onSought={onSought}
              />
            ))}
          </ul>
          {/* There with the rows, and out of sight while there are no older ones: the
              rows never start or stop being last in what scrolls (ADR 0015, revision
              "nothing is added after an element that holds much"). Held too while the rows
              are the search's before, whose older ones nobody asks for any more. */}
          <OlderOnes
            ref={older}
            rows={rows}
            more={found.more}
            stays
            reading={search.readingMore}
            held={busy}
            onShow={search.showMore}
          />
        </>
      )}
    </RowsThatGo>
  );
}

interface RowsProps {
  /** The rows, while there are any. */
  rows: RefObject<HTMLUListElement | null>;
  /** The button for older ones under them, which is there while they are. */
  older: RefObject<OlderOnes | null>;
  /** The search's box. */
  boxRef: RefObject<HTMLInputElement | null>;
  children: ReactNode;
}

/** What was found, around its rows, for as long as it stands in the list's place. A row that
 * goes with the keyboard on it, since other words found other rows, or none, or since the
 * same ones found it no more, leaves it on the search's box, and so does the button for older
 * ones, which goes with the last of the rows. A row that stays keeps it, and so does whatever
 * else has it. Where that button is only hidden, with the last page, it is on the page still,
 * and puts the keyboard on a row itself (`OlderOnes`).
 *
 * Whether it is on either is asked right before the page changes, as `OlderOnes` asks it of
 * its button, and a class for that alone, as that is: afterwards nobody tells of it in
 * Firefox and WebKit. Nor can a row ask it of itself as it goes, in the clean-up of an
 * effect: React's StrictMode runs that as the row comes too, when the button for older ones
 * may just have put the keyboard on it. */
class RowsThatGo extends Component<RowsProps> {
  /** The row's link, or the button, that the keyboard is on, if it is on one. */
  override getSnapshotBeforeUpdate(): Element | null {
    const { rows, older } = this.props;
    const on = document.activeElement;
    return rows.current?.contains(on) === true ||
      on === older.current?.button.current
      ? on
      : null;
  }

  override componentDidUpdate(
    _props: RowsProps,
    _state: unknown,
    on: Element | null,
  ): void {
    if (on?.isConnected === false) {
      this.props.boxRef.current?.focus();
    }
  }

  override render() {
    return this.props.children;
  }
}

/** How the search stands, by the rows on the page. */
function standing(found: FoundRows | null): string {
  if (found === null) {
    return "Searching…";
  }
  const count = found.items.length;
  if (count === 0) {
    return "Nothing found. Every word has to begin a word of one message, or of the title.";
  }
  const conversations = count === 1 ? "conversation" : "conversations";
  return `${String(count)} ${conversations} found${found.more ? " so far" : ""}.`;
}

/** A conversation that was found: a link that opens it, and nothing else. At the message
 * that was found, where one was, also where the conversation is on the page already; and by
 * its title alone as a row of the list does. The link's address names the conversation
 * alone, so that is what the browser opens in a new tab. Its title, and the message found,
 * each with what was searched for marked as the server marked it. */
function FoundRow({
  conversation,
  current,
  onOpen,
  onSought,
}: {
  conversation: FoundConversation;
  /** Whether this is the conversation on the page. */
  current: boolean;
  /** Called when the link has opened it. */
  onOpen: () => void;
  /** Called too, where a message was found, with the conversation and that message. */
  onSought: (conversation: string, message: string) => void;
}) {
  const { title_found: title, message } = conversation;
  const label = labelOf(conversation);
  return (
    <li>
      <InAppLink
        href={conversationPath(conversation.id)}
        onFollow={() => {
          if (message !== null) {
            onSought(conversation.id, message.id);
          }
          onOpen();
        }}
        aria-current={current ? "page" : undefined}
        title={label}
        // Its ground, its line and its outline as a row of the list has them (row.tsx).
        className="block rounded-lg px-3 py-2 text-sm hover:bg-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring aria-[current=page]:bg-muted aria-[current=page]:font-medium forced-colors:border forced-colors:border-background forced-colors:aria-[current=page]:border-current"
      >
        <p className="truncate">
          {title.length > 0 ? <Pieces pieces={title} /> : label}
        </p>
        {message !== null && (
          <p className="mt-0.5 line-clamp-2 text-xs font-normal break-words text-muted-foreground">
            {message.role === "user" ? "You: " : "Answer: "}
            <Pieces pieces={message.excerpt} />
          </p>
        )}
      </InAppLink>
    </li>
  );
}

/** A text that was found, its pieces side by side with nothing between them: what was
 * searched for marked, and underlined where a system's own colours take the place of the
 * page's, since its ground is the system's there (app/globals.css). */
function Pieces({ pieces }: { pieces: TextPiece[] }) {
  return pieces.map((piece, at) =>
    piece.found ? (
      <mark
        key={at}
        className="rounded-xs bg-mark text-mark-foreground forced-colors:underline"
      >
        {piece.text}
      </mark>
    ) : (
      piece.text
    ),
  );
}

/** Why the search couldn't be made, and the button that makes it again. The button goes at
 * its press, and by itself once a read that nobody asked for here was answered, as the one
 * at the window's return: the keyboard goes on the box, and from the button alone. And it
 * goes on the box as the notice comes, where the rows that went for it took the keyboard
 * with them: a found row's, or the button's for older ones, whose page couldn't be read. */
function Failed({
  error,
  onTryAgain,
  boxRef,
}: {
  error: unknown;
  onTryAgain: () => void;
  boxRef: RefObject<HTMLInputElement | null>;
}) {
  // `NoticeButton` takes no ref: whether the keyboard is on it is asked of what holds the
  // notice, in which it is the one thing that can have the keyboard, and while that is
  // still on the page.
  const here = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const notice = here.current;
    const box = boxRef.current;
    if (keyboardLost()) {
      box?.focus(); // what had it went with the rows, in this very draw
    }
    return () => {
      if (notice?.contains(document.activeElement) === true) {
        box?.focus();
      }
    };
  }, [boxRef]);
  return (
    <div ref={here}>
      <Notice
        tone="warning"
        actions={
          <NoticeButton
            onClick={() => {
              onTryAgain();
              boxRef.current?.focus();
            }}
          >
            Try again
          </NoticeButton>
        }
      >
        <p className="font-medium">The search couldn’t be made.</p>
        <p>{explain(error)}</p>
      </Notice>
    </div>
  );
}
