import { createContext, use } from "react";

import type { ChatMessage } from "@/lib/chat/messages";

/** Which question of the conversation is being edited, and what a press on "Edit" under
 * one does. */
export interface Editing {
  /** The question that is being edited in the box, by its id, or `null`. */
  question: string | null;
  /** What a press under `question` does: begins its edit, or ends it where it is the one
   * being edited. */
  press: (question: ChatMessage) => void;
}

/** The edit under way in the conversation (ADR 0093). Given to the conversation's messages
 * by `Chat`, and read by `EditQuestion` alone. A context, and no property of `Message`:
 * when an edit begins or ends, which is all its value changes at, the buttons are drawn
 * again, and no message's words are, as `ShowsVersion` does it for the controls. `null`
 * where nobody gives one: a press then does nothing. */
export const Edits = createContext<Editing | null>(null);

/** "Edit", under a question: a press puts the question's words into the box, to be sent in
 * its place (`Chat`). It is pressed (`aria-pressed`) while its question is the one being
 * edited, and a press then ends the edit.
 *
 * It stands under its question, never in its article, which is the question's words alone:
 * after the files the question brought, in one line with the control of its versions and
 * before it (message.tsx), from the question's first draw, under every question. Never
 * disabled: a press asks nothing of the server, and what can't be sent is held by Send.
 * Quiet, as "Try again" under an answer is (try-again.tsx), with no ground of its own, so
 * nothing here is told apart by one alone where a system's colours take the place of the
 * page's: pressed, its word is underlined. */
export function EditQuestion({ question }: { question: ChatMessage }) {
  const edits = use(Edits);
  return (
    <button
      type="button"
      aria-label="Edit this question"
      aria-pressed={edits?.question === question.id}
      onClick={() => {
        edits?.press(question);
      }}
      // The log is a live region, which says what is added to it. This is no news, as the
      // control of a question's versions isn't.
      aria-live="off"
      className="rounded-md px-1.5 py-1 text-xs text-muted-foreground underline-offset-2 hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring aria-pressed:text-foreground aria-pressed:underline"
    >
      Edit
    </button>
  );
}
