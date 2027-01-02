import {
  Component,
  createContext,
  memo,
  use,
  useDeferredValue,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type {
  KeyboardEvent,
  MouseEvent,
  ReactNode,
  Ref,
  SyntheticEvent,
} from "react";
import { flushSync } from "react-dom";

import { PaperclipIcon } from "@/components/icons";
import type { ModelTitle, Turn, UploadedDocument } from "@/lib/api/client";
import { callsOf, callUnderWay } from "@/lib/chat/calls";
import type { CallsSaid } from "@/lib/chat/calls";
import { figuresOf, whileWritten } from "@/lib/chat/figures";
import { documentsOf, isBlank, turnOf } from "@/lib/chat/messages";
import type { ChatMessage } from "@/lib/chat/messages";
import { namedInTheAnswer, numbersOf, passagesOf } from "@/lib/chat/passages";
import type { PassagesSaid } from "@/lib/chat/passages";
import { waitingBehind, waitsBehind } from "@/lib/chat/waits";

import { EditQuestion } from "./edit";
import { Feedback } from "./feedback";
// Its type alone: the code comes apart from the page, below.
import type Markdown from "./markdown";
import { usePaced } from "./paced";
import { Passage } from "./passage";
import { useSettled } from "./settled";
import { Versions } from "./versions";

// What turns markdown into headings, tables, code and formulas is large, so it is a
// piece apart from the page: the renderer. A page fetches it once: ahead, once it knows
// whose session it has and the list of conversations is on the page (`fetchRenderer`,
// called by ChatApp, ADR 0016, revision of 2026-11-22), or at once when something
// needs it before that: a question being written (chat.tsx), an answer on the page,
// before its first words, and a stored conversation (`useRenderer`).
//
// Once it is here, an answer is shown as markdown from its first render. While it is on
// its way, none of an answer's words is on the page: shown as written, they would be
// swapped for markdown a moment later, and the page would jump. The answer says that it
// waits, and a stored conversation that the page has is not shown yet (chat-app.tsx).
// But not for long: the page waits for the renderer once, `RENDERER_WAIT_MS` at the
// most, counted from the first moment something on it had words to show, and from then
// on whatever waited, and whatever comes after, is shown as written, to be markdown
// once the renderer is here (`useWaitsForRenderer`, ADR 0016, revision "an answer that
// arrives waits for the renderer too"). When the renderer can't be fetched (the
// installation was upgraded under an open page), words are shown as written at once,
// and for good. So is a piece of an answer whose markdown can't be drawn once it is
// here (`AsWrittenOnError`).

/** How long the page waits for the renderer at the most, by the clock, before what
 * waits for it is shown as written, to become markdown once it is here: a stored
 * conversation since ADR 0016's revision of 2026-11-21, and an answer that arrives since
 * its revision "an answer that arrives waits for the renderer too". On a slow
 * connection (1.6 Mbit/s) the renderer takes 1.7 to 2.4 seconds: a shorter wait would
 * show the marks there. A download that stalls must not hide words the page already
 * has. */
export const RENDERER_WAIT_MS = 3000;

/** How often, at the most, the page's wait goes without looking at the clock. A test
 * moves the clock (tests/clock.ts), and the page notices when it next looks. */
const CLOCK_LOOK_MS = 1000;

/** Where this page's renderer stands: on its way, here, or not to be had. Nothing
 * while nobody has asked for it, and on the server. */
type Renderer =
  | { state: "fetching" }
  | { state: "here"; Markdown: typeof Markdown }
  | { state: "gone" };

let fetched: Renderer | null = null;
// The page's one wait for the renderer: whether it has begun, whether it is over, and
// the timer that looks at the clock until then. Once over, it stays over.
let waitBegun = false;
let waitedOut = false;
let lookAgain: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();

function tellListeners(): void {
  for (const listener of listeners) {
    listener();
  }
}

function become(now: Renderer): void {
  fetched = now;
  if (now.state !== "fetching") {
    // Nothing waits for it any more.
    clearTimeout(lookAgain);
  }
  tellListeners();
}

/** Ask for the renderer, unless this page has already: whatever asks first fetches
 * it, and nothing asks twice. */
export function fetchRenderer(): void {
  if (fetched !== null) {
    return;
  }
  become({ state: "fetching" });
  void import("./markdown").then(
    (module) => {
      become({ state: "here", Markdown: module.default });
    },
    () => {
      become({ state: "gone" });
    },
  );
}

/** Begin the page's wait for the renderer, unless it has begun, or the renderer's
 * fetch is over. It ends `RENDERER_WAIT_MS` later by the clock, for everything that
 * waits, whether or not what began it is still on the page. */
function beginWait(): void {
  if (waitBegun || (fetched !== null && fetched.state !== "fetching")) {
    return;
  }
  waitBegun = true;
  const until = Date.now() + RENDERER_WAIT_MS;
  function look() {
    const left = until - Date.now();
    if (left > 0) {
      lookAgain = setTimeout(look, Math.min(left, CLOCK_LOOK_MS));
      return;
    }
    waitedOut = true;
    tellListeners();
  }
  lookAgain = setTimeout(look, Math.min(RENDERER_WAIT_MS, CLOCK_LOOK_MS));
}

function listen(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The renderer as it stands, asked for if nobody has yet. */
export function useRenderer(): Renderer | null {
  useEffect(fetchRenderer, []);
  return useSyncExternalStore(
    listen,
    () => fetched,
    () => null,
  );
}

/** Whether words that are to be shown wait for the renderer: while nobody has asked for
 * it or it is being fetched, until the page's wait for it is over. `words` says
 * whether there are any to show yet: the page's wait begins at the first moment that
 * something on it has words and no renderer, and is told to everything that waits when
 * it is over. The renderer is asked for, if nobody has yet. */
export function useWaitsForRenderer(words: boolean): boolean {
  const renderer = useRenderer();
  const over = useSyncExternalStore(
    listen,
    () => waitedOut,
    () => false,
  );
  const waits =
    words && (renderer === null || renderer.state === "fetching") && !over;
  useEffect(() => {
    if (waits) {
      beginWait();
    }
  }, [waits]);
  return waits;
}

/** Whether an answer that has words still waits for the renderer with them, for what
 * stands beside the answers and must not come before an answer's words: the button that
 * asks for another answer (`Chat`, ADR 0092). As `useWaitsForRenderer` says it of an
 * answer with words, but this asks for no renderer and begins no wait: the answer on the
 * page has done both. So a new chat, which has no answer yet, fetches nothing for it. */
export function useAnswersWaitForRenderer(): boolean {
  const renderer = useSyncExternalStore(
    listen,
    () => fetched,
    () => null,
  );
  const over = useSyncExternalStore(
    listen,
    () => waitedOut,
    () => false,
  );
  return (renderer === null || renderer.state === "fetching") && !over;
}

/** The models on offer, by their ids and titles alone: the list of models as the page
 * last read it, and until it has, a stored conversation's own read of them (ADR 0032,
 * revision "a conversation's read names the models on offer, and an answer's line names
 * its model from the first draw"), or `null` while there is neither, as in a new chat.
 * What an answer took names the model that wrote it by its title there, and the one
 * asked when another wrote it, and says nothing of the asked model's own answer where it
 * is the one model on offer (`figuresOf`). Given to the conversation's messages by
 * `Chat`, and read by `Took` alone. A context, and no property of `Message`: the models
 * are read again while the model that answers can't, and that draws `Took` again, never
 * the answers' words. */
export const ModelsOnOffer = createContext<readonly ModelTitle[] | null>(null);

/** What sets the message apart that a search found and a press on its row led to: a line
 * around it, a little off it, in a colour of its own, of the mark's hue and far enough from
 * the page's ground to be seen as a line (`app/globals.css`). Styled by the article's own
 * `aria-current`, which says the same to a screen reader, and never by an element around
 * it. An outline, and not a ground: it takes no room, and is there where a system's own
 * colours take the place of the page's, whose ground is one for everything (ADR 0018,
 * revision "a press on what was found leads to its message"). */
const SET_APART =
  "aria-[current=true]:rounded-sm aria-[current=true]:outline-2 aria-[current=true]:outline-offset-6 aria-[current=true]:outline-mark-line";

/** One message of a conversation: a question, or a model's answer.
 *
 * Drawn again only when its message or `writing` changed (`memo`): not at each step of
 * a long conversation coming onto the page, each key pressed in the box, or each piece
 * of an answer arriving below it. So nothing that is made anew at every render may be
 * passed to it: `found` is the same for as long as the message is there. What the control
 * under it that goes between its versions needs of the conversation, `Versions` reads by
 * itself (ADR 0091), what the button that edits a question needs of it, `EditQuestion`
 * does (ADR 0093), and what the buttons that say an answer was good or bad need of it,
 * `Feedback` does (ADR 0100). */
export const Message = memo(function Message({
  message,
  writing = false,
  found = false,
}: {
  message: ChatMessage;
  /** Whether this answer is still arriving. */
  writing?: boolean;
  /** Whether this is the message that a search found, and that its conversation was opened
   * at: its article is set apart. */
  found?: boolean;
}) {
  if (message.role === "user") {
    // A question is shown as it was typed: someone who types a star means a star. Its
    // id is how the page finds it again, as the place where a reader left the
    // conversation (follow.ts). The documents it brought stand after it, and after them,
    // in one line at the right, the button that edits it and which of its versions it is,
    // where it has more than one, and the article stays the question's words (ADR 0062,
    // ADR 0091, ADR 0093). The line is brought close under what stands above it, as the
    // files are under the question.
    const documents = documentsOf(message);
    return (
      <>
        <article
          aria-label="You"
          aria-current={found ? "true" : undefined}
          data-message-id={message.id}
          className={`flex justify-end ${SET_APART}`}
        >
          <div className="max-w-[85%] rounded-2xl bg-muted px-4 py-2.5 wrap-break-word whitespace-pre-wrap forced-colors:border">
            {message.parts.map((part, index) =>
              part.type === "text" ? (
                <span key={index}>{part.text}</span>
              ) : null,
            )}
          </div>
        </article>
        {documents.length > 0 && <Brought documents={documents} />}
        <div className="-mt-4 ml-auto flex w-fit items-center gap-1.5">
          <EditQuestion question={message} />
          <Versions message={message} />
        </div>
      </>
    );
  }
  return <Answer message={message} writing={writing} found={found} />;
});

/** The documents a question brought, under it, in the order it named them: as the
 * conversation's read says them, or, for a question just sent, those it was sent naming
 * (`documentsOf`). Each by its name, cut by the styles where it is long and whole in its
 * `title`, as a row of the box says a file (`AttachedFiles`). Nothing can be done with
 * a file here: no button, no link.
 *
 * Quiet, and the question's: at the right, as the question is, and close under it. It
 * is the question's next sibling in the log, which puts `gap-6` between its children: a
 * margin of less than nothing brings it to 8 px under the question's bubble, as the line
 * of what an answer took is brought under its answer. Each file stands apart by its
 * ground alone, which a line replaces where a system's colours take the place of the
 * page's (app/globals.css). */
function Brought({ documents }: { documents: readonly UploadedDocument[] }) {
  return (
    <ul
      // A list without its marks is no list to Safari's screen reader unless it says so.
      role="list"
      aria-label="Files with this question"
      // The log is a live region, which says what is added to it. This is no news: the
      // person attached these files, and was told of each as it became ready.
      aria-live="off"
      className="-mt-4 ml-auto flex max-w-[85%] flex-wrap justify-end gap-1.5 text-xs text-muted-foreground"
    >
      {documents.map((document) => (
        <li
          key={document.id}
          className="flex max-w-full min-w-0 items-center gap-1.5 rounded-md bg-muted px-2 py-1 forced-colors:border"
        >
          <PaperclipIcon />
          <span className="truncate" title={document.name}>
            {document.name}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** A model's answer: what it thought, its words, what its tools did, the passages it was
 * shown, what it took, which of its question's answers it is, where there are more, and
 * whether it was said to be good or bad.
 *
 * Until something of it is drawn, it says that it waits for the model, or, while its
 * stream says so, behind how many other answers it waits at its model's gate
 * (`waitsBehind`, read from the message itself). So it does, in the same line, after a
 * call of one of the chat's tools, until something of it is drawn after that call, and
 * while the call's tool runs it says what the tool does in its place (`callUnderWay`,
 * ADR 0071). A call itself is never drawn in the answer.
 *
 * None of them is on the page while the renderer is on its way, whether the answer is
 * still arriving or already complete, until the page's wait for it is over
 * (`useWaitsForRenderer`). Meanwhile the answer says what it says before its first
 * word, once. Then all of them are shown at once, as markdown from their first render,
 * or as written when the wait ran out. It asks for the renderer as soon as it is on the
 * page, before its first word.
 *
 * What its tools did, the passages of documents its model was shown, what the answer
 * took, and in one line which of its versions it is and the buttons that say it was good
 * or bad come under it, after its article and in that order, once its words are shown and
 * its turn has ended, as its parts and its record say (`Took`, `Calls`, `Passages`,
 * `Figures`, `Versions`, `Feedback`): for an answer that arrived here, a frame after its
 * last words, and while it arrives nothing of them, but that another model than the one
 * asked writes it, and why.
 *
 * Where its words name one of those passages by its number, `[3]`, the number is a
 * button that leads to it, once its turn has ended and its words no longer arrive, and
 * never in a thought (ADR 0064): a press, a click or Enter or Space let go, opens the
 * line under the answer and that passage's item (`toItsPassage`, `keyLetGoOnANumber`),
 * through a handle the line gives, which this holds in a ref (`lead`): the line draws
 * its list first where nothing had opened it yet (`Passages`). While the answer arrives
 * its numbers are text, as the line they lead to isn't there yet. A stored answer has
 * its buttons from its first draw. One that arrived here has them in a draw of their
 * own, right after the draw in which it ends, which React may interrupt: to make them,
 * the renderer works the answer's whole markdown out once more, and in the draw of its
 * end that took a long answer's last frame past 50 ms (ADR 0064, revision "the numbers
 * come in a draw of their own, after the answer's end"). So the draw in which an answer
 * ends is the same with passages as without, and the line under it says which passages
 * it names in the draw that brings the buttons (`Passages`).
 *
 * An answer that is over and has nothing in it to read has no article, and nothing is said
 * of it but which of its versions it is, where it has more than one: that stands where the
 * answer would, by the wait it comes by under any answer, since it is the way to the
 * others (`Took`, ADR 0091, revision "an answer with nothing to read says which of its
 * versions it is"). With one version, such an answer draws nothing at all. */
function Answer({
  message,
  writing,
  found,
}: {
  message: ChatMessage;
  writing: boolean;
  found: boolean;
}) {
  const turn = turnOf(message);
  // What a press on a passage's number leads through: the handle of the line under the
  // answer, which the line gives while it is on the page (`Passages`), and nothing before
  // it comes. Read when a number is pressed, never in a draw.
  const lead = useRef<Lead>(null);
  // The numbers that are buttons where the words name them, joined by commas: React
  // compares a deferred value with the one before by `Object.is`, and an array made at
  // each draw would be another at each. In a draw that is urgent, as the one in which an
  // answer ends, the value is the one before, and React draws the answer again with the
  // new one right after, at a transition's priority, in slices it gives up and starts
  // again when something urgent comes. A first draw, a stored answer's, has it at once,
  // and so has a draw that is itself a transition's.
  const numbers = useDeferredValue(
    writing || turn === null ? "" : numbersOf(turn).join(","),
  );
  const passages =
    numbers === "" ? NO_PASSAGES : numbers.split(",").map(Number);
  const parts = message.parts.filter(
    (part) => part.type === "text" || part.type === "reasoning",
  );
  // A piece of text that has begun and has no words yet draws nothing, and until
  // something is drawn the answer goes on saying that it waits for the model. A piece
  // begins a moment before its first words: drawn from its beginning, it stood there
  // empty in place of the wait, for as long as its first words took, and the
  // conversation got shorter and then longer again under whoever was reading its end
  // (ADR 0015, revision "an answer waits for the model until it has words"). A thought
  // that has begun says so by itself.
  const drawn = (part: (typeof parts)[number]) =>
    part.type === "reasoning" || part.text.trim() !== "";
  const shown = parts.filter(drawn);
  // The last piece that is drawn is the one that can still be arriving. So a thought
  // stays open until the text after it has words, and folds away as they come: not a
  // moment before, with nothing yet in its place.
  const last = parts.map(drawn).lastIndexOf(true);
  const waits = useWaitsForRenderer(shown.length > 0);
  // Nothing of the answer is drawn yet: it may wait at its model's gate, and says so
  // when its stream said behind how many. Never while its words wait for the renderer,
  // nor once a thought or a word is drawn.
  const beginning = writing && shown.length === 0;
  // Nothing is drawn after the answer's last call of a tool: the tool runs, or its model
  // is asked again with what the tool gave, and may wait at its gate again. The answer
  // waits as before its first word, in the one line, under what is drawn, until a thought
  // or a word of the next request is drawn, the first words the first thing drawn of
  // them, as there (ADR 0071). A call is no part of what is drawn.
  const lastCall = message.parts
    .map((part) => part.type === "dynamic-tool")
    .lastIndexOf(true);
  const sinceACall =
    writing &&
    lastCall >= 0 &&
    !message.parts
      .slice(lastCall + 1)
      .some(
        (part) =>
          (part.type === "text" || part.type === "reasoning") && drawn(part),
      );
  // An answer that is over and has nothing in it to read: nothing arrived, because its
  // turn failed before a word or completed with none, or nothing but blank space did, or
  // its model called a tool and wrote no word after it. There is no article to draw of it.
  // Why no answer came is said in its place (`outcomeOf`, chat.tsx).
  const nothing = !writing && isBlank(message);
  // The article is the model's words and nothing else, a passage's number among them a
  // button. What the page says about the answer stands after it, as the notice of how a
  // turn ended does (chat.tsx). Its id is an attribute, and no text of it, as a
  // question's is. A press on a passage's number, a click or a key, is heard here, for
  // all of them.
  //
  // `Took` keeps its place whether or not there is an article: it was there while the
  // answer arrived, and so waits for the frame after its end also where the article went
  // with that end (`useSettled`).
  return (
    <>
      {!nothing && (
        <article
          aria-label="Actio"
          aria-current={found ? "true" : undefined}
          data-message-id={message.id}
          className={`space-y-3 ${SET_APART}`}
          onClick={(event) => {
            toItsPassage(event, lead.current);
          }}
          onKeyDown={keyOnANumber}
          onKeyUp={(event) => {
            keyLetGoOnANumber(event, lead.current);
          }}
        >
          {!waits &&
            parts.map((part, index) => {
              if (!drawn(part)) {
                return null;
              }
              const arriving = writing && index === last;
              return part.type === "reasoning" ? (
                <Reasoning key={index} text={part.text} writing={arriving} />
              ) : (
                <Words
                  key={index}
                  text={part.text}
                  writing={arriving}
                  passages={passages}
                />
              );
            })}
          {(beginning || sinceACall || waits) && (
            <Waiting
              behind={beginning || sinceACall ? waitsBehind(message) : 0}
              calling={writing ? callUnderWay(message.parts) : null}
            />
          )}
        </article>
      )}
      <Took
        turn={turn}
        message={message}
        writing={writing}
        waits={waits}
        nothing={nothing}
        lead={lead}
      />
    </>
  );
}

/** No passage's number is a button. */
const NO_PASSAGES: readonly number[] = [];

/** A passage's number in an answer's words, which the page made a button of: a span with
 * a button's role, the number in its `data-passage` (`passageNumbers` in
 * lib/chat/markdown.ts). Looked for in the answer's article alone: the item it leads to
 * has a `data-passage` of its own, and no role. */
const PASSAGE_BUTTON = '[role="button"][data-passage]';

/** The passage's number an event in an answer's article was on, if it was on one. */
function numberAt(target: EventTarget): Element | null {
  return target instanceof Element ? target.closest(PASSAGE_BUTTON) : null;
}

/** What leads a press on a passage's number in an answer to that passage, given its
 * number as the record has it: the handle of the line under the answer (`Passages`),
 * which `Answer` holds in a ref. */
type Lead = (passage: number) => void;

/** A click on a passage's number in an answer, heard on the answer's article: leads to
 * its passage, through the line under the answer (`lead`). With no line there yet, as
 * when an answer's numbers became buttons before the frame its line comes in, a frame
 * after its last words (`useSettled`), there is no handle, and nothing happens. */
function toItsPassage(event: MouseEvent<HTMLElement>, lead: Lead | null): void {
  const pressed = numberAt(event.target);
  if (pressed !== null) {
    lead?.(Number(pressed.getAttribute("data-passage")));
  }
}

/** The passage's number that Enter or Space was pressed on, or let go on, in an answer's
 * article, if it was one of the two keys and on a number: any other key, and a key on
 * anything else in the article, as its links and its blocks' own buttons, is left
 * alone. */
function keyedNumber(event: KeyboardEvent<HTMLElement>): Element | null {
  return event.key === "Enter" || event.key === " "
    ? numberAt(event.target)
    : null;
}

/** Enter or Space going down on a passage's number in an answer, heard on the answer's
 * article: the key does nothing of its own, as Space's scroll of the page, also while it
 * is held and repeats. What it does comes when it is let go (`keyLetGoOnANumber`). */
function keyOnANumber(event: KeyboardEvent<HTMLElement>): void {
  if (keyedNumber(event) !== null) {
    event.preventDefault();
  }
}

/** Enter or Space let go on a passage's number in an answer: a span with a button's
 * role gets no click from the keyboard, so the key does what a click does
 * (`toItsPassage`). When the key is let go, as a button's own Space, and never while it
 * goes down: the press puts the keyboard on the item's line, and the rest of a key that
 * is still down would be that line's. Measured in three engines: Space held until it
 * repeated, acted on as it went down, left the item folded again when it was let go, and
 * a held Enter folded and opened it by turns in two of them. */
function keyLetGoOnANumber(
  event: KeyboardEvent<HTMLElement>,
  lead: Lead | null,
): void {
  const pressed = keyedNumber(event);
  if (pressed !== null) {
    lead?.(Number(pressed.getAttribute("data-passage")));
  }
}

/** What a press on a passage's number in an answer does once the line under the answer
 * has its list on the page (`Passages`): opens the line, and in it that passage's item,
 * puts the keyboard on the item's line and brings the item to the middle of the window
 * (ADR 0064).
 *
 * Both are opened as the reader opens them, by their own `open`, here: no state of
 * React's for either, and nothing of the answer drawn again, so that both stay the
 * browser's own and a draw leaves them as the reader left them. Nothing here asks for the
 * passage's text: the item asks at its own toggle, which the browser fires once this is
 * over, and an item that is open stays open with its text, and asks nothing again. With
 * no item of that number, nothing happens. */
function toThePassageOf(line: HTMLDetailsElement, passage: number): void {
  const item = line.querySelector(`details[data-passage="${String(passage)}"]`);
  if (!(item instanceof HTMLDetailsElement)) {
    return;
  }
  line.open = true;
  item.open = true;
  item.querySelector("summary")?.focus({ preventScroll: true });
  // The middle of the window, also when it was in view: its text comes under it a moment
  // later, and has the room there.
  item.scrollIntoView({ block: "center" });
}

/** What an answer's tools did, the passages its model was shown, what the answer took, and
 * last, in one line, which of its versions it is, with the way to the others (`Versions`),
 * and the buttons that say it was good or bad (`Feedback`), once they are to be said: its
 * words are shown, its turn has ended, and, for an answer that arrived on this page, the
 * frame with its last words has been painted (`useSettled`, which says why). All by that
 * one wait, so that they come in the same frame, and none waits for another: a turn shown
 * passages with no figure to say says the passages all the same. That wait is kept here,
 * and not in `Answer`: a frame later this is drawn again, and the answer's words are not.
 * So are the models on offer, which name the model that wrote the answer
 * (`ModelsOnOffer`): read here, they draw this again when they change, as when the list of
 * models takes the place of a stored conversation's own, and nothing else of the answer.
 *
 * One thing is said before that wait, and without it: that a model asked in another's
 * place writes the answer, and why, from the draw in which the turn's record first names it
 * (`whileWritten`), which its stream says right before the answer's first piece. So it is
 * there while the answer says that it waits for its model, and while its words wait for the
 * renderer. It is the line of what the answer took with that one item, and the same words
 * are the line's last once the rest is said: so its element stays on the page, and the
 * others come before it (`Figures`). In the draw in which the answer ends, whose frame is
 * the long one, the line is as it was (ADR 0028, revision "a turn says why its model didn't
 * answer, and the page says so from the stand-in's first piece on").
 *
 * What the tools did is said from the answer's parts, the message's own, and how fast
 * its model wrote is said of an answer that called a tool by its server's time alone
 * (`figuresOf`). A turn shown passages is offered no tool (ADR 0068, decision 3), so the
 * two lines never stand together, and the passages' line, which reads the answer's
 * article as the element before it, has the article there.
 *
 * The line comes by that wait whether or not the answer's numbers are buttons yet: they
 * come in a draw of `Answer`'s own after the draw of its end, which may be done before
 * that frame or after it. That draw draws this again too, not memoized, and the passages
 * are said anew in it (`passagesOf`), which has the line read the answer's buttons again
 * in its commit (`Passages`).
 *
 * The last line, of the versions and the two buttons, is there under every answer with
 * something to read, the buttons alone in it where the answer has one version, and is
 * brought close under what stands above it, as each of the others is. Of an answer with
 * nothing to read (`nothing`), which has no article, the control of its versions is said
 * alone, in no line, by the same wait: so it comes with the notice of how its turn ended,
 * which stands under it.
 *
 * `lead` is `Answer`'s ref, handed down to the line, which gives it its handle while it
 * is on the page: what a press on a number in the answer calls. */
function Took({
  turn,
  message,
  writing,
  waits,
  nothing,
  lead,
}: {
  turn: Turn | null;
  message: ChatMessage;
  writing: boolean;
  waits: boolean;
  nothing: boolean;
  lead: Ref<Lead>;
}) {
  const settled = useSettled(writing);
  const models = use(ModelsOnOffer);
  const ended = settled && !waits && !nothing ? turn : null;
  // Of a turn that has ended, as the passages and the figures are: a call that has its
  // input and no end is then one that didn't finish.
  const called =
    ended === null || ended.status === "running"
      ? null
      : callsOf(message.parts);
  const shown = ended === null ? null : passagesOf(ended);
  // Until then the line says one thing alone, and only of an answer that a model asked in
  // another's place writes: that it does, and why. Also once the record has the rest, in
  // the draw in which the answer ends: that one changes nothing of the line.
  const figures =
    turn === null || nothing
      ? []
      : ended === null
        ? whileWritten(turn, models)
        : figuresOf(ended, models, called !== null);
  // An answer whose turn the page last heard of as running, as one it stopped reading
  // and hasn't asked the server about yet, may still be written: nothing is said of its
  // versions either, and nothing can be said of it, which the server may not have yet.
  const over = settled && !waits && turn?.status !== "running";
  return (
    <>
      {called !== null && <Calls said={called} />}
      {shown !== null && <Passages said={shown} lead={lead} />}
      {figures.length > 0 && <Figures figures={figures} />}
      {over && nothing && <Versions message={message} />}
      {over && !nothing && (
        <div
          // The log is a live region, which says what is added to it. This is no news, as
          // what the answer took isn't.
          aria-live="off"
          className="-mt-4 flex w-fit items-center gap-1.5"
        >
          <Versions message={message} />
          <Feedback answer={message} />
        </div>
      )}
    </>
  );
}

/** What an answer's tools did, as its parts say each call (`callsOf`): one quiet line
 * under the answer that says it counted by kind, "1 web search, 2 pages read", folded,
 * which opens to the list of the calls, in the answer's order, each in a sentence, with
 * what it looked for, and under it the places it read or found, each by its title and
 * its address. Never in the answer's article, which is the model's words alone (ADR
 * 0071).
 *
 * Everything a tool or a model wrote, a query, a title, an address, a tool's name, an
 * error's sentence, is text: never markdown, never HTML. An address is a link only where
 * it is one of the web's, `http` or `https` (`Source.link`), and its words are the
 * address itself, whole, so that its reader sees where it leads: it opens in a new tab
 * that can't reach back into this one, and is sent no referrer. No dialog asks first, as
 * one does for a link in a model's words (ADR 0016), whose words may name another site
 * than its address. The address of a call that failed is text, never a link: it may be
 * one inside the installation.
 *
 * Built as the passages' line is (`Passages`), with nothing of its own shared with it:
 * folded at first, opened and closed by the browser alone, no state of the page's for
 * whether it is open and no `open` that a render writes; its list drawn once the line
 * is first opened, and from then on, in the click on its sentence before the browser
 * opens it, or at its own toggle where something else opened it (ADR 0062, revision "the
 * list under a line is drawn once the line is opened"), so that a line never opened
 * holds its `summary` alone; its sentence takes the keyboard as the browser gives it, and
 * shows it as the page's other controls do, and so do its links. It stands after the
 * answer's article, before the passages and the figures, brought close under the answer
 * as they are, and a screen reader isn't told of it when it comes. A query, a title or an
 * address wider than the line folds there, inside a word where one alone is wider, and
 * the conversation never scrolls sideways. */
function Calls({ said }: { said: CallsSaid }) {
  // Whether the list is drawn: from the line's first opening on.
  const [drawn, setDrawn] = useState(false);
  // The reader's press on the line's own sentence, by the mouse or by a key, which the
  // browser makes a click: the list is drawn in the click itself, before the browser
  // opens the line, so that the line opens with its list in it. A click that folds the
  // line draws nothing new.
  function pressed() {
    setDrawn(true);
  }
  // The line's own toggle that finds it open, for a line opened any other way than by a
  // press on its sentence. Nothing inside the line toggles: this asks all the same that
  // the toggle is the line's own, as the passages' line does.
  function toggled(event: SyntheticEvent<HTMLDetailsElement>) {
    if (event.target === event.currentTarget && event.currentTarget.open) {
      setDrawn(true);
    }
  }
  return (
    <details
      onToggle={toggled}
      // The log is a live region, which says what is added to it. This is no news, as
      // what the answer took isn't.
      aria-live="off"
      className="-mt-4 text-xs text-muted-foreground"
    >
      <summary
        onClick={pressed}
        // 24 px high to press: 4 around its one line of words, taken from the empty room
        // there, so that nothing moves for it (ADR 0103). The outline is drawn inside
        // those 4, 2 px off the words, as it would be around the words alone.
        className="-m-1 w-fit cursor-pointer rounded-lg p-1 select-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        {said.summary}
      </summary>
      {/* With its items, never before them, and after the `summary`, which holds one
          sentence: nothing is added after an element that holds much. */}
      {drawn && (
        <ul
          // A list without its marks is no list to Safari's screen reader unless it says
          // so.
          role="list"
          aria-label="What the tools did"
          className="mt-1 flex flex-col gap-1"
        >
          {said.items.map((item) => (
            <li key={item.id} className="wrap-anywhere">
              {item.said}
              {item.sources.length > 0 && (
                <ul
                  role="list"
                  // An address is 24 px high to press, 4 of them over its words and 4
                  // under: with the 8 between two places, two addresses with no title
                  // between them meet at their edges, and neither lies on the other.
                  className="mt-0.5 flex flex-col gap-2 pl-3"
                >
                  {item.sources.map((source, index) => (
                    <li key={index} className="flex flex-col">
                      {source.title !== null && <span>{source.title}</span>}
                      {source.link ? (
                        <a
                          href={source.address}
                          target="_blank"
                          rel="noopener noreferrer"
                          referrerPolicy="no-referrer"
                          // The 4 on each side as the line's own sentence has them,
                          // with the outline inside them; a long address folds where
                          // it did without them.
                          className="-m-1 w-fit rounded-lg p-1 underline underline-offset-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
                        >
                          {source.address}
                        </a>
                      ) : (
                        <span>{source.address}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

/** The passages of documents an answer's model was shown, all of them, as its turn's
 * record says them, whether or not the answer names them (`passagesOf`). One quiet line
 * under the answer that says how many, folded, which opens to the list of them, in the
 * record's order, each by its number as the answer writes it, its document's name and
 * where in the document it is from. A document deleted since is named as the record
 * names it. Each item is a folded line of its own, which opens to its passage's text
 * (`Passage`, ADR 0063): opening this line asks for none of them.
 *
 * Those the answer names are marked, and the line says how many (`namedInTheAnswer`,
 * ADR 0064): named means that the answer's article, the element before this one, holds
 * a button for that number, which the page made of it there (`passageNumbers` in
 * lib/chat/markdown.ts). That is read from the article itself, never from the answer's
 * text, which nothing here parses again: in a layout effect, and again at each draw of
 * the answer, so that the marks are painted with the buttons they are read from, never
 * before them nor a paint after them. A stored answer's line has them from its first
 * paint. An arriving answer's numbers become buttons in a draw of `Answer`'s own after
 * its end (`useDeferredValue`), and its line, which comes a frame after its last words,
 * may stand before them without its marks: it says them in the commit that brings the
 * buttons.
 *
 * Folded at first, and opened and closed by the browser alone, or by a press on a
 * passage's number in the answer, which sets its `open` as the browser would
 * (`toThePassageOf`): no state of the page's for whether it is open, and no `open` that
 * a render writes, so that drawing this again leaves it as the reader left it. Opening
 * it changes what is inside it alone. Its line takes the keyboard as the browser gives
 * it, and shows it as the page's other controls do.
 *
 * Its list is drawn once the line is first opened, and from then on for as long as it is
 * on the page, folded or open (ADR 0062, revision "the list under a line is drawn once
 * the line is opened"): a line never opened holds its `summary` and nothing else. Drawn
 * under every folded line, the lists were most of the elements a long conversation's
 * documents added to the page, six items an answer, and a change of light and dark took
 * longer for them. Whether the list is drawn is one state of the line's (`drawn`),
 * which only ever goes from no to yes, and is not whether the line is open: an item
 * keeps its text in its own state, which would go each time the line was folded. Opened
 * by the reader, the line draws its list in the click on its sentence, before the browser
 * opens it (`pressed`), and a line opened any other way at its own toggle, which the
 * browser fires once it has opened the line (`toggled`). A press on a number calls this
 * line's handle, which `Answer` holds (`lead`): it draws the list there and then, before
 * it looks for the item to open.
 *
 * It is the answer's next sibling in the log, before what the answer took, and is
 * brought close under its answer as that line is (`Figures`). A name or a heading wider
 * than the line folds there, inside a word where one alone is wider: a name may be 255
 * characters, and a heading 200, and the conversation never scrolls sideways. */
function Passages({ said, lead }: { said: PassagesSaid; lead: Ref<Lead> }) {
  const line = useRef<HTMLDetailsElement>(null);
  // Whether the list is drawn: from the line's first opening on.
  const [drawn, setDrawn] = useState(false);
  // What a press on one of the answer's numbers calls, with the passage's number
  // (`toItsPassage`). React draws a state set in a press's handler once the handler is
  // over, and the item would not be on the page yet to be opened: so the list is drawn
  // here at once (`flushSync`), this line alone, and then the line and the item are
  // opened (`toThePassageOf`). A number this line has no item of draws nothing, and
  // opens nothing.
  useImperativeHandle(
    lead,
    () => (passage: number) => {
      const here = line.current;
      if (
        here === null ||
        !said.items.some((item) => item.passage === passage)
      ) {
        return;
      }
      flushSync(() => {
        setDrawn(true);
      });
      toThePassageOf(here, passage);
    },
    [said],
  );
  // The reader's press on the line's own sentence, by the mouse or by a key, which the
  // browser makes a click: the list is drawn in the click itself, before the browser
  // opens the line, so that the line opens with its list in it. Drawn at the toggle
  // alone, which the browser fires in a task after it has opened the line, the list came
  // two frames after the line opened in Chromium (ADR 0062, the revision's "Measured").
  // A click that folds the line draws nothing new.
  function pressed() {
    setDrawn(true);
  }
  // The line's own toggle that finds it open, for a line opened any other way than by a
  // press on its sentence: the list is drawn from then on. React hands an item's toggle
  // up to this handler too, though the browser's event doesn't bubble (ADR 0063). An item
  // can toggle only where the list is drawn already, so heard here it would change
  // nothing; this asks all the same that the toggle is the line's own, so that the
  // handler is the line's alone. No test tells the two apart.
  function toggled(event: SyntheticEvent<HTMLDetailsElement>) {
    if (event.target === event.currentTarget && event.currentTarget.open) {
      setDrawn(true);
    }
  }
  const [named, setNamed] = useState<readonly number[]>(NO_PASSAGES);
  // Read again at each draw of the answer, whose words may have new buttons: `Took` says
  // the passages anew at each, and at no draw of this line's own. The draw that brings
  // an arriving answer's numbers is one of them, `Answer`'s own: so they are read in its
  // commit, before its paint.
  useLayoutEffect(() => {
    const now = namedBy(line.current?.previousElementSibling ?? null);
    setNamed((was) => (was.join() === now.join() ? was : now));
  }, [said]);
  const words = namedInTheAnswer(said, named);
  return (
    <details
      ref={line}
      onToggle={toggled}
      // The log is a live region, which says what is added to it. This is no news,
      // as what the answer took isn't.
      aria-live="off"
      className="-mt-4 text-xs text-muted-foreground"
    >
      <summary
        onClick={pressed}
        // 24 px high to press, as the line of what the tools did (`Calls`).
        className="-m-1 w-fit cursor-pointer rounded-lg p-1 select-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        {words.summary}
      </summary>
      {/* With its items, never before them, and after the `summary`, which holds one
          sentence: nothing is added after an element that holds much. */}
      {drawn && (
        <ul
          // A list without its marks is no list to Safari's screen reader unless it says
          // so.
          role="list"
          aria-label="Passages shown to the model"
          // Each item's line is 24 px high to press too, 4 of them over its words and 4
          // under (`Passage`): the room between two items' words, and between the line's
          // own and the first item's, is the 8 that the two take of it.
          className="mt-2 flex flex-col gap-2"
        >
          {words.items.map((item) => (
            <Passage key={item.number} item={item} />
          ))}
        </ul>
      )}
    </details>
  );
}

/** The numbers of the passages an answer names: of the buttons the page made of them in
 * its article, each once, from the smallest. */
function namedBy(article: Element | null): number[] {
  if (article === null) {
    return [];
  }
  const numbers = Array.from(
    article.querySelectorAll(PASSAGE_BUTTON),
    (button) => Number(button.getAttribute("data-passage")),
  );
  return [...new Set(numbers)].sort((one, other) => one - other);
}

/** What an answer took, in one quiet line under it: how fast its model wrote, how long
 * its first word took, what it cost, and which model wrote it, where a reader could
 * take it for another's (`figuresOf`); and while the answer arrives, the last of these
 * alone, of a model that writes it in another's place (`whileWritten`). There for everyone,
 * not on hover, which a phone and a keyboard don't have. A list a screen reader names, with
 * an item a figure, each the same element for as long as it says the same; the dots between
 * them are drawn, and have nothing to say. It is the answer's
 * next sibling in the log, or the passages' its model was shown (`Passages`), and the
 * log puts `gap-6` between its children: a margin of less than nothing brings it to 8 px
 * under what is before it, so that it reads as that answer's.
 *
 * An item goes to the next row whole when it doesn't fit beside the one before it. One
 * wider than the whole row, as a model's long title can make it, shrinks to the row,
 * and its words fold there, inside a word when one word alone is wider than the row:
 * never wider than the conversation, which would scroll sideways. `wrap-anywhere`,
 * unlike `wrap-break-word`, lets the item's smallest width shrink with it.
 *
 * A dot is between two items of one row, and none is seen where a row begins, the first
 * or a later one. Which item begins a row is the browser's to say, and no style can ask:
 * so every item begins with a dot, and the list begins a dot and its gap, 11 px, left of
 * the conversation's column and cuts off what it shows there. What begins a row begins
 * with its words, at the column's edge. An item that folds is wider than a row, so it
 * begins one: its dot is among those cut off, and a dot that is seen stands beside an
 * item of one row. The cut is at the list's left edge alone: at its three other edges it
 * lies a line's height outside the list, so that a letter's tail under the last row is
 * drawn whole (ADR 0032, revision "an answer's line has no dot where a row begins"). */
function Figures({ figures }: { figures: string[] }) {
  return (
    <ul
      // A list without its marks is no list to Safari's screen reader unless it says so.
      role="list"
      aria-label="What this answer took"
      // The log is a live region, which says what is added to it. This is no news:
      // it is there for whoever looks for it, and isn't read out after every answer.
      aria-live="off"
      // The margin at its left and what it cuts off there are one length, a dot and the
      // gap after it, as both are written below. The cut's other three sides are a line's
      // height outside the list.
      className="-mt-4 -ml-2.75 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground [clip-path:inset(-1rem_-1rem_-1rem_--spacing(2.75))]"
    >
      {figures.map((figure) => (
        <li key={figure} className="flex items-center gap-2 wrap-anywhere">
          <span
            aria-hidden="true"
            // A dot is a ground and nothing else: where a system's colours take the
            // place of the page's, it has the colour of the words by its role
            // (app/globals.css).
            className="size-0.75 shrink-0 rounded-full bg-current forced-colors:bg-foreground"
          />
          {figure}
        </li>
      ))}
    </ul>
  );
}

/** A model's words, as markdown once the renderer is here, and as written when the
 * page's wait for it ran out or it can't be had, or when they can't be drawn. While
 * they arrive, they are drawn at most every `DRAWN_EVERY_MS`, and whole once they are
 * complete (`usePaced`). `passages` are the numbers that are buttons where the words name
 * them (ADR 0064), as markdown alone.
 *
 * Either way they fold inside a word where one alone is wider than its line, as a
 * question's do: the conversation never scrolls sideways. By `wrap-break-word`, and not
 * `wrap-anywhere`, as in the lines under an answer: that one lets the least width of a
 * table's cell shrink to a letter, and a table would fold its words letter by letter
 * where it scrolls sideways by itself. */
function Words({
  text,
  writing,
  passages,
  className,
}: {
  text: string;
  writing: boolean;
  passages?: readonly number[];
  className?: string;
}) {
  const renderer = useRenderer();
  const paced = usePaced(text, writing);
  return renderer?.state === "here" ? (
    <AsWrittenOnError text={paced} writing={writing} className={className}>
      <renderer.Markdown
        text={paced}
        writing={writing}
        passages={passages}
        className={`wrap-break-word ${className ?? ""}`}
      />
    </AsWrittenOnError>
  ) : (
    <AsWritten text={paced} className={className} />
  );
}

/** What drawing a piece of a model's words as markdown came to. */
interface Drawing {
  /** It threw while the words were arriving. */
  failedArriving: boolean;
  /** It threw once they were complete. */
  failedComplete: boolean;
  /** It has just thrown, and isn't noted yet as one of the two. */
  caught: boolean;
}

/** A piece of a model's words drawn as markdown (`children`), or shown as written in
 * its place when drawing it throws: a part of the library that couldn't be fetched, or
 * a mistake of the library or of a plugin on some text a model wrote. Then that piece
 * alone is as written, and the rest of the page goes on (ADR 0016, revision "an answer
 * that can't be drawn is shown as written").
 *
 * While the words arrive, each piece of them is shown as written, and drawing them is
 * not tried again at each piece: a part that couldn't be fetched fails again each
 * time, and React writes each error it catches to the console. Once they are complete
 * it is tried once more, since what threw on half of something may draw whole. Words
 * that never arrive, a stored answer's, are tried once. Nothing else is said of it:
 * React reports the error to the console itself. */
class AsWrittenOnError extends Component<
  { text: string; writing: boolean; className?: string; children: ReactNode },
  Drawing
> {
  override state: Drawing = {
    failedArriving: false,
    failedComplete: false,
    caught: false,
  };

  static getDerivedStateFromError(): Partial<Drawing> {
    return { caught: true };
  }

  // React calls this before every render, the one that follows a caught error too,
  // with the props the error was thrown at: they say whether the words were arriving.
  static getDerivedStateFromProps(
    { writing }: { writing: boolean },
    { caught }: Drawing,
  ): Partial<Drawing> | null {
    if (!caught) {
      return null;
    }
    return writing
      ? { caught: false, failedArriving: true }
      : { caught: false, failedComplete: true };
  }

  override render(): ReactNode {
    const { text, writing, className, children } = this.props;
    const { failedArriving, failedComplete } = this.state;
    return failedComplete || (failedArriving && writing) ? (
      <AsWritten text={text} className={className} />
    ) : (
      children
    );
  }
}

/** A model's words, exactly as they were written. */
function AsWritten({ text, className }: { text: string; className?: string }) {
  return (
    <div className={`wrap-break-word whitespace-pre-wrap ${className ?? ""}`}>
      {text}
    </div>
  );
}

/** What a model thought before it answered: shown while it arrives, folded away once
 * the answer begins, and there to open again. */
function Reasoning({ text, writing }: { text: string; writing: boolean }) {
  return (
    <details
      open={writing}
      className="group rounded-lg border border-border text-sm text-muted-foreground"
    >
      <summary className="cursor-pointer px-3 py-2 font-medium select-none">
        {writing ? "Thinking…" : "Thought before answering"}
      </summary>
      <div className="border-t border-border px-3 py-2">
        <Words
          text={text}
          writing={writing}
          // A heading in a thought is no louder than the thought.
          className="[&_:is(h1,h2,h3,h4,h5,h6)]:mt-3 [&_:is(h1,h2,h3,h4,h5,h6)]:text-sm"
        />
      </div>
    </details>
  );
}

/** Stands in for an answer that hasn't begun: a model may first have to load. And for
 * one whose words wait for the renderer, and for what an answer writes after a call of
 * one of the chat's tools.
 *
 * Given `calling`, it says what a call under way does, in its place
 * (`callUnderWay`): "Searching the web for “velora saddles”…". Else, given `behind`, 1
 * or more, it says how many other answers this one waits behind at its model's gate, in
 * its place (`waitingBehind`). Given `stopping`, it says "Stopping…" instead of either:
 * a Stop that waits for the server to have answered the question's request (`Chat`). One
 * element whose words change: a screen reader is told of each change, which comes when
 * an answer ends, somebody comes or leaves, a tool is called or has run, or Stop is
 * pressed, and never by the clock. A query a model wrote may be long: its words fold
 * inside the line, inside a word where one alone is wider.
 *
 * It pulses while it waits, by its colour and never by its opacity, so that it can be
 * read at every moment of it (`app/globals.css`, ADR 0103), and stands still for whoever
 * asked their system for less motion. */
export function Waiting({
  behind = 0,
  calling = null,
  stopping = false,
}: {
  behind?: number;
  calling?: string | null;
  stopping?: boolean;
}) {
  return (
    <p
      role="status"
      className="animate-waiting text-sm wrap-anywhere text-muted-foreground motion-reduce:animate-none"
    >
      {stopping
        ? "Stopping…"
        : (calling ??
          (behind > 0 ? waitingBehind(behind) : "Waiting for the model…"))}
    </p>
  );
}
