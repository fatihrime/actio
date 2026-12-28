/** Another answer asked for, "Try again", under a conversation's last answer where the page
 * says nothing of how its turn ended (ADR 0092). Where it does, the same button stands in
 * that notice, and this isn't there: one act, one name, and never two buttons for it.
 *
 * `Chat` draws it, at the log's end, after everything the page says of the answer, the
 * control of its versions among it, and before the log's last element: never `Message`,
 * which it would draw again. Quiet, as the lines under an answer are, and brought close
 * under what stands above it as they are, by a margin of less than nothing in the log's
 * gap (`Figures` in message.tsx), its words beginning where the answer's do. It has no
 * ground of its own, so nothing here is told apart by one alone where a system's colours
 * take the place of the page's. */
export function TryAgain({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      // The log is a live region, which says what is added to it. This is no news, as the
      // control of an answer's versions isn't.
      aria-live="off"
      className="-mt-4 -ml-1.5 w-fit rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      Try again
    </button>
  );
}
