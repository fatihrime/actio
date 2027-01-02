import { useId, useLayoutEffect, useRef } from "react";
import type { MouseEvent } from "react";
import { createPortal, flushSync } from "react-dom";

import { PLAIN_BUTTON } from "@/components/account/form";
import { useCopying } from "@/lib/copying";

/** What a press on a link in an answer brings up: a dialog that shows where the link leads
 * before anything is opened (ADR 0016, revision "the dialog that shows a link's address is
 * the page's own, and a formula in a link is named"). A link's words may name one site while
 * its address leads to another, and both are a model's.
 *
 * It is on the page for as long as it is open, and never before: a conversation of a hundred
 * links draws none. It stands in the document's body, outside the answer's `article`, which
 * holds the model's words and nothing else, and outside the log, which says what is added to
 * it. What stands beside the link meanwhile is an element without words that no reader meets:
 * the place by which the dialog finds the link again.
 *
 * As it opens, the keyboard is on the dialog itself, and never on "Open link", where a browser
 * puts it: an Enter pressed once more, or held down, on the link would then open an address
 * that nobody has seen. Nor does the second press of a double click open one, which may land
 * on "Open link". Once it is closed, however it was, the keyboard is on the link again, or on
 * the line that opens what the link was folded away in meanwhile: a browser gives it back to
 * what had it at the opening, and in Safari's engine a press of the pointer puts it on no
 * button. */
export function LinkDialog({
  address,
  onOpen,
  onClosed,
}: {
  /** Where the link leads, as it is opened: to the web, or to an email address. */
  address: string;
  /** Opens the address, in a tab of its own. */
  onOpen: () => void;
  /** Called once the dialog is closed, whoever closed it: it leaves the page then. */
  onClosed: () => void;
}) {
  const id = useId();
  const { said, copy } = useCopying();
  const besideTheLink = useRef<HTMLSpanElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const written = useRef<HTMLParagraphElement>(null);
  const copyButton = useRef<HTMLButtonElement>(null);
  // Whether the press under way began beside the dialog's box.
  const beganBeside = useRef(false);

  // Before the browser paints, and before it hears another key: in the very task of the
  // press that opened it. A browser shows it with the keyboard on its first button, and
  // scrolled to that, where it is higher than the window: both are put right at once.
  // Shown once: React's StrictMode, as in `make dev`, runs this twice, and a browser may
  // throw where a dialog that is shown is shown again.
  useLayoutEffect(() => {
    const shown = dialog.current;
    if (shown !== null) {
      if (!shown.open) {
        shown.showModal();
      }
      shown.focus();
      shown.scrollTop = 0;
    }
  }, []);

  function close() {
    dialog.current?.close();
  }

  /** The dialog is closed, by a button, by Escape or by a press beside it: what was behind it
   * can take the keyboard again, and the conversation stays where it is. The link takes it,
   * but where the link was folded away meanwhile: a thought is open while it arrives and
   * folded once its answer begins, and nothing in a folded line takes the keyboard. Then the
   * line that opens it does, the outermost that is folded.
   *
   * And the library is told at once, and draws at once: the dialog is off the page before this
   * task ends. Told in a task of its own later, a press on the link that came before that, as
   * of an Enter held down while Escape closed the dialog, found the link still told that its
   * dialog is shown: nothing opened, and no later press opened it either, since the dialog
   * that is shown once was on the page, closed (ADR 0016, revision "a link's dialog is gone
   * in the task that closes it"). */
  function closed() {
    const link = besideTheLink.current?.previousElementSibling;
    if (link instanceof HTMLElement) {
      link.focus({ preventScroll: true });
      if (document.activeElement !== link) {
        lineThatOpens(link)?.focus({ preventScroll: true });
      }
    }
    flushSync(onClosed);
  }

  async function copyAddress() {
    const there = await copy(address);
    // Put there, not left to the click: WebKit puts the keyboard on no button that is
    // clicked. There too where the address is selected instead, for the keyboard to copy.
    copyButton.current?.focus();
    if (!there && written.current !== null) {
      window.getSelection()?.selectAllChildren(written.current);
    }
  }

  return (
    <>
      <span ref={besideTheLink} hidden />
      {createPortal(
        <dialog
          ref={dialog}
          // By a script alone: it takes the keyboard as it opens, and the keys that scroll then
          // scroll it, where it is higher than the window.
          tabIndex={-1}
          aria-labelledby={`${id}-title`}
          aria-describedby={`${id}-address`}
          onClose={closed}
          onPointerDown={(event) => {
            beganBeside.current = isBeside(event);
          }}
          onClick={(event) => {
            // A press that began inside is none beside it, wherever it ends, as where the
            // address is selected by drawing the pointer over it and out of the dialog.
            if (beganBeside.current && isBeside(event)) {
              close();
            }
          }}
          className="m-auto w-[calc(100%-2rem)] max-w-md space-y-4 overflow-y-auto rounded-xl border border-border bg-background p-5 text-foreground shadow-lg backdrop:bg-black/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <h2 id={`${id}-title`} className="text-lg font-semibold">
            Open this link?
          </h2>
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              This is where it leads:
            </p>
            {/* Whole, and folded anywhere. Text, and no link: nothing here opens it but the
                button. */}
            <p
              ref={written}
              id={`${id}-address`}
              className="rounded-lg bg-muted p-3 font-mono text-sm break-all forced-colors:border"
            >
              {address}
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            {/* A filled ground, which a system's own colours take away: there it has a line
                around it (app/globals.css). */}
            <button
              type="button"
              onClick={(event) => {
                // The second press of two in a row is none on this button: a double click
                // on a link opens the dialog at its first press, and its second lands on
                // whatever is under the pointer by then, which may be this. A browser counts
                // the presses of a pointer in a row (`detail`); a key's press counts as none.
                if (event.detail > 1) {
                  return;
                }
                onOpen();
                close();
              }}
              className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring forced-colors:border"
            >
              Open link
            </button>
            <button
              ref={copyButton}
              type="button"
              onClick={() => void copyAddress()}
              className={PLAIN_BUTTON}
            >
              Copy link
            </button>
            <button type="button" onClick={close} className={PLAIN_BUTTON}>
              Cancel
            </button>
          </div>
          {/* What became of "Copy link". A line of room from the first, so that nothing moves
              as "Copied." comes; the sentence of a copy that was refused is longer, and the
              dialog grows by it. */}
          <p role="status" className="min-h-5 text-sm">
            {said}
          </p>
        </dialog>,
        document.body,
      )}
    </>
  );
}

/** The line that opens what `link` is folded away in: the `summary` of the outermost folded
 * `details` around it, or nothing where none around it is folded. */
function lineThatOpens(link: HTMLElement): HTMLElement | null {
  let folded: Element | null = null;
  for (
    let around = link.closest("details:not([open])");
    around !== null;
    around = around.parentElement?.closest("details:not([open])") ?? null
  ) {
    folded = around;
  }
  return folded?.querySelector<HTMLElement>(":scope > summary") ?? null;
}

/** Whether the pointer is beside the dialog's box, on the ground that lies over the page
 * behind it. That ground is the dialog's own, so the event is on the dialog there, as it is on
 * the room around what stands in the box: the two are told apart by where the pointer is. */
function isBeside({
  target,
  currentTarget,
  clientX,
  clientY,
}: MouseEvent<HTMLDialogElement>): boolean {
  if (target !== currentTarget) {
    return false;
  }
  const { left, right, top, bottom } = currentTarget.getBoundingClientRect();
  return clientX < left || clientX > right || clientY < top || clientY > bottom;
}
