import { useId, useLayoutEffect, useRef } from "react";
import type {
  KeyboardEvent,
  ReactElement,
  RefObject,
  SyntheticEvent,
} from "react";

import { PaperclipIcon } from "@/components/icons";
import type { BoxFiles } from "@/lib/chat/attached";
import { enterSends, isInputMethods } from "@/lib/keyboard";
import { pointerIsCoarse } from "@/lib/media";

import { AttachedFiles } from "./attached";

/** Where a question is written and sent, or the running answer stopped, and the files
 * it brings are attached. And where a question on the page is edited: the box says so
 * then, with a way to cancel (ADR 0093). */
export function Composer({
  box,
  written,
  onText,
  onSend,
  onStop,
  editing,
  onCancel,
  answering,
  blocked,
  thinking,
  picker = null,
  files,
}: {
  /** The box to write in, for whoever wants to put the keyboard there, and to read
   * what it holds. */
  box?: RefObject<HTMLTextAreaElement | null>;
  /** Whether the box holds anything but blank space, as far as the page has heard: the
   * box's text itself is the browser's (below). */
  written: boolean;
  /** Told what the box holds, at each change of it that the browser reports. */
  onText: (text: string) => void;
  onSend: () => void;
  onStop: () => void;
  /** Whether what the box holds is an edit of a question on the page, which it takes the
   * place of when it is sent. */
  editing: boolean;
  /** Ends that edit, and nothing is sent: "Cancel", and Escape in the box. */
  onCancel: () => void;
  /** Whether an answer is being written: then the button stops it. */
  answering: boolean;
  /** Why nothing can be sent right now, if so. Writing stays possible. */
  blocked: string | null;
  /** The switch for reasoning, when the model can reason. */
  thinking: { on: boolean; set: (on: boolean) => void } | null;
  /** The picker of the model that answers, when there is a choice: first in the row,
   * with the switch for reasoning to its right, so that the switch, which comes and
   * goes with the model, never moves it. */
  picker?: ReactElement | null;
  /** The files the question brings, those of the question whose place it takes among them,
   * and what can be done with them. */
  files: BoxFiles;
}) {
  const sendable = !answering && blocked === null && written;
  // The browser's own file chooser, which "Attach files" opens: it has no place on the
  // page, and the keyboard never goes there.
  const chooser = useRef<HTMLInputElement>(null);
  // The words that say that a question is being edited, which then describe the box.
  const edited = useId();

  // The button at the row's end is one element, Send and Stop in turn, so that the keyboard
  // stays on it as a question is sent. Where it is turned off with the keyboard on it, as
  // Send is over an empty box once the answer has ended or was stopped, the keyboard goes
  // on the box: a browser would leave it on nothing. Asked in the commit itself, in which
  // the button still has it, in every browser; two frames later it has it in none. And
  // only from that button: an answer that ends takes the keyboard from nobody. Nor where
  // the main pointer is a finger, which puts the keyboard on Send as it sends: on a phone
  // the box may bring up the keyboard on the screen, over the answer that is being read.
  const button = useRef<HTMLButtonElement>(null);
  const off = !answering && !sendable;
  useLayoutEffect(() => {
    if (
      off &&
      document.activeElement === button.current &&
      !pointerIsCoarse()
    ) {
      box?.current?.focus();
    }
  }, [off, box]);

  // Beside the picker the switch keeps to one line, and says less in little room:
  // "Think" alone, until the room the picker leaves it in the row holds all of its
  // words (a container query, as the line under the box has, on the place the switch
  // stands in). Its name is the same whatever it shows. Without the picker it is as it
  // was before there was one. What a finger presses is the label, 24 px high at the
  // least, in the middle of a row that Send makes higher: nothing moves for it.
  const reasoning =
    thinking === null ? null : (
      <label
        className={
          picker === null
            ? "flex min-h-6 cursor-pointer items-center gap-2 text-sm text-muted-foreground select-none"
            : "flex min-h-6 shrink-0 cursor-pointer items-center gap-2 text-sm whitespace-nowrap text-muted-foreground select-none"
        }
      >
        <input
          type="checkbox"
          checked={thinking.on}
          onChange={(event) => {
            thinking.set(event.target.checked);
          }}
          aria-label={picker === null ? undefined : "Think before answering"}
          className="size-4 accent-primary"
        />
        {picker === null ? (
          "Think before answering"
        ) : (
          <span>
            Think
            <span className="hidden @[12.5rem]:inline"> before answering</span>
          </span>
        )}
      </label>
    );

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    if (sendable) {
      onSend();
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends; Shift+Enter starts a new line, and under a finger Enter does too,
    // which the button then sends (`enterSends`). While an input method is composing
    // a character (Japanese, Chinese, Korean), Enter belongs to it, the one that ends
    // the composition too. So does Escape, which otherwise ends the edit of a question,
    // and does nothing where none is being edited.
    if (isInputMethods(event.nativeEvent)) {
      return;
    }
    if (event.key === "Enter" && enterSends(event.nativeEvent)) {
      if (event.repeat) {
        // A key that is held down repeats, and its repeats come to wherever the keyboard
        // has gone meanwhile. "Edit" and the way to the newest message put it here, and
        // Enter presses both: held a moment too long, it sent what the box held. So the
        // repeat of an Enter sends nothing, and writes no line either. On a button or a
        // link it presses nothing, which the page sees to for all of them (`ChatApp`).
        event.preventDefault();
        return;
      }
      submit(event);
    } else if (event.key === "Escape" && editing) {
      // The edit, and nothing else: the list of conversations that lies over a narrow
      // window's chat, which Escape puts away (`ChatApp`), stays.
      event.stopPropagation();
      onCancel();
    }
  }

  return (
    <form
      onSubmit={submit}
      className="rounded-2xl border border-input bg-card p-2 shadow-sm focus-within:border-ring"
    >
      {/* That the box holds an edit of a question on the page, and the way out of it. In
          the form from its first render, and `hidden` while no question is being edited,
          as the files' list is while there is none. Its words fold where the window is
          narrow, and the button beside them stays whole. */}
      <div
        hidden={!editing}
        className="flex items-center gap-3 px-2 pt-1 pb-2 text-sm text-muted-foreground"
      >
        <p id={edited} className="min-w-0 flex-1">
          Editing your question. The earlier one is kept, with what followed it.
        </p>
        <button
          type="button"
          aria-label="Cancel the edit"
          onClick={onCancel}
          className="shrink-0 rounded-md px-2 py-1 text-xs font-medium hover:bg-current/10 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          Cancel
        </button>
      </div>
      {/* What a screen reader is told of the files, once each: one that became ready,
          or can't be sent. In the form from its first render, so that what comes into
          it is said; the rows themselves are said only when they are read. */}
      <p role="status" className="sr-only">
        {files.told}
      </p>
      {/* And of the files that come along from the question whose place this one takes:
          how many, as they come and as one is taken off (ADR 0094). A line of its own, so
          that neither word takes the place of the other. */}
      <p role="status" className="sr-only">
        {files.along}
      </p>
      <AttachedFiles
        rows={files.rows}
        onRemove={(key) => {
          files.remove(key);
          // The button goes with its row: the keyboard goes on the box, where the
          // question is written.
          box?.current?.focus();
        }}
      />
      <textarea
        ref={box}
        aria-label="Message"
        aria-describedby={editing ? edited : undefined}
        placeholder="Ask anything"
        rows={2}
        // Its text is the browser's own: no `value` and no `defaultValue`, so that no
        // draw of the page writes it. A commit that came between the text's arrival in
        // the box and the page's hearing of it wrote the page's older text over it, and
        // React then had no change to report: the question was gone. The page hears of
        // each change, reads the box when a question is sent, and writes it by hand,
        // through one function (`writeBox` in `Chat`; ADR 0015, revision "the box's text
        // is the browser's own, and no draw writes it").
        onChange={(event) => {
          onText(event.target.value);
        }}
        onKeyDown={onKeyDown}
        // As tall as its text, up to a limit, where it scrolls: 15rem, and never more
        // than 40 % of the window, so that in a low one, as a phone on its side, the
        // conversation keeps some room and the page itself doesn't scroll. Browsers
        // that don't know `field-sizing` keep the two rows.
        className="field-sizing-content max-h-[min(15rem,40dvh)] w-full resize-none bg-transparent px-2 py-1.5 outline-none placeholder:text-muted-foreground"
      />
      {/* One line at ordinary letters, in a window of 320 px or wider. The switch's place takes the room the
          picker leaves, and never less than "Think" needs: the switch's words give way
          first, and then the picker's title, which ends in "…". With the reader's letters
          larger, as in a window 320 px wide from 18 px on, the row folds instead: the group
          at its end goes under the other once that one would have less than 7rem, which is
          the least that the picker, with hardly any of its title, and "Think" take side by
          side. And where the whole row has less, the switch goes under the picker.
          By the least width of each and no window's: nothing lies under anything else
          with letters up to 32 px, in a window 320 px wide too. Past that the group at the
          row's end, which never gives way, has no room there: Send reaches out of the box
          from 36 px on. Without a picker the row never folds. */}
      <div
        className={`flex items-center justify-between gap-x-3 gap-y-2 px-1 ${picker === null ? "" : "flex-wrap"}`}
      >
        {picker === null ? (
          (reasoning ?? <span />)
        ) : (
          <div className="flex min-w-[min(7rem,100%)] flex-1 flex-wrap items-center gap-x-3 gap-y-2">
            {/* Beside the switch the picker is as wide at the most as the switch's least and
                the gap between the two leave: wider, a long title would have the switch go
                under it, where the title is to give way. Where there are less than 7rem for
                the two, the switch is under it, and it has the line to itself: what is
                multiplied by 999 is less than nothing until then, and wider than any line
                from there on. */}
            <div
              className={`min-w-10 ${reasoning === null ? "max-w-full" : "max-w-[min(100%,max(100%-4.5rem,(7rem-100%)*999))]"}`}
            >
              {picker}
            </div>
            {reasoning !== null && (
              <div className="@container flex min-w-15 flex-1">{reasoning}</div>
            )}
          </div>
        )}
        {/* At the row's end, in one group: a third child of the row would stand in its
            middle. And at the right end of its own line, where the row folds. */}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {/* In its place from the box's first render, unseen and out of reach until
              the documents are read and the plan lets the account keep some: nothing
              else in the row moves when it shows. Usable while an answer is written. */}
          <button
            type="button"
            disabled={!files.can}
            aria-hidden={files.can ? undefined : true}
            onClick={() => {
              chooser.current?.click();
            }}
            aria-label="Attach files"
            title={files.can ? "Attach files" : undefined}
            // As high as Send, with the line of Stop.
            className={`rounded-lg border border-input p-2 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${files.can ? "" : "invisible"}`}
          >
            <PaperclipIcon />
          </button>
          {/* Several files at once, and no `accept`: a file's kind is told by its
              bytes, and any text in UTF-8 is taken (ADR 0055). */}
          <input
            ref={chooser}
            type="file"
            multiple
            hidden
            disabled={!files.can}
            tabIndex={-1}
            onChange={(event) => {
              const input = event.currentTarget;
              files.choose(Array.from(input.files ?? []));
              // Emptied, so that the same file can be chosen again.
              input.value = "";
              // The keyboard goes on the box, where the question is written.
              box?.current?.focus();
            }}
          />
          {/* One element in either case, by its place here: two of one kind, and no key. */}
          {answering ? (
            <button
              ref={button}
              type="button"
              onClick={(event) => {
                // The press does nothing of its own. The page may have drawn this element
                // as Send by the time the browser carries the press out, and what a press
                // on Send does is to submit the form: a Stop with words in the box sent
                // them, to be refused, the answer it stopped being written still.
                event.preventDefault();
                onStop();
              }}
              className="rounded-lg border border-input px-4 py-1.5 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              Stop
            </button>
          ) : (
            <button
              ref={button}
              type="submit"
              disabled={off}
              title={blocked ?? undefined}
              // A border as wide as Stop's, which shows as part of the button's own
              // face: the box is as large with either button in it, so nothing moves
              // when an answer begins or ends.
              className="rounded-lg border border-transparent bg-primary px-4 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-40"
            >
              Send
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
