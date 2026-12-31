// The few pictures on buttons. Drawn here, as lines on a 16 by 16 grid in the colour
// of the text around them. A picture says nothing to a screen reader: the button it
// is on carries a label.
import type { ReactNode } from "react";

function Icon({
  children,
  filled = false,
  turned = false,
}: {
  children: ReactNode;
  /** Whether what the lines enclose is filled with their colour. */
  filled?: boolean;
  /** Whether it is turned upside down. */
  turned?: boolean;
}) {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className={turned ? "size-4 shrink-0 rotate-180" : "size-4 shrink-0"}
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {children}
    </svg>
  );
}

/** A window with a panel at its side: the list of conversations. */
export function PanelIcon() {
  return (
    <Icon>
      <rect x="1.75" y="2.75" width="12.5" height="10.5" rx="2" />
      <path d="M6 2.75v10.5" />
    </Icon>
  );
}

/** A plus: something new. */
export function PlusIcon() {
  return (
    <Icon>
      <path d="M8 3v10M3 8h10" />
    </Icon>
  );
}

/** A head and shoulders: the account. */
export function PersonIcon() {
  return (
    <Icon>
      <circle cx="8" cy="5.5" r="2.75" />
      <path d="M2.75 13.5c.6-2.6 2.6-4 5.25-4s4.65 1.4 5.25 4" />
    </Icon>
  );
}

/** A pencil: rename. */
export function PencilIcon() {
  return (
    <Icon>
      <path d="M2.75 13.25l.75-3L10.5 3.25l2.25 2.25-7 7z" />
      <path d="M9 4.75L11.25 7" />
    </Icon>
  );
}

/** A cross: empty a box. */
export function CrossIcon() {
  return (
    <Icon>
      <path d="M4 4l8 8M12 4l-8 8" />
    </Icon>
  );
}

/** A tick: the one chosen. */
export function CheckIcon() {
  return (
    <Icon>
      <path d="M3.25 8.5l3 3 6.5-7" />
    </Icon>
  );
}

/** A point upwards: what opens above, or closes upwards. */
export function ChevronUpIcon() {
  return (
    <Icon>
      <path d="M4.5 10l3.5-3.5 3.5 3.5" />
    </Icon>
  );
}

/** A point downwards: what opens below. */
export function ChevronDownIcon() {
  return (
    <Icon>
      <path d="M4.5 6l3.5 3.5 3.5-3.5" />
    </Icon>
  );
}

/** A paper clip, standing: files attached. One wire, down, round, up, round, down,
 * round and up again. */
export function PaperclipIcon() {
  return (
    <Icon>
      <path d="M6.75 5.25v5a1.5 1.5 0 0 0 3 0V4a2.5 2.5 0 0 0-5 0v7a3.5 3.5 0 0 0 7 0V5.5" />
    </Icon>
  );
}

/** A thumb, with the hand it is on and its cuff: up, or the same turned down. What is
 * said of an answer, and filled where it is said. */
export function ThumbIcon({
  down = false,
  filled = false,
}: {
  down?: boolean;
  filled?: boolean;
}) {
  return (
    <Icon filled={filled} turned={down}>
      <path d="M5 7v6.25M2.25 7H5l2.35-4.7a1.6 1.6 0 0 1 1.65 1.6V6.25h3.4a1.35 1.35 0 0 1 1.3 1.7l-1.15 4.3a1.35 1.35 0 0 1-1.3 1H2.25z" />
    </Icon>
  );
}

/** A bin: delete. */
export function BinIcon() {
  return (
    <Icon>
      <path d="M2.75 4.5h10.5" />
      <path d="M6.25 4.5V2.75h3.5V4.5" />
      <path d="M4.25 4.5l.5 8.75h6.5l.5-8.75" />
    </Icon>
  );
}
