// The instructions' place on the page, and the link that leads there (ADR 0098, revision
// "the instructions' place in the page"), driven as a person would: through the whole
// page, against the fake API (tests/fake-api.ts). And, last, the styles to choose from
// there (ADR 0099). The words of the count, and of what a save kept, are
// lib/instructions.test.ts's.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Me, Style } from "@/lib/api/client";
import { SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  account,
  fakeApi,
  GUEST,
  instructions,
  json,
  later,
  listed,
  problem,
  summary,
  usage,
} from "@/tests/fake-api";
import type { Answer, FakeApi } from "@/tests/fake-api";
import { narrowWindow, open, returnToWindow } from "@/tests/open";

const SESSION = "POST /api/session/guest";
const SIGN_UP = "POST /api/account";
const LOG_IN = "POST /api/session";
const USAGE = "GET /api/usage";
const LIST = "GET /api/conversations";
const KEYS = "GET /api/keys";
const READ = "GET /api/instructions";
const SAVE = "PUT /api/instructions";

const ADA = account();
const PLACE = "/instructions";
const TURKISH = "Always answer in Turkish.";
const SHORT = "Keep every answer to two sentences.";

const SAVED = "Your instructions are saved. They hold from your next question.";
const NONE_NOW = "You have no instructions now.";
const TOO_LONG = "Use at most 2,000 characters.";
const READING = "Reading your instructions…";
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";
const HINT =
  "They are part of every question: they count towards what it costs, and take room in the model’s context window.";

const unreachable = (): Response => {
  throw new TypeError("fetch failed");
};
const ended = (): Response =>
  problem(401, "This needs a session. Start one with POST /api/session/guest.");
const saying =
  (text: string, style?: Style): Answer =>
  () =>
    json(200, instructions(text, style));

function main(): HTMLElement {
  return screen.getByRole("main");
}

/** The box, once the place shows it. */
function theBox(): Promise<HTMLElement> {
  return screen.findByLabelText("Instructions");
}

function box(): HTMLElement {
  return screen.getByLabelText("Instructions");
}

function noBox(): HTMLElement | null {
  return screen.queryByLabelText("Instructions");
}

function saveButton(): HTMLElement {
  return screen.getByRole("button", { name: "Save" });
}

/** The form around the box. */
function theForm(): HTMLFormElement {
  const form = box().closest("form");
  if (form === null) {
    throw new Error("The box is in no form.");
  }
  return form;
}

/** Put `text` in the place of what the box holds, in one go, as a paste does. */
async function put(user: UserEvent, text: string): Promise<void> {
  await user.clear(await theBox());
  if (text !== "") {
    await user.click(box());
    await user.paste(text);
  }
}

/** What each save sent, in the order they were made. */
function sent(api: FakeApi): unknown[] {
  return api.to(SAVE).map((call) => call.body);
}

/** The link under the list of conversations. */
function theLink(): Promise<HTMLElement> {
  return screen.findByRole("link", { name: "Instructions" });
}

/** The part under the list that a link stands in: what comes and goes there are its
 * neighbours. */
function partOf(link: HTMLElement): HTMLElement {
  if (link.parentElement === null) {
    throw new Error("The link stands in nothing.");
  }
  return link.parentElement;
}

/** The text's arrival in the box, unheard: the browser's own editing, which goes past
 * React's note of what the box holds and tells nobody yet, as in
 * components/chat/composer.test.tsx. */
function arrives(element: HTMLElement, text: string): void {
  Object.getOwnPropertyDescriptor(
    HTMLTextAreaElement.prototype,
    "value",
  )?.set?.call(element, text);
}

/** Give the page a moment, when nothing is to change: whatever it does takes it
 * milliseconds. */
async function aMoment(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, 100);
      }),
  );
}

/** The window is returned to long after what is on the page was read, for a page opened
 * with its timers by hand (`timersByHand`), as in components/sidebar/search.test.tsx: SWR
 * reads nothing at a return that comes within two seconds of the last answer, which it
 * counts by a timer, nor within five of the return before it, which it counts by the
 * clock. So a reading that a return asks for says too that the one before it was over. */
async function returnMuchLater(): Promise<void> {
  await timersPass(10 * SECOND);
  const then = Date.now() + 10 * SECOND;
  vi.spyOn(Date, "now").mockReturnValue(then);
  await returnToWindow();
}

const WHO: [string, Me][] = [
  ["a guest", GUEST],
  ["an account", ADA],
];

describe("the link to the instructions", () => {
  it.each(WHO)(
    "is there for %s in each draw that shows the list, before the usage is read",
    async (_, me) => {
      const counts = later(() => json(200, usage()));
      fakeApi()
        .on(SESSION, () => json(200, me))
        .on(USAGE, counts.answer);
      // At each change of the page with the list on it: whether the link is there.
      const there: boolean[] = [];

      open("/", {
        onCommit: () => {
          if (screen.queryByRole("navigation") !== null) {
            there.push(
              screen.queryByRole("link", { name: "Instructions" }) !== null,
            );
          }
        },
      });

      expect(await theLink()).toHaveAttribute("href", PLACE);
      expect(there.length).toBeGreaterThan(0);
      expect(there).not.toContain(false);
      expect(screen.queryByRole("region", { name: "Usage" })).toBeNull();
      counts.release();
      await screen.findByRole("region", { name: "Usage" });
    },
  );

  it("is there when the usage can't be read", async () => {
    fakeApi().on(USAGE, unreachable);

    open();

    expect(
      await screen.findByText("Your usage can’t be read right now."),
    ).toBeInTheDocument();
    expect(await theLink()).toBeInTheDocument();
  });

  it("stands right above the choice of light or dark, which is last, and nothing that arrives comes under it", async () => {
    const counts = later(() => json(200, usage(undefined, { inbox: true })));
    fakeApi()
      .on(LIST, () =>
        json(
          200,
          listed([summary("01900000-0000-7000-8000-0000000000c2", "Tyres")]),
        ),
      )
      .on(USAGE, counts.answer);
    open();
    const link = await theLink();
    const theme = screen.getByRole("group", { name: "Theme" });
    const under = () => partOf(link).nextElementSibling;
    expect(under()).toContainElement(theme);
    expect(under()?.nextElementSibling).toBeNull();

    counts.release();
    const inbox = await screen.findByRole("link", { name: "Inbox" });

    // The inbox's link, the meter and the guest's note, each before it, and it isn't in
    // the list, which holds conversations and nothing else.
    const following = Node.DOCUMENT_POSITION_FOLLOWING;
    for (const before of [
      inbox,
      await screen.findByRole("region", { name: "Usage" }),
      screen.getByText(/You are a guest/),
    ]) {
      expect(before.compareDocumentPosition(link) & following).toBeTruthy();
    }
    expect(under()).toContainElement(theme);
    expect(under()?.nextElementSibling).toBeNull();
    const list = screen.getByRole("navigation", { name: "Conversations" });
    expect(await within(list).findAllByRole("link")).toHaveLength(1);
  });

  it("leads to the place without a page load, is the current page there as the inbox's link is at the inbox, and keeps the keyboard beside the chat", async () => {
    fakeApi().on(USAGE, () => json(200, usage(undefined, { inbox: true })));
    const user = open();
    const link = await theLink();
    expect(link).not.toHaveAttribute("aria-current");

    await user.click(link);

    // The simulated browser can't load a page: the address changed by the app alone.
    expect(window.location.pathname).toBe(PLACE);
    expect(await theBox()).toBeInTheDocument();
    expect(document.title).toBe("Your instructions · Actio");
    expect(link).toHaveAttribute("aria-current", "page");
    expect(link).toHaveFocus();
    // Drawn as that one is, by the same classes: e2e/forced-colours.spec.ts looks at what
    // the styles make of them.
    const inbox = await screen.findByRole("link", { name: "Inbox" });
    expect(inbox).not.toHaveAttribute("aria-current");
    expect(link.className).toBe(inbox.className);

    await user.click(screen.getByRole("button", { name: "New chat" }));

    expect(link).not.toHaveAttribute("aria-current");
  });

  it("puts away the list that lies over a narrow window's chat, with the keyboard on the page's main", async () => {
    narrowWindow();
    fakeApi();
    const user = open();
    await user.click(
      await screen.findByRole("button", { name: "Conversations" }),
    );

    await user.click(await theLink());

    expect(await theBox()).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Conversations" }),
    ).not.toBeInTheDocument();
    expect(main()).toHaveFocus();
  });
});

describe("the instructions' place", () => {
  it("tells a guest what the instructions are for and what becomes of theirs, and leads to signing up", async () => {
    fakeApi();
    const user = open(PLACE);

    await theBox();
    const place = screen.getByRole("region", { name: "Your instructions" });
    expect(
      within(place).getByRole("heading", {
        level: 2,
        name: "Your instructions",
      }),
    ).toBeInTheDocument();
    const [about, asGuest] = place.querySelectorAll(":scope > p");
    expect(about?.textContent).toBe(
      "What you write here is told to the model with every question you ask in the chat, in all of your conversations: how you want to be answered, or what it should know about you. For example, “Always answer in Turkish.” The style you choose is told with it.",
    );
    expect(asGuest?.textContent).toBe(
      "You are using Actio as a guest: your instructions and your style are kept for a day, as your conversations are. They stay yours when you sign up, and are left behind when you log in to an account you already have.",
    );
    expect(document.title).toBe("Your instructions · Actio");

    await user.click(within(place).getByRole("link", { name: "sign up" }));

    expect(window.location.pathname).toBe("/signup");
    // The link went with the place: the keyboard is on what held it.
    expect(main()).toHaveFocus();
  });

  it("says nothing of a guest to an account", async () => {
    fakeApi().on(SESSION, () => json(200, ADA));

    open(PLACE);

    await theBox();
    expect(
      within(main()).getByText(/What you write here is told to the model/),
    ).toBeInTheDocument();
    expect(within(main()).queryByText(/guest/)).not.toBeInTheDocument();
  });

  it("shows what stands anywhere while the session is starting, and asks nothing before it is known", async () => {
    const session = later(() => json(200, ADA));
    const api = fakeApi().on(SESSION, session.answer);

    open(PLACE);

    await waitFor(() => {
      expect(api.to(SESSION)).toHaveLength(1);
    });
    expect(within(main()).getByRole("status")).toHaveTextContent("Starting…");
    expect(main().textContent).toBe("Starting…");
    expect(api.to(READ)).toHaveLength(0);

    session.release();

    expect(await theBox()).toBeInTheDocument();
    expect(api.to(READ)).toHaveLength(1);
  });

  it("shows why there is no session where none could be started, and asks nothing", async () => {
    const api = fakeApi().on(SESSION, unreachable, () => json(201, GUEST));
    const user = open(PLACE);

    expect(
      await screen.findByText("Actio couldn’t start a session for you."),
    ).toBeInTheDocument();
    expect(noBox()).not.toBeInTheDocument();
    expect(api.to(READ)).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await theBox()).toBeInTheDocument();
  });

  it("alone asks for the instructions: neither the chat nor the account's place does", async () => {
    const api = fakeApi().on(SESSION, () => json(200, ADA));
    const user = open();
    await screen.findByLabelText("Message");
    await screen.findByRole("region", { name: "Usage" });
    await user.click(screen.getByRole("link", { name: /^Account: / }));
    await screen.findByText(/Your plan allows none/);
    expect(api.to(KEYS)).toHaveLength(1);
    expect(api.to(READ)).toHaveLength(0);

    await user.click(await theLink());

    await theBox();
    expect(api.to(READ)).toHaveLength(1);
  });

  it("is come back to by a guest who logs in from it, with the account's own there and nothing of the guest's", async () => {
    const api = fakeApi()
      .on(READ, saying(TURKISH), saying(SHORT))
      .on(LOG_IN, () => json(200, ADA));
    const user = open(PLACE);
    await user.type(await theBox(), " And be brief.");

    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Log in" }),
    );
    await user.type(
      await screen.findByLabelText("Email address"),
      "ada@example.com",
    );
    await user.type(
      screen.getByLabelText("Password"),
      "correct horse battery{Enter}",
    );

    expect(await theBox()).toHaveValue(SHORT);
    expect(window.location.pathname).toBe(PLACE);
    expect(within(main()).queryByText(/guest/)).not.toBeInTheDocument();
    expect(api.to(READ)).toHaveLength(2);
    expect(api.to(SAVE)).toHaveLength(0);
  });

  it("keeps a guest's save that is answered after the login out of the account's place", async () => {
    const saving = later(saying(`${TURKISH} And be brief.`));
    const api = fakeApi()
      .on(READ, saying(TURKISH), saying(SHORT))
      .on(SAVE, saving.answer)
      .on(LOG_IN, () => json(200, ADA));
    const user = open(PLACE);
    await user.type(await theBox(), " And be brief.");
    await user.click(saveButton());
    await screen.findByRole("button", { name: "Saving…" });

    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Log in" }),
    );
    await user.type(
      await screen.findByLabelText("Email address"),
      "ada@example.com",
    );
    await user.type(
      screen.getByLabelText("Password"),
      "correct horse battery{Enter}",
    );
    expect(await theBox()).toHaveValue(SHORT);

    saving.release();
    await aMoment();

    // The guest's text is held under the guest's session, which nothing reads any more.
    expect(box()).toHaveValue(SHORT);
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
    expect(api.to(SAVE)).toHaveLength(1);
    expect(api.to(READ)).toHaveLength(2);
  });

  it("is come back to by a guest who signs up from it, with what was kept, read again", async () => {
    const api = fakeApi()
      .on(READ, saying(TURKISH))
      .on(SIGN_UP, () => json(201, account({ id: GUEST.id })));
    const user = open(PLACE);
    await theBox();

    await user.click(within(main()).getByRole("link", { name: "sign up" }));
    await user.type(
      await screen.findByLabelText("Email address"),
      "ada@example.com",
    );
    await user.type(
      screen.getByLabelText("Password"),
      "correct horse battery{Enter}",
    );

    expect(await theBox()).toHaveValue(TURKISH);
    expect(window.location.pathname).toBe(PLACE);
    expect(api.to(READ)).toHaveLength(2);
  });
});

describe("reading the instructions", () => {
  it("says that it reads them, with no box, until they are read, and then holds them", async () => {
    const reading = later(saying(TURKISH));
    fakeApi().on(READ, reading.answer);

    open(PLACE);

    expect(await screen.findByText(READING)).toHaveAttribute("role", "status");
    expect(noBox()).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();

    reading.release();

    expect(await theBox()).toHaveValue(TURKISH);
    expect(screen.queryByText(READING)).not.toBeInTheDocument();
  });

  it("shows an empty box where there are none", async () => {
    fakeApi();

    open(PLACE);

    expect(await theBox()).toHaveValue("");
    expect(screen.getByText("2,000 characters left")).toBeInTheDocument();
  });

  it("says when they couldn't be read, and reads them at Try again, with the keyboard on the box", async () => {
    const again = later(unreachable);
    const api = fakeApi().on(READ, unreachable, again.answer, saying(TURKISH));
    const user = open(PLACE);
    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();
    expect(noBox()).not.toBeInTheDocument();
    expect(screen.queryByText(READING)).not.toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Try again" });

    // Still unread, once that reading has failed too: the notice and its button stay,
    // with the keyboard.
    await user.click(button);
    await waitFor(() => {
      expect(api.to(READ)).toHaveLength(2);
    });
    again.release();
    await aMoment();
    expect(button).toBeInTheDocument();
    expect(button).toHaveFocus();

    await user.click(button);

    expect(await theBox()).toHaveValue(TURKISH);
    expect(screen.queryByText(UNREACHABLE)).not.toBeInTheDocument();
    expect(box()).toHaveFocus();
  });

  it("leaves the keyboard where it was put while they were read again", async () => {
    const again = later(saying(TURKISH));
    fakeApi().on(READ, unreachable, again.answer);
    const user = open(PLACE);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    const search = screen.getByRole("searchbox");
    await user.click(search);

    again.release();

    expect(await theBox()).toHaveValue(TURKISH);
    expect(search).toHaveFocus();
  });

  it("offers a new session where this one has ended", async () => {
    const api = fakeApi().on(READ, ended);
    const user = open(PLACE);
    expect(
      await screen.findByText("Your session has ended."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();

    await user.click(
      screen.getByRole("button", { name: "Start a new session" }),
    );

    await waitFor(() => {
      expect(api.to(SESSION)).toHaveLength(2);
    });
    expect(window.location.pathname).toBe("/");
    expect(main()).toHaveFocus();
  });

  it("counts a line's end that a program kept as two characters as the one it is in the box", async () => {
    fakeApi().on(READ, saying("One.\r\nTwo.\rThree."));

    open(PLACE);

    expect(await theBox()).toHaveValue("One.\nTwo.\nThree.");
    expect(screen.getByText("1,984 characters left")).toBeInTheDocument();
  });
});

describe("the count under the box", () => {
  it("follows what is typed, pasted and cut, and describes the box with the hint before it", async () => {
    fakeApi().on(READ, saying("Hello"));
    const user = open(PLACE);
    expect(await theBox()).toHaveAccessibleDescription(
      `${HINT} 1,995 characters left`,
    );

    await user.type(box(), " you");
    expect(screen.getByText("1,991 characters left")).toBeInTheDocument();

    await user.paste("!".repeat(1_990));
    expect(screen.getByText("1 character left")).toBeInTheDocument();
    await user.paste("!");
    expect(screen.getByText("No characters left")).toBeInTheDocument();
    await user.keyboard("!");
    expect(screen.getByText("1 character too many")).toBeInTheDocument();
    expect(box()).toHaveAccessibleDescription(`${HINT} 1 character too many`);

    box().focus();
    (box() as HTMLTextAreaElement).select();
    await user.cut();
    expect(box()).toHaveValue("");
    expect(screen.getByText("2,000 characters left")).toBeInTheDocument();
  });

  it("counts an emoji once, as the API does", async () => {
    fakeApi();
    const user = open(PLACE);

    await put(user, "😀".repeat(3));

    expect(box()).toHaveValue("😀😀😀");
    expect(screen.getByText("1,997 characters left")).toBeInTheDocument();
  });

  it("is told to nobody as it changes", async () => {
    fakeApi();

    open(PLACE);

    await theBox();
    const count = screen.getByText("2,000 characters left");
    expect(
      count.closest('[aria-live], [role="status"], [role="alert"], output'),
    ).toBeNull();
  });
});

describe("saving the instructions", () => {
  it("leaves the text to the page's own rules: no browser cuts it short or checks it", async () => {
    fakeApi();

    open(PLACE);

    expect(await theBox()).not.toHaveAttribute("maxlength");
    expect(theForm().noValidate).toBe(true);
  });

  it("sends the text as it was typed, and then holds it as it was kept, says so, and has the keyboard on the box", async () => {
    const api = fakeApi().on(READ, saying(SHORT));
    const user = open(PLACE);
    await put(user, `  ${TURKISH} \n`);
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();

    await user.click(saveButton());

    expect(await screen.findByText(SAVED)).toBeInTheDocument();
    expect(sent(api)).toEqual([{ text: `  ${TURKISH} \n`, style: null }]);
    expect(box()).toHaveValue(TURKISH);
    expect(screen.getByText("1,975 characters left")).toBeInTheDocument();
    expect(box()).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(SAVED);
    // Held from the answer: nothing is read for it.
    expect(api.to(READ)).toHaveLength(1);
  });

  it("holds what the server kept, where that is another text than was sent", async () => {
    fakeApi().on(SAVE, saying("What the server kept."));
    const user = open(PLACE);
    await put(user, TURKISH);

    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(box()).toHaveValue("What the server kept.");
  });

  it.each([
    ["an emptied box", ""],
    ["a box of white space alone", " \n "],
  ])("takes them away by %s", async (_, text) => {
    const api = fakeApi().on(READ, saying(TURKISH));
    const user = open(PLACE);
    await put(user, text);

    await user.click(saveButton());

    expect(await screen.findByText(NONE_NOW)).toBeInTheDocument();
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
    expect(sent(api)).toEqual([{ text, style: null }]);
    expect(box()).toHaveValue("");
    expect(screen.getByText("2,000 characters left")).toBeInTheDocument();
    expect(box()).toHaveFocus();
  });

  it("says that they are saved beside no other text: gone at the next change, and at the next save", async () => {
    const second = later(saying(`${TURKISH}!`));
    const third = later(saying(`${TURKISH}!`));
    fakeApi().on(SAVE, saying(TURKISH), second.answer, third.answer);
    const user = open(PLACE);
    await put(user, TURKISH);
    await user.click(saveButton());
    await screen.findByText(SAVED);

    await user.keyboard("!");
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
    // Nor again once the change is taken back.
    await user.keyboard("{Backspace}");
    expect(box()).toHaveValue(TURKISH);
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();

    await user.keyboard("!");
    await user.click(saveButton());
    expect(
      await screen.findByRole("button", { name: "Saving…" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
    second.release();
    await screen.findByText(SAVED);

    // And with nothing changed since.
    await user.click(saveButton());
    expect(
      await screen.findByRole("button", { name: "Saving…" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
    third.release();
    await screen.findByText(SAVED);
  });

  it("holds them to 2,000 characters before anything is sent, and says so under the box until they fit", async () => {
    const api = fakeApi();
    const user = open(PLACE);
    await put(user, "a".repeat(2_002));

    await user.click(saveButton());

    expect(screen.getByText(TOO_LONG)).toBeInTheDocument();
    expect(box()).toBeInvalid();
    expect(box()).toHaveAccessibleDescription(
      `${HINT} 2 characters too many ${TOO_LONG}`,
    );
    expect(box()).toHaveFocus();
    expect(box()).not.toHaveAttribute("readonly");

    // Still one too many: still wrong.
    await user.keyboard("{Backspace}");
    expect(screen.getByText("1 character too many")).toBeInTheDocument();
    expect(box()).toBeInvalid();
    await user.keyboard("{Backspace}");
    expect(screen.getByText("No characters left")).toBeInTheDocument();
    expect(screen.queryByText(TOO_LONG)).not.toBeInTheDocument();
    expect(box()).toBeValid();
    expect(sent(api)).toEqual([]);

    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(sent(api)).toEqual([{ text: "a".repeat(2_000), style: null }]);
  });

  it("sends 2,000 emoji, which are 2,000 characters to the API and 4,000 to a string's length, and not one more", async () => {
    const api = fakeApi();
    const user = open(PLACE);
    await put(user, "😀".repeat(2_001));

    await user.click(saveButton());

    expect(screen.getByText("1 character too many")).toBeInTheDocument();
    expect(screen.getByText(TOO_LONG)).toBeInTheDocument();
    expect(sent(api)).toEqual([]);

    await put(user, "😀".repeat(2_000));
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(sent(api)).toEqual([{ text: "😀".repeat(2_000), style: null }]);
  });

  it("counts the white space at the ends against the 2,000, as the API does", async () => {
    const api = fakeApi();
    const user = open(PLACE);
    await put(user, `${"a".repeat(1_999)}  `);

    await user.click(saveButton());

    expect(screen.getByText(TOO_LONG)).toBeInTheDocument();
    expect(sent(api)).toEqual([]);
  });

  it("is sent once, and the box can't be changed, nor loses the keyboard, while the answer is awaited", async () => {
    const saving = later(saying(TURKISH));
    const api = fakeApi().on(SAVE, saving.answer);
    const user = open(PLACE);
    await put(user, TURKISH);
    const form = theForm();
    box().focus();

    // Without a press on the button, so that the keyboard is on the box as it is sent.
    fireEvent.submit(form);

    const busy = await screen.findByRole("button", { name: "Saving…" });
    expect(busy).toBeDisabled();
    expect(box()).toHaveAttribute("readonly");
    expect(box()).toBeEnabled();
    expect(box()).toHaveFocus();
    await user.keyboard("?");
    expect(box()).toHaveValue(TURKISH);
    await user.click(busy);
    // As a browser's extension may: a `submit` sent to the form itself, which no disabled
    // button holds back.
    fireEvent.submit(form);

    saving.release();

    await screen.findByText(SAVED);
    expect(box()).not.toHaveAttribute("readonly");
    await aMoment();
    expect(api.to(SAVE)).toHaveLength(1);
  });

  it("leaves the keyboard where its owner has put it while the answer was awaited", async () => {
    const saving = later(saying(TURKISH));
    fakeApi().on(SAVE, saving.answer);
    const user = open(PLACE);
    await put(user, TURKISH);
    await user.click(saveButton());
    await screen.findByRole("button", { name: "Saving…" });
    const search = screen.getByRole("searchbox", {
      name: "Search the conversations",
    });
    await user.click(search);

    saving.release();

    await screen.findByText(SAVED);
    expect(box()).toHaveValue(TURKISH);
    // What they type next is the search's, and not the instructions'.
    expect(search).toHaveFocus();
  });

  it("holds what the save asked last kept, where one asked before it, and left with the place, is answered after it", async () => {
    const first = later(saying("Left with the place."));
    const api = fakeApi()
      .on(READ, saying(TURKISH))
      .on(SAVE, first.answer, saying(SHORT));
    const user = open(PLACE);
    await put(user, "Left with the place.");
    await user.click(saveButton());
    await screen.findByRole("button", { name: "Saving…" });
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByLabelText("Message");
    await user.click(await theLink());
    await put(user, SHORT);
    await user.click(saveButton());
    await screen.findByText(SAVED);

    first.release();
    await aMoment();

    expect(box()).toHaveValue(SHORT);
    expect(screen.getByText(SAVED)).toBeInTheDocument();
    expect(api.to(SAVE)).toHaveLength(2);
  });

  it("says under the box what the API refused their length for, in the page's words", async () => {
    fakeApi().on(SAVE, () =>
      problem(422, "The request doesn't have the expected form.", {
        errors: [
          {
            where: "body.text",
            problem: "String should have at most 2000 characters",
          },
        ],
      }),
    );
    const user = open(PLACE);
    await put(user, TURKISH);

    await user.click(saveButton());

    expect(await screen.findByText(TOO_LONG)).toBeInTheDocument();
    expect(box()).toBeInvalid();
    expect(box()).toHaveAccessibleDescription(
      `${HINT} 1,975 characters left ${TOO_LONG}`,
    );
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue(TURKISH);
    expect(screen.queryByText(/expected form/)).not.toBeInTheDocument();
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
  });

  it("offers a new session where this one has ended, with what was typed still there", async () => {
    const api = fakeApi().on(SAVE, ended);
    const user = open(PLACE);
    await put(user, TURKISH);

    await user.click(saveButton());

    expect(
      await screen.findByText("Your session has ended."),
    ).toBeInTheDocument();
    expect(box()).toHaveValue(TURKISH);
    expect(box()).not.toHaveAttribute("readonly");

    await user.click(
      screen.getByRole("button", { name: "Start a new session" }),
    );

    await waitFor(() => {
      expect(api.to(SESSION)).toHaveLength(2);
    });
    expect(window.location.pathname).toBe("/");
    expect(main()).toHaveFocus();
  });

  it.each<[string, Answer, string]>([
    ["no server answers", unreachable, UNREACHABLE],
    [
      "the API refuses it otherwise",
      () => problem(503, "The database can't be reached. Try again shortly."),
      "The database can't be reached. Try again shortly.",
    ],
  ])(
    "says why where %s, keeps what was typed, and saves it at the next press",
    async (_, refusal, words) => {
      const api = fakeApi().on(SAVE, refusal, saying(`${TURKISH}!`));
      const user = open(PLACE);
      await put(user, ` ${TURKISH}`);

      await user.click(saveButton());

      expect(await screen.findByText(words)).toBeInTheDocument();
      expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
      // "Save" is the way to try again.
      expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
      expect(box()).toHaveValue(` ${TURKISH}`);
      expect(box()).toBeValid();
      expect(box()).toHaveFocus();
      await user.keyboard("!");
      expect(box()).toHaveValue(` ${TURKISH}!`);

      await user.click(saveButton());

      expect(await screen.findByText(SAVED)).toBeInTheDocument();
      expect(screen.queryByText(words)).not.toBeInTheDocument();
      expect(sent(api)).toEqual([
        { text: ` ${TURKISH}`, style: null },
        { text: ` ${TURKISH}!`, style: null },
      ]);
    },
  );

  it("sends the text as the box holds it, also where the page has heard of only a part of it", async () => {
    const api = fakeApi();
    const user = open(PLACE);
    await put(user, "Always answer");

    arrives(box(), TURKISH);
    fireEvent.submit(theForm());

    await screen.findByText(SAVED);
    expect(sent(api)).toEqual([{ text: TURKISH, style: null }]);
    expect(box()).toHaveValue(TURKISH);
  });

  it("goes on counting the words it first heard of at a save, where that save failed", async () => {
    fakeApi().on(READ, saying(TURKISH)).on(SAVE, unreachable);
    open(PLACE);
    await theBox();
    arrives(box(), `${TURKISH} Early.`);

    fireEvent.submit(theForm());

    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();
    expect(box()).toHaveValue(`${TURKISH} Early.`);
    expect(screen.getByText("1,968 characters left")).toBeInTheDocument();
  });
});

describe("leaving the place", () => {
  it("keeps nothing of a change that wasn't saved", async () => {
    const api = fakeApi().on(READ, saying(TURKISH));
    const user = open(PLACE);
    await user.type(await theBox(), " And be brief.");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByLabelText("Message");
    await user.click(await theLink());

    expect(await theBox()).toHaveValue(TURKISH);
    expect(screen.getByText("1,975 characters left")).toBeInTheDocument();
    expect(api.to(SAVE)).toHaveLength(0);
  });

  it("keeps what was saved, which is there at once on coming back", async () => {
    fakeApi().on(READ, saying(TURKISH));
    const user = open(PLACE);
    await put(user, SHORT);
    await user.click(saveButton());
    await screen.findByText(SAVED);

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByLabelText("Message");
    await user.click(await theLink());

    expect(box()).toHaveValue(SHORT);
    // Said of a save, and not of a text that is there.
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
  });
});

describe("the instructions read again when the window is returned to", () => {
  const ANOTHERS = "Saved in another window.";

  it("show what that says in a box nobody has changed", async () => {
    timersByHand();
    const api = fakeApi().on(READ, saying(TURKISH), saying(ANOTHERS));
    open(PLACE);
    expect(await theBox()).toHaveValue(TURKISH);

    await returnMuchLater();

    expect(api.to(READ)).toHaveLength(2);
    await waitFor(() => {
      expect(box()).toHaveValue(ANOTHERS);
    });
    expect(screen.getByText("1,976 characters left")).toBeInTheDocument();
  });

  it("show it in a box that was changed and then saved, where nothing says any more that it was", async () => {
    timersByHand();
    fakeApi().on(READ, saying(TURKISH), saying(ANOTHERS));
    const user = open(PLACE);
    await put(user, SHORT);
    await user.click(saveButton());
    await screen.findByText(SAVED);

    await returnMuchLater();

    await waitFor(() => {
      expect(box()).toHaveValue(ANOTHERS);
    });
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
  });

  it.each([
    ["was changed", " And be brief.", `${TURKISH} And be brief.`],
    ["was changed, and changed back", "!{Backspace}", TURKISH],
  ])(
    "change nothing in a box that %s, whose text is what is saved then",
    async (_, keys, text) => {
      timersByHand();
      const api = fakeApi().on(READ, saying(TURKISH), saying(ANOTHERS));
      const user = open(PLACE);
      await user.type(await theBox(), keys);
      const left = screen.getByText(/characters left/).textContent;

      // Twice: by the second, what the first one read has come.
      await returnMuchLater();
      await returnMuchLater();
      expect(api.to(READ)).toHaveLength(3);

      expect(box()).toHaveValue(text);
      expect(screen.getByText(/characters left/)).toHaveTextContent(left);

      await user.click(saveButton());

      await screen.findByText(SAVED);
      expect(sent(api)).toEqual([{ text, style: null }]);
      expect(box()).toHaveValue(text);
    },
  );

  it("show what that says in a box nobody has changed, also after a save of it that failed", async () => {
    timersByHand();
    const api = fakeApi()
      .on(READ, saying(TURKISH), saying(ANOTHERS))
      .on(SAVE, unreachable);
    const user = open(PLACE);
    await theBox();
    await user.click(saveButton());
    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();

    await returnMuchLater();

    expect(api.to(READ)).toHaveLength(2);
    await waitFor(() => {
      expect(box()).toHaveValue(ANOTHERS);
    });
  });

  it("change nothing in a box that was changed, also after a save of it that failed", async () => {
    timersByHand();
    const api = fakeApi()
      .on(READ, saying(TURKISH), saying(ANOTHERS))
      .on(SAVE, unreachable);
    const user = open(PLACE);
    await user.type(await theBox(), "!");
    await user.click(saveButton());
    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();

    // Twice: by the second, what the first one read has come.
    await returnMuchLater();
    await returnMuchLater();

    expect(api.to(READ)).toHaveLength(3);
    expect(box()).toHaveValue(`${TURKISH}!`);
  });

  it("write over no words that have arrived in the box and that the page hasn't heard of yet", async () => {
    timersByHand();
    const api = fakeApi().on(READ, saying(TURKISH), saying(ANOTHERS));
    open(PLACE);
    await theBox();

    arrives(box(), `${TURKISH} Early.`);
    await returnMuchLater();
    await returnMuchLater();
    expect(api.to(READ)).toHaveLength(3);
    expect(box()).toHaveValue(`${TURKISH} Early.`);

    // The browser tells of them: the page counts them.
    fireEvent.input(box());
    expect(screen.getByText("1,968 characters left")).toBeInTheDocument();
  });

  it("don't bring back the text from before a save, where they were asked for before it and answered after", async () => {
    timersByHand();
    const reading = later(saying(TURKISH));
    const api = fakeApi().on(READ, saying(TURKISH), reading.answer);
    const user = open(PLACE);
    await theBox();
    await returnMuchLater();
    expect(api.to(READ)).toHaveLength(2);
    await put(user, SHORT);
    await user.click(saveButton());
    await screen.findByText(SAVED);

    reading.release();
    await aMoment();

    expect(box()).toHaveValue(SHORT);
    expect(screen.getByText(SAVED)).toBeInTheDocument();
  });

  it("change nothing in a box whose text is being saved, though nobody had changed it", async () => {
    timersByHand();
    const saving = later(saying(TURKISH));
    const api = fakeApi()
      .on(READ, saying(TURKISH), saying(ANOTHERS))
      .on(SAVE, saving.answer);
    const user = open(PLACE);
    await theBox();
    await user.click(saveButton());

    await returnMuchLater();
    await returnMuchLater();
    expect(api.to(READ)).toHaveLength(3);
    expect(box()).toHaveValue(TURKISH);

    saving.release();

    await screen.findByText(SAVED);
    expect(box()).toHaveValue(TURKISH);
  });

  it("say when they couldn't be read, beside the box and what is in it, until Try again reads them", async () => {
    timersByHand();
    fakeApi().on(READ, saying(TURKISH), unreachable, saying(ANOTHERS));
    const user = open(PLACE);
    await user.type(await theBox(), "!");
    await returnMuchLater();
    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();
    expect(box()).toHaveValue(`${TURKISH}!`);

    await user.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(screen.queryByText(UNREACHABLE)).not.toBeInTheDocument();
    });
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue(`${TURKISH}!`);
  });
});

describe("the style", () => {
  const STYLE_SAVED = "Your style is saved. It holds from your next question.";
  const BOTH_SAVED =
    "Your instructions and your style are saved. They hold from your next question.";
  const EVERY: [string, Style][] = [
    ["Default", null],
    ["Concise", "concise"],
    ["Explanatory", "explanatory"],
    ["Formal", "formal"],
  ];

  function theStyles(): Promise<HTMLElement> {
    return screen.findByRole("group", { name: "Style" });
  }

  /** A style's radio button, by the page's name for it. */
  function radio(name: string): HTMLElement {
    return screen.getByRole("radio", { name: new RegExp(`^${name}: `) });
  }

  /** The styles that are chosen, by the page's names: one, or the group is broken. */
  function chosen(): string[] {
    return EVERY.map(([name]) => name).filter(
      (name) => (radio(name) as HTMLInputElement).checked,
    );
  }

  it("is chosen before the box, from four of the browser's own radio buttons, each with what it asks for, once the form is there", async () => {
    const reading = later(saying("", null));
    fakeApi().on(READ, reading.answer);
    open(PLACE);
    await screen.findByText(READING);
    expect(screen.queryByRole("group", { name: "Style" })).toBeNull();

    reading.release();

    const group = await theStyles();
    expect(group.tagName).toBe("FIELDSET");
    expect(group).toHaveAccessibleDescription(
      "A ready-made way of answering, told to the model with every question you ask in the chat. Your own instructions below go with it.",
    );
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((each) => each.closest("label")?.textContent)).toEqual([
      "Default: as the model answers by itself",
      "Concise: short answers, to the point",
      "Explanatory: step by step, with terms explained and examples",
      "Formal: a professional tone",
    ]);
    // One group to the browser: one stop for Tab, and the arrow keys move in it.
    expect(new Set(radios.map((each) => each.getAttribute("name"))).size).toBe(
      1,
    );
    expect(theForm()).toContainElement(group);
    expect(
      group.compareDocumentPosition(box()) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(chosen()).toEqual(["Default"]);
  });

  it.each(EVERY)(
    "shows %s where that is what was read",
    async (name, style) => {
      fakeApi().on(READ, saying(TURKISH, style));

      open(PLACE);

      await theStyles();
      expect(chosen()).toEqual([name]);
      expect(box()).toHaveValue(TURKISH);
    },
  );

  it.each(EVERY)(
    "sends %s with the text as they stand, says what is saved, and has the keyboard on the box",
    async (name, style) => {
      const api = fakeApi().on(READ, saying(TURKISH, "formal"));
      const user = open(PLACE);
      await theStyles();
      await user.click(radio("Explanatory"));
      await user.click(radio(name));
      expect(chosen()).toEqual([name]);
      // Choosing moves the keyboard nowhere else.
      expect(radio(name)).toHaveFocus();
      expect(api.to(SAVE)).toHaveLength(0);

      await user.click(saveButton());

      expect(
        await screen.findByText(style === null ? SAVED : BOTH_SAVED),
      ).toBeInTheDocument();
      expect(sent(api)).toEqual([{ text: TURKISH, style }]);
      expect(chosen()).toEqual([name]);
      expect(box()).toHaveValue(TURKISH);
      expect(box()).toHaveFocus();
      // Held from the answer: nothing is read for it.
      expect(api.to(READ)).toHaveLength(1);
    },
  );

  it("is kept without a text, by an emptied box", async () => {
    const api = fakeApi().on(READ, saying(TURKISH, "concise"));
    const user = open(PLACE);
    await put(user, "");

    await user.click(saveButton());

    expect(await screen.findByText(STYLE_SAVED)).toBeInTheDocument();
    expect(sent(api)).toEqual([{ text: "", style: "concise" }]);
    expect(chosen()).toEqual(["Concise"]);
    expect(box()).toHaveValue("");
  });

  it("is moved and chosen by the arrow keys, in one stop for Tab before the box's", async () => {
    fakeApi().on(READ, saying(TURKISH, "concise"));
    const user = open(PLACE);
    await theStyles();
    box().focus();

    await user.tab({ shift: true });
    expect(radio("Concise")).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(radio("Explanatory")).toHaveFocus();
    expect(chosen()).toEqual(["Explanatory"]);

    await user.tab();
    expect(box()).toHaveFocus();
  });

  it("is saved by Enter on it too, with the keyboard on the box then", async () => {
    const api = fakeApi();
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Formal"));

    await user.keyboard("{Enter}");

    await screen.findByText(STYLE_SAVED);
    expect(sent(api)).toEqual([{ text: "", style: "formal" }]);
    expect(box()).toHaveFocus();
  });

  it("is then shown as it was kept, where that is another one than was sent", async () => {
    fakeApi().on(SAVE, saying(TURKISH, "formal"));
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Concise"));

    await user.click(saveButton());

    await screen.findByText(BOTH_SAVED);
    expect(chosen()).toEqual(["Formal"]);
    expect(box()).toHaveValue(TURKISH);
  });

  it("takes away what was said of a save once it is changed, also back again", async () => {
    fakeApi().on(READ, saying(TURKISH));
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Concise"));
    await user.click(saveButton());
    await screen.findByText(BOTH_SAVED);

    await user.click(radio("Formal"));
    expect(screen.queryByText(BOTH_SAVED)).not.toBeInTheDocument();
    await user.click(radio("Concise"));
    expect(screen.queryByText(BOTH_SAVED)).not.toBeInTheDocument();

    await user.click(saveButton());
    expect(await screen.findByText(BOTH_SAVED)).toBeInTheDocument();
    await user.click(box());
    await user.keyboard("!");
    expect(screen.queryByText(BOTH_SAVED)).not.toBeInTheDocument();
  });

  it("can't be changed, nor loses the keyboard, while the answer to a save is awaited", async () => {
    const saving = later(saying(TURKISH, "concise"));
    const api = fakeApi().on(READ, saying(TURKISH)).on(SAVE, saving.answer);
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Concise"));
    expect(radio("Concise")).not.toHaveAttribute("aria-disabled");

    fireEvent.submit(theForm());

    await screen.findByRole("button", { name: "Saving…" });
    expect(radio("Concise")).toHaveFocus();
    for (const [name] of EVERY) {
      expect(radio(name)).toHaveAttribute("aria-disabled", "true");
      expect(radio(name)).toBeEnabled();
    }
    await user.click(radio("Formal"));
    expect(chosen()).toEqual(["Concise"]);
    await user.keyboard("{ArrowDown}");
    expect(chosen()).toEqual(["Concise"]);

    saving.release();

    await screen.findByText(BOTH_SAVED);
    expect(sent(api)).toEqual([{ text: TURKISH, style: "concise" }]);
    expect(chosen()).toEqual(["Concise"]);
    // Nothing of the press meanwhile is left: it can be changed again.
    await user.click(radio("Formal"));
    expect(chosen()).toEqual(["Formal"]);
    expect(radio("Formal")).not.toHaveAttribute("aria-disabled");
  });

  it("stays chosen, with nothing sent, where the text is too long, and is saved with one that fits", async () => {
    const api = fakeApi();
    const user = open(PLACE);
    await put(user, "a".repeat(2_001));
    await user.click(radio("Concise"));

    await user.click(saveButton());

    expect(screen.getByText(TOO_LONG)).toBeInTheDocument();
    expect(sent(api)).toEqual([]);
    expect(chosen()).toEqual(["Concise"]);

    await user.keyboard("{Backspace}");
    await user.click(saveButton());

    await screen.findByText(BOTH_SAVED);
    expect(sent(api)).toEqual([{ text: "a".repeat(2_000), style: "concise" }]);
  });

  it("stays chosen after a save that failed, and is sent at the next press", async () => {
    const api = fakeApi().on(SAVE, unreachable, saying("", "formal"));
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Formal"));

    await user.click(saveButton());

    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();
    expect(chosen()).toEqual(["Formal"]);

    await user.click(saveButton());

    expect(await screen.findByText(STYLE_SAVED)).toBeInTheDocument();
    expect(sent(api)).toEqual([
      { text: "", style: "formal" },
      { text: "", style: "formal" },
    ]);
  });

  it("is what a later read says where none was chosen, also beside a text that was changed", async () => {
    timersByHand();
    const api = fakeApi().on(
      READ,
      saying(TURKISH, "concise"),
      saying(SHORT, "formal"),
    );
    const user = open(PLACE);
    await user.type(await theBox(), "!");

    await returnMuchLater();

    await waitFor(() => {
      expect(chosen()).toEqual(["Formal"]);
    });
    expect(box()).toHaveValue(`${TURKISH}!`);

    await user.click(saveButton());

    await screen.findByText(BOTH_SAVED);
    expect(sent(api)).toEqual([{ text: `${TURKISH}!`, style: "formal" }]);
  });

  it.each([
    ["another than was read", ["Explanatory"], "Explanatory", "explanatory"],
    ["none", ["Default"], "Default", null],
    [
      "the one that was read, once more",
      ["Default", "Concise"],
      "Concise",
      "concise",
    ],
  ] satisfies [string, string[], string, Style][])(
    "stays what was chosen, %s, whatever a later read says, which an unchanged box shows, and is what is saved then",
    async (_, presses, name, style) => {
      timersByHand();
      const api = fakeApi().on(
        READ,
        saying(TURKISH, "concise"),
        saying(SHORT, "formal"),
      );
      const user = open(PLACE);
      await theStyles();
      for (const press of presses) {
        await user.click(radio(press));
      }

      await returnMuchLater();

      await waitFor(() => {
        expect(box()).toHaveValue(SHORT);
      });
      expect(chosen()).toEqual([name]);

      await user.click(saveButton());

      await screen.findByText(style === null ? SAVED : BOTH_SAVED);
      expect(sent(api)).toEqual([{ text: SHORT, style }]);
      expect(chosen()).toEqual([name]);
    },
  );

  it("is what a later read says once it was saved, where nothing says any more that it was", async () => {
    timersByHand();
    fakeApi().on(READ, saying(TURKISH), saying(TURKISH, "formal"));
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Concise"));
    await user.click(saveButton());
    await screen.findByText(BOTH_SAVED);

    await returnMuchLater();

    // The text is the one that was saved: the style alone tells them apart.
    await waitFor(() => {
      expect(chosen()).toEqual(["Formal"]);
    });
    expect(box()).toHaveValue(TURKISH);
    expect(screen.queryByText(BOTH_SAVED)).not.toBeInTheDocument();
  });

  it("goes with the place where it wasn't saved", async () => {
    const api = fakeApi().on(READ, saying(TURKISH, "concise"));
    const user = open(PLACE);
    await theStyles();
    await user.click(radio("Formal"));

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByLabelText("Message");
    await user.click(await theLink());

    await theStyles();
    expect(chosen()).toEqual(["Concise"]);
    expect(api.to(SAVE)).toHaveLength(0);
  });
});
