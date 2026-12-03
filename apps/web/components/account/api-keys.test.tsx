// An account's API keys, in its place on the page, driven as a person would: through
// the whole page, against the fake API (tests/fake-api.ts). No whole key is written
// here: each is drawn as the test runs (`madeKey`).
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { ChevronDownIcon, ChevronUpIcon } from "@/components/icons";
import type { ApiKey, KeyList } from "@/lib/api/client";
import { clockAt, NOON } from "@/tests/clock";
import {
  account,
  asListed,
  fakeApi,
  GUEST,
  json,
  keyList,
  later,
  listedKey,
  madeKey,
  problem,
  revokedKey,
} from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { narrowWindow, open } from "@/tests/open";

const SESSION = "POST /api/session/guest";
const LOG_IN = "POST /api/session";
const LOG_OUT = "DELETE /api/session";
const KEYS = "GET /api/keys";
const MAKE = "POST /api/keys";
const REVOKE = "DELETE /api/keys/*";

const ADA = account();
const GOOD_PASSWORD = "correct horse battery";

const done = () => new Response(null, { status: 204 });

// Three keys, in the API's order: an order that sorting them by name or by when they
// were made, either way, would change.
const MANGO = listedKey({
  id: "01900000-0000-7000-8000-0000000000a1",
  name: "Mango",
  created_at: "2026-11-10T09:30:00Z",
});
const APPLE = listedKey({
  id: "01900000-0000-7000-8000-0000000000a2",
  name: "Apple",
  created_at: "2025-03-02T08:00:00Z",
  last_used_at: "2026-11-10T11:15:00Z",
});
const ZEBRA = listedKey({
  id: "01900000-0000-7000-8000-0000000000a3",
  name: "Zebra",
  created_at: "2026-06-01T10:00:00Z",
  last_used_at: "2026-11-09T18:00:00Z",
});
const THREE = [MANGO, APPLE, ZEBRA];

// Three revoked keys, in the API's order: an order that sorting them by name, by when
// they were made, by when they were revoked or by their ids, either way, would change.
const PEAR = revokedKey({
  id: "01900000-0000-7000-8000-0000000000b2",
  name: "Pear",
  created_at: "2025-05-20T10:00:00Z",
  last_used_at: "2026-11-10T08:45:00Z",
  revoked_at: "2026-11-10T09:00:00Z",
  spent: { credits: 9, requests: 2 },
});
const FIG = revokedKey({
  id: "01900000-0000-7000-8000-0000000000b3",
  name: "Fig",
  created_at: "2024-02-10T10:00:00Z",
  revoked_at: "2025-03-03T16:00:00Z",
});
const KIWI = revokedKey({
  id: "01900000-0000-7000-8000-0000000000b1",
  name: "Kiwi",
  created_at: "2026-06-01T10:00:00Z",
  last_used_at: "2026-11-09T17:30:00Z",
  revoked_at: "2026-11-09T18:00:00Z",
  spent: { credits: 0, requests: 3 },
});
const REVOKED = [PEAR, FIG, KIWI];

/** The fake API of an account whose keys are read as `lists` say, one after the other,
 * the last one again after that. Without them, as the fake API reads them. */
function asAda(...lists: KeyList[]) {
  const api = fakeApi().on(SESSION, () => json(200, ADA));
  return lists.length === 0
    ? api
    : api.on(KEYS, ...lists.map((list) => () => json(200, list)));
}

/** The section of the account's place that holds its keys. */
function section(): Promise<HTMLElement> {
  return screen.findByRole("region", { name: "API keys" });
}

function heading(): HTMLElement {
  return screen.getByRole("heading", { name: "API keys" });
}

/** The box that shows a key just made. */
function newKeyBox(name: string): Promise<HTMLTextAreaElement> {
  return screen.findByRole<HTMLTextAreaElement>("textbox", {
    name: `Your new key, “${name}”`,
  });
}

/** The list of the account's keys, by name, in the order shown. */
function namesListed(): string[] {
  const list = screen.queryByRole("list", { name: "Your API keys" });
  return list === null
    ? []
    : within(list)
        .getAllByRole("listitem")
        .map((item) => item.querySelector("p")?.textContent ?? "");
}

/** The button that shows the revoked keys and hides them. */
function revokedButton(): Promise<HTMLElement> {
  return screen.findByRole("button", { name: "Revoked keys" });
}

/** The list of the revoked keys, on the page whether it is shown or hidden. */
function revokedList(): HTMLElement | null {
  return screen.queryByRole("list", {
    name: "Your revoked API keys",
    hidden: true,
  });
}

/** The revoked keys shown, by name, in the order shown: none while they are hidden. */
function revokedShown(): string[] {
  const list = screen.queryByRole("list", { name: "Your revoked API keys" });
  return list === null
    ? []
    : within(list)
        .getAllByRole("listitem")
        .map((item) => item.querySelector("p")?.textContent ?? "");
}

/** The revoked keys on the page, by name, in the order there, shown or hidden. */
function revokedOnThePage(): string[] {
  const list = revokedList();
  return list === null
    ? []
    : within(list)
        .getAllByRole("listitem", { hidden: true })
        .map((item) => item.querySelector("p")?.textContent ?? "");
}

/** What `button` shows when it is pressed: the element it says it controls. */
function controlledBy(button: HTMLElement): HTMLElement | null {
  return document.getElementById(button.getAttribute("aria-controls") ?? "");
}

/** The lines an icon draws, as its markup has them. */
function drawnBy(icon: ReactElement): string[] {
  return Array.from(
    renderToStaticMarkup(icon).matchAll(/ d="([^"]*)"/g),
    (found) => found[1] ?? "",
  );
}

/** The lines of the sign on `button`. */
function signOn(button: HTMLElement): string[] {
  return Array.from(
    button.querySelectorAll("svg path"),
    (line) => line.getAttribute("d") ?? "",
  );
}

/** What a row says, a line each, in order. Between a time and its "AM" the browser puts
 * a space that doesn't break: here it is a plain one. */
function linesOf(row: HTMLElement): string[] {
  return Array.from(row.querySelectorAll("p"), (line) =>
    line.textContent.replace(/\s/g, " "),
  );
}

/** Name a key and make it, with the account's password, as a person does. */
async function make(user: UserEvent, name: string): Promise<void> {
  await user.type(await screen.findByLabelText("Name"), name);
  await user.type(passwordBox(), GOOD_PASSWORD);
  await user.click(screen.getByRole("button", { name: "Make a key" }));
}

/** The box of the form that takes the account's password. */
function passwordBox(): HTMLInputElement {
  return screen.getByLabelText<HTMLInputElement>("Password");
}

/** What the API answers a making whose password is wrong. */
function wrongPassword(): Response {
  return problem(403, "The password is wrong.", {
    errors: [{ where: "body.password", problem: "The password is wrong." }],
  });
}

/** Everything this browser keeps for the page, by name and value. */
function stored(): string[] {
  return [window.localStorage, window.sessionStorage].flatMap((storage) =>
    Array.from({ length: storage.length }, (_, at) => {
      const name = storage.key(at) ?? "";
      return `${name}=${storage.getItem(name) ?? ""}`;
    }),
  );
}

/** The form a button sends. */
function formOf(button: HTMLElement): HTMLFormElement {
  const form = button.closest("form");
  if (form === null) {
    throw new Error("The button is in no form.");
  }
  return form;
}

/** Give the page a moment, when nothing is to change: whatever it does takes it
 * milliseconds. */
async function afterAMoment(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, 100);
      }),
  );
}

/** Take the clipboard away, as at a plain http address other than localhost, for the
 * rest of the test. After `open()`, which puts a stand-in for it in place. */
function withoutClipboard(): void {
  const found = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  Object.defineProperty(navigator, "clipboard", {
    value: undefined,
    configurable: true,
  });
  onTestFinished(() => {
    if (found !== undefined) {
      Object.defineProperty(navigator, "clipboard", found);
    }
  });
}

describe("where the keys are", () => {
  it("isn't there for a guest, who asks nothing of the keys", async () => {
    const api = fakeApi();

    open("/account");

    await screen.findByText(/You are using Actio as a guest/);
    expect(
      screen.queryByRole("heading", { name: "API keys" }),
    ).not.toBeInTheDocument();
    expect(api.to(KEYS)).toHaveLength(0);
  });

  it("isn't there, nor are the keys asked for, before the page knows whose session it has", async () => {
    const session = later(() => json(200, ADA));
    const api = fakeApi().on(SESSION, session.answer);

    open("/account");

    await waitFor(() => {
      expect(api.to(SESSION)).toHaveLength(1);
    });
    expect(screen.getByText("Starting…")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "API keys" }),
    ).not.toBeInTheDocument();
    expect(api.to(KEYS)).toHaveLength(0);

    session.release();

    expect(await section()).toBeInTheDocument();
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(1);
    });
  });

  it("stands last in the account's place, after Log out", async () => {
    asAda();

    open("/account");

    const keys = await section();
    const place = screen.getByRole("region", { name: "Your account" });
    expect(place.lastElementChild).toBe(keys);
    const logOut = screen.getByRole("region", { name: "Log out" });
    expect(
      logOut.compareDocumentPosition(keys) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("says that it reads the keys until they are read", async () => {
    const reading = later(() => json(200, keyList([], 2)));
    fakeApi()
      .on(SESSION, () => json(200, ADA))
      .on(KEYS, reading.answer);

    open("/account");

    const keys = await section();
    expect(within(keys).getByRole("status")).toHaveTextContent(
      "Reading your keys…",
    );
    // What the plan allows is the API's to say.
    expect(
      within(keys).getByText(/An API key lets a program/),
    ).toHaveTextContent(
      /^An API key lets a program use Actio as this account\.$/,
    );
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();

    reading.release();

    expect(await screen.findByLabelText("Name")).toBeInTheDocument();
    expect(screen.queryByText("Reading your keys…")).not.toBeInTheDocument();
  });
});

describe("what the plan allows", () => {
  it("says so where it allows none, and offers no form", async () => {
    asAda(keyList([], 0));

    open("/account");

    const keys = await section();
    expect(
      await within(keys).findByText(/Your plan allows none/),
    ).toHaveTextContent(
      "An API key lets a program use Actio as this account. Your plan allows none.",
    );
    expect(within(keys).queryByLabelText("Name")).not.toBeInTheDocument();
    expect(
      within(keys).queryByRole("button", { name: "Make a key" }),
    ).not.toBeInTheDocument();
    expect(within(keys).queryByRole("list")).not.toBeInTheDocument();
    // Nothing stands where the form would: no word of revoking a key to make one.
    expect(within(keys).queryByText(/to make another/)).not.toBeInTheDocument();
  });

  it("lists the keys it allows no more, each to be revoked, and says that they are refused", async () => {
    const api = asAda(keyList([MANGO, APPLE], 0), keyList([APPLE], 0)).on(
      REVOKE,
      done,
    );
    const user = open("/account");

    const keys = await section();
    expect(
      await within(keys).findByText(/Your plan allows none now/),
    ).toHaveTextContent(
      "An API key lets a program use Actio as this account. Your plan allows none now: the keys below are refused until it does.",
    );
    expect(namesListed()).toEqual(["Mango", "Apple"]);
    expect(
      screen.getByRole("button", { name: "Revoke “Apple”" }),
    ).toBeInTheDocument();
    expect(within(keys).queryByLabelText("Name")).not.toBeInTheDocument();
    // Revoking one makes room for none: nothing says that it would.
    expect(within(keys).queryByText(/to make another/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Revoke “Mango”" }));
    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(namesListed()).toEqual(["Apple"]);
    });
    expect(api.to(REVOKE)[0]?.path).toBe(`/api/keys/${MANGO.id}`);
  });

  it("offers the form where it allows two, and there are none yet", async () => {
    asAda(keyList([], 2));

    open("/account");

    const keys = await section();
    const box = await within(keys).findByLabelText("Name");
    expect(
      within(keys).getByText(/An API key lets a program/),
    ).toHaveTextContent(
      "An API key lets a program use Actio as this account. Your plan allows 2 at once.",
    );
    expect(box).toHaveAccessibleDescription(
      "What to call the key, so that you can tell it from your others.",
    );
    expect(
      within(keys).getByRole("button", { name: "Make a key" }),
    ).toBeInTheDocument();
    expect(within(keys).queryByRole("list")).not.toBeInTheDocument();
  });

  it("counts the keys that work alone, and no revoked one, against what it allows", async () => {
    asAda(keyList([MANGO], 2, REVOKED));

    open("/account");

    const keys = await section();
    expect(await within(keys).findByLabelText("Name")).toBeInTheDocument();
    expect(
      within(keys).getByText(/An API key lets a program/),
    ).toHaveTextContent(
      "An API key lets a program use Actio as this account. Your plan allows 2 at once.",
    );
    expect(within(keys).queryByText(/to make another/)).not.toBeInTheDocument();
  });

  it("says that it allows none, and offers no form, with revoked keys and none that works", async () => {
    asAda(keyList([], 0, REVOKED));

    open("/account");

    const keys = await section();
    expect(
      await within(keys).findByText(/Your plan allows none/),
    ).toHaveTextContent(
      "An API key lets a program use Actio as this account. Your plan allows none.",
    );
    expect(within(keys).queryByLabelText("Name")).not.toBeInTheDocument();
    expect(
      within(keys).getByRole("button", { name: "Revoked keys" }),
    ).toBeInTheDocument();
  });

  it.each([
    [
      "as many keys as it allows",
      keyList([MANGO, APPLE], 2),
      "You have as many keys as your plan allows. Revoke one to make another.",
    ],
    [
      "more keys than it allows",
      keyList([MANGO, APPLE], 1),
      "You have more keys than your plan allows. Revoke some to make another.",
    ],
  ])(
    "says what to do, in the form's place, with %s",
    async (_, list, words) => {
      asAda(list);

      open("/account");

      expect(await screen.findByText(words)).toBeInTheDocument();
      expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Make a key" }),
      ).not.toBeInTheDocument();
      expect(namesListed()).toEqual(["Mango", "Apple"]);
    },
  );
});

describe("the list", () => {
  it("says of each key its name, its prefix, when it was made and when it was last used, in the API's order", async () => {
    clockAt(); // noon, on the day MANGO was made and APPLE last used
    asAda(keyList(THREE, 3));

    open("/account");

    const list = await screen.findByRole("list", { name: "Your API keys" });
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
    const [mango, apple, zebra] = within(list).getAllByRole("listitem");
    if (mango === undefined || apple === undefined || zebra === undefined) {
      throw new Error("three rows");
    }
    // Between a time and its "AM" the browser puts a space that doesn't break.
    expect(within(mango).getByText(`${MANGO.prefix}…`)).toBeInTheDocument();
    expect(within(mango).getByText(/^Made today at 9:30\sAM$/)).toBeVisible();
    expect(within(mango).getByText("Never used")).toBeInTheDocument();
    expect(within(apple).getByText(`${APPLE.prefix}…`)).toBeInTheDocument();
    expect(within(apple).getByText("Made on Mar 2, 2025")).toBeInTheDocument();
    expect(
      within(apple).getByText(/^Last used today at 11:15\sAM$/),
    ).toBeInTheDocument();
    expect(within(zebra).getByText("Made on Jun 1, 2026")).toBeInTheDocument();
    expect(
      within(zebra).getByText("Last used on Nov 9, 2026"),
    ).toBeInTheDocument();
  });

  it("says of each key what it has spent, as the API said it, as its last line", async () => {
    asAda(
      keyList(
        [
          MANGO,
          { ...APPLE, spent: { credits: 0, requests: 3 } },
          { ...ZEBRA, spent: { credits: 1_234, requests: 56 } },
        ],
        3,
      ),
    );

    open("/account");

    const list = await screen.findByRole("list", { name: "Your API keys" });
    const rows = within(list).getAllByRole("listitem").map(linesOf);
    expect(rows.map((lines) => lines.at(-1))).toEqual([
      "Spent nothing",
      "Spent nothing in 3 counted requests",
      "Spent 1,234 credits in 56 counted requests",
    ]);
    // A key never used has the same lines as any: that it was never used, then what it
    // spent.
    expect(rows[0]?.slice(-2)).toEqual(["Never used", "Spent nothing"]);
  });

  it("names each key's button for a screen reader by the key", async () => {
    asAda(keyList(THREE, 3));

    open("/account");

    const revoke = await screen.findByRole("button", {
      name: "Revoke “Zebra”",
    });
    expect(revoke).toHaveTextContent(/^Revoke$/);
  });
});

describe("the revoked keys", () => {
  it.each([
    ["with keys", keyList([MANGO, APPLE], 3)],
    ["without any", keyList([], 2)],
  ])(
    "have nothing on the page where the account revoked none, %s",
    async (_, list) => {
      asAda(list);

      open("/account");

      const keys = await section();
      // The keys are read, and drawn.
      expect(await within(keys).findByLabelText("Name")).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Revoked keys", hidden: true }),
      ).not.toBeInTheDocument();
      expect(revokedList()).not.toBeInTheDocument();
    },
  );

  it("are behind a button, last in the section, closed at first, shown when it is pressed and hidden again, with the keyboard on it each time", async () => {
    asAda(keyList([MANGO], 2, REVOKED));
    const user = open("/account");

    const button = await revokedButton();
    expect(button).toHaveAttribute("type", "button");
    expect(button).toHaveAttribute("aria-expanded", "false");
    // On the page from when the button is, and hidden: what the button controls. The
    // two are one child of the section, its last.
    const list = revokedList();
    expect(list).not.toBeVisible();
    expect(revokedShown()).toEqual([]);
    expect(controlledBy(button)).toContainElement(list);
    const last = (await section()).lastElementChild;
    expect(last).toContainElement(button);
    expect(last).toContainElement(list);

    await user.click(button);

    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(list).toBeVisible();
    expect(revokedShown()).toEqual(["Pear", "Fig", "Kiwi"]);
    expect(button).toHaveFocus();

    await user.click(button);

    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(list).not.toBeVisible();
    expect(revokedShown()).toEqual([]);
    expect(button).toHaveFocus();
  });

  it("have a sign on their button, which a screen reader isn't told of, that points down while they are hidden and up while they are shown", async () => {
    asAda(keyList([MANGO], 2, REVOKED));
    const user = open("/account");
    const button = await revokedButton();
    const down = drawnBy(<ChevronDownIcon />);
    const up = drawnBy(<ChevronUpIcon />);
    // Two signs, each with a line: held against itself, a sign would show nothing.
    expect(down).toHaveLength(1);
    expect(up).toHaveLength(1);
    expect(down).not.toEqual(up);

    expect(signOn(button)).toEqual(down);
    expect(button.querySelector("svg")).toHaveAttribute("aria-hidden", "true");

    await user.click(button);

    expect(signOn(button)).toEqual(up);
    expect(button.querySelector("svg")).toHaveAttribute("aria-hidden", "true");

    await user.click(button);

    expect(signOn(button)).toEqual(down);
  });

  it("puts the keyboard on the button itself, where a click puts it nowhere", async () => {
    asAda(keyList([MANGO], 2, REVOKED));
    open("/account");
    const button = await revokedButton();

    // As WebKit clicks a button: the keyboard stays where it was.
    heading().focus();
    fireEvent.click(button);

    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(button).toHaveFocus();

    heading().focus();
    fireEvent.click(button);

    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveFocus();
  });

  it("are listed in the API's order", async () => {
    asAda(keyList([], 2, REVOKED));
    const user = open("/account");

    await user.click(await revokedButton());

    expect(revokedShown()).toEqual(["Pear", "Fig", "Kiwi"]);
  });

  it("say each its name, its prefix, when it was made, last used and revoked, and what it had spent, with nothing to do", async () => {
    clockAt(); // noon, on the day PEAR was last used and revoked
    asAda(keyList([], 2, REVOKED));
    const user = open("/account");

    await user.click(await revokedButton());

    const list = screen.getByRole("list", { name: "Your revoked API keys" });
    expect(within(list).getAllByRole("listitem").map(linesOf)).toEqual([
      [
        "Pear",
        `${PEAR.prefix}…`,
        "Made on May 20, 2025",
        "Last used today at 8:45 AM",
        "Revoked today at 9:00 AM",
        "Spent 9 credits in 2 counted requests",
      ],
      [
        "Fig",
        `${FIG.prefix}…`,
        "Made on Feb 10, 2024",
        "Never used",
        "Revoked on Mar 3, 2025",
        "Spent nothing",
      ],
      [
        "Kiwi",
        `${KIWI.prefix}…`,
        "Made on Jun 1, 2026",
        "Last used on Nov 9, 2026",
        "Revoked on Nov 9, 2026",
        "Spent nothing in 3 counted requests",
      ],
    ]);
    // None can be revoked again, or brought back.
    expect(within(list).queryByRole("button")).not.toBeInTheDocument();
  });

  it("say, after the rows and inside what the button shows, that the keys revoked before them aren't listed, where there are more", async () => {
    asAda(keyList([], 2, REVOKED, true));
    const user = open("/account");
    const button = await revokedButton();

    const sentence = screen.getByText(
      "The keys you revoked before these aren’t listed.",
    );
    expect(sentence).not.toBeVisible();
    expect(controlledBy(button)).toContainElement(sentence);

    await user.click(button);

    expect(sentence).toBeVisible();
    // After the list, and not inside it.
    const list = revokedList();
    expect(list).not.toBeNull();
    expect(list?.compareDocumentPosition(sentence)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it("say nothing of keys revoked before them where there are none", async () => {
    asAda(keyList([], 2, REVOKED, false));
    const user = open("/account");

    await user.click(await revokedButton());

    expect(revokedShown()).toEqual(["Pear", "Fig", "Kiwi"]);
    expect(screen.queryByText(/aren’t listed/)).not.toBeInTheDocument();
  });

  it.each([
    ["one revoked key", [FIG], false],
    ["several, and more", REVOKED, true],
  ])(
    "have a button whose name has no number, with %s",
    async (_, revoked, more) => {
      asAda(keyList([MANGO], 2, revoked, more));

      open("/account");

      const button = await screen.findByRole("button", {
        name: /^Revoked keys/,
      });
      expect(button).toHaveAccessibleName("Revoked keys");
      expect(button.textContent).not.toMatch(/\d/);
    },
  );
});

describe("making a key", () => {
  it("sends its name without the spaces around it, and shows the whole key once, selected, with the keyboard on it", async () => {
    const made = madeKey({ name: "Deploy script" });
    const api = asAda(keyList([], 2), keyList([asListed(made)], 2)).on(
      MAKE,
      () => json(201, made),
    );
    const user = open("/account");

    await make(user, "  Deploy script  ");

    const box = await newKeyBox("Deploy script");
    expect(api.to(MAKE)).toHaveLength(1);
    expect(api.to(MAKE)[0]?.body).toEqual({
      name: "Deploy script",
      password: GOOD_PASSWORD,
    });
    expect(box).toHaveValue(made.key);
    expect(box).toHaveAttribute("readonly");
    expect(box).toHaveAccessibleDescription(
      "Copy it now, and keep it as you keep a password: it isn’t shown again.",
    );
    expect(box).toHaveFocus();
    expect([box.selectionStart, box.selectionEnd]).toEqual([
      0,
      made.key.length,
    ]);
    // The browser is told to leave it alone.
    expect(box).toHaveAttribute("spellcheck", "false");
    expect(box).toHaveAttribute("autocomplete", "off");
    expect(box).toHaveAttribute("autocorrect", "off");
    expect(box).toHaveAttribute("autocapitalize", "off");
    // The key stands in the form's place, and the keys are read again: there it is,
    // by its prefix.
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(namesListed()).toEqual(["Deploy script"]);
    });
    expect(api.to(KEYS)).toHaveLength(2);
    expect(screen.getByText(`${made.prefix}…`)).toBeInTheDocument();
  });

  it("shows the key before the keys are read again, and lists nothing that reading doesn't say", async () => {
    const made = madeKey({ name: "Deploy script" });
    // The reading after the making takes its time, and lists no key: only the plan's
    // number is another, by which the test sees that its answer has been drawn.
    const reading = later(() => json(200, keyList([], 3)));
    const api = fakeApi()
      .on(SESSION, () => json(200, ADA))
      .on(KEYS, () => json(200, keyList([], 2)), reading.answer)
      .on(MAKE, () => json(201, made));
    const user = open("/account");

    await make(user, "Deploy script");

    // The key is the answer's, and doesn't wait for the reading; no row is put in
    // for it meanwhile.
    expect(await newKeyBox("Deploy script")).toHaveValue(made.key);
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    expect(screen.getByText(/Your plan allows 2 at once/)).toBeVisible();
    expect(namesListed()).toEqual([]);

    reading.release();

    expect(await screen.findByText(/Your plan allows 3 at once/)).toBeVisible();
    expect(namesListed()).toEqual([]);
    expect(
      screen.queryByRole("list", { name: "Your API keys" }),
    ).not.toBeInTheDocument();
    expect(await newKeyBox("Deploy script")).toHaveValue(made.key);
  });

  it("keeps the key in its box alone, and nowhere at all after Done", async () => {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 2), keyList([asListed(made)], 2)).on(MAKE, () =>
      json(201, made),
    );
    const user = open("/account");
    await make(user, "Deploy script");
    await newKeyBox("Deploy script");
    await waitFor(() => {
      expect(namesListed()).toEqual(["Deploy script"]);
    });

    expect(stored().join("\n")).not.toContain(made.key);
    expect(window.location.href).not.toContain(made.key);
    expect(document.title).not.toContain(made.key);
    const attributes = Array.from(document.querySelectorAll("*")).flatMap(
      (element) =>
        Array.from(element.attributes, (attribute) => attribute.value),
    );
    expect(attributes.join("\n")).not.toContain(made.key);
    expect(screen.getAllByDisplayValue(made.key)).toHaveLength(1);
    // Once in all of the page as it is written: the box's own text.
    expect(document.documentElement.outerHTML.split(made.key)).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(screen.queryByDisplayValue(made.key)).not.toBeInTheDocument();
    expect(document.documentElement.outerHTML).not.toContain(made.key);
    expect(stored().join("\n")).not.toContain(made.key);
  });

  it("puts the keyboard on the name's box after Done", async () => {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 2), keyList([asListed(made)], 2)).on(MAKE, () =>
      json(201, made),
    );
    const user = open("/account");
    await make(user, "Deploy script");
    await newKeyBox("Deploy script");
    await waitFor(() => {
      expect(namesListed()).toEqual(["Deploy script"]);
    });

    await user.click(screen.getByRole("button", { name: "Done" }));

    const box = screen.getByLabelText("Name");
    expect(box).toHaveFocus();
    expect(box).toHaveValue(""); // the name went with the key
  });

  it("puts the keyboard on the heading after Done, where the keys read meanwhile reach the plan's number", async () => {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 1), keyList([asListed(made)], 1)).on(MAKE, () =>
      json(201, made),
    );
    const user = open("/account");
    await make(user, "Deploy script");
    await newKeyBox("Deploy script");
    await waitFor(() => {
      expect(namesListed()).toEqual(["Deploy script"]);
    });

    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(
      screen.getByText(
        "You have as many keys as your plan allows. Revoke one to make another.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    expect(heading()).toHaveFocus();
  });

  it("doesn't show a key again once its place was left and come back to", async () => {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 2), keyList([asListed(made)], 2)).on(MAKE, () =>
      json(201, made),
    );
    const user = open("/account");
    await make(user, "Deploy script");
    await newKeyBox("Deploy script");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByLabelText("Message");
    await user.click(
      within(screen.getByRole("banner")).getByRole("link", {
        name: `Account: ${ADA.email ?? ""}`,
      }),
    );

    expect(await screen.findByLabelText("Name")).toBeInTheDocument();
    expect(
      screen.queryByRole("textbox", { name: /Your new key/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(made.key)).not.toBeInTheDocument();
    await waitFor(() => {
      expect(namesListed()).toEqual(["Deploy script"]);
    });
  });

  it.each([
    { how: "kept in the back/forward cache", persisted: true },
    { how: "unloaded", persisted: false },
  ])(
    "takes the key off the page before the page is put away, $how, and puts the keyboard where Done puts it",
    async ({ persisted }) => {
      const made = madeKey({ name: "Deploy script" });
      asAda(keyList([], 2), keyList([asListed(made)], 2)).on(MAKE, () =>
        json(201, made),
      );
      const user = open("/account");
      await make(user, "Deploy script");
      await newKeyBox("Deploy script");
      await waitFor(() => {
        expect(namesListed()).toEqual(["Deploy script"]);
      });

      // Looked at before anything else can run: inside the same task as the event,
      // before React's own work at its end (`act`) and before the browser could put
      // the page away.
      act(() => {
        window.dispatchEvent(
          new PageTransitionEvent("pagehide", { persisted }),
        );

        expect(
          screen.queryByRole("textbox", { name: /Your new key/ }),
        ).not.toBeInTheDocument();
        expect(document.documentElement.outerHTML).not.toContain(made.key);
        expect(screen.getByLabelText("Name")).toHaveFocus();
      });
      expect(stored().join("\n")).not.toContain(made.key);
    },
  );

  it("changes nothing when the page is put away with no key shown", async () => {
    asAda(keyList([MANGO], 2));
    const user = open("/account");
    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango"]);
    });
    const box = await screen.findByLabelText("Name");
    await user.type(box, "Deploy");
    const revoke = screen.getByRole("button", { name: "Revoke “Mango”" });
    act(() => {
      revoke.focus();
    });

    act(() => {
      window.dispatchEvent(
        new PageTransitionEvent("pagehide", { persisted: true }),
      );
    });

    expect(box).toHaveValue("Deploy");
    expect(revoke).toHaveFocus();
    expect(namesListed()).toEqual(["Mango"]);
  });

  it("shows the key all the same when the keys can't be read after it", async () => {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 2))
      .on(
        KEYS,
        () => json(200, keyList([], 2)),
        () => {
          throw new TypeError("fetch failed");
        },
      )
      .on(MAKE, () => json(201, made));
    const user = open("/account");

    await make(user, "Deploy script");

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
    expect(await newKeyBox("Deploy script")).toHaveValue(made.key);
  });
});

describe("copying a key", () => {
  async function aKeyShown(): Promise<{
    user: UserEvent;
    key: string;
    box: HTMLTextAreaElement;
  }> {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 2), keyList([asListed(made)], 2)).on(MAKE, () =>
      json(201, made),
    );
    const user = open("/account");
    await make(user, "Deploy script");
    const box = await newKeyBox("Deploy script");
    // The keyboard and the selection elsewhere, so that the test sees where "Copy"
    // puts them.
    box.setSelectionRange(0, 0);
    return { user, key: made.key, box };
  }

  it("puts the key on the clipboard, says so, and leaves the keyboard on the button", async () => {
    const { user, key } = await aKeyShown();
    const copy = screen.getByRole("button", { name: "Copy" });

    await user.click(copy);

    expect(await screen.findByText("Copied.")).toHaveAttribute(
      "role",
      "status",
    );
    expect(await navigator.clipboard.readText()).toBe(key);
    expect(copy).toHaveFocus();
  });

  it("puts the keyboard on the button itself, where a click puts it nowhere", async () => {
    const { key, box } = await aKeyShown();
    const copy = screen.getByRole("button", { name: "Copy" });
    expect(box).toHaveFocus();

    // As WebKit clicks a button: the keyboard stays where it was.
    fireEvent.click(copy);

    expect(await screen.findByText("Copied.")).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe(key);
    expect(copy).toHaveFocus();
  });

  it("says every press anew: the line is emptied at once, and says what became of the copy once a frame has painted it empty", async () => {
    const { user, box } = await aKeyShown();
    const copy = screen.getByRole("button", { name: "Copy" });
    const line = within(await section()).getByRole("status");
    await user.click(copy);
    await waitFor(() => {
      expect(line).toHaveTextContent(/^Copied\.$/);
    });
    act(() => {
      box.focus();
    });
    const nextFrame = holdFrames();

    // A second press, as WebKit clicks a button, with the keyboard elsewhere.
    fireEvent.click(copy);

    // The keyboard is put on the button as soon as the copy is made, without waiting
    // for a frame; the line is empty until one has come.
    await waitFor(() => {
      expect(copy).toHaveFocus();
    });
    expect(line).toBeEmptyDOMElement();
    await afterAMoment();
    expect(line).toBeEmptyDOMElement();

    act(() => {
      nextFrame();
    });

    await waitFor(() => {
      expect(line).toHaveTextContent(/^Copied\.$/);
    });
  });

  it("leaves nothing behind when the key is taken away between a press and the frame", async () => {
    const { user } = await aKeyShown();
    const nextFrame = holdFrames();
    const asked = vi.spyOn(globalThis, "requestAnimationFrame");
    const calledOff = vi.spyOn(globalThis, "cancelAnimationFrame");
    await user.click(screen.getByRole("button", { name: "Copy" }));
    // What became of it waits for a frame.
    await waitFor(() => {
      expect(asked).toHaveBeenCalled();
    });
    const frame: unknown = asked.mock.results.at(-1)?.value;

    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(calledOff).toHaveBeenCalledWith(frame);
    act(() => {
      nextFrame();
    });
    await afterAMoment();
    expect(screen.queryByText("Copied.")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveFocus();
  });

  it.each([
    [
      "without a clipboard",
      () => {
        withoutClipboard();
      },
    ],
    [
      "with a clipboard that refuses",
      () => {
        vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(
          new DOMException("Write permission denied.", "NotAllowedError"),
        );
      },
    ],
  ])(
    "selects the key for the keyboard to copy %s, and says so",
    async (_, clipboard) => {
      const { user, key, box } = await aKeyShown();
      clipboard();
      // The line is there before anything is said in it.
      const line = within(await section()).getByRole("status");
      expect(line).toBeEmptyDOMElement();

      await user.click(screen.getByRole("button", { name: "Copy" }));

      await waitFor(() => {
        expect(line).toHaveTextContent(
          "It couldn’t be copied for you. It is selected: copy it with your keyboard.",
        );
      });
      expect(box).toHaveFocus();
      expect([box.selectionStart, box.selectionEnd]).toEqual([0, key.length]);
    },
  );
});

describe("a name that won't do", () => {
  it.each([
    ["nothing", ""],
    ["spaces alone", "   "],
  ])(
    "asks for a name when it is %s, and sends nothing",
    async (_, typedName) => {
      const api = asAda(keyList([], 2));
      const user = open("/account");
      const box = await screen.findByLabelText("Name");
      if (typedName !== "") {
        await user.type(box, typedName);
      }

      await user.click(screen.getByRole("button", { name: "Make a key" }));

      expect(box).toHaveAttribute("aria-invalid", "true");
      expect(box).toHaveAccessibleDescription(
        expect.stringContaining("Give the key a name."),
      );
      expect(box).toHaveFocus();
      expect(api.to(MAKE)).toHaveLength(0);
    },
  );

  it("takes no more than the API does, and is no password's or address's", async () => {
    asAda(keyList([], 2));

    open("/account");

    const box = await screen.findByLabelText("Name");
    expect(box).toHaveAttribute("maxlength", "64");
    expect(box).toHaveAttribute("autocomplete", "off");
  });

  it.each([
    [
      "a name it doesn't take",
      () =>
        problem(422, "The request doesn't have the expected form.", {
          errors: [
            {
              where: "body.name",
              problem: "String should have at most 64 characters",
            },
          ],
        }),
      "Use 1 to 64 characters.",
    ],
    [
      "as many keys as the plan allows",
      () =>
        problem(
          409,
          'You have 2 API keys, as many as your plan, "Free", allows. Revoke one to make another.',
        ),
      'You have 2 API keys, as many as your plan, "Free", allows. Revoke one to make another.',
    ],
    [
      "a plan that allows none",
      () => problem(403, 'Your plan, "Free", allows no API keys.'),
      'Your plan, "Free", allows no API keys.',
    ],
  ])(
    "says under the box when the API refuses %s, and reads the keys again",
    async (_, refusal, words) => {
      const api = asAda(keyList([], 2)).on(MAKE, refusal);
      const user = open("/account");

      await make(user, "Deploy script");

      const box = screen.getByLabelText("Name");
      await waitFor(() => {
        expect(box).toHaveAccessibleDescription(expect.stringContaining(words));
      });
      expect(box).toHaveAttribute("aria-invalid", "true");
      expect(box).toHaveFocus();
      // Under the box, and nowhere else: never under the password's.
      expect(screen.getAllByText(words)).toHaveLength(1);
      expect(passwordBox()).not.toHaveAttribute("aria-invalid");
      expect(passwordBox()).not.toHaveAccessibleDescription(
        expect.stringContaining(words),
      );
      await waitFor(() => {
        expect(api.to(KEYS)).toHaveLength(2);
      });
      expect(box).toHaveValue("Deploy script");
      expect(passwordBox()).toHaveValue(GOOD_PASSWORD);
    },
  );

  it("puts the keyboard on the heading when the form gives way under it", async () => {
    // Refused, as the account has as many keys as its plan allows, made in another
    // window: the keys read again say so, and the form gives way to what to do.
    const elsewhere = listedKey({ name: "Made elsewhere" });
    asAda(keyList([], 1), keyList([elsewhere], 1)).on(MAKE, () =>
      problem(
        409,
        'You have 1 API key, as many as your plan, "Free", allows. Revoke one to make another.',
      ),
    );
    const user = open("/account");

    await make(user, "Deploy script");

    expect(
      await screen.findByText(
        "You have as many keys as your plan allows. Revoke one to make another.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    expect(heading()).toHaveFocus();
    expect(namesListed()).toEqual(["Made elsewhere"]);
  });

  it("puts the keyboard on the heading when the form gives way to nothing", async () => {
    // Refused, as the account was taken off its plan meanwhile: the keys read again
    // say that it allows none, and nothing stands where the form was.
    asAda(keyList([], 2), keyList([], 0)).on(MAKE, () =>
      problem(403, 'Your plan, "Free", allows no API keys.'),
    );
    const user = open("/account");

    await make(user, "Deploy script");

    expect(await screen.findByText(/Your plan allows none\./)).toBeVisible();
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    expect(heading()).toHaveFocus();
  });

  it("leaves the keyboard where it is when the form gives way while it is elsewhere", async () => {
    // The keyboard was in the form, and then went to the header. Another window made
    // the plan's last key meanwhile, and the keys read again say so.
    const elsewhere = listedKey({ name: "Made elsewhere" });
    const reading = later(() => json(200, keyList([elsewhere], 1)));
    asAda()
      .on(KEYS, () => json(200, keyList([], 1)), reading.answer)
      .on(MAKE, () =>
        problem(
          409,
          'You have 1 API key, as many as your plan, "Free", allows. Revoke one to make another.',
        ),
      );
    const user = open("/account");
    await make(user, "Deploy script");
    await waitFor(() => {
      expect(screen.getByLabelText("Name")).toHaveFocus();
    });
    const newChat = screen.getByRole("button", { name: "New chat" });
    newChat.focus();

    reading.release();

    expect(
      await screen.findByText(
        "You have as many keys as your plan allows. Revoke one to make another.",
      ),
    ).toBeInTheDocument();
    expect(newChat).toHaveFocus();
  });
});

describe("the account's password", () => {
  it("is asked for in a password's box, beside the address for a password manager", async () => {
    asAda(keyList([], 2));

    open("/account");

    await screen.findByLabelText("Name");
    const box = passwordBox();
    expect(box).toHaveAttribute("type", "password");
    expect(box).toHaveAttribute("autocomplete", "current-password");
    expect(box).toHaveAttribute("maxlength", "256");
    expect(box).toHaveAccessibleDescription(
      "Your account’s password. Making a key asks for it, so that a browser left logged in isn’t enough to make one.",
    );
    const form = formOf(box);
    expect(
      within(form).getByRole("button", { name: "Show the password" }),
    ).toHaveTextContent("Show");
    const address = form.querySelector<HTMLInputElement>(
      'input[autocomplete="username"]',
    );
    expect(address).not.toBeNull();
    expect(address).toHaveValue(ADA.email);
    expect(address).not.toBeVisible();
    expect(address).toHaveAttribute("readonly");
    // The password comes after the name, and the button after both.
    const boxes = Array.from(form.querySelectorAll("input:not([hidden])"));
    expect(boxes.map((each) => each.getAttribute("name"))).toEqual([
      "name",
      "password",
    ]);
  });

  it("goes as it was typed, spaces and all, beside the name without its spaces", async () => {
    const made = madeKey({ name: "Deploy script" });
    const api = asAda(keyList([], 2), keyList([asListed(made)], 2)).on(
      MAKE,
      () => json(201, made),
    );
    const user = open("/account");

    await user.type(await screen.findByLabelText("Name"), "  Deploy script ");
    await user.type(passwordBox(), " correct horse  battery ");
    await user.click(screen.getByRole("button", { name: "Make a key" }));

    await newKeyBox("Deploy script");
    expect(api.to(MAKE).map((call) => call.body)).toEqual([
      { name: "Deploy script", password: " correct horse  battery " },
    ]);
  });

  it("asks for a password when there is none, and sends nothing", async () => {
    const api = asAda(keyList([], 2));
    const user = open("/account");
    await user.type(await screen.findByLabelText("Name"), "Deploy script");

    await user.click(screen.getByRole("button", { name: "Make a key" }));

    const box = passwordBox();
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveAccessibleDescription(
      expect.stringContaining("Enter your password."),
    );
    expect(box).toHaveFocus();
    expect(screen.getByLabelText("Name")).not.toHaveAttribute("aria-invalid");
    await afterAMoment();
    expect(api.to(MAKE)).toHaveLength(0);
  });

  it("says both when neither the name nor the password is given, with the keyboard on the name's box", async () => {
    const api = asAda(keyList([], 2));
    const user = open("/account");
    const name = await screen.findByLabelText("Name");

    await user.click(screen.getByRole("button", { name: "Make a key" }));

    expect(name).toHaveAccessibleDescription(
      expect.stringContaining("Give the key a name."),
    );
    expect(passwordBox()).toHaveAccessibleDescription(
      expect.stringContaining("Enter your password."),
    );
    expect(name).toHaveFocus();
    await afterAMoment();
    expect(api.to(MAKE)).toHaveLength(0);
  });

  it("says a wrong one under its own box, in the API's words, with the keyboard there, and reads the keys again", async () => {
    const api = asAda(keyList([], 2)).on(MAKE, wrongPassword);
    const user = open("/account");

    await make(user, "Deploy script");

    const box = passwordBox();
    await waitFor(() => {
      expect(box).toHaveAccessibleDescription(
        expect.stringContaining("The password is wrong."),
      );
    });
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveFocus();
    // Under its box alone: not under the name's, and not in the notice.
    expect(screen.getAllByText("The password is wrong.")).toHaveLength(1);
    const name = screen.getByLabelText("Name");
    expect(name).not.toHaveAttribute("aria-invalid");
    expect(name).not.toHaveAccessibleDescription(
      expect.stringContaining("The password is wrong."),
    );
    expect(
      screen.queryByRole("textbox", { name: /Your new key/ }),
    ).not.toBeInTheDocument();
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    // What was typed stays, to be put right and sent again.
    expect(name).toHaveValue("Deploy script");
    expect(box).toHaveValue(GOOD_PASSWORD);
    // In its box, and nowhere else, while the form still stands: no attribute and no
    // text of the page holds it, as a box whose value the page set would hold it, and
    // nothing the browser keeps for the page does.
    expect(document.documentElement.outerHTML).not.toContain(GOOD_PASSWORD);
    expect(stored().join("\n")).not.toContain(GOOD_PASSWORD);
    expect(window.location.href).not.toContain(
      encodeURIComponent(GOOD_PASSWORD),
    );
  });

  it("is in no box of the page once the key is made, nor in what the browser keeps, and both boxes are empty after Done", async () => {
    const made = madeKey({ name: "Deploy script" });
    asAda(keyList([], 2), keyList([asListed(made)], 2)).on(MAKE, () =>
      json(201, made),
    );
    const user = open("/account");

    await make(user, "Deploy script");
    await newKeyBox("Deploy script");
    await waitFor(() => {
      expect(namesListed()).toEqual(["Deploy script"]);
    });

    expect(screen.queryByDisplayValue(GOOD_PASSWORD)).not.toBeInTheDocument();
    expect(document.documentElement.outerHTML).not.toContain(GOOD_PASSWORD);
    expect(stored().join("\n")).not.toContain(GOOD_PASSWORD);
    expect(window.location.href).not.toContain(
      encodeURIComponent(GOOD_PASSWORD),
    );

    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(screen.getByLabelText("Name")).toHaveValue("");
    expect(passwordBox()).toHaveValue("");
    expect(screen.queryByDisplayValue(GOOD_PASSWORD)).not.toBeInTheDocument();
    expect(stored().join("\n")).not.toContain(GOOD_PASSWORD);
  });
});

describe("making a key that goes wrong", () => {
  it("is sent once, however often the button is pressed meanwhile", async () => {
    const made = madeKey({ name: "Deploy script" });
    const answer = later(() => json(201, made));
    const api = asAda(keyList([], 2)).on(MAKE, answer.answer);
    const user = open("/account");

    await make(user, "Deploy script");
    const busy = await screen.findByRole("button", { name: "Making…" });
    expect(busy).toBeDisabled();
    await user.click(busy);
    await user.type(screen.getByLabelText("Name"), "{Enter}");

    expect(api.to(MAKE)).toHaveLength(1);
    answer.release();
    expect(await newKeyBox("Deploy script")).toHaveValue(made.key);
    expect(api.to(MAKE)).toHaveLength(1);
  });

  it("is sent once when a script sends its form again meanwhile, past the button", async () => {
    const made = madeKey({ name: "Deploy script" });
    const answer = later(() => json(201, made));
    const api = asAda(keyList([], 2)).on(MAKE, answer.answer);
    const user = open("/account");
    await make(user, "Deploy script");
    const busy = await screen.findByRole("button", { name: "Making…" });

    // As a browser's extension may: a `submit` sent to the form itself, which no
    // disabled button holds back. The form's own guard does.
    fireEvent.submit(formOf(busy));
    answer.release();

    expect(await newKeyBox("Deploy script")).toHaveValue(made.key);
    await afterAMoment();
    expect(api.to(MAKE)).toHaveLength(1);
  });

  it("says a failure that is no refusal of the name, and reads the keys again all the same", async () => {
    const api = asAda(keyList([], 2)).on(MAKE, () => {
      throw new TypeError("fetch failed");
    });
    const user = open("/account");

    await make(user, "Deploy script");

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    const box = screen.getByLabelText("Name");
    expect(box).not.toHaveAttribute("aria-invalid");
    expect(
      screen.getByRole("button", { name: "Make a key" }),
    ).not.toBeDisabled();
    // The name is still there, with the keyboard on it: to be sent again.
    expect(box).toHaveValue("Deploy script");
    expect(box).toHaveFocus();
  });

  it("says too many password attempts in the section's notice, under no box, with the keyboard on the name's", async () => {
    const words = "Too many password attempts. Try again in 6 minutes.";
    const api = asAda(keyList([], 2)).on(MAKE, () =>
      problem(429, words, { retry_after: 360 }),
    );
    const user = open("/account");

    await make(user, "Deploy script");

    expect(await screen.findByText(words)).toBeVisible();
    expect(screen.getAllByText(words)).toHaveLength(1);
    const name = screen.getByLabelText("Name");
    expect(name).not.toHaveAttribute("aria-invalid");
    expect(passwordBox()).not.toHaveAttribute("aria-invalid");
    expect(name).toHaveFocus();
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    expect(name).toHaveValue("Deploy script");
    expect(passwordBox()).toHaveValue(GOOD_PASSWORD);
  });

  it("starts a new session when this one turns out to have ended", async () => {
    const ended = () =>
      problem(
        401,
        "This needs a session. Start one with POST /api/session/guest.",
      );
    const api = fakeApi()
      .on(
        SESSION,
        () => json(200, ADA),
        () => json(201, GUEST),
      )
      .on(KEYS, () => json(200, keyList([], 2)), ended)
      .on(MAKE, ended);
    const user = open("/account");

    await make(user, "Deploy script");

    expect(await screen.findByText("Your session has ended.")).toBeVisible();
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    // One notice, whatever else ended with the session.
    expect(screen.getAllByText("Your session has ended.")).toHaveLength(1);
    await user.click(
      screen.getByRole("button", { name: "Start a new session" }),
    );

    expect(
      await within(screen.getByRole("banner")).findByRole("link", {
        name: "Log in",
      }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
    expect(api.to(SESSION)).toHaveLength(2);
  });
});

describe("revoking a key", () => {
  it("asks first, and takes no for an answer, from Cancel and from Escape", async () => {
    const api = asAda(keyList(THREE, 3)).on(REVOKE, done);
    const user = open("/account");
    const revoke = await screen.findByRole("button", {
      name: "Revoke “Apple”",
    });

    await user.click(revoke);

    const question = screen.getByRole("group", { name: "Revoke “Apple”?" });
    expect(question).toHaveTextContent(
      "AppleRevoke this key? Whatever uses it is refused from then on, and it can’t be brought back.",
    );
    const cancel = within(question).getByRole("button", { name: "Cancel" });
    expect(cancel).toHaveFocus();
    await user.click(cancel);

    expect(
      screen.queryByRole("group", { name: "Revoke “Apple”?" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Revoke “Apple”" }),
    ).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Revoke “Apple”" }));
    await user.keyboard("{Escape}");

    expect(
      screen.queryByRole("group", { name: "Revoke “Apple”?" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Revoke “Apple”" }),
    ).toHaveFocus();
    expect(api.to(REVOKE)).toHaveLength(0);
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
  });

  it("keeps Escape to itself: the list of conversations over a narrow window stays", async () => {
    narrowWindow();
    asAda(keyList(THREE, 3));
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Conversations" }),
    );
    await screen.findByRole("navigation", { name: "Conversations" });
    await user.click(screen.getByRole("button", { name: "Revoke “Apple”" }));

    await user.keyboard("{Escape}");

    expect(
      screen.queryByRole("group", { name: "Revoke “Apple”?" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("navigation", { name: "Conversations" }),
    ).toBeInTheDocument();
  });

  it("revokes it once, keeps its row until the keys read again say it is gone, then puts the keyboard on the next key's", async () => {
    const reading = later(() => json(200, keyList([MANGO, ZEBRA], 3)));
    const api = fakeApi()
      .on(SESSION, () => json(200, ADA))
      .on(KEYS, () => json(200, keyList(THREE, 3)), reading.answer)
      .on(REVOKE, done);
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    expect(api.to(REVOKE)).toHaveLength(1);
    expect(api.to(REVOKE)[0]?.path).toBe(`/api/keys/${APPLE.id}`);
    // Revoked on the server; the page shows it gone once the list says so.
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
    expect(screen.getByRole("button", { name: "Revoking…" })).toBeDisabled();

    reading.release();

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango", "Zebra"]);
    });
    expect(
      screen.getByRole("button", { name: "Revoke “Zebra”" }),
    ).toHaveFocus();
    expect(api.to(REVOKE)).toHaveLength(1);
  });

  it("puts the keyboard on the key before when the last one goes, and on the heading when none is left", async () => {
    const api = fakeApi().on(SESSION, () => json(200, ADA));
    const left = (): ApiKey[] =>
      [MANGO, APPLE].filter(
        (key) => !api.to(REVOKE).some((call) => call.path.endsWith(key.id)),
      );
    api.on(KEYS, () => json(200, keyList(left(), 2))).on(REVOKE, done);
    const user = open("/account");

    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );
    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango"]);
    });
    expect(
      screen.getByRole("button", { name: "Revoke “Mango”" }),
    ).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Revoke “Mango”" }));
    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(namesListed()).toEqual([]);
    });
    expect(heading()).toHaveFocus();
  });

  it("takes a key that was revoked already for one revoked now, and says nothing of it", async () => {
    const api = asAda(keyList(THREE, 3), keyList([MANGO, ZEBRA], 3)).on(
      REVOKE,
      () =>
        problem(
          404,
          "You have no API key with this id, or it is revoked already.",
        ),
    );
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango", "Zebra"]);
    });
    expect(api.to(KEYS)).toHaveLength(2);
    expect(
      screen.queryByText(
        "You have no API key with this id, or it is revoked already.",
      ),
    ).not.toBeInTheDocument();
    expect(
      within(await section()).queryByRole("status"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Revoke “Zebra”" }),
    ).toHaveFocus();
  });

  it("says nothing of a key that was revoked already when the keys can't be read after it either", async () => {
    asAda(keyList(THREE, 3))
      .on(
        KEYS,
        () => json(200, keyList(THREE, 3)),
        () => {
          throw new TypeError("fetch failed");
        },
      )
      .on(REVOKE, () =>
        problem(
          404,
          "You have no API key with this id, or it is revoked already.",
        ),
      );
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    // What went wrong is the reading: the key is as revoked as was asked for.
    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        "You have no API key with this id, or it is revoked already.",
      ),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("puts the keyboard on the heading when the key after it has a question of its own open", async () => {
    asAda(keyList([MANGO, APPLE], 3), keyList([APPLE], 3)).on(REVOKE, done);
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );
    await user.click(screen.getByRole("button", { name: "Revoke “Mango”" }));

    await user.click(
      within(screen.getByRole("group", { name: "Revoke “Mango”?" })).getByRole(
        "button",
        { name: "Revoke" },
      ),
    );

    await waitFor(() => {
      expect(namesListed()).toEqual(["Apple"]);
    });
    // Apple's own button isn't on the page while its question is.
    expect(
      screen.getByRole("group", { name: "Revoke “Apple”?" }),
    ).toBeInTheDocument();
    expect(heading()).toHaveFocus();
  });

  it("says what went wrong otherwise, and keeps the row, with the keyboard back on its button", async () => {
    const api = asAda(keyList(THREE, 3)).on(REVOKE, () => {
      throw new TypeError("fetch failed");
    });
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("group", { name: "Revoke “Apple”?" }),
    ).not.toBeInTheDocument();
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Revoke “Apple”" }),
      ).toHaveFocus();
    });
    expect(api.to(REVOKE)).toHaveLength(1);
    // Read again all the same: the key is there, by what the API says now.
    expect(api.to(KEYS)).toHaveLength(2);
  });

  it("takes a key for revoked when its answer never arrived and the keys read again don't list it", async () => {
    const api = asAda(keyList(THREE, 3), keyList([MANGO, ZEBRA], 3)).on(
      REVOKE,
      () => {
        throw new TypeError("fetch failed");
      },
    );
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango", "Zebra"]);
    });
    expect(api.to(KEYS)).toHaveLength(2);
    // Gone is what was asked for: nothing is said of the answer that was lost.
    expect(
      screen.queryByText(/Actio's server can't be reached/),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Revoke “Zebra”" }),
    ).toHaveFocus();
  });

  it("keeps what was read before, and the row, when the keys can't be read after it", async () => {
    const api = asAda(keyList(THREE, 3))
      .on(
        KEYS,
        () => json(200, keyList(THREE, 3)),
        () => {
          throw new TypeError("fetch failed");
        },
      )
      .on(REVOKE, done);
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Apple”" }),
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
    // Revoked on the server, it is still listed: the page shows what it read last.
    expect(api.to(REVOKE)).toHaveLength(1);
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Revoke “Apple”" }),
      ).toHaveFocus();
    });
  });
});

describe("revoking a key, and the revoked keys", () => {
  /** APPLE, as the list says it once it is revoked. */
  const APPLE_REVOKED = revokedKey({ ...APPLE, revoked_at: NOON });

  /** The fake API of an account with THREE keys and PEAR revoked, which revokes APPLE:
   * the reading after it, held until the test releases it, lists APPLE among the
   * revoked, first. */
  function revokingApple() {
    const reading = later(() =>
      json(200, keyList([MANGO, ZEBRA], 3, [APPLE_REVOKED, PEAR])),
    );
    const api = fakeApi()
      .on(SESSION, () => json(200, ADA))
      .on(KEYS, () => json(200, keyList(THREE, 3, [PEAR])), reading.answer)
      .on(REVOKE, done);
    return { api, reading };
  }

  it("lists the key among the revoked once the reading after it says so, first, and leaves them hidden meanwhile", async () => {
    const { api, reading } = revokingApple();
    const user = open("/account");
    const button = await revokedButton();
    await user.click(screen.getByRole("button", { name: "Revoke “Apple”" }));

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    // Revoked on the server: the page shows it so once the list says so.
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
    expect(revokedOnThePage()).toEqual(["Pear"]);

    reading.release();

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango", "Zebra"]);
    });
    expect(
      screen.getByRole("button", { name: "Revoke “Zebra”" }),
    ).toHaveFocus();
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(revokedShown()).toEqual([]);

    await user.click(button);

    expect(revokedShown()).toEqual(["Apple", "Pear"]);
  });

  it("keeps the revoked keys shown through the reading after a revoking, with the key among them", async () => {
    const { reading } = revokingApple();
    const user = open("/account");
    const button = await revokedButton();
    await user.click(button);
    expect(revokedShown()).toEqual(["Pear"]);
    await user.click(screen.getByRole("button", { name: "Revoke “Apple”" }));
    await user.click(screen.getByRole("button", { name: "Revoke" }));

    reading.release();

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango", "Zebra"]);
    });
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(revokedShown()).toEqual(["Apple", "Pear"]);
    // The keyboard goes where it goes after any revoking.
    expect(
      screen.getByRole("button", { name: "Revoke “Zebra”" }),
    ).toHaveFocus();
  });

  it("brings the button, hidden, with the reading that lists the first key revoked, and puts the keyboard on the heading when no key is left", async () => {
    const reading = later(() =>
      json(200, keyList([], 2, [revokedKey({ ...MANGO, revoked_at: NOON })])),
    );
    const api = fakeApi()
      .on(SESSION, () => json(200, ADA))
      .on(KEYS, () => json(200, keyList([MANGO], 2)), reading.answer)
      .on(REVOKE, done);
    const user = open("/account");
    await user.click(
      await screen.findByRole("button", { name: "Revoke “Mango”" }),
    );
    await user.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() => {
      expect(api.to(KEYS)).toHaveLength(2);
    });
    expect(
      screen.queryByRole("button", { name: "Revoked keys", hidden: true }),
    ).not.toBeInTheDocument();

    reading.release();

    await waitFor(() => {
      expect(namesListed()).toEqual([]);
    });
    const button = screen.getByRole("button", { name: "Revoked keys" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(revokedShown()).toEqual([]);
    expect(heading()).toHaveFocus();

    await user.click(button);

    expect(revokedShown()).toEqual(["Mango"]);
  });

  it("keeps the revoked keys as read before, shown, when the keys can't be read after a revoking", async () => {
    asAda()
      .on(
        KEYS,
        () => json(200, keyList(THREE, 3, [PEAR, FIG])),
        () => {
          throw new TypeError("fetch failed");
        },
      )
      .on(REVOKE, done);
    const user = open("/account");
    const button = await revokedButton();
    await user.click(button);
    await user.click(screen.getByRole("button", { name: "Revoke “Apple”" }));

    await user.click(screen.getByRole("button", { name: "Revoke" }));

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(namesListed()).toEqual(["Mango", "Apple", "Zebra"]);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(revokedShown()).toEqual(["Pear", "Fig"]);
  });
});

describe("reading the keys", () => {
  it("says when they couldn't be read, and reads them again at Try again", async () => {
    const api = fakeApi()
      .on(SESSION, () => json(200, ADA))
      .on(
        KEYS,
        () => {
          throw new TypeError("fetch failed");
        },
        () => json(200, keyList([MANGO], 2)),
      );
    const user = open("/account");

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Reading your keys…")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango"]);
    });
    expect(
      screen.queryByText(/Actio's server can't be reached/),
    ).not.toBeInTheDocument();
    expect(api.to(KEYS)).toHaveLength(2);
    // The button went with its notice: the keyboard is on the heading, which shows it
    // where the browser says that it is to be shown, as a button does.
    expect(heading()).toHaveFocus();
    expect(heading()).toHaveClass(
      "focus-visible:outline-2",
      "focus-visible:outline-offset-2",
      "focus-visible:outline-ring",
    );
  });

  it("reads them anew for the next session, and shows nothing of the last one's meanwhile", async () => {
    // Meanwhile the account got another key, made in another browser: what the page
    // read during the earlier session is of no use.
    const reading = later(() => json(200, keyList([MANGO, APPLE], 2)));
    const api = fakeApi()
      .on(
        SESSION,
        () => json(200, ADA),
        () => json(201, GUEST),
      )
      .on(KEYS, () => json(200, keyList([MANGO], 2)), reading.answer)
      .on(LOG_OUT, done)
      .on(LOG_IN, () => json(200, ADA));
    const user = open("/account");
    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango"]);
    });
    await user.click(screen.getByRole("button", { name: "Log out" }));
    const header = screen.getByRole("banner");
    await user.click(
      await within(header).findByRole("link", { name: "Log in" }),
    );
    await user.type(
      await screen.findByLabelText("Email address"),
      "ada@example.com",
    );
    await user.type(
      screen.getByLabelText("Password"),
      `${GOOD_PASSWORD}{Enter}`,
    );
    await user.click(
      await within(header).findByRole("link", {
        name: `Account: ${ADA.email ?? ""}`,
      }),
    );

    const keys = await section();
    expect(within(keys).getByRole("status")).toHaveTextContent(
      "Reading your keys…",
    );
    expect(namesListed()).toEqual([]);

    reading.release();

    await waitFor(() => {
      expect(namesListed()).toEqual(["Mango", "Apple"]);
    });
    expect(api.to(KEYS)).toHaveLength(2);
  });
});
