// Where this app reads an answer's markdown differently than the markdown library
// does. Each change comes from what models really write (ADR 0016), and each is made
// on the parsed text, so none ever touches what is inside a piece of code. And, last,
// what the page adds to an answer: a name for the box of a task list (ADR 0103), and the
// button it makes of a passage's number (ADR 0064).

/** The fields of a piece of parsed markdown that hold words. */
const WORDS = [
  "value",
  "url",
  "title",
  "alt",
  "lang",
  "meta",
  "label",
  "identifier",
] as const;

/** A piece of parsed markdown, as far as this file looks at it. */
type Piece = {
  type: string;
  children?: Piece[];
  position?: { start: { offset?: number }; end: { offset?: number } };
  data?: Record<string, unknown> | undefined;
} & { [Field in (typeof WORDS)[number]]?: string | null };

/** The text that was parsed. */
interface Source {
  toString: () => string;
}

// --- HTML ---------------------------------------------------------------------------

const LINE_BREAK = /^<br\s*\/?>$/i;
const ONLY_LINE_BREAKS = /^(<br\s*\/?>\s*)+$/i;
/** The pieces that hold whole blocks, such as paragraphs, and not words. */
const HOLDS_BLOCKS = new Set([
  "root",
  "blockquote",
  "listItem",
  "footnoteDefinition",
]);

/** Shows HTML as it was written.
 *
 * HTML in an answer is never obeyed: the library turns a tag between words into text.
 * Two cases are handled here, before it does.
 *
 * - HTML that stands on its own lines becomes a block of code, so a page that a model
 *   wrote without fencing it keeps its lines.
 * - `<br>` is the one tag that is obeyed, in the two places where it can only mean
 *   space. In a table's cell it becomes a line break: a cell can't hold a new line in
 *   markdown, so models write `<br>` there. On a line of its own it becomes an empty
 *   paragraph.
 */
export function htmlAsWritten() {
  return (tree: Piece): void => {
    each(tree, (piece, parent) => {
      if (piece.type === "tableCell") {
        each(piece, (inside) => {
          if (inside.type === "html" && LINE_BREAK.test(inside.value ?? "")) {
            inside.type = "break";
            delete inside.value;
          }
        });
      } else if (
        piece.type === "html" &&
        HOLDS_BLOCKS.has(parent?.type ?? "")
      ) {
        if (ONLY_LINE_BREAKS.test(piece.value?.trim() ?? "")) {
          piece.type = "paragraph";
          piece.children = [];
          delete piece.value;
        } else {
          piece.type = "code";
          piece.lang = "html";
        }
      }
    });
  };
}

// --- Dollar signs -------------------------------------------------------------------

/** Stands for a dollar sign that was written with a backslash before it, from before
 * the text is parsed until after. Nobody types this character: it is from the part
 * of Unicode that is set aside for private use. */
const ESCAPED = "";

/** The pieces whose words are kept exactly as written, backslashes and all. */
const KEPT_AS_WRITTEN = new Set([
  "code",
  "inlineCode",
  "html",
  "math",
  "inlineMath",
]);

/** Sets the escaped dollar signs of `text` aside, so the parser can't take one for
 * the end of a formula. `dollars` puts them back.
 *
 * Asked what two coffees cost, a model writes `$4 \times 2 = \$8$`. The parser knows
 * no escapes inside a formula, and ends this one at the second dollar sign.
 */
export function setEscapedDollarsAside(text: string): string {
  // A backslash before a backslash is an escaped backslash, and says nothing about
  // what follows the pair.
  return text.replace(/\\(\\|\$)/g, (pair, second) =>
    second === "$" ? ESCAPED : pair,
  );
}

/** Reads dollar signs as people mean them. For text that went through
 * `setEscapedDollarsAside`.
 *
 * Models write a formula between single dollar signs, so that is read as a formula.
 * But "$5 and $10" is money. The rule that tells them apart is pandoc's: a formula
 * has no space just inside its dollar signs, and no digit right after the last one.
 * Anything else between two dollar signs goes back to being text.
 *
 * A formula between double dollar signs is meant to stand on its own line. Models
 * write it in two ways the markdown parser reads otherwise:
 *
 * - in the middle of a line, or as a line of its own with both pairs of dollar signs
 *   on it. The parser takes that for a formula between words;
 * - begun on the line of its opening dollar signs. The parser takes the rest of that
 *   line for a label, as after the marks that open a block of code, and drops it. A
 *   formula that is still arriving, or was cut off, looks like this too: without this
 *   it would show as nothing.
 */
export function dollars() {
  return (tree: Piece, file: Source): void => {
    const source = file.toString();
    each(tree, (piece) => {
      putEscapedDollarsBack(piece);
      if (piece.type === "math") {
        const formula = [piece.meta, piece.value].filter(Boolean).join("\n");
        piece.value = formula;
        piece.meta = null;
        piece.data = onItsOwnLines(formula);
      } else if (piece.type === "inlineMath") {
        const start = piece.position?.start.offset ?? 0;
        const end = piece.position?.end.offset ?? 0;
        const written = source.slice(start, end);
        const signs = /^\$+/.exec(written)?.[0].length ?? 0;
        const inside = written.slice(signs, written.length - signs);
        if (signs >= 2) {
          piece.data = onItsOwnLines(piece.value ?? "");
        } else if (/^\s|\s$/.test(inside) || /\d/.test(source.charAt(end))) {
          piece.type = "text";
          piece.value = written.replaceAll(ESCAPED, "$");
          delete piece.data;
        } else {
          piece.data = betweenWords(piece.value ?? "");
        }
      }
    });
  };
}

function putEscapedDollarsBack(piece: Piece): void {
  for (const field of WORDS) {
    const words = piece[field];
    if (typeof words === "string" && words.includes(ESCAPED)) {
      // Where words are kept as written, the backslash is one of them. Anywhere
      // else it only said that the dollar sign is a dollar sign.
      const asWritten = field === "value" && KEPT_AS_WRITTEN.has(piece.type);
      piece[field] = words.replaceAll(ESCAPED, asWritten ? "\\$" : "$");
    }
  }
}

// What the parser hands the formula renderer: code, marked as a formula. A formula on
// its own lines is in a `pre`, and the renderer sets it apart from the text around.

function betweenWords(formula: string): Record<string, unknown> {
  return {
    hName: "code",
    hProperties: { className: ["language-math", "math-inline"] },
    hChildren: [{ type: "text", value: formula }],
  };
}

function onItsOwnLines(formula: string): Record<string, unknown> {
  return {
    hName: "pre",
    hChildren: [
      {
        type: "element",
        tagName: "code",
        properties: { className: ["language-math", "math-display"] },
        children: [{ type: "text", value: formula }],
      },
    ],
  };
}

function each(
  piece: Piece,
  visit: (piece: Piece, parent: Piece | null) => void,
  parent: Piece | null = null,
): void {
  visit(piece, parent);
  for (const child of piece.children ?? []) {
    each(child, visit, piece);
  }
}

// --- The page's own additions ---------------------------------------------------------

/** A piece of what an answer is drawn as, once its markdown is parsed and made into the
 * page's elements, as far as this file looks at it: the root, an element or a piece of
 * text. */
interface Drawn {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: Drawn[];
}

/** What the box of a task list is called, for a screen reader: whether it is, the box's
 * own state says. */
const DONE = "Done";

/** Names the box of each item of a task list, `- [ ] oil the chain`. The parser puts the
 * box before the item's words and ties the two by nothing, so the box had no name
 * (ADR 0103). Every box has the one name, in the page's words: the item's own are read
 * after it all the same, and would be read twice, and nothing a model wrote is in an
 * attribute.
 *
 * A box to tick in an answer is a task list's, wherever it stands: the parser makes no
 * other, and a model's HTML is shown as it was written, never made into elements. So
 * each one that is there is named, and nothing is asked of what is around it: what told
 * another kind apart, no answer could reach and no test could hold.
 *
 * A plugin on the parsed answer, made into elements, which `components/chat/markdown.tsx`
 * runs where it runs `passageNumbers`, below: after the library's cleaning, which would
 * take the name away again, and before `harden`. A named function, as that one is. */
export function taskBoxes() {
  return (tree: Drawn): void => {
    nameBoxes(tree);
  };
}

/** Name the boxes in `parent`. */
function nameBoxes(parent: Drawn): void {
  for (const child of parent.children ?? []) {
    if (child.tagName === "input" && child.properties?.type === "checkbox") {
      child.properties.ariaLabel = DONE;
    } else {
      nameBoxes(child);
    }
  }
}

// --- A passage's number -------------------------------------------------------------

/** A passage's number as models write it: a bracket, `[` or `【`, one or more numbers of
 * one or two digits, separated by a comma with any white space around it, and the
 * bracket of the same kind that closes it. `[3]`, `【3】`, `[2, 5]`. Nothing else: no
 * range, no `[^1]`, no space just inside a bracket. */
const NUMBERED =
  /\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]|【(\d{1,2}(?:\s*,\s*\d{1,2})*)】/g;
const DIGITS = /\d{1,2}/g;

/** The elements inside which nothing is read: a link's words, code between words or in
 * a block, and a formula, which is code until the formulas' own plugin draws it. */
const NOT_READ = new Set(["a", "code", "pre"]);

/** How a passage's number looks: as the words around it, underlined as a link of the
 * answer is, the pointer of a control, and the keyboard shown as the page's other
 * controls show it. Nothing that takes room: no padding, border, margin or weight, so
 * that the text is laid out as it was as plain text, which it replaces at the answer's
 * end. */
const LOOK = [
  "cursor-pointer",
  "rounded-sm",
  "underline",
  "focus-visible:outline-2",
  "focus-visible:outline-offset-2",
  "focus-visible:outline-ring",
];

/** Makes each number of a passage the answer's model was shown, as it is written in the
 * answer's words, a button that leads to that passage under the answer (ADR 0064).
 * `numbers` are those the turn's record has: any other stays text, as `[9]` under a turn
 * shown six.
 *
 * A plugin of the page's own on the parsed answer, made into elements, which
 * `components/chat/markdown.tsx` runs after the library's cleaning, which would take its
 * role and attributes away, and before `harden`, which has the last word on everything.
 * Nothing is read inside a link, code or a formula.
 *
 * Each is `<span role="button" tabindex="0">`, never a `button` element, which is laid
 * out as one piece: a line broke around it elsewhere than around the plain text it
 * replaced, its full stop beginning the next line, or a bracket parted from its digit. A
 * span is laid out as the words around it, and the page hears Enter and Space on it
 * itself (`toItsPassage` in components/chat/message.tsx). Its number is in an attribute
 * of its own, `data-passage="3"`, and its name for a screen reader is `Passage 3`:
 * nothing of the model's is in an attribute but those digits. A group of one number is
 * one such span whose words are the group as written, `[3]` or `【3】`; in a group of
 * several, each number the record has is one whose words are its digits alone, and the
 * brackets, commas and spaces stay text. So the answer's text is the model's words,
 * character for character, with the numbers' elements as without.
 *
 * A named function, with plain data for its options: the library keeps the processors
 * it makes by its plugins' names and their options written as JSON. */
export function passageNumbers({ numbers }: { numbers: readonly number[] }) {
  const known = new Set(numbers);
  return (tree: Drawn): void => {
    numbered(tree, known);
  };
}

function numbered(parent: Drawn, known: ReadonlySet<number>): void {
  const { children } = parent;
  if (children === undefined) {
    return;
  }
  parent.children = children.flatMap((child) => {
    if (child.type === "text") {
      return withButtons(child, known);
    }
    if (child.type !== "element" || !NOT_READ.has(child.tagName ?? "")) {
      numbered(child, known);
    }
    return [child];
  });
}

/** A piece of text with each number of a known passage in it a button, or the piece
 * itself where it has none. */
function withButtons(piece: Drawn, known: ReadonlySet<number>): Drawn[] {
  const text = piece.value ?? "";
  const made: Drawn[] = [];
  let plain = "";
  let from = 0;
  const button = (number: number, words: string) => {
    if (plain !== "") {
      made.push({ type: "text", value: plain });
    }
    plain = "";
    made.push(passageButton(number, words));
  };
  for (const group of text.matchAll(NUMBERED)) {
    const written = group[0];
    const inside = group[1] ?? group[2] ?? "";
    plain += text.slice(from, group.index);
    from = group.index + written.length;
    if (!inside.includes(",")) {
      // One number: the group as written is its button.
      const number = Number(inside);
      if (known.has(number)) {
        button(number, written);
      } else {
        plain += written;
      }
      continue;
    }
    // Several: each number is a button of its own, and what is between them text.
    plain += written.charAt(0);
    let after = 0;
    for (const digits of inside.matchAll(DIGITS)) {
      plain += inside.slice(after, digits.index);
      after = digits.index + digits[0].length;
      const number = Number(digits[0]);
      if (known.has(number)) {
        button(number, digits[0]);
      } else {
        plain += digits[0];
      }
    }
    plain += inside.slice(after) + written.charAt(written.length - 1);
  }
  if (made.length === 0) {
    return [piece];
  }
  plain += text.slice(from);
  if (plain !== "") {
    made.push({ type: "text", value: plain });
  }
  return made;
}

function passageButton(number: number, words: string): Drawn {
  return {
    type: "element",
    tagName: "span",
    properties: {
      role: "button",
      tabIndex: 0,
      dataPassage: String(number),
      ariaLabel: `Passage ${String(number)}`,
      className: [...LOOK],
    },
    children: [{ type: "text", value: words }],
  };
}
