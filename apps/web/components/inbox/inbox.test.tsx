// The inbox's place on the page and its list, driven as a person would: through the whole
// page, against the fake API (tests/fake-api.ts). One of its chats, opened, is in
// chat.test.tsx.
import { act, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { READ_AGAIN_MS } from "@/lib/inbox";
import { clockAt, SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  account,
  askedChat,
  chatLines,
  fakeApi,
  inbox,
  json,
  later,
  listed,
  problem,
  summary,
  usage,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { narrowWindow, open, returnToWindow, windowIs } from "@/tests/open";

const SESSION = "POST /api/session/guest";
const LOG_IN = "POST /api/session";
const USAGE = "GET /api/usage";
const LIST = "GET /api/inbox";
const CHAT = "GET /api/inbox/*";

const NOT_IN_THE_PLAN = 'Your plan, "Free", doesn\'t include the inbox.';

// Four chats, in the API's order: an order that sorting them by when they asked, by their
// channel, by who has them, by their words or by their ids, either way, would change.
const WAITING = askedChat({
  id: "01900000-0000-7000-8000-0000000000f2",
  channel: "telegram",
  asked_at: "2026-11-10T09:30:00Z",
  request: "Can I talk to a person?",
});
const YOURS = askedChat({
  id: "01900000-0000-7000-8000-0000000000f4",
  channel: "whatsapp",
  asked_at: "2026-11-08T18:05:00Z",
  request: "Bir insanla görüşmek istiyorum",
  taken_at: "2026-11-10T10:00:00Z",
  taken_by_you: true,
});
const ANOTHERS = askedChat({
  id: "01900000-0000-7000-8000-0000000000f1",
  channel: "telegram",
  asked_at: "2026-11-10T11:15:00Z",
  request: "A human, please",
  taken_at: "2026-11-10T11:20:00Z",
});
const BEFORE_REQUESTS_WERE_KEPT = askedChat({
  id: "01900000-0000-7000-8000-0000000000f3",
  channel: "whatsapp",
  asked_at: "2026-11-09T00:00:00Z",
  request: null,
});
const FOUR = [WAITING, YOURS, ANOTHERS, BEFORE_REQUESTS_WERE_KEPT];

/** The fake API of an account that may open the inbox, and whose usage says so. */
function asDesk(): FakeApi {
  return fakeApi()
    .on(SESSION, () => json(200, account()))
    .on(USAGE, () => json(200, usage(undefined, { inbox: true })));
}

/** The link to the inbox under the list of conversations. */
function theLink(): HTMLElement | null {
  return screen.queryByRole("link", { name: "Inbox" });
}

function theConversations(): HTMLElement {
  return screen.getByRole("navigation", { name: "Conversations" });
}

function theChats(): Promise<HTMLElement> {
  return screen.findByRole("list", { name: "Chats that asked for a person" });
}

/** What each row says, a line each. Between a time and its "AM" the browser puts a space
 * that doesn't break: here it is a plain one. */
async function rows(): Promise<string[][]> {
  return within(await theChats())
    .getAllByRole("listitem")
    .map((row) =>
      Array.from(row.querySelectorAll("p"), (line) =>
        line.textContent.replace(/\s/g, " "),
      ),
    );
}

/** Every request for something of the inbox. */
function asked(api: FakeApi): string[] {
  return api.calls
    .filter((call) => call.path.startsWith("/api/inbox"))
    .map((call) => `${call.method} ${call.path}`);
}

const unreachable = (): Response => {
  throw new TypeError("fetch failed");
};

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

describe("the link to the inbox", () => {
  it("stands under the list of conversations, not in it, for an account that may open the inbox, and leads there without a page load", async () => {
    asDesk()
      .on("GET /api/conversations", () =>
        json(
          200,
          listed([summary("01900000-0000-7000-8000-0000000000c2", "Tyres")]),
        ),
      )
      .on(LIST, () => json(200, inbox()));
    const user = open();

    const link = await screen.findByRole("link", { name: "Inbox" });
    await within(theConversations()).findByRole("link", { name: "Tyres" });

    // The list holds conversations and nothing else.
    expect(within(theConversations()).getAllByRole("link")).toHaveLength(1);
    expect(theConversations().parentElement).toContainElement(link);
    // Between the list and the usage.
    const following = Node.DOCUMENT_POSITION_FOLLOWING;
    expect(
      theConversations().compareDocumentPosition(link) & following,
    ).toBeTruthy();
    expect(
      link.compareDocumentPosition(
        screen.getByRole("region", { name: "Usage" }),
      ) & following,
    ).toBeTruthy();
    expect(link).not.toHaveAttribute("aria-current");

    await user.click(link);

    // The simulated browser can't load a page: the address changed by the app alone.
    expect(window.location.pathname).toBe("/inbox");
    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
    expect(link).toHaveAttribute("aria-current", "page");
    expect(link).toHaveFocus();
    expect(document.title).toBe("Inbox · Actio");
  });

  it.each([
    ["a guest", undefined],
    ["an account whose plan doesn't include the inbox", account()],
  ])("isn't there for %s", async (_, me) => {
    const api = fakeApi();
    if (me !== undefined) {
      api.on(SESSION, () => json(200, me));
    }

    open();

    // The usage is read, and says so.
    await screen.findByRole("region", { name: "Usage" });
    expect(theLink()).not.toBeInTheDocument();
  });

  it("is the current page's at one of the chats too", async () => {
    asDesk().on(CHAT, () => json(200, chatLines()));

    open(`/inbox/${askedChat().id}`);

    expect(await screen.findByRole("link", { name: "Inbox" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("puts away the list that lies over a narrow window's chat, as a conversation does", async () => {
    narrowWindow();
    asDesk().on(LIST, () => json(200, inbox()));
    const user = open();
    await user.click(
      await screen.findByRole("button", { name: "Conversations" }),
    );

    await user.click(await screen.findByRole("link", { name: "Inbox" }));

    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Conversations" }),
    ).not.toBeInTheDocument();
    // The link went with the list: the keyboard isn't left on nothing.
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("who sees the inbox", () => {
  it.each(["/inbox", `/inbox/${askedChat().id}`])(
    "tells a guest at %s that it is for an account, and asks nothing of it",
    async (path) => {
      timersByHand();
      const api = fakeApi();
      const user = open(path);

      expect(
        await screen.findByRole("heading", { name: "Inbox" }),
      ).toBeInTheDocument();
      expect(
        screen.getByText("The inbox is for an account whose plan includes it."),
      ).toBeInTheDocument();
      expect(document.title).toBe("Inbox · Actio");
      const main = screen.getByRole("main");
      expect(within(main).getByText(/if you have one/)).toHaveTextContent(
        "Log in if you have one.",
      );
      await timersPass(READ_AGAIN_MS + SECOND);
      expect(asked(api)).toEqual([]);

      await user.click(within(main).getByRole("link", { name: "Log in" }));

      expect(window.location.pathname).toBe("/login");
      expect(
        await screen.findByRole("heading", { name: "Log in" }),
      ).toBeInTheDocument();
      // The link went with the place: the keyboard is on what held it.
      expect(main).toHaveFocus();
    },
  );

  it.each([
    ["the list", "/inbox", LIST, () => json(200, inbox())],
    ["a chat", `/inbox/${ANOTHERS.id}`, CHAT, () => json(200, chatLines())],
  ])(
    "is back at %s once a guest who came there has logged in, though they looked at signing up in between",
    async (_, path, route, answer) => {
      const api = fakeApi()
        .on(LOG_IN, () => json(200, account()))
        .on(route, answer);
      const user = open(path);
      await screen.findByText(/The inbox is for an account/);

      await user.click(
        within(screen.getByRole("main")).getByRole("link", { name: "Log in" }),
      );
      await user.click(
        within(screen.getByRole("main")).getByRole("link", { name: "Sign up" }),
      );
      await user.click(
        within(screen.getByRole("main")).getByRole("link", { name: "Log in" }),
      );
      expect(window.location.pathname).toBe("/login");
      expect(asked(api)).toEqual([]);
      await user.type(
        await screen.findByLabelText("Email address"),
        "ada@example.com",
      );
      await user.type(
        screen.getByLabelText("Password"),
        "correct horse battery{Enter}",
      );

      await waitFor(() => {
        expect(window.location.pathname).toBe(path);
      });
      await waitFor(() => {
        expect(api.to(route)).toHaveLength(1);
      });
    },
  );

  it("sends whoever logs in from the chat back to it, though they were in the inbox before", async () => {
    fakeApi().on(LOG_IN, () => json(200, account()));
    const user = open("/inbox");
    await screen.findByText(/The inbox is for an account/);
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByLabelText("Message");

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

    expect(await screen.findByLabelText("Message")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
  });

  it("shows what stands anywhere while nobody has a session, and asks nothing before it is known", async () => {
    const session = later(() => json(200, account()));
    const api = asDesk()
      .on(SESSION, session.answer)
      .on(LIST, () => json(200, inbox()));

    open("/inbox");

    await waitFor(() => {
      expect(api.to(SESSION)).toHaveLength(1);
    });
    expect(screen.getByText("Starting…")).toBeInTheDocument();
    expect(asked(api)).toEqual([]);

    session.release();

    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
    expect(asked(api)).toEqual(["GET /api/inbox"]);
  });

  it("asks for an account whatever its usage says, and says a refusal in the API's words, with nothing else of the inbox", async () => {
    const api = fakeApi()
      .on(SESSION, () => json(200, account()))
      .on(LIST, () => problem(403, NOT_IN_THE_PLAN));

    open("/inbox");

    expect(await screen.findByText(NOT_IN_THE_PLAN)).toBeInTheDocument();
    expect(asked(api)).toEqual(["GET /api/inbox"]);
    // The place's name, the refusal, and no more.
    const main = screen.getByRole("main");
    expect(main.textContent).toBe(`Inbox${NOT_IN_THE_PLAN}`);
    expect(within(main).queryByRole("button")).not.toBeInTheDocument();
  });

  it("takes the chats off the page once the plan no longer includes it", async () => {
    timersByHand();
    asDesk().on(
      LIST,
      () => json(200, inbox(FOUR)),
      () => problem(403, NOT_IN_THE_PLAN),
    );
    open("/inbox");
    await theChats();

    await timersPass(READ_AGAIN_MS + SECOND);

    expect(await screen.findByText(NOT_IN_THE_PLAN)).toBeInTheDocument();
    expect(screen.getByRole("main").textContent).toBe(
      `Inbox${NOT_IN_THE_PLAN}`,
    );
  });

  it("offers a new session once this one has ended", async () => {
    const api = asDesk().on(LIST, () =>
      problem(401, "No session, or it has ended."),
    );
    const user = open("/inbox");

    expect(
      await screen.findByText("Your session has ended."),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Start a new session" }),
    );

    await waitFor(() => {
      expect(api.to(SESSION)).toHaveLength(2);
    });
    expect(window.location.pathname).toBe("/");
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("the list of the inbox", () => {
  it("says of each chat its channel, when it asked, who has it and what it wrote to ask, in the API's order", async () => {
    clockAt(); // noon, on the day WAITING and ANOTHERS asked
    asDesk().on(LIST, () => json(200, inbox(FOUR)));

    open("/inbox");

    expect(await rows()).toEqual([
      [
        "Telegram",
        "Asked at 9:30 AM",
        "Waiting for a person",
        "Can I talk to a person?",
      ],
      [
        "WhatsApp",
        "Asked on Sun, Nov 8, 6:05 PM",
        "Taken over by you",
        "Bir insanla görüşmek istiyorum",
      ],
      [
        "Telegram",
        "Asked at 11:15 AM",
        "Taken over by another account",
        "A human, please",
      ],
      [
        "WhatsApp",
        "Asked on Mon, Nov 9, 12:00 AM",
        "Waiting for a person",
        "What it wrote to ask wasn’t kept.",
      ],
    ]);
    expect(
      screen.getByRole("heading", { level: 2, name: "Inbox" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "The chats on your channels that asked for a person, the one that asked first at the top.",
      ),
    ).toBeInTheDocument();
    // None past these: nothing says that there are.
    expect(screen.getByText(/More chats asked/)).not.toBeVisible();
  });

  it("shows what a chat wrote to ask as text, whatever is in it", async () => {
    const wrote =
      "<b>A person</b>, **now** <img src=x> [here](https://a.example)";
    asDesk().on(LIST, () => json(200, inbox([askedChat({ request: wrote })])));

    open("/inbox");

    const list = await theChats();
    expect(within(list).getByText(wrote)).toBeInTheDocument();
    expect(list.querySelector("b, strong, img")).toBeNull();
    // One link: the row's own.
    expect(within(list).getAllByRole("link")).toHaveLength(1);
  });

  it("says that it is being read, and then that no chat waits", async () => {
    const reading = later(() => json(200, inbox()));
    asDesk().on(LIST, reading.answer);

    open("/inbox");

    expect(await screen.findByText("Loading the inbox…")).toHaveAttribute(
      "role",
      "status",
    );
    reading.release();
    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Loading the inbox…")).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: /asked/ })).toBeNull();
  });

  it("says after the rows that more asked than it lists", async () => {
    asDesk().on(LIST, () => json(200, inbox(FOUR, true)));

    open("/inbox");

    const more = await screen.findByText(
      "More chats asked than are listed here: they asked later than these.",
    );
    expect(more).toBeVisible();
    expect((await theChats()).nextElementSibling).toBe(more);
  });

  it("opens a chat by its row, without a page load, with the keyboard on the page's main", async () => {
    const api = asDesk()
      .on(LIST, () => json(200, inbox(FOUR)))
      .on(CHAT, () => json(200, chatLines()));
    const user = open("/inbox");

    await user.click(await screen.findByRole("link", { name: /A human/ }));

    expect(window.location.pathname).toBe(`/inbox/${ANOTHERS.id}`);
    expect(screen.getByRole("main")).toHaveFocus();
    expect(
      await screen.findByRole("heading", { name: "A chat on Telegram" }),
    ).toBeInTheDocument();
    expect(api.to(CHAT)[0]?.path).toBe(`/api/inbox/${ANOTHERS.id}`);
  });

  it("explains when it can't be read, and reads it when asked again, with the keyboard on the page's main", async () => {
    const again = later(unreachable);
    const api = asDesk().on(LIST, unreachable, again.answer, () =>
      json(200, inbox(FOUR)),
    );
    const user = open("/inbox");

    expect(
      await screen.findByText("The inbox couldn’t be read."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Loading the inbox…")).not.toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Try again" });

    // Still unread, once that reading has failed too: the notice and its button stay,
    // with the keyboard.
    await user.click(button);
    expect(api.to(LIST)).toHaveLength(2);
    again.release();
    await aMoment();
    expect(button).toBeInTheDocument();
    expect(button).toHaveFocus();

    await user.click(button);

    expect(await theChats()).toBeInTheDocument();
    expect(
      screen.queryByText("The inbox couldn’t be read."),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("the inbox read again", () => {
  it("is read every five seconds, and shows what that says", async () => {
    timersByHand();
    const api = asDesk().on(
      LIST,
      () => json(200, inbox([WAITING])),
      () =>
        json(200, inbox([{ ...WAITING, taken_at: "2026-11-10T12:00:00Z" }])),
      () => json(200, inbox()),
    );
    open("/inbox");
    expect((await rows())[0]).toContain("Waiting for a person");
    expect(api.to(LIST)).toHaveLength(1);

    // Not a moment sooner. In numbers, not by the constant's name: that it is five
    // seconds is what this holds.
    await timersPass(4999);
    expect(api.to(LIST)).toHaveLength(1);

    await timersPass(1);
    expect(api.to(LIST)).toHaveLength(2);
    await waitFor(async () => {
      expect((await rows())[0]).toContain("Taken over by another account");
    });

    await timersPass(READ_AGAIN_MS + SECOND);
    expect(api.to(LIST)).toHaveLength(3);
    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
  });

  it("is read when the window is returned to", async () => {
    const clock = clockAt();
    const api = asDesk().on(
      LIST,
      () => json(200, inbox([WAITING])),
      () => json(200, inbox()),
    );
    open("/inbox");
    await theChats();
    expect(api.to(LIST)).toHaveLength(1);

    clock.advance(6 * SECOND);
    await returnToWindow();

    expect(api.to(LIST)).toHaveLength(2);
    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
  });

  it("isn't read by the timer while the window is hidden, and is once it is seen again", async () => {
    timersByHand();
    const api = asDesk().on(LIST, () => json(200, inbox([WAITING])));
    open("/inbox");
    await theChats();

    windowIs("hidden");
    await timersPass(3 * READ_AGAIN_MS);
    expect(api.to(LIST)).toHaveLength(1);

    windowIs("visible");
    await timersPass(READ_AGAIN_MS);
    expect(api.to(LIST)).toHaveLength(2);
  });

  it("isn't asked for by itself while its last reading failed, keeps what was read before, and is again after Try again", async () => {
    timersByHand();
    const api = asDesk().on(
      LIST,
      () => json(200, inbox([WAITING])),
      unreachable,
      () => json(200, inbox([WAITING])),
    );
    const user = open("/inbox");
    await theChats();

    await timersPass(READ_AGAIN_MS + SECOND);
    expect(
      await screen.findByText("The inbox couldn’t be read."),
    ).toBeInTheDocument();
    expect(await rows()).toHaveLength(1);
    expect(api.to(LIST)).toHaveLength(2);

    await timersPass(3 * READ_AGAIN_MS);
    expect(api.to(LIST)).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(
        screen.queryByText("The inbox couldn’t be read."),
      ).not.toBeInTheDocument();
    });
    expect(api.to(LIST)).toHaveLength(3);
    expect(screen.getByRole("main")).toHaveFocus();

    // And every five seconds again.
    await timersPass(READ_AGAIN_MS + SECOND);
    expect(api.to(LIST)).toHaveLength(4);
  });
});
