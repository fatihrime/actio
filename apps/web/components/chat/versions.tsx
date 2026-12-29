import { createContext, use } from "react";

import { versionsOf } from "@/lib/chat/messages";
import type { ChatMessage } from "@/lib/chat/messages";

/** What a press on the control under a message does: shows the branch of `version`, a
 * message's id, from `pressed`, the button that was pressed. */
export type ShowVersion = (version: string, pressed: HTMLButtonElement) => void;

/** What a press on the controls does, or `null` while they can't be used: while an
 * answer is being written in the conversation (ADR 0091). Given to the conversation's
 * messages by `Chat`, and read by `Versions` alone. A context, and no property of
 * `Message`: when an answer begins or ends, the controls are drawn again, and no message's
 * words are, as `ModelsOnOffer` does it for the models. */
export const ShowsVersion = createContext<ShowVersion | null>(null);

/** Which of its versions a message is, "2 of 3", with a button to the version before and
 * one to the version after: the messages that follow the same one, as the page knows them
 * (`versionsOf`). Nothing for a message with one version. A press shows that version's
 * branch once the server does (`Chat`).
 *
 * It stands under its message, never in its article, which is the message's words alone:
 * under a question after the files it brought, at the right as they are, the last thing in
 * the line it shares with the button that edits the question (`Message`), and under an
 * answer after what the page says of it, last, at the left. Quiet, and brought close under
 * its message as those lines are, by a margin of less than nothing in the log's gap
 * (`Figures` in message.tsx), which under a question is that line's. Its two buttons have
 * no ground of their own, so nothing here is told apart by one alone where a system's
 * colours take the place of the page's.
 *
 * Of an answer with nothing to read it is all the page draws (`alone`): it stands where the
 * answer would, with nothing of its own above it to be brought close under, and keeps the
 * log's gap (ADR 0091, revision "an answer with nothing to read says which of its versions
 * it is").
 *
 * The group carries its message's id, by which the page finds it again under the version
 * it then shows (`versionsUnder`): an attribute, and nothing that is said. So it is found
 * where its message has no article too. */
export function Versions({
  message,
  alone = false,
}: {
  message: ChatMessage;
  /** Whether nothing of the message stands above it. */
  alone?: boolean;
}) {
  const versions = versionsOf(message);
  if (versions.length < 2) {
    return null;
  }
  const at = versions.indexOf(message.id);
  const asked = message.role === "user";
  return (
    <div
      role="group"
      aria-label={
        asked ? "Versions of this question" : "Versions of this answer"
      }
      // The log is a live region, which says what is added to it. This is no news, as
      // what an answer took isn't.
      aria-live="off"
      data-versions-of={message.id}
      // The gap leaves the words clear of the outline of a button that has the keyboard.
      className={`flex w-fit items-center gap-1.5 text-xs text-muted-foreground ${asked || alone ? "" : "-mt-4"}`}
    >
      <ToVersion name="Previous version" mark="‹" version={versions[at - 1]} />
      <span>{`${String(at + 1)} of ${String(versions.length)}`}</span>
      <ToVersion name="Next version" mark="›" version={versions[at + 1]} />
    </div>
  );
}

/** A button of the control: to `version`, or `disabled` where there is none, and while no
 * version can be shown. */
function ToVersion({
  name,
  mark,
  version,
}: {
  name: string;
  mark: string;
  version: string | undefined;
}) {
  const show = use(ShowsVersion);
  return (
    <button
      type="button"
      aria-label={name}
      title={name}
      disabled={show === null || version === undefined}
      onClick={(event) => {
        if (version !== undefined) {
          show?.(version, event.currentTarget);
        }
      }}
      className="flex size-6 items-center justify-center rounded-md text-base leading-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring enabled:hover:bg-muted enabled:hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
    >
      <span aria-hidden="true">{mark}</span>
    </button>
  );
}

/** The control under the message `id`, where the page has one, among what `within`
 * holds. */
export function versionsUnder(
  within: Element | null,
  id: string,
): HTMLElement | null {
  const groups = within?.querySelectorAll<HTMLElement>("[data-versions-of]");
  return (
    [...(groups ?? [])].find((group) => group.dataset.versionsOf === id) ?? null
  );
}

/** The button of `group` that the keyboard goes on after a press on `pressed`, a button
 * of the control under another version: the one of the same name, or the other where that
 * one can't be pressed. Nothing where neither can. */
export function buttonAfter(
  group: HTMLElement | null,
  pressed: HTMLButtonElement,
): HTMLButtonElement | null {
  const usable = [...(group?.querySelectorAll("button") ?? [])].filter(
    (button) => !button.disabled,
  );
  return (
    usable.find((button) => button.title === pressed.title) ?? usable[0] ?? null
  );
}
