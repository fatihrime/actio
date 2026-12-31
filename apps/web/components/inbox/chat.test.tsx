// One chat of the inbox, read, taken over, answered in and handed back, driven as a person
// would: through the whole page, against the fake API (tests/fake-api.ts). The list is in
// inbox.test.tsx. That the newest lines are in view no test here can hold: the simulated
// page lays nothing out.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { InboxChatLines } from "@/lib/api/client";
import { ANSWER_MAX, READ_AGAIN_MS } from "@/lib/inbox";
import { clockAt, NOON, SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  account,
  askedChat,
  chatLines,
  fakeApi,
  handedBack,
  inbox,
  inboxLine,
  json,
  later,
  listed,
  problem,
  summary,
  takenOver,
  usage,
} from "@/tests/fake-api";
import type { Answer, FakeApi } from "@/tests/fake-api";
import { mainPointerIs, open, returnToWindow, windowIs } from "@/tests/open";

const LIST = "GET /api/inbox";
const CHAT = "GET /api/inbox/*";
const TAKE_OVER = "POST /api/inbox/*/take-over";
const ANSWER = "POST /api/inbox/*/lines";
const HAND_BACK = "POST /api/inbox/*/hand-back";

const ID = askedChat().id;
const AT = `/inbox/${ID}`;
/** A conversation of the list beside the chat. */
const TYRES = "01900000-0000-7000-8000-0000000000c2";

// What the API says, word for word (apps/api/src/actio/api/inbox.py).
const NO_SUCH_CHAT = "No chat with this id has asked for a person.";
const TAKEN_BY_YOU = "You have taken this chat over already.";
const TAKEN_BY_ANOTHER = "Another account has taken this chat over.";
const NOT_TAKEN = "This chat isn't taken over.";
const NOT_SENT_FOR_NOW =
  "The message couldn't be sent for now. Try again in a moment.";

const GONE =
  "This chat isn’t in the inbox any more: it was handed back, or never asked for a person.";
const UNREAD = "The inbox couldn’t be read.";
const SOMETHING_NEW =
  "The chat wrote something new just now. Read it, then hand back.";

const ASKED = inboxLine(
  "person",
  "Can I talk to a person?",
  "2026-11-10T11:58:00Z",
);
const YOURS = { taken_at: NOON, taken_by_you: true };
const ANOTHERS = { taken_at: NOON, taken_by_you: false };

/** The chat read as nobody's, as yours, and as another account's. */
const waiting = (lines = [ASKED]) => says(chatLines(lines));
const yours = (lines = [ASKED]) => says(chatLines(lines, YOURS));
const anothers = (lines = [ASKED]) => says(chatLines(lines, ANOTHERS));

function says(body: InboxChatLines): Answer {
  return () => json(200, body);
}

const refuses =
  (status: number, detail: string): Answer =>
  () =>
    problem(status, detail);

const unreachable: Answer = () => {
  throw new TypeError("fetch failed");
};

/** The fake API of an account that may open the inbox, whose chat is read as `reads` say,
 * one after the other, the last one again after that. */
function asDesk(...reads: Answer[]): FakeApi {
  return fakeApi()
    .on("POST /api/session/guest", () => json(200, account()))
    .on("GET /api/usage", () => json(200, usage(undefined, { inbox: true })))
    .on(CHAT, ...reads);
}

/** What was said in the chat, once it is read. */
function theLog(): Promise<HTMLElement> {
  return screen.findByRole("log", { name: "What was said" });
}

/** Each line, as who wrote it and when, and what: between a time and its "AM" the browser
 * puts a space that doesn't break, and here it is a plain one. */
async function lines(): Promise<[string, string][]> {
  return within(await theLog())
    .getAllByRole("article")
    .map((line) => [
      line.querySelector("p")?.textContent.replace(/\s/g, " ") ?? "",
      line.querySelector("div")?.textContent ?? "",
    ]);
}

/** What was written in each line. */
async function texts(): Promise<string[]> {
  return (await lines()).map(([, text]) => text);
}

const button = (name: string) => screen.getByRole("button", { name });
const noButton = (name: string) => screen.queryByRole("button", { name });
const box = () =>
  screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Answer" });
const noBox = () => screen.queryByRole("textbox", { name: "Answer" });
const main = () => screen.getByRole("main");

/** The answer's box, once the chat is read. */
function theBox(): Promise<HTMLTextAreaElement> {
  return screen.findByRole("textbox", { name: "Answer" });
}

/** No answer was begun by what just happened: seen on the page, at once. That nothing was
 * asked says less, since a request is asked a moment after it was begun. */
function nothingBegun(): void {
  expect(button("Send")).toBeEnabled();
  expect(box()).not.toHaveAttribute("readonly");
}

/** The chat isn't in the inbox: said, with the way back to it, and nothing of the chat. */
async function isGone(): Promise<void> {
  expect(await screen.findByText(GONE)).toBeInTheDocument();
  expect(
    within(main()).getByRole("link", { name: "Back to the inbox" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("log")).not.toBeInTheDocument();
  expect(within(main()).queryByRole("button")).not.toBeInTheDocument();
}

describe("a chat of the inbox", () => {
  it("says its channel, when it asked, and each line, oldest first, with who wrote it and when", async () => {
    clockAt(); // noon
    asDesk(
      says(
        chatLines(
          [
            inboxLine("person", "Do you fix brakes?", "2026-11-09T17:30:00Z"),
            inboxLine("assistant", "We do.", "2026-11-09T17:30:05Z"),
            ASKED,
            inboxLine("staff", "Good morning.", "2026-11-10T11:59:00Z"),
          ],
          { channel: "whatsapp", asked_at: "2026-11-10T11:58:00Z" },
        ),
      ),
    );

    open(AT);

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "A chat on WhatsApp",
      }),
    ).toBeInTheDocument();
    expect(await lines()).toEqual([
      ["Person on Mon, Nov 9, 5:30 PM", "Do you fix brakes?"],
      ["Assistant on Mon, Nov 9, 5:30 PM", "We do."],
      ["Person at 11:58 AM", "Can I talk to a person?"],
      ["Staff at 11:59 AM", "Good morning."],
    ]);
    // Every line is there.
    expect(screen.queryByText(/Earlier lines/)).not.toBeInTheDocument();
    expect(document.title).toBe("Inbox · Actio");
    // Nothing in it can take the keyboard, by which it is scrolled.
    expect(await theLog()).toHaveAttribute("tabindex", "0");
  });

  it("shows every line as it was written, whoever wrote it, and makes nothing of what is in it", async () => {
    const wrote = [
      "<script>document.title = 'mine'</script><img src=x onerror=alert(1)>",
      "**Hello**\n\n- one\n- two [here](https://a.example) `code` &amp; <br>",
      "  spaces   kept\n\nand lines  ",
    ];
    asDesk(
      says(
        chatLines([
          inboxLine("person", wrote[0] ?? ""),
          inboxLine("assistant", wrote[1] ?? ""),
          inboxLine("staff", wrote[2] ?? ""),
        ]),
      ),
    );

    open(AT);

    expect(await texts()).toEqual(wrote);
    const log = await theLog();
    expect(
      log.querySelector("script, img, strong, ul, a, code, br"),
    ).toBeNull();
    for (const line of within(log).getAllByRole("article")) {
      // Its line's ends and its spaces are shown, and a long word is broken.
      expect(line.querySelector("div")).toHaveClass(
        "wrap-break-word",
        "whitespace-pre-wrap",
      );
    }
  });

  it("says before the lines that there are earlier ones", async () => {
    asDesk(says(chatLines([ASKED], { earlier: true })));

    open(AT);

    const said = await screen.findByText("Earlier lines aren’t shown.");
    const [first] = within(await theLog()).getAllByRole("article");
    expect(said.nextElementSibling).toBe(first);
  });

  it("offers to take over a chat that nobody has, and says what that does", async () => {
    clockAt();
    asDesk(waiting());

    open(AT);

    await theLog();
    expect(screen.getByText(/^Asked for a person/)).toHaveTextContent(
      "Asked for a person at 12:00 PM. Nobody has taken it over.",
    );
    expect(button("Take over")).toHaveAccessibleDescription(
      "Taking over tells the chat that a person answers from here on. The AI assistant answers nothing in it until it is handed back.",
    );
    expect(noBox()).not.toBeInTheDocument();
    expect(noButton("Send")).not.toBeInTheDocument();
    expect(noButton("Hand back")).not.toBeInTheDocument();
  });

  it("offers to answer in a chat that is yours, and to hand it back", async () => {
    clockAt();
    asDesk(yours());

    open(AT);

    expect(await theBox()).toBeEnabled();
    expect(screen.getByText(/^Asked for a person/)).toHaveTextContent(
      "Asked for a person at 12:00 PM. You took it over at 12:00 PM.",
    );
    expect(button("Send")).toBeEnabled();
    expect(button("Hand back")).toHaveAccessibleDescription(
      "Handing back tells the chat that the AI assistant answers again.",
    );
    expect(noButton("Take over")).not.toBeInTheDocument();
    // A text pasted into it isn't cut short unseen.
    expect(box()).not.toHaveAttribute("maxlength");
  });

  it("offers to hand back a chat that another account has, and not to answer in it", async () => {
    clockAt();
    asDesk(anothers());

    open(AT);

    await theLog();
    expect(screen.getByText(/^Asked for a person/)).toHaveTextContent(
      "Asked for a person at 12:00 PM. Another account took it over at 12:00 PM.",
    );
    expect(
      screen.getByText(
        "Only the account that took a chat over can answer in it.",
      ),
    ).toBeInTheDocument();
    expect(button("Hand back")).toBeEnabled();
    expect(noBox()).not.toBeInTheDocument();
    expect(noButton("Send")).not.toBeInTheDocument();
    expect(noButton("Take over")).not.toBeInTheDocument();
  });

  it("says that it is being read, with the way back, which puts the keyboard on the page's main", async () => {
    const reading = later(waiting());
    asDesk(reading.answer).on(LIST, () => json(200, inbox([askedChat()])));
    const user = open(AT);

    expect(await screen.findByText("Loading the chat…")).toHaveAttribute(
      "role",
      "status",
    );
    const back = within(main()).getByRole("link", {
      name: "Back to the inbox",
    });
    reading.release();
    await theLog();
    expect(screen.queryByText("Loading the chat…")).not.toBeInTheDocument();
    expect(back).toBeInTheDocument();

    await user.click(back);

    expect(window.location.pathname).toBe("/inbox");
    expect(
      await screen.findByRole("list", {
        name: "Chats that asked for a person",
      }),
    ).toBeInTheDocument();
    expect(main()).toHaveFocus();
  });
});

describe("taking a chat over", () => {
  it("asks once, disabled meanwhile, reads the chat again, and puts the keyboard on the answer's box", async () => {
    const taking = later(() => json(200, takenOver()));
    const api = asDesk(waiting(), yours()).on(TAKE_OVER, taking.answer);
    const user = open(AT);
    await theLog();
    const after = (await theLog()).nextElementSibling;

    await user.click(button("Take over"));

    expect(button("Take over")).toBeDisabled();
    fireEvent.click(button("Take over"));
    expect(api.to(TAKE_OVER)).toHaveLength(1);
    expect(api.to(CHAT)).toHaveLength(1);

    taking.release();

    expect(await theBox()).toHaveFocus();
    expect(api.to(TAKE_OVER)).toHaveLength(1);
    expect(api.to(TAKE_OVER)[0]?.path).toBe(`/api/inbox/${ID}/take-over`);
    expect(api.to(CHAT)).toHaveLength(2);
    expect(noButton("Take over")).not.toBeInTheDocument();
    expect(within(main()).queryByRole("status")).not.toBeInTheDocument();
    // What stands after the lines is the one element that was there from the first, and
    // nothing comes after it.
    expect((await theLog()).nextElementSibling).toBe(after);
    expect(after).toContainElement(box());
    expect(after?.nextElementSibling).toBeNull();
  });

  it("leaves the keyboard where it was put while the chat was being taken over", async () => {
    const taking = later(() => json(200, takenOver()));
    asDesk(waiting(), yours()).on(TAKE_OVER, taking.answer);
    const user = open(AT);
    await theLog();
    await user.click(button("Take over"));
    const elsewhere = button("New chat");
    act(() => {
      elsewhere.focus();
    });

    taking.release();
    await theBox();
    await waitFor(() => {
      expect(button("Hand back")).toBeEnabled();
    });

    expect(elsewhere).toHaveFocus();
  });

  it("says where the chat couldn't be told", async () => {
    asDesk(waiting(), yours()).on(TAKE_OVER, () => json(200, takenOver(false)));
    const user = open(AT);
    await theLog();

    await user.click(button("Take over"));

    expect(
      await screen.findByText(
        "The chat is yours, but it couldn’t be told that a person answers now.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(box()).toHaveFocus();
    });
  });

  it("says a refusal in the API's words, with the keyboard on the button", async () => {
    const words =
      "This chat's channel isn't connected to this installation now.";
    const api = asDesk(waiting()).on(TAKE_OVER, refuses(409, words));
    const user = open(AT);
    await theLog();

    await user.click(button("Take over"));

    expect(await screen.findByText(words)).toBeInTheDocument();
    await waitFor(() => {
      expect(button("Take over")).toBeEnabled();
    });
    expect(button("Take over")).toHaveFocus();
    expect(api.to(CHAT)).toHaveLength(2);
  });

  it("shows whose the chat is where another account was first, with the keyboard on the page's main", async () => {
    asDesk(waiting(), anothers()).on(TAKE_OVER, refuses(409, TAKEN_BY_ANOTHER));
    const user = open(AT);
    await theLog();

    await user.click(button("Take over"));

    expect(await screen.findByText(TAKEN_BY_ANOTHER)).toBeInTheDocument();
    await waitFor(() => {
      expect(button("Hand back")).toBeEnabled();
    });
    expect(noButton("Take over")).not.toBeInTheDocument();
    expect(main()).toHaveFocus();
  });

  it("puts the keyboard on the box of a chat that was yours already, taken over in another window", async () => {
    asDesk(waiting(), yours()).on(TAKE_OVER, refuses(409, TAKEN_BY_YOU));
    const user = open(AT);
    await theLog();

    await user.click(button("Take over"));

    expect(await screen.findByText(TAKEN_BY_YOU)).toBeInTheDocument();
    await waitFor(() => {
      expect(box()).toHaveFocus();
    });
  });

  it("has the list read anew when it is next on the page, however lately it was read, and shows no row as it was meanwhile", async () => {
    const reading = later(() => json(200, inbox([askedChat(YOURS)])));
    const api = asDesk(waiting(), yours())
      .on(TAKE_OVER, () => json(200, takenOver()))
      .on(LIST, () => json(200, inbox([askedChat()])), reading.answer);
    const user = open("/inbox");
    await user.click(
      await screen.findByRole("link", { name: /Can I talk to a person/ }),
    );
    await theLog();
    await user.click(button("Take over"));
    await theBox();

    await user.click(screen.getByRole("link", { name: "Back to the inbox" }));

    // Not the list as it was read before the chat was taken over, which says that it
    // waits for a person.
    expect(await screen.findByText("Loading the inbox…")).toBeInTheDocument();
    expect(screen.queryByText("Waiting for a person")).not.toBeInTheDocument();
    reading.release();
    expect(await screen.findByText("Taken over by you")).toBeInTheDocument();
    expect(api.to(LIST)).toHaveLength(2);
  });
});

describe("answering in a chat", () => {
  const sent = () => json(201, inboxLine("staff", "Good morning."));

  it("sends what was typed, empties the box, and shows the line once the reading says it", async () => {
    const reading = later(
      yours([ASKED, inboxLine("staff", "Good morning.", NOON)]),
    );
    const api = asDesk(yours(), reading.answer).on(ANSWER, sent);
    const user = open(AT);
    await user.type(await theBox(), " Good morning. ");

    await user.click(button("Send"));

    await waitFor(() => {
      expect(box()).toHaveValue("");
    });
    expect(box()).toHaveFocus();
    expect(button("Send")).toBeEnabled();
    // As it was typed: the API takes the white space at its ends off.
    expect(api.to(ANSWER).map((call) => [call.path, call.body])).toEqual([
      [`/api/inbox/${ID}/lines`, { text: " Good morning. " }],
    ]);
    // Read again at once, and the page adds no line itself.
    expect(api.to(CHAT)).toHaveLength(2);
    expect(await texts()).toEqual(["Can I talk to a person?"]);

    reading.release();

    await waitFor(async () => {
      expect(await texts()).toEqual([
        "Can I talk to a person?",
        "Good morning.",
      ]);
    });
  });

  it("sends nothing more while an answer is being sent, by the button, by Enter or by the form", async () => {
    const sending = later(sent);
    const api = asDesk(yours()).on(ANSWER, sending.answer);
    const user = open(AT);
    await user.type(await theBox(), "Good morning.{Enter}");

    expect(button("Sending…")).toBeDisabled();
    // The box can't be changed meanwhile, and keeps the keyboard.
    expect(box()).toHaveAttribute("readonly");
    expect(box()).toHaveFocus();
    await user.keyboard("{Enter}{Enter}");
    fireEvent.click(button("Sending…"));
    const form = box().closest("form");
    expect(form).not.toBeNull();
    if (form !== null) {
      fireEvent.submit(form);
    }
    expect(button("Hand back")).toBeDisabled();
    expect(api.to(ANSWER)).toHaveLength(1);

    sending.release();

    await waitFor(() => {
      expect(button("Send")).toBeEnabled();
    });
    expect(box()).toHaveValue("");
    expect(box()).not.toHaveAttribute("readonly");
    expect(api.to(ANSWER)).toHaveLength(1);
  });

  it("sends once where two presses come before the page has been drawn again", async () => {
    const api = asDesk(yours()).on(ANSWER, sent);
    const user = open(AT);
    await user.type(await theBox(), "Good morning.");

    // Inside `act`, React draws nothing until it is over: the button is as it was.
    const send = button("Send");
    act(() => {
      send.click();
      send.click();
    });

    await waitFor(() => {
      expect(box()).toHaveValue("");
    });
    expect(api.to(ANSWER)).toHaveLength(1);
  });

  it("sends at Enter, and not at Shift+Enter, which is a new line, nor at the Enter that ends an input method's composition", async () => {
    const api = asDesk(yours()).on(ANSWER, sent);
    const user = open(AT);
    await user.type(await theBox(), "Good{Shift>}{Enter}{/Shift}morning.");
    expect(box()).toHaveValue("Good\nmorning.");

    // As browsers say it, and as Safari does, which has ended the composition by then.
    fireEvent.keyDown(box(), { key: "Enter", isComposing: true });
    nothingBegun();
    fireEvent.keyDown(box(), { key: "Enter", keyCode: 229 });
    nothingBegun();
    expect(box()).toHaveValue("Good\nmorning.");

    await user.keyboard("{Enter}");

    await waitFor(() => {
      expect(api.to(ANSWER).map((call) => call.body)).toEqual([
        { text: "Good\nmorning." },
      ]);
    });
  });

  it("starts a new line at Enter where the main pointer is a finger, and the button sends both lines", async () => {
    mainPointerIs("coarse");
    const api = asDesk(yours()).on(ANSWER, sent);
    const user = open(AT);

    // Held down too: each is a new line of the browser's.
    await user.type(await theBox(), "Good{Enter>2/}morning.");

    expect(box()).toHaveValue("Good\n\nmorning.");
    nothingBegun();

    await user.click(button("Send"));

    await waitFor(() => {
      expect(box()).toHaveValue("");
    });
    expect(api.to(ANSWER).map((call) => call.body)).toEqual([
      { text: "Good\n\nmorning." },
    ]);
  });

  it.each([
    ["coarse", "Ctrl", "{Control>}{Enter}{/Control}"],
    ["coarse", "Cmd", "{Meta>}{Enter}{/Meta}"],
    ["fine", "Ctrl", "{Control>}{Enter}{/Control}"],
    ["fine", "Cmd", "{Meta>}{Enter}{/Meta}"],
    ["fine", "no key", "{Enter}"],
  ] as const)(
    "sends at Enter where the main pointer is %s, with %s held",
    async (pointer, _, keys) => {
      mainPointerIs(pointer);
      const api = asDesk(yours()).on(ANSWER, sent);
      const user = open(AT);
      await user.type(await theBox(), "Good morning.");

      await user.keyboard(keys);

      await waitFor(() => {
        expect(box()).toHaveValue("");
      });
      expect(api.to(ANSWER).map((call) => call.body)).toEqual([
        { text: "Good morning." },
      ]);
    },
  );

  it("sends nothing at an Enter that is held down, though the answer before it was refused, and writes no line", async () => {
    const api = asDesk(yours()).on(ANSWER, refuses(503, NOT_SENT_FOR_NOW));
    const user = open(AT);
    await user.type(await theBox(), "Good morning.{Enter}");
    await screen.findByText(NOT_SENT_FOR_NOW);
    await waitFor(() => {
      expect(button("Send")).toBeEnabled();
    });

    // Its repeats, heard once the refusal is there: what was typed is still in the box.
    // Each is kept from the browser too, which would write a new line.
    const held = { key: "Enter", repeat: true };
    expect(fireEvent.keyDown(box(), held)).toBe(false);
    nothingBegun();
    expect(fireEvent.keyDown(box(), held)).toBe(false);
    nothingBegun();
    expect(api.to(ANSWER)).toHaveLength(1);

    // Pressed anew, it sends.
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(api.to(ANSWER)).toHaveLength(2);
    });
  });

  it.each([
    ["sent", sent, ""],
    ["refused", refuses(503, NOT_SENT_FOR_NOW), "Good morning."],
  ])(
    "leaves the keyboard on a title that is being typed in the list, once the answer is %s",
    async (_, answered, left) => {
      const sending = later(answered);
      const api = asDesk(yours())
        .on("GET /api/conversations", () =>
          json(200, listed([summary(TYRES, "Tyres")])),
        )
        .on(ANSWER, sending.answer);
      const user = open(AT);
      await user.type(await theBox(), "Good morning.{Enter}");
      await user.click(await screen.findByRole("button", { name: /^Rename/ }));
      const title = screen.getByLabelText("Title");
      await user.type(title, " and");

      sending.release();
      await waitFor(() => {
        expect(button("Send")).toBeEnabled();
      });

      // Taken from it, the rest of the title would be typed into the answer's box, and
      // the Enter that saves the title would send it.
      expect(title).toHaveFocus();
      await user.keyboard(" rims");
      expect(title).toHaveValue("Tyres and rims");
      expect(box()).toHaveValue(left);
      expect(api.to(ANSWER)).toHaveLength(1);
    },
  );

  it("sends nothing of an empty box, and says so under it", async () => {
    const api = asDesk(yours()).on(ANSWER, sent);
    const user = open(AT);
    await user.type(await theBox(), "  ");

    await user.click(button("Send"));

    expect(box()).toHaveAccessibleDescription("Write an answer.");
    expect(box()).toBeInvalid();
    expect(box()).toHaveFocus();
    expect(api.to(ANSWER)).toHaveLength(0);

    // Said until the next answer is sent.
    await user.type(box(), "Good morning.");
    await user.click(button("Send"));
    await waitFor(() => {
      expect(box()).toHaveValue("");
    });
    expect(box()).toBeValid();
    expect(box()).not.toHaveAccessibleDescription();
  });

  it("sends nothing longer than the API takes, and says how long it is", async () => {
    const api = asDesk(yours()).on(ANSWER, sent);
    const user = open(AT);
    const long = "a".repeat(ANSWER_MAX + 225);
    await user.click(await theBox());
    await user.paste(long);

    await user.click(button("Send"));

    expect(box()).toHaveAccessibleDescription(
      "An answer has 4,096 characters at the most, and an emoji counts as two or more. This one has 4,321.",
    );
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue(long);
    expect(api.to(ANSWER)).toHaveLength(0);
  });

  it.each([
    ["the channel's refusal", refuses(409, "The channel refused the message.")],
    ["a failure for now", refuses(503, NOT_SENT_FOR_NOW)],
    ["no answer at all", unreachable],
  ])(
    "says %s, keeps what was typed, with the keyboard on the box, and reads the chat again",
    async (_, refusal) => {
      const api = asDesk(yours()).on(ANSWER, refusal);
      const user = open(AT);
      await user.type(await theBox(), "Good morning.");

      await user.click(button("Send"));

      expect(
        await screen.findByText(
          /The channel refused|couldn't be sent for now|can't be reached/,
        ),
      ).toBeInTheDocument();
      expect(box()).toHaveValue("Good morning.");
      expect(box()).toHaveFocus();
      expect(box()).toBeValid();
      expect(button("Send")).toBeEnabled();
      await waitFor(() => {
        expect(api.to(CHAT)).toHaveLength(2);
      });
    },
  );

  it("says under the box what the API refused its length for", async () => {
    const api = asDesk(yours()).on(ANSWER, () =>
      problem(422, "The request isn't valid.", {
        errors: [{ where: "body.text", problem: "too long" }],
      }),
    );
    const user = open(AT);
    await user.type(await theBox(), "Good morning.");

    await user.click(button("Send"));

    await waitFor(() => {
      expect(box()).toHaveAccessibleDescription(
        "The API didn’t take this answer: it takes 1 to 4,096 characters, and an emoji counts as two or more.",
      );
    });
    expect(screen.queryByText("The request isn't valid.")).toBeNull();
    expect(box()).toHaveValue("Good morning.");
    expect(box()).toHaveFocus();
    await waitFor(() => {
      expect(api.to(CHAT)).toHaveLength(2);
    });
  });

  it("takes the box away where another account has the chat meanwhile, and keeps what was typed for when it is back", async () => {
    timersByHand();
    asDesk(yours(), anothers(), yours()).on(
      ANSWER,
      refuses(409, TAKEN_BY_ANOTHER),
    );
    const user = open(AT);
    await user.type(await theBox(), "Good morning.");

    await user.click(button("Send"));

    await waitFor(() => {
      expect(noBox()).not.toBeInTheDocument();
    });
    expect(screen.getByText(TAKEN_BY_ANOTHER)).toBeInTheDocument();
    expect(main()).toHaveFocus();

    await timersPass(READ_AGAIN_MS + SECOND);

    expect(await theBox()).toHaveValue("Good morning.");
  });
});

describe("handing a chat back", () => {
  it("reads the chat once more, hands it back, and goes to the list, which says so, with the keyboard on the page's main", async () => {
    const api = asDesk(yours())
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, () => json(200, handedBack()));
    const user = open(AT);
    await theBox();
    const steps = window.history.length;

    await user.click(button("Hand back"));

    expect(
      await screen.findByText("The chat was handed back to the AI assistant."),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe("/inbox");
    // No step leads back to a chat that isn't there.
    expect(window.history.length).toBe(steps);
    expect(main()).toHaveFocus();
    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
    const asked = api.calls
      .filter((call) => call.path.startsWith("/api/inbox"))
      .map((call) => `${call.method} ${call.path}`);
    expect(asked).toEqual([
      `GET /api/inbox/${ID}`,
      `GET /api/inbox/${ID}`,
      `POST /api/inbox/${ID}/hand-back`,
      "GET /api/inbox",
    ]);
  });

  it("asks once, disabled meanwhile", async () => {
    const handing = later(() => json(200, handedBack()));
    const api = asDesk(yours())
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, handing.answer);
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));
    fireEvent.click(button("Hand back"));

    expect(button("Hand back")).toBeDisabled();
    expect(button("Send")).toBeDisabled();
    await waitFor(() => {
      expect(api.to(HAND_BACK)).toHaveLength(1);
    });
    handing.release();
    await screen.findByText("The chat was handed back to the AI assistant.");
    expect(api.to(HAND_BACK)).toHaveLength(1);
    expect(api.to(CHAT)).toHaveLength(2);
  });

  it("isn't overtaken by its own reading while the API tells the chat, which can take seconds", async () => {
    timersByHand();
    const handing = later(() => json(200, handedBack()));
    // From the hand-back on, a reading would say that the chat isn't there.
    const api = asDesk(yours(), yours(), refuses(404, NO_SUCH_CHAT))
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, handing.answer);
    const user = open(AT);
    await theBox();
    await user.click(button("Hand back"));
    await waitFor(() => {
      expect(api.to(HAND_BACK)).toHaveLength(1);
    });

    await timersPass(2 * READ_AGAIN_MS + SECOND);

    expect(screen.queryByText(GONE)).not.toBeInTheDocument();
    expect(api.to(CHAT)).toHaveLength(2);

    handing.release();

    expect(
      await screen.findByText("The chat was handed back to the AI assistant."),
    ).toBeInTheDocument();
    expect(main()).toHaveFocus();
  });

  it("says where the chat couldn't be told, and says it once: not after another chat was opened", async () => {
    const other = askedChat({ id: "01900000-0000-7000-8000-0000000000f9" });
    asDesk(yours())
      .on(LIST, () => json(200, inbox([other])))
      .on(HAND_BACK, () => json(200, handedBack(false)));
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));

    const words =
      "The chat was handed back, but it couldn’t be told that the AI assistant answers again.";
    expect(await screen.findByText(words)).toBeInTheDocument();

    await user.click(
      await screen.findByRole("link", { name: /Can I talk to a person/ }),
    );
    await user.click(
      await screen.findByRole("link", { name: "Back to the inbox" }),
    );
    await screen.findByRole("list", { name: "Chats that asked for a person" });
    expect(screen.queryByText(words)).not.toBeInTheDocument();
  });

  it("shows no row for the chat that was handed back, while the list is read anew", async () => {
    const reading = later(() => json(200, inbox()));
    asDesk(yours())
      .on(LIST, () => json(200, inbox([askedChat(YOURS)])), reading.answer)
      .on(HAND_BACK, () => json(200, handedBack()));
    const user = open("/inbox");
    await user.click(
      await screen.findByRole("link", { name: /Can I talk to a person/ }),
    );
    await theBox();

    await user.click(button("Hand back"));

    await screen.findByText("The chat was handed back to the AI assistant.");
    expect(screen.queryByText("Taken over by you")).not.toBeInTheDocument();
    expect(screen.getByText("Loading the inbox…")).toBeInTheDocument();
    reading.release();
    expect(
      await screen.findByText("No chat is waiting for a person."),
    ).toBeInTheDocument();
  });

  it("hands nothing back where the chat wrote something new, shows it, and hands back at the next press", async () => {
    const news = inboxLine("person", "It is urgent!", "2026-11-10T12:00:03Z");
    const api = asDesk(yours(), yours([ASKED, news]))
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, () => json(200, handedBack()));
    const user = open(AT);
    await theBox();
    expect(await texts()).toEqual(["Can I talk to a person?"]);

    await user.click(button("Hand back"));

    expect(await screen.findByText(SOMETHING_NEW)).toBeInTheDocument();
    expect(await texts()).toEqual(["Can I talk to a person?", "It is urgent!"]);
    expect(api.to(HAND_BACK)).toHaveLength(0);
    expect(window.location.pathname).toBe(AT);
    expect(button("Hand back")).toBeEnabled();
    expect(button("Hand back")).toHaveFocus();

    await user.click(button("Hand back"));

    await screen.findByText("The chat was handed back to the AI assistant.");
    expect(api.to(HAND_BACK)).toHaveLength(1);
  });

  it("hands nothing back where a line was kept late, and stands before one that was on the page", async () => {
    // Written while the bot was still sending an answer: kept once that was sent, dated
    // by when it came in, after the staff had answered.
    const late = inboxLine("person", "It is urgent!", "2026-11-10T11:59:00Z");
    const answered = inboxLine("staff", "Good morning.", NOON);
    const api = asDesk(yours([ASKED, answered]), yours([ASKED, late, answered]))
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, () => json(200, handedBack()));
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));

    expect(await screen.findByText(SOMETHING_NEW)).toBeInTheDocument();
    expect(await texts()).toEqual([
      "Can I talk to a person?",
      "It is urgent!",
      "Good morning.",
    ]);
    expect(api.to(HAND_BACK)).toHaveLength(0);
    expect(button("Hand back")).toHaveFocus();

    await user.click(button("Hand back"));

    await screen.findByText("The chat was handed back to the AI assistant.");
    expect(api.to(HAND_BACK)).toHaveLength(1);
  });

  it("holds again where the chat wrote again meanwhile", async () => {
    const one = inboxLine("person", "It is urgent!", "2026-11-10T12:00:03Z");
    const two = inboxLine("person", "Hello?", "2026-11-10T12:00:09Z");
    const api = asDesk(yours(), yours([ASKED, one]), yours([ASKED, one, two]));
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));
    await screen.findByText(SOMETHING_NEW);
    await user.click(button("Hand back"));

    await waitFor(async () => {
      expect(await texts()).toEqual([
        "Can I talk to a person?",
        "It is urgent!",
        "Hello?",
      ]);
    });
    expect(await screen.findByText(SOMETHING_NEW)).toBeInTheDocument();
    expect(api.to(HAND_BACK)).toHaveLength(0);
  });

  it("hands back a chat that another account has, by the same rule", async () => {
    const api = asDesk(anothers())
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, () => json(200, handedBack()));
    const user = open(AT);
    await theLog();

    await user.click(button("Hand back"));

    await screen.findByText("The chat was handed back to the AI assistant.");
    expect(api.to(CHAT)).toHaveLength(2);
  });

  it("says a refusal in the API's words, and reads the chat again", async () => {
    const api = asDesk(yours(), yours(), waiting()).on(
      HAND_BACK,
      refuses(409, NOT_TAKEN),
    );
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));

    expect(await screen.findByText(NOT_TAKEN)).toBeInTheDocument();
    await waitFor(() => {
      expect(button("Take over")).toBeEnabled();
    });
    expect(api.to(CHAT)).toHaveLength(3);
    // The button that was pressed has gone.
    expect(main()).toHaveFocus();
  });

  it("hands nothing back where the chat couldn't be read first", async () => {
    const api = asDesk(yours(), unreachable, yours());
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(button("Hand back")).toBeEnabled();
    });
    expect(button("Hand back")).toHaveFocus();
    expect(api.to(HAND_BACK)).toHaveLength(0);
    expect(api.to(CHAT)).toHaveLength(3);
  });

  it("leaves the keyboard where it was put while the chat was being handed back, unless it was on something of the chat, which goes", async () => {
    const [first, second] = [
      later(() => json(200, handedBack())),
      later(() => json(200, handedBack())),
    ];
    asDesk(yours())
      .on(LIST, () => json(200, inbox([askedChat(YOURS)])))
      .on(HAND_BACK, first.answer, second.answer);
    const user = open(AT);
    await theBox();
    await user.click(button("Hand back"));
    const elsewhere = button("New chat");
    act(() => {
      elsewhere.focus();
    });

    first.release();
    await screen.findByText("The chat was handed back to the AI assistant.");

    expect(elsewhere).toHaveFocus();

    // Of the chat, though of nothing that can be done to it: its lines.
    await user.click(
      await screen.findByRole("link", { name: /Can I talk to a person/ }),
    );
    await theBox();
    await user.click(button("Hand back"));
    const lines = await theLog();
    act(() => {
      lines.focus();
    });
    expect(lines).toHaveFocus();

    second.release();
    await screen.findByText("The chat was handed back to the AI assistant.");

    expect(main()).toHaveFocus();
  });

  it("takes nobody away from where they went meanwhile", async () => {
    const handing = later(() => json(200, handedBack()));
    const api = asDesk(yours())
      .on(LIST, () => json(200, inbox()))
      .on(HAND_BACK, handing.answer);
    const user = open(AT);
    await theBox();
    await user.click(button("Hand back"));
    await waitFor(() => {
      expect(api.to(HAND_BACK)).toHaveLength(1);
    });

    await user.click(screen.getByRole("button", { name: "New chat" }));
    handing.release();
    await user.type(await screen.findByLabelText("Message"), "Hello");

    expect(window.location.pathname).toBe("/");
    expect(screen.getByLabelText("Message")).toHaveFocus();
  });
});

describe("a chat that isn't in the inbox", () => {
  it("is said so where its first reading says it, and isn't asked for again", async () => {
    timersByHand();
    const api = asDesk(refuses(404, NO_SUCH_CHAT)).on(LIST, () =>
      json(200, inbox()),
    );
    const user = open(AT);

    await isGone();
    await timersPass(3 * READ_AGAIN_MS);
    expect(api.to(CHAT)).toHaveLength(1);

    await user.click(screen.getByRole("link", { name: "Back to the inbox" }));

    expect(window.location.pathname).toBe("/inbox");
    expect(main()).toHaveFocus();
  });

  it("is said so where a later reading says it, with the keyboard on the page's main where it was in the box", async () => {
    timersByHand();
    const api = asDesk(yours(), refuses(404, NO_SUCH_CHAT));
    const user = open(AT);
    await user.type(await theBox(), "Good mor");

    await timersPass(READ_AGAIN_MS + SECOND);

    await isGone();
    expect(main()).toHaveFocus();
    await timersPass(3 * READ_AGAIN_MS);
    expect(api.to(CHAT)).toHaveLength(2);
  });

  it("isn't asked for again when the window is returned to, where its first reading said so", async () => {
    const clock = clockAt();
    const api = asDesk(refuses(404, NO_SUCH_CHAT), yours());
    open(AT);
    await isGone();
    expect(api.to(CHAT)).toHaveLength(1);

    clock.advance(6 * SECOND);
    await returnToWindow();

    expect(api.to(CHAT)).toHaveLength(1);
    await isGone();
  });

  it("isn't asked for again when the window is returned to, where a later reading said so", async () => {
    const clock = clockAt();
    const api = asDesk(yours(), refuses(404, NO_SUCH_CHAT), yours());
    open(AT);
    await theBox();
    clock.advance(6 * SECOND);
    // The chat is read again then, which says that it has gone.
    await returnToWindow();
    expect(api.to(CHAT)).toHaveLength(2);
    await isGone();

    clock.advance(6 * SECOND);
    await returnToWindow();

    expect(api.to(CHAT)).toHaveLength(2);
    await isGone();
  });

  it.each([
    ["taking it over", waiting(), "Take over", TAKE_OVER, 1],
    ["answering in it", yours(), "Send", ANSWER, 1],
    // The reading that comes first said that it was there.
    ["handing it back", yours(), "Hand back", HAND_BACK, 2],
  ])(
    "is said so where %s says it, and isn't asked for again",
    async (_, read, name, route, reads) => {
      timersByHand();
      const api = asDesk(read).on(route, refuses(404, NO_SUCH_CHAT));
      const user = open(AT);
      await theLog();
      if (name === "Send") {
        await user.type(box(), "Good morning.");
      }

      await user.click(button(name));

      await isGone();
      expect(main()).toHaveFocus();
      expect(api.to(route)).toHaveLength(1);
      await timersPass(3 * READ_AGAIN_MS);
      expect(api.to(CHAT)).toHaveLength(reads);
    },
  );

  it("is said so where the reading before a hand-back says it, and nothing is handed back", async () => {
    const api = asDesk(yours(), refuses(404, NO_SUCH_CHAT));
    const user = open(AT);
    await theBox();

    await user.click(button("Hand back"));

    await isGone();
    expect(main()).toHaveFocus();
    expect(api.to(HAND_BACK)).toHaveLength(0);
    expect(api.to(CHAT)).toHaveLength(2);
  });
});

describe("a chat that can't be read", () => {
  it("is told in the API's words where the plan no longer includes the inbox, and nothing of the chat stays", async () => {
    timersByHand();
    const words = 'Your plan, "Free", doesn\'t include the inbox.';
    asDesk(yours(), refuses(403, words));
    open(AT);
    await theBox();

    await timersPass(READ_AGAIN_MS + SECOND);

    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(main().textContent).toBe(`Inbox${words}`);
  });

  it("offers a new session once this one has ended, also where an action says so", async () => {
    asDesk(yours(), refuses(401, "No session, or it has ended.")).on(
      ANSWER,
      refuses(401, "No session, or it has ended."),
    );
    const user = open(AT);
    await user.type(await theBox(), "Good morning.{Enter}");

    const anew = await screen.findByRole("button", {
      name: "Start a new session",
    });
    // Nothing of the chat stays, and the keyboard, which was in its box, isn't lost.
    expect(main().textContent).toBe(
      "InboxYour session has ended.Start a new session",
    );
    expect(main()).toHaveFocus();
    await user.click(anew);

    expect(window.location.pathname).toBe("/");
    expect(main()).toHaveFocus();
  });

  it("explains at the first reading, and shows the chat when asked again, with the keyboard on the page's main", async () => {
    asDesk(unreachable, waiting());
    const user = open(AT);

    expect(await screen.findByText(UNREAD)).toBeInTheDocument();
    expect(screen.queryByText("Loading the chat…")).not.toBeInTheDocument();
    await user.click(button("Try again"));

    expect(await theLog()).toBeInTheDocument();
    expect(screen.queryByText(UNREAD)).not.toBeInTheDocument();
    expect(main()).toHaveFocus();
  });
});

describe("a chat read again", () => {
  it("is read every five seconds, and shows what came, with what was being typed left as it is", async () => {
    timersByHand();
    const news = inboxLine("person", "It is urgent!", NOON);
    const api = asDesk(yours(), yours([ASKED, news]));
    const user = open(AT);
    await user.type(await theBox(), "Good mor");
    expect(api.to(CHAT)).toHaveLength(1);

    await timersPass(READ_AGAIN_MS + SECOND);

    expect(api.to(CHAT)).toHaveLength(2);
    await waitFor(async () => {
      expect(await texts()).toEqual([
        "Can I talk to a person?",
        "It is urgent!",
      ]);
    });
    expect(box()).toHaveValue("Good mor");
    expect(box()).toHaveFocus();

    await timersPass(READ_AGAIN_MS + SECOND);
    expect(api.to(CHAT)).toHaveLength(3);
  });

  it("is read when the window is returned to", async () => {
    const clock = clockAt();
    const news = inboxLine("person", "It is urgent!", NOON);
    const api = asDesk(yours(), yours([ASKED, news]));
    open(AT);
    await theBox();
    expect(api.to(CHAT)).toHaveLength(1);

    clock.advance(6 * SECOND);
    await returnToWindow();

    expect(api.to(CHAT)).toHaveLength(2);
    await waitFor(async () => {
      expect(await texts()).toContain("It is urgent!");
    });
  });

  it("isn't read by the timer while the window is hidden, and is once it is seen again", async () => {
    timersByHand();
    const api = asDesk(yours());
    open(AT);
    await theBox();

    windowIs("hidden");
    await timersPass(3 * READ_AGAIN_MS);
    expect(api.to(CHAT)).toHaveLength(1);

    windowIs("visible");
    await timersPass(READ_AGAIN_MS);
    expect(api.to(CHAT)).toHaveLength(2);
  });

  it("is read five seconds after the last time by the timer also where an action read it in between", async () => {
    timersByHand();
    const answered = inboxLine("staff", "Good morning.", NOON);
    const api = asDesk(yours(), yours([ASKED, answered])).on(ANSWER, () =>
      json(201, answered),
    );
    const user = open(AT);
    await theBox();
    // A second before the timer's reading is due, however long the answer takes to type:
    // only the test moves the timer. In numbers, not by the constant's name: that it is
    // five seconds is what this holds.
    await timersPass(4 * SECOND);
    await user.type(box(), "Good morning.{Enter}");
    // The action's own reading, over and on the page.
    await waitFor(async () => {
      expect(await texts()).toContain("Good morning.");
    });
    expect(api.to(CHAT)).toHaveLength(2);

    await timersPass(SECOND);

    expect(api.to(CHAT)).toHaveLength(3);
  });

  it("writes no line anew where the oldest is no longer said, as with each new one past 200", async () => {
    timersByHand();
    const answered = inboxLine("staff", "Good morning.", NOON);
    const news = inboxLine("person", "It is urgent!", "2026-11-10T12:00:03Z");
    asDesk(
      yours([ASKED, answered]),
      says(chatLines([answered, news], { ...YOURS, earlier: true })),
    );
    open(AT);
    const [, before] = within(await theLog()).getAllByRole("article");
    expect(before).toHaveTextContent("Good morning.");

    await timersPass(READ_AGAIN_MS + SECOND);

    await waitFor(async () => {
      expect(await texts()).toEqual(["Good morning.", "It is urgent!"]);
    });
    // The very element, one place further up: for a reader who has scrolled to it, and
    // for a screen reader, to which every line written anew is news.
    const [first] = within(await theLog()).getAllByRole("article");
    expect(first).toBe(before);
  });

  it("isn't asked for by itself while its last reading failed, keeps the lines, and is again after Try again", async () => {
    timersByHand();
    const api = asDesk(yours(), unreachable, yours());
    const user = open(AT);
    await theBox();

    await timersPass(READ_AGAIN_MS + SECOND);
    expect(await screen.findByText(UNREAD)).toBeInTheDocument();
    expect(await texts()).toEqual(["Can I talk to a person?"]);
    await timersPass(3 * READ_AGAIN_MS);
    expect(api.to(CHAT)).toHaveLength(2);

    await user.click(button("Try again"));
    await waitFor(() => {
      expect(screen.queryByText(UNREAD)).not.toBeInTheDocument();
    });
    expect(api.to(CHAT)).toHaveLength(3);
    expect(main()).toHaveFocus();

    await timersPass(READ_AGAIN_MS + SECOND);
    expect(api.to(CHAT)).toHaveLength(4);
  });
});
