"use client";

import { useId, useLayoutEffect, useRef, useState } from "react";
import type { SyntheticEvent } from "react";

import { InAppLink } from "@/components/in-app-link";
import { Notice, NoticeButton } from "@/components/notice";
import { INSTRUCTIONS_TOO_LONG, instructionsProblem } from "@/lib/account";
import { ApiProblem } from "@/lib/api/client";
import { explain, isSessionEnd } from "@/lib/chat/outcomes";
import { roomLeft, useInstructions } from "@/lib/instructions";
import { keyboardLost } from "@/lib/keyboard";
import { SIGNUP } from "@/lib/location";

import { BOX, Panel, SubmitButton, TEXT_LINK } from "./form";

/** The instructions of whoever has the session: what they are for, and the one box they
 * are read, written and saved in (ADR 0098, revision "the instructions' place in the
 * page"). An emptied box, saved, takes them away.
 *
 * What was typed and not saved is in the box alone, and goes with the place. */
export function Instructions({
  holder,
  guest,
  onSessionEnded,
}: {
  /** What the session's data is held under (`Session.holder`). */
  holder: string | null;
  /** Whether they are a guest's, and go with the guest after a day. */
  guest: boolean;
  /** Called when this browser's session turns out to have ended. */
  onSessionEnded: () => void;
}) {
  const id = useId();
  const held = useInstructions(holder);
  const { read } = held;

  // The box's text is the browser's own, as in every other box that is typed into: it has
  // no `value`, so that no draw of the page writes over words that have arrived in it and
  // that the page hasn't heard of yet (ADR 0015, revision "the box's text is the browser's
  // own, and no draw writes it"). It is read at the sending, and written by hand, by a
  // read and by a save alone (`fill`).
  const box = useRef<HTMLTextAreaElement>(null);
  // The text the box was last filled with.
  const filled = useRef<string | null>(null);
  // What the box holds, as far as the page has heard, once it was changed since it was
  // last filled, or its text sent: also where that is the same text again. Nothing while it
  // holds what was read.
  const [typed, setTyped] = useState<string | null>(null);
  // The text that the last save kept, until the box is changed or saved again.
  const [kept, setKept] = useState<string | null>(null);

  const [saving, setSaving] = useState(false);
  // What is wrong with the text, under the box, and what else went wrong with the last
  // save. A failure to read is the hook's own (`held.error`).
  const [wrong, setWrong] = useState<string | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  const failure = problem ?? held.error;

  function fill(element: HTMLTextAreaElement, text: string) {
    element.value = text;
    filled.current = text;
  }

  // What a read says is put into the box before it is painted, unless the box was changed
  // since it was last filled. That is asked of the page's own note, and of the element too,
  // which may hold words the page hasn't heard of yet.
  useLayoutEffect(() => {
    const element = box.current;
    if (element === null || read === null || typed !== null) {
      return;
    }
    if (filled.current === null || element.value === filled.current) {
      fill(element, read);
    }
  }, [read, typed]);

  // "Try again" goes with its notice once the text is read: the keyboard, which was on it,
  // goes on the box, which is there then.
  const triedAgain = useRef(false);
  useLayoutEffect(() => {
    if (failure === null && triedAgain.current) {
      triedAgain.current = false;
      if (keyboardLost()) {
        box.current?.focus();
      }
    }
  }, [failure]);

  async function save(element: HTMLTextAreaElement) {
    // As it was typed: the API takes the white space at its ends off, and counts it first.
    const text = element.value;
    const tooLong = instructionsProblem(text);
    // Whether the box was changed since it was last filled: by the page's own note, or by
    // the element, which may hold words the page hasn't heard of yet.
    const changed = typed !== null || text !== filled.current;
    setTyped(text);
    setKept(null);
    setProblem(null);
    setWrong(tooLong);
    if (tooLong !== null) {
      element.focus();
      return;
    }
    setSaving(true);
    try {
      const answer = await held.replace(text);
      fill(element, answer);
      setTyped(null);
      setKept(answer);
    } catch (error) {
      // What was typed is still in the box, to be changed or saved again.
      if (error instanceof ApiProblem && error.invalid.includes("text")) {
        setWrong(INSTRUCTIONS_TOO_LONG);
      } else {
        setProblem(error);
      }
      if (!changed) {
        // Nobody changed it: it goes on showing what a later read says.
        setTyped(null);
      }
    }
    setSaving(false);
    // The keyboard goes on the box where it is on nothing, as after a press on the button
    // in WebKit, or still in the form. Anywhere else its owner has put it there meanwhile,
    // as into the search over the list: taken from there, the rest of what they type would
    // go into this box.
    if (
      keyboardLost() ||
      element.form?.contains(document.activeElement) === true
    ) {
      element.focus();
    }
  }

  let notice = null;
  if (failure !== null) {
    notice = (
      <Notice
        tone="warning"
        actions={
          isSessionEnd(failure) ? (
            <NoticeButton onClick={onSessionEnded}>
              Start a new session
            </NoticeButton>
          ) : problem === null ? (
            <NoticeButton
              onClick={() => {
                triedAgain.current = true;
                held.refresh();
              }}
            >
              Try again
            </NoticeButton>
          ) : undefined
        }
      >
        {explain(failure)}
      </Notice>
    );
  } else if (kept !== null && kept === read) {
    // Not beside another text: a change of the box takes `kept` away, and a later read may
    // have brought one, saved in another window.
    notice = (
      <Notice>
        {kept === ""
          ? "You have no instructions now."
          : "Your instructions are saved. They hold from your next question."}
      </Notice>
    );
  }

  return (
    <Panel title="Your instructions" wide>
      <p>
        What you write here is told to the model with every question you ask in
        the chat, in all of your conversations: how you want to be answered, or
        what it should know about you. For example, “Always answer in Turkish.”
      </p>
      {guest && (
        <p>
          You are using Actio as a guest: your instructions are kept for a day,
          as your conversations are. They stay yours when you{" "}
          <InAppLink href={SIGNUP} className={TEXT_LINK}>
            sign up
          </InAppLink>
          , and are left behind when you log in to an account you already have.
        </p>
      )}
      {read === null ? (
        (notice ?? (
          <p role="status" className="text-sm text-muted-foreground">
            Reading your instructions…
          </p>
        ))
      ) : (
        <form
          noValidate
          className="space-y-4"
          onSubmit={(event: SyntheticEvent<HTMLFormElement>) => {
            event.preventDefault();
            if (!saving && box.current !== null) {
              void save(box.current);
            }
          }}
        >
          <div className="space-y-1.5">
            <label htmlFor={`${id}-text`} className="block text-sm font-medium">
              Instructions
            </label>
            {/* No `maxLength`: a browser counts an emoji as two characters or more there,
                where the API counts one, and cuts a text short as it is pasted. Eight
                lines, and a longer text scrolls inside it: nothing under it moves as it is
                typed into. While its text is sent it can't be changed, and isn't disabled,
                which would take the keyboard off it. */}
            <textarea
              ref={box}
              id={`${id}-text`}
              rows={8}
              readOnly={saving}
              aria-invalid={wrong !== null ? true : undefined}
              aria-describedby={`${id}-hint ${id}-room${wrong !== null ? ` ${id}-wrong` : ""}`}
              onChange={(event) => {
                const text = event.target.value;
                setTyped(text);
                setKept(null);
                // What is wrong is said at a save, and no longer than it is so.
                setWrong((said) =>
                  said === null ? null : instructionsProblem(text),
                );
              }}
              className={`block read-only:opacity-60 ${BOX}`}
            />
            <p id={`${id}-hint`} className="text-xs text-muted-foreground">
              They are part of every question: they count towards what it costs,
              and take room in the model’s context window.
            </p>
            {/* It changes at every key, and says so to nobody: a screen reader hears it
                with the box it describes. */}
            <p id={`${id}-room`} className="text-xs text-muted-foreground">
              {roomLeft(typed ?? read)}
            </p>
            {wrong !== null && (
              <p id={`${id}-wrong`} className="text-sm text-destructive">
                {wrong}
              </p>
            )}
          </div>
          {/* Between the box, where the keyboard is by then, and the button that was
              pressed: over the box it could be out of a small window's view. */}
          {notice}
          <SubmitButton busy={saving} whileBusy="Saving…">
            Save
          </SubmitButton>
        </form>
      )}
    </Panel>
  );
}
