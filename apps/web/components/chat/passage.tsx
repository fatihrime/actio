import { useEffect, useRef, useState } from "react";
import type { SyntheticEvent } from "react";

import { readPassage } from "@/lib/api/client";
import { READING_PASSAGE, whyUnread } from "@/lib/chat/passages";
import type { PassageSaid } from "@/lib/chat/passages";

/** Where an item's passage stands: never asked for, being read, its text, or why it
 * isn't there, in the page's words. */
type Read = null | "reading" | { text: string } | { unread: string };

/** One passage an answer's model was shown, an item of the list under the answer
 * (`Passages` in message.tsx): a folded line of its own, which says what the list says
 * of it, its number, its document's name and where in the document it is from, and
 * that the answer names it, where it does, and opens to its text, read from the API
 * when it is opened (ADR 0063). A press on its number in the answer opens it as the
 * reader would, and it reads its text at its own toggle all the same (ADR 0064). It is
 * on the page once the line around the list was first opened, by the reader or by such
 * a press, and from then on, the line folded or open (ADR 0062, revision "the list under
 * a line is drawn once the line is opened").
 *
 * Folded at first, and opened and closed by the browser alone, as the line around the
 * list is: no state of the page's for it, and no `open` that a render writes. Never
 * opened, it draws no words beyond its line. The text is asked for when this item's
 * `toggle` finds it open with no text and nothing of it under way: in the event's
 * handler, never from an effect, which React's StrictMode runs twice. React hands an
 * item's toggle up to an `onToggle` of an element around it, though the browser's event
 * doesn't bubble: so the line around the list, whose own toggle draws the list where a
 * click on it didn't, asks whose toggle it heard, and nothing that toggles stands inside
 * an item. Until the text
 * is there it says that it is being read, and a read that came to nothing says why, in
 * the text's place; opened again, it asks again. Once it has the text it keeps it,
 * folded or open, the line around folded or open, for as long as it is on the page,
 * whatever is drawn again around it: in its own state, under no store, so that another
 * answer's item of the same passage asks for itself. A read under way when it leaves the
 * page is given up, and nothing is said after.
 *
 * The text is a document's, not the model's words: shown as written, never as markdown,
 * its line breaks kept, set apart under the line by a line at its left, which stands
 * where colours are forced too, in the colour of the page's words, since it is to be
 * read. A word wider than the line folds inside it, as the list's do, and the
 * conversation never scrolls sideways. The sentences of the wait and of what can't be
 * read are quiet, as the list is. Nothing here moves the keyboard, which a press on its
 * number in the answer puts on its line.
 *
 * Of what comes under its line, a screen reader is told one thing as it comes, that the
 * passage can't be read and why: a status, on the page and empty while the passage is read,
 * so that the sentence comes into it, and comes anew at each read that came to nothing. The
 * sentence of the wait is none, nor is the text, which is what the reader opened, and the next
 * thing after the line the keyboard is on: as a status, a whole passage would be read aloud at
 * every opening. The line around is told of nothing (`aria-live="off"`).
 *
 * Its line's words are the record's, a file's name and its headings, and can be selected, to
 * be looked up in the file: the line around the list, a sentence of the page's, can't. */
export function Passage({ item }: { item: PassageSaid }) {
  const [read, setRead] = useState<Read>(null);
  // The read under way, given up when the item leaves the page.
  const underWay = useRef<AbortController | null>(null);
  // Whether the text is here, from the moment its read said so: a toggle can come
  // between that moment and the draw that shows the text, and must not ask again.
  const has = useRef(false);

  useEffect(
    () => () => {
      underWay.current?.abort();
    },
    [],
  );

  function toggled(event: SyntheticEvent<HTMLDetailsElement>) {
    // Opened, not folded; and neither being read nor read already.
    if (!event.currentTarget.open) {
      return;
    }
    if (underWay.current !== null || has.current) {
      return;
    }
    const stop = new AbortController();
    underWay.current = stop;
    setRead("reading");
    void readPassage(item.documentId, item.position, stop.signal).then(
      ({ text }) => {
        underWay.current = null;
        has.current = true;
        setRead({ text });
      },
      // A read given up with the item gone comes here too: React draws nothing of an
      // item that has left the page.
      (error: unknown) => {
        underWay.current = null;
        setRead({ unread: whyUnread(error) });
      },
    );
  }

  return (
    <li className="wrap-anywhere">
      {/* Its number, as the record has it, is how a press on that number in the answer
          finds it (`toThePassageOf` in message.tsx). */}
      <details onToggle={toggled} data-passage={item.passage}>
        {/* 24 px high to press where its words are one line, 4 over them and 4 under, which
            the list leaves it (`Passages`). */}
        <summary className="-m-1 w-fit cursor-pointer rounded-lg p-1 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring">
          <span className="font-medium">{item.number}</span> {item.name},{" "}
          {item.from}
          {item.mark !== null && ` ${item.mark}`}
        </summary>
        {read !== null && (
          <div className="mt-1 mb-2 border-l-2 border-border pl-3 whitespace-pre-wrap">
            {read !== "reading" && "text" in read ? (
              <p className="text-foreground">{read.text}</p>
            ) : (
              <>
                {read === "reading" && READING_PASSAGE}
                <p role="status">{read !== "reading" && read.unread}</p>
              </>
            )}
          </div>
        )}
      </details>
    </li>
  );
}
