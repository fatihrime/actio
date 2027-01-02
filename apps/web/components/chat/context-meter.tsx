import { memo, useId } from "react";

import type { ContextFill } from "@/lib/chat/context";

/** How full the context window of the model that answers is, in this conversation: one
 * quiet line under the box where a question is written, such as "Context ▮▮▯▯ 39% full ·
 * 3,214 of 8,192 tokens", and "about 39% full" where another model counted the tokens.
 * The figure is the server's, and the words are `contextFill`'s (`lib/chat/context.ts`).
 *
 * Its place is on the page from the box's first render, one line high, and empty until
 * there is a figure. Nothing in it wraps, so when the figure comes, changes or goes,
 * nothing else on the page moves.
 *
 * How much it says goes by the room the line itself has, not by the window's width:
 * the list of conversations stands beside the chat in some windows and not in others.
 * The share is always there; the tokens from 384 px of line (`@sm`), and the words
 * about a new chat from 576 px (`@xl`). Each is more room than the longest words took
 * where they were measured, "about 100% full" of a window of a million tokens: they left
 * the bar 58 px at 384 px and all of its 96 at 576, and 29 and 76 px with letters as wide
 * as Verdana's. Should the words still not fit, the bar gives way first, down to 16 px,
 * with the words whole until then, and only then do they end in "…": they never reach
 * outside the line.
 *
 * A screen reader finds a meter named "Context", which says the share and the tokens
 * once: the words beside it repeat that, and are hidden from it. It isn't told when the
 * figure changes, which is no news: the line is in no live region. */
export function ContextMeter({ fill }: { fill: ContextFill | null }) {
  return (
    <div className="@container h-4 text-xs text-muted-foreground">
      {fill !== null && <Filled {...fill} />}
    </div>
  );
}

/** The line itself, memoized on plain values: what it says changes only when a turn
 * ends, and the page around it is drawn at each piece of an answer that arrives. */
const Filled = memo(function Filled({
  percent,
  share,
  count,
  nearlyFull,
}: ContextFill) {
  const name = useId();
  const spoken = nearlyFull
    ? `${share}: ${count}. Start a new chat soon.`
    : `${share}: ${count}`;
  return (
    <div className="flex h-full items-center gap-1.5 whitespace-nowrap">
      <span id={name} className="font-medium">
        Context
      </span>
      <div
        role="meter"
        aria-labelledby={name}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.floor(percent)}
        aria-valuetext={spoken}
        // It gives way before the words do. What the line has too little is shared out
        // between the two by their widths, each times its factor, from the first pixel
        // on, and the words end in "…" at any loss: at a factor of 100 they lost 0.19 px
        // in a window 320 px wide, with the bar at 72. So the factor is one by which
        // their part is less than the smallest length an engine lays out, 1/64 px.
        // Where a system's own colours take the place of the page's, the bar has a line
        // around it and is filled in the colour of the words, as the usage meter's bars
        // are (app/globals.css).
        className="h-1.5 w-24 min-w-4 shrink-[100000] overflow-hidden rounded-full bg-muted forced-colors:border"
      >
        <div
          className={`h-full rounded-full forced-colors:bg-foreground ${nearlyFull ? "bg-caution" : "bg-primary"}`}
          style={{ width: `${String(percent)}%` }}
        />
      </div>
      <span
        aria-hidden="true"
        className={`min-w-0 truncate ${nearlyFull ? "text-caution-foreground" : ""}`}
      >
        {share}
        <span className="hidden @sm:inline">{` · ${count}`}</span>
        {nearlyFull && (
          <span className="hidden @xl:inline"> · start a new chat soon</span>
        )}
      </span>
    </div>
  );
});
