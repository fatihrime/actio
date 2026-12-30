// Another answer to the conversation's last question, asked for with "Try again", and the
// way back from a question left at the conversation's end to the answers it had (ADR
// 0092): where the button stands and when, what a press asks and shows, the new answer's
// own word for which version it is, and "Earlier answer" in the notice of a try that wrote
// nothing. Driven as a person would, against the fake API (tests/fake-api.ts).
//
// Which turns are offered another try is `canRetry`'s (lib/chat/outcomes.test.ts), and the
// notices it stands in are components/chat/chat-app.test.tsx's. What a press on the
// control of an answer's versions does is components/chat/versions.test.tsx's: "Earlier
// answer" goes by the same function. The whole of it on the real stack is
// e2e/versions.spec.ts's.
import { act, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { StoredMessage, Turn } from "@/lib/api/client";
import { clockAt } from "@/tests/clock";
import {
  amongVersions,
  answer,
  answeredBefore,
  conversation,
  fakeApi,
  heldAfter,
  json,
  later,
  model,
  models,
  problem,
  question,
  refused,
  secondModel,
  sentByHand,
  streamed,
  turn,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const CONVERSATION = "GET /api/conversations/*";
const BRANCH = "PUT /api/conversations/*/branch";
const TURNS = "POST /api/conversations/*/turns";
const CANCEL = "POST /api/conversations/*/turns/*/cancel";
const STREAM = "GET /api/conversations/*/turns/*/stream";

const AT = `/c/${RECORDED.conversation}`;

const TRY_AGAIN = "Try again";
const EARLIER_ANSWER = "Earlier answer";
const EARLIER_ANSWERS = "Earlier answers";
const OF_AN_ANSWER = "Versions of this answer";

/** What the page says of a turn that was stopped. */
const STOPPED = "This answer was stopped before it was finished.";
/** What it says of an answer cut at the longest a single answer may be. */
const CUT_OFF =
  "The answer reached the longest a single answer may be, and stops here.";
/** What it says when a request found no server. */
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";
/** A refusal that is no usage limit, in the API's words, and what the page says of it
 * first. */
const TOO_MANY = "Too many messages in a short time. Try again in 40 seconds.";
const TOO_SOON = "Too many messages in a short time.";
const AT_THE_LIMIT = "You’ve reached your usage limit for this session.";

const ASKED = "Why is the sky blue?";
/** The question's first answer, as it is stored. */
const FIRST = "Air scatters blue light most.";
/** Its second, as it is recorded (`again.sse`). */
const ECHO = "Echo: Why is the sky blue?";
/** How many events `again.sse` and `answer.sse` have up to their `finish`, that one
 * included: all but the `[DONE]` that ends them. */
const UP_TO_THE_END = 12;

const stopped = () =>
  turn({ status: "stopped", finish_reason: null, credits: null });
const running = () =>
  turn({ status: "running", finish_reason: null, credits: null });

function saved(messages: StoredMessage[], unanswered: Turn | null = null) {
  return conversation(RECORDED.conversation, messages, unanswered);
}

/** The recorded question, answered once: by a turn that completed, unless `by` says
 * otherwise. */
function answeredOnce(by: Turn = turn()) {
  return saved([
    question(RECORDED.question, ASKED),
    answer(RECORDED.answer, FIRST, RECORDED.question, by),
  ]);
}

/** The recorded question left at the conversation's end by a turn that wrote nothing,
 * `unanswered`, with the answers `earlier` from before it. */
function leftOpen(earlier: string[], unanswered: Turn = stopped()) {
  return answeredBefore(
    saved([question(RECORDED.question, ASKED)], unanswered),
    earlier,
  );
}

/** The page's ways to ask for another answer. */
function tryAgain(): HTMLElement[] {
  return screen.queryAllByRole("button", { name: TRY_AGAIN });
}

function button(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

function maybeButton(name: string): HTMLElement | null {
  return screen.queryByRole("button", { name });
}

/** The notice that says `words`, with its buttons. */
function noticeSaying(words: string): HTMLElement {
  const notice = screen.getByText(words).closest('[role="status"]');
  expect(notice).toBeInstanceOf(HTMLElement);
  return notice as HTMLElement;
}

/** The names of the buttons in the notice that says `words`, in their order. */
function offeredIn(words: string): string[] {
  return within(noticeSaying(words))
    .queryAllByRole("button")
    .map((each) => each.textContent);
}

/** What each message on the page says, from the top. */
function onThePage(): string[] {
  return screen.queryAllByRole("article").map((message) => message.textContent);
}

function log(): HTMLElement {
  return screen.getByRole("log", { name: "Conversation" });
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

describe("under a last answer with nothing to say of how its turn ended", () => {
  it.each([
    { versions: ["a2"], last: "What this answer took" },
    // The control of its versions, which stands after what it took.
    { versions: ["a2", "a3"], last: OF_AN_ANSWER },
  ])(
    'offers another answer once, after "$last", the last thing in the log but its end, and in no message',
    async ({ versions, last }) => {
      fakeApi().on(CONVERSATION, () =>
        json(
          200,
          saved([
            question("q1", "How often do I oil the chain?"),
            answer("a1", "Every month.", "q1"),
            question("q2", "And how tight is the clamp?", "a1"),
            amongVersions(answer("a2", "Five newton metres.", "q2"), versions),
          ]),
        ),
      );
      open(AT);

      await screen.findByText("Five newton metres.");
      // One, under the last of the two answers alone.
      expect(tryAgain()).toHaveLength(1);
      const again = button(TRY_AGAIN);
      const answers = screen.getAllByRole("article", { name: "Actio" });
      const [above] = [
        ...screen.queryAllByRole("list", { name: last }),
        ...screen.queryAllByRole("group", { name: last }),
      ].slice(-1);
      for (const before of [answers.at(-1), above]) {
        expect(
          before === undefined ? 0 : before.compareDocumentPosition(again),
        ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      }
      expect(again.closest("article")).toBeNull();
      expect(again.closest('[role="status"]')).toBeNull();
      expect(again.parentElement).toBe(log());
      expect(again.nextElementSibling).toBe(log().lastElementChild);
      expect(log().lastElementChild).not.toBeVisible();
      // The log says what is added to it, and this is no news.
      expect(again).toHaveAttribute("aria-live", "off");
      expect(maybeButton(EARLIER_ANSWER)).toBeNull();
    },
  );

  it("isn't there while an answer arrives, nor before it has ended and its last words are painted, and then comes with what the answer took", async () => {
    const writing = sentByHand("answer.sse");
    fakeApi()
      .on(CONVERSATION, () =>
        json(200, saved([question("q1", ASKED), answer("a1", FIRST, "q1")])),
      )
      .on(TURNS, writing.answer);
    const user = open(AT);
    await screen.findByText(FIRST);
    expect(tryAgain()).toHaveLength(1);

    await ask(user, "And at sunset?");

    expect(tryAgain()).toEqual([]);
    writing.send(5);
    await screen.findByText(/^Echo: Why/);
    expect(tryAgain()).toEqual([]);
    // Its `finish` is in, and the stream hasn't ended.
    writing.send(UP_TO_THE_END - 5);
    await screen.findByText(ECHO);
    await afterAMoment();
    expect(tryAgain()).toEqual([]);
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();
    writing.end();
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    await afterAMoment();
    expect(tryAgain()).toEqual([]);
    const took = () =>
      screen.queryAllByRole("list", { name: "What this answer took" }).length;
    expect(took()).toBe(1);

    act(() => {
      nextFrame();
    });

    await waitFor(() => {
      expect(tryAgain()).toHaveLength(1);
    });
    expect(took()).toBe(2);
  });

  it("isn't there while the page asks the server how a turn stands, as after a Stop, and is once it knows", async () => {
    // The answer's `finish` is in, and its stream hasn't ended: Stop is there still, and
    // comes too late. The page asks what the server has.
    const both = [RECORDED.answer, RECORDED.secondAnswer];
    const reading = later(() =>
      json(
        200,
        saved([
          question(RECORDED.question, ASKED),
          amongVersions(
            answer(RECORDED.secondAnswer, ECHO, RECORDED.question),
            both,
          ),
        ]),
      ),
    );
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredOnce()), reading.answer)
      .on(TURNS, heldAfter("again.sse", UP_TO_THE_END));
    const user = open(AT);
    await user.click(await screen.findByRole("button", { name: TRY_AGAIN }));
    await screen.findByText(ECHO);

    await user.click(button("Stop"));

    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    // The control: the page says of the answer what it says of one that has ended, and
    // only the server's word is waited for.
    await screen.findByRole("list", { name: "What this answer took" });
    await afterAMoment();
    expect(tryAgain()).toEqual([]);

    reading.release();

    await waitFor(() => {
      expect(tryAgain()).toHaveLength(1);
    });
    expect(onThePage()).toEqual([ASKED, ECHO]);
  });

  it("isn't there while the model that answers can't", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, answeredOnce()))
      .on("GET /api/models", () =>
        json(200, models({ status: "unreachable" })),
      );
    open(AT);

    expect(
      await screen.findByText("Qwen 3.5 4B can't be reached."),
    ).toBeVisible();
    expect(screen.getByText(FIRST)).toBeVisible();
    expect(tryAgain()).toEqual([]);
  });

  it("isn't there once the session has ended", async () => {
    fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          saved([
            question(RECORDED.question, ASKED),
            amongVersions(answer("a2", FIRST, RECORDED.question), ["a1", "a2"]),
          ]),
        ),
      )
      .on(BRANCH, () => problem(401, "This needs a session."));
    const user = open(AT);
    await screen.findByText(FIRST);
    expect(tryAgain()).toHaveLength(1);

    await user.click(button("Previous version"));

    expect(await screen.findByText("Your session has ended.")).toBeVisible();
    expect(screen.getByText(FIRST)).toBeVisible();
    expect(tryAgain()).toEqual([]);
  });
});

it("a turn that completed with words at a limit is asked again in the notice that says so, and nowhere else", async () => {
  fakeApi().on(TURNS, () => streamed("cut_off.sse"));
  const user = open();

  await ask(user, "Count to a hundred.");

  await screen.findByText(CUT_OFF);
  await afterAMoment();
  expect(offeredIn(CUT_OFF)).toEqual([TRY_AGAIN]);
  expect(tryAgain()).toHaveLength(1);
});

describe("a press on it", () => {
  it("asks for another answer to the question as the box's row says now, takes the answer off the page and waits, the keyboard on the box", async () => {
    // What the row says, as this browser keeps it.
    window.localStorage.setItem("actio.thinking", "on");
    window.localStorage.setItem("actio.tools", "on");
    window.localStorage.setItem("actio.model", "second");
    const answering = later(() => streamed("again.sse"));
    const api = fakeApi()
      .on("GET /api/models", () =>
        json(200, {
          default: "standard",
          models: [model(), secondModel({ thinking: true })],
        }),
      )
      .on(CONVERSATION, () => json(200, answeredOnce()))
      .on(TURNS, answering.answer);
    const user = open(AT);
    await screen.findByText(FIRST);
    await screen.findByRole("button", { name: /Second model/ });

    await user.click(button(TRY_AGAIN));

    expect(onThePage()).toEqual([ASKED]);
    expect(await screen.findByText("Waiting for the model…")).toBeVisible();
    expect(tryAgain()).toEqual([]);
    expect(box()).toHaveFocus();
    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    // Whole: no message, and no documents.
    expect(api.to(TURNS)[0]?.body).toEqual({
      answer_to: RECORDED.question,
      thinking: true,
      model: "second",
      tools: true,
    });

    answering.release();

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(api.to(TURNS)).toHaveLength(1);
  });

  it("brings an answer that says by its own stream that it is the second of two, with no read of the conversation, and the first a press away", async () => {
    const writing = sentByHand("again.sse");
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredOnce()))
      .on(TURNS, writing.answer)
      .on(BRANCH, () =>
        json(
          200,
          saved([
            question(RECORDED.question, ASKED),
            amongVersions(answer(RECORDED.answer, FIRST, RECORDED.question), [
              RECORDED.answer,
              RECORDED.secondAnswer,
            ]),
          ]),
        ),
      );
    const user = open(AT);
    await screen.findByText(FIRST);
    const versions = () => screen.queryByRole("group", { name: OF_AN_ANSWER });

    await user.click(button(TRY_AGAIN));
    writing.send(5);

    // Nothing is said under it while it arrives, nor once its `finish` is in.
    await screen.findByText(/^Echo: Why/);
    expect(versions()).toBeNull();
    writing.send(UP_TO_THE_END - 5);
    await screen.findByText(ECHO);
    await afterAMoment();
    expect(versions()).toBeNull();

    writing.end();

    const control = await screen.findByRole("group", { name: OF_AN_ANSWER });
    expect(within(control).getByText("2 of 2")).toBeVisible();
    expect(button("Next version")).toBeDisabled();
    expect(button("Previous version")).toBeEnabled();
    expect(onThePage()).toEqual([ASKED, ECHO]);
    expect(tryAgain()).toHaveLength(1);
    // The conversation as it was opened, and nothing since.
    expect(api.to(CONVERSATION)).toHaveLength(1);

    await user.click(button("Previous version"));

    expect(await screen.findByText(FIRST)).toBeVisible();
    expect(asked(api)).toEqual([{ message_id: RECORDED.answer }]);
    expect(onThePage()).toEqual([ASKED, FIRST]);
    // The last message of its branch: it can be asked again too.
    expect(tryAgain()).toHaveLength(1);
  });

  it("that the server refuses brings the answer back once the conversation is read, with the refusal, and can be made again", async () => {
    const reading = later(() => json(200, answeredOnce()));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredOnce()), reading.answer)
      .on(TURNS, () => problem(429, TOO_MANY, { retry_after: 40 }));
    const user = open(AT);
    await screen.findByText(FIRST);

    await user.click(button(TRY_AGAIN));

    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    await afterAMoment();
    expect(onThePage()).toEqual([ASKED]);
    expect(tryAgain()).toEqual([]);
    expect(screen.queryByText(TOO_SOON)).toBeNull();

    reading.release();

    expect(await screen.findByText(FIRST)).toBeVisible();
    expect(onThePage()).toEqual([ASKED, FIRST]);
    expect(screen.getByText(TOO_SOON)).toBeVisible();
    await waitFor(() => {
      expect(tryAgain()).toHaveLength(1);
    });
    // The question is the conversation's, and none of the box's.
    expect(box()).toHaveValue("");
  });

  it("at a usage limit brings the answer back, and can't be made again while no model that costs nothing answers", async () => {
    clockAt(); // the limit starts over at a moment
    fakeApi()
      .on(CONVERSATION, () => json(200, answeredOnce()))
      .on(TURNS, () => refused("limit_reached.json", { alternatives: [] }));
    const user = open(AT);
    await screen.findByText(FIRST);

    await user.click(button(TRY_AGAIN));

    expect(await screen.findByText(AT_THE_LIMIT)).toBeVisible();
    expect(await screen.findByText(FIRST)).toBeVisible();
    await afterAMoment();
    expect(tryAgain()).toEqual([]);
  });
});

describe("a question left at the conversation's end by a try that wrote nothing", () => {
  it("has the way back beside another try once the try was stopped, and a press shows the answer as the server says it, the keyboard on the box", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, answeredOnce()),
        // The page has stopped reading: at the server the turn is running.
        () => json(200, leftOpen([RECORDED.answer], running())),
        () => json(200, leftOpen([RECORDED.answer])),
      )
      .on(TURNS, heldAfter("again.sse", 0))
      .on(CANCEL, () => json(200, stopped()))
      .on(BRANCH, () => json(200, answeredOnce()));
    const user = open(AT);
    await screen.findByText(FIRST);
    await user.click(button(TRY_AGAIN));

    await user.click(await screen.findByRole("button", { name: "Stop" }));

    expect(await screen.findByText(STOPPED)).toBeVisible();
    expect(onThePage()).toEqual([ASKED]);
    await waitFor(() => {
      expect(offeredIn(STOPPED)).toEqual([TRY_AGAIN, EARLIER_ANSWER]);
    });

    await user.click(button(EARLIER_ANSWER));

    expect(await screen.findByText(FIRST)).toBeVisible();
    expect(asked(api)).toEqual([{ message_id: RECORDED.answer }]);
    expect(onThePage()).toEqual([ASKED, FIRST]);
    expect(screen.queryByText(STOPPED)).toBeNull();
    expect(maybeButton(EARLIER_ANSWER)).toBeNull();
    // It is the question's one answer: nothing to go between, and the keyboard is on the
    // box.
    expect(screen.queryByRole("group", { name: OF_AN_ANSWER })).toBeNull();
    expect(box()).toHaveFocus();
    // And it can be asked again, as before.
    expect(tryAgain()).toHaveLength(1);
    // What the server answered the press is all that was read since.
    expect(api.to(CONVERSATION)).toHaveLength(3);
  });

  it("leads to the newest of several, the keyboard on the way between them", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen(["a1", "a2"])))
      .on(BRANCH, () =>
        json(
          200,
          saved([
            question(RECORDED.question, ASKED),
            amongVersions(answer("a2", "The newer.", RECORDED.question), [
              "a1",
              "a2",
            ]),
          ]),
        ),
      );
    const user = open(AT);
    await screen.findByText(STOPPED);
    expect(offeredIn(STOPPED)).toEqual([TRY_AGAIN, EARLIER_ANSWERS]);

    await user.click(button(EARLIER_ANSWERS));

    expect(await screen.findByText("The newer.")).toBeVisible();
    expect(asked(api)).toEqual([{ message_id: "a2" }]);
    const control = screen.getByRole("group", { name: OF_AN_ANSWER });
    expect(within(control).getByText("2 of 2")).toBeVisible();
    expect(button("Previous version")).toHaveFocus();
  });

  it.each([
    { has: "one", earlier: ["a1"], offers: [TRY_AGAIN, EARLIER_ANSWER] },
    { has: "none", earlier: [], offers: [TRY_AGAIN] },
  ])(
    "has the way from its first draw where the conversation opens with it, by what the read says: $has",
    async ({ earlier, offers }) => {
      // No frame comes in this test: nothing here arrived on this page.
      holdFrames();
      fakeApi().on(CONVERSATION, () => json(200, leftOpen(earlier)));
      open(AT);

      await screen.findByText(ASKED);
      expect(offeredIn(STOPPED)).toEqual(offers);
    },
  );

  it("has no way back while another answer to it is being written, and has it once that one ended with nothing written", async () => {
    const joining = later(() => streamed("lost.sse"));
    fakeApi()
      .on(
        CONVERSATION,
        () => json(200, leftOpen([RECORDED.answer], running())),
        // Its stream was lost: the page looks until it is over.
        () => json(200, leftOpen([RECORDED.answer], running())),
        () => json(200, leftOpen([RECORDED.answer])),
      )
      .on(STREAM, joining.answer);
    open(AT);

    // While the page asks to read along with it, and while it looks for its end.
    await screen.findByText("Waiting for the model…");
    expect(maybeButton(EARLIER_ANSWER)).toBeNull();
    joining.release();
    await screen.findByText(/An answer to this is still being written/);
    expect(maybeButton(EARLIER_ANSWER)).toBeNull();

    await screen.findByText(STOPPED, {}, { timeout: 4000 });
    expect(offeredIn(STOPPED)).toEqual([TRY_AGAIN, EARLIER_ANSWER]);
  });

  it("has the way back at a usage limit, where nothing can be asked: a press asks no model", async () => {
    clockAt(); // the limit starts over at a moment
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen([RECORDED.answer])))
      .on(TURNS, () => refused("limit_reached.json", { alternatives: [] }))
      .on(BRANCH, () => json(200, answeredOnce()));
    const user = open(AT);
    await user.click(await screen.findByRole("button", { name: TRY_AGAIN }));
    await screen.findByText(AT_THE_LIMIT);

    await screen.findByText(STOPPED);
    await waitFor(() => {
      expect(offeredIn(STOPPED)).toEqual([EARLIER_ANSWER]);
    });
    await user.click(button(EARLIER_ANSWER));

    expect(await screen.findByText(FIRST)).toBeVisible();
    expect(asked(api)).toEqual([{ message_id: RECORDED.answer }]);
    expect(tryAgain()).toEqual([]);
  });

  it("asks nothing more at a second press while the first has no answer yet, and shows nothing before it", async () => {
    const showing = later(() => json(200, answeredOnce()));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen([RECORDED.answer])))
      .on(BRANCH, showing.answer);
    const user = open(AT);
    await screen.findByText(STOPPED);

    await user.click(button(EARLIER_ANSWER));
    await user.click(button(EARLIER_ANSWER));
    await afterAMoment();

    expect(asked(api)).toEqual([{ message_id: RECORDED.answer }]);
    expect(onThePage()).toEqual([ASKED]);

    showing.release();

    expect(await screen.findByText(FIRST)).toBeVisible();
    await afterAMoment();
    expect(asked(api)).toEqual([{ message_id: RECORDED.answer }]);
  });

  it("stays as it is when the server can't be asked for the answer, with the problem said and the keyboard on the button", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen([RECORDED.answer])))
      .on(BRANCH, () => {
        throw new TypeError("fetch failed");
      });
    const user = open(AT);
    await screen.findByText(STOPPED);

    await user.click(button(EARLIER_ANSWER));

    expect(await screen.findByText(UNREACHABLE)).toBeVisible();
    expect(onThePage()).toEqual([ASKED]);
    expect(offeredIn(STOPPED)).toEqual([TRY_AGAIN, EARLIER_ANSWER]);
    expect(button(EARLIER_ANSWER)).toHaveFocus();
  });
});
