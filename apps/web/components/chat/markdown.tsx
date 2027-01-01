"use client";

import { createMathPlugin } from "@streamdown/math";
import { useMemo } from "react";
import { harden } from "rehype-harden";
import {
  defaultRehypePlugins,
  defaultRemarkPlugins,
  Streamdown,
} from "streamdown";
import type {
  DiagramPlugin,
  MermaidErrorComponentProps,
  StreamdownProps,
} from "streamdown";

import { code } from "@/lib/chat/code-colours";
import { withoutLinks } from "@/lib/chat/drawings";
import {
  dollars,
  htmlAsWritten,
  passageNumbers,
  setEscapedDollarsAside,
  taskBoxes,
} from "@/lib/chat/markdown";
import { useDarkScheme } from "@/lib/scheme";

import "katex/dist/katex.min.css";

type Plugins = NonNullable<StreamdownProps["rehypePlugins"]>;

/** One of the library's own plugins. An upgrade that renames one must fail here, and
 * not leave an answer unchecked. */
function builtIn(plugins: Record<string, Plugins[number]>, name: string) {
  const plugin = plugins[name];
  if (plugin === undefined) {
    throw new Error(`Streamdown has no "${name}" plugin any more.`);
  }
  return plugin;
}

// What an answer may make the browser do (ADR 0016). A model's words are not to be
// trusted: they can come from a page it read, or a file someone gave it.
//
// - No HTML. The library's "raw" plugin is left out, so a tag is shown as text.
// - A link opens only after the reader has seen its address, and only to the web or
//   to an email address.
// - No picture is shown: fetching one tells whoever owns its address what the
//   address says, and an address can be written to carry what was said here.
// - A diagram's source is Mermaid's to read, and none of this looks into it. What
//   keeps a diagram from fetching is the policy the page was sent with
//   (next.config.ts), and before it what Mermaid is told (`DRAWN_ONLY`, below).
// - A diagram holds no link, which would lead to an address with nothing asked first:
//   of what Mermaid drew, the page is given neither the links nor the function that
//   binds clicks (`diagrams`, below).
const CLEANING = builtIn(defaultRehypePlugins, "sanitize");
const HARDENING: Plugins[number] = [
  harden,
  {
    allowedLinkPrefixes: ["*"],
    allowedProtocols: [],
    allowedImagePrefixes: [],
    allowDataImages: false,
    blockedLinkClass: "text-muted-foreground",
    blockedImageClass:
      "inline-block rounded bg-muted px-2 py-0.5 text-sm text-muted-foreground",
  },
];
// And the box of a task list is given its name between the two (`taskBoxes`, ADR 0103):
// after the cleaning, which would take it away, with nothing loosened for it.
const SAFE: Plugins = [CLEANING, taskBoxes, HARDENING];

/** What an answer may do, with each number of a passage its model was shown, written in
 * its words as `[3]`, a button that leads to that passage under the answer (ADR 0064):
 * the page's own plugin between the cleaning, which would take the button's role and
 * attributes away, and `harden`, which keeps the last word. Nothing else is loosened. `numbers` are the
 * passages' numbers joined by commas, as `Markdown` keeps them; with none, `SAFE`
 * itself, so that an answer whose model was shown none is drawn as before. */
function safeWith(numbers: string): Plugins {
  if (numbers === "") {
    return SAFE;
  }
  return [
    CLEANING,
    taskBoxes,
    [passageNumbers, { numbers: numbers.split(",").map(Number) }],
    HARDENING,
  ];
}

const NO_PASSAGES: readonly number[] = [];

const READ: Plugins = [
  ...Object.values(defaultRemarkPlugins),
  htmlAsWritten,
  dollars,
];

/** The attributes KaTeX writes a formula with, as `$$…$$` in a diagram's label: without
 * them "n choose k" is the fraction n/k. None of them holds an address. */
const OF_FORMULAS = [
  "accent",
  "accentunder",
  "columnalign",
  "columnlines",
  "columnspacing",
  "depth",
  "display",
  "displaystyle",
  "fence",
  "height",
  "largeop",
  "linethickness",
  "lspace",
  "mathbackground",
  "mathcolor",
  "mathsize",
  "mathvariant",
  "maxsize",
  "minsize",
  "notation",
  "rowlines",
  "rowspacing",
  "rspace",
  "scriptlevel",
  "separator",
  "stretchy",
  "voffset",
  "width",
];

/** What Mermaid is told beside the theme, so that a diagram asks for nothing (ADR 0016).
 * The page's policy stops whatever it would ask of another site (next.config.ts); this
 * keeps most of it from being asked.
 *
 * - A label's HTML keeps its tags, and no attribute but a formula's: a picture's
 *   address is one. Mermaid's strict mode leaves them in. HTML labels off would do too, but then
 *   Mermaid draws a mindmap's round node with its words outside of it.
 * - `secure` names settings a diagram's source can't change, beside the ones Mermaid
 *   names itself: those it writes into the drawing's styles as they are.
 *
 * No setting keeps every link out of a drawing: `diagrams`, below, takes them out. */
const DRAWN_ONLY = {
  dompurifyConfig: { ALLOWED_ATTR: OF_FORMULAS, FORBID_TAGS: ["style"] },
  secure: ["themeCSS", "themeVariables", "fontFamily", "altFontFamily"],
};

/** What Mermaid gives of a diagram it drew, as far as this file looks at it.
 * `bindFunctions` has a click on the drawing do what the diagram says, whose types the
 * library's plugin leaves out. */
interface Drawn {
  svg: string;
  bindFunctions?: unknown;
}

/** The drawing asked for before this one, once it was drawn or had failed: the next
 * one waits for it, whichever theme either is drawn in.
 *
 * Mermaid keeps one configuration for the whole page, and being told its settings makes
 * that anew. A diagram may keep something of its own there for as long as it is drawn,
 * as a swimlane keeps the name of its layout: told again in the middle of that, for
 * another diagram that came into view, Mermaid laid the swimlane out by one layout's
 * rules, drew its edges by another's, and threw. Mermaid draws one diagram at a time
 * by itself; this has it told one at a time too (ADR 0016, revision "one diagram is
 * told and drawn at a time"). */
let before: Promise<unknown> = Promise.resolve();

/** Draws diagrams, in light or dark colours. The library that does it is large, so it
 * is fetched when the first diagram is drawn.
 *
 * What `render` gives is all that the library puts on the page of a drawing, or into a
 * file downloaded from it. So the links are taken out of it there (ADR 0016), and
 * `bindFunctions` is left out, by which a click on a gantt chart's task would open its
 * address: the library calls it nowhere today, and a later version might. */
function diagrams(theme: "default" | "dark"): DiagramPlugin {
  return {
    name: "mermaid",
    type: "diagram",
    language: "mermaid",
    getMermaid: () => ({
      initialize: () => undefined,
      render: (id, source) => {
        const drawing = before.then(async () => {
          const { mermaid } = await import("@streamdown/mermaid");
          const drawn: Drawn = await mermaid
            .getMermaid({ ...DRAWN_ONLY, theme })
            .render(id, source);
          const given = { ...drawn, svg: withoutLinks(drawn.svg) };
          delete given.bindFunctions;
          return given;
        });
        // One that failed is shown as written, and holds up none after it.
        before = drawing.catch(() => undefined);
        return drawing;
      },
    }),
  };
}

// Models write a formula between single dollar signs. `dollars` keeps money out.
const math = createMathPlugin({ singleDollarTextMath: true });
const LIGHT = { code, math, mermaid: diagrams("default") };
const DARK = { code, math, mermaid: diagrams("dark") };

// A link that is still arriving is shown as its words, not as a link to nowhere.
const HALF_ARRIVED = { linkMode: "text-only" } as const;

const DIAGRAMS = { errorComponent: NoDiagram };

/** A model's words, shown as the markdown they are written in: headings, lists,
 * tables, code, formulas and diagrams. */
export default function Markdown({
  text,
  writing,
  passages = NO_PASSAGES,
  className,
}: {
  text: string;
  /** Whether the text is still arriving. Its last piece may then be half of
   * something, and is shown as what it is becoming. */
  writing: boolean;
  /** The numbers of the passages its model was shown, as the turn's record has them,
   * each of which is a button where the words name it (ADR 0064): none for a thought,
   * for an answer still arriving, and for one whose model was shown none. An answer that
   * arrived is given them in a draw of their own, after the one in which it ends
   * (`Answer` in message.tsx). */
  passages?: readonly number[];
  className?: string;
}) {
  const dark = useDarkScheme();
  const read = useMemo(() => setEscapedDollarsAside(text), [text]);
  // The same list for the same numbers, draw after draw: at each of its draws the
  // library works out again every block of an answer that was handed another list.
  const numbers = passages.join(",");
  const rehypePlugins = useMemo(() => safeWith(numbers), [numbers]);
  return (
    <Streamdown
      className={className}
      isAnimating={writing}
      plugins={dark ? DARK : LIGHT}
      rehypePlugins={rehypePlugins}
      // Another list alone draws nothing: the library draws again when its text,
      // `isAnimating`, its `plugins` or an attribute of this kind changed, and never
      // looks at the list (read in Streamdown 2.7.1, its component's own comparison).
      // An answer's numbers come with none of the others changed, whenever it arrived on
      // the page: in a draw of their own after the one in which it ends, its text whole
      // and `isAnimating` off by then (`Answer` in message.tsx), and for a stopped or
      // cut-off answer once the read that follows says its turn ended, its text the
      // same. So the numbers are said here too, which draws it again with them.
      data-numbers={numbers === "" ? undefined : numbers}
      remarkPlugins={READ}
      remend={HALF_ARRIVED}
      mermaid={DIAGRAMS}
      lineNumbers={false}
      codeBlockMaxHeight={0}
      tableMaxHeight={0}
    >
      {read}
    </Streamdown>
  );
}

/** Stands in for a diagram that can't be drawn. Models often get a diagram's syntax
 * wrong, so this shows what they wrote. */
function NoDiagram({ chart }: MermaidErrorComponentProps) {
  return (
    <div className="space-y-2 p-4">
      <p className="text-sm text-muted-foreground">
        This diagram can&apos;t be drawn as it was written.
      </p>
      <pre className="overflow-x-auto text-sm">
        <code>{chart}</code>
      </pre>
    </div>
  );
}
