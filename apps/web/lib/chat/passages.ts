// The passages of documents an answer's model was shown, in words: how many, in one
// sentence, and each by its number, as the answer names it, its document's name and
// where in the document it is from. All of them, as the turn's record says them, never
// picked by the answer's words: the server keeps where each came from, and the page
// words it (ADR 0059; ADR 0062).
import type { ShownPassage, Turn } from "@/lib/api/client";

/** One passage, in the page's words: what its item says, in this order. */
export interface PassageSaid {
  /** Its number as the answer writes it: "[1]". */
  number: string;
  /** Its document's name, as the record has it: the name the document had when the
   * turn began, also once it is deleted. */
  name: string;
  /** Where in its document it is from: "page 3, Tern 3 > Chain care", "page 3",
   * "Tern 3 > Chain care", or, with neither, "passage 13". */
  from: string;
}

/** What the page says of the passages a turn's model was shown: the sentence of the
 * folded line, and an item for each passage, in the record's order. */
export interface PassagesSaid {
  /** "3 passages shown to the model". */
  summary: string;
  items: PassageSaid[];
}

/** The passages a turn's model was shown, in words: nothing while the turn is still
 * being written, as of what it took (`figuresOf`), and nothing for a turn shown none. */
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
      name: passage.document_name,
      from: fromOf(passage),
    })),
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
