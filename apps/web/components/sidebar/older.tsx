import { Component, createRef } from "react";
import type { RefObject } from "react";

interface Props {
  /** The rows over the button, which the older ones join. */
  rows: RefObject<HTMLUListElement | null>;
  /** Whether there are older ones to read: the button is out of sight while there are none. */
  more: boolean;
  /** Whether older ones are being read. */
  reading: boolean;
  /** Whether a press asks nothing for another reason. */
  held?: boolean;
  onShow: () => void;
}

/** The button that reads older conversations, under the list's rows and under those a
 * search found.
 *
 * While there are no older ones it is `hidden`, and never taken off the page: the rows
 * before it hold much, and would start or stop being the last thing in what scrolls (ADR
 * 0015, revision "nothing is added after an element that holds much").
 *
 * While older ones are read a press asks nothing, and the button says so and is not turned
 * off, which would take the keyboard off it. It goes out of sight with the last page, and
 * then the keyboard, if it was on it, goes on the first of the rows that page brought, or
 * on the last row where it brought none, as where they were deleted meanwhile.
 *
 * Whether the keyboard is on it is asked right before the page changes. After that it is
 * too late: Chromium has the keyboard on nothing at once, and Firefox and WebKit tell
 * nobody that it left. A class for that alone: no hook of React's runs then
 * (`getSnapshotBeforeUpdate`). */
export class OlderOnes extends Component<Props> {
  /** The button itself. What a search found reads it too: there the button goes with the
   * rows where other words find none, and the keyboard goes on the search's box
   * (`RowsThatGo` in search.tsx). */
  readonly button = createRef<HTMLButtonElement>();

  /** The rows before the change, while the keyboard is on the button. */
  override getSnapshotBeforeUpdate(): Element[] | null {
    const button = this.button.current;
    return button !== null && button === document.activeElement
      ? Array.from(this.props.rows.current?.children ?? [])
      : null;
  }

  override componentDidUpdate(
    _props: Props,
    _state: unknown,
    before: Element[] | null,
  ): void {
    if (before === null || this.props.more) {
      return;
    }
    const now = Array.from(this.props.rows.current?.children ?? []);
    const last = now.findLastIndex((row) => before.includes(row));
    (now[last + 1] ?? now[last])?.querySelector("a")?.focus();
  }

  override render() {
    const { more, reading, held = false, onShow } = this.props;
    const waits = reading || held;
    return (
      <button
        ref={this.button}
        type="button"
        hidden={!more}
        onClick={() => {
          if (!waits) {
            onShow();
          }
        }}
        aria-disabled={waits ? true : undefined}
        className="w-full rounded-lg px-3 py-2 text-left text-sm text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring aria-disabled:opacity-60"
      >
        {reading ? "Loading…" : "Show older conversations"}
      </button>
    );
  }
}
