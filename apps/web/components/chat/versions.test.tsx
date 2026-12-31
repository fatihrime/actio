// The versions of a message, the messages that follow the same one, and the way between
// them (ADR 0091): which one is shown, "2 of 3", under a question or an answer that has
// more than one, also where the answer has nothing to read and nothing else of it is drawn,
// and what a press on the button before or after it does, driven as a person would, against
// the fake API (tests/fake-api.ts). What a question sent after such an answer follows is
// components/chat/edit.test.tsx's.
//
// The simulated page lays nothing out: that what was pressed stays where it was in the
// window is components/chat/follow.test.tsx's, with sizes made up, and
// e2e/versions.spec.ts's, in a real browser. That an answer just written says its own
// versions, by its stream's word, is components/chat/try-again.test.tsx's, with the
// recorded stream of a second answer. That a press draws no other message again is
// components/chat/newest-first.test.tsx's, which knows what was drawn.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Conversation, StoredMessage, Turn } from "@/lib/api/client";
import { KEEPS_TRYING } from "@/lib/chat/outcomes";
import { timersByHand } from "@/tests/clock";
import {
  amongVersions,
  answer,
  brokenAfter,
  conversation,
  fakeApi,
  heldAfter,
  json,
  later,
  listed,
  problem,
  question,
  sentByHand,
  streamed,
  summary,
  turn,
  uploaded,
} from "@/tests/fake-api";
import type { Call, FakeApi } from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const CONVERSATION = "GET /api/conversations/*";
const LIST = "GET /api/conversations";
const BRANCH = "PUT /api/conversations/*/branch";
const TURNS = "POST /api/conversations/*/turns";
const CANCEL = "POST /api/conversations/*/turns/*/cancel";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const USAGE = "GET /api/usage";

const AT = `/c/${RECORDED.conversation}`;

const OF_A_QUESTION = "Versions of this question";
const OF_AN_ANSWER = "Versions of this answer";
const PREVIOUS = "Previous version";
const NEXT = "Next version";

/** What the page says when a request found no server. */
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";
const STOPPED = "This answer was stopped before it was finished.";

/** The recorded answer's words, whatever was asked. */
const ECHO = "Echo: Why is the sky blue?";

const stopped = () => turn({ status: "stopped", finish_reason: null });
const running = (changes: Partial<Turn> = {}) =>
  turn({ status: "running", finish_reason: null, credits: null, ...changes });

function saved(messages: StoredMessage[], unanswered: Turn | null = null) {
  return conversation(RECORDED.conversation, messages, unanswered);
}

/** The group under a message that has versions, by its name. */
function group(name: string): HTMLElement {
  return screen.getByRole("group", { name });
}

/** Every group of versions on the page. */
function groups(): HTMLElement[] {
  return screen.queryAllByRole("group", { name: /^Versions of this/ });
}

function button(of: HTMLElement, name: string): HTMLElement {
  return within(of).getByRole("button", { name });
}

/** Whether each of a group's two buttons can be pressed, the way back first. */
function usable(of: HTMLElement): boolean[] {
  return [PREVIOUS, NEXT].map(
    (name) => !(button(of, name) as HTMLButtonElement).disabled,
  );
}

/** What a group says, its two buttons' marks left out. */
function said(of: HTMLElement): string {
  return of.textContent.replace(/[‹›]/g, "");
}

/** What each message on the page says, from the top. */
function onThePage(): string[] {
  return screen.queryAllByRole("article").map((message) => message.textContent);
}

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

/** The versions the page asked to be shown, by their ids. */
function asked(api: FakeApi): unknown[] {
  return api.to(BRANCH).map((call) => call.body);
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

const ANSWERS = ["a1", "a2", "a3"];

/** A question answered three times, the branch of its answer `shown` shown. */
function answeredThrice(shown: string): Conversation {
  return saved([
    question("q1", "How often do I oil the chain?"),
    amongVersions(answer(shown, `This is ${shown}.`, "q1"), ANSWERS),
  ]);
}

/** Answers a press with the branch of the answer it names. */
function asPressed(call: Call): Response {
  return json(
    200,
    answeredThrice((call.body as { message_id: string }).message_id),
  );
}

const OILED_WORDS = "How often do I oil the chain?";
const OILED = question("q1", OILED_WORDS);
/** What the page says of a turn that completed and left nothing to read. */
const NO_ANSWER = "The model gave no answer.";

/** The answers that have nothing to read, by what they hold. */
const NOTHING_TO_READ: { of: string; parts: StoredMessage["parts"] }[] = [
  { of: "blank space alone", parts: [{ type: "text", text: "\n\n" }] },
  {
    of: "a tool's call alone",
    parts: [
      {
        type: "dynamic-tool",
        toolCallId: "call-0",
        toolName: "current_time",
        state: "output-available",
        input: { timezone: "Asia/Tokyo" },
        output: { time: "2026-11-10T21:00:00+09:00", timezone: "Asia/Tokyo" },
      },
    ],
  },
];

/** The answer `id` to `OILED`, of these parts, one of `versions`. */
function nothingIn(
  id: string,
  parts: StoredMessage["parts"],
  versions: string[],
): StoredMessage {
  return amongVersions({ ...answer(id, "", "q1"), parts }, versions);
}

describe("a message that has versions", () => {
  it("says under an answer which one is shown, first in the last line under it, with a button to the one before and to the one after", async () => {
    fakeApi().on(CONVERSATION, () => json(200, answeredThrice("a2")));
    open(AT);

    const answered = await screen.findByRole("article", { name: "Actio" });
    const its = group(OF_AN_ANSWER);
    expect(within(its).getByText("2 of 3")).toBeVisible();
    expect(usable(its)).toEqual([true, true]);
    expect(
      [...its.children].map((part) => part.getAttribute("title") ?? said(its)),
    ).toEqual([PREVIOUS, "2 of 3", NEXT]);
    // Its marks say nothing to a screen reader: the buttons' names do.
    for (const mark of ["‹", "›"]) {
      expect(within(its).getByText(mark)).toHaveAttribute(
        "aria-hidden",
        "true",
      );
    }
    // The log says what is added to it, and this is no news.
    expect(its).toHaveAttribute("aria-live", "off");
    // After the answer's words and what it took, and no part of them: in one line with the
    // buttons that say the answer was good or bad, and before them (ADR 0100).
    expect(answered.textContent).toBe("This is a2.");
    const took = screen.getByRole("list", { name: "What this answer took" });
    expect(answered.nextElementSibling).toBe(took);
    expect([...(took.nextElementSibling?.children ?? [])]).toEqual([
      its,
      screen.getByRole("button", { name: "Good answer" }),
      screen.getByRole("button", { name: "Bad answer" }),
    ]);
    // The question has one version, and says nothing of it.
    expect(groups()).toEqual([its]);
  });

  it("says it under a question after the files it brought, last in one line with the button that edits it", async () => {
    const asked = amongVersions(
      question("q2", "How often do I oil the chain?"),
      ["q1", "q2"],
    );
    asked.metadata.documents = [
      uploaded("d1", "Tern 3 manual.pdf", { state: "ready" }),
    ];
    fakeApi().on(CONVERSATION, () =>
      json(200, saved([asked, answer("a2", "Every month.", "q2")])),
    );
    open(AT);

    await screen.findByText("Every month.");
    const its = group(OF_A_QUESTION);
    expect(said(its)).toBe("2 of 2");
    // The last version: nothing after it.
    expect(usable(its)).toEqual([true, false]);
    const files = screen.getByRole("list", {
      name: "Files with this question",
    });
    const article = screen.getByRole("article", { name: "You" });
    expect(article.nextElementSibling).toBe(files);
    expect([...(files.nextElementSibling?.children ?? [])]).toEqual([
      screen.getByRole("button", { name: "Edit this question" }),
      its,
    ]);
    expect(article.textContent).toBe("How often do I oil the chain?");
    expect(groups()).toEqual([its]);
  });
});

// An answer of blank space alone, or of a tool's call and no word after it, is stored as any
// other, and the page draws nothing of it. It is among its question's answers all the same:
// the control of its versions, alone, is the way to the others.
describe("an answer that is over and has nothing to read", () => {
  it.each(NOTHING_TO_READ)(
    "of $of is no article, and says which of its versions it is alone, where it would stand, from its first draw, the notice of how its turn ended under it",
    async ({ parts }) => {
      // No frame comes in this test: nothing here arrived on this page.
      holdFrames();
      fakeApi().on(CONVERSATION, () =>
        json(200, saved([OILED, nothingIn("a2", parts, ["a1", "a2"])])),
      );
      open(AT);

      const notice = (await screen.findByText(NO_ANSWER)).closest(
        '[role="status"]',
      );
      const its = group(OF_AN_ANSWER);
      expect(said(its)).toBe("2 of 2");
      expect(usable(its)).toEqual([true, false]);
      expect(groups()).toEqual([its]);
      expect(onThePage()).toEqual([OILED_WORDS]);
      // Right after the question's own line, and before the notice.
      const edit = screen.getByRole("button", { name: "Edit this question" });
      expect(edit.parentElement?.nextElementSibling).toBe(its);
      expect(its.compareDocumentPosition(notice ?? its)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING,
      );
      // Nothing else is said of it: not what its tools did, nor what it took.
      expect(screen.queryByText("1 look at the time")).toBeNull();
      expect(
        screen.queryByRole("list", { name: "What this answer took" }),
      ).toBeNull();
      expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
      expect(
        screen.queryByRole("button", { name: /^Earlier answer/ }),
      ).toBeNull();
    },
  );

  it.each(NOTHING_TO_READ)(
    "of $of, the question's one answer, says nothing of versions, and draws nothing",
    async ({ parts }) => {
      fakeApi().on(CONVERSATION, () =>
        json(200, saved([OILED, nothingIn("a2", parts, ["a2"])])),
      );
      open(AT);

      expect(await screen.findByText(NO_ANSWER)).toBeVisible();
      expect(groups()).toEqual([]);
      expect(onThePage()).toEqual([OILED_WORDS]);
    },
  );

  it.each(NOTHING_TO_READ)(
    "of $of leads to the one before it, which the server is asked for, and that one back to it",
    async ({ parts }) => {
      const both = ["a1", "a2"];
      const empty = saved([OILED, nothingIn("a2", parts, both)]);
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, empty))
        .on(
          BRANCH,
          () =>
            json(
              200,
              saved([
                OILED,
                amongVersions(answer("a1", "This is a1.", "q1"), both),
              ]),
            ),
          () => json(200, empty),
        );
      const user = open(AT);
      await screen.findByText(NO_ANSWER);

      await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

      expect(await screen.findByText("This is a1.")).toBeVisible();
      expect(asked(api)).toEqual([{ message_id: "a1" }]);
      expect(said(group(OF_AN_ANSWER))).toBe("1 of 2");
      expect(screen.queryByText(NO_ANSWER)).toBeNull();
      expect(button(group(OF_AN_ANSWER), NEXT)).toHaveFocus();

      await user.keyboard("{Enter}");

      expect(await screen.findByText(NO_ANSWER)).toBeVisible();
      expect(asked(api)).toEqual([{ message_id: "a1" }, { message_id: "a2" }]);
      expect(onThePage()).toEqual([OILED_WORDS]);
      expect(said(group(OF_AN_ANSWER))).toBe("2 of 2");
      // It is the last: the keyboard is on the way that is left, though there is no
      // article above it.
      expect(button(group(OF_AN_ANSWER), PREVIOUS)).toHaveFocus();
      expect(api.to(CONVERSATION)).toHaveLength(1);
    },
  );

  it.each(NOTHING_TO_READ)(
    "of $of is gone through between two others, the keyboard on the button of the same name under it",
    async ({ parts }) => {
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, answeredThrice("a3")))
        .on(
          BRANCH,
          () => json(200, saved([OILED, nothingIn("a2", parts, ANSWERS)])),
          asPressed,
        );
      const user = open(AT);
      await screen.findByText("This is a3.");
      expect(said(group(OF_AN_ANSWER))).toBe("3 of 3");

      await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

      expect(await screen.findByText(NO_ANSWER)).toBeVisible();
      expect(onThePage()).toEqual([OILED_WORDS]);
      expect(said(group(OF_AN_ANSWER))).toBe("2 of 3");
      expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
      expect(button(group(OF_AN_ANSWER), PREVIOUS)).toHaveFocus();

      await user.keyboard("{Enter}");

      expect(await screen.findByText("This is a1.")).toBeVisible();
      expect(said(group(OF_AN_ANSWER))).toBe("1 of 3");
      expect(screen.queryByText(NO_ANSWER)).toBeNull();
      expect(asked(api)).toEqual([{ message_id: "a2" }, { message_id: "a1" }]);
    },
  );

  it("says it too where the conversation went on after it, with no notice there", async () => {
    const [first] = NOTHING_TO_READ;
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        saved([
          OILED,
          nothingIn("a2", first?.parts ?? [], ["a1", "a2"]),
          question("q2", "And the saddle?", "a2"),
          answer("a3", "Five newton metres.", "q2"),
        ]),
      ),
    );
    open(AT);

    await screen.findByText("Five newton metres.");
    const its = group(OF_AN_ANSWER);
    expect(said(its)).toBe("2 of 2");
    expect(its.nextElementSibling).toBe(
      screen.getAllByRole("article", { name: "You" })[1],
    );
    expect(screen.queryByText(NO_ANSWER)).toBeNull();
  });

  it("that arrives says it a frame after its end, with the notice, and nothing of it before", async () => {
    // The recorded second answer, of a model that wrote line breaks alone.
    const writing = sentByHand(
      "again.sse",
      ["Echo: ", "\n"],
      ["Why ", "\n"],
      ["is ", "\n"],
      ["the ", "\n"],
      ["sky ", "\n"],
      ["blue?", "\n"],
    );
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          saved([
            question(RECORDED.question, "Why is the sky blue?"),
            answer(RECORDED.answer, "Air scatters blue.", RECORDED.question),
          ]),
        ),
      )
      .on(TURNS, writing.answer);
    const user = open(AT);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    // Its `finish` is in, all but the `[DONE]` after it, and the stream hasn't ended.
    writing.send(12);
    expect(
      await screen.findByRole("article", { name: "Actio" }),
    ).toHaveTextContent("Waiting for the model…");
    await afterAMoment();
    expect(groups()).toEqual([]);
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();

    writing.end();

    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    await afterAMoment();
    expect(onThePage()).toEqual(["Why is the sky blue?"]);
    expect(groups()).toEqual([]);
    expect(screen.queryByText(NO_ANSWER)).toBeNull();

    act(() => {
      nextFrame();
    });

    expect(await screen.findByText(NO_ANSWER)).toBeVisible();
    expect(said(group(OF_AN_ANSWER))).toBe("2 of 2");
    expect(usable(group(OF_AN_ANSWER))).toEqual([true, false]);
    // By its own stream's word: the conversation wasn't read for it.
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });
});

describe("a press on the way to another version", () => {
  it("asks the server for that version, and shows what it answers, nothing before that, the keyboard on the way that is left", async () => {
    const showing = later(asPressed);
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredThrice("a2")))
      .on(BRANCH, showing.answer, asPressed);
    const user = open(AT);
    await screen.findByText("This is a2.");

    await user.click(button(group(OF_AN_ANSWER), NEXT));

    await waitFor(() => {
      expect(asked(api)).toEqual([{ message_id: "a3" }]);
    });
    expect(api.to(BRANCH)[0]?.path).toBe(
      `/api/conversations/${RECORDED.conversation}/branch`,
    );
    await afterAMoment();
    expect(onThePage().at(-1)).toBe("This is a2.");
    expect(said(group(OF_AN_ANSWER))).toBe("2 of 3");

    showing.release();

    expect(await screen.findByText("This is a3.")).toBeVisible();
    expect(onThePage()).toEqual([
      "How often do I oil the chain?",
      "This is a3.",
    ]);
    expect(said(group(OF_AN_ANSWER))).toBe("3 of 3");
    expect(usable(group(OF_AN_ANSWER))).toEqual([true, false]);
    // There is no version after the last: the keyboard is on the other button.
    expect(button(group(OF_AN_ANSWER), PREVIOUS)).toHaveFocus();

    await user.keyboard("{Enter}");

    // One before it there is: the keyboard is on the button of the same name.
    expect(await screen.findByText("This is a2.")).toBeVisible();
    expect(said(group(OF_AN_ANSWER))).toBe("2 of 3");
    expect(button(group(OF_AN_ANSWER), PREVIOUS)).toHaveFocus();
    expect(asked(api)).toEqual([{ message_id: "a3" }, { message_id: "a2" }]);
    // What the server answered is all it was asked.
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("keeps the keyboard on the way to the one after where there is one after that too, though the way back comes first", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, answeredThrice("a1")))
      .on(BRANCH, asPressed);
    const user = open(AT);
    await screen.findByText("This is a1.");
    expect(usable(group(OF_AN_ANSWER))).toEqual([false, true]);

    await user.click(button(group(OF_AN_ANSWER), NEXT));

    expect(await screen.findByText("This is a2.")).toBeVisible();
    expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
    expect(button(group(OF_AN_ANSWER), NEXT)).toHaveFocus();
  });

  it("shows a branch with more messages after the question, and one with fewer, as the server says them", async () => {
    const short = saved([
      amongVersions(question("q1", "Which tyre?"), ["q1", "q2"]),
      answer("a1", "The Tern takes 28 inches.", "q1"),
    ]);
    const long = saved([
      amongVersions(question("q2", "Which tyre fits the Tern 3?"), [
        "q1",
        "q2",
      ]),
      answer("a2", "One of 28 inches.", "q2"),
      question("q3", "And which tube?", "a2"),
      answer("a3", "The tube of the same size.", "q3"),
    ]);
    fakeApi()
      .on(CONVERSATION, () => json(200, short))
      .on(
        BRANCH,
        () => json(200, long),
        () => json(200, short),
      );
    const user = open(AT);
    await screen.findByText("The Tern takes 28 inches.");
    expect(said(group(OF_A_QUESTION))).toBe("1 of 2");

    await user.click(button(group(OF_A_QUESTION), NEXT));

    await screen.findByText("The tube of the same size.");
    expect(onThePage()).toEqual([
      "Which tyre fits the Tern 3?",
      "One of 28 inches.",
      "And which tube?",
      "The tube of the same size.",
    ]);
    expect(said(group(OF_A_QUESTION))).toBe("2 of 2");

    await user.click(button(group(OF_A_QUESTION), PREVIOUS));

    await screen.findByText("The Tern takes 28 inches.");
    expect(onThePage()).toEqual(["Which tyre?", "The Tern takes 28 inches."]);
    expect(said(group(OF_A_QUESTION))).toBe("1 of 2");
  });

  it("reads along with an answer that is being written on the branch it shows, the keyboard on the box, and no version to go to until it has ended", async () => {
    const writing = sentByHand("answer.sse");
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          saved([
            amongVersions(question("q1", "Which tyre?"), ["q1", "q2"]),
            answer("a1", "The Tern takes 28 inches.", "q1"),
          ]),
        ),
      )
      .on(BRANCH, () =>
        json(
          200,
          saved(
            [
              amongVersions(question("q2", "Why is the sky blue?"), [
                "q1",
                "q2",
              ]),
            ],
            running(),
          ),
        ),
      )
      .on(STREAM, writing.answer);
    const user = open(AT);
    await screen.findByText("The Tern takes 28 inches.");

    await user.click(button(group(OF_A_QUESTION), NEXT));

    await screen.findByText("Why is the sky blue?");
    expect(said(group(OF_A_QUESTION))).toBe("2 of 2");
    expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);
    expect(box()).toHaveFocus();
    writing.send(5);
    expect(await screen.findByText(/^Echo: Why/)).toBeVisible();
    expect(api.to(STREAM).map((call) => call.path)).toEqual([
      `/api/conversations/${RECORDED.conversation}/turns/${RECORDED.turn}/stream`,
    ]);
    expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);

    writing.end();

    await waitFor(() => {
      expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);
    });
    expect(screen.getByText(ECHO)).toBeVisible();
  });

  it("asks nothing more while the one before it has no answer yet", async () => {
    const showing = later(asPressed);
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredThrice("a2")))
      .on(BRANCH, showing.answer);
    const user = open(AT);
    await screen.findByText("This is a2.");

    await user.click(button(group(OF_AN_ANSWER), NEXT));
    await user.click(button(group(OF_AN_ANSWER), NEXT));
    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));
    await afterAMoment();

    expect(asked(api)).toEqual([{ message_id: "a3" }]);
    showing.release();
    expect(await screen.findByText("This is a3.")).toBeVisible();
    await afterAMoment();
    expect(asked(api)).toEqual([{ message_id: "a3" }]);
  });

  it("leaves what is written in the box, a notice, and the keyboard, where the reader took it meanwhile", async () => {
    const showing = later(asPressed);
    fakeApi()
      .on(CONVERSATION, () => json(200, answeredThrice("a2")))
      .on(
        BRANCH,
        () => {
          throw new TypeError("fetch failed");
        },
        showing.answer,
      );
    const user = open(AT);
    await screen.findByText("This is a2.");
    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));
    await screen.findByText(UNREACHABLE);

    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));
    await user.type(box(), "And how tight");
    showing.release();

    expect(await screen.findByText("This is a1.")).toBeVisible();
    expect(box()).toHaveFocus();
    await user.keyboard(" is the clamp?");
    expect(box()).toHaveValue("And how tight is the clamp?");
    expect(screen.getByText(UNREACHABLE)).toBeVisible();
  });

  it("puts the keyboard on the way that is left where the press left it on nothing, as Safari's does", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, answeredThrice("a2")))
      .on(BRANCH, asPressed);
    open(AT);
    await screen.findByText("This is a2.");

    fireEvent.click(button(group(OF_AN_ANSWER), PREVIOUS));

    expect(await screen.findByText("This is a1.")).toBeVisible();
    expect(button(group(OF_AN_ANSWER), NEXT)).toHaveFocus();
  });

  it.each([
    {
      did: "answered after the reader sent a question",
      answers: asPressed,
      acts: async (user: ReturnType<typeof open>) => {
        await ask(user, "Why is the sky blue?");
      },
      left: [
        "How often do I oil the chain?",
        "This is a2.",
        "Why is the sky blue?",
        ECHO,
      ],
    },
    {
      did: "answered after the reader asked again",
      answers: asPressed,
      acts: async (user: ReturnType<typeof open>) => {
        await user.click(screen.getByRole("button", { name: "Try again" }));
      },
      left: ["How often do I oil the chain?", ECHO],
    },
    {
      did: "refused after the reader asked again",
      answers: () => problem(404, "This conversation has no such message."),
      acts: async (user: ReturnType<typeof open>) => {
        await user.click(screen.getByRole("button", { name: "Try again" }));
      },
      left: ["How often do I oil the chain?", ECHO],
    },
  ])("changes nothing when it is $did", async ({ answers, acts, left }) => {
    const showing = later(answers);
    const second = amongVersions(
      answer("a2", "This is a2.", "q1", stopped()),
      ANSWERS,
    );
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          saved([question("q1", "How often do I oil the chain?"), second]),
        ),
      )
      .on(BRANCH, showing.answer)
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText("This is a2.");
    await user.click(button(group(OF_AN_ANSWER), NEXT));

    await acts(user);
    await screen.findByText(ECHO);
    showing.release();
    await afterAMoment();

    expect(onThePage()).toEqual(left);
    expect(screen.queryByText(/no such message/)).not.toBeInTheDocument();
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });
});

describe("a press the server doesn't answer with the version", () => {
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
    "says so, $how, and leaves the messages as they were and the keyboard on the button",
    async ({ fails, says }) => {
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, answeredThrice("a2")))
        .on(BRANCH, fails);
      const user = open(AT);
      await screen.findByText("This is a2.");

      await user.click(button(group(OF_AN_ANSWER), NEXT));

      expect(await screen.findByText(says)).toBeVisible();
      expect(onThePage()).toEqual([
        "How often do I oil the chain?",
        "This is a2.",
      ]);
      expect(said(group(OF_AN_ANSWER))).toBe("2 of 3");
      expect(button(group(OF_AN_ANSWER), NEXT)).toHaveFocus();
      expect(api.to(CONVERSATION)).toHaveLength(1);
      expect(
        screen.queryByRole("button", { name: "Start a new session" }) !== null,
      ).toBe(says === "Your session has ended.");
    },
  );

  it("because the message is gone reads the conversation again, shows what it is now, and says so, the keyboard on the box where the button went", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        () =>
          json(
            200,
            saved([
              question("q1", "How often do I oil the chain?"),
              answer("a4", "Every month.", "q1"),
            ]),
          ),
      )
      .on(BRANCH, () => problem(404, "This conversation has no such message."));
    const user = open(AT);
    await screen.findByText("This is a2.");

    await user.click(button(group(OF_AN_ANSWER), NEXT));

    expect(
      await screen.findByText("This conversation has no such message."),
    ).toBeVisible();
    expect(onThePage()).toEqual([
      "How often do I oil the chain?",
      "Every month.",
    ]);
    expect(groups()).toEqual([]);
    expect(box()).toHaveFocus();
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });

  it("because the message is gone leaves the keyboard on the button that is still there, under a message that lost a version", async () => {
    const without = saved([
      question("q1", "How often do I oil the chain?"),
      amongVersions(answer("a2", "This is a2.", "q1"), ["a1", "a2"]),
    ]);
    fakeApi()
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        () => json(200, without),
      )
      .on(BRANCH, () => problem(404, "This conversation has no such message."));
    const user = open(AT);
    await screen.findByText("This is a2.");

    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

    await screen.findByText("This conversation has no such message.");
    expect(said(group(OF_AN_ANSWER))).toBe("2 of 2");
    expect(button(group(OF_AN_ANSWER), PREVIOUS)).toHaveFocus();
  });

  it("because the conversation is gone says so, on an empty page, the keyboard on the box and nothing written in it, and has the list read again, which has it no longer", async () => {
    const api = fakeApi();
    api
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        () => problem(404, "No such conversation."),
      )
      .on(BRANCH, () => problem(404, "No such conversation."))
      // The list as the server has it: without the conversation once it is deleted, which
      // the press is the first to find out.
      .on(LIST, () =>
        json(
          200,
          listed(
            api.to(BRANCH).length === 0
              ? [summary(RECORDED.conversation, "Chain oil")]
              : [],
          ),
        ),
      );
    const user = open(AT);
    await screen.findByText("This is a2.");
    const list = screen.getByRole("navigation", { name: "Conversations" });
    await within(list).findByRole("link", { name: "Chain oil" });
    const readBefore = api.to(LIST).length;

    await user.click(button(group(OF_AN_ANSWER), NEXT));

    // In the page's words, and not in the API's for the press: one notice.
    expect(
      await screen.findByText(
        "This conversation was deleted. A question asked here starts a new one.",
      ),
    ).toBeVisible();
    await afterAMoment();
    expect(screen.queryByText("No such conversation.")).toBeNull();
    expect(screen.getByText("What would you like to know?")).toBeVisible();
    expect(onThePage()).toEqual([]);
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue("");
    // Its row doesn't stand beside a page that says that it was deleted: the list is read
    // again, once, since nothing else reads it here.
    await waitFor(() => {
      expect(
        within(list).queryByRole("link", { name: "Chain oil" }),
      ).toBeNull();
    });
    expect(api.to(LIST)).toHaveLength(readBefore + 1);
  });

  it("because the message is gone says why the conversation couldn't be read again, which the page keeps trying: until then no version can be gone to, and the keyboard is on the box", async () => {
    timersByHand();
    fakeApi()
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        () => {
          throw new TypeError("fetch failed");
        },
      )
      .on(BRANCH, () => problem(404, "This conversation has no such message."));
    const user = open(AT);
    await screen.findByText("This is a2.");

    await user.click(button(group(OF_AN_ANSWER), NEXT));

    expect(await screen.findByText(KEEPS_TRYING)).toBeVisible();
    await afterAMoment();
    expect(screen.getByText(KEEPS_TRYING)).toBeVisible();
    expect(screen.getByText("This is a2.")).toBeVisible();
    expect(usable(group(OF_AN_ANSWER))).toEqual([false, false]);
    expect(box()).toHaveFocus();
  });
});

// The server takes the request while an answer is being written, and shows that answer's
// branch again once it is stored: the page would change under its reader twice.
describe("while an answer is being written", () => {
  /** A question reworded, with its answer. */
  const reworded = [
    amongVersions(question("q2", "Which tyre?"), ["q1", "q2"]),
    answer("a2", "One of 28 inches.", "q2"),
  ];

  it("that the page reads, no version can be gone to, and again once it has ended", async () => {
    const writing = sentByHand("answer.sse");
    fakeApi()
      .on(CONVERSATION, () => json(200, saved(reworded)))
      .on(TURNS, writing.answer);
    const user = open(AT);
    await screen.findByText("One of 28 inches.");
    expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);

    await ask(user, "Why is the sky blue?");

    expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);
    writing.send(5);
    await screen.findByText(/^Echo: Why/);
    expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);
    // It still says which one is shown.
    expect(said(group(OF_A_QUESTION))).toBe("2 of 2");

    writing.end();

    await waitFor(() => {
      expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);
    });
  });

  it("that the page only knows of from the server, no version can be gone to, and again once it is done", async () => {
    const asked = question("q3", "And which tube?", "a2");
    fakeApi()
      .on(
        CONVERSATION,
        () => json(200, saved([...reworded, asked], running())),
        // Its stream was lost: the page looks until it is done.
        () => json(200, saved([...reworded, asked], running())),
        () =>
          json(
            200,
            saved([...reworded, asked, answer("a3", "The same size.", "q3")]),
          ),
      )
      .on(STREAM, () => streamed("lost.sse"));
    open(AT);

    await screen.findByText(/An answer to this is still being written/);
    expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);

    await screen.findByText("The same size.", {}, { timeout: 4000 });
    expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);
  });

  it("no version can be gone to after a Stop either, until the server has said how the answer ended", async () => {
    const asked = question("q3", "Why is the sky blue?", "a2");
    const ended = later(() =>
      json(
        200,
        saved([
          ...reworded,
          asked,
          answer(RECORDED.answer, "Echo: Why", "q3", stopped()),
        ]),
      ),
    );
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, saved(reworded)),
        () => json(200, saved([...reworded, asked], running())),
        ended.answer,
      )
      .on(TURNS, heldAfter("answer.sse", 5))
      .on(CANCEL, () => json(200, stopped()))
      .on(BRANCH, () =>
        json(
          200,
          saved(
            [amongVersions(question("q1", "Which tire?"), ["q1", "q2"])],
            stopped(),
          ),
        ),
      );
    const user = open(AT);
    await screen.findByText("One of 28 inches.");
    await ask(user, "Why is the sky blue?");
    await screen.findByText(/^Echo: Why/);

    await user.click(screen.getByRole("button", { name: "Stop" }));

    // The page no longer reads, and the server is asked how the turn stands.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(3);
    });
    expect(screen.getByRole("button", { name: "Send" })).toBeVisible();
    expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);

    ended.release();

    expect(await screen.findByText(STOPPED)).toBeVisible();
    await waitFor(() => {
      expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);
    });

    // The server has said how the turn stands: a press asks for the version at once, and
    // reads the conversation no more.
    await user.click(button(group(OF_A_QUESTION), PREVIOUS));

    expect(await screen.findByText("Which tire?")).toBeVisible();
    expect(api.to(BRANCH)).toHaveLength(1);
    expect(api.to(CONVERSATION)).toHaveLength(3);
  });
});

describe("a question that takes the place of one that got no answer", () => {
  it.each([
    { of: ["q1"], says: "2 of 2" },
    { of: ["q0", "q1"], says: "3 of 3" },
  ])(
    'says "$says" from its first draw, its ways usable once its answer has ended, and going back leaves the box empty',
    async ({ of, says }) => {
      const first = saved(
        [amongVersions(question("q1", "Why is teh sky blue?"), of)],
        stopped(),
      );
      const answering = later(() => streamed("answer.sse"));
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, first))
        .on(TURNS, answering.answer)
        .on(BRANCH, () => json(200, first));
      const user = open(AT);
      await screen.findByText(STOPPED);

      await ask(user, "Why is the sky blue?");

      // Before the server has said a word of it.
      expect(onThePage()).toEqual(["Why is the sky blue?"]);
      expect(said(group(OF_A_QUESTION))).toBe(says);
      expect(usable(group(OF_A_QUESTION))).toEqual([false, false]);

      answering.release();
      await screen.findByText(ECHO);

      await waitFor(() => {
        expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);
      });
      expect(said(group(OF_A_QUESTION))).toBe(says);

      await user.click(button(group(OF_A_QUESTION), PREVIOUS));

      // The version before, as the server says it, with how its turn ended. The question
      // just answered is the server's: nothing of it comes back into the box, and
      // nothing more is asked.
      expect(await screen.findByText("Why is teh sky blue?")).toBeVisible();
      expect(asked(api)).toEqual([{ message_id: "q1" }]);
      // Waited for: how a turn ended is said once the frame after the last answer's end has
      // come, and this may have pressed before it.
      expect(await screen.findByText(STOPPED)).toBeVisible();
      await afterAMoment();
      expect(box()).toHaveValue("");
      expect(api.to(CONVERSATION)).toHaveLength(1);
    },
  );

  it("is the server's once its answer was read to its end: nothing of it comes back into the box when another answer to the version before can't be asked for", async () => {
    const first = saved(
      [amongVersions(question("q1", "Why is teh sky blue?"), ["q1"])],
      stopped(),
    );
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, first))
      .on(
        TURNS,
        () => streamed("answer.sse"),
        // "Try again" under the version before: no server.
        () => {
          throw new TypeError("fetch failed");
        },
      )
      .on(BRANCH, () => json(200, first));
    const user = open(AT);
    await screen.findByText(STOPPED);
    await ask(user, "Why is the sky blue?");
    await screen.findByText(ECHO);
    await waitFor(() => {
      expect(usable(group(OF_A_QUESTION))).toEqual([true, false]);
    });
    await user.click(button(group(OF_A_QUESTION), PREVIOUS));
    expect(await screen.findByText("Why is teh sky blue?")).toBeVisible();

    await user.click(await screen.findByRole("button", { name: "Try again" }));

    // The page asks the server what it has, on the branch of the version before: the
    // question answered earlier isn't on it, and was no question that never arrived.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    expect(await screen.findByText(UNREACHABLE)).toBeVisible();
    await afterAMoment();
    expect(box()).toHaveValue("");
  });

  it("is the one kind that says its versions: nothing stands under a first question, nor under one that follows an answer", async () => {
    fakeApi().on(
      TURNS,
      () => streamed("answer.sse"),
      () => streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
    );
    const user = open();

    await ask(user, "Why is the sky blue?");
    await screen.findByText(ECHO);
    expect(groups()).toEqual([]);

    await ask(user, "And at sunset?");
    await waitFor(() => {
      expect(screen.getAllByText(ECHO)).toHaveLength(2);
    });
    expect(screen.getAllByRole("article", { name: "You" })).toHaveLength(2);
    expect(groups()).toEqual([]);
  });
});

// A turn whose reading ended in any way but well, and the read that asks the server how it
// stands was refused: the page doesn't know whether the server has the question, nor
// whether its answer is still being written. A press asks first, while the server still
// shows the branch the question was sent on: asked once another branch is shown, a
// question that isn't on it would read as one that never arrived. A read that found no
// server the page makes again by itself, and no version can be gone to until it is made
// (components/chat/keeps-trying.test.tsx).
describe("a press while the page is still to hear how the last turn stands", () => {
  const lost = (): Response => {
    throw new TypeError("fetch failed");
  };
  const NOT_NOW = "Too many requests. Try again in 40 seconds.";
  const refusedRead = () => problem(429, NOT_NOW, { retry_after: 40 });

  /** The id the page gave the question it sent. */
  function sentAs(api: FakeApi): string {
    return (api.to(TURNS)[0]?.body as { message: { id: string } }).message.id;
  }

  /** Whether the page read the conversation for the third time before it asked for
   * another branch. */
  function readFirst(api: FakeApi): boolean {
    const read = api.to(CONVERSATION)[2];
    const pressed = api.to(BRANCH)[0];
    return (
      read !== undefined &&
      pressed !== undefined &&
      api.calls.indexOf(read) < api.calls.indexOf(pressed)
    );
  }

  it("asks the server first, and a question that never reached it comes back into the box", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        // The read after the question that got no answer.
        refusedRead,
        // Asked at the press: the server has no such question.
        () => json(200, answeredThrice("a2")),
      )
      .on(TURNS, lost)
      .on(BRANCH, asPressed);
    const user = open(AT);
    await screen.findByText("This is a2.");
    await ask(user, "And how tight is the clamp?");
    await screen.findByText(NOT_NOW);
    await waitFor(() => {
      expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
    });
    expect(box()).toHaveValue("");

    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

    expect(await screen.findByText("This is a1.")).toBeVisible();
    expect(box()).toHaveValue("And how tight is the clamp?");
    expect(onThePage()).toEqual([
      "How often do I oil the chain?",
      "This is a1.",
    ]);
    expect(readFirst(api)).toBe(true);
    expect(asked(api)).toEqual([{ message_id: "a1" }]);
  });

  it("asks the server first, and a question it has, whose answer broke off on the page, stays the server's: nothing comes back into the box", async () => {
    const api = fakeApi();
    api
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        // The read after the answer that broke off.
        refusedRead,
        // Asked at the press: the server has the question, and wrote its answer to the
        // end, as it does whoever reads.
        () =>
          json(
            200,
            saved([
              ...answeredThrice("a2").messages,
              question(sentAs(api), "Why is the sky blue?", "a2"),
              answer(RECORDED.answer, ECHO, sentAs(api)),
            ]),
          ),
      )
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(BRANCH, asPressed);
    const user = open(AT);
    await screen.findByText("This is a2.");
    await ask(user, "Why is the sky blue?");
    // Its first words arrive, then the connection is gone, and the server doesn't say.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    await screen.findByText(NOT_NOW);
    await waitFor(() => {
      expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
    });

    const usageRead = api.to(USAGE).length;

    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

    expect(await screen.findByText("This is a1.")).toBeVisible();
    await afterAMoment();
    expect(box()).toHaveValue("");
    expect(onThePage()).toEqual([
      "How often do I oil the chain?",
      "This is a1.",
    ]);
    expect(readFirst(api)).toBe(true);
    expect(asked(api)).toEqual([{ message_id: "a1" }]);
    // The answer ended without this page reading it: what it cost is read now.
    expect(api.to(USAGE).length).toBeGreaterThan(usageRead);
  });

  it("goes to no version where the server says that the answer is still being written: the page reads along, the keyboard on the box", async () => {
    const writing = sentByHand("answer.sse");
    const api = fakeApi();
    api
      .on(
        CONVERSATION,
        () => json(200, answeredThrice("a2")),
        refusedRead,
        // Asked at the press: the server has the question, and is writing its answer.
        () =>
          json(
            200,
            saved(
              [
                ...answeredThrice("a2").messages,
                question(sentAs(api), "Why is the sky blue?", "a2"),
              ],
              running(),
            ),
          ),
      )
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(STREAM, writing.answer)
      // Answered, so that a branch asked for would be among the requests made.
      .on(BRANCH, asPressed);
    const user = open(AT);
    await screen.findByText("This is a2.");
    await ask(user, "Why is the sky blue?");
    // Its first words arrive, then the connection is gone, and the server doesn't say.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    await screen.findByText(NOT_NOW);
    await waitFor(() => {
      expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
    });

    await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

    await waitFor(() => {
      expect(usable(group(OF_AN_ANSWER))).toEqual([false, false]);
    });
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue("");
    // The version that was shown is shown still, and nothing was asked of the branch.
    expect(screen.getByText("This is a2.")).toBeVisible();
    expect(asked(api)).toEqual([]);

    writing.send(5);
    expect(await screen.findByText(/^Echo: Why/)).toBeVisible();
    writing.end();
    await waitFor(() => {
      expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
    });
    expect(asked(api)).toEqual([]);
  });

  it.each([
    {
      how: "refuses that read too",
      fails: refusedRead,
      says: NOT_NOW,
      again: [true, true],
    },
    {
      how: "can't be reached for it, which the page keeps trying from then on",
      fails: lost,
      says: KEEPS_TRYING,
      again: [false, false],
    },
  ])(
    "goes to no version where the server $how, and says so",
    async ({ fails, says, again }) => {
      timersByHand();
      const api = fakeApi()
        .on(
          CONVERSATION,
          () => json(200, answeredThrice("a2")),
          refusedRead,
          fails,
        )
        .on(TURNS, lost)
        // Answered, so that a branch asked for would be among the requests made.
        .on(BRANCH, asPressed);
      const user = open(AT);
      await screen.findByText("This is a2.");
      await ask(user, "And how tight is the clamp?");
      await screen.findByText(NOT_NOW);
      await waitFor(() => {
        expect(usable(group(OF_AN_ANSWER))).toEqual([true, true]);
      });

      await user.click(button(group(OF_AN_ANSWER), PREVIOUS));

      await waitFor(() => {
        expect(api.to(CONVERSATION)).toHaveLength(3);
      });
      await afterAMoment();
      expect(asked(api)).toEqual([]);
      expect(screen.getByText(says)).toBeVisible();
      expect(screen.getByText("This is a2.")).toBeVisible();
      // The question is on the page still, and nothing of it in the box: where it is, the
      // page doesn't know.
      expect(screen.getByText("And how tight is the clamp?")).toBeVisible();
      expect(box()).toHaveValue("");
      // The keyboard stays on the button where it can be pressed again, and is on the box
      // where it can't.
      expect(usable(group(OF_AN_ANSWER))).toEqual(again);
      expect(
        again.includes(true) ? button(group(OF_AN_ANSWER), PREVIOUS) : box(),
      ).toHaveFocus();
    },
  );
});
