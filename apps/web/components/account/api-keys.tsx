"use client";

import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { Ref, SyntheticEvent } from "react";
import { flushSync } from "react-dom";

import { ChevronDownIcon, ChevronUpIcon } from "@/components/icons";
import { Notice, NoticeButton } from "@/components/notice";
import {
  KEY_NAME_MAX,
  KEY_NAME_MIN,
  keyNameProblem,
  PASSWORD_MAX,
} from "@/lib/account";
import { afterPaint } from "@/lib/after-paint";
import { ApiProblem, makeKey, revokeKey } from "@/lib/api/client";
import type { ApiKey, KeyList, RevokedKey } from "@/lib/api/client";
import { spentInWords, useApiKeys } from "@/lib/api-keys";
import { explain, isSessionEnd } from "@/lib/chat/outcomes";
import { keyboardLost } from "@/lib/keyboard";
import { onDay, useNow } from "@/lib/time";

import { Field, focusOn, PLAIN_BUTTON, SubmitButton, typed } from "./form";

/** How often the lists look at the clock: whether a key was made, used or revoked today
 * is the only thing in them that depends on it. */
const MINUTE_MS = 60_000;

/** A key that was just made: what it is called, and the whole of it, which no other
 * answer of the API will hold. */
interface Made {
  name: string;
  key: string;
}

/** What stands where the form is: nothing until the keys are read; then the key that
 * was just made, for as long as it is shown; the form, while the plan allows another
 * key; or what to do to make one. With a plan that allows none, nothing. */
type FormsPlace = "unread" | "made" | "form" | "as-many" | "more" | "nothing";

function formsPlace(read: KeyList | null, made: Made | null): FormsPlace {
  if (made !== null) {
    return "made";
  }
  if (read === null) {
    return "unread";
  }
  const { keys, at_most: atMost } = read;
  if (atMost === 0) {
    return "nothing";
  }
  if (keys.length < atMost) {
    return "form";
  }
  return keys.length === atMost ? "as-many" : "more";
}

/** What the plan allows, from what the API said. */
function allowed({ keys, at_most: atMost }: KeyList): string {
  if (atMost > 0) {
    return `Your plan allows ${String(atMost)} at once.`;
  }
  return keys.length === 0
    ? "Your plan allows none."
    : "Your plan allows none now: the keys below are refused until it does.";
}

/** What is wrong with what was typed into the form, under the box it is about. */
interface Wrong {
  name: string | null;
  password: string | null;
}

const NOTHING_WRONG: Wrong = { name: null, password: null };

/** What came of a try at making a key: whether it was made, and when it wasn't, what is
 * wrong with its name or its password, if the API refused it for that, or what the
 * plan says, under the name's box. Anything else that went wrong is said in the
 * section's notice. */
interface Tried {
  made: boolean;
  wrong: Wrong;
}

/** The id of a key's "Revoke", by which the keyboard is put on it. */
function revokeButtonId(keyId: string): string {
  return `revoke-key-${keyId}`;
}

/** The account's API keys: what its plan allows, the form that makes one with the
 * account's password, a key just made, shown whole once, the list, where each says what
 * it has spent and can be revoked, and last, behind a button, the keys the account
 * revoked (ADR 0033, revisions "an account's keys in its place on the page", "the page
 * says what each key spent, and lists the revoked keys" and "making a key asks for the
 * account's password, and the password's attempts pace it").
 *
 * What is listed is what the API said last (`lib/api-keys.ts`). After anything that may
 * have changed the keys, they are read again, and nothing is inserted, taken out or
 * sorted here. A key that was just made is held in this component's state alone, while
 * it is shown: "Done", leaving the place, the end of the session and the page put away
 * (`pagehide`) take it away.
 * Whether the revoked keys are shown is this component's state too: closed for each
 * session, and left as it is by every reading of the keys. */
export function ApiKeys({
  holder,
  email,
  onSessionEnded,
}: {
  /** What the session's data is held under (`Session.holder`). */
  holder: string | null;
  /** The account's address: whose password the form asks for, to a password manager. */
  email: string;
  /** Called when this browser's session turns out to have ended. */
  onSessionEnded: () => void;
}) {
  const keys = useApiKeys(holder);
  const { read } = keys;
  const [made, setMade] = useState<Made | null>(null);
  const [revokedShown, setRevokedShown] = useState(false);
  // What went wrong with the last making or revoking. A failure to read the keys is
  // the hook's own (`keys.error`).
  const [problem, setProblem] = useState<unknown>(null);
  const failure = problem ?? keys.error;
  const place = formsPlace(read, made);

  const heading = useRef<HTMLHeadingElement>(null);
  const form = useRef<HTMLFormElement>(null);

  // "Try again" goes with its notice once the keys are read: the keyboard, which was
  // on it, goes on the heading.
  const triedAgain = useRef(false);
  useLayoutEffect(() => {
    if (failure === null && triedAgain.current) {
      triedAgain.current = false;
      if (keyboardLost()) {
        heading.current?.focus();
      }
    }
  }, [failure]);

  // After "Done", the keyboard goes on the name's box when the form is there then, and
  // otherwise on the heading.
  const doneJustNow = useRef(false);
  useLayoutEffect(() => {
    if (made !== null || !doneJustNow.current) {
      return;
    }
    doneJustNow.current = false;
    if (form.current !== null) {
      focusOn(form.current, "name");
    } else {
      heading.current?.focus();
    }
  }, [made]);
  const done = useCallback(() => {
    doneJustNow.current = true;
    setMade(null);
  }, []);

  // A key that is shown when the page is put away goes as at "Done", whatever the
  // browser does with the page: a page kept in its back/forward cache would show the
  // key again when it comes back. It is off the page when the listener returns, before
  // the browser puts the page away: an update left to a later task may run only once
  // the page is back.
  const shown = made !== null;
  useEffect(() => {
    if (!shown) {
      return;
    }
    const putAway = () => {
      flushSync(done);
    };
    window.addEventListener("pagehide", putAway);
    return () => {
      window.removeEventListener("pagehide", putAway);
    };
  }, [shown, done]);

  // Whether the keyboard was last put on something in the form. When the form gives
  // way to a sentence, or to nothing, while it is there, as after a refusal whose
  // reading of the keys says that the plan's number is reached, the keyboard goes on
  // the heading. A key that was made puts it on the key's box instead (`MadeKey`).
  const inForm = useRef(false);
  useLayoutEffect(() => {
    if (
      (place === "as-many" || place === "more" || place === "nothing") &&
      inForm.current
    ) {
      inForm.current = false;
      if (keyboardLost()) {
        heading.current?.focus();
      }
    }
  }, [place]);

  /** Make a key called `name`, with the account's `password`. What is wrong with the
   * name or the password, when the API refused it for that, is said under its box. */
  async function make(name: string, password: string): Promise<Tried> {
    setProblem(null);
    try {
      const answer = await makeKey(name, password);
      setMade({ name: answer.name, key: answer.key });
      return { made: true, wrong: NOTHING_WRONG };
    } catch (error) {
      if (error instanceof ApiProblem && error.invalid.includes("name")) {
        return {
          made: false,
          wrong: {
            name: `Use ${String(KEY_NAME_MIN)} to ${String(KEY_NAME_MAX)} characters.`,
            password: null,
          },
        };
      }
      if (
        error instanceof ApiProblem &&
        error.status === 403 &&
        error.invalid.includes("password")
      ) {
        // The password is wrong: in the API's words, under its own box.
        return { made: false, wrong: { name: null, password: error.message } };
      }
      if (
        error instanceof ApiProblem &&
        (error.status === 403 || error.status === 409)
      ) {
        // The plan allows none, or no more: in the API's words, which name it.
        return { made: false, wrong: { name: error.message, password: null } };
      }
      setProblem(error);
      return { made: false, wrong: NOTHING_WRONG };
    } finally {
      // After every try, made or not. A refusal says that the list was out of date,
      // and an answer that never arrived may have made a key all the same, which the
      // list then shows, to be revoked.
      void keys.refresh();
    }
  }

  /** Revoke a key. Whether it is gone, by the keys read afterwards: until then its row
   * stays. */
  async function revoke(apiKey: ApiKey): Promise<boolean> {
    setProblem(null);
    // Where the keyboard goes once it is gone: the key listed after it, or else the one
    // before it, while the list still has that one; otherwise the heading.
    const listed = read?.keys ?? [];
    const at = listed.findIndex((each) => each.id === apiKey.id);
    const neighbours =
      at === -1
        ? []
        : [listed[at + 1], listed[at - 1]].flatMap((each) =>
            each === undefined ? [] : [each.id],
          );
    let failed: unknown = null;
    try {
      await revokeKey(apiKey.id);
    } catch (error) {
      // A 404 is a key revoked already, in another window: gone is what was asked for.
      if (!(error instanceof ApiProblem && error.status === 404)) {
        failed = error;
      }
    }
    // Read again whatever was answered: an answer that never arrived may have revoked
    // the key all the same.
    const after = await keys.refresh();
    const still = new Set(after?.keys.map((each) => each.id));
    if (still.has(apiKey.id)) {
      // Not revoked, or the keys couldn't be read again: the notice says which.
      setProblem(failed);
      return false;
    }
    // The key after it, unless its own question stands in its row's place just now.
    const next = neighbours.find((id) => still.has(id));
    (
      (next === undefined
        ? null
        : document.getElementById(revokeButtonId(next))) ?? heading.current
    )?.focus();
    return true;
  }

  return (
    <section
      aria-labelledby="api-keys-heading"
      className="space-y-4 border-t border-border pt-6"
      onFocus={(event) => {
        const on = event.target;
        inForm.current =
          on instanceof Node && form.current?.contains(on) === true;
      }}
    >
      {/* It takes the keyboard by the page's doing alone, and shows it where the
          browser says that the keyboard is to be shown, as a button does. */}
      <h3
        ref={heading}
        id="api-keys-heading"
        tabIndex={-1}
        className="text-lg font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      >
        API keys
      </h3>
      <p className="text-sm text-muted-foreground">
        An API key lets a program use Actio as this account.
        {read !== null && ` ${allowed(read)}`}
      </p>
      {failure !== null && (
        <Notice
          tone="warning"
          actions={
            isSessionEnd(problem) || isSessionEnd(keys.error) ? (
              <NoticeButton onClick={onSessionEnded}>
                Start a new session
              </NoticeButton>
            ) : keys.error !== null ? (
              <NoticeButton
                onClick={() => {
                  triedAgain.current = true;
                  setProblem(null);
                  void keys.refresh();
                }}
              >
                Try again
              </NoticeButton>
            ) : undefined
          }
        >
          {explain(failure)}
        </Notice>
      )}
      {place === "unread" && keys.error === null && (
        <p role="status" className="text-sm text-muted-foreground">
          Reading your keys…
        </p>
      )}
      {made !== null && <MadeKey made={made} onDone={done} />}
      {place === "form" && <MakeForm ref={form} email={email} onMake={make} />}
      {place === "as-many" && (
        <p className="text-sm">
          You have as many keys as your plan allows. Revoke one to make another.
        </p>
      )}
      {place === "more" && (
        <p className="text-sm">
          You have more keys than your plan allows. Revoke some to make another.
        </p>
      )}
      {read !== null && (
        <KeyLists
          read={read}
          revokedShown={revokedShown}
          onToggleRevoked={() => {
            setRevokedShown((shown) => !shown);
          }}
          onRevoke={revoke}
        />
      )}
    </section>
  );
}

/** The form that makes a key: its name, the account's password, and the button. The
 * password is read from its box at the sending, as the name is, and goes into the
 * request alone: never into the state. */
function MakeForm({
  ref,
  email,
  onMake,
}: {
  ref: Ref<HTMLFormElement>;
  /** The account's address, for a password manager. */
  email: string;
  /** Make a key of this name with this password, and say what came of it. */
  onMake: (name: string, password: string) => Promise<Tried>;
}) {
  const [wrong, setWrong] = useState<Wrong>(NOTHING_WRONG);
  const [busy, setBusy] = useState(false);

  async function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    const name = typed(data, "name").trim();
    // As it was typed, spaces and all: a password is never tidied.
    const password = typed(data, "password");
    const found: Wrong = {
      name: keyNameProblem(name),
      password: password === "" ? "Enter your password." : null,
    };
    setWrong(found);
    if (found.name !== null || found.password !== null) {
      // The first box that needs fixing.
      focusOn(form, found.name !== null ? "name" : "password");
      return;
    }
    setBusy(true);
    const tried = await onMake(name, password);
    // Made, the form is gone, and the key is in its place, with the keyboard.
    setBusy(false);
    setWrong(tried.wrong);
    if (!tried.made) {
      // Refused for its password, which is said under its box; or for its name, for
      // the plan, or failed for another reason, which the notice says: what was typed
      // is still in the boxes, to be changed or sent again.
      focusOn(form, tried.wrong.password !== null ? "password" : "name");
    }
  }

  return (
    <form
      ref={ref}
      noValidate
      className="space-y-4"
      onSubmit={(event: SyntheticEvent<HTMLFormElement>) => {
        event.preventDefault();
        if (!busy) {
          void submit(event.currentTarget);
        }
      }}
    >
      <Field
        label="Name"
        name="name"
        // No password's and no address's: nothing for a browser to fill in.
        autoComplete="off"
        maxLength={KEY_NAME_MAX}
        error={wrong.name}
        hint="What to call the key, so that you can tell it from your others."
      />
      {/* For a password manager: whose password this is. Nobody sees or types it. */}
      <input
        type="email"
        name="email"
        autoComplete="username"
        value={email}
        readOnly
        hidden
      />
      <Field
        label="Password"
        name="password"
        type="password"
        autoComplete="current-password"
        maxLength={PASSWORD_MAX}
        error={wrong.password}
        hint="Your account’s password. Making a key asks for it, so that a browser left logged in isn’t enough to make one."
      />
      <SubmitButton busy={busy} whileBusy="Making…">
        Make a key
      </SubmitButton>
    </form>
  );
}

/** A key that was just made, whole, in one box: the only time it is ever shown. */
function MadeKey({ made, onDone }: { made: Made; onDone: () => void }) {
  const id = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  const copyButton = useRef<HTMLButtonElement>(null);
  // What became of the last "Copy". On the page, and empty, from the first: a screen
  // reader is told what comes into it.
  const [said, setSaid] = useState("");
  // The words of a "Copy" that wait for the line to have been painted empty, called off
  // by the next press, or when the key leaves the page first. Words planned for a key
  // that left while the clipboard was still asked come to nothing by themselves: its
  // line is gone.
  const saying = useRef<() => void>(() => undefined);
  useEffect(
    () => () => {
      saying.current();
    },
    [],
  );

  // All of it selected, with the keyboard on it: so a copy by the keyboard works at
  // once, in every browser, and at an address where the page has no clipboard.
  useEffect(() => {
    selectAll(box.current);
  }, []);

  /** Say `words` in the line once the browser has painted it empty: a screen reader
   * says what comes into the line, and words that were there already, as "Copied." at a
   * second press, would come into it from nothing else. */
  function say(words: string) {
    saying.current();
    saying.current = afterPaint(() => {
      setSaid(words);
    });
  }

  async function copy() {
    // Emptied at once, at every press.
    saying.current();
    setSaid("");
    if (await copied(made.key)) {
      // Put there, not left to the click: WebKit puts the keyboard on no button that
      // is clicked.
      copyButton.current?.focus();
      say("Copied.");
      return;
    }
    selectAll(box.current);
    say(
      "It couldn’t be copied for you. It is selected: copy it with your keyboard.",
    );
  }

  return (
    <div className="space-y-2">
      <label
        htmlFor={`${id}-key`}
        className="block text-sm font-medium wrap-anywhere"
      >
        Your new key, “{made.name}”
      </label>
      {/* Two rows of a font whose letters are all as wide, broken anywhere: the 56
          characters stand in it whole, in a window 320 px wide. With letters larger
          than the browser's own they take a third row there, and the box grows to
          hold it, as high as what is in it. */}
      <textarea
        ref={box}
        id={`${id}-key`}
        value={made.key}
        readOnly
        rows={2}
        aria-describedby={`${id}-about`}
        // Nothing for the browser to check, fill in or change.
        spellCheck={false}
        autoComplete="off"
        autoCorrect="off"
        autoCapitalize="off"
        className="field-sizing-content w-full resize-none rounded-lg border border-input bg-card px-3 py-2 font-mono text-sm break-all outline-none focus:border-ring focus:ring-2 focus:ring-ring/30"
      />
      <p id={`${id}-about`} className="text-xs text-muted-foreground">
        Copy it now, and keep it as you keep a password: it isn’t shown again.
      </p>
      <div className="flex flex-wrap gap-3">
        <button
          ref={copyButton}
          type="button"
          onClick={() => void copy()}
          className={PLAIN_BUTTON}
        >
          Copy
        </button>
        <button type="button" onClick={onDone} className={PLAIN_BUTTON}>
          Done
        </button>
      </div>
      <p role="status" className="text-sm">
        {said}
      </p>
    </div>
  );
}

function selectAll(box: HTMLTextAreaElement | null): void {
  box?.focus();
  box?.select();
}

/** Whether `text` was put on the clipboard. A page at a plain http address other than
 * localhost has no clipboard to write to, and a browser may refuse to. */
async function copied(text: string): Promise<boolean> {
  const clipboard = navigator.clipboard as Clipboard | undefined;
  if (clipboard === undefined) {
    return false;
  }
  try {
    await clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** The account's keys, when it has any, and after them the keys it revoked, behind their
 * button, when it revoked any: two children of the section, either of which may be
 * missing. Both lists say "today" by one reading of the clock. */
function KeyLists({
  read,
  revokedShown,
  onToggleRevoked,
  onRevoke,
}: {
  read: KeyList;
  /** Whether the revoked keys are shown. */
  revokedShown: boolean;
  onToggleRevoked: () => void;
  /** Whether the key is gone. */
  onRevoke: (apiKey: ApiKey) => Promise<boolean>;
}) {
  const now = useNow(MINUTE_MS);
  return (
    <>
      {read.keys.length > 0 && (
        <KeyRows keys={read.keys} now={now} onRevoke={onRevoke} />
      )}
      {read.revoked.length > 0 && (
        <RevokedKeys
          revoked={read.revoked}
          more={read.more_revoked}
          now={now}
          shown={revokedShown}
          onToggle={onToggleRevoked}
        />
      )}
    </>
  );
}

/** The account's keys, in the API's order. */
function KeyRows({
  keys,
  now,
  onRevoke,
}: {
  keys: ApiKey[];
  now: number;
  /** Whether the key is gone. */
  onRevoke: (apiKey: ApiKey) => Promise<boolean>;
}) {
  return (
    <ul aria-label="Your API keys">
      {keys.map((apiKey) => (
        <KeyRow
          key={apiKey.id}
          apiKey={apiKey}
          now={now}
          onRevoke={() => onRevoke(apiKey)}
        />
      ))}
    </ul>
  );
}

/** One key: its name, its prefix, when it was made and last used, what it has spent, and
 * the button that revokes it, which asks first, in the row's place: there is no way
 * back. */
function KeyRow({
  apiKey,
  now,
  onRevoke,
}: {
  apiKey: ApiKey;
  now: number;
  /** Whether the key is gone. */
  onRevoke: () => Promise<boolean>;
}) {
  const [mode, setMode] = useState<"idle" | "asking" | "revoking">("idle");

  // After deciding not to revoke, or a revoking that failed, the keyboard goes back to
  // the button it came from.
  const button = useRef<HTMLButtonElement>(null);
  const goBack = useRef(false);
  useEffect(() => {
    if (mode === "idle" && goBack.current) {
      button.current?.focus();
      goBack.current = false;
    }
  }, [mode]);

  async function revoke() {
    setMode("revoking");
    if (!(await onRevoke())) {
      goBack.current = true;
      setMode("idle");
    }
    // Revoked, the key is no longer listed, and this row is no longer on the page.
  }

  if (mode !== "idle") {
    return (
      <li className="border-t border-border py-3">
        <ConfirmRevoke
          name={apiKey.name}
          revoking={mode === "revoking"}
          onRevoke={() => void revoke()}
          onCancel={() => {
            goBack.current = true;
            setMode("idle");
          }}
        />
      </li>
    );
  }
  return (
    <li className="flex items-start gap-3 border-t border-border py-3">
      <KeyLines apiKey={apiKey} revokedAt={null} now={now} />
      <button
        ref={button}
        id={revokeButtonId(apiKey.id)}
        type="button"
        onClick={() => {
          setMode("asking");
        }}
        aria-label={`Revoke “${apiKey.name}”`}
        className="shrink-0 rounded-md border border-input px-3 py-1 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      >
        Revoke
      </button>
    </li>
  );
}

/** What a row says of a key, a line each: its name, its prefix, when it was made, when
 * it was last used, when it was revoked, of a revoked key, and last what it has spent,
 * as the API said it. */
function KeyLines({
  apiKey,
  revokedAt,
  now,
}: {
  apiKey: ApiKey;
  /** When it was revoked, or nothing for a key that works. */
  revokedAt: string | null;
  now: number;
}) {
  const at = new Date(now);
  return (
    <div className="min-w-0 flex-1 space-y-0.5 text-sm">
      <p className="font-medium wrap-anywhere">{apiKey.name}</p>
      <p className="font-mono text-muted-foreground">{apiKey.prefix}…</p>
      <p className="text-xs text-muted-foreground">
        Made {onDay(new Date(apiKey.created_at), at)}
      </p>
      <p className="text-xs text-muted-foreground">
        {apiKey.last_used_at === null
          ? "Never used"
          : `Last used ${onDay(new Date(apiKey.last_used_at), at)}`}
      </p>
      {revokedAt !== null && (
        <p className="text-xs text-muted-foreground">
          Revoked {onDay(new Date(revokedAt), at)}
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {spentInWords(apiKey.spent)}
      </p>
    </div>
  );
}

/** The keys the account revoked, behind a button, in the API's order, the one revoked
 * last first. Always shown, they would take many times the room of the keys that work,
 * for rows nobody can act on: a revoked key can't be revoked again or brought back, so
 * its row has no button. The button's name carries no number, since the API lists 50 at
 * the most. What it shows is on the page from when the button is, and hidden while it
 * is closed, with the button in one element: the section spaces its children, and a
 * hidden last one would leave the button a margin under it. */
function RevokedKeys({
  revoked,
  more,
  now,
  shown,
  onToggle,
}: {
  revoked: RevokedKey[];
  /** Whether the account revoked more keys than are listed. */
  more: boolean;
  now: number;
  shown: boolean;
  onToggle: () => void;
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  return (
    <div>
      <button
        ref={button}
        type="button"
        aria-expanded={shown}
        aria-controls={id}
        onClick={() => {
          // Put there, not left to the click: WebKit puts the keyboard on no button
          // that is clicked.
          button.current?.focus();
          onToggle();
        }}
        className="flex items-center gap-1 rounded-md border border-input px-3 py-1 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      >
        Revoked keys
        {shown ? <ChevronUpIcon /> : <ChevronDownIcon />}
      </button>
      <div id={id} hidden={!shown} className="mt-3">
        <ul aria-label="Your revoked API keys">
          {revoked.map((each) => (
            <li key={each.id} className="border-t border-border py-3">
              <KeyLines apiKey={each} revokedAt={each.revoked_at} now={now} />
            </li>
          ))}
        </ul>
        {more && (
          <p className="text-xs text-muted-foreground">
            The keys you revoked before these aren’t listed.
          </p>
        )}
      </div>
    </div>
  );
}

/** Asks before a key is revoked. */
function ConfirmRevoke({
  name,
  revoking,
  onRevoke,
  onCancel,
}: {
  name: string;
  revoking: boolean;
  onRevoke: () => void;
  onCancel: () => void;
}) {
  // The keyboard lands on the harmless answer.
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancel.current?.focus();
  }, []);

  return (
    <div
      role="group"
      aria-label={`Revoke “${name}”?`}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !revoking) {
          // Escape has a use of its own around it, for the list over a narrow window.
          event.stopPropagation();
          onCancel();
        }
      }}
      className="space-y-2 rounded-lg border border-border bg-card p-3 text-sm"
    >
      <p className="font-medium wrap-anywhere">{name}</p>
      <p className="text-muted-foreground">
        Revoke this key? Whatever uses it is refused from then on, and it can’t
        be brought back.
      </p>
      <div className="flex justify-end gap-2">
        <button
          ref={cancel}
          type="button"
          onClick={onCancel}
          disabled={revoking}
          className="rounded-md border border-input px-3 py-1 font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-40"
        >
          Cancel
        </button>
        {/* A filled ground, which a system's own colours take away: there it has a
            line around it (app/globals.css). */}
        <button
          type="button"
          onClick={onRevoke}
          disabled={revoking}
          className="rounded-md bg-destructive px-3 py-1 font-medium text-destructive-foreground hover:bg-destructive/85 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-60 forced-colors:border"
        >
          {revoking ? "Revoking…" : "Revoke"}
        </button>
      </div>
    </div>
  );
}
