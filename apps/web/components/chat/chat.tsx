"use client";

// First, before the chat library is evaluated.
import "@/lib/chat/validator";

import { useChat } from "@ai-sdk/react";
import {
  startTransition,
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactElement } from "react";
import { flushSync } from "react-dom";

import { Notice, NoticeButton } from "@/components/notice";
import { LimitReached, UsagePassed } from "@/components/usage/limit";
import {
  ApiProblem,
  cancelTurn,
  getConversation,
  showBranch,
} from "@/lib/api/client";
import type { Conversation, Model, ModelTitle, Turn } from "@/lib/api/client";
import {
  blockedBy,
  boxRows,
  brought,
  comingAlong,
  hasDocuments,
  idsOf,
  offAgain,
  offOf,
  useAttached,
} from "@/lib/chat/attached";
import type { Attached, TakenOff } from "@/lib/chat/attached";
import { contextFill } from "@/lib/chat/context";
import {
  documentsOf,
  fromStored,
  hasWords,
  keepUnchanged,
  textOf,
  turnOf,
  versionsOf,
} from "@/lib/chat/messages";
import type { ChatMessage } from "@/lib/chat/messages";
import {
  canRetry,
  explain,
  isSessionEnd,
  keptNothing,
  notReady,
  outcomeOf,
  refusedForNow,
} from "@/lib/chat/outcomes";
import { keepPlace, placeLeft } from "@/lib/chat/places";
import type { Spot } from "@/lib/chat/places";
import { earlierQuestion, placeOf } from "@/lib/chat/sending";
import { turnTransport } from "@/lib/chat/turns";
import type { JoinOptions, TurnOptions } from "@/lib/chat/turns";
import { warmUp } from "@/lib/chat/warm-up";
import type { Documents } from "@/lib/documents";
import { newId } from "@/lib/ids";
import { keyboardLost } from "@/lib/keyboard";
import { useStoredSwitch } from "@/lib/stored-switch";
import type { UsageLimits } from "@/lib/usage";

import { Composer } from "./composer";
import { ContextMeter } from "./context-meter";
import { Edits } from "./edit";
import type { Editing } from "./edit";
import { useFollow } from "./follow";
import {
  fetchRenderer,
  Message,
  ModelsOnOffer,
  useAnswersWaitForRenderer,
  Waiting,
} from "./message";
import { RefusedForNow } from "./refused-for-now";
import { useSettled } from "./settled";
import { ToolsSwitch } from "./tools-switch";
import { TryAgain } from "./try-again";
import { buttonAfter, ShowsVersion, versionsUnder } from "./versions";
import type { ShowVersion } from "./versions";

const SETUP_GUIDE = "https://fatihrime.github.io/actio/getting-started/#models";
const THINKING_KEY = "actio.thinking";
const TOOLS_KEY = "actio.tools";

/** How often to look whether an answer that is being written, and that this page
 * couldn't read along with, is done. */
const ELSEWHERE_MS = 1500;

// A stored conversation is drawn newest first: this many of its newest messages at
// once, and then its older ones out of sight, this many at a step, the newest of them
// first, to be shown a step at a time while the reader is still (ADR 0015, revision
// "a long conversation opens newest first"). Measured on 2026-11-21 in Chromium,
// Firefox and WebKit, with conversations of 100 and 300 exchanges: steps of 10, each a
// transition, made no frame shorter than steps of 20 and took as long in all. Plain
// steps, in Chromium at a quarter of the CPU's speed and 300 exchanges, left frames
// over 50 ms where transitions left none: 4 for steps of 10, 24 for steps of 20, and
// 15 over 100 ms for steps of 40.
//
// Fewer at once is sooner. Coming back to a place in a conversation of 100 exchanges,
// from the press to the first frame: 59 ms with 8 drawn at once, 82 with 20, in WebKit;
// the longest frame after it at a quarter of the CPU's speed in Chromium, 34 ms with 8
// and 117 with 20. Ten messages of one line may not fill the window: then more are
// drawn at once before the first paint, until they do (`useFollow`'s `showAbove` and
// `showBelow`).
const DRAWN_FIRST = 10;
const DRAWN_EACH_STEP = 20;
// A conversation that opens where its reader left it draws the messages around that
// place at once: this many before the place's message, and the rest of `DRAWN_FIRST`
// from it on, below it.
const DRAWN_BEFORE_PLACE = 2;

/** The messages of a stored conversation of `count` that are drawn at once, from
 * `first` up to `last`: its newest `DRAWN_FIRST`, or, when it opens at the place of its
 * message `at`, `DRAWN_FIRST` around that message, `DRAWN_BEFORE_PLACE` of them before
 * it, held to the conversation's two ends. */
function drawnFirst(
  count: number,
  at: number | null,
): { first: number; last: number } {
  const first = Math.max(
    0,
    Math.min(
      at === null ? count : at - DRAWN_BEFORE_PLACE,
      count - DRAWN_FIRST,
    ),
  );
  return { first, last: Math.min(count, first + DRAWN_FIRST) };
}

/** Where each step of a stored conversation of `count` messages begins, oldest first:
 * those drawn at once, from `first` up to `last`, then each `DRAWN_EACH_STEP` before
 * them, and each `DRAWN_EACH_STEP` after them. */
function stepsOf(count: number, first: number, last: number): number[] {
  const starts = [first];
  for (let start = first; start > 0;) {
    start = Math.max(0, start - DRAWN_EACH_STEP);
    starts.unshift(start);
  }
  for (let start = last; start < count; start += DRAWN_EACH_STEP) {
    starts.push(start);
  }
  return starts;
}

/** `drawn`, with step `step` drawn too: the same list when it was. */
function withStep(drawn: readonly boolean[], step: number): readonly boolean[] {
  return drawn[step] === true
    ? drawn
    : drawn.map((already, each) => already || each === step);
}

/** `drawn`, with step `step` and every step after it drawn too: the same list when they
 * were. */
function withStepsFrom(
  drawn: readonly boolean[],
  step: number,
): readonly boolean[] {
  return drawn.slice(step).every(Boolean)
    ? drawn
    : drawn.map((already, each) => already || each >= step);
}

/** A turn that is being written, and that this page isn't reading: it tries once to
 * read along with it. */
interface Join {
  /** The turn's id. */
  turn: string;
  /** Whether the try is over. However it went, that turn isn't tried again while the
   * conversation is on the page: a stream that is gone stays gone (ADR 0022). */
  over: boolean;
}

/** The try at reading along that what the server calls unanswered asks for, after
 * `tried`: a new one for a turn that is being written and wasn't tried yet, and
 * `tried` otherwise. */
function joinFor(unanswered: Turn | null, tried: Join | null): Join | null {
  return unanswered?.status === "running" && unanswered.id !== tried?.turn
    ? { turn: unanswered.id, over: false }
    : tried;
}

/** What the server last said of the question that the conversation ends with. */
interface Open {
  /** The last turn that tried to answer it. */
  turn: Turn;
  /** The answers it has already, by their ids, oldest first. The conversation ends at the
   * question, so none of them is on the page (ADR 0092). */
  earlier: readonly string[];
}

/** What `conversation`, as the server answered it, says of the question it ends with:
 * nothing where it ends with an answer. */
function openIn(conversation: Conversation | null): Open | null {
  const turn = conversation?.unanswered ?? null;
  return conversation === null || turn === null
    ? null
    : { turn, earlier: conversation.earlier_answers };
}

/** The edit of a question on the page, in the box. */
interface Edit {
  /** The question that is being edited, by its id. */
  question: string;
  /** What "Cancel" puts back into the box: what it held when the edit began, its words
   * alone. Or, where that was nothing, the words of a question that didn't arrive while
   * the edit held the box (`resync`). */
  held: string;
}

/** The conversation as the server has it, or nothing when it has none: its first
 * question never arrived. */
async function readConversation(id: string): Promise<Conversation | null> {
  try {
    return await getConversation(id);
  } catch (error) {
    if (error instanceof ApiProblem && error.status === 404) {
      return null;
    }
    throw error;
  }
}

/** One conversation: its messages, and the box to continue it.
 *
 * The messages on the page are the chat library's (`useChat`): it streams an answer
 * into them as it arrives. The server keeps the conversation itself, so when a turn
 * ends in any way but well (stopped, failed, refused, connection lost), the page asks
 * the server what it has and shows that, instead of guessing.
 *
 * An answer is written at the server whether or not this page reads it (ADR 0022).
 * Leaving the conversation ends the reading, and nothing else. Only Stop ends the
 * answer: the page then tells the server to stop the turn.
 *
 * So the server may say that an answer is being written which this page isn't reading:
 * another window asked for it, or this page did and was then reloaded, showed another
 * conversation, or lost its connection. The page reads along with it, from its first
 * event, as with an answer it asked for itself. It tries that once for each turn. When
 * the try fails, the page looks every so often until the answer is done.
 *
 * What answers cost is the server's to count too. A question refused at a usage limit
 * is handed to `usage`, which holds the limit until it starts over: nothing is sent
 * meanwhile, unless the model that answers is one of those the refusal named that cost
 * nothing, chosen to carry on with there or in the picker. And so is how much of the
 * model's window the conversation takes, which the line under the box says of the
 * model that answers, or of one that stands in for it (`ContextMeter`).
 *
 * A question refused for now, when no model that could answer it has budget left for
 * it, is that question's own problem: the page counts its wait down above the box
 * (`RefusedForNow`), and neither keeps a question from being sent meanwhile nor sends
 * one by itself when the wait is over.
 *
 * Files are attached to the question in the box (`useAttached`): each is uploaded when
 * it is chosen, and the question waits until every one is ready, and names them. They
 * go with the question, as its words do, and come back with them where the server
 * hasn't got it (ADR 0061). Before them in the box's list stand the files of the question
 * whose place this one would take, the one that is being edited or one at the end that got
 * no answer: they come along unless they are taken off (`earlierQuestion`, ADR 0094).
 *
 * A question asks for the chat's tools where the switch in the line under the box says
 * so (`ToolsSwitch`, ADR 0072): there while the model that answers can be asked for
 * them, and off, saying why, while the conversation has documents, whose answers the
 * API writes without tools.
 *
 * A message that has versions, the messages that follow the same one, says under it which
 * one is shown, with a way to the one before and the one after (`Versions`, ADR 0091). A
 * press asks the server to show that version's branch, and the page shows what the server
 * then says of the conversation, as after any read of it. Never while an answer is being
 * written: once stored, it shows its own branch again.
 *
 * Another answer to the conversation's last question is asked for by "Try again", however
 * the one before it ended (ADR 0092): in the notice of how its turn ended, where the page
 * says that, and otherwise in a quiet button under the answer (`TryAgain`). The question
 * is then the conversation's end until the new answer is stored, and stays so where none
 * comes. The server says which answers the question has already, and the notice leads back
 * to the newest of them, by the way a version is shown. A question sent there follows that
 * answer, which the server is asked to show first (`sendAfter`, ADR 0093).
 *
 * A question on the page is edited in the box: "Edit" under it (`EditQuestion`) puts its
 * words there, and the box says so until the edit is sent or cancelled (ADR 0093). Sent,
 * the new question takes the edited one's place: it follows what that one followed, what
 * came after that one leaves the page with it, and the control under the new one leads
 * back.
 */
export function Chat({
  id,
  stored,
  holder,
  model,
  named,
  picker,
  models,
  readModels,
  offers,
  usage,
  documents,
  onExists,
  onActivity,
  onStartOver,
}: {
  /** The conversation's id. For a new one the page chose it, and the first question
   * creates the conversation under it. */
  id: string;
  /** What the server has of it, or nothing for a new one. Read once. */
  stored: Conversation | null;
  /** What the session's data is held under (`Session.holder`). */
  holder: string | null;
  /** The model that answers, once known: the one chosen to carry on with at a usage
   * limit, the reader's choice, or the installation's default one (`answering` in
   * `lib/chat/chosen.ts`). */
  model: Model | null;
  /** The model a question names, by its id, or nothing: then the default answers. */
  named: string | null;
  /** The picker of the model that answers, when there is a choice, made whole by
   * whoever holds the choice: this places it in the box's row, and its own state never
   * draws this conversation again (`ModelPicker`). */
  picker: ReactElement | null;
  /** The models on offer, once read: which say the title of the model that wrote an
   * answer, and of the one asked when another wrote it, and the window of one that
   * stands in for `model`. Until they are read, a stored conversation's own read says
   * the titles (`stored.models`), and nothing else. */
  models: readonly Model[] | null;
  /** Read the models again, at once, waiting for nothing: one function for as long as
   * whoever holds them is on the page. */
  readModels: () => void;
  /** The models that cost nothing, to offer when a usage limit is reached. */
  offers: Model[];
  /** The usage limits of whoever has the session. */
  usage: UsageLimits;
  /** The documents of whoever has the session: how many their plan lets them keep, the
   * largest file taken, and a way to look at them again (`useDocuments`). */
  documents: Documents;
  /** Called once the server has the conversation, so it has an address. */
  onExists: () => void;
  /** Called when the server has taken a question, and when its turn has ended: the
   * moments at which the conversation's place in the list changes. */
  onActivity: () => void;
  /** Called when the session turned out to be gone, and the person wants a new one. */
  onStartOver: () => void;
}) {
  const [initial] = useState(() =>
    stored === null ? [] : fromStored(stored.messages),
  );
  // The models on offer as the conversation's own read named them, by their ids and
  // titles: what names the model that wrote each answer until the list of models is
  // read, so that an answer's line has its name from the first draw, whatever the list
  // takes. One object for as long as the conversation is on the page.
  const [storedTitles] = useState(() => stored?.models ?? null);
  // Where the reader left this conversation, if they left it away from its end in this
  // session, and its message is among those it came with: it opens there, and the
  // messages around that place are the ones drawn at once. Otherwise it opens at its
  // end, with its newest.
  const [opening] = useState(() => {
    const left = stored === null ? null : placeLeft(holder, id);
    const at =
      left === null
        ? -1
        : initial.findIndex((message) => message.id === left.message);
    return at === -1
      ? { place: null, ...drawnFirst(initial.length, null) }
      : { place: left, ...drawnFirst(initial.length, at) };
  });
  // A long conversation comes onto the page in steps (`steps`), whose boundaries are
  // made once, when it comes: those drawn at once, its older messages behind them
  // (above), and, when it opens at a place, its newer ones too (below). Only what it
  // had when it came is held back. Whatever comes after, a question, an answer, what
  // the server has beyond that when the conversation is read again, is drawn after the
  // last of those, once the steps shown reach it. Only the drawing and the showing
  // start later: everything else reads all the messages.
  const steps = useMemo(
    () => stepsOf(initial.length, opening.first, opening.last),
    [initial, opening],
  );
  // The step drawn at once.
  const opened = steps.indexOf(opening.first);
  // Which steps are drawn. A step drawn has an element of its own for good, shown or
  // not: so asking for the conversation's end can leave a drawn step out of sight
  // again, and steps not drawn between it and the end.
  const [drawn, setDrawn] = useState<readonly boolean[]>(() =>
    steps.map((_, step) => step === opened),
  );
  // The steps that are shown: from `from` up to `to`, always one run of the
  // conversation with nothing missing inside it. The steps above are drawn out of
  // sight first, and shown while the reader is still; those below are shown as soon as
  // they are drawn.
  //
  // So that no update of these undoes a later decision, in whatever order React applies
  // them, each is worked out from the state it is applied to: a step is only ever added
  // to `drawn`, `to` only ever goes down the conversation (`Math.max`), and `from` only
  // up it (`Math.min`), but in one place, `toTheEnd`, the reader's own decision. A value
  // from the render an update was decided in isn't enough: a step drawn in a transition
  // decides the next one in an effect that may run only once the reader has pressed
  // "Go to the newest message", and its update then comes after the button's. Applied
  // as it was, it put `to` back below `from`, and nothing at all was shown for 676 ms,
  // in Firefox.
  const [from, setFrom] = useState(opened);
  const [to, setTo] = useState(opened + 1);
  // Whether the conversation's last messages are shown: what is said of the last one
  // is said under it, and what came after them is drawn after them, only then.
  const endShown = to === steps.length;
  // When the conversation ends with a question: the last turn that tried to answer
  // it, as the server reports it, and the answers the question has already. Nothing once
  // the library has read an answer: what it read says how its turn stands, until the
  // server is asked again.
  const [open, setOpen] = useState<Open | null>(() => openIn(stored));
  // The last turn this page tried to read along with, or is trying to.
  const [join, setJoin] = useState(() =>
    joinFor(stored?.unanswered ?? null, null),
  );
  const [exists, setExists] = useState(stored !== null);
  // Whether the box holds anything but blank space, as far as the page has heard: what
  // it holds is the browser's own, and read from the box when a question is sent
  // (`writeBox`).
  const [written, setWritten] = useState(false);
  // The question that is being edited in the box, if one is: what the box holds takes its
  // place when it is sent. Set with what the page writes into the box, let go at "Cancel",
  // and over once the question is no longer among the page's messages, as it is from the
  // draw in which its edit is sent (below).
  const [edit, setEdit] = useState<Edit | null>(null);
  // What was taken off the documents that the box's question would name again, those of the
  // question whose place it would take, by that one's id (`offOf`). The one thing the page
  // keeps of them: which question that is, and so which rows are shown, is worked out as
  // the page is drawn (below). Let go when an edit begins or ends, and when a question is
  // sent, with which it is kept (`sent`).
  const [off, setOff] = useState<TakenOff | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  // A refusal for now, the model it refused, by its id, and when the wait it asks for is
  // over, by this browser's clock. It is said for as long as that refusal is the
  // `problem`: whatever takes the problem's place, or clears it, takes the wait's too.
  const [wait, setWait] = useState<{
    of: unknown;
    model: string;
    until: number;
  } | null>(null);
  // The error that broke off a reading after it had begun. The server had the turn
  // by then, and the page reads along with it again (`resync`): once it does, the
  // notice of the break is no longer true.
  const [brokeOff, setBrokeOff] = useState<unknown>(null);
  const [thinking, setThinking] = useStoredSwitch(THINKING_KEY);
  // Whether a question asks for the chat's tools: this browser's, as the switch for
  // reasoning is, one for every conversation (ADR 0072).
  const [tools, setTools] = useStoredSwitch(TOOLS_KEY);

  // The question last sent, until the server is known to have it, by a read of the
  // conversation or by an answer read to its end: a refused question's words go back into
  // the box, and its files with them, as the edit of a question where they were one
  // (`edited`, that question's id). Of the files, the one the refusal said the server no
  // longer has, by its document's id (`gone`). From the send on, the files are the
  // server's: the page deletes none of them, unless they come back, and then only where
  // the server was heard to refuse the question (`refused`): one whose request got no
  // answer, none at all, a 500, a proxy's 502, or none within `GIVEN_UP_AFTER_MS` of a
  // Stop (`lib/chat/turns.ts`), the server may store after the page read that it hadn't.
  // They are the box's own files alone: of those of the question whose place it took, what
  // had been taken off is kept (`off`, `null` where it took none's), and taken off again.
  const sent = useRef<{
    id: string;
    text: string;
    edited: string | null;
    files: readonly Attached[];
    off: TakenOff | null;
    gone: string | null;
    refused: boolean;
  } | null>(null);
  // The files attached to the question in the box. An upload refused because the
  // session has ended is said as any other request's refusal for that is.
  const attaching = useAttached({
    read: documents.read,
    look: documents.look,
    onSessionEnd: setProblem,
  });
  const { giveBack, remove } = attaching;
  // Counts what the person did. Something the server said about an earlier state is
  // dropped when it arrives after the next action.
  const actions = useRef(0);
  // Whether the person pressed Stop, and the turn is still to be stopped for it. The
  // library reports the same end of reading when this conversation leaves the page,
  // and then the answer is to go on.
  const stopping = useRef(false);
  // Whether a Stop waits for the library to have given the question's request up: that
  // is once the server has answered it, or `GIVEN_UP_AFTER_MS` after the press
  // (`turnTransport`). The line that waits for the model says so meanwhile.
  const [halting, setHalting] = useState(false);
  // The try at reading along that the library is making, and whether it got to read
  // the turn's stream: then the library says how that ended, as for any answer.
  const trying = useRef<{ read: boolean } | null>(null);
  // What the library's last error put on the page, until the reading it ended is
  // over (`onFinish`).
  const reported = useRef<unknown>(null);
  // How many reads are under way that ask the server how a turn stands whose reading ended
  // in any way but well (`onFinish`). Until they are over the page doesn't know whether
  // its answer is still being written, as it is right after a Stop.
  const [unsure, setUnsure] = useState(0);
  // Whether the page is still to hear from the server how the conversation stands, since
  // a turn's reading ended in any way but well: from that end until a read of the
  // conversation is shown (`resync`). Where that read couldn't be made it stays so, and a
  // press that shows another version asks first (`showVersion`).
  const unsettled = useRef(false);
  // What the server is being asked to show another branch for, while it hasn't answered: a
  // press that shows another version of a message, or a question that follows an answer
  // which isn't on the page (`sendAfter`). A press asks nothing while either waits. A
  // question takes the wait over from a press, whose late answer then changes nothing.
  // Each wait is an object of its own, and is let go by whoever began it, and only while it
  // is still the one that waits: a press that was taken over lets go of nothing later.
  const asking = useRef<{ for: "version" | "question" } | null>(null);
  // Whether a question waits to be sent after an answer that the server is asked to show
  // (`sendAfter`): from before it is asked until the question is sent, or isn't after all,
  // or until another question is sent meanwhile (`send`).
  // It takes no question's place, though the branch that is shown for it may go on from that
  // answer, and end with a question that got none.
  const [following, setFollowing] = useState(false);
  // What the newest render does, for what an older one began: the rest of a question that
  // waited for the server to show the answer it follows (`sendAfter`), and a press on
  // "Edit", whose buttons are given one function for as long as the conversation is on the
  // page. And what is taken off by then (`off`), for a read that says that a question didn't
  // arrive (`resync`). Filled as each render is put on the page (below).
  const latest = useRef<{
    sendOn: (after: string) => void;
    pressEdit: (question: ChatMessage) => void;
    off: TakenOff | null;
  } | null>(null);
  // Where the reader is in this conversation, as the page last read it, is noted for
  // whoever has the session: it opens there when they come back to it.
  const remember = useCallback(
    (spot: Spot | null) => {
      keepPlace(holder, id, spot);
    },
    [holder, id],
  );
  const {
    scroller,
    content,
    away,
    follow,
    untilStill,
    standing,
    addedAbove,
    holding,
    changedAround,
  } = useFollow({
    at: opening.place,
    heldBelow: !endShown,
    heldAbove: from > 0,
    remember,
    // What is drawn at once may be less than the window is high, and the reader then
    // isn't at their place, or the window isn't filled: the next step, at once, not
    // as a transition. The hook asks again until it is enough, or nothing is left.
    showBelow: () => {
      setDrawn((now) => withStep(now, to));
      setTo((now) => Math.max(now, to + 1));
    },
    showAbove: () => {
      setDrawn((now) => withStep(now, from - 1));
      setFrom((now) => Math.min(now, from - 1));
    },
  });
  const box = useRef<HTMLTextAreaElement>(null);
  // The box's text is the browser's own, and no draw writes it (`Composer`). The page
  // writes it here, by hand, and nowhere else, in four places: emptied when a question is
  // sent, a question that didn't arrive put back, the words of a question that is to be
  // edited put in, and what the box held before that put back when the edit is cancelled.
  // Through the element's own `value`, by which React notes what the box holds: written
  // past that note, the same words put into the box again in one go, as a paste puts
  // them, would be no change for React to report, and Send would stay disabled. Whether
  // the box holds words is set with it. A box that is gone, with its conversation, is
  // left be.
  const writeBox = useCallback((text: string) => {
    const element = box.current;
    if (element === null) {
      return;
    }
    element.value = text;
    setWritten(text.trim() !== "");
  }, []);

  // The steps held back are drawn one at a time, each once the one before it is on the
  // page: the nearest first, below and above in turn, below first. A step is a
  // transition: React draws it in slices, between which the page takes the reader's
  // input and draws its frames. A step above is drawn out of sight, and one below the
  // reader is shown with it: neither changes what the reader sees or scrolls, so
  // drawing doesn't wait for them. A step that is drawn already, left out of sight when
  // the reader asked for the end, isn't drawn again. The next step is worked out from
  // those on the page, so that React running this twice on purpose (StrictMode) takes
  // one step, not two.
  useEffect(() => {
    const below = to < steps.length ? to : null;
    // The nearest step above what is shown that isn't drawn.
    const above = from > 0 ? drawn.lastIndexOf(false, from - 1) : -1;
    if (below === null && above === -1) {
      return;
    }
    // How many steps were taken each way from the one drawn at once.
    const on = drawn.filter((done, step) => done && step > opened).length;
    const back = drawn.filter((done, step) => done && step < opened).length;
    startTransition(() => {
      if (below !== null && (above === -1 || on <= back)) {
        setDrawn((now) => withStep(now, below));
        setTo((now) => Math.max(now, below + 1));
      } else {
        setDrawn((now) => withStep(now, above));
      }
    });
  }, [drawn, from, to, steps.length, opened]);

  // What is drawn above what is shown is shown a step at a time, the nearest first,
  // each in a task of its own, and only while the reader is still. A browser scrolls
  // on a thread of its own, and in Firefox and WebKit a change above the reader
  // overrides a scroll that is under way. Waiting, then asking where the reader stands,
  // showing the step and putting them back where they were are one task, so that
  // nothing of the reader's comes in between.
  const nextAboveDrawn = from > 0 && drawn[from - 1] === true;
  useEffect(() => {
    if (!nextAboveDrawn) {
      return;
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    const show = () => {
      const wait = untilStill();
      if (wait > 0) {
        timer = setTimeout(show, wait);
        return;
      }
      const before = standing();
      flushSync(() => {
        setFrom((now) => Math.min(now, from - 1));
      });
      if (before !== null) {
        addedAbove(before);
      }
    };
    timer = setTimeout(show, 0);
    return () => {
      clearTimeout(timer);
    };
  }, [nextAboveDrawn, from, untilStill, standing, addedAbove]);

  // What went wrong with this page's request for an answer. It comes by two ways: what
  // the library reports (`onError`), and a refusal that came once the request had been
  // asked to be given up, which the library reports to nobody (`turnTransport`, and
  // `onFinish` below). One function for both.
  function wentWrong(error: unknown): void {
    // Reading along says nothing of what went wrong with it. The conversation, read
    // next, says what is wrong if anything is.
    if (trying.current !== null) {
      return;
    }
    // The server refused the question, and kept nothing of it: its files are the
    // page's again when they come back (`resync`). A usage limit's refusal too.
    if (keptNothing(error) && sent.current !== null) {
      sent.current = { ...sent.current, refused: true };
    }
    // A refusal, or no connection. What a model's own failure was is part of the
    // turn, and shown with it. A refusal at a usage limit is not this question's
    // problem alone: it holds for every question until the limit starts over.
    if (
      (error instanceof ApiProblem || error instanceof TypeError) &&
      !usage.refused(error)
    ) {
      setProblem(error);
      reported.current = error;
      // A question that brought a document the server no longer has: that file is
      // said to be gone when the files come back (`resync`).
      if (
        error instanceof ApiProblem &&
        error.status === 404 &&
        typeof error.problem.document_id === "string" &&
        sent.current !== null
      ) {
        sent.current = { ...sent.current, gone: error.problem.document_id };
      }
      // A refusal for now names the model it refused, and says how long to wait,
      // counted from now, the moment it arrived. The newer wait takes the place of an
      // older one.
      const refused = refusedForNow(error, Date.now());
      if (refused !== null) {
        setWait({ of: error, ...refused });
      }
      // A question refused because its model can't answer: the models as the page
      // last read them may say otherwise, and they are read again at once, so that
      // the notice of a model that isn't ready, and the reads that look until it is,
      // follow the API's word. It is the 503 that names the model's status; no other
      // does.
      if (
        error instanceof ApiProblem &&
        error.status === 503 &&
        typeof error.problem.model_status === "string"
      ) {
        readModels();
      }
    }
  }
  // The library's connection to this conversation's turns, made once for it. A refusal
  // that the library reports to nobody is kept with it (`unheard`), and asked for when
  // the library says that the reading ended (`onFinish`), which it does right after,
  // with this component's newest closures, also once the conversation has left the
  // page: so the refusal is said with the newest usage and state.
  const { transport, unheard } = useMemo(() => turnTransport(id), [id]);
  const {
    messages,
    setMessages,
    sendMessage,
    regenerate,
    resumeStream,
    stop,
    status,
  } = useChat<ChatMessage>({
    id,
    messages: initial,
    generateId: newId,
    transport,
    onError: wentWrong,
    onData: (part) => {
      if (part.type === "data-usage-warning") {
        usage.pass(part.data);
      }
    },
    onFinish: ({ message, isAbort, isError }) => {
      // A refusal that came once the request had been asked to be given up: said as
      // one the library reports is, before the conversation is read.
      const refusal = unheard();
      if (refusal !== null) {
        wentWrong(refusal);
      }
      if (trying.current !== null) {
        trying.current.read = true;
        // A join that got to read: the notice of the break goes (`brokeOff`).
        setProblem((current: unknown) =>
          current === brokeOff ? null : current,
        );
      }
      // A reading broke off after it had begun when the answer it built carries its
      // turn: the server had the question. One that never got that far, such as a
      // question that didn't reach the server, keeps its notice.
      const broke =
        isError && turnOf(message) !== null ? reported.current : null;
      reported.current = null;
      setBrokeOff(broke);
      // What was read says how the turn stands now, until the server is asked
      // again: an answer that was read along with too, which the server had said
      // was being written.
      setOpen(null);
      onActivity();
      // However the turn ended, what it cost is the server's to say. So is what is
      // left after a question that was refused.
      usage.refresh();
      if (isAbort) {
        // The reading ended here. The answer ends only if the person stopped it:
        // when the conversation left the page instead, it is written on.
        if (stopping.current) {
          stopping.current = false;
          findOut({ stop: true });
        }
      } else if (isError) {
        findOut({ stop: false });
      } else {
        // Its answer was read to its end: the server has the question. Kept any longer, a
        // read of a branch the question isn't on would have it back in the box.
        sent.current = null;
      }
    },
  });
  const answering = status === "submitted" || status === "streaming";

  // Reading along again shows that the server is there, and has the turn: the
  // notice of the reading that broke off is no longer true. Any other notice stays.
  // It goes once the library reads the join's stream; at the latest when that
  // reading ends, for a stream read whole before the page is drawn again.
  if (answering && join !== null && !join.over && brokeOff !== null) {
    if (problem === brokeOff) {
      setProblem(null);
    }
    setBrokeOff(null);
  }

  // The question that was being edited is no longer among the page's messages: another
  // version was shown, of it or of a message before it, or a read of the conversation no
  // longer has it. There is no place of its to take, so the edit is over. The box keeps its
  // words, which are a new question's from now on, and what it held before is let go. So is
  // what was taken off that question's files.
  if (
    edit !== null &&
    !messages.some((message) => message.id === edit.question)
  ) {
    setEdit(null);
    setOff(null);
  }

  // The first piece of an answer says that the server has the question, and with a
  // first question the conversation.
  const arriving = status === "streaming";
  useEffect(() => {
    if (arriving) {
      onActivity();
    }
  }, [arriving, onActivity]);

  /** Show the conversation as the server says it: its messages, the turn that left its last
   * question open with the answers that question has, and the join of an answer that is
   * being written there. What a read of the conversation answered, and what the server
   * answered a press that shows another version, come onto the page here alone. A message
   * the page has already as the server says it isn't drawn again (`keepUnchanged`). */
  const showStored = useCallback(
    (conversation: Conversation) => {
      const left = openIn(conversation);
      setMessages((shown) =>
        keepUnchanged(shown, fromStored(conversation.messages)),
      );
      setOpen(left);
      setJoin((tried) => joinFor(left?.turn ?? null, tried));
      setExists(true);
    },
    [setMessages],
  );

  const refreshUsage = usage.refresh;
  /** Ask the server what it has of this conversation, and show that. With `stop`, an
   * answer that is still being written is stopped first: the person asked for it.
   * An answer that is being written after all that is read along with, unless that
   * was tried already. Says whether one is being written, or nothing when the server
   * couldn't be asked, or its answer came too late to matter.
   *
   * With `around`, what the reader pressed to have this asked (`showVersion`), what is
   * read is drawn at once and that element stays where it was in the window, as it does
   * when the version it leads to is shown: an answer the server wrote to its end
   * meanwhile would otherwise take a reader who was at the end along to its own.
   *
   * `heard` is called where what is read is shown, for what is to change in that very
   * draw (`findOut`). */
  const resync = useCallback(
    async ({
      stop,
      around,
      heard,
    }: {
      stop: boolean;
      around?: Element;
      heard?: () => void;
    }): Promise<boolean | undefined> => {
      const action = actions.current;
      let conversation: Conversation | null;
      try {
        conversation = await readConversation(id);
      } catch (error) {
        setProblem(error);
        return undefined;
      }
      const writing = conversation?.unanswered;
      if (stop && writing?.status === "running") {
        try {
          // The API answers once the stop is recorded: what the conversation says
          // after that is how the answer ended, and what was kept of it.
          await cancelTurn(id, writing.id);
          conversation = await readConversation(id);
          // A stopped answer is counted for what its model read and wrote, and is the
          // conversation's newest message now.
          refreshUsage();
          onActivity();
        } catch (error) {
          // It couldn't be stopped, so it is written on. The page says both: what
          // went wrong, and below, that an answer is still on its way.
          setProblem(error);
        }
      }
      if (action !== actions.current) {
        return undefined;
      }
      const last = sent.current;
      sent.current = null;
      // The server has said how the conversation stands.
      unsettled.current = false;
      heard?.();
      const arrived =
        last === null ||
        (conversation?.messages.some((message) => message.id === last.id) ??
          false);
      // What was taken off this very question's documents since it was sent, by their ids:
      // in an edit of it, or as the last question, which got no answer. Its own files are
      // among them.
      const off = latest.current?.off ?? null;
      const without =
        off !== null && off.question === last?.id ? off.documents : [];
      // The words of a question that didn't arrive go back into the box, and only into one
      // that holds nothing, as the box itself says: what was written since, the page may
      // not have heard of yet. As what they were: an edit's words as the edit of its
      // question again, with nothing that the box held before, and any other question's
      // as its own. An edit of a question that the conversation no longer has is over as
      // soon as that is drawn (above).
      const back = () => {
        if (last === null || arrived) {
          return;
        }
        // And what had been taken off the files of the question whose place it took is off
        // again, unless something was taken off since.
        setOff((now) => offAgain(now, last));
        const again: Edit | null =
          last.edited === null ? null : { question: last.edited, held: "" };
        if (box.current?.value === "") {
          writeBox(last.text);
          setEdit(again);
        } else {
          // The box holds other words. Where they are an edit begun since, which kept
          // nothing, these are what "Cancel" puts back: before there was an edit, only
          // what the reader wrote could stand in their way. And where they are the edit of
          // this very question, which the server doesn't have, they go on as what this
          // question was: the edit of the one whose place it took, or a question of their
          // own.
          setEdit((now) =>
            now === null
              ? null
              : now.question === last.id
                ? again === null
                  ? null
                  : { ...again, held: now.held }
                : now.held === ""
                  ? { ...now, held: last.text }
                  : now,
          );
        }
      };
      const read = conversation;
      // The conversation as read, and what the box holds for it, in one draw: a draw of the
      // messages alone, as where what was pressed is held in its place (below), would end
      // the edit of a question that didn't arrive before it is said what that edit goes on
      // as.
      const show = () => {
        back();
        if (read === null) {
          // The conversation is gone, and with it whatever of it was still to be drawn
          // or shown. A question asked now is the first message of a new one, at the
          // place in the list where a step was held back: it must be shown as it comes.
          // The run's two ends as far as they go, which no update after this moves on.
          setMessages([]);
          setOpen(null);
          setDrawn((now) => now.map(() => true));
          setFrom(0);
          setTo(steps.length);
        } else {
          showStored(read);
        }
      };
      if (around === undefined) {
        show();
      } else {
        // One task, before the browser paints, as when a version is shown.
        const before = holding(around);
        flushSync(show);
        if (before !== null) {
          changedAround(before, around.isConnected ? around : null);
        }
      }
      // Its files come back whatever the box holds, before any attached since: left
      // out, each would hold a place of the plan's number for an hour. Where the server
      // wasn't heard to refuse the question, it may store it yet, after this read: the
      // files are shown all the same, and the page deletes none of them from then on.
      if (!arrived) {
        giveBack(last.files, last.gone, last.refused);
        // But for one that was taken off that very question: it is taken off the box as
        // "Remove" does it, in the draw in which the others are back, and so it is no row,
        // and is deleted where it is the page's to delete.
        for (const file of last.files) {
          if (idsOf([file]).some((its) => without.includes(its))) {
            remove(file.key);
          }
        }
      }
      return conversation?.unanswered?.status === "running";
    },
    [
      id,
      steps.length,
      setMessages,
      showStored,
      refreshUsage,
      onActivity,
      writeBox,
      giveBack,
      remove,
      holding,
      changedAround,
    ],
  );

  /** Ask the server how the turn stands whose reading ended in any way but well, and show
   * that (`resync`), and keep the page unsure of it until then: until the draw that shows
   * what was read, in which what waits for the server's word is there too, as the files of
   * a question that got no answer are in the box (below); or until the read is over, where
   * nothing of it is shown. */
  function findOut(how: { stop: boolean }): void {
    unsettled.current = true;
    setUnsure((reads) => reads + 1);
    let waits = true;
    const heard = () => {
      if (waits) {
        waits = false;
        setUnsure((reads) => reads - 1);
      }
    };
    void resync({ ...how, heard }).finally(heard);
  }

  /** Ask the server to show the branch of `version`, a message by its id, and hand back the
   * conversation as it says it then, for the page to show. Where it can't, the page says
   * why, with what there is of the conversation where that message, or all of it, is gone,
   * and `null` is handed back once that is drawn. Nothing where there is nothing to do with
   * its answer, a refusal too: what the reader did since, a question sent or another try,
   * comes first, or the conversation couldn't be read either, which `resync` says. */
  const branchOf = useCallback(
    async (version: string): Promise<Conversation | null | undefined> => {
      const action = actions.current;
      let conversation: Conversation;
      try {
        conversation = await showBranch(id, version);
      } catch (error) {
        if (action !== actions.current) {
          return undefined;
        }
        // The conversation is gone, or the message is: what there is, is read, and said
        // with the problem. What keeps it from being read is said by `resync`.
        if (
          error instanceof ApiProblem &&
          error.status === 404 &&
          (await resync({ stop: false })) === undefined
        ) {
          return undefined;
        }
        // Drawn at once, with what was read, so that a button that was pressed is asked for
        // as it is now.
        flushSync(() => {
          setProblem(error);
        });
        return null;
      }
      // What the reader did since comes first: a question sent, or another try.
      return action === actions.current ? conversation : undefined;
    },
    [id, resync],
  );

  // A press on the control under a message that has versions (`Versions`), or on the way
  // back to a question's earlier answers (below): the server is asked to show the branch of
  // the version before or after, or of that answer, and the page shows what it answers,
  // nothing before that but what a read made first says (below). One request at a time: a
  // press meanwhile asks nothing.
  const showVersion = useCallback<ShowVersion>(
    (version, pressed) => {
      if (asking.current !== null) {
        return;
      }
      const wait = { for: "version" as const };
      asking.current = wait;
      const action = actions.current;
      // Whether the keyboard is still where the press left it, on the button, or on
      // nothing, as Safari leaves it at a click, and as the button's going does: somewhere
      // else, the reader put it there meanwhile, and it stays.
      const keyboardIsOurs = () =>
        keyboardLost() || document.activeElement === pressed;
      const show = async () => {
        // The page is still to hear how the conversation stands: the read that asks, after
        // a turn whose reading ended in any way but well, couldn't be made, or was dropped
        // for what the reader did meanwhile. It is made first, while the server still shows
        // the branch that turn is on, and shown, what was pressed in its place in the
        // window: a question the server has stays the server's, and one it hasn't comes
        // back into the box, where that holds nothing. Asked once another branch is shown,
        // a question that isn't on it would read as one that never arrived. And where the
        // answer is still being written, or the server still can't be read, no version is
        // gone to.
        if (unsettled.current) {
          const writing = await resync({
            stop: false,
            around: pressed.closest('[role="group"]') ?? pressed,
          });
          if (writing !== false || action !== actions.current) {
            // Being written: the buttons are disabled once that is drawn, and the
            // keyboard, where the press left it, goes on the box.
            if (writing === true && keyboardIsOurs()) {
              box.current?.focus();
            }
            return;
          }
          // The turn is over, and ended without this page reading it: what it cost, and
          // where its conversation stands in the list, were not read since either.
          refreshUsage();
          onActivity();
        }
        const conversation = await branchOf(version);
        if (conversation === undefined) {
          return;
        }
        if (conversation === null) {
          if (keyboardIsOurs() && (!pressed.isConnected || pressed.disabled)) {
            box.current?.focus();
          }
          return;
        }
        // One task, before the browser paints: where what was pressed is, the version,
        // and the control under it in the same place.
        const keyboard = keyboardIsOurs();
        const before = holding(pressed.closest('[role="group"]') ?? pressed);
        flushSync(() => {
          showStored(conversation);
        });
        const under = versionsUnder(content.current, version);
        if (before !== null) {
          changedAround(before, under);
        }
        if (keyboard) {
          // Where it is there already, no scroll of the browser's for it. On the box where
          // no button can be pressed, as while the branch's own answer is being written.
          (buttonAfter(under, pressed) ?? box.current)?.focus({
            preventScroll: true,
          });
        }
      };
      void show().finally(() => {
        // Unless a question that was sent meanwhile has taken the wait over (`sendAfter`):
        // what waits then, or since, isn't this press's.
        if (asking.current === wait) {
          asking.current = null;
        }
      });
    },
    [
      branchOf,
      resync,
      showStored,
      refreshUsage,
      onActivity,
      holding,
      changedAround,
      content,
    ],
  );

  /** Go to the conversation's end, and follow it. While its last messages aren't shown,
   * it is shown as if it had been opened at its end: its last step at once, and before
   * the browser paints, as many steps before it as fill the window (`follow`). What was
   * shown stays drawn, out of sight, and what wasn't drawn stays so: both come in above,
   * a step at a time while the reader is still, as a conversation's older messages do.
   * Shown at once up to the end instead, a conversation of 300 exchanges came back to
   * near its top, with 558 to 580 of its 600 messages held back, took one frame of 400
   * to 417 ms, in Chromium.
   *
   * With `then`, the conversation's messages from now on, where some of them leave the
   * page at its end: they do in the same draw, and the end is where what comes next will
   * stand, after the last of `then`. That may be in an early step of a long conversation,
   * as at the edit of an early question (`send`). */
  function toTheEnd(then: ChatMessage[] = messages) {
    // The step the end is in: the last one of those it came with, for what comes after
    // all of those too.
    const end = steps.findLastIndex((start) => start <= then.length);
    // Whether that step is still held back below what is shown. `to` only ever goes down
    // the conversation, so one that isn't, isn't in any state this is applied to.
    const heldBack = end >= to;
    flushSync(() => {
      if (then !== messages) {
        setMessages(then);
      }
      // The steps after it hold nothing now. They are shown as it is, so that what is
      // shown reaches the end, and drawn, so that nothing is missing from it where a
      // longer branch is shown again.
      setDrawn((now) => withStepsFrom(now, end));
      // The one place where `from` goes back down the conversation, to an end that was held
      // back below: the reader's decision, which an update decided before it, and applied
      // after it, leaves be. To an end that wasn't, it goes only up, where that is above
      // what is shown: in this draw, where the hook that fills the window would get
      // there too, a step and a draw at a time (`showAbove`).
      setFrom((now) => (heldBack ? end : Math.min(now, end)));
      setTo(steps.length);
    });
    // What it asks for to fill the window is drawn in this same task too.
    flushSync(follow);
  }

  /** Send what the box holds, with its files: as the edit of the question that is being
   * edited, or else after the conversation's last message, or, with `after`, after that
   * answer, by its id. */
  function send(after: string | null = null) {
    // What the box holds is what is sent, also where the page has heard of only a part
    // of it.
    const words = box.current?.value.trim() ?? "";
    if (words === "") {
      return;
    }
    // The messages it follows, and the question whose place it takes: the one that is being
    // edited, or one at the end that got no answer. Both follow the same message, and the
    // server keeps the old one as an earlier version, which the control under the new one
    // leads back to.
    const { before, replaced } = placeOf(messages, {
      edited: edit?.question,
      after,
    });
    // A question at the end that was answered before, and was left there by a try that
    // wrote nothing: the new one follows the newest of its answers, once the page has it.
    const answered = open?.earlier.at(-1);
    if (edit === null && replaced !== null && answered !== undefined) {
      void sendAfter(answered);
      return;
    }
    const question = {
      id: newId(),
      role: "user" as const,
      parts: [{ type: "text" as const, text: words }],
    };
    // Its files go with it, as its words do: every one is ready, or nothing is sent.
    const files = attaching.take();
    sent.current = {
      id: question.id,
      text: words,
      edited: edit?.question ?? null,
      files,
      off:
        replaced === null
          ? null
          : { question: replaced.id, documents: offOf(replaced, off) },
      gone: null,
      refused: false,
    };
    actions.current++;
    // It goes after the last of the messages it follows, and those after that one leave the
    // page.
    toTheEnd(before);
    writeBox("");
    setOff(null);
    // Whatever waited to follow an answer no longer does, for the rows: this is that
    // question, sent, or another that the reader sent meanwhile, as an edit, while the
    // server was still asked (`sendAfter`).
    setFollowing(false);
    setProblem(null);
    setOpen(null);
    usage.dismiss(); // a warning was read, or not: the next one is the API's to send
    // The documents it brings: those of the question it takes the place of, but for the
    // ones that were taken off, and after them its own files'. The rows of the box, by the
    // function that makes them there (below), so that what is sent is what was shown. The
    // server answers a question from the documents attached on its own branch alone, and
    // the old question's stay on the old one's (ADR 0062). Its files are the box's own
    // alone, which come back with its words (`sent`): the others are that question's, the
    // server's. The list is what the question names, and what stands under it from its
    // first draw, until the conversation is read again and the server's word replaces it.
    const documents = brought(
      boxRows(replaced, edit === null ? "unanswered" : "edited", off, files),
    );
    const body: TurnOptions = {
      ...options(),
      documents: documents.map(({ id }) => id),
    };
    // And its versions, where it takes another's place: that one's, as the page has them,
    // and itself, so that it says "2 of 2" from its first draw, and not from the next
    // read of the conversation, which a turn that ends well doesn't bring (ADR 0091). A
    // question that takes no place is given none.
    const metadata =
      replaced === null
        ? { documents }
        : { documents, versions: [...versionsOf(replaced), question.id] };
    void sendMessage({ ...question, metadata }, { body });
  }

  /** Send what the box holds after `answer`, an answer the page doesn't have, by its id:
   * the server is asked to show it first, and the question is sent once the page has the
   * branch that the server answers with, in one task. Until then nothing is taken from the
   * box, nothing on the page changes, and another Send, or a press that shows a version,
   * asks nothing. A press that shows a version and still waits for its answer gives way:
   * the question was sent since, and what the reader did meanwhile wins (ADR 0091), so
   * that answer changes nothing when it comes. Where the server can't show the answer,
   * that is said (`branchOf`), and nothing is sent.
   *
   * The branch may go on from that answer, and end with a question that got none. For as
   * long as this one waits, no question's files are rows of the box for it (`following`):
   * they aren't its to bring, and mustn't hold it as too many. Where it isn't sent after
   * all, they are rows from then on. */
  async function sendAfter(answer: string) {
    if (asking.current?.for === "question") {
      return;
    }
    const wait = { for: "question" as const };
    asking.current = wait;
    actions.current++;
    setFollowing(true);
    try {
      const conversation = await branchOf(answer);
      if (conversation === null || conversation === undefined) {
        return;
      }
      flushSync(() => {
        showStored(conversation);
      });
      // By the render that has just drawn it, whose messages are the server's: this one's
      // end with the question still. Drawn at once too, as a press on Send is.
      flushSync(() => {
        latest.current?.sendOn(answer);
      });
    } finally {
      if (asking.current === wait) {
        asking.current = null;
      }
      setFollowing(false);
    }
  }

  /** Someone is writing a question, or is about to. The code that will draw its answer is
   * asked for now, unless the page has asked already: ahead of any answer it asks only
   * once the list of conversations is on the page, and a question can be written before
   * that. Asked for only when the answer is on the page, the answer's words would wait for
   * it there (ADR 0016, revisions of 2026-11-22). And its model is loaded at its server,
   * unless it was asked for within the last minute: a question written in less than about
   * four minutes finds it loaded (ADR 0026). */
  function aboutToAsk() {
    fetchRenderer();
    warmUp(holder, model);
  }

  /** Write `text` into the box, and put the keyboard after its last character, with the
   * end of a text longer than the box in view: a box that has the keyboard already isn't
   * brought there by the browser. */
  function goOnWith(text: string) {
    writeBox(text);
    const element = box.current;
    if (element !== null) {
      element.setSelectionRange(element.value.length, element.value.length);
      element.focus();
      element.scrollTop = element.scrollHeight;
    }
  }

  /** A press on "Edit" under `question` (`EditQuestion`): its words are put into the box,
   * where they are edited, and what the box held is kept, as it was before the first of
   * several such presses. Its files are rows of the box with it, every one of them. Under
   * the question that is being edited, it ends the edit. */
  function pressEdit(question: ChatMessage) {
    if (edit?.question === question.id) {
      endEdit();
      return;
    }
    // Drawn before the keyboard goes on the box: the line that says so describes the box by
    // then, for whoever is told of the box as the keyboard arrives there.
    flushSync(() => {
      setEdit({
        question: question.id,
        held: edit?.held ?? box.current?.value ?? "",
      });
      setOff(null);
    });
    aboutToAsk();
    goOnWith(textOf(question));
  }

  /** End the edit that is under way, and send nothing: the box holds again what it held
   * when the edit began, or the words of a question that didn't arrive meanwhile where
   * that was nothing (`Edit.held`), and is no longer described as an edit when the
   * keyboard goes on it. What was taken off the question's files is let go: the next edit
   * of it has them all. */
  function endEdit() {
    if (edit !== null) {
      flushSync(() => {
        setEdit(null);
        setOff(null);
      });
      goOnWith(edit.held);
    }
  }

  function retry() {
    actions.current++;
    follow();
    setProblem(null);
    setOpen(null);
    // The button goes with the notice of how the turn ended, or with the answer it stands
    // under: the keyboard goes on the box, where the next question is written.
    box.current?.focus();
    void regenerate({ body: options() });
  }

  // The model that answers when it costs nothing, and so answers while a usage limit
  // is reached: one the refusal named, chosen to carry on with there or in the picker.
  const free =
    model !== null && usage.reached?.free.includes(model.id) === true
      ? model
      : null;

  // Whether the conversation has documents, its questions' or the box's: the switch for
  // tools then shows off, and a question asks for none, since the API offers none to a
  // turn shown passages. What the switch says is what happens (ADR 0072).
  const documented = hasDocuments(messages, attaching.rows);

  // What a question names now: "Try again" asks as a new question would. The tools only
  // where the switch shows on.
  function options(): TurnOptions {
    const reasoning = thinking && model?.thinking === true;
    const asked: TurnOptions =
      tools && model?.tools === true && !documented
        ? { thinking: reasoning, tools: true }
        : { thinking: reasoning };
    return named === null ? asked : { ...asked, model: named };
  }

  // Once the server has the conversation, it gets its address: in the very commit that
  // shows so, before anything the reader does can be heard. From an effect that runs
  // after the paint, the address was set a moment late, and React runs such an effect
  // ahead of the next thing it draws: a reader who went elsewhere in that moment, by a
  // link of the app's or by "New chat", had the address changed back under them, and
  // was shown this conversation again (ADR 0015, revision "a conversation gets its
  // address in the commit that shows it").
  const answered = messages.some((message) => message.role === "assistant");
  useLayoutEffect(() => {
    if (exists || answered) {
      onExists();
    }
  }, [exists, answered, onExists]);

  // An answer that is being written, as the server last said, and that the library
  // isn't reading.
  const unread =
    !answering && open?.turn.status === "running" ? open.turn : null;
  // While the page tries to read along with it, it shows what it shows right after a
  // question was sent. Stop comes once the library reads: before that there is
  // nothing of its own to stop.
  const joining = unread !== null && join?.turn === unread.id && !join.over;
  // The try is over, and the server still says it is being written: look again
  // until it is over.
  const elsewhere = unread !== null && !joining;
  // Whether another version of a message can be shown: not while an answer is being
  // written, whether the page reads it, reads along with it or knows of it from the server
  // alone, nor while the page is still to hear whether one is. The server would take the
  // request all the same, and show the answer's own branch again once it is stored: the
  // page would change under its reader twice.
  const canShowVersion = !answering && !joining && !elsewhere && unsure === 0;

  // Read along with it: the turn's stream, from the answer's first event, which the
  // library takes for the whole answer. However that ends, the library says so as
  // for an answer this page asked for (`onFinish`), unless it read nothing.
  const asked = join !== null && !join.over ? join : null;
  const readNothing = useEffectEvent(async () => {
    // The turn had ended meanwhile (204), or the stream couldn't be asked for. The
    // server says how it stands. Ended: what it cost, and where its conversation
    // stands in the list, were not read since either.
    const writing = await resync({ stop: false });
    if (writing === false) {
      refreshUsage();
      onActivity();
    }
  });
  useEffect(() => {
    if (asked === null) {
      return;
    }
    const attempt = { read: false };
    trying.current = attempt;
    let shown = true;
    const joined: JoinOptions = { turn: asked.turn };
    void resumeStream({ metadata: joined }).then(async () => {
      if (trying.current === attempt) {
        trying.current = null;
      }
      if (!shown) {
        // The conversation left the page, or React ran this effect twice on
        // purpose (StrictMode). The library dropped the request, and nothing came
        // of it: this try doesn't count.
        return;
      }
      if (!attempt.read) {
        await readNothing();
      }
      setJoin((tried) => (tried === asked ? { ...asked, over: true } : tried));
    });
    return () => {
      shown = false;
    };
  }, [asked, resumeStream]);

  useEffect(() => {
    if (!elsewhere) {
      return;
    }
    const timer = setTimeout(() => {
      void resync({ stop: false }).then((writing) => {
        if (writing === false) {
          // It ended without this page reading it: what it cost, and where its
          // conversation stands in the list, were not read since either.
          refreshUsage();
          onActivity();
        }
      });
    }, ELSEWHERE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [elsewhere, open, resync, refreshUsage, onActivity]);

  const last = messages.at(-1);
  const turn = last?.role === "assistant" ? turnOf(last) : (open?.turn ?? null);
  // Whether that turn left an answer that says anything. A question that stands open
  // has none, and neither has an answer of which nothing arrived, or only thoughts:
  // a turn can complete that way, and the page says so (`outcomeOf`).
  const saidSomething = last?.role === "assistant" && hasWords(last);
  // Said a frame after an answer's last words, as what the answer took is
  // (`useSettled`): the two come onto the page together, the notice under the line,
  // and never the line a frame later, above a notice that was already there.
  const settled = useSettled(answering);
  const outcome =
    !settled || turn === null ? null : outcomeOf(turn, saidSomething);
  const unready = model === null ? null : notReady(model);
  const blocked = isSessionEnd(problem)
    ? "Your session has ended."
    : elsewhere || joining
      ? "An answer is being written."
      : usage.reached !== null && free === null
        ? "You’ve reached your usage limit."
        : unready !== null
          ? "The model can't answer right now."
          : null;
  // The rows of the box's files: the documents of the question whose place the box's
  // question would take now, which it names again but for those taken off, and then its own
  // files (ADR 0094). Whose they are is worked out anew at each draw, from the messages, the
  // edit and what the page knows of an answer under way, and never kept. The question at the
  // end is asked for them only while a version can be gone to: so not for a question that was
  // just sent, nor while a read that says how its turn stands is under way. Once such a read
  // couldn't be made, the page goes by the question it has, whatever the server has of it.
  // Nor is it asked while the box's question waits to follow an answer (`following`).
  const inPlaceOf = earlierQuestion(messages, {
    edited: edit?.question,
    known: canShowVersion && !following,
    answers: open?.earlier ?? [],
  });
  const rows = boxRows(
    inPlaceOf,
    edit === null ? "unanswered" : "edited",
    off,
    attaching.rows,
  );

  /** Take a row off the box's list, by its key. A file of the box's own won't be sent, and
   * is let go (`Attaching.remove`). A document of the earlier question's is taken off the
   * new question, and nothing is asked: it stays that question's. One that both have is
   * taken off both, so that no row of it is left. */
  function takeOff(key: string) {
    const row = rows.find((each) => each.key === key);
    if (row === undefined) {
      return;
    }
    const [taken] = idsOf([row]);
    if (
      inPlaceOf !== null &&
      taken !== undefined &&
      documentsOf(inPlaceOf).some(({ id }) => id === taken)
    ) {
      setOff((now) => ({
        question: inPlaceOf.id,
        documents: [...offOf(inPlaceOf, now), taken],
      }));
    }
    if (row.stage.is !== "again") {
      remove(key);
    }
  }

  // Why a question can't be sent: after the reasons above, the files: one still coming, one
  // that will never be sent, or too many in all. They keep the question alone from being
  // sent: "Try again" asks for another answer to a question already sent, which brings none.
  const held = blocked ?? blockedBy(rows);
  useLayoutEffect(() => {
    latest.current = {
      // What the reader did while the server was asked holds it as it holds Send, a file
      // attached that is still being read among it. And an edit begun meanwhile has put
      // the words aside.
      sendOn: (after) => {
        if (!answering && held === null && edit === null) {
          send(after);
        }
      },
      pressEdit,
      off,
    };
  });
  // The edit under way, for the buttons under the questions: another value only when an
  // edit begins or ends, so that nothing else has them drawn again.
  const edited = edit?.question ?? null;
  const edits = useMemo<Editing>(
    () => ({
      question: edited,
      press: (question) => {
        latest.current?.pressEdit(question);
      },
    }),
    [edited],
  );
  // Whether another answer can be asked for: by the one button "Try again", in the notice
  // of how the turn ended, or under the answer where there is none.
  const again = turn !== null && canRetry(turn) && blocked === null;
  // Not while the last answer's words still wait for the code that draws them: the quiet
  // button comes with what the answer took, which waits for its words too (`Took`).
  const wordsWait = useAnswersWaitForRenderer();
  // The answers that the question at the conversation's end has already, none of which is
  // on the page: the newest is where the notice of how its turn ended leads back to. `open`
  // is there only while the conversation ends with a question: whatever puts an answer
  // after it lets it go, at the latest when that answer's reading ends. As the ways
  // between versions are, the way back is there whether or not a question can be asked: it
  // asks no model.
  const earlier = open?.earlier ?? [];
  const newest = canShowVersion ? earlier.at(-1) : undefined;
  // The wait of the refusal for now that is the problem on the page, if it is one. A
  // wait whose refusal another problem, or none, has taken the place of is no longer
  // said, and its end changes nothing.
  const waiting = wait !== null && wait.of === problem ? wait : null;
  // The models whose titles the page has: the list once it is read, and until then the
  // stored conversation's own read of them, as the answers' lines have them.
  const titles: readonly ModelTitle[] | null = models ?? storedTitles;
  // The title of the model a refusal for now refused, whichever answers now: nothing
  // when the page has no model of its id.
  const refusedTitle =
    waiting === null
      ? null
      : (titles?.find((one) => one.id === waiting.model)?.title ?? null);

  return (
    // What an answer took names the model that wrote it by its title, where a reader
    // could take it for another's: the models are read by that alone, and no answer's
    // words are drawn again when they come, or are read again (message.tsx). The list
    // of models once it is read, the newer of the two, and until then the stored
    // conversation's own: one of two objects that are there already, never one made
    // anew here. Only the names: everything else that follows the models, the window
    // under the box among it, has the list alone.
    <ModelsOnOffer value={titles}>
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
          <div
            ref={content}
            role="log"
            aria-label="Conversation"
            aria-busy={answering || joining}
            // A log is a live region: a screen reader says what is added to it. Stored
            // messages shown behind the first, above them or below, are no news.
            aria-live={from > 0 || !endShown ? "off" : undefined}
            className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6"
          >
            {messages.length === 0 && (
              <div className="py-16 text-center">
                <p className="text-2xl font-semibold tracking-tight">
                  What would you like to know?
                </p>
                {model !== null && (
                  <p className="mt-2 text-sm text-muted-foreground">
                    Answered by {model.title}.
                  </p>
                )}
              </div>
            )}
            {/* What a press on the controls under the messages does, or nothing while no
                version can be shown: read by them alone (versions.tsx), so that no
                message's words are drawn again when an answer begins or ends. And the edit
                under way, read by the buttons that begin one alone (edit.tsx). */}
            <ShowsVersion value={canShowVersion ? showVersion : null}>
              <Edits value={edits}>
                {steps.map((start, step) => {
                  const its = messages.slice(
                    start,
                    steps[step + 1] ?? initial.length,
                  );
                  // Each step's messages have an element of their own, theirs for good:
                  // a message given another parent would be drawn anew. It lays them out
                  // as the log lays out its own, and has a box, whose place says how much
                  // was shown above the reader (`standing`). A step not drawn yet, or of
                  // which nothing is left, has none.
                  return drawn[step] !== true || its.length === 0 ? null : (
                    <div
                      key={start}
                      hidden={step < from || step >= to}
                      className="flex flex-col gap-6"
                    >
                      {its.map((message, index) => (
                        <Message
                          key={message.id}
                          message={message}
                          writing={
                            answering && start + index === messages.length - 1
                          }
                        />
                      ))}
                    </div>
                  );
                })}
                {/* What came after the messages the conversation came with is drawn after
                    the last of them, once that is shown: an answer that arrives meanwhile
                    is read along with, and waits for the steps to reach it. */}
                {endShown &&
                  messages
                    .slice(initial.length)
                    .map((message, index) => (
                      <Message
                        key={message.id}
                        message={message}
                        writing={
                          answering &&
                          initial.length + index === messages.length - 1
                        }
                      />
                    ))}
              </Edits>
            </ShowsVersion>
            {/* What is said of the conversation's last message stands under it: not
                under what is shown while that message is held back below. */}
            {endShown && (answering || joining) && last?.role === "user" && (
              <Waiting stopping={halting} />
            )}
            {endShown && elsewhere && (
              <Notice>
                An answer to this is still being written. It appears here when
                it is done.
              </Notice>
            )}
            {endShown && outcome !== null && turn !== null && (
              <Notice
                actions={
                  <>
                    {again && (
                      <NoticeButton onClick={retry}>Try again</NoticeButton>
                    )}
                    {newest !== undefined && (
                      <NoticeButton
                        onClick={(event) => {
                          showVersion(newest, event.currentTarget);
                        }}
                      >
                        {earlier.length > 1
                          ? "Earlier answers"
                          : "Earlier answer"}
                      </NoticeButton>
                    )}
                  </>
                }
              >
                {outcome}
              </Notice>
            )}
            {/* Where nothing is said of how the last answer's turn ended, in the frame in
                which that would be, and once the answer's words are shown: another answer
                can be asked for all the same. */}
            {endShown &&
              settled &&
              !wordsWait &&
              outcome === null &&
              again &&
              canShowVersion && <TryAgain onClick={retry} />}
            {/* The log's last element from its first render, never displayed: whatever
                the conversation gets comes before it, so that nothing in the log
                stops being its last element, or starts. Without it, a question asked
                after a stored answer of 1,500 lines of code cost Safari's engine one
                frame of 128 to 219 ms; and under an answer of that length as it
                arrived, the line of what it took, added after it, one of 103 to 124
                (ADR 0015, revision "nothing is added after an element that holds
                much"). */}
            <div hidden />
          </div>
        </div>
        {/* On the page from the conversation's first render, and not displayed until
            its reader is away from the end: never added then, or taken away. It is the
            last element in its parent, after the element that scrolls. Safari's engine
            works out anew the style of everything inside an element when that element
            stops being the last one in its parent, or starts: added at the first turn
            of the wheel, the button cost it the styles of the whole conversation, one
            frame of 119 to 172 ms with 600 messages (ADR 0015, revision "nothing is
            added after an element that holds much"). */}
        <button
          type="button"
          hidden={!away}
          onClick={() => {
            toTheEnd();
          }}
          aria-label="Go to the newest message"
          title="Go to the newest message"
          className="absolute bottom-3 left-1/2 flex size-9 -translate-x-1/2 items-center justify-center rounded-full border border-border bg-background text-lg shadow-md hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <span aria-hidden="true">↓</span>
        </button>
      </div>
      <div className="mx-auto w-full max-w-3xl space-y-3 px-4 pb-4">
        {/* In the place of the problem's notice, and instead of the API's words, whose
            "in 60 seconds" would stand still beside a time that counts down. */}
        {waiting !== null ? (
          <RefusedForNow
            until={waiting.until}
            title={refusedTitle}
            // Another model can be chosen where the picker is on the page.
            choice={picker !== null}
            onDismiss={() => {
              setProblem(null);
              // Where the refused question waits.
              box.current?.focus();
            }}
            onOver={(hadKeyboard) => {
              setProblem((current: unknown) =>
                current === waiting.of ? null : current,
              );
              // The button the keyboard was on is gone with the notice.
              if (hadKeyboard) {
                box.current?.focus();
              }
            }}
          />
        ) : (
          problem !== null && (
            <Notice
              tone="warning"
              actions={
                isSessionEnd(problem) ? (
                  <NoticeButton onClick={onStartOver}>
                    Start a new session
                  </NoticeButton>
                ) : (
                  <NoticeButton
                    onClick={() => {
                      setProblem(null);
                      // The button goes with its notice: the keyboard goes on the
                      // box, where a refused question waits.
                      box.current?.focus();
                    }}
                  >
                    Dismiss
                  </NoticeButton>
                )
              }
            >
              {explain(problem)}
            </Notice>
          )
        )}
        {usage.reached !== null && (
          <LimitReached
            reached={usage.reached}
            standIn={free}
            offers={offers}
            onCarryOn={(free) => {
              usage.carryOnWith(free.id);
              // The question that was refused is back in the box: the next thing to
              // do is to send it.
              box.current?.focus();
            }}
          />
        )}
        <UsagePassed
          passed={usage.passed}
          read={usage.read}
          onDismiss={() => {
            usage.dismiss();
            box.current?.focus();
          }}
        />
        {unready !== null && (
          <Notice tone="warning">
            <p className="font-medium">{unready.title}</p>
            <p>
              {unready.advice}{" "}
              {unready.command !== null && (
                <code className="rounded bg-current/10 px-1.5 py-0.5">
                  {unready.command}
                </code>
              )}
            </p>
            <p>
              <a
                href={SETUP_GUIDE}
                target="_blank"
                rel="noreferrer"
                className="underline"
              >
                How to set up a model
              </a>
            </p>
          </Notice>
        )}
        <div className="space-y-1.5">
          <Composer
            box={box}
            written={written}
            onText={(text) => {
              aboutToAsk();
              setWritten(text.trim() !== "");
            }}
            onSend={send}
            onStop={() => {
              // The page stops reading: at once where the server has answered the
              // question's request, and otherwise once it has, the library waiting for
              // that answer while the page says that it is stopping (`halting`). When
              // the library has said that the reading ended, the turn is stopped at the
              // server (`onFinish`, `resync`). A second press asks nothing more of it.
              stopping.current = true;
              setHalting(true);
              void stop().finally(() => {
                // If the answer had just ended by itself, nothing was there to stop,
                // and nobody took the note. It must not wait for the next answer: that
                // one would be stopped by merely leaving its conversation.
                stopping.current = false;
                setHalting(false);
              });
            }}
            editing={edit !== null}
            onCancel={endEdit}
            answering={answering}
            blocked={held}
            thinking={
              model?.thinking === true
                ? { on: thinking, set: setThinking }
                : null
            }
            picker={picker}
            files={{
              rows,
              told: attaching.told,
              along: comingAlong(rows),
              can: attaching.can,
              // With how many of the rows are the earlier question's.
              choose: (files) => {
                attaching.choose(files, rows.length - attaching.rows.length);
              },
              remove: takeOff,
            }}
          />
          {/* Under the box, and not in its row, which a narrow window leaves no room
              in: one line, one line high from the first render, with a figure or
              without. How full the model's window is, in the room the switch for tools
              leaves it, which goes by its own room; and at the line's right end that
              switch, while the model that answers can be asked for tools, which never
              gives way. Nothing else on the page moves when it comes or goes. */}
          <div className="flex h-4 items-center gap-3">
            <div className="min-w-0 flex-1">
              <ContextMeter
                fill={contextFill(messages, open?.turn ?? null, model, models)}
              />
            </div>
            {model?.tools === true && (
              <ToolsSwitch
                on={tools}
                set={setTools}
                withDocuments={documented}
              />
            )}
          </div>
        </div>
      </div>
    </ModelsOnOffer>
  );
}
