// What an answer took, in words: how fast its model wrote, how long its first word
// took, what it cost, and which model wrote it, where a reader could take it for
// another's, with why the model asked didn't. The server counts the tokens and the
// credits, notes the moments, names the model and says why; the page takes one count from
// another and one moment from another, divides, and words the numbers, and adds up nothing
// (ADR 0015, revisions "an answer says what it took" and "how fast a model wrote is
// counted from its first piece on"; ADR 0028, revisions "a turn says which model answered,
// and the page says so", "the line under a stand-in's answer says whose price it was" and
// "a turn says why its model didn't answer, and the page says so from the stand-in's first
// piece on"; ADR 0032, revisions "an answer says which model wrote it, where there is a
// choice" and "a conversation's read names the models on offer, and an answer's line names
// its model from the first draw", from which `ModelTitle` comes; ADR 0071, of an answer
// whose model called the chat's tools).
import type { ModelTitle, Turn } from "@/lib/api/client";
import { timeTaken } from "@/lib/time";

/** The shortest time of writing over which a rate is said, in milliseconds, whoever
 * timed it. By the clock, a server that sends a whole answer in one piece would
 * otherwise be said to write thousands of tokens a second. And a server's own time is
 * no better over a few tokens: Ollama times the tokens it wrote from the first to the
 * last, so two tokens are timed over one gap, and a model that writes 38 a second is
 * said to have written 77. */
export const SHORTEST_WRITING_MS = 250;

/** Whole numbers, grouped as English groups them: "1,234". */
export const WHOLE = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });

/** The model whose answer a turn holds, and whose its figures are: the one its record
 * names (`answered_by`), the model asked or one asked in its place (ADR 0028). A turn
 * recorded before the record named one is taken for the asked model's, `model`. The
 * tokens a turn counted are that model's own count, which another model would count
 * otherwise (`contextFill` in `./context`). */
export function answeredBy(turn: Turn): string {
  return turn.answered_by ?? turn.model;
}

/** Whether a model asked in the place of the one the turn asked wrote its answer. Never
 * for a turn whose record names no model that answered. */
export function answeredInPlace(turn: Turn): boolean {
  return answeredBy(turn) !== turn.model;
}

/** What a turn took, as the words to show under its answer, in this order: how fast
 * its model wrote, how long its first word took, what it cost, and, last, which model
 * wrote it (`writtenBy`). That one waits for `models`, the models on offer by their ids
 * and titles, `null` while the page has none: the list of models once it is read, and
 * until then a stored conversation's own read of them. Last, so that nothing else in
 * the list moves if it comes later. Only the figures its record holds and that can be
 * right. `called` says whether the answer holds a call of one of the chat's tools, whose
 * turn may have asked its model several times (`rateOf`).
 *
 * What it cost says whose price that was where another model wrote the answer and it
 * cost credits: the asked model's, as the API counts a question whoever answers it, which
 * may be more or less than what the one that answered costs. By the record alone: of a
 * turn that cost nothing, or whose record has no credits, no price is said.
 *
 * Of a turn that is still being written, the last item alone, and only where a model
 * asked in another's place is writing it (`whileWritten`). */
export function figuresOf(
  turn: Turn,
  models: readonly ModelTitle[] | null,
  called = false,
): string[] {
  if (turn.status === "running") {
    return whileWritten(turn, models);
  }
  const figures: string[] = [];
  const rate = rateOf(turn, called);
  const tenths = rate === null ? 0 : Math.round(rate * 10) / 10;
  // A rate under 0.05 would say "0.0" of a model that wrote: that is no figure.
  if (rate !== null && tenths > 0) {
    const said = tenths < 10 ? tenths.toFixed(1) : WHOLE.format(rate);
    figures.push(`${said} tokens a second`);
  }
  const firstWord = firstWordOf(turn);
  if (firstWord !== null) {
    figures.push(`first word after ${timeTaken(firstWord)}`);
  }
  const { credits } = turn;
  if (credits !== null && credits >= 0) {
    const cost = `${WHOLE.format(credits)} ${credits === 1 ? "credit" : "credits"}`;
    figures.push(
      credits > 0 && answeredInPlace(turn)
        ? `${cost} at the asked model's price`
        : cost,
    );
  }
  const writer = models === null ? null : writtenBy(turn, models);
  if (writer !== null) {
    figures.push(writer);
  }
  return figures;
}

/** What is said of an answer while it arrives, whatever its turn's record says by then
 * of its end: that a model asked in another's place writes it, and why (`writtenBy`), the
 * very words the line ends with once the rest of it is there (`figuresOf`), so that they
 * stay as they are then. Nothing of any other answer, nor before the page has the
 * `models`' titles. */
export function whileWritten(
  turn: Turn,
  models: readonly ModelTitle[] | null,
): string[] {
  const writer =
    models !== null && answeredInPlace(turn) ? writtenBy(turn, models) : null;
  return writer === null ? [] : [writer];
}

/** Why the model asked didn't write the answer, in words that follow its name, by what the
 * turn's record says (`passed_over`): what kept the question from it, and, from
 * `model_unavailable` on, how it failed before its first word. In the past: the answer is
 * written, and that model may be back. A provider's refusal for its limit that is met when
 * the model is tried is a server too busy, as a failed turn says it, and a limit that was
 * known before is said as one. */
const WHY_NOT: Record<string, string> = {
  unreachable: "which couldn't be reached",
  missing: "which its server didn't have",
  room: "which had no room for this conversation",
  limit: "which was at its provider's limit",
  failing: "which kept failing",
  model_unavailable: "which couldn't be reached, or was too busy",
  model_missing: "which its server didn't have",
  model_refused: "whose server refused the request",
  model_too_slow: "which took too long to begin",
  answer_interrupted: "whose answer broke off before its first word",
  context_overflow: "which had no room for this conversation",
  model_error: "whose server failed",
};

/** Which model wrote a turn's answer, in words, wherever a reader could take it for
 * another's: "answered by" the model that wrote it, and "in place of" the one asked
 * when that wasn't the one that wrote it, each by its title among `models`, or by its
 * name in the record when they no longer have it. And there, why the one asked didn't
 * (`WHY_NOT`): nothing of it where the record doesn't say, as of a turn recorded before it
 * did, or says it by a code this page doesn't know.
 *
 * Nothing is said of the asked model's own answer where it is the one model on offer: there
 * it would say the same under each such answer, what the empty conversation says already.
 * Nor of a turn whose record names no model that wrote it, however many are on offer: one
 * given up on may hold a stand-in's words, so such a turn isn't taken for the asked model's
 * here, as `answeredBy` takes it. */
function writtenBy(turn: Turn, models: readonly ModelTitle[]): string | null {
  const writer = turn.answered_by;
  if (writer === null) {
    return null;
  }
  const titled = (id: string) =>
    models.find((model) => model.id === id)?.title ?? id;
  if (writer !== turn.model) {
    const inPlace = `answered by ${titled(writer)} in place of ${titled(turn.model)}`;
    const why = WHY_NOT[turn.passed_over ?? ""];
    return why === undefined ? inPlace : `${inPlace}, ${why}`;
  }
  const [only, ...others] = models;
  return others.length === 0 && only?.id === writer
    ? null
    : `answered by ${titled(writer)}`;
}

/** How many tokens a second the model wrote: all of them over the time its server says
 * it took to write, or else, by Actio's clock, those it wrote after its first piece over
 * the time from the first word to the end (`writingOf`). None over less than
 * `SHORTEST_WRITING_MS`, and none where nothing was written in that time.
 *
 * Of an answer that `called` a tool, by its server's time alone. Its turn's record is
 * its last request's, `output_tokens` among it, and by the clock the time from the
 * first word to the end is the whole turn's, its tools' runs and its other requests
 * among it: the rate would be too low, by as much as they took (ADR 0071). */
function rateOf(turn: Turn, called: boolean): number | null {
  const tokens = turn.output_tokens;
  if (tokens === null || tokens <= 0) {
    return null;
  }
  const writing = writingOf(turn, tokens, called);
  if (
    writing === null ||
    writing.ms < SHORTEST_WRITING_MS ||
    writing.tokens <= 0
  ) {
    return null;
  }
  return (writing.tokens * 1000) / writing.ms;
}

/** What the model wrote of its `tokens`, and in how many milliseconds, if that can be
 * told. By its server's own time to write, which comes first: all of them. Or else by
 * Actio's clock, from the first word to the end: those written after the first piece,
 * all of them less what its server had counted by then (`first_word_tokens`), which a
 * server that thinks unseen before it sends anything has written already. Where the
 * record has no such count, all of them, as of a server that counts at the end alone,
 * whose tokens come as it writes them. Nothing where that count can't be right: more
 * than all the tokens, or less than none. Nothing by the clock for an answer that
 * `called` a tool (`rateOf`). */
function writingOf(
  turn: Turn,
  tokens: number,
  called: boolean,
): { tokens: number; ms: number } | null {
  if (turn.generation_ms !== null && turn.generation_ms > 0) {
    return { tokens, ms: turn.generation_ms };
  }
  if (called) {
    return null;
  }
  const first = firstWordAt(turn);
  const end = moment(turn.finished_at);
  const before = turn.first_word_tokens ?? 0;
  if (first === null || end === null || before < 0 || before > tokens) {
    return null;
  }
  return { tokens: tokens - before, ms: end - first };
}

/** How long the first word took, in milliseconds: from the question to the first piece
 * of the answer. */
function firstWordOf(turn: Turn): number | null {
  const first = firstWordAt(turn);
  const asked = moment(turn.started_at);
  return first === null || asked === null ? null : first - asked;
}

/** When the first word came, where the record can place it: not before the question,
 * and not after the end. A moment that can't be right is taken for none, and so is
 * whatever would be counted from it. */
function firstWordAt(turn: Turn): number | null {
  const first = moment(turn.first_word_at);
  const asked = moment(turn.started_at);
  const end = moment(turn.finished_at);
  if (first === null || asked === null || first < asked) {
    return null;
  }
  return end !== null && first > end ? null : first;
}

/** A moment the API wrote, in milliseconds since 1970: nothing when there is none, or
 * none that can be read. */
function moment(written: string | null): number | null {
  if (written === null) {
    return null;
  }
  const ms = Date.parse(written);
  return Number.isFinite(ms) ? ms : null;
}
