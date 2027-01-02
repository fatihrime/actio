// How a turn ended, and what went wrong with a request, in words for a person, how long
// a refused question waits, and what a question to a model would meet now.
import { ApiProblem } from "@/lib/api/client";
import type { Model, Turn } from "@/lib/api/client";
import { timeLeftRoughly } from "@/lib/time";

import { answeredInPlace } from "./figures";

/** What the API stores for a failed turn is a code (`TurnOut.error`). These are the
 * words for each. The API has its own, which it sends while streaming; the page
 * shows these, so a turn reads the same live and after a reload. */
const FAILURES: Record<string, string> = {
  model_unavailable:
    "The model's server can't be reached, or is too busy. Try again in a moment.",
  model_missing: "The model isn't on its server.",
  context_overflow:
    "This conversation has become too long for the model. Start a new one, or ask again in fewer words.",
  model_refused: "The model's server refused the request.",
  answer_interrupted:
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
  model_too_slow: "The model took too long, and wrote no answer.",
  model_error: "The model's server failed.",
  tool_not_offered:
    "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words.",
  tool_call_failed:
    "The model tried to use a tool, and its server refused the call. Try again, or ask in other words.",
  too_many_steps:
    "The model kept using tools and didn't get to an answer. Try again, or ask in other words.",
  usage_limit:
    "You reached your usage limit while this answer was being written.",
  internal_error: "Something went wrong while the answer was being written.",
};

/** Said of a question refused because a file it brought is no longer kept. */
export const NOT_KEPT =
  "A file of this question is no longer kept: a file waits an hour for its question. Take it off, and attach it again.";

/** Whether the server was heard to refuse a question, with nothing of it kept: by its
 * rules, a 4xx, or because something it needs is away, a 503, each of which it answers
 * before it stores the question. Anything else may have come after the question was
 * stored, or before it is: no answer at all, a 500, a proxy's 502, and none within
 * `GIVEN_UP_AFTER_MS` of a Stop (`lib/chat/turns.ts`), which the server may store and
 * answer all the same (ADR 0061, "Measured"; ADR 0022, revision "a question's request
 * is given up only once the server has answered it"). */
export function keptNothing(error: unknown): boolean {
  return (
    error instanceof ApiProblem && (error.status < 500 || error.status === 503)
  );
}

/** Said after a failed turn's words when the server counted it all the same, and it
 * cost credits, as it counts a turn whose model tried to use a tool and wrote something
 * (ADR 0037, revision of 2026-12-03), and one of the chat's tools that failed so, or
 * that reached the usage limit between two of its model's requests (ADR 0068). */
const COUNTED = "What the model wrote was counted against your usage.";

/** Why a turn left no answer, or not all of one. Nothing when it went well, or is
 * still running. `answered` says whether the conversation has an answer of the turn's
 * with words in it: a turn can complete without one, when its model wrote nothing, or
 * thought and then wrote nothing. The server stores no empty answer, and the turn's
 * record alone doesn't say.
 *
 * A failed turn that the server counted all the same, which its record says by its
 * `credits`, says so after the failure's words when it cost any: by the record alone,
 * since the page adds up no credits. One counted for no credits, as of a model that
 * costs nothing, says the failure's words alone.
 *
 * Three limits can end an answer, and the server says which (ADR 0014, revision "a turn
 * says which limit its answer reached"): the end of the model's context window, which
 * the conversation and the answer filled together (`context_window`), the longest a
 * single answer may be (`length`), or the longest it may take, which its model's server
 * is given (`time_limit`, ADR 0028, revision "the longest an answer may take").
 *
 * The limit that was reached is the one of the model that answered. When that was a
 * model asked in the place of the one asked, the page says so: the model asked may
 * have more room, or be given longer (ADR 0028, revision "a turn says which model
 * answered, and the page says so"). At the end of its window too another try is offered,
 * which the model asked may answer, but where that one had no room for the conversation
 * either, which is said then, and no try (`canRetry`). A usage limit that left an answer
 * no more room is said as it is, whoever answered. */
export function outcomeOf(turn: Turn, answered: boolean): string | null {
  switch (turn.status) {
    case "failed": {
      const failure =
        FAILURES[turn.error ?? ""] ??
        "Something went wrong while the answer was being written.";
      // Counted, and for more than nothing: a model that costs nothing is counted for
      // no credits, and took nothing from the usage.
      return turn.credits !== null && turn.credits > 0
        ? `${failure} ${COUNTED}`
        : failure;
    }
    case "stopped":
      return "This answer was stopped before it was finished.";
    case "interrupted":
      // A shutdown, a process that died, or one that was silent for so long that the
      // server gave up on its turn (ADR 0022).
      return "This answer broke off: the server that was writing it was restarted, or stopped answering.";
    case "completed":
      return completedWith(turn, answered);
    case "running":
      return null;
  }
}

/** What is said of a turn that completed. */
function completedWith(turn: Turn, answered: boolean): string | null {
  if (turn.finish_reason === "context_window" && hadNoRoomEither(turn)) {
    return answered
      ? "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: the answer stops here. Start a new chat to go on."
      : "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: it wrote no answer. Start a new chat to go on.";
  }
  if (turn.finish_reason === "context_window" && answeredInPlace(turn)) {
    return answered
      ? "Another model answered in place of the one you asked, and the conversation has filled its context window: the answer stops here. Try again, or start a new chat to go on."
      : "Another model answered in place of the one you asked, and the conversation has filled its context window: it wrote no answer. Try again, or start a new chat to go on.";
  }
  if (turn.finish_reason === "context_window") {
    return answered
      ? "The conversation has filled the model's context window, and the answer stops here. Start a new chat to go on."
      : "The conversation has filled the model's context window, and the model wrote no answer. Start a new chat to go on.";
  }
  if (turn.finish_reason === "time_limit" && answeredInPlace(turn)) {
    // The time its own server is given, which the model asked may be given longer.
    if (answered) {
      return "Another model answered in place of the one you asked, and took the longest an answer of its own may take: the answer stops here.";
    }
    return turn.thinking
      ? "Another model answered in place of the one you asked, and was still thinking after the longest an answer of its own may take: it wrote no answer. Try again, or turn off “Think before answering” first."
      : "Another model answered in place of the one you asked, and took the longest an answer of its own may take: it wrote no answer.";
  }
  if (turn.finish_reason === "time_limit") {
    if (answered) {
      return "The answer took the longest a single answer may take, and stops here.";
    }
    // Its reasoning counts toward the same time, and can use it all up.
    return turn.thinking
      ? "The model was still thinking after the longest a single answer may take, and wrote no answer. Try again, or turn off “Think before answering” first."
      : "The model took the longest a single answer may take, and wrote no answer.";
  }
  if (turn.finish_reason !== "length") {
    return answered ? null : "The model gave no answer.";
  }
  // Near a usage limit an answer is given less room than the model allows (ADR 0020).
  // When it ran out of that, the limit is why it stops, whoever answered: the credits
  // were held for the model asked.
  if (turn.capped_by_usage) {
    return "This answer stops here: your usage limit left no room for more of it.";
  }
  if (answeredInPlace(turn)) {
    // Its own longest answer, which the model asked may write longer than.
    if (answered) {
      return "Another model answered in place of the one you asked, and reached the longest an answer of its own may be: the answer stops here.";
    }
    return turn.thinking
      ? "Another model answered in place of the one you asked, and was still thinking when it reached the longest an answer of its own may be: it wrote no answer. Try again, or turn off “Think before answering” first."
      : "Another model answered in place of the one you asked, and reached the longest an answer of its own may be: it wrote no answer.";
  }
  if (answered) {
    return "The answer reached the longest a single answer may be, and stops here.";
  }
  // Its reasoning counts toward the same limit, and can use it all up.
  return turn.thinking
    ? "The model was still thinking when it reached the longest a single answer may be, and wrote no answer. Try again, or turn off “Think before answering” first."
    : "The model reached the longest a single answer may be, and wrote no answer.";
}

/** Whether another model answered a turn because the one asked had no room for the
 * conversation: by Actio's guess before it was asked (`room`), or by its own server's word
 * (`context_overflow`). By the turn's record alone, never by what the list of models says
 * of that model now, which is said of the shortest question and read when the menu opens.
 * Any other reason, none, as of a turn recorded before the record said one, and a code this
 * page doesn't know say nothing of its room. */
function hadNoRoomEither(turn: Turn): boolean {
  return (
    answeredInPlace(turn) &&
    (turn.passed_over === "room" || turn.passed_over === "context_overflow")
  );
}

/** Whether another try of a turn's question can be offered, once the turn is over,
 * however it ended and whatever it left: a good answer can be asked for again as well
 * as one that broke off (ADR 0092). Not at the end of the context window: another try of
 * the same question meets it again. But for the window of a model asked in the place of
 * the one asked: the one asked may answer another try, unless it had no room for the
 * conversation itself (ADR 0028, revision "a turn says why its model didn't answer, and the
 * page says so from the stand-in's first piece on"). */
export function canRetry(turn: Turn): boolean {
  if (turn.status === "running") {
    return false;
  }
  if (turn.status === "completed" && turn.finish_reason === "context_window") {
    return answeredInPlace(turn) && !hadNoRoomEither(turn);
  }
  return true;
}

/** Said of a read of the conversation that found no server, for as long as the page tries
 * again by itself, in the place of what `explain` says of its failure: the API's words
 * for that, "Try again in a moment.", would have the reader do what the page does. */
export const KEEPS_TRYING =
  "Actio's server can't be reached. The page keeps trying, and goes on once it answers.";

/** Whether a request found no server: it got no answer at all, or one that says that the
 * server isn't answering or has failed, a 500 or more, as the proxy's own 502 and 504
 * do. */
export function isUnreachable(error: unknown): boolean {
  return !(error instanceof ApiProblem) || error.status >= 500;
}

/** Said once a read of a conversation that the server had finds none: it was deleted, in
 * another window. In the place of what a refused request said that led to that read, as of
 * a question asked there since, whose "No such conversation." says neither (ADR 0022,
 * revision "a conversation that is gone says so"). The page holds it where it holds a
 * request's error, and `explain` says it. */
export const DELETED =
  "This conversation was deleted. A question asked here starts a new one.";

/** What went wrong with a request, as far as the page can tell, or that the conversation
 * was deleted (`DELETED`). */
export function explain(error: unknown): string {
  if (error === DELETED) {
    return DELETED;
  }
  if (error instanceof ApiProblem) {
    if (error.status === 401) {
      return "Your session has ended.";
    }
    // A question that brought a file the server no longer has, which a person meets
    // when it was attached over an hour ago: the API's "No such document." says
    // neither (ADR 0061).
    if (error.status === 404 && typeof error.problem.document_id === "string") {
      return NOT_KEPT;
    }
    // The API writes `detail` for people.
    return error.message;
  }
  return "Actio's server can't be reached. Check that it is running, and your connection.";
}

/** The wait of a refused question that the page counts down (`waitOf`). */
export interface Wait {
  /** The model the question asked, by its id, where the refusal is that model's: a
   * question refused for now. Nothing where the question was one of too many messages,
   * which the pace of its account refuses, whichever model is asked. */
  model: string | null;
  /** When the wait is over, by this browser's clock. */
  until: number;
}

/** The wait that a refused question's notice counts down, if `error` is a refusal with
 * one; nothing otherwise. It is the API's 429 that says how long to wait and names no
 * window, and which of two it is, the model says:
 *
 * - it names one: a question refused for now, which no model with room for it has budget
 *   left for, by Actio's count of what its models' providers take (ADR 0030, revision of
 *   2026-11-26). The model is the one asked;
 * - it says nothing of one: too many messages in a short time (ADR 0011).
 *
 * A usage limit names a window, and too many answers at once no wait.
 *
 * `now` is the moment the refusal arrived, and the wait is counted from there, as a
 * usage limit's is (`reachedBy` in `lib/usage.ts`): this browser's clock may be wrong by
 * minutes, and the length of a wait is the same on every clock. */
export function waitOf(error: unknown, now: number): Wait | null {
  if (!(error instanceof ApiProblem) || error.status !== 429) {
    return null;
  }
  const { window: named, model } = error.problem;
  const wait = error.retryAfter;
  if (
    (named !== undefined && named !== null) ||
    (model !== undefined && typeof model !== "string") ||
    wait === undefined
  ) {
    return null;
  }
  return { model: model ?? null, until: now + wait * 1000 };
}

/** Whether an error means the session is gone, so nothing will work until a new one
 * is started. */
export function isSessionEnd(error: unknown): boolean {
  return error instanceof ApiProblem && error.status === 401;
}

/** What a model's own server says of it, in a few words, when it can't answer. */
const CANT_ANSWER = {
  missing: "Isn't downloaded yet",
  unreachable: "Can't be reached",
} as const;

/** Why the shortest question to a model isn't given to the model itself first, in a few
 * words, as the list said it, or nothing where the list says no reason. */
function passedOver(model: Model): string | null {
  switch (model.passed_over) {
    case "missing":
    case "unreachable":
      return CANT_ANSWER[model.passed_over];
    case "limit":
      // The list says for how long whenever it says this. The page believes what it is
      // given, and says no time that it isn't told.
      return model.passed_over_for === null
        ? "At its provider's limit"
        : atItsLimit(model.passed_over_for);
    case "failing":
      return "Keeps failing";
    case null:
      return null;
  }
}

/** That a model is at its provider's limit, for `seconds`, as the list said it. */
function atItsLimit(seconds: number): string {
  return `At its provider's limit for ${timeLeftRoughly(seconds * 1000)}`;
}

/** What a question to a model would meet right now, in a few words: what the menu of
 * models says under its title (`ModelPicker`), from what the list said of the shortest
 * question to it (ADR 0032, revisions "the list says what a question to a model would
 * meet now, and the menu's rows say it" and "a row says why its model isn't given its own
 * question, and a model that runs outside the installation says so"). Nothing when nothing
 * is in its way. The first of these that applies:
 *
 * - why it can't answer, when no model asked in its place can: the whole of it, with what
 *   to do about it, is `notReady`'s, which the page says once that model answers;
 * - why it can't answer, and that nothing answers in its place, and for how long: those
 *   asked in its place can, and are all at their providers' limits;
 * - that it is at its provider's limit, and for how long, as the list said it: the
 *   row is no countdown, and the list is read again each time the menu opens;
 * - that it keeps failing, when it is given its own question all the same;
 * - why it isn't given its own question, and which other model answers for now, by its
 *   title in `models`, or by its id where they have no model of that id, and that that one
 *   keeps failing, when it does: a row never says of its own model what is so of
 *   another. */
export function meetsInShort(
  model: Model,
  models: readonly Model[],
): string | null {
  if (model.status !== "ready") {
    return CANT_ANSWER[model.status];
  }
  if (model.retry_after !== null) {
    return model.passed_over === "missing" ||
      model.passed_over === "unreachable"
      ? `${CANT_ANSWER[model.passed_over]}, and nothing answers in its place for ${timeLeftRoughly(model.retry_after * 1000)}`
      : atItsLimit(model.retry_after);
  }
  const first = model.asked_first;
  if (first === null) {
    // Nobody is given the question, and nothing above says why: the list says no such
    // thing of a model, and the row says nothing of it.
    return null;
  }
  if (first === model.id) {
    return model.failing ? "Keeps failing" : null;
  }
  const title = models.find((each) => each.id === first)?.title ?? first;
  const answers = model.failing
    ? `${title} answers for now, and keeps failing`
    : `${title} answers for now`;
  const why = passedOver(model);
  return why === null ? answers : `${why}: ${answers}`;
}

/** Why a model can't answer right now, and what to do about it. Nothing when it can. */
export function notReady(
  model: Model,
): { title: string; advice: string; command: string | null } | null {
  if (model.status === "ready") {
    return null;
  }
  const local = model.provider === "ollama";
  if (model.status === "missing") {
    return {
      title: `${model.title} isn't downloaded yet.`,
      advice: local
        ? "On the machine that runs Actio, download it:"
        : `Its server doesn't offer a model called ${model.model}.`,
      command: local ? `ollama pull ${model.model}` : null,
    };
  }
  return {
    title: `${model.title} can't be reached.`,
    advice: local
      ? "Start Ollama on the machine that runs Actio. This page notices when it answers."
      : "Its server doesn't answer. This page notices when it does.",
    command: null,
  };
}
