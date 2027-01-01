// Where this app reads an answer's markdown differently than the markdown library
// does. Each change comes from what models really write (ADR 0016), and each is made
// on the parsed text, so none ever touches what is inside a piece of code. And, last,
// what the page adds to an answer: a name for the box of a task list, the attributes by
// which what scrolls sideways by itself takes the keyboard (ADR 0103), a name for a formula
// in a link's words, and the button it makes of a passage's number (ADR 0064).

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

// --- What scrolls sideways by itself ------------------------------------------------

/** Makes a block of code and a table each a stop of the Tab key, where the arrow keys
 * scroll what is wider than its box (ADR 0103, revision "what scrolls sideways by itself
 * in an answer takes the keyboard"). Safari's engine makes no such box a stop by itself,
 * and Chromium none that holds something which takes the keyboard.
 *
 * The library hands these attributes on: a table's to the `<table>`, with the keyboard on
 * which the keys scroll the box around it, and a block's to the box that scrolls. A table
 * says what it is by its role, and is given no name. A box of code has neither, so it is a
 * group by the name `Code`: the page's word, whatever the block holds or its language is
 * called, since nothing a model wrote is in an attribute of these. Every one is a stop,
 * also one that fits: how wide it is, nobody knows before it is laid out.
 *
 * Code between words is in no `pre`, and gets nothing. Nor does a formula, which is code
 * until its own plugin draws it: `formulaStops`, below, is for that.
 *
 * A plugin on the parsed answer, made into elements, which runs where `taskBoxes` does, and
 * a named function, as that one is. */
export function keyboardStops() {
  return (tree: Drawn): void => {
    eachOutsideLinks(tree, (piece, parent) => {
      if (piece.tagName === "table") {
        piece.properties = { ...piece.properties, tabIndex: 0 };
      } else if (
        piece.tagName === "code" &&
        parent?.tagName === "pre" &&
        !hasClass(piece, "language-math")
      ) {
        asStop(piece, "Code");
      }
    });
  };
}

/** Makes each formula that stands alone in `tree` such a stop, by the name `Formula`: the
 * element of KaTeX's that scrolls (app/globals.css), once KaTeX has drawn it. One between
 * words scrolls nowhere, and gets nothing, and nor does one in a link's words. */
export function formulaStops(tree: Drawn): void {
  eachOutsideLinks(tree, (piece, parent) => {
    if (hasClass(piece, "katex") && hasClass(parent, "katex-display")) {
      asStop(piece, "Formula");
    }
  });
}

/** Names each formula in a link's words by the formula as it was written, `E = mc^2`, once
 * KaTeX has drawn it: an `aria-label` on its `<math>`. The library draws a link as a button,
 * whose name is made of its words, and two engines of three make nothing of what is in a
 * `<math>` there: a link that is a formula alone had no name, and one with a formula among
 * its words was called by the others (ADR 0016, revision "the dialog that shows a link's
 * address is the page's own, and a formula in a link is named").
 *
 * What was written is KaTeX's to say, in the annotation it puts beside what it drew; without
 * one the formula is left as it is. A formula outside a link gets nothing: the engines read
 * it there, and a label would take the place of what they make of it. */
export function formulaNames(piece: Drawn, inALink = false): void {
  if (inALink && piece.tagName === "math") {
    const written = asWritten(piece);
    if (written !== null) {
      piece.properties = { ...piece.properties, ariaLabel: written };
    }
    return;
  }
  for (const child of piece.children ?? []) {
    formulaNames(child, inALink || piece.tagName === "a");
  }
}

/** A formula that KaTeX drew, as it was written, or nothing where KaTeX doesn't say. */
function asWritten(piece: Drawn): string | null {
  if (
    piece.tagName === "annotation" &&
    piece.properties?.encoding === "application/x-tex"
  ) {
    return piece.children?.map(({ value }) => value ?? "").join("") ?? null;
  }
  for (const child of piece.children ?? []) {
    const written = asWritten(child);
    if (written !== null) {
      return written;
    }
  }
  return null;
}

/** Visits `piece` and all that is in it, but for what stands inside a link. The library
 * draws a link as a button, which has the keyboard for all its words: a stop inside it would
 * be a second one, on which Enter opens nothing. */
function eachOutsideLinks(
  piece: Drawn,
  visit: (piece: Drawn, parent: Drawn | null) => void,
  parent: Drawn | null = null,
): void {
  if (piece.tagName === "a") {
    return;
  }
  visit(piece, parent);
  for (const child of piece.children ?? []) {
    eachOutsideLinks(child, visit, piece);
  }
}

function asStop(piece: Drawn, name: string): void {
  piece.properties = {
    ...piece.properties,
    tabIndex: 0,
    role: "group",
    ariaLabel: name,
  };
}

function hasClass(piece: Drawn | null, name: string): boolean {
  const classes = piece?.properties?.className;
  return Array.isArray(classes) && classes.includes(name);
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
