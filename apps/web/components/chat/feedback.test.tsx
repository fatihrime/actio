// What is said of an answer, that it was good or bad, by the two buttons under it (ADR
// 0100): where they stand and when, which is pressed, what a press asks the API and when the
// page shows it, and what becomes of a press the API refuses. Driven as a person would,
// against the fake API (tests/fake-api.ts), which keeps what it is sent unless a test says
// otherwise.
//
// That they stand after the control of an answer's versions, in one line, is
// components/chat/versions.test.tsx's, and that they wait for the code that draws the
// answer's words components/chat/renderer.test.tsx's. That the server keeps what was said,
// over a reload, is e2e/feedback.spec.ts's. The code that draws markdown is the real one
// here, and one of the page's own rules, which it runs whenever it works a piece of an
// answer out, counts how often that is (`workedOut`).
import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Rating, StoredMessage, Turn } from "@/lib/api/client";
import type * as MarkdownRules from "@/lib/chat/markdown";
import { SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  amongVersions,
  answer,
  asKept,
  brokenAfter,
  conversation,
  fakeApi,
  heldAfter,
  json,
  later,
  problem,
  question,
  saidToBe,
  sentByHand,
  streamed,
  turn,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const workedOut = vi.hoisted(() => ({ times: 0 }));

vi.mock("@/lib/chat/markdown", async (importOriginal) => {
  const real = await importOriginal<typeof MarkdownRules>();
  return {
    ...real,
    // By the same name: the library keeps what it made of a rule by that.
    htmlAsWritten: function htmlAsWritten() {
      const read = real.htmlAsWritten();
      return (tree: Parameters<typeof read>[0]) => {
        workedOut.times += 1;
        read(tree);
      };
    },
  };
});

const CONVERSATION = "GET /api/conversations/*";
const FEEDBACK = "PUT /api/conversations/*/messages/*/feedback";
const BRANCH = "PUT /api/conversations/*/branch";
const TURNS = "POST /api/conversations/*/turns";
const LIST = "GET /api/conversations";

const AT = `/c/${RECORDED.conversation}`;

const GOOD = "Good answer";
const BAD = "Bad answer";
type Name = typeof GOOD | typeof BAD;

const TYRE = "Which tyre fits the Tern 3?";
const INCHES = "One of **28 inches**.\n\n- The black one\n- The white one";
/** Those words as the page draws them. */
const INCHES_DRAWN = "One of 28 inches.";
const TUBE = "And which tube?";
const SAME = "The tube of the *same* size.";
const SAME_DRAWN = "The tube of the same size.";
/** The recorded answer's words, whatever was asked. */
const ECHO = "Echo: Why is the sky blue?";
/** How many events `answer.sse` has up to its `finish`, that one included: all but the
 * `[DONE]` that ends it. */
const UP_TO_THE_END = 12;

const NO_SUCH_ANSWER = "This conversation has no such answer.";
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";
/** What the page says while it owes a read of the conversation, and keeps trying. */
const TRYING =
  "Actio's server can't be reached. The page keeps trying, and goes on once it answers.";
const NOT_NOW = "This can't be done right now. Try again.";
const GONE =
  "This conversation was deleted. A question asked here starts a new one.";

function saved(messages: StoredMessage[], unanswered: Turn | null = null) {
  return conversation(RECORDED.conversation, messages, unanswered);
}

/** Two questions answered, with what was said of each answer. */
function twoAnswers(first: Rating | null = null, second: Rating | null = null) {
  return saved([
    question("q1", TYRE),
    saidToBe(answer("a1", INCHES, "q1"), first),
    question("q2", TUBE, "a1"),
    saidToBe(answer("a2", SAME, "q2"), second),
  ]);
}

/** The buttons called `name`, one under each answer that has them, from the top. */
function thumbs(name: Name): HTMLElement[] {
  return screen.queryAllByRole("button", { name });
}

function thumb(name: Name, at = 0): HTMLElement {
  const button = thumbs(name)[at];
  if (button === undefined) {
    throw new Error(`there is no "${name}" under answer ${String(at)}`);
  }
  return button;
}

/** What the page says was said of each answer, from the top: by which of its two buttons
 * is pressed. */
function said(): (Rating | null)[] {
  return thumbs(GOOD).map((good, at) => {
    const pressed = [good, thumb(BAD, at)].map(
      (button) => button.getAttribute("aria-pressed") === "true",
    );
    expect(pressed).not.toEqual([true, true]);
    return pressed[0] === true ? "good" : pressed[1] === true ? "bad" : null;
  });
}

/** What the page asked the server to keep: of which answer, and what. */
function asked(api: FakeApi): [string | undefined, unknown][] {
  return api
    .to(FEEDBACK)
    .map((call) => [
      call.path.split("/").at(-2),
      (call.body as { rating: unknown }).rating,
    ]);
}

/** What each message on the page says, from the top. */
function onThePage(): string[] {
  return screen.queryAllByRole("article").map((message) => message.textContent);
}

function answers(): HTMLElement[] {
  return screen.getAllByRole("article", { name: "Actio" });
}

function log(): HTMLElement {
  return screen.getByRole("log", { name: "Conversation" });
}

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

/** No server answers. */
function lost(): Response {
  throw new TypeError("fetch failed");
}

/** Give the page a moment, when nothing is to change: whatever it does with what
 * arrived takes it milliseconds. */
async function afterAMoment(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, 100);
      }),
  );
}

/** Wait until both answers of `twoAnswers` are drawn, as markdown. */
async function bothShown(): Promise<void> {
  expect(await screen.findByText("28 inches")).toHaveClass("font-semibold");
  expect(await screen.findByText("same")).toBeVisible();
}

beforeEach(() => {
  workedOut.times = 0;
});

describe("under an answer that is over", () => {
  it("two buttons stand after what it took, in a line of their own where it has one version, and in no message", async () => {
    fakeApi().on(CONVERSATION, () => json(200, twoAnswers()));
    open(AT);
    await bothShown();

    // Under each answer, and under no question.
    expect(thumbs(GOOD)).toHaveLength(2);
    expect(thumbs(BAD)).toHaveLength(2);
    const took = screen.getAllByRole("list", {
      name: "What this answer took",
    });
    for (const [at, shown] of answers().entries()) {
      const [good, bad] = [thumb(GOOD, at), thumb(BAD, at)];
      const line = good.parentElement;
      expect([...(line?.children ?? [])]).toEqual([good, bad]);
      expect(shown.nextElementSibling).toBe(took[at]);
      expect(took[at]?.nextElementSibling).toBe(line);
      // The log says what is added to it, and this is no news.
      expect(line).toHaveAttribute("aria-live", "off");
      for (const [button, name] of [
        [good, GOOD],
        [bad, BAD],
      ] as const) {
        expect(button).toHaveAttribute("title", name);
        expect(button).toHaveAttribute("aria-pressed", "false");
        expect(button).toBeEnabled();
        // Its picture says nothing to a screen reader: the button's name does.
        expect(button.textContent).toBe("");
        expect(button.firstElementChild).toHaveAttribute("aria-hidden", "true");
      }
    }
    // The article is the model's words alone.
    expect(onThePage()[3]).toBe(SAME_DRAWN);
    // Another answer is asked for after them, on its own line, under the last answer.
    const again = screen.getByRole("button", { name: "Try again" });
    expect(thumb(BAD, 1).compareDocumentPosition(again)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(again.parentElement).toBe(log());
  });

  it("the one the conversation's read says is pressed, told apart by its shape", async () => {
    fakeApi().on(CONVERSATION, () => json(200, twoAnswers("good", "bad")));
    open(AT);
    await bothShown();

    expect(said()).toEqual(["good", "bad"]);
    const filled = (button: HTMLElement) =>
      button.firstElementChild?.getAttribute("fill");
    expect([thumb(GOOD, 0), thumb(BAD, 1)].map(filled)).toEqual([
      "currentColor",
      "currentColor",
    ]);
    expect([thumb(BAD, 0), thumb(GOOD, 1)].map(filled)).toEqual([
      "none",
      "none",
    ]);
    // And the thumb that says bad is the one that says good, turned down, pressed or not:
    // which way it points is all that tells the two pictures apart.
    const turned = (button: HTMLElement) =>
      button.firstElementChild?.classList.contains("rotate-180");
    expect([thumb(GOOD, 0), thumb(GOOD, 1)].map(turned)).toEqual([
      false,
      false,
    ]);
    expect([thumb(BAD, 0), thumb(BAD, 1)].map(turned)).toEqual([true, true]);
  });

  it("neither stands under one that has nothing to read, though it has versions", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        saved([
          question("q1", TYRE),
          amongVersions(answer("a2", "\n\n", "q1"), ["a1", "a2"]),
        ]),
      ),
    );
    open(AT);

    // The control: what the page says of such an answer is there.
    expect(await screen.findByText("The model gave no answer.")).toBeVisible();
    expect(
      screen.getByRole("group", { name: "Versions of this answer" }),
    ).toBeVisible();
    expect(thumbs(GOOD)).toEqual([]);
    expect(thumbs(BAD)).toEqual([]);
  });

  it("neither stands while the page last heard of its turn as running, as after a Stop, and both do once the server has said how it ended", async () => {
    const stopped = turn({ status: "stopped", finish_reason: null });
    const ended = later(() =>
      json(
        200,
        saved([
          question(RECORDED.question, "Why is the sky blue?"),
          answer(RECORDED.answer, "Echo: Why", RECORDED.question, stopped),
        ]),
      ),
    );
    const api = fakeApi()
      .on(TURNS, heldAfter("answer.sse", 5))
      .on(CONVERSATION, ended.answer);
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText(/^Echo: Why/);

    await user.click(screen.getByRole("button", { name: "Stop" }));

    // The page no longer reads, and the server is asked how the turn stands.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    expect(screen.getByRole("button", { name: "Send" })).toBeVisible();
    await afterAMoment();
    expect(thumbs(GOOD)).toEqual([]);

    ended.release();

    await waitFor(() => {
      expect(said()).toEqual([null]);
    });
    expect(answers()[0]).toHaveTextContent("Echo: Why");
  });

  it("both come with what it took where it arrived on the page, a frame after its last words, and a press names it by the id its stream said", async () => {
    const writing = sentByHand("answer.sse");
    const api = fakeApi().on(TURNS, writing.answer);
    // What is said of the answer at each draw of the page, each time that is something
    // else: how many of each button there are, and of the list of what it took.
    const saidOfIt: string[] = [];
    const user = open("/", {
      onCommit: () => {
        const now = [
          `[title="${GOOD}"]`,
          `[title="${BAD}"]`,
          '[aria-label="What this answer took"]',
        ]
          .map((each) => document.querySelectorAll(each).length)
          .join();
        if (saidOfIt.at(-1) !== now) {
          saidOfIt.push(now);
        }
      },
    });
    await ask(user, "Why is the sky blue?");

    writing.send(5);
    await screen.findByText(/^Echo: Why/);
    expect(thumbs(GOOD)).toEqual([]);
    // Its `finish` is in, and the stream hasn't ended.
    writing.send(UP_TO_THE_END - 5);
    await screen.findByText(ECHO);
    await afterAMoment();
    expect(thumbs(GOOD)).toEqual([]);
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();
    writing.end();
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    await afterAMoment();
    expect(saidOfIt).toEqual(["0,0,0"]);

    act(() => {
      nextFrame();
    });

    await waitFor(() => {
      expect(said()).toEqual([null]);
    });
    // In one draw, all three.
    expect(saidOfIt).toEqual(["0,0,0", "1,1,1"]);

    await user.click(thumb(GOOD));

    await waitFor(() => {
      expect(said()).toEqual(["good"]);
    });
    expect(asked(api)).toEqual([[RECORDED.answer, "good"]]);
    // By its stream's word: the conversation wasn't read for it.
    expect(api.to(CONVERSATION)).toHaveLength(0);
  });
});

describe("a press", () => {
  it("asks the server to keep it, shows nothing until it has answered, and leaves the keyboard on the button, which takes it back", async () => {
    const keeping = later(asKept);
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(FEEDBACK, keeping.answer, asKept);
    const user = open(AT);
    await bothShown();

    await user.click(thumb(GOOD));

    await waitFor(() => {
      expect(asked(api)).toEqual([["a1", "good"]]);
    });
    expect(api.to(FEEDBACK)[0]?.path).toBe(
      `/api/conversations/${RECORDED.conversation}/messages/a1/feedback`,
    );
    await afterAMoment();
    expect(said()).toEqual([null, null]);
    expect(thumb(GOOD)).toBeEnabled();
    expect(thumb(GOOD)).toHaveFocus();

    keeping.release();

    await waitFor(() => {
      expect(said()).toEqual(["good", null]);
    });
    expect(thumb(GOOD)).toHaveFocus();

    await user.keyboard("{Enter}");

    await waitFor(() => {
      expect(said()).toEqual([null, null]);
    });
    expect(asked(api)).toEqual([
      ["a1", "good"],
      ["a1", null],
    ]);
    expect(thumb(GOOD)).toHaveFocus();
    // What the server answered is all it was asked.
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("on the other button says the other of the answer, in one request, and changes no other answer", async () => {
    const api = fakeApi().on(CONVERSATION, () =>
      json(200, twoAnswers("good", "good")),
    );
    const user = open(AT);
    await bothShown();

    await user.click(thumb(BAD, 1));

    await waitFor(() => {
      expect(said()).toEqual(["good", "bad"]);
    });
    expect(asked(api)).toEqual([["a2", "bad"]]);
    expect(thumb(BAD, 1)).toHaveFocus();
  });

  it("shows what the server says it keeps, and not what was pressed", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(FEEDBACK, () => json(200, { rating: "bad" }));
    const user = open(AT);
    await bothShown();

    await user.click(thumb(GOOD));

    await waitFor(() => {
      expect(said()).toEqual(["bad", null]);
    });
  });

  it("asks nothing more while the one before it under that answer has no answer yet, and another answer's asks by itself", async () => {
    const keeping = later(asKept);
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(FEEDBACK, keeping.answer, asKept);
    const user = open(AT);
    await bothShown();

    await user.click(thumb(GOOD));
    await user.click(thumb(GOOD));
    await user.click(thumb(BAD));
    await afterAMoment();
    expect(asked(api)).toEqual([["a1", "good"]]);

    await user.click(thumb(BAD, 1));
    await waitFor(() => {
      expect(said()).toEqual([null, "bad"]);
    });

    keeping.release();
    await waitFor(() => {
      expect(said()).toEqual(["good", "bad"]);
    });
    await afterAMoment();
    expect(asked(api)).toEqual([
      ["a1", "good"],
      ["a2", "bad"],
    ]);

    // Answered, the next press asks again.
    await user.click(thumb(BAD));
    await waitFor(() => {
      expect(said()).toEqual(["bad", "bad"]);
    });
  });

  it("works no answer's markdown out again, and leaves its article the element it was, with the model's words alone", async () => {
    fakeApi().on(CONVERSATION, () => json(200, twoAnswers()));
    const user = open(AT);
    await bothShown();
    await afterAMoment();
    // The control: it is counted.
    expect(workedOut.times).toBeGreaterThanOrEqual(2);
    const before = {
      times: workedOut.times,
      texts: onThePage(),
      articles: answers(),
      words: screen.getByText("28 inches"),
    };
    expect(before.texts[1]).toContain(INCHES_DRAWN);

    await user.click(thumb(GOOD));
    await waitFor(() => {
      expect(said()).toEqual(["good", null]);
    });
    await afterAMoment();

    expect(workedOut.times).toBe(before.times);
    expect(onThePage()).toEqual(before.texts);
    expect(answers()).toEqual(before.articles);
    expect(screen.getByText("28 inches")).toBe(before.words);
  });

  it("under an earlier answer while the last one is being written shows, and the arriving answer loses nothing", async () => {
    const keeping = later(asKept);
    const writing = sentByHand("answer.sse");
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(TURNS, writing.answer)
      .on(FEEDBACK, keeping.answer);
    const user = open(AT);
    await bothShown();
    await ask(user, "Why is the sky blue?");
    writing.send(5);
    await screen.findByText(/^Echo: Why/);

    await user.click(thumb(GOOD));
    await waitFor(() => {
      expect(asked(api)).toEqual([["a1", "good"]]);
    });
    // More of the answer comes before the server has answered the press, and after it.
    writing.send(1);
    expect(await screen.findByText("Echo: Why is")).toBeVisible();
    keeping.release();
    await waitFor(() => {
      expect(said()).toEqual(["good", null]);
    });
    expect(screen.getByText("Echo: Why is")).toBeVisible();
    writing.send(1);
    expect(await screen.findByText("Echo: Why is the")).toBeVisible();
    expect(said()).toEqual(["good", null]);
    writing.end();

    expect(await screen.findByText(ECHO)).toBeVisible();
    await waitFor(() => {
      expect(said()).toEqual(["good", null, null]);
    });
    expect(onThePage()).toHaveLength(6);
    expect(onThePage().slice(4)).toEqual(["Why is the sky blue?", ECHO]);
    // It holds nothing back, and asks nothing else of the conversation.
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(api.to(TURNS)).toHaveLength(1);
  });

  it("is of the answer it was made under, though another version is shown by the time the server has answered", async () => {
    const keeping = later(asKept);
    const versions = ["a1", "a2"];
    const shown = (id: string, rating: Rating | null = null) =>
      saved([
        question("q1", TYRE),
        saidToBe(
          amongVersions(answer(id, `This is ${id}.`, "q1"), versions),
          rating,
        ),
      ]);
    fakeApi()
      .on(CONVERSATION, () => json(200, shown("a2")))
      .on(FEEDBACK, keeping.answer)
      .on(
        BRANCH,
        () => json(200, shown("a1")),
        () => json(200, shown("a2", "good")),
      );
    const user = open(AT);
    await screen.findByText("This is a2.");

    await user.click(thumb(GOOD));
    await user.click(screen.getByRole("button", { name: "Previous version" }));
    await screen.findByText("This is a1.");
    keeping.release();
    await afterAMoment();
    expect(said()).toEqual([null]);

    await user.click(screen.getByRole("button", { name: "Next version" }));

    await screen.findByText("This is a2.");
    expect(said()).toEqual(["good"]);
  });

  it("is no act that asks the server anew: another version that was asked for before it is shown all the same", async () => {
    const versions = ["a1", "a2"];
    const shown = (id: string) =>
      saved([
        question("q1", TYRE),
        amongVersions(answer(id, `This is ${id}.`, "q1"), versions),
      ]);
    const showing = later(() => json(200, shown("a1")));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, shown("a2")))
      .on(BRANCH, showing.answer);
    const user = open(AT);
    await screen.findByText("This is a2.");
    await user.click(screen.getByRole("button", { name: "Previous version" }));
    await waitFor(() => {
      expect(api.to(BRANCH)).toHaveLength(1);
    });

    await user.click(thumb(GOOD));

    await waitFor(() => {
      expect(said()).toEqual(["good"]);
    });
    showing.release();
    // What the reader did since a version was pressed comes first only where it asks the
    // server anew, as a question does: this doesn't, and the version comes.
    expect(await screen.findByText("This is a1.")).toBeVisible();
    expect(asked(api)).toEqual([["a2", "good"]]);
  });
});

describe("a press the server doesn't keep", () => {
  it.each([
    {
      how: "no answer",
      fails: (): Response => {
        throw new TypeError("fetch failed");
      },
      says: UNREACHABLE,
    },
    {
      how: "a failure of the server's",
      fails: () => problem(503, "This can't be done right now. Try again."),
      says: "This can't be done right now. Try again.",
    },
    {
      how: "the session's end",
      fails: () => problem(401, "This needs a session."),
      says: "Your session has ended.",
    },
  ])(
    "says so, $how, and leaves what was said of the answer as it was, and the keyboard on the button",
    async ({ fails, says }) => {
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, twoAnswers("good")))
        .on(FEEDBACK, fails);
      const user = open(AT);
      await bothShown();
      const before = onThePage();

      await user.click(thumb(BAD));

      expect(await screen.findByText(says)).toBeVisible();
      expect(said()).toEqual(["good", null]);
      expect(onThePage()).toEqual(before);
      expect(thumb(BAD)).toHaveFocus();
      expect(api.to(CONVERSATION)).toHaveLength(1);
      expect(
        screen.queryByRole("button", { name: "Start a new session" }) !== null,
      ).toBe(says === "Your session has ended.");
    },
  );

  it("because the answer is gone reads the conversation again, shows what it is now, and says so, the keyboard on the box where the button went", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, twoAnswers()),
        () =>
          json(
            200,
            saved([
              question("q1", TYRE),
              saidToBe(answer("a4", "Ask a dealer.", "q1"), "bad"),
            ]),
          ),
      )
      .on(FEEDBACK, () => problem(404, NO_SUCH_ANSWER));
    const user = open(AT);
    await bothShown();

    await user.click(thumb(GOOD));

    expect(await screen.findByText(NO_SUCH_ANSWER)).toBeVisible();
    expect(onThePage()).toEqual([TYRE, "Ask a dealer."]);
    expect(said()).toEqual(["bad"]);
    expect(box()).toHaveFocus();
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });

  it("because the conversation is gone says that alone, on an empty page, the keyboard on the box", async () => {
    fakeApi()
      .on(
        CONVERSATION,
        () => json(200, twoAnswers()),
        () => problem(404, "No such conversation."),
      )
      .on(FEEDBACK, () => problem(404, "No such conversation."));
    const user = open(AT);
    await bothShown();

    await user.click(thumb(GOOD));

    expect(await screen.findByText(GONE)).toBeVisible();
    await afterAMoment();
    expect(screen.queryByText("No such conversation.")).toBeNull();
    expect(onThePage()).toEqual([]);
    expect(box()).toHaveFocus();
  });

  // The read that follows a 404 otherwise would show the conversation as the server has
  // it, without the answer that is still arriving, and have the page read along with that
  // one a second time.
  it("because the answer is gone, while another is being written, is said and nothing is read, so that the arriving answer loses nothing", async () => {
    const writing = sentByHand("answer.sse");
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(TURNS, writing.answer)
      .on(FEEDBACK, () => problem(404, NO_SUCH_ANSWER));
    const user = open(AT);
    await bothShown();
    await ask(user, "Why is the sky blue?");
    writing.send(5);
    await screen.findByText(/^Echo: Why/);

    await user.click(thumb(GOOD));

    expect(await screen.findByText(NO_SUCH_ANSWER)).toBeVisible();
    await afterAMoment();
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(said()).toEqual([null, null]);
    expect(thumb(GOOD)).toHaveFocus();
    expect(screen.getByText(/^Echo: Why/)).toBeVisible();

    writing.end();

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(onThePage()).toHaveLength(6);
  });

  it("says nothing once the reader has sent a question meanwhile, and one the server does keep shows all the same", async () => {
    const [refusing, keeping] = [
      later(() => problem(404, NO_SUCH_ANSWER)),
      later(asKept),
    ];
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(TURNS, () => streamed("answer.sse"))
      .on(FEEDBACK, refusing.answer, keeping.answer);
    const user = open(AT);
    await bothShown();
    await user.click(thumb(GOOD));
    await user.click(thumb(BAD, 1));

    await ask(user, "Why is the sky blue?");
    await screen.findByText(ECHO);
    refusing.release();
    await afterAMoment();

    expect(screen.queryByText(NO_SUCH_ANSWER)).toBeNull();
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(said()).toEqual([null, null, null]);

    keeping.release();

    await waitFor(() => {
      expect(said()).toEqual([null, "bad", null]);
    });
  });

  it("says nothing, and asks nothing, once its conversation has left the page", async () => {
    const refusing = later(() => problem(404, NO_SUCH_ANSWER));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(FEEDBACK, refusing.answer);
    const user = open(AT);
    await bothShown();
    await user.click(thumb(GOOD));
    await waitFor(() => {
      expect(asked(api)).toHaveLength(1);
    });

    await user.click(screen.getByRole("button", { name: "New chat" }));
    expect(
      await screen.findByText("What would you like to know?"),
    ).toBeVisible();
    const listRead = api.to(LIST).length;
    const keyboardWasOn = document.activeElement;
    refusing.release();
    await afterAMoment();

    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(api.to(LIST)).toHaveLength(listRead);
    expect(within(document.body).queryByText(NO_SUCH_ANSWER)).toBeNull();
    expect(document.activeElement).toBe(keyboardWasOn);
  });

  it("because no server is there, while the page owes a read and keeps trying, leaves that notice as it is, which goes once a try is heard", async () => {
    timersByHand();
    const api = fakeApi()
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(
        CONVERSATION,
        () =>
          json(200, saved([question("q1", TYRE), answer("a1", INCHES, "q1")])),
        lost,
        () => json(200, twoAnswers()),
      )
      .on(FEEDBACK, lost);
    const user = open(AT);
    expect(await screen.findByText("28 inches")).toBeVisible();
    // The answer to this breaks off, and the read that asks how it stands finds no server.
    await ask(user, TUBE);
    expect(await screen.findByText(TRYING)).toBeVisible();

    await user.click(thumb(GOOD));
    await waitFor(() => {
      expect(asked(api)).toHaveLength(1);
    });
    await afterAMoment();

    // Not the words of a request of the reader's own, which would have them do what the
    // page does, and which no try that is heard would take away.
    expect(screen.getByText(TRYING)).toBeVisible();
    expect(screen.queryByText(UNREACHABLE)).toBeNull();
    expect(said()).toEqual([null]);
    expect(thumb(GOOD)).toHaveFocus();

    // The page tries still, a second after the read that failed, and is heard.
    await timersPass(SECOND);

    expect(await screen.findByText("same")).toBeVisible();
    expect(api.to(CONVERSATION)).toHaveLength(3);
    expect(screen.queryByText(/can't be reached/)).toBeNull();
    expect(said()).toEqual([null, null]);
  });

  it("because the session has ended, while the page owes a read and keeps trying, is said as that, and not as the page's trying", async () => {
    timersByHand();
    fakeApi()
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(
        CONVERSATION,
        () =>
          json(200, saved([question("q1", TYRE), answer("a1", INCHES, "q1")])),
        lost,
      )
      .on(FEEDBACK, () => problem(401, "This needs a session."));
    const user = open(AT);
    expect(await screen.findByText("28 inches")).toBeVisible();
    await ask(user, TUBE);
    expect(await screen.findByText(TRYING)).toBeVisible();

    await user.click(thumb(GOOD));

    expect(await screen.findByText("Your session has ended.")).toBeVisible();
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(said()).toEqual([null]);
  });

  it("is said no longer once a press there is one that the server keeps", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, twoAnswers()))
      .on(FEEDBACK, () => problem(503, NOT_NOW), asKept);
    const user = open(AT);
    await bothShown();
    await user.click(thumb(GOOD));
    expect(await screen.findByText(NOT_NOW)).toBeVisible();
    expect(said()).toEqual([null, null]);

    await user.click(thumb(GOOD));

    await waitFor(() => {
      expect(said()).toEqual(["good", null]);
    });
    expect(screen.queryByText(NOT_NOW)).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(thumb(GOOD)).toHaveFocus();
    expect(asked(api)).toEqual([
      ["a1", "good"],
      ["a1", "good"],
    ]);
  });

  it("leaves what is said above the box of anything else that failed, though the server keeps it", async () => {
    const versions = ["a1", "a2"];
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          saved([
            question("q1", TYRE),
            amongVersions(answer("a2", "This is a2.", "q1"), versions),
          ]),
        ),
      )
      .on(BRANCH, () => problem(503, NOT_NOW));
    const user = open(AT);
    await screen.findByText("This is a2.");
    await user.click(screen.getByRole("button", { name: "Previous version" }));
    expect(await screen.findByText(NOT_NOW)).toBeVisible();

    await user.click(thumb(GOOD));

    await waitFor(() => {
      expect(said()).toEqual(["good"]);
    });
    expect(screen.getByText(NOT_NOW)).toBeVisible();
    expect(asked(api)).toEqual([["a2", "good"]]);
  });
});
