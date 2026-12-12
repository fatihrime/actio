// The passages of documents an answer's model was shown, in words: how many, in one
// sentence, and each by its number, as the answer names it, its document's name and
// where in the document it is from. All of them, as the turn's record says them, never
// picked by the answer's words: the server keeps where each came from, and the page
// words it (ADR 0059; ADR 0062). And what an item opened says while its passage's text
// is read, or when it can't be (ADR 0063). And which of them the answer names, by the
// buttons the page made of their numbers in its words (ADR 0064).
import { ApiProblem } from "@/lib/api/client";
import type { ShownPassage, Turn } from "@/lib/api/client";

/** One passage, in the page's words: what its item says, in this order, and what its
 * text is read by. */
export interface PassageSaid {
  /** Its number as the answer writes it: "[1]". */
  number: string;
  /** Its number as the record has it, 1, by which a button in the answer names it, and
   * its item is found (ADR 0064). */
  passage: number;
  /** What its line says after its words: "(named in the answer)" where the answer names
   * it, and nothing where it doesn't. */
  mark: string | null;
  /** Its document's name, as the record has it: the name the document had when the
   * turn began, also once it is deleted. */
  name: string;
  /** Where in its document it is from: "page 3, Tern 3 > Chain care", "page 3",
   * "Tern 3 > Chain care", or, with neither, "passage 13". */
  from: string;
  /** Its document's id, as the record has it, also once the document is deleted: with
   * `position`, what its text is read by. */
  documentId: string;
  /** Which of its document's passages it is, from 0, as the record has it. */
  position: number;
}

/** What an item opened says in its text's place while the text is being read. */
export const READING_PASSAGE = "Reading the passage…";

/** What an item opened says when the API has no such passage: its document is gone,
 * deleted since the answer was written, and the record names it still. */
export const PASSAGE_GONE =
  "This passage can’t be read any more: its file was deleted.";

/** What an item opened says when its passage couldn't be read any other way: no answer
 * at all, a fault of the server's, or any other refusal, the session's end among them.
 * Opened again, it asks again. */
export const PASSAGE_NOT_READ =
  "This passage couldn’t be read. Close it and open it again to try once more.";

/** Why a passage's text isn't there, in the page's words, by what its read came to: the
 * API's 404, a document deleted, or anything else. */
export function whyUnread(error: unknown): string {
  return error instanceof ApiProblem && error.status === 404
    ? PASSAGE_GONE
    : PASSAGE_NOT_READ;
}

/** What the page says of the passages a turn's model was shown: the sentence of the
 * folded line, and an item for each passage, in the record's order. */
export interface PassagesSaid {
  /** "3 passages shown to the model", and "3 passages shown to the model, 2 named in
   * the answer" where the answer names some. */
  summary: string;
  items: PassageSaid[];
}

/** What an item's line says after its words where the answer names its passage. */
export const NAMED_IN_THE_ANSWER = "(named in the answer)";

/** The passages a turn's model was shown, in words: nothing while the turn is still
 * being written, as of what it took (`figuresOf`), and nothing for a turn shown none.
 * Said as if the answer named none of them: `namedInTheAnswer` marks those it names. */
export function passagesOf(turn: Turn): PassagesSaid | null {
  const { passages } = turn;
  if (turn.status === "running" || passages.length === 0) {
    return null;
  }
  const count = passages.length;
  return {
    summary: `${String(count)} ${count === 1 ? "passage" : "passages"} shown to the model`,
    items: passages.map((passage) => ({
      number: `[${String(passage.number)}]`,
      passage: passage.number,
      mark: null,
      name: passage.document_name,
      from: fromOf(passage),
      documentId: passage.document_id,
      position: passage.position,
    })),
  };
}

/** The numbers of the passages a turn's model was shown, as its record has them, which
 * the answer's words make buttons of where they name them (ADR 0064): none while the
 * turn is still being written, as its line says none, and none for a turn shown none. */
export function numbersOf(turn: Turn): number[] {
  return turn.status === "running"
    ? []
    : turn.passages.map(({ number }) => number);
}

/** The passages' words with those the answer names marked: each such item's line says
 * "(named in the answer)" after its words, and the sentence says how many, "3 passages
 * shown to the model, 2 named in the answer". `named` are the numbers the answer has a
 * button for, which the page reads from the answer itself, never from its text: a
 * number the record doesn't have names nothing. Where it names none, `said` as it is,
 * word for word. */
export function namedInTheAnswer(
  said: PassagesSaid,
  named: readonly number[],
): PassagesSaid {
  const names = new Set(named);
  const count = said.items.filter(({ passage }) => names.has(passage)).length;
  if (count === 0) {
    return said;
  }
  return {
    summary: `${said.summary}, ${String(count)} named in the answer`,
    items: said.items.map((item) =>
      names.has(item.passage) ? { ...item, mark: NAMED_IN_THE_ANSWER } : item,
    ),
  };
}

/** Where in its document a passage is from: its page and the headings above it, as the
 * record has them, each alone where the other is missing, and with neither, as in a
 * plain text without headings, which of its document's passages it is, counted from 1. */
function fromOf({ page, heading, position }: ShownPassage): string {
  const under = heading === null || heading === "" ? null : heading;
  if (page !== null && under !== null) {
    return `page ${String(page)}, ${under}`;
  }
  if (page !== null) {
    return `page ${String(page)}`;
  }
  return under ?? `passage ${String(position + 1)}`;
}
