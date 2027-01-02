"use client";

import { useEffect, useRef, useState } from "react";

import { BinIcon, PencilIcon } from "@/components/icons";
import { InAppLink } from "@/components/in-app-link";
import type { ConversationSummary } from "@/lib/api/client";
import { keyboardLost } from "@/lib/keyboard";
import { conversationPath } from "@/lib/location";

/** The longest title the API takes (`Rename` in its description). A test holds this
 * to the API's own number. */
export const TITLE_MAX = 200;

/** What a conversation is listed as. A new one is named after its first question; one
 * without a title has had no question with words in it. */
export function labelOf(conversation: ConversationSummary): string {
  return conversation.title ?? "New conversation";
}

const SMALL_BUTTON =
  "rounded-md p-1.5 text-muted-foreground hover:bg-background hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring";

/** One conversation in the list: a link that opens it, and the buttons to rename and
 * to delete it.
 *
 * Renaming happens in place: the link becomes a box to type in. Deleting asks first,
 * in place too, because there is no way back.
 */
export function Row({
  conversation,
  current,
  onOpen,
  onRename,
  onDelete,
}: {
  conversation: ConversationSummary;
  /** Whether this is the conversation on the page. */
  current: boolean;
  /** Called when the link has opened it. */
  onOpen: () => void;
  /** Both say whether it was done. What went wrong is shown by whoever does it. */
  onRename: (title: string) => Promise<boolean>;
  onDelete: () => Promise<boolean>;
}) {
  const [mode, setMode] = useState<
    "idle" | "renaming" | "saving" | "asking" | "deleting"
  >("idle");
  const label = labelOf(conversation);

  // After renaming, deciding not to delete, or a delete that failed, the keyboard goes back
  // to the button it came from: from nothing, which is where it is once the title's box, or
  // the question, has left the page with it. Put elsewhere while the server was asked, as in
  // the question's box, it stays there, with the rest of what its reader types.
  const renameButton = useRef<HTMLButtonElement>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  const goBackTo = useRef<"rename" | "delete" | null>(null);
  useEffect(() => {
    if (mode === "idle" && goBackTo.current !== null) {
      const button =
        goBackTo.current === "rename" ? renameButton : deleteButton;
      if (keyboardLost()) {
        button.current?.focus();
      }
      goBackTo.current = null;
    }
  }, [mode]);

  async function save(typed: string) {
    const title = typed.trim();
    if (title === "" || title === conversation.title) {
      goBackTo.current = "rename";
      setMode("idle"); // nothing to change
      return;
    }
    setMode("saving");
    if (await onRename(title)) {
      goBackTo.current = "rename";
      setMode("idle");
    } else {
      setMode("renaming"); // what was typed is still in the box
    }
  }

  async function remove() {
    setMode("deleting");
    if (!(await onDelete())) {
      goBackTo.current = "delete";
      setMode("idle");
    }
    // Deleted, this row is no longer on the page.
  }

  if (mode === "renaming" || mode === "saving") {
    return (
      <li>
        <RenameForm
          title={conversation.title ?? ""}
          saving={mode === "saving"}
          onSave={(typed) => void save(typed)}
          onCancel={(byKey) => {
            // Not while it is being saved: then the box is only waiting, and nothing is
            // given up that the keyboard would go back from, now or once the box is left.
            if (byKey && mode === "renaming") {
              goBackTo.current = "rename";
            }
            setMode((now) => (now === "renaming" ? "idle" : now));
          }}
        />
      </li>
    );
  }
  if (mode === "asking" || mode === "deleting") {
    return (
      <li>
        <ConfirmDelete
          label={label}
          deleting={mode === "deleting"}
          onDelete={() => void remove()}
          onCancel={() => {
            goBackTo.current = "delete";
            setMode("idle");
          }}
        />
      </li>
    );
  }
  return (
    <li className="relative">
      <InAppLink
        href={conversationPath(conversation.id)}
        onFollow={onOpen}
        aria-current={current ? "page" : undefined}
        title={label}
        // Room for the two buttons, when they show: always where nothing can hover
        // (`no-hover:`), and with the pointer or the keyboard on this link (`hover:`,
        // `focus:`) or on one of the buttons after it (`has-[~div:hover]:`,
        // `has-[~div:focus-within]:`). And its ground, with the pointer on either.
        // Where the two are, each piece says by its own state or its neighbour's, and the
        // row is never asked whether one of them is in it (`group-hover:`,
        // `group-focus-within:`): asked so, Safari's engine went through the whole page at
        // every move of the keyboard, anywhere on it, and through much of it as the pointer
        // crossed from the list into the conversation (ADR 0015, revisions "the keyboard's
        // place is never asked of an element around it" and "a place is a share of its
        // block in a window of another width, the list's button stays, and the pointer's
        // place is never asked of an element around it"). Tailwind keeps its own `hover:` to
        // where something can hover, and not a variant that is written out, so the one that
        // gives the ground says it too (`[@media(hover:hover)]:`): without that, a button
        // that a browser takes for hovered once a finger tapped it would leave the row its
        // ground.
        // And where a system's own colours take the place of the page's, which has no
        // grounds there, a line around every row (app/globals.css): in the colour of its
        // words around the conversation on the page, and around the others in the ground's
        // own, where nobody sees it. So every row is as high as that one, and none moves
        // when another becomes it.
        className="peer block truncate rounded-lg px-3 py-2 text-sm hover:bg-muted hover:pr-16 focus:pr-16 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring has-[~div:focus-within]:pr-16 has-[~div:hover]:pr-16 aria-[current=page]:bg-muted aria-[current=page]:pr-16 aria-[current=page]:font-medium forced-colors:border forced-colors:border-background forced-colors:aria-[current=page]:border-current no-hover:pr-16 [@media(hover:hover)]:has-[~div:hover]:bg-muted"
      >
        {label}
      </InAppLink>
      {/* Shown for the row the pointer or the keyboard is on, for the conversation on
          the page, and for every row where nothing can hover (`no-hover:`), as under a
          finger, which would press them unseen: opacity hides them from no press.
          Always there for the keyboard and for screen readers. Either is on the row when
          it is on the two (`hover:`, `focus-within:`) or on the link before them
          (`peer-hover:`, `peer-focus:`). */}
      <div className="absolute inset-y-0 right-1 flex items-center opacity-0 peer-hover:opacity-100 peer-focus:opacity-100 peer-aria-[current=page]:opacity-100 focus-within:opacity-100 hover:opacity-100 no-hover:opacity-100">
        <button
          ref={renameButton}
          type="button"
          onClick={() => {
            setMode("renaming");
          }}
          aria-label={`Rename “${label}”`}
          title="Rename"
          className={SMALL_BUTTON}
        >
          <PencilIcon />
        </button>
        <button
          ref={deleteButton}
          type="button"
          onClick={() => {
            setMode("asking");
          }}
          aria-label={`Delete “${label}”`}
          title="Delete"
          className={SMALL_BUTTON}
        >
          <BinIcon />
        </button>
      </div>
    </li>
  );
}

/** The box a title is typed into. Enter saves; Escape, or leaving the box, doesn't. */
function RenameForm({
  title,
  saving,
  onSave,
  onCancel,
}: {
  title: string;
  saving: boolean;
  onSave: (typed: string) => void;
  /** `byKey` says that Escape was pressed, and not that the box was left. */
  onCancel: (byKey: boolean) => void;
}) {
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    box.current?.focus();
    box.current?.select();
  }, []);

  return (
    <form
      className="p-1"
      onSubmit={(event) => {
        event.preventDefault();
        if (!saving) {
          onSave(box.current?.value ?? "");
        }
      }}
    >
      <input
        ref={box}
        aria-label="Title"
        defaultValue={title}
        placeholder="A title for this conversation"
        maxLength={TITLE_MAX}
        // Not disabled while saving: a disabled box would drop the keyboard's focus.
        readOnly={saving}
        aria-busy={saving}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation(); // the list itself stays as it is
            onCancel(true);
          }
        }}
        onBlur={() => {
          onCancel(false);
        }}
        // Letters of 16 px under a finger: iOS's Safari is known to zoom the page at a
        // box with smaller ones, and not to zoom back (no browser here shows it).
        className="w-full rounded-md border border-input bg-card px-2 py-1 text-sm outline-none read-only:opacity-60 focus:border-ring pointer-coarse:text-base"
      />
    </form>
  );
}

/** Asks before a conversation is deleted. While it is being deleted, a press on either
 * button, or Escape, does nothing. The buttons say so and are not turned off, which would
 * take the keyboard off the one that was pressed: it stays there until the row goes. */
function ConfirmDelete({
  label,
  deleting,
  onDelete,
  onCancel,
}: {
  label: string;
  deleting: boolean;
  onDelete: () => void;
  onCancel: () => void;
}) {
  // The keyboard lands on the harmless answer.
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancel.current?.focus();
  }, []);

  return (
    <div
      role="group"
      aria-label={`Delete “${label}”?`}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation(); // the list itself stays as it is
          if (!deleting) {
            onCancel();
          }
        }
      }}
      className="my-1 space-y-2 rounded-lg border border-border bg-card p-3 text-sm"
    >
      <p className="truncate font-medium" title={label}>
        {label}
      </p>
      <p className="text-muted-foreground">
        Delete this conversation? It can’t be brought back.
      </p>
      <div className="flex justify-end gap-2">
        <button
          ref={cancel}
          type="button"
          onClick={() => {
            if (!deleting) {
              onCancel();
            }
          }}
          aria-disabled={deleting ? true : undefined}
          className="rounded-md border border-input px-3 py-1 font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring aria-disabled:opacity-40"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={() => {
            if (!deleting) {
              onDelete();
            }
          }}
          aria-disabled={deleting ? true : undefined}
          className="rounded-md bg-destructive px-3 py-1 font-medium text-destructive-foreground hover:bg-destructive/85 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring aria-disabled:opacity-60 forced-colors:border"
        >
          {deleting ? "Deleting…" : "Delete"}
        </button>
      </div>
    </div>
  );
}
