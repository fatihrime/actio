"use client";

import { useId, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";

import { PLAIN_BUTTON, TEXT_LINK } from "@/components/account/form";
import { InAppLink } from "@/components/in-app-link";
import { Notice } from "@/components/notice";
import { ApiProblem } from "@/lib/api/client";
import type { HandedBack, InboxChatLines } from "@/lib/api/client";
import { explain } from "@/lib/chat/outcomes";
import {
  answerProblem,
  CHANNELS,
  isNotThere,
  isShut,
  keysOf,
  ANSWER_NOT_TAKEN,
  SIDES,
  useInboxChat,
  whoHas,
  wroteSince,
} from "@/lib/inbox";
import type { HeldChat, Holds } from "@/lib/inbox";
import { enterSends, isInputMethods, keyboardLost } from "@/lib/keyboard";
import { INBOX } from "@/lib/location";
import { atTime } from "@/lib/time";

import { Shut, Unread, useTryAgain } from "./unread";

/** The column everything of a chat stands in, as wide as a conversation's. */
const COLUMN = "mx-auto w-full max-w-3xl px-4";

/** A button with what it does beside it: in little room, the lines are given what the two
 * don't take. */
const BESIDE = "flex items-center gap-4";

/** One chat of the inbox: what was said in it, and what can be done to it, once it is
 * read. "Back to the inbox" is there through all of it. */
export function OneChat({
  id,
  holder,
  now,
  onHandedBack,
  onStartOver,
  keyboardToMain,
}: {
  id: string;
  holder: string | null;
  now: number;
  /** Called once the chat was handed back, while it is still the one on the page. */
  onHandedBack: (handed: HandedBack) => void;
  onStartOver: () => void;
  keyboardToMain: () => void;
}) {
  const chat = useInboxChat(holder, id);
  const { read, error } = chat;
  const shut = isShut(error);
  const missing = isNotThere(error);
  const unread = error !== null && !shut && !missing;
  const open = read !== null && !shut && !missing;

  const tryAgain = useTryAgain(
    unread,
    () => void chat.refresh(),
    keyboardToMain,
  );

  // A chat that was open and turns out not to be there any more, or not this session's
  // to see, goes whole, whoever asked for it: the keyboard, where it was on something
  // of it, goes on `main`.
  const wasOpen = useRef(false);
  useLayoutEffect(() => {
    if (wasOpen.current && !open && keyboardLost()) {
      keyboardToMain();
    }
    wasOpen.current = open;
  }, [open, keyboardToMain]);

  if (shut) {
    return <Shut error={error} onStartOver={onStartOver} />;
  }
  const notice = unread ? <Unread error={error} onTryAgain={tryAgain} /> : null;
  return (
    <section
      aria-labelledby={open ? "inbox-chat-heading" : undefined}
      className="flex min-h-0 flex-1 flex-col overflow-y-auto"
    >
      <div className={`flex shrink-0 flex-col gap-4 pt-4 pb-2 ${COLUMN}`}>
        <p className="text-sm">
          <InAppLink
            href={INBOX}
            onFollow={keyboardToMain}
            // Alone in its line, and 24 px high to press: 2 over the line and 2 under it,
            // from the empty room there, so that nothing moves for it.
            className={`-my-0.5 inline-block py-0.5 ${TEXT_LINK}`}
          >
            Back to the inbox
          </InAppLink>
        </p>
        {missing && (
          <Notice>
            This chat isn’t in the inbox any more: it was handed back, or never
            asked for a person.
          </Notice>
        )}
        {read === null && notice}
        {read === null && error === null && (
          <p role="status" className="text-sm text-muted-foreground">
            Loading the chat…
          </p>
        )}
      </div>
      {open && (
        <OpenChat
          chat={chat}
          read={read}
          now={now}
          notice={notice}
          onHandedBack={onHandedBack}
          keyboardToMain={keyboardToMain}
        />
      )}
    </section>
  );
}

/** What is being asked for the chat just now: one thing at a time. */
type Doing = "taking" | "sending" | "handing";

/** What came of the last thing that was asked for the chat, to be said over the
 * buttons. */
interface Said {
  tone: "plain" | "warning";
  words: string;
}

/** A chat that was read: whose it is, its lines, and after them, in one part that is
 * there from the first draw, what can be done to it by whoever has it. */
function OpenChat({
  chat,
  read,
  now,
  notice,
  onHandedBack,
  keyboardToMain,
}: {
  chat: HeldChat;
  read: InboxChatLines;
  now: number;
  /** That it couldn't be read again, where it couldn't. */
  notice: ReactNode;
  onHandedBack: (handed: HandedBack) => void;
  keyboardToMain: () => void;
}) {
  const holds = whoHas(read);
  const [doing, setDoing] = useState<Doing | null>(null);
  const [said, setSaid] = useState<Said | null>(null);
  const [wrong, setWrong] = useState<string | null>(null);

  const id = useId();
  const actions = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const takeOverButton = useRef<HTMLButtonElement>(null);
  const handBackButton = useRef<HTMLButtonElement>(null);

  // Whether the chat is still on the page: what came of a hand-back takes nobody away
  // from where they have gone meanwhile.
  const here = useRef(false);
  useLayoutEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  // Held here too, and not by the buttons alone: an answer is sent once for each
  // request, and nothing tells the second of two from the first (ADR 0087). A press is
  // heard before the draw that disables its button is.
  const underWay = useRef(false);

  /** Begin to do something to the chat, unless something is under way. */
  function begin(what: Doing): boolean {
    if (underWay.current) {
      return false;
    }
    underWay.current = true;
    setDoing(what);
    setSaid(null);
    setWrong(null);
    return true;
  }

  function end() {
    underWay.current = false;
    setDoing(null);
  }

  // Where the keyboard goes once taking over or handing back is done, by what the chat
  // is then: on the answer's box where the chat has become this account's, and
  // otherwise on the button that was pressed, which was disabled meanwhile, or on `main`
  // where that button has gone. Unless whoever pressed it has gone elsewhere with it.
  const pressed = useRef<"take-over" | "hand-back" | null>(null);
  useLayoutEffect(() => {
    if (doing !== null || pressed.current === null) {
      return;
    }
    const from = pressed.current;
    pressed.current = null;
    if (!keyboardStillIn(actions.current)) {
      return;
    }
    let next: HTMLElement | null;
    if (from === "hand-back") {
      next = handBackButton.current;
    } else {
      next = holds === "you" ? box.current : takeOverButton.current;
    }
    next?.focus();
    if (next === null || isHidden(next)) {
      keyboardToMain();
    }
  }, [doing, holds, keyboardToMain]);

  // And where what the keyboard is on is hidden because somebody else has the chat now,
  // or nobody, as a later reading says. Not while the chat is being taken over or handed
  // back: where the keyboard goes then is said above, once that is done.
  useLayoutEffect(() => {
    if (pressed.current !== null) {
      return;
    }
    const on = document.activeElement;
    if (on !== null && actions.current?.contains(on) && isHidden(on)) {
      keyboardToMain();
    }
  }, [holds, keyboardToMain]);

  /** An action was refused, or nothing answered it: say so, and read the chat again,
   * since who has it may have changed. Not a chat that isn't there: that is said in its
   * place, and nothing more is asked for it. */
  async function failed(error: unknown) {
    if (isNotThere(error)) {
      return;
    }
    setSaid({ tone: "warning", words: explain(error) });
    await chat.refresh();
  }

  async function takeOver() {
    if (!begin("taking")) {
      return;
    }
    pressed.current = "take-over";
    try {
      const { told } = await chat.takeOver();
      if (!told) {
        setSaid({
          tone: "plain",
          words:
            "The chat is yours, but it couldn’t be told that a person answers now.",
        });
      }
      await chat.refresh();
    } catch (error) {
      await failed(error);
    }
    end();
  }

  async function answer() {
    const element = box.current;
    if (element === null || underWay.current) {
      return;
    }
    // As it was typed: the API takes the white space at its ends off.
    const text = element.value;
    const problem = answerProblem(text);
    if (problem !== null) {
      setSaid(null);
      setWrong(problem);
      element.focus();
      return;
    }
    begin("sending");
    try {
      await chat.answer(text);
      // Sent, it leaves the box. Its line is shown when the reading says it.
      element.value = "";
      void chat.refresh();
    } catch (error) {
      if (error instanceof ApiProblem && error.status === 422) {
        setWrong(ANSWER_NOT_TAKEN);
        void chat.refresh();
      } else {
        void failed(error);
      }
    }
    end();
    if (keyboardStillIn(actions.current)) {
      element.focus();
    }
  }

  async function handBack() {
    if (!begin("handing")) {
      return;
    }
    pressed.current = "hand-back";
    // A chat that is handed back leaves the inbox, and with it what its person wrote in
    // the last seconds, which nobody would read. So it is read once more first.
    const shown = read.lines;
    try {
      const latest = await chat.readNow();
      if (wroteSince(shown, latest.lines)) {
        setSaid({
          tone: "plain",
          words:
            "The chat wrote something new just now. Read it, then hand back.",
        });
      } else {
        const handed = await chat.handBack();
        if (here.current) {
          onHandedBack(handed);
        }
        return;
      }
    } catch (error) {
      await failed(error);
    }
    end();
  }

  return (
    <>
      <div className={`flex shrink-0 flex-col gap-2 pb-4 ${COLUMN}`}>
        <h2
          id="inbox-chat-heading"
          className="text-2xl font-semibold tracking-tight"
        >
          A chat on {CHANNELS[read.channel]}
        </h2>
        <p className="text-sm text-muted-foreground">
          Asked for a person {atTime(new Date(read.asked_at), new Date(now))}.{" "}
          {whoHasIt(holds, read.taken_at, now)}
        </p>
        {notice}
      </div>
      <Lines read={read} now={now} />
      {/* One element, after the lines from the first draw on: what comes and goes is
          inside it, or hidden. Added after the lines, it would have Safari's engine work
          the style of all of them out again (ADR 0015, revision "nothing is added after
          an element that holds much"). */}
      <div ref={actions} className="shrink-0 border-t border-border">
        <div className={`flex flex-col gap-4 py-4 ${COLUMN}`}>
          {said !== null && <Notice tone={said.tone}>{said.words}</Notice>}
          <div hidden={holds !== "nobody"} className={BESIDE}>
            <button
              ref={takeOverButton}
              type="button"
              disabled={doing !== null}
              aria-describedby={`${id}-taking`}
              onClick={() => void takeOver()}
              className={`shrink-0 ${PLAIN_BUTTON}`}
            >
              Take over
            </button>
            <p id={`${id}-taking`} className="text-sm text-muted-foreground">
              Taking over tells the chat that a person answers from here on. The
              AI assistant answers nothing in it until it is handed back.
            </p>
          </div>
          {/* On the page whoever has the chat, and hidden from all but its holder: what
              was typed stays in the box while the chat changes hands. */}
          <form
            hidden={holds !== "you"}
            noValidate
            className="flex flex-col gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void answer();
            }}
          >
            <label
              htmlFor={`${id}-answer`}
              className="block text-sm font-medium"
            >
              Answer
            </label>
            <textarea
              ref={box}
              id={`${id}-answer`}
              rows={2}
              // Its text is the browser's own, read at the sending: no `value`, as the
              // box a question is written in (ADR 0015, revision "the box's text is the
              // browser's own, and no draw writes it"). And no `maxLength`: a text cut
              // short as it is pasted would be sent for the whole.
              //
              // While it is sent it can't be changed, so that what is taken out of it
              // afterwards is what was sent. Not disabled, which would take the keyboard
              // off it.
              readOnly={doing === "sending"}
              aria-busy={doing === "sending"}
              aria-invalid={wrong !== null ? true : undefined}
              aria-describedby={wrong !== null ? `${id}-wrong` : undefined}
              onKeyDown={(event: KeyboardEvent<HTMLTextAreaElement>) => {
                // As in the box a question is written in: Enter sends, Shift+Enter is a
                // new line, and so is Enter under a finger (`enterSends`), and an Enter
                // that ends an input method's composition is the method's own. An Enter
                // that is held down sends once: its repeats are heard again as soon as
                // the answer was sent, or refused, and would send what is in the box
                // then.
                if (
                  event.key === "Enter" &&
                  enterSends(event.nativeEvent) &&
                  !isInputMethods(event.nativeEvent)
                ) {
                  event.preventDefault();
                  if (!event.repeat) {
                    void answer();
                  }
                }
              }}
              className="field-sizing-content max-h-60 w-full resize-none rounded-lg border border-input bg-card px-3 py-2 outline-none read-only:opacity-60 focus:border-ring focus:ring-2 focus:ring-ring/30 aria-[invalid=true]:border-destructive"
            />
            {wrong !== null && (
              <p id={`${id}-wrong`} className="text-sm text-destructive">
                {wrong}
              </p>
            )}
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={doing !== null}
                className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-60 forced-colors:border"
              >
                {doing === "sending" ? "Sending…" : "Send"}
              </button>
            </div>
          </form>
          <div hidden={holds === "nobody"} className={BESIDE}>
            <button
              ref={handBackButton}
              type="button"
              disabled={doing !== null}
              aria-describedby={holds === "you" ? `${id}-handing` : undefined}
              onClick={() => void handBack()}
              className={`shrink-0 ${PLAIN_BUTTON}`}
            >
              Hand back
            </button>
            <p id={`${id}-handing`} className="text-sm text-muted-foreground">
              {holds === "another"
                ? "Only the account that took a chat over can answer in it."
                : "Handing back tells the chat that the AI assistant answers again."}
            </p>
          </div>
        </div>
      </div>
    </>
  );
}

/** Who has the chat, in a sentence. */
function whoHasIt(holds: Holds, takenAt: string | null, now: number): string {
  if (holds === "nobody" || takenAt === null) {
    return "Nobody has taken it over.";
  }
  const when = atTime(new Date(takenAt), new Date(now));
  return holds === "you"
    ? `You took it over ${when}.`
    : `Another account took it over ${when}.`;
}

/** Whether the page may move the keyboard once a request is over, which can take as long as
 * a channel is given, 15 seconds: where it is on nothing, or still on something of `part`,
 * what can be done to the chat, a button that was disabled or hidden meanwhile included.
 * Anywhere else its owner has put it there: taken from a title that is being typed in the
 * list, the rest of the title would go into the answer's box, and its Enter would send it
 * to a person. */
function keyboardStillIn(part: HTMLElement | null): boolean {
  return keyboardLost() || part?.contains(document.activeElement) === true;
}

/** Whether an element is on the page and not shown, by its own `hidden` or that of one
 * around it. */
function isHidden(element: Element): boolean {
  return element.closest("[hidden]") !== null;
}

/** What was said in the chat, oldest first, each line as it was written: plain text,
 * whoever wrote it. A stranger's words and a model's are never made markup here, and an
 * answer's Markdown is shown as its marks.
 *
 * The newest are in view, without a script: the element that scrolls lays its one child
 * out from its end (`flex-col-reverse`), so it opens there, and stays there while more
 * come. For a reader who has scrolled up, the browser holds what is in view where it is
 * (tried in the three engines: ADR 0088). A chat that fills less than the room stands at
 * its top.
 *
 * It can take the keyboard (`tabIndex`), since nothing in it can: without that, Safari
 * gives no way to scroll it by the keyboard alone. */
function Lines({ read, now }: { read: InboxChatLines; now: number }) {
  const keys = keysOf(read.lines);
  return (
    <div
      role="log"
      aria-label="What was said"
      tabIndex={0}
      className="flex min-h-40 flex-1 flex-col-reverse overflow-y-auto border-t border-border focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <div
        className={`mb-auto flex shrink-0 flex-col gap-4 py-4 text-sm ${COLUMN}`}
      >
        {read.earlier && (
          <p className="text-muted-foreground">Earlier lines aren’t shown.</p>
        )}
        {read.lines.map((line, place) => (
          <article key={keys[place]}>
            <p className="text-xs text-muted-foreground">
              <span className="font-medium text-foreground">
                {SIDES[line.by]}
              </span>{" "}
              {atTime(new Date(line.at), new Date(now))}
            </p>
            <div className="mt-0.5 wrap-break-word whitespace-pre-wrap">
              {line.text}
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
