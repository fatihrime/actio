import { conditionOf, saidOf } from "@/lib/chat/attached";
import type { Row } from "@/lib/chat/attached";

/** The files the question in the box brings: first those of the question whose place it
 * takes, where it takes one's (ADR 0094), and then those attached to it, in the order they
 * were chosen. Each by its name, cut where it is long and whole in its `title`, with what
 * is becoming of it, or which question it is from, in the page's words (`saidOf`), and a
 * button that takes it off. On the page from the box's first render, and `hidden` while
 * there is none. Its rows are said to a screen reader as any list is, and change nothing
 * that is read out: what is told as it happens, a file that became ready or can't be sent,
 * or files that come along, is the box's status lines'. */
export function AttachedFiles({
  rows,
  onRemove,
}: {
  rows: readonly Row[];
  onRemove: (key: string) => void;
}) {
  return (
    <ul
      aria-label="Files attached"
      hidden={rows.length === 0}
      className="flex flex-col gap-1.5 px-1 pt-1 pb-2"
    >
      {rows.map((row) => {
        // One that will never be sent stands out as a notice does, with its line;
        // the others by a ground alone, which a line replaces where colours are forced.
        const stuck = conditionOf(row) === "stuck";
        return (
          <li
            key={row.key}
            className={`flex items-center gap-3 rounded-lg px-3 py-1.5 text-sm ${
              stuck
                ? "border border-warning-border bg-warning text-warning-foreground"
                : "bg-muted forced-colors:border"
            }`}
          >
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium" title={row.name}>
                {row.name}
              </p>
              <p className={stuck ? "" : "text-muted-foreground"}>
                {saidOf(row)}
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                onRemove(row.key);
              }}
              aria-label={`Remove ${row.name}`}
              className="shrink-0 rounded-md px-2 py-1 text-xs font-medium hover:bg-current/10 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              Remove
            </button>
          </li>
        );
      })}
    </ul>
  );
}
