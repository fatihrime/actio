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
  rateAnswer,
  showBranch,
} from "@/lib/api/client";
import type {
  Conversation,
  Model,
  ModelTitle,
  Rating,
  Turn,
} from "@/lib/api/client";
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
import { boxOnPage, draftLeft, takeDraft } from "@/lib/chat/drafts";
import type { Draft, Drafted, Edit } from "@/lib/chat/drafts";
import {
  documentsOf,
  forkOf,
  fromStored,
  hasWords,
  keepUnchanged,
  textOf,
  turnOf,
  versionsOf,
  withFeedback,
} from "@/lib/chat/messages";
import type { ChatMessage } from "@/lib/chat/messages";
import {
  canRetry,
  DELETED,
  explain,
  isSessionEnd,
  isUnreachable,
  KEEPS_TRYING,
  keptNothing,
  notReady,
  outcomeOf,
  waitOf,
} from "@/lib/chat/outcomes";
import type { Wait } from "@/lib/chat/outcomes";
import { keepPlace, placeLeft } from "@/lib/chat/places";
import type { Spot } from "@/lib/chat/places";
import { earlierQuestion, otherAnswers, placeOf } from "@/lib/chat/sending";
import { turnTransport } from "@/lib/chat/turns";
import type { JoinOptions, TurnOptions } from "@/lib/chat/turns";
import { warmUp } from "@/lib/chat/warm-up";
import { answeredWhere } from "@/lib/chat/where";
import type { Documents } from "@/lib/documents";
import { newId } from "@/lib/ids";
import { keyboardLost } from "@/lib/keyboard";
import { pointerIsCoarse } from "@/lib/media";
import { useStoredSwitch } from "@/lib/stored-switch";
import { limitBlocks } from "@/lib/usage";
import type { UsageLimits } from "@/lib/usage";

import { Composer } from "./composer";
import { ContextMeter } from "./context-meter";
import { Edits } from "./edit";
import type { Editing } from "./edit";
import { GivesFeedback } from "./feedback";
import type { GiveFeedback } from "./feedback";
import { messageShown, useFollow } from "./follow";
import {
  fetchRenderer,
  Message,
  ModelsOnOffer,
  useAnswersWaitForRenderer,
  Waiting,
} from "./message";
import { RefusedForNow, TooManyMessages } from "./refused-for-now";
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

/** How long the page waits before it reads the conversation again, once a read of it found
 * no server: after that read, and then after each try that found none either. The last
 * wait is every one from then on, for as long as the conversation is on the page. */
const TRIED_AGAIN_MS = [1000, 2000, 4000, 8000, 15_000, 30_000];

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

/** How far below the window's top edge the top of a message that was found stands as its
 * conversation opens at it, in pixels: room for the line that sets it apart, which is
 * drawn around it (`Message`), to be seen whole. */
const FOUND_BELOW_EDGE_PX = 16;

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

/** Which of a conversation's messages are drawn, and which of those are shown. The first
 * of them are held by its steps: those it came onto the page with, and those of any
 * longer branch that came onto it since and began among them. What came after those, a
 * question that is asked and its answer, follows the last step. */
interface Run {
  /** Where each step begins, oldest first: `stepsOf` the conversation as it came, and more
   * after them where a branch needs them (`stepsFor`). A step holds whatever messages
   * stand between its boundaries now. */
  steps: readonly number[];
  /** How many messages the steps hold, from the conversation's first on. It may have fewer
   * now. */
  stepped: number;
  /** Which steps are drawn. A step drawn has an element of its own, shown or not: so
   * asking for the conversation's end can leave a drawn step out of sight again, and
   * steps not drawn between it and the end. None after the last one shown is. */
  drawn: readonly boolean[];
  /** The steps that are shown: from `from` up to `to`, always one run of the conversation
   * with nothing missing inside it. */
  from: number;
  to: number;
  /** Of the messages after those the steps hold, how many are drawn, once the steps shown
   * reach them: all of them, and whatever comes after them, as `null`, but while a branch
   * that begins there is still coming in (`changedFrom`). */
  beyond: number | null;
  /** How many messages the conversation had when it came, or when the server last said that
   * it has others: by which is told whether anything is left to come below. */
  count: number;
}

/** The step of `steps` that holds message `at`: the last one for a message after all that
 * they hold, and the first for none. */
function stepOf(steps: readonly number[], at: number): number {
  return Math.max(
    0,
    steps.findLastIndex((start) => start <= at),
  );
}

/** The steps of `run`, with more after them, `DRAWN_EACH_STEP` messages each, where they
 * hold fewer than `count`. Those that are there keep their boundaries, by which React
 * knows their elements. */
function stepsFor(run: Run, count: number): readonly number[] {
  if (count <= run.stepped) {
    return run.steps;
  }
  // The one step of a conversation that began on this page holds nothing.
  const steps = run.steps.filter((start) => start < run.stepped);
  for (let start = run.stepped; start < count; start += DRAWN_EACH_STEP) {
    steps.push(start);
  }
  return steps;
}

/** `run`, or, where nothing of the conversation is left below what it shows, `run` at the
 * conversation's end: what is shown reaches it, and whatever comes after it is shown as it
 * comes. */
function endReached(run: Run): Run {
  const next = run.steps[run.to];
  const left =
    next !== undefined
      ? next < run.count
      : run.beyond !== null && run.stepped + run.beyond < run.count;
  return left
    ? run
    : {
        ...run,
        drawn: withStepsFrom(run.drawn, run.to),
        to: run.steps.length,
        beyond: null,
      };
}

/** `run` with the next of what is held back below drawn, and shown with it: the next step,
 * or after the last one the next `DRAWN_EACH_STEP` messages. */
function withNextBelow(run: Run): Run {
  return endReached(
    run.to < run.steps.length
      ? { ...run, drawn: withStep(run.drawn, run.to), to: run.to + 1 }
      : {
          ...run,
          beyond: run.beyond === null ? null : run.beyond + DRAWN_EACH_STEP,
        },
  );
}

/** `run` with the step above what is shown shown too, and drawn if it wasn't. */
function withNextAbove(run: Run): Run {
  const above = Math.max(0, run.from - 1);
  return { ...run, drawn: withStep(run.drawn, above), from: above };
}

/** `run` once the conversation is another one from its message `at` on, of `count`
 * messages in all: another branch, more messages at its end, or fewer.
 *
 * Every message from that one on is new, and the steps are made to hold all of them. What
 * is before it stays as it is, but where its step is above what is shown: then that step
 * is shown, from its beginning. Of what is new a first part is drawn, and shown: what that
 * step holds of it. The rest is held back below, and the steps after that one, which held
 * other messages, are drawn no longer. Where that message is held back itself, nothing new
 * is drawn.
 *
 * But where messages stay that follow the last step, those that came on this page, what
 * is new after them follows it too, the first `DRAWN_FIRST` drawn at once: a step would
 * have to begin after them, and they can't be given to one. */
function changedFrom(
  run: Run,
  { at, count }: { at: number; count: number },
): Run {
  if (at > run.stepped) {
    let beyond = run.beyond;
    if (run.to < run.steps.length) {
      // Not before the steps reach what is there.
      beyond = 0;
    } else if (beyond === null || at < run.stepped + beyond) {
      beyond = at - run.stepped + DRAWN_FIRST;
    }
    return endReached({ ...run, beyond, count });
  }
  const steps = stepsFor(run, count);
  // Where the conversation only lost messages at its end, the last one that is left stands
  // for the first new one: what is shown has to hold it.
  const step = stepOf(steps, Math.min(at, count - 1));
  // A step just made is next to what is shown where that reached the last of the others.
  const heldBack = step >= run.to && run.to < run.steps.length;
  return endReached({
    steps,
    stepped: Math.max(run.stepped, count),
    drawn: steps.map(
      (_, each) =>
        (each === step && !heldBack) ||
        (each < step && run.drawn[each] === true),
    ),
    from: heldBack ? run.from : Math.min(run.from, step),
    to: heldBack ? run.to : step + 1,
    beyond: null,
    count,
  });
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

/** What a Stop was pressed for: the turn whose answer was being written, by its id, or,
 * where the page hadn't heard of the turn by then, the question that was to be answered, by
 * its id: so for a Stop before the server had answered the request for the answer, a
 * question's or "Try again"'s, whose stream names the turn in its first event. A Stop stops
 * that: by the turn, nothing that was asked since, and by the question, no answer to another
 * one (`pressedFor`). A request that the server was heard to refuse began no turn, and a Stop
 * of it stops nothing (`onFinish`). */
type StopFor = { turn: string } | { question: string };

/** Whether the turn that `conversation` says of the question it ends with is the one that
 * Stop was pressed for. Told by the question alone, another answer to the same question
 * that another window asked for meanwhile can't be told from the one that was to be stopped,
 * and is stopped in its place: so where this page's own was over by the time a server is
 * heard, or where the page never heard what came of its request. */
function pressedFor(stop: StopFor, conversation: Conversation): boolean {
  return "turn" in stop
    ? conversation.unanswered?.id === stop.turn
    : conversation.messages.at(-1)?.id === stop.question;
}

/** A read of the conversation that found no server, and that the page still owes: it makes
 * it again until the server answers (ADR 0022, revision "the page keeps trying while the
 * server can't be reached"). */
interface Owed {
  /** What the Stop was pressed for that the read was made for, if it was made for one: that
   * is stopped once a server answers, where it is still being written, and nothing else. */
  stop: StopFor | false;
  /** What the first of the reads failed with: the one the page's notice is of. */
  failure: unknown;
  /** How many tries have found no server since. */
  failed: number;
}

/** What a request for an answer failed with. */
interface Failure {
  error: unknown;
  /** When it arrived, by this browser's clock: a wait that it names is counted from then,
   * whenever it comes to be said. */
  at: number;
}

/** The conversation as the server has it, or nothing when it has none: its first
 * question never arrived, or it was deleted. `stop` gives the read up. */
async function readConversation(
  id: string,
  stop?: AbortSignal,
): Promise<Conversation | null> {
  try {
    return await getConversation(id, stop);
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
 * the try fails, the page looks every so often until the answer is done, with Stop in the
 * box meanwhile.
 *
 * Where a read that asks the server what it has finds no server, the page says so, keeps
 * trying by itself until one answers, and goes on from what that says (`Owed`).
 *
 * What answers cost is the server's to count too. A question refused at a usage limit
 * is handed to `usage`, which holds the limit until it starts over: nothing is sent
 * meanwhile, unless the model that answers is one of those the refusal named that cost
 * nothing, chosen to carry on with there or in the picker. And so is how much of a
 * window the conversation takes, which the line under the box says of the window of the
 * model that answers, whichever model counted it (`ContextMeter`).
 *
 * A question refused for now, when no model that could answer it has budget left for
 * it, is that question's own problem: the page counts its wait down above the box
 * (`RefusedForNow`), and neither keeps a question from being sent meanwhile nor sends
 * one by itself when the wait is over. So is one of too many in a short time
 * (`TooManyMessages`).
 *
 * A refusal of a request for an answer, of which the server kept nothing, is said in the
 * very draw that shows the conversation as read after it (`unsaid`): so the notice, the
 * question's words back in the box and its message gone are there together.
 *
 * A conversation that a read finds no longer there, though the server had it, was deleted
 * in another window: the page empties, and says so (`DELETED`). It asks when the answer it
 * reads was stopped by somebody else, since a delete stops the answer first.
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
 * answer, which the server is asked to show first (`sendAfter`, ADR 0093). So does one that
 * is sent where the new answer came and has nothing to read, under which the control of
 * its versions leads to the others (`otherAnswers`).
 *
 * A question on the page is edited in the box: "Edit" under it (`EditQuestion`) puts its
 * words there, and the box says so until the edit is sent or cancelled (ADR 0093). Sent,
 * the new question takes the edited one's place: it follows what that one followed, what
 * came after that one leaves the page with it, and the control under the new one leads
 * back.
 *
 * An answer that is over and has something to read can be said to be good or bad, by two
 * buttons under it (`Feedback`, ADR 0100), also while another answer is being written. A
 * press asks the server to keep that, and the page shows what the server answers, on that
 * answer alone: nothing else of the conversation changes for it.
 *
 * What the box holds when the conversation leaves the page, its words, the edit under way,
 * what was taken off an earlier question's files and the files attached in it, is kept as a
 * draft, and is in the box again from the first draw when the conversation is next there
 * (`lib/chat/drafts.ts`, ADR 0095, ADR 0096). Also once the page was loaded again, but for
 * the files, which are then rows that say that they are no longer attached. And with it a
 * wait that is counted down above the box, for what is left of it by then.
 *
 * Opened by a press on a row of what a search found, it opens at the message that was
 * found, in the place of where its reader left it, and that message is set apart for as
 * long as the conversation stays on the page (`found`, ADR 0018, revision "a press on what
 * was found leads to its message").
 */
export function Chat({
  id,
  stored,
  found,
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
  /** The message that a search found, by its id, if the conversation was opened for one:
   * it opens at that message, where it came with it. Read once. */
  found: string | null;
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
   * answer, and of the one asked when another wrote it, and whether one that stands in
   * for `model` runs outside the installation. Until they are read, a stored
   * conversation's own read says the titles (`stored.models`), and nothing else. */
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
  // end, with its newest. With the steps it comes in, and which of them is drawn at once.
  //
  // Opened for a message that was found, it opens at that one instead, its top a little
  // below the window's top edge: where the conversation came with it, and otherwise as ever.
  const [opening] = useState(() => {
    const itsFound = initial.find((message) => message.id === found) ?? null;
    const left =
      itsFound !== null
        ? {
            message: itsFound.id,
            path: [],
            offset: -FOUND_BELOW_EDGE_PX,
            wide: 0,
            high: 0,
          }
        : stored === null
          ? null
          : placeLeft(holder, id);
    const at =
      left === null
        ? -1
        : initial.findIndex((message) => message.id === left.message);
    const { first, last } = drawnFirst(initial.length, at === -1 ? null : at);
    const steps = stepsOf(initial.length, first, last);
    return {
      place: at === -1 ? null : left,
      found: itsFound?.id ?? null,
      steps,
      step: steps.indexOf(first),
    };
  });
  // A long conversation comes onto the page in steps: those of its messages that are drawn
  // at once, its older ones behind them (above), and, when it opens at a place, its newer
  // ones too (below). Another branch of it, which a press or a read brings later, comes in
  // by the same steps, from the one its first message is in, and by more of them where it
  // is longer (`changedFrom`). What stands after the last boundary is drawn after the last
  // step, once the steps shown reach it: a question and an answer as they come. Only the
  // drawing and the showing start later: everything else reads all the messages.
  //
  // The steps above are drawn out of sight first, and shown while the reader is still;
  // what is below is shown as soon as it is drawn.
  //
  // The steps, which of them are drawn, and which of those are shown are one state, so
  // that no update of a part of it can meet another part it wasn't made for. And so that
  // none undoes a later decision, in whatever order React applies them, each is worked out
  // from the state it is applied to, by the functions above. A step is only added to
  // `drawn`, `to` only goes down the conversation, and `from` only up it, but in two
  // places. `toTheEnd` is the reader's own decision. And where the conversation is another
  // one from a message on (`showStored`), the steps after that message's are drawn no
  // longer, and `to` goes back up to it: they held other messages.
  //
  // A value from the render an update was decided in isn't enough: a step drawn in a
  // transition decides the next one in an effect that may run only once the reader has
  // pressed "Go to the newest message", or once another branch is there, and its update
  // then comes after that one's. Applied as it was, it put `to` back below `from`, and
  // nothing at all was shown for 676 ms, in Firefox. After another branch it would bring
  // back what was shown of the one before: a short branch, whole already, would be told as
  // held back. So a step drawn in a transition is taken from the very state it was decided
  // in, or not at all: another one is decided from what is there then. One that is shown
  // before the browser paints is taken only while what is shown still ends, or begins,
  // where it did.
  const [run, setRun] = useState<Run>(() => ({
    steps: opening.steps,
    stepped: initial.length,
    drawn: opening.steps.map((_, step) => step === opening.step),
    from: opening.step,
    to: opening.step + 1,
    beyond: null,
    count: initial.length,
  }));
  const { steps, stepped, drawn, from, to, beyond } = run;
  // Whether the conversation's last messages are shown: what is said of the last one
  // is said under it, and what comes after them is drawn after them, only then.
  const endShown = to === steps.length && beyond === null;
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
  // Whether the server has this conversation, as far as the page knows: it was stored, or
  // an answer of it came, by which it gets its address too (`onExists`, below), and from
  // then on, though that answer leaves the page again. Until a read finds none: that one
  // was deleted, and is said to be (`resync`), once. The page has an empty conversation
  // from then on, as a new chat is, until an answer comes again.
  const had = useRef(stored !== null);
  // What this conversation's box held when it last left the page (ADR 0095). What is drawn
  // of it, the states below and the rows of its files (`useAttached`), begins with it, so
  // that the first draw is as the box is: its words are put into it in that draw's own
  // commit (`writeBox`, below).
  const [draft] = useState(() =>
    draftLeft(holder, { id, exists: stored !== null }),
  );
  // Whether the box holds anything but blank space, as far as the page has heard: what
  // it holds is the browser's own, and read from the box when a question is sent
  // (`writeBox`).
  const [written, setWritten] = useState(
    draft !== null && draft.text.trim() !== "",
  );
  // The question that is being edited in the box, if one is: what the box holds takes its
  // place when it is sent. Set with what the page writes into the box, let go at "Cancel",
  // and over once the question is no longer among the page's messages, as it is from the
  // draw in which its edit is sent (below).
  const [edit, setEdit] = useState<Edit | null>(draft?.edit ?? null);
  // What was taken off the documents that the box's question would name again, those of the
  // question whose place it would take, by that one's id (`offOf`). The one thing the page
  // keeps of them: which question that is, and so which rows are shown, is worked out as
  // the page is drawn (below). Let go when an edit begins or ends, and when a question is
  // sent, with which it is kept (`sent`).
  const [off, setOff] = useState<TakenOff | null>(draft?.off ?? null);
  // What went wrong last, as the page says it above the box: a request's error, that the
  // conversation was deleted (`DELETED`), or, as the conversation comes with a draft that
  // has one, the wait of a question that was refused before it left.
  const [problem, setProblem] = useState<unknown>(draft?.wait ?? null);
  // The wait that a refusal asks for, with that refusal (`waitOf`). It is said for as long
  // as that refusal is the `problem`: whatever takes the problem's place, or clears it,
  // takes the wait's too. The wait of a draft has no refusal any more, and is its own.
  const [wait, setWait] = useState<(Wait & { of: unknown }) | null>(() => {
    const left = draft?.wait ?? null;
    return left === null ? null : { of: left, ...left };
  });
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
  // The files attached to the question in the box, those of its draft from the first draw
  // on. An upload refused because the session has ended is said as any other request's
  // refusal for that is.
  const attaching = useAttached({
    kept: draft?.files,
    read: documents.read,
    look: documents.look,
    onSessionEnd: setProblem,
  });
  const { giveBack, remove, leaving, bringBack } = attaching;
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
  // The try at reading along that the library is making, with which turn, and whether it got
  // to read the turn's stream: then the library says how that ended, as for any answer.
  const trying = useRef<{ turn: string; read: boolean } | null>(null);
  // The library's last error, until the reading it ended is over (`onFinish`).
  const reported = useRef<unknown>(null);
  // A refusal of this page's request for an answer, with nothing of it kept, from its
  // arrival until it is said: in the very draw that shows the conversation as read after
  // it (`resync`), or not at all, where that draw doesn't come (`dropRefusal`).
  const unsaid = useRef<Failure | null>(null);
  // How many reads are under way that ask the server how a turn stands whose reading ended
  // in any way but well (`onFinish`). Until they are over the page doesn't know whether
  // its answer is still being written, as it is right after a Stop.
  const [unsure, setUnsure] = useState(0);
  // Whether the page is still to hear from the server how the conversation stands, since
  // a turn's reading ended in any way but well, or a read of it found no server: from then
  // until a read of the conversation is shown (`resync`). Where that read was refused, or
  // dropped for what the reader did meanwhile, it stays so, and a press that shows another
  // version asks first (`showVersion`).
  const unsettled = useRef(false);
  // The read of the conversation that found no server, and that the page makes again until
  // one answers (below). Until then the page is as unsure how the conversation stands as
  // while the first read was under way. Over once any read is heard, once a try is refused,
  // and once the reader does something that asks the server anew (`act`).
  const [owed, setOwed] = useState<Owed | null>(null);
  // Whether a Stop of an answer that the page only looks for is under way (`stopUnread`):
  // the page doesn't look meanwhile, and a second press asks nothing.
  const [stoppingUnread, setStoppingUnread] = useState(false);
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
  // The answers under which a press on "Good answer" or "Bad answer" waits for the server, by
  // their ids (`giveFeedback`): another press there asks nothing until it has answered.
  const beingRated = useRef(new Set<string>());
  // What the last such press that the server didn't keep was said to have failed with, where
  // that itself is what the page said: a press that it does keep takes that notice away,
  // where it still stands, and no other.
  const unkept = useRef<unknown>(null);
  // What the newest render does, for what an older one began: the rest of a question that
  // waited for the server to show the answer it follows (`sendAfter`), and a press on
  // "Edit", whose buttons are given one function for as long as the conversation is on the
  // page. And, for a read of the conversation (`resync`), what is taken off by then (`off`),
  // where it says that a question didn't arrive, the messages the page has by then, where
  // it has another one in the place of one of them, and the read the page owes by then
  // (`owed`), which it is a try at. And, for a press on "Good answer" that is refused by
  // then, whether the page knows how the conversation stands, with no answer being written
  // in it (`canShowVersion`). Filled as each render is put on the page (below).
  const latest = useRef<{
    sendOn: (after: string) => void;
    pressEdit: (question: ChatMessage) => void;
    off: TakenOff | null;
    messages: readonly ChatMessage[];
    owed: Owed | null;
    canShowVersion: boolean;
  } | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  // The box's text is the browser's own, and no draw writes it (`Composer`). The page
  // writes it here, by hand, and nowhere else, in five places: emptied when a question is
  // sent, a question that didn't arrive put back, the words of a question that is to be
  // edited put in, what the box held before that put back when the edit is cancelled, and
  // what it held when the conversation last left the page put into it as the conversation
  // comes (below). Through the element's own `value`, by which React notes what the box
  // holds: written past that note, the same words put into the box again in one go, as a
  // paste puts them, would be no change for React to report, and Send would stay disabled.
  // Whether the box holds words is set with it. A box that is gone, with its conversation,
  // is left be.
  const writeBox = useCallback((text: string) => {
    const element = box.current;
    if (element === null) {
      return;
    }
    element.value = text;
    setWritten(text.trim() !== "");
  }, []);
  // What the newest render says of the box's draft, but for its words, which are the
  // element's to say, and its files, which are `useAttached`'s: whose it is, the edit under
  // way, what was taken off, and the wait that is said above it. Filled as each render is put
  // on the page (below).
  const drafted = useRef<{ of: Drafted } & Omit<Draft, "text" | "files">>({
    of: { id, exists: stored !== null },
    edit,
    off,
    wait: draft?.wait ?? null,
  });
  // The words of the draft go into the box as the conversation comes onto the page, in the
  // commit of its first draw, and are kept no longer: a draft is in one place at a time. Its
  // files, which that draw has already, are the box's own from then on too. And what the box
  // holds is kept as the conversation leaves, whatever takes it off the page, while its
  // elements are still there: from the element, which can hold words that the page hasn't
  // heard of. In between, the module asks for the same whenever it writes the tab's copy.
  // The draft is asked for anew here, and not taken from the first draw's state: the new
  // chat's may have been kept in this very commit, by the one before it. And React may undo
  // this and run it again while the conversation stays (StrictMode, Fast Refresh): what the
  // box held is then kept, and put back.
  //
  // Before `useFollow`, whose own effects put the reader at their place, or at the end: the
  // box takes its height from the window, and has it by then.
  useLayoutEffect(() => {
    const left = takeDraft(holder, drafted.current.of);
    if (left !== null) {
      writeBox(left.text);
      bringBack(left.files);
    }
    return boxOnPage(holder, () => {
      const { of, ...rest } = drafted.current;
      return [
        of,
        { text: box.current?.value ?? "", ...rest, files: leaving() },
      ];
    });
  }, [holder, writeBox, bringBack, leaving]);
  // Where the reader is in this conversation, as the page last read it, is noted for
  // whoever has the session: it opens there when they come back to it.
  const remember = useCallback(
    (spot: Spot | null) => {
      keepPlace(holder, id, spot);
    },
    [holder, id],
  );
  // A message that was found is the reader's place from the moment the conversation is on
  // the page with it, so that a page loaded again opens there. Kept here, and not by the
  // press: the conversation it opened may have been on the page until then, and says where
  // its reader was as it leaves.
  useLayoutEffect(() => {
    if (opening.found !== null) {
      remember(opening.place);
    }
  }, [opening, remember]);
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
      setRun((now) =>
        now.to === to && now.beyond === beyond ? withNextBelow(now) : now,
      );
    },
    showAbove: () => {
      setRun((now) => (now.from === from ? withNextAbove(now) : now));
    },
  });

  // What is held back is drawn a step at a time, each once the one before it is on the
  // page: the nearest first, below and above in turn, below first. A step is a
  // transition: React draws it in slices, between which the page takes the reader's
  // input and draws its frames. A step above is drawn out of sight, and one below the
  // reader is shown with it: neither changes what the reader sees or scrolls, so
  // drawing doesn't wait for them. A step that is drawn already, left out of sight when
  // the reader asked for the end, isn't drawn again. The next step is worked out from
  // what is on the page, and taken only from that (`run`), so that React running this
  // twice on purpose (StrictMode) takes one step, not two, and so that none is taken
  // that was decided before another branch came.
  useEffect(() => {
    // The nearest step above what is shown that isn't drawn.
    const above =
      run.from > 0 ? run.drawn.lastIndexOf(false, run.from - 1) : -1;
    if (endShown && above === -1) {
      return;
    }
    // How many steps were taken each way from the one drawn at once, which keeps its place
    // among them: more are only made after them.
    const opened = opening.step;
    const on = run.drawn.filter((done, step) => done && step > opened).length;
    const back = run.drawn.filter((done, step) => done && step < opened).length;
    const next =
      !endShown && (above === -1 || on <= back)
        ? withNextBelow(run)
        : { ...run, drawn: withStep(run.drawn, above) };
    startTransition(() => {
      setRun((now) => (now === run ? next : now));
    });
  }, [run, endShown, opening]);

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
        setRun((now) => (now.from === from ? withNextAbove(now) : now));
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

  const limitRefused = usage.refused;
  /** Say what a request for an answer failed with. A refusal at a usage limit is not this
   * question's problem alone: it holds for every question for as long as `usage` holds it,
   * and is told to `usage`. Anything else is this question's own, with its wait where it says
   * one (`waitOf`), which takes the place of an older one. A wait that is over by now, since
   * the read that this was said with took longer than it, is said no more, as once its
   * notice has gone by itself: the question is in the box, and can be sent. */
  const say = useCallback(
    ({ error, at }: Failure) => {
      if (limitRefused(error, at)) {
        return;
      }
      const its = waitOf(error, at);
      if (its !== null && its.until <= Date.now()) {
        return;
      }
      setProblem(error);
      if (its !== null) {
        setWait({ of: error, ...its });
      }
    },
    [limitRefused],
  );
  /** Say the refusal that waits to be said, if one does. */
  const sayRefusal = useCallback(() => {
    const failure = unsaid.current;
    unsaid.current = null;
    if (failure !== null) {
      say(failure);
    }
  }, [say]);
  /** The draw that the refusal which waits to be said waits for doesn't come: the read says
   * something else of the question, the reader has gone on, or the conversation has left the
   * page. It is said no more, but for a usage limit, which is the session's, and is told all
   * the same. */
  const dropRefusal = useCallback(() => {
    const failure = unsaid.current;
    unsaid.current = null;
    if (failure !== null) {
      limitRefused(failure.error, failure.at);
    }
  }, [limitRefused]);
  // The conversation leaves the page while the read is under way.
  useLayoutEffect(() => dropRefusal, [dropRefusal]);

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
    // A refusal, or no connection. What a model's own failure was is part of the
    // turn, and shown with it.
    if (!(error instanceof ApiProblem || error instanceof TypeError)) {
      return;
    }
    reported.current = error;
    const failure = { error, at: Date.now() };
    if (!keptNothing(error)) {
      say(failure);
      return;
    }
    // The server refused the question, and kept nothing of it: the conversation, read next,
    // is as it was before, and has the question back in the box. The refusal is said in the
    // draw that shows so, and not before it, beside a question that stands on the page as
    // one that was sent, and an empty box (ADR 0021, revision of 2026-12-30). What the page
    // notes of it, it notes now: that the question's files are the page's again when they
    // come back (`resync`), also at a usage limit, and which of them the server no longer
    // has, which is said to be gone then.
    unsaid.current = failure;
    if (sent.current !== null) {
      sent.current = {
        ...sent.current,
        refused: true,
        ...(error instanceof ApiProblem &&
          error.status === 404 &&
          typeof error.problem.document_id === "string" && {
            gone: error.problem.document_id,
          }),
      };
    }
    // A question refused because its model can't answer: the models as the page last read
    // them may say otherwise, and they are read again at once, so that the notice of a
    // model that isn't ready, and the reads that look until it is, follow the API's word.
    // It is the 503 that names the model's status; no other does.
    if (
      error instanceof ApiProblem &&
      error.status === 503 &&
      typeof error.problem.model_status === "string"
    ) {
      readModels();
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
    onFinish: ({ message, messages: shown, isAbort, isError }) => {
      // A refusal that came once the request had been asked to be given up: taken as one
      // the library reports is, before the conversation is read.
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
          // What was being read, which alone is stopped: its turn, which a join knows from
          // its start, and the answer carries from its stream's first event on. The join's
          // first: until that event the library still holds the answer of the reading
          // before, with that one's turn. Without one, the question whose answer was asked
          // for: the last there is.
          const turn = trying.current?.turn ?? turnOf(message)?.id;
          const question = shown.findLast((each) => each.role === "user")?.id;
          void findOut({
            stop:
              // Refused, with nothing kept: the server began no turn for this request, so
              // nothing of this page's is there to stop. A turn that is being written for
              // the same question by then is another window's, as where "Try again" was
              // refused because that one was running.
              refusal !== null && keptNothing(refusal)
                ? false
                : turn !== undefined
                  ? { turn }
                  : question !== undefined && { question },
          });
        } else {
          // No read follows, by which a refusal would be said.
          sayRefusal();
        }
      } else if (isError) {
        void findOut({ stop: false });
      } else if (turnOf(message)?.status === "stopped") {
        // Read to its end, and stopped, which this page's own Stop never is: somebody else
        // stopped it, in another window. By Stop, or by deleting the conversation, which
        // stops the answer first and then leaves nothing to read. The stream says the same
        // of both, so the server is asked, once (ADR 0022, revision "a conversation that is
        // gone says so"). The question is held on to until it says that it has it.
        void findOut({ stop: false });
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
   * the page has already as the server says it isn't drawn again (`keepUnchanged`). From
   * the first message that is another one than the page's, told by its id, what is new
   * comes in steps: a first part in the draw that shows it, and the rest below it, as a
   * stored conversation's messages below a place do (`changedFrom`). Which message that is
   * goes by the messages the library holds now, and not by a render's: whoever calls this
   * waited for the server first. */
  const showStored = useCallback(
    (conversation: Conversation) => {
      const left = openIn(conversation);
      const read = fromStored(conversation.messages);
      const count = read.length;
      setMessages((shown) => {
        // This is no updater of React's, which may run twice and must change nothing else:
        // the library calls it once, here and now, with the messages it holds.
        const at = forkOf(shown, read);
        if (at < Math.max(shown.length, count)) {
          setRun((now) => changedFrom(now, { at, count }));
        }
        return keepUnchanged(shown, read);
      });
      setOpen(left);
      setJoin((tried) => joinFor(left?.turn ?? null, tried));
      setExists(true);
    },
    [setMessages],
  );

  const refreshUsage = usage.refresh;
  /** Ask the server what it has of this conversation, and show that. With `stop`, what the
   * person pressed Stop for, that answer is stopped first where it is still being written,
   * and no other: by the time the server is heard, that one may be over, and another one
   * asked for, as in another window. So at the first read as at a try, though it is the try
   * that may come long after the press.
   * An answer that is being written after all that is read along with, unless that
   * was tried already. Says whether one is being written, or nothing when the server
   * couldn't be asked, or its answer came too late to matter.
   *
   * With `around`, what the reader pressed to have this asked (`showVersion`), that
   * element stays where it was in the window, as it does when the version it leads to is
   * shown: an answer the server wrote to its end meanwhile would otherwise take a reader
   * who was at the end along to its own. Without it, or where it goes, a message that
   * takes the place of one the page showed stands where that one stood: so after an edit
   * that the server refused the reader is at the edited question, however much followed
   * it. But a reader who was at the end is at it still where that message is in the window
   * then too, whole, with all that follows it.
   *
   * `heard` is called where what is read is shown, for what is to change in that very
   * draw (`findOut`). A refusal that waits to be said is said in that draw (`unsaid`), and
   * a read that shows nothing lets it go: its own failure is what is said then.
   *
   * Where the server has no such conversation, the page empties. If it had it, that was
   * deleted, and the draw says so (`DELETED`), in the place of a refusal that waited.
   *
   * With `uncounted`, the page wasn't reading the answer it asks about: where that is
   * over, what it cost and where its conversation stands in the list were not read since,
   * and are read then, once.
   *
   * Where the first read finds no server, the page owes it, and makes it again by itself
   * (`Owed`, and the effect that tries, below). `signal` is a try's: given up, it asks and
   * changes nothing more. A try that finds no server either says nothing new. One that is
   * heard takes the notice of the read that failed away, and that notice alone, and the
   * usage and the list, whose reads failed with that one, are read again, once. */
  const resync = useCallback(
    async ({
      stop,
      around,
      heard,
      uncounted = false,
      signal,
    }: {
      stop: StopFor | false;
      around?: Element;
      heard?: () => void;
      uncounted?: boolean;
      signal?: AbortSignal;
    }): Promise<boolean | undefined> => {
      const action = actions.current;
      // Whether what the server says now is about an earlier state: the reader did
      // something since, or the try was given up, as when its conversation left the page.
      const late = () => action !== actions.current || signal?.aborted === true;
      let conversation: Conversation | null;
      try {
        conversation = await readConversation(id, signal);
      } catch (error) {
        const unreachable = isUnreachable(error);
        if (late()) {
          // What the reader did since asks the server itself, and says whether it can be
          // reached: this read isn't owed any more, and says nothing of that.
          if (!unreachable && signal === undefined) {
            setProblem(error);
          }
          return undefined;
        }
        if (unreachable) {
          unsettled.current = true;
          const owes = latest.current?.owed ?? null;
          // Drawn at once, so that a button that was pressed is asked for as it is now:
          // no version can be gone to while the page owes a read.
          flushSync(() => {
            dropRefusal();
            if (owes === null) {
              setProblem(error);
              setOwed({ stop, failure: error, failed: 0 });
            } else {
              setOwed({ ...owes, failed: owes.failed + 1 });
            }
          });
          return undefined;
        }
        dropRefusal();
        setProblem(error);
        setOwed(null);
        return undefined;
      }
      // A try that was given up stops nothing either.
      if (signal !== undefined && late()) {
        return undefined;
      }
      const writing = conversation?.unanswered;
      let counted = false;
      if (
        stop !== false &&
        conversation !== null &&
        writing?.status === "running" &&
        pressedFor(stop, conversation)
      ) {
        try {
          // The API answers once the stop is recorded: what the conversation says
          // after that is how the answer ended, and what was kept of it.
          await cancelTurn(id, writing.id);
          conversation = await readConversation(id, signal);
          // A stopped answer is counted for what its model read and wrote, and is the
          // conversation's newest message now.
          refreshUsage();
          onActivity();
          counted = true;
        } catch (error) {
          if (signal !== undefined && late()) {
            return undefined;
          }
          // It couldn't be stopped, so it is written on. The page says both: what
          // went wrong, and below, that an answer is still on its way.
          setProblem(error);
        }
      }
      if (late()) {
        return undefined;
      }
      const last = sent.current;
      sent.current = null;
      // The server has said how the conversation stands.
      unsettled.current = false;
      heard?.();
      const owes = latest.current?.owed ?? null;
      if (owes !== null) {
        setOwed(null);
        setProblem((now: unknown) => (now === owes.failure ? null : now));
      }
      const goesOn = conversation?.unanswered?.status === "running";
      const unread = !counted && (owes !== null || (uncounted && !goesOn));
      if (unread) {
        refreshUsage();
      }
      // A conversation that the server had, and has no longer, is gone from the list too,
      // whose row for it would stand beside a page that says that it was deleted: nothing
      // else reads the list where a press on a version found that out, and where an answer's
      // end did, the list was read before the delete was done.
      if (unread || (conversation === null && had.current)) {
        onActivity();
      }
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
        // Its files come back whatever the box holds, before any attached since: left
        // out, each would hold a place of the plan's number for an hour. Where the server
        // wasn't heard to refuse the question, it may store it yet, after this read: the
        // files are shown all the same, and the page deletes none of them from then on.
        giveBack(last.files, last.gone, last.refused);
        // But for one that was taken off that very question: it is taken off the box as
        // "Remove" does it, in the draw in which the others are back, and so it is no row,
        // and is deleted where it is the page's to delete.
        for (const file of last.files) {
          if (idsOf([file]).some((its) => without.includes(its))) {
            remove(file.key);
          }
        }
      };
      const read = conversation;
      // The conversation as read, what the box holds for it, its files among it, and what is
      // said above the box of the request that this read follows, in one draw: a draw of the
      // messages alone would end the edit of a question that didn't arrive before it is said
      // what that edit goes on as, and what stays in its place below would be put there
      // before the box, and the notice above it, have their height.
      const show = () => {
        back();
        if (read === null && had.current) {
          had.current = false;
          setExists(false);
          dropRefusal();
          setProblem(DELETED);
        } else {
          sayRefusal();
        }
        if (read === null) {
          // The conversation is gone, and with it whatever of it was still to be drawn
          // or shown. A question asked now is the first message of a new one, at the
          // place in the list where a step was held back: it must be shown as it comes.
          setMessages([]);
          setOpen(null);
          setRun((now) => ({
            ...now,
            drawn: now.steps.map(() => true),
            from: 0,
            to: now.steps.length,
            beyond: null,
            count: 0,
          }));
        } else {
          showStored(read);
        }
      };
      // Where the page shows a message and the read has another one in its place, as the
      // question that a refused edit didn't take the place of, that one is to stand where
      // the page's stood in the window. Or a reader who was at the end stays there, where
      // that has it in the window too (`orEnd`).
      const shown = latest.current?.messages ?? [];
      const at = forkOf(shown, read?.messages ?? []);
      const instead = read?.messages[at]?.id;
      const left = shown[at]?.id;
      const replaced =
        instead === undefined || left === undefined
          ? null
          : messageShown(content.current, left);
      // One task, before the browser paints, as when a version is shown. What was pressed
      // is what stays, unless it goes with the message it stood under.
      const pressed = around === undefined ? null : holding(around);
      const stood = replaced === null ? null : holding(replaced);
      const keyboardWasOn = !keyboardLost();
      flushSync(show);
      if (pressed !== null && around?.isConnected === true) {
        changedAround(pressed, around);
      } else if (stood !== null && instead !== undefined) {
        changedAround(stood, messageShown(content.current, instead), {
          orEnd: true,
        });
      } else if (pressed !== null) {
        changedAround(pressed, null);
      }
      // The notice of the read that failed went by itself, and may have taken the button
      // that the keyboard was on with it.
      if (owes !== null && keyboardWasOn && keyboardLost()) {
        box.current?.focus({ preventScroll: true });
      }
      return goesOn;
    },
    [
      id,
      setMessages,
      showStored,
      refreshUsage,
      onActivity,
      writeBox,
      giveBack,
      remove,
      sayRefusal,
      dropRefusal,
      holding,
      changedAround,
      content,
    ],
  );

  /** Ask the server how the turn stands whose reading ended in any way but well, or as one
   * that somebody else stopped, and show that (`resync`), and keep the page unsure of it
   * until then: until the draw that shows what was read, in which what waits for the
   * server's word is there too, as the files of a question that got no answer are in the box
   * (below); or until the read is over, where nothing of it is shown, and then for as long
   * as the page owes that read (`Owed`). Done once the read is over. */
  function findOut(how: {
    stop: StopFor | false;
    uncounted?: boolean;
  }): Promise<unknown> {
    unsettled.current = true;
    setUnsure((reads) => reads + 1);
    let waits = true;
    const heard = () => {
      if (waits) {
        waits = false;
        setUnsure((reads) => reads - 1);
      }
    };
    return resync({ ...how, heard }).finally(heard);
  }

  /** The reader does something that asks the server anew. What the server says about an
   * earlier state is dropped from now on (`actions`), and a read of that state that found
   * no server isn't owed any more. Nor is a refusal said that waited for such a read. */
  function act(): void {
    actions.current++;
    setOwed(null);
    dropRefusal();
  }

  /** Stop the answer that the page only looks for (`elsewhere`), that of `turn`, by its id:
   * the server is asked how it stands, and it is stopped where it is still being written, as
   * after a Stop of an answer that the page reads (`findOut`). The library reads nothing
   * then, and has no part in this: its `stop` isn't called, nor is a note left for the end
   * of its reading (`stopping`), which would stop the next answer when its conversation is
   * merely left. A look or a try under way gives way to it, and the looking goes on once it
   * is over, whatever came of it (below). A second press asks nothing more, while the first
   * is under way or the page owes the read it was for. */
  function stopUnread(turn: string): void {
    if (stoppingUnread || (owed !== null && owed.stop !== false)) {
      return;
    }
    setStoppingUnread(true);
    act();
    // What this press asks says anew whether the server can be reached.
    if (owed !== null && problem === owed.failure) {
      setProblem(null);
    }
    void findOut({ stop: { turn }, uncounted: true }).finally(() => {
      setStoppingUnread(false);
    });
  }

  /** Say why the server couldn't do what it was asked of a message of this conversation:
   * `error`, as the page's problem. Where the message is gone, or the conversation is, what
   * there is of it is read first, and shown with that. Whether it was said: not where the
   * conversation couldn't be read either, which `resync` says, and not where the reader did
   * something meanwhile. */
  const sayWhyNot = useCallback(
    async (error: unknown): Promise<boolean> => {
      if (
        error instanceof ApiProblem &&
        error.status === 404 &&
        (await resync({ stop: false })) === undefined
      ) {
        return false;
      }
      // Drawn at once, with what was read, so that a button that was pressed is asked for
      // as it is now. But where the read has said that all of it is gone, that stands.
      flushSync(() => {
        setProblem((now: unknown) => (now === DELETED ? now : error));
      });
      return true;
    },
    [resync],
  );

  /** Ask the server to show the branch of `version`, a message by its id, and hand back the
   * conversation as it says it then, for the page to show. Where it can't, the page says
   * why (`sayWhyNot`), with what there is of the conversation where that message, or all of
   * it, is gone, and `null` is handed back once that is drawn. Nothing where there is
   * nothing to do with its answer, a refusal too: what the reader did since, a question sent
   * or another try, comes first, or the conversation couldn't be read either. */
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
        return (await sayWhyNot(error)) ? null : undefined;
      }
      // What the reader did since comes first: a question sent, or another try.
      return action === actions.current ? conversation : undefined;
    },
    [id, sayWhyNot],
  );

  // A press on "Good answer" or "Bad answer" under an answer (`Feedback`): the server is
  // asked to keep that, or, where the button was pressed already, to let it go, and the
  // answer says what the server then keeps, nothing before that. Under one answer, one
  // request at a time. It asks nothing anew of the conversation (`act`), and holds nothing
  // back: another answer may be arriving meanwhile, which the library writes into the
  // messages it holds then, those this changed among them.
  const giveFeedback = useCallback<GiveFeedback>(
    (answer, rating, pressed) => {
      if (beingRated.current.has(answer)) {
        return;
      }
      beingRated.current.add(answer);
      const action = actions.current;
      const ask = async () => {
        let kept: Rating | null;
        try {
          kept = await rateAnswer(id, answer, rating);
        } catch (error) {
          // The reader has gone on: by something that asks the server itself, or elsewhere,
          // and the conversation has left the page, its box with it.
          const left = box.current === null;
          if (left || action !== actions.current) {
            return;
          }
          // While an answer is being written, the conversation isn't read for this, whatever
          // the refusal: what is read has no arriving answer, which would leave the page,
          // and be read along with a second time. Nor while the page asks already how the
          // conversation stands, or owes that read. Where it was deleted, what is under way
          // finds that out: a delete stops the answer first.
          if (latest.current?.canShowVersion !== true) {
            // Where the page owes a read, since it found no server, and this found none
            // either, the notice of that read stands, or is there again where it was
            // dismissed: the page keeps trying, and a try that is heard takes that notice
            // away and no other. Said as this press's own, the words would have the reader
            // do what the page does, and would stay once a server answers.
            const owes = latest.current?.owed ?? null;
            const said =
              owes !== null && isUnreachable(error) ? owes.failure : error;
            unkept.current = said === error ? error : null;
            setProblem((now: unknown) => (now === DELETED ? now : said));
            return;
          }
          if (await sayWhyNot(error)) {
            unkept.current = error;
          }
          // The button may have gone with its answer, and the keyboard with it.
          if (
            action === actions.current &&
            !pressed.isConnected &&
            keyboardLost()
          ) {
            box.current?.focus();
          }
          return;
        }
        // What the press before this one failed with is said no longer, where it is what
        // stands above the box still: the server keeps what was asked of it now. Its
        // "Dismiss" goes with it, and the keyboard goes on the box where it was on that.
        const failed = unkept.current;
        unkept.current = null;
        if (failed === null) {
          setMessages((shown) => withFeedback(shown, answer, kept));
          return;
        }
        const keyboardWasOn = !keyboardLost();
        flushSync(() => {
          setProblem((now: unknown) => (now === failed ? null : now));
          setMessages((shown) => withFeedback(shown, answer, kept));
        });
        if (keyboardWasOn && keyboardLost()) {
          box.current?.focus();
        }
      };
      void ask().finally(() => {
        beingRated.current.delete(answer);
      });
    },
    [id, setMessages, sayWhyNot],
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
      // Where the button can no longer be pressed, disabled or gone, the keyboard goes from
      // where the press left it on the box. Not where the reader did something since.
      const keyboardFromButton = () => {
        if (
          action === actions.current &&
          keyboardIsOurs() &&
          (!pressed.isConnected || pressed.disabled)
        ) {
          box.current?.focus();
        }
      };
      const show = async () => {
        // The page is still to hear how the conversation stands: the read that asks, after
        // a turn whose reading ended in any way but well, was refused, or was dropped for
        // what the reader did meanwhile. It is made first, while the server still shows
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
            // Being written, or owed since it found no server: the buttons are disabled
            // once that is drawn.
            keyboardFromButton();
            return;
          }
          // The turn is over, and ended without this page reading it: what it cost, and
          // where its conversation stands in the list, were not read since either.
          refreshUsage();
          onActivity();
        }
        const conversation = await branchOf(version);
        if (conversation === null || conversation === undefined) {
          keyboardFromButton();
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
    // Whether the step the end is in is still held back below what is shown, as the page is
    // at the press. That step is the one of the last message, or the last one for a message
    // that follows them all: the one after it may hold nothing, where a branch ends just
    // before it, and what is shown is never nothing.
    const heldBack = stepOf(steps, then.length - 1) >= to;
    flushSync(() => {
      if (then !== messages) {
        setMessages(then);
      }
      setRun((now) => {
        const end = stepOf(now.steps, then.length - 1);
        return {
          ...now,
          // The steps after it hold nothing now. They are shown as it is, so that what is
          // shown reaches the end, and drawn, so that whatever comes there is there at
          // once: a question, and its answer.
          drawn: withStepsFrom(now.drawn, end),
          // The one place where `from` goes back down the conversation, to an end that was
          // held back below: the reader's decision, which an update decided before it, and
          // applied after it, leaves be. To an end that wasn't, it goes only up, where
          // that is above what is shown: in this draw, where the hook that fills the
          // window would get there too, a step and a draw at a time (`showAbove`).
          from: heldBack ? end : Math.min(now.from, end),
          to: now.steps.length,
          // What is held back after the last step, of a branch that begins there and is
          // still coming in, is drawn at once: only the steps can be passed over, and
          // brought in above later.
          beyond: null,
          count: then.length,
        };
      });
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
    // wrote nothing, or has an answer after it with nothing to read: the new one follows
    // the newest of its other answers, once the page has it.
    const answered = otherAnswers(messages, open?.earlier ?? []).at(-1);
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
    act();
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
    act();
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
   * unless it was asked for within the last minute, or a usage limit keeps the question
   * from being sent: a question written in less than about four minutes finds it loaded
   * (ADR 0026). */
  function aboutToAsk() {
    fetchRenderer();
    warmUp(holder, model, limitBlocks(usage.reached, model?.id ?? null));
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
    act();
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
      had.current = true;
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
  // alone, nor while the page is still to hear whether one is, by a read that is under way
  // or that it owes. The server would take the request all the same, and show the answer's
  // own branch again once it is stored: the page would change under its reader twice.
  const canShowVersion =
    !answering && !joining && !elsewhere && unsure === 0 && owed === null;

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
    const attempt = { turn: asked.turn, read: false };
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

  // Not while a Stop asks the server the same, nor while the page owes a read, which asks it
  // by its own waits: once that is over, the page looks on, also where nothing of it was
  // shown, as where the server refused it. Nor once the session has ended.
  const looks =
    elsewhere && !stoppingUnread && owed === null && !isSessionEnd(problem);
  useEffect(() => {
    if (!looks) {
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
  }, [looks, open, resync, refreshUsage, onActivity]);

  // The read that the page owes is made again: once its wait is over, and at once when the
  // window is seen again or the browser says that it is online again. A page that isn't
  // seen makes no try: a wait that is over by then leaves its try to the window's return.
  // One try at a time, whatever asks for it. One that finds no server either is owed anew,
  // with the next wait (`resync`). Once the read isn't owed any more, or its conversation
  // left the page, nothing of this is left: no timer, no listener, and a try under way is
  // given up.
  const tryOwed = useEffectEvent((read: Owed, signal: AbortSignal) => {
    void resync({ stop: read.stop, signal });
  });
  useEffect(() => {
    if (owed === null) {
      return;
    }
    const giveUp = new AbortController();
    let tried = false;
    const tryNow = () => {
      if (!tried && document.visibilityState !== "hidden") {
        tried = true;
        clearTimeout(timer);
        tryOwed(owed, giveUp.signal);
      }
    };
    const timer = setTimeout(
      tryNow,
      TRIED_AGAIN_MS[owed.failed] ?? TRIED_AGAIN_MS.at(-1),
    );
    document.addEventListener("visibilitychange", tryNow);
    window.addEventListener("online", tryNow);
    return () => {
      giveUp.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", tryNow);
      window.removeEventListener("online", tryNow);
    };
  }, [owed]);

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
  // just sent, nor while a read that says how its turn stands is under way, or is owed. Once
  // such a read was refused, the page goes by the question it has, whatever the server has of
  // it. Nor is it asked while the box's question waits to follow an answer (`following`).
  const inPlaceOf = earlierQuestion(messages, {
    edited: edit?.question,
    known: canShowVersion && !following,
    answers: otherAnswers(messages, open?.earlier ?? []),
  });
  const rows = boxRows(
    inPlaceOf,
    edit === null ? "unanswered" : "edited",
    off,
    attaching.rows,
  );
  // How many of them are that question's, which count among the ten, and where a screen reader
  // is told which row a file is.
  attaching.standAfter(rows.length - attaching.rows.length);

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
  // The wait of the refusal that is the problem on the page, if it is one with a wait. A
  // wait whose refusal another problem, or none, has taken the place of is no longer
  // said, and its end changes nothing.
  const waiting = wait !== null && wait.of === problem ? wait : null;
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
      messages,
      owed,
      canShowVersion,
    };
    // The server has the conversation where it said so, or where an answer came, as for its
    // address (above), and from then on: an answer leaves the page again where another one
    // is asked for under it, or where its question's edit is sent, and until the next one
    // begins the conversation is the server's all the same.
    drafted.current = {
      of: { id, exists: drafted.current.of.exists || exists || answered },
      edit,
      off,
      // What the page counts down now, and nothing that was dismissed, has ended, or had
      // another problem take its place.
      wait:
        waiting === null
          ? null
          : { model: waiting.model, until: waiting.until },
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
  // after it lets it go, at the latest when that answer's reading ends. Where that answer
  // has nothing to read, the control of its versions leads to the others, and not the
  // notice. As the ways between versions are, the way back is there whether or not a
  // question can be asked: it asks no model.
  const earlier = open?.earlier ?? [];
  const newest = canShowVersion ? earlier.at(-1) : undefined;
  // The models whose titles the page has: the list once it is read, and until then the
  // stored conversation's own read of them, as the answers' lines have them.
  const titles: readonly ModelTitle[] | null = models ?? storedTitles;
  // The title of the model a refusal for now refused, whichever answers now: nothing
  // when the page has no model of its id.
  const refusedTitle =
    waiting === null
      ? null
      : (titles?.find((one) => one.id === waiting.model)?.title ?? null);

  /** Take away what is said above the box, at its "Dismiss". The button goes with its
   * notice: the keyboard goes on the box, where a refused question waits. */
  function dismiss() {
    setProblem(null);
    box.current?.focus();
  }

  /** The wait that is counted down is over, and its notice goes by itself, with the
   * button that the keyboard may have been on. */
  function waitIsOver(hadKeyboard: boolean) {
    setProblem((current: unknown) =>
      current === waiting?.of ? null : current,
    );
    if (hadKeyboard) {
      box.current?.focus();
    }
  }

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
                    {answeredWhere(model, models ?? [])}
                  </p>
                )}
              </div>
            )}
            {/* What a press on the controls under the messages does, or nothing while no
                version can be shown: read by them alone (versions.tsx), so that no
                message's words are drawn again when an answer begins or ends. The edit
                under way, read by the buttons that begin one alone (edit.tsx). And what a
                press on the buttons that say an answer was good or bad does, read by them
                alone (feedback.tsx). */}
            <ShowsVersion value={canShowVersion ? showVersion : null}>
              <Edits value={edits}>
                <GivesFeedback value={giveFeedback}>
                  {steps.map((start, step) => {
                    const its = messages.slice(
                      start,
                      steps[step + 1] ?? stepped,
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
                            found={message.id === opening.found}
                          />
                        ))}
                        {/* The step's last element from its first render, never displayed,
                            as the log's own is (below): a question can come to stand in a
                            step, after an edit or once a shorter branch is shown, and it,
                            its answer and what is said of that come before this. Without it
                            the message before them stopped being the last in its parent. */}
                        <div hidden />
                      </div>
                    );
                  })}
                  {/* What came after the messages that the steps hold is drawn after the
                      last of them, once that is shown: an answer that arrives meanwhile is
                      read along with, and waits for the steps to reach it. All of it, but
                      while a branch that begins there still comes in: then as much as is
                      drawn of that by now. */}
                  {to === steps.length &&
                    messages
                      .slice(
                        stepped,
                        beyond === null ? undefined : stepped + beyond,
                      )
                      .map((message, index) => (
                        <Message
                          key={message.id}
                          message={message}
                          writing={
                            answering && stepped + index === messages.length - 1
                          }
                          found={message.id === opening.found}
                        />
                      ))}
                </GivesFeedback>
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
                // No row of buttons where there is no button, as at the end of a context
                // window that another try would meet again: an empty one still took a row
                // of the notice, and left 8 px too many under its words.
                actions={
                  again || newest !== undefined ? (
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
                  ) : undefined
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
          onClick={(event) => {
            // Once the end is reached the button is hidden, and the keyboard with it, which
            // a press puts on it, from the box too: it goes on the box, where the next
            // question is written. But not at a finger's press: on a phone the box may
            // bring up the keyboard on the screen, over what the reader went to read. A
            // press by a key is a click that counts none (`detail`).
            if (event.detail === 0 || !pointerIsCoarse()) {
              box.current?.focus({ preventScroll: true });
            }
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
          waiting.model === null ? (
            <TooManyMessages
              until={waiting.until}
              onDismiss={dismiss}
              onOver={waitIsOver}
            />
          ) : (
            <RefusedForNow
              until={waiting.until}
              title={refusedTitle}
              // Another model can be chosen where the picker is on the page.
              choice={picker !== null}
              onDismiss={dismiss}
              onOver={waitIsOver}
            />
          )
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
                  <NoticeButton onClick={dismiss}>Dismiss</NoticeButton>
                )
              }
            >
              {owed !== null && problem === owed.failure
                ? KEEPS_TRYING
                : explain(problem)}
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
            boxRef={box}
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
                // With a line where a system's own colours take its ground
                // (app/globals.css).
                <code className="rounded bg-current/10 px-1.5 py-0.5 forced-colors:border">
                  {unready.command}
                </code>
              )}
            </p>
            <p>
              <a
                href={SETUP_GUIDE}
                target="_blank"
                rel="noreferrer"
                // 24 px high to press, 2 over its line and 2 under it, from the empty
                // room there.
                className="-my-0.5 inline-block py-0.5 underline"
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
              if (elsewhere) {
                stopUnread(unread.id);
                return;
              }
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
            // Stop is there too while the page only looks for the answer. Not while it asks
            // to read along with it (`joining`): that is a round trip, and Stop comes with
            // the reading.
            answering={answering || elsewhere}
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
              choose: attaching.choose,
              remove: takeOff,
            }}
          />
          {/* Under the box, and not in its row, which a narrow window leaves no room
              in: one line, one line high from the first render, with a figure or
              without. How full the model's window is, in the room the switch for tools
              leaves it, which goes by its own room; and at the line's right end that
              switch, while the model that answers can be asked for tools, which never
              gives way, and says why it is off as far as the line has room (a container
              query on the line). Nothing else on the page moves when it comes or goes. */}
          <div className="@container flex h-4 items-center gap-3">
            <div className="min-w-0 flex-1">
              <ContextMeter
                fill={contextFill(messages, open?.turn ?? null, model)}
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
