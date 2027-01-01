// The box a question is written in, driven as a person would and as the browser does.
// Its text is the browser's own: the page hears of typing, reads the box when a question
// is sent, and writes it in five places alone, emptied at a send, a question that didn't
// arrive put back, and only into a box that holds nothing, at the beginning and the
// cancelling of an edit, whose tests are edit.test.tsx's, and what it held when its
// conversation last left the page put in as that comes, whose tests are draft.test.tsx's
// (ADR 0015, revision "the box's text is the browser's own, and no draw writes it", and
// ADR 0095). A draw of the page never writes it:
// a commit between the text's arrival in the box and the page's hearing of it wrote the
// page's older, empty text over it, and the question was gone.
//
// Against the fake API (tests/fake-api.ts). Two helpers stand for what the browser does
// apart from a person's keys: the text's arrival in the box, which tells nobody yet, and
// the event that then tells of it. A key that user-event presses does both at once.
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Turn } from "@/lib/api/client";
import {
  answer,
  conversation,
  fakeApi,
  json,
  later,
  listed,
  models,
  problem,
  question,
  sentByHand,
  streamed,
  summary,
  turn,
  usage,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { ask, mainPointerIs, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";
const LIST = "GET /api/conversations";
const MODELS = "GET /api/models";
const USAGE = "GET /api/usage";
const SECOND_ANSWER = "01900000-0000-7000-8000-000000000004";
const QUESTION = "Why is the sky blue?";
/** What the model answers, whatever it is asked: the recorded turn's echo. */
const ECHO = "Echo: Why is the sky blue?";
/** A refusal after which the question isn't in any conversation the server has, in the
 * API's words, and what the page says of it first. */
const TOO_MANY = "Too many messages in a short time. Try again in 40 seconds.";
const TOO_SOON = "Too many messages in a short time.";
/** The one conversation the fake API lists. */
const TYRES = "01900000-0000-7000-8000-0000000000c2";

/** The text's arrival in the box, unheard: the browser's own editing, as a key, a paste
 * or a dictation puts text there. It goes past React's note of what the box holds, and
 * past user-event's, and tells nobody: no event is sent. */
function arrives(box: HTMLElement, text: string): void {
  Object.getOwnPropertyDescriptor(
    HTMLTextAreaElement.prototype,
    "value",
  )?.set?.call(box, text);
}

/** The browser telling of it: the `input` event that follows, which bubbles to where
 * React listens. It carries no text: the text is in the box already. */
function toldOf(box: HTMLElement): void {
  fireEvent.input(box);
}

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

function send(): HTMLElement {
  return screen.getByRole("button", { name: "Send" });
}

/** The words of each question the page sent, in the order it sent them. */
function asked(api: FakeApi): string[] {
  return api.to(TURNS).map((call) => {
    const body = call.body as {
      message?: { parts: { type: string; text?: string }[] };
    };
    return (body.message?.parts ?? []).map((part) => part.text ?? "").join("");
  });
}

/** The page's three first lists, each with what only it brings onto the page. */
const LISTS = [
  {
    list: "the models",
    route: MODELS,
    body: () => json(200, models()),
    // The switch for reasoning, which comes with the model that answers.
    brought: () => screen.findByLabelText("Think before answering"),
  },
  {
    list: "the conversations",
    route: LIST,
    body: () => json(200, listed([summary(TYRES, "Flat tyres")])),
    brought: () => screen.findByRole("link", { name: "Flat tyres" }),
  },
  {
    list: "the usage",
    route: USAGE,
    body: () => json(200, usage()),
    // What the meter under the list says of a session that hasn't started.
    brought: () => screen.findByText("Starts with your next question"),
  },
];

describe("the box's text", () => {
  it.each(LISTS)(
    "stays when $list arrive before the page has heard of it, and is sent once the browser tells of it",
    async ({ route, body, brought }) => {
      const held = later(body);
      const api = fakeApi()
        .on(LIST, () => json(200, listed([summary(TYRES, "Flat tyres")])))
        .on(route, held.answer)
        .on(TURNS, () => streamed("answer.sse"));
      const user = open();
      const written = await screen.findByLabelText("Message");
      // The other two lists are on the page already: what comes next is this one's
      // arrival alone.
      for (const other of LISTS) {
        if (other.route !== route) {
          await other.brought();
        }
      }

      arrives(written, QUESTION);
      held.release();
      await brought();

      expect(written).toHaveValue(QUESTION);
      // The page hasn't heard of it: nothing can be sent yet.
      expect(send()).toBeDisabled();

      toldOf(written);

      expect(send()).toBeEnabled();
      await user.click(send());
      expect(await screen.findByText(ECHO)).toBeInTheDocument();
      expect(asked(api)).toEqual([QUESTION]);
      expect(written).toHaveValue("");
    },
  );

  it("is sent as the box holds it, also where the page has heard of only a part of it", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    const written = await screen.findByLabelText("Message");
    await user.type(written, "Hello");

    arrives(written, "Hello early");
    // Sent from the box, where the keyboard is: nothing tells the page of the rest
    // first. Taken off the box by a press on Send, the keyboard would have the browser
    // tell of a change on its way out.
    await user.keyboard("{Enter}");

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(asked(api)).toEqual(["Hello early"]);
    expect(written).toHaveValue("");
  });

  it.each([
    ["that says it is composing", { isComposing: true }],
    // Safari has ended the composition by then, and says so.
    [
      "that has an input method's key code alone, as Safari's",
      { keyCode: 229 },
    ],
  ])(
    "isn't sent by the Enter that ends an input method's composition, a keydown %s",
    async (_, keydown) => {
      const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
      const user = open();
      const written = await screen.findByLabelText("Message");
      await user.type(written, QUESTION);

      fireEvent.keyDown(written, { key: "Enter", ...keydown });

      // A question that is sent leaves the box at once.
      expect(written).toHaveValue(QUESTION);
      expect(send()).toBeEnabled();

      await user.keyboard("{Enter}");

      expect(await screen.findByText(ECHO)).toBeInTheDocument();
      expect(asked(api)).toEqual([QUESTION]);
    },
  );

  it("is sent without the blank space around it", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    const written = await screen.findByLabelText("Message");
    await user.type(written, "  Hello  ");
    await user.keyboard("{Enter}");

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(asked(api)).toEqual(["Hello"]);
    expect(written).toHaveValue("");
  });

  it("is heard when the same words are put into it in one go again after they were sent", async () => {
    // The box emptied at a send goes through React's note of what it holds: written
    // past that note, the note would still hold the words sent, and the same words
    // pasted again would be no change to report. Typed key by key, each key is one.
    // The second time the words arrive as the browser's own edit puts them there, and
    // not by the driver's paste: the driver keeps a note of the box of its own, which
    // such a write goes past as well, and its paste would then add to the words sent.
    const api = fakeApi().on(
      TURNS,
      () => streamed("answer.sse"),
      () => streamed("answer.sse", SECOND_ANSWER),
    );
    const user = open();
    const written = await screen.findByLabelText("Message");
    await user.click(written);
    await user.paste(QUESTION);
    await user.click(send());
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Send" })).toBeDisabled();
    expect(written).toHaveValue("");

    arrives(written, QUESTION);
    toldOf(written);

    expect(written).toHaveValue(QUESTION);
    expect(send()).toBeEnabled();
    await user.click(send());
    await waitFor(() => {
      expect(screen.getAllByText(ECHO)).toHaveLength(2);
    });
    expect(asked(api)).toEqual([QUESTION, QUESTION]);
    expect(written).toHaveValue("");
  });
});

describe("Enter in the box", () => {
  const LINES = "Why is\nthe sky blue?";
  const WITH_A_KEY: [held: string, keys: string][] = [
    ["Ctrl", "{Control>}{Enter}{/Control}"],
    ["Cmd", "{Meta>}{Enter}{/Meta}"],
  ];

  it("starts a new line where the main pointer is a finger, and the button sends both lines", async () => {
    mainPointerIs("coarse");
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    const written = await screen.findByLabelText("Message");

    await user.type(written, "Why is{Enter}the sky blue?");

    // The key is the browser's, which writes the line. A question that is sent leaves
    // the box at once.
    expect(written).toHaveValue(LINES);
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(asked(api)).toEqual([]);

    await user.click(send());

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(asked(api)).toEqual([LINES]);
    expect(written).toHaveValue("");
  });

  it("starts a new line at Shift+Enter too where the main pointer is a finger", async () => {
    mainPointerIs("coarse");
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    const written = await screen.findByLabelText("Message");

    await user.type(written, "Why is{Shift>}{Enter}{/Shift}the sky blue?");

    expect(written).toHaveValue(LINES);
    expect(asked(api)).toEqual([]);
  });

  it.each(WITH_A_KEY)(
    "sends with %s held where the main pointer is a finger, as on a tablet's keyboard",
    async (_, keys) => {
      mainPointerIs("coarse");
      const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
      const user = open();
      const written = await screen.findByLabelText("Message");
      await user.type(written, "Why is{Enter}the sky blue?");

      await user.keyboard(keys);

      expect(await screen.findByText(ECHO)).toBeInTheDocument();
      expect(asked(api)).toEqual([LINES]);
      expect(written).toHaveValue("");
    },
  );

  it.each([["no key", "{Enter}"] as const, ...WITH_A_KEY])(
    "sends with %s held where the main pointer is a mouse, and starts a new line with Shift",
    async (_, keys) => {
      mainPointerIs("fine");
      const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
      const user = open();
      const written = await screen.findByLabelText("Message");
      await user.type(written, "Why is{Shift>}{Enter}{/Shift}the sky blue?");
      expect(written).toHaveValue(LINES);

      await user.keyboard(keys);

      expect(await screen.findByText(ECHO)).toBeInTheDocument();
      expect(asked(api)).toEqual([LINES]);
      expect(written).toHaveValue("");
    },
  );

  // A key that is held down repeats, and its repeats come to wherever the keyboard has
  // gone meanwhile: to the box, from "Edit" and from the way to the newest message, which
  // Enter presses. `fireEvent` says whether the page left the key to the browser.
  it("sends nothing at the repeat of an Enter that is held down, and has no line written", async () => {
    mainPointerIs("fine");
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    const written = await screen.findByLabelText("Message");
    await user.type(written, QUESTION);

    expect(fireEvent.keyDown(written, { key: "Enter", repeat: true })).toBe(
      false,
    );

    expect(asked(api)).toEqual([]);
    expect(written).toHaveValue(QUESTION);

    // The press itself sends, as ever.
    await user.keyboard("{Enter}");
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(asked(api)).toEqual([QUESTION]);
  });

  it("leaves the repeat of an Enter to the browser where the main pointer is a finger, and of Shift+Enter anywhere: each writes lines", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    const written = await screen.findByLabelText("Message");
    await user.type(written, QUESTION);

    mainPointerIs("fine");
    expect(
      fireEvent.keyDown(written, {
        key: "Enter",
        shiftKey: true,
        repeat: true,
      }),
    ).toBe(true);
    mainPointerIs("coarse");
    expect(fireEvent.keyDown(written, { key: "Enter", repeat: true })).toBe(
      true,
    );

    expect(asked(api)).toEqual([]);
  });

  it("takes the repeat of an Enter for no press on Send, on Stop, which Send becomes as it sends, or on a row of the list", async () => {
    const arriving = sentByHand("answer.sse");
    const api = fakeApi()
      .on(TURNS, arriving.answer)
      .on(LIST, () => json(200, listed([summary(TYRES, "Flat tyres")])));
    const user = open();
    await user.type(await screen.findByLabelText("Message"), QUESTION);
    const row = await screen.findByRole("link", { name: "Flat tyres" });

    for (const pressed of [send(), row]) {
      expect(fireEvent.keyDown(pressed, { key: "Enter", repeat: true })).toBe(
        false,
      );
      // The press itself is the browser's, which presses the button or follows the link.
      expect(fireEvent.keyDown(pressed, { key: "Enter" })).toBe(true);
    }

    await user.click(send());
    arriving.send(5);
    const stop = await screen.findByRole("button", { name: "Stop" });
    // No press comes of the repeat: the answer is written on.
    expect(fireEvent.keyDown(stop, { key: "Enter", repeat: true })).toBe(false);
    arriving.end();
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(asked(api)).toEqual([QUESTION]);
  });
});

describe("a question that didn't arrive", () => {
  it("goes back into an empty box, from which it can be sent at once", async () => {
    const api = fakeApi()
      .on(
        TURNS,
        () => problem(429, TOO_MANY, { retry_after: 40 }),
        () => streamed("answer.sse"),
      )
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open();
    await ask(user, QUESTION);

    expect(await screen.findByText(TOO_SOON)).toBeInTheDocument();
    expect(box()).toHaveValue(QUESTION);
    // Nothing was typed: the page put the words there, and knows that the box holds
    // some.
    expect(send()).toBeEnabled();
    await user.click(send());

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(asked(api)).toEqual([QUESTION, QUESTION]);
    expect(box()).toHaveValue("");
  });

  it("doesn't go back over text in the box that the page hasn't heard of yet", async () => {
    const read = later(() => problem(404, "No such conversation."));
    const api = fakeApi()
      .on(TURNS, () => problem(429, TOO_MANY, { retry_after: 40 }))
      .on(CONVERSATION, read.answer);
    const user = open();
    await ask(user, QUESTION);
    // The page asks what the server has of the conversation, and until it is told,
    // the question stands on the page, and the box is empty.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    expect(screen.getByRole("article", { name: "You" })).toBeInTheDocument();
    expect(box()).toHaveValue("");

    arrives(box(), "Other words");
    read.release();

    // The server has none: the question goes from the page, and would go back into an
    // empty box now.
    await waitFor(() => {
      expect(screen.queryByRole("article")).not.toBeInTheDocument();
    });
    expect(box()).toHaveValue("Other words");
    expect(send()).toBeDisabled();

    toldOf(box());

    expect(send()).toBeEnabled();
    expect(box()).toHaveValue("Other words");
  });
});

// Send and Stop are one element, so that the keyboard stays on it as a question is sent by
// it. Turned off with the keyboard on it, it would leave the keyboard on nothing, in every
// browser: the page puts it on the box (ADR 0015, revision "the keyboard goes on where
// what it was on is turned off or leaves the page"). Each test says where it is then.
describe("the keyboard on the button that is Send and Stop in turn", () => {
  const STOPPED = "This answer was stopped before it was finished.";

  const stop = () => screen.findByRole("button", { name: "Stop" });

  /** The conversation on the page as the server has it once its answer was stopped, or
   * while `turnNow` writes one. */
  function withItsAnswer(api: FakeApi, turnNow?: Turn): Response {
    const [call] = api.to(TURNS);
    const { message } = call?.body as { message: { id: string } };
    const asks = question(message.id, QUESTION);
    return json(
      200,
      turnNow === undefined
        ? conversation(call?.path.split("/")[3] ?? "", [
            asks,
            answer(
              RECORDED.answer,
              "Echo: Why",
              message.id,
              turn({ status: "stopped", finish_reason: null }),
            ),
          ])
        : conversation(call?.path.split("/")[3] ?? "", [asks], turnNow),
    );
  }

  /** The page, with a question asked by Enter on Send, and its answer begun. */
  async function askedByTheButton({ strict = false } = {}) {
    const arriving = sentByHand("answer.sse");
    const api = fakeApi().on(TURNS, arriving.answer);
    api.on(CONVERSATION, () => withItsAnswer(api));
    const user = open("/", { strict });
    await user.type(await screen.findByLabelText("Message"), QUESTION);
    const button = send();
    act(() => {
      button.focus();
    });
    await user.keyboard("{Enter}");
    arriving.send(5);
    await screen.findByText(/^Echo: Why/);
    return { api, user, button, arriving };
  }

  it.each([
    ["", false],
    [", in StrictMode as in development", true],
  ])(
    "stays on it while the answer is written, and goes on the box once that has ended%s",
    async (_, strict) => {
      const { button, arriving } = await askedByTheButton({ strict });
      expect(await stop()).toBe(button);
      expect(button).toHaveFocus();

      arriving.end();

      expect(await screen.findByRole("button", { name: "Send" })).toBe(button);
      expect(button).toBeDisabled();
      expect(box()).toHaveFocus();
      expect(box()).toHaveValue("");
    },
  );

  it.each([
    ["Enter", (user: UserEvent) => user.keyboard("{Enter}")],
    ["Space", (user: UserEvent) => user.keyboard(" ")],
    // As Chromium and Firefox put it on a button that the pointer presses, and WebKit
    // doesn't.
    [
      "the pointer",
      async (user: UserEvent) => {
        await user.click(await stop());
      },
    ],
  ])("goes on the box after Stop by %s", async (_, press) => {
    const { user, button } = await askedByTheButton();

    await press(user);

    expect(await screen.findByText(STOPPED)).toBeInTheDocument();
    expect(send()).toBe(button);
    expect(button).toBeDisabled();
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue("");
  });

  // A finger puts the keyboard on the button it presses, on an Android phone, and the box
  // may bring up the keyboard on the screen, over the answer that is being read.
  describe.each([
    { pointer: "fine", goes: "goes on the box" },
    { pointer: "coarse", goes: "doesn't go on the box" },
  ] as const)("where the main pointer is $pointer", ({ pointer, goes }) => {
    const where = () =>
      pointer === "fine" ? expect(box()) : expect(box()).not;

    it(`${goes} once an answer has ended`, async () => {
      mainPointerIs(pointer);
      const { button, arriving } = await askedByTheButton();
      expect(button).toHaveFocus();

      arriving.end();

      expect(
        await screen.findByRole("button", { name: "Send" }),
      ).toBeDisabled();
      where().toHaveFocus();
    });

    it(`${goes} after the pointer's press on Stop`, async () => {
      mainPointerIs(pointer);
      const { user } = await askedByTheButton();

      await user.click(await stop());

      expect(await screen.findByText(STOPPED)).toBeInTheDocument();
      expect(send()).toBeDisabled();
      where().toHaveFocus();
    });
  });

  it("stays on it after a Stop where the box holds words, which it can send", async () => {
    const { user, button } = await askedByTheButton();
    await user.type(box(), "And at sunset?");
    act(() => {
      button.focus();
    });

    await user.keyboard("{Enter}");

    expect(await screen.findByText(STOPPED)).toBeInTheDocument();
    expect(send()).toBeEnabled();
    expect(send()).toHaveFocus();
    expect(box()).toHaveValue("And at sunset?");
  });

  it("goes on the box where Send is turned off over words too, as while the page asks to read another answer along", async () => {
    const { api, user, button } = await askedByTheButton();
    // By the time the server is heard, another window has asked for another answer.
    const reading = later(() => streamed("again.sse"));
    api
      .on(CONVERSATION, () =>
        withItsAnswer(
          api,
          turn({
            id: "01900000-0000-7000-8000-0000000000f9",
            status: "running",
            finish_reason: null,
          }),
        ),
      )
      .on("GET /api/conversations/*/turns/*/stream", reading.answer);
    await user.type(box(), "And at sunset?");
    act(() => {
      button.focus();
    });

    await user.keyboard("{Enter}");

    await waitFor(() => {
      expect(send()).toBeDisabled();
    });
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue("And at sunset?");
    reading.release();
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
  });

  it("goes on the box when the page hears that the model can't answer", async () => {
    const reading = later(() => json(200, models({ status: "unreachable" })));
    fakeApi().on(MODELS, reading.answer);
    const user = open();
    await user.type(await screen.findByLabelText("Message"), QUESTION);
    act(() => {
      send().focus();
    });
    expect(send()).toBeEnabled();

    reading.release();

    await waitFor(() => {
      expect(send()).toBeDisabled();
    });
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue(QUESTION);
  });

  it.each([
    { on: "another button", element: () => screen.getByText("New chat") },
    { on: "nothing", element: () => document.body },
  ])(
    "stays on $on when an answer ends, as its reader left it",
    async ({ element }) => {
      const { button, arriving } = await askedByTheButton();
      act(() => {
        button.blur();
        element().focus();
      });

      arriving.end();

      expect(
        await screen.findByRole("button", { name: "Send" }),
      ).toBeDisabled();
      expect(element()).toHaveFocus();
    },
  );
});
