import { memo, useId } from "react";

/** What the switch's hint says while it can be turned: what the model may then do. The
 * page doesn't know whether this installation has a search, which the list of models
 * doesn't say. */
export const TOOLS_HINT =
  "Lets the model read web pages, look at the time, and search the web where this installation has a search.";

/** Why the switch shows off in a conversation with documents: the API offers a turn
 * shown passages of them no tools (ADR 0068), and the page asks for none then. */
export const NO_TOOLS_WITH_DOCUMENTS =
  "Tools aren't used in a conversation with documents: its answers are written from the documents.";

/** How the box and its own words look while the switch can't be turned. */
const DIMMED = "opacity-50";

/** The switch for the chat's tools, "Use tools" (ADR 0072): in the line under the box,
 * at its right end, beside how full the model's window is, and never in the box's row,
 * which a narrow window leaves no room in. Small and muted as the line is, and as wide as
 * its words: it never wraps, and never gives way. What a finger presses is the label, 24
 * px high at the least in a line of 16: it reaches 4 px over the line and 4 under it, into
 * the empty room there, and nothing moves for it. `Chat` places it while the model that
 * answers can be asked for tools, and holds what it is set to, this browser's own.
 *
 * While the conversation has documents (`withDocuments`) it shows off whatever it is
 * set to, and turning it changes nothing: it is dimmed, and says why, as its description,
 * in its hint, and in three words after its own, for whoever has no pointer to bring the
 * hint up. Those are for sight alone: its name stays "Use tools", and its description says
 * the whole sentence. And they are for reading, so they aren't dimmed: the box and its own
 * two words are, each by itself, and the three after them have the line's colour whole. At
 * half of it they had 2.0 to 1 against the page in the light, where words are held to 4.5.
 * They are there while the line under the box, which `Chat` draws, is
 * 17rem wide at the least (a container query on it), so that a narrower one leaves the
 * meter beside the switch its room. It stays where the keyboard can reach it,
 * `aria-disabled` and never `disabled`, so that a screen reader's user lands on it and
 * hears why. What it is set to is kept for a conversation without documents.
 *
 * Memoized on plain values: `Chat` is drawn at each piece of an answer that arrives, and
 * nothing here changes then. */
export const ToolsSwitch = memo(function ToolsSwitch({
  on,
  set,
  withDocuments,
}: {
  /** What the switch is set to, as this browser keeps it. */
  on: boolean;
  /** Set it, and keep that: one function for as long as the page holds it. */
  set: (on: boolean) => void;
  /** Whether the conversation has documents (`hasDocuments`). */
  withDocuments: boolean;
}) {
  const why = useId();
  return (
    <div className="flex shrink-0 text-xs text-muted-foreground">
      <label
        title={withDocuments ? NO_TOOLS_WITH_DOCUMENTS : TOOLS_HINT}
        className={`flex min-h-6 items-center gap-1.5 whitespace-nowrap select-none ${withDocuments ? "cursor-not-allowed" : "cursor-pointer"}`}
      >
        <input
          type="checkbox"
          checked={on && !withDocuments}
          aria-disabled={withDocuments ? true : undefined}
          aria-describedby={withDocuments ? why : undefined}
          onChange={(event) => {
            // Off while there are documents: a press changes nothing, and nothing is
            // kept of it. The box stays as it was drawn, unchecked.
            if (!withDocuments) {
              set(event.target.checked);
            }
          }}
          className={`size-3.5 accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${withDocuments ? DIMMED : ""}`}
        />
        <span>
          <span className={withDocuments ? DIMMED : undefined}>Use tools</span>
          {withDocuments && (
            <span aria-hidden="true" className="hidden @[17rem]:inline">
              {" · not with files"}
            </span>
          )}
        </span>
      </label>
      {/* What the description says, apart from the label, whose words are the switch's
          name. Never shown: the hint says it to a pointer. */}
      <span id={why} hidden>
        {NO_TOOLS_WITH_DOCUMENTS}
      </span>
    </div>
  );
});
