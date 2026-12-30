// The page while no server can be reached (ADR 0022, revision "the page keeps trying while
// the server can't be reached, and Stop is there while it only looks"): a read that asks how
// a conversation stands and finds no server is made again by the page itself, until one
// answers, and the page goes on from what that says. Driven as a person would, against the
// fake API (tests/fake-api.ts), the waits moved by the test (tests/clock.ts).
//
// What a read that is answered shows is the other files', chat-app.test.tsx's above all,
// and so is Stop while the page only looks for an answer, but for the one whose read finds
// no server. The files of a question the page isn't sure of are attached.test.tsx's.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Conversation, Turn } from "@/lib/api/client";
import { MINUTE, SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  amongVersions,
  answer,
  brokenAfter,
  conversation,
  fakeApi,
  heldAfter,
  json,
  later,
  problem,
  question,
  streamed,
  turn,
} from "@/tests/fake-api";
import type { Answer, Call, FakeApi } from "@/tests/fake-api";
import { ask, open, windowIs } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CANCEL = "POST /api/conversations/*/turns/*/cancel";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const CONVERSATION = "GET /api/conversations/*";
const BRANCH = "PUT /api/conversations/*/branch";
const LIST = "GET /api/conversations";
const USAGE = "GET /api/usage";
const SECOND_ANSWER = "01900000-0000-7000-8000-000000000004";

const AT = `/c/${RECORDED.conversation}`;
const ASKED = "Why is the sky blue?";
/** The recorded answer's words. */
const ECHO = "Echo: Why is the sky blue?";

/** What the page says while it keeps trying. */
const TRYING =
  "Actio's server can't be reached. The page keeps trying, and goes on once it answers.";
/** What it says of any other request that found no server. */
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";
const ENDED = "Your session has ended.";
const STOPPED = "This answer was stopped before it was finished.";
const STILL = /An answer to this is still being written/;

/** No server answers. */
function lost(): Response {
  throw new TypeError("fetch failed");
}

const running = () =>
  turn({ status: "running", finish_reason: null, credits: null });
const stopped = () => turn({ status: "stopped", finish_reason: null });

function button(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

/** The conversation id in a call's path. */
function conversationOf(call: Call): string {
  return call.path.split("/")[3] ?? "";
}

/** The conversation that began on this page as the server has it: the question the page
 * sent first, and its turn `by`, with the answer's words, `words`, where it wrote any. */
function began(api: FakeApi, by: Turn, words?: string): Answer {
  return (call) => {
    const sent = api.to(TURNS)[0]?.body as { message: { id: string } };
    const asked = question(sent.message.id, ASKED);
    return json(
      200,
      words === undefined
        ? conversation(conversationOf(call), [asked], by)
        : conversation(conversationOf(call), [
            asked,
            answer(RECORDED.answer, words, asked.id, by),
          ]),
    );
  };
}

/** The turn of a question that another window asked. */
const OTHER_TURN = "01900000-0000-7000-8000-0000000000f9";

/** The same conversation once the first answer is over, as `by` says, and another window
 * has asked the next question, whose answer is being written. */
function askedSince(api: FakeApi, by: Turn): Answer {
  return (call) => {
    const sent = api.to(TURNS)[0]?.body as { message: { id: string } };
    return json(
      200,
      conversation(
        conversationOf(call),
        [
          question(sent.message.id, ASKED),
          answer(RECORDED.answer, ECHO, sent.message.id, by),
          question("q-other", "Why is grass green?", RECORDED.answer),
        ],
        turn({
          id: OTHER_TURN,
          status: "running",
          finish_reason: null,
          credits: null,
        }),
      ),
    );
  };
}

/** Give the page a turn with what has arrived: whatever it does with it, it has done. */
async function settled(): Promise<void> {
  await act(async () => {
    await new Promise((done) => {
      setTimeout(done, 0);
    });
  });
}

/** Wait until the page has read the conversation `count` times, and has heard what came of
 * the last: that many, and no more. */
async function hasRead(api: FakeApi, count: number): Promise<void> {
  await waitFor(() => {
    expect(api.to(CONVERSATION)).toHaveLength(count);
  });
  await settled();
  expect(api.to(CONVERSATION)).toHaveLength(count);
}

function onlineAgain(): void {
  fireEvent(window, new Event("online"));
}

function seenAgain(): void {
  fireEvent(document, new Event("visibilitychange"));
}

/** Everything that has the page try again while it owes a read, one after another. */
async function everythingThatHasItTry(): Promise<void> {
  await timersPass(MINUTE);
  onlineAgain();
  seenAgain();
  await settled();
}

/** A new chat whose first answer breaks off after its first words, and no server is there
 * for the read that asks how it stands: `reads` answer it from the second one on. */
async function brokenOff(
  reads: (api: FakeApi) => Answer[],
  { strict = false } = {},
): Promise<{ api: FakeApi; user: UserEvent }> {
  timersByHand();
  const api = fakeApi().on(TURNS, () => brokenAfter("answer.sse", 5));
  api.on(CONVERSATION, lost, ...reads(api));
  const user = open("/", { strict });
  await ask(user, ASKED);
  expect(await screen.findByText(TRYING)).toBeVisible();
  await hasRead(api, 1);
  return { api, user };
}

/** The same, whose reader pressed Stop: no server is there for the Stop. */
async function stoppedByItsReader(
  reads: (api: FakeApi) => Answer[],
): Promise<{ api: FakeApi; user: UserEvent }> {
  timersByHand();
  const api = fakeApi().on(TURNS, heldAfter("answer.sse", 5), () =>
    streamed("answer.sse", SECOND_ANSWER),
  );
  api.on(CONVERSATION, lost, ...reads(api));
  const user = open();
  await ask(user, ASKED);
  await screen.findByText(/^Echo:/);
  await user.click(button("Stop"));
  expect(await screen.findByText(TRYING)).toBeVisible();
  await hasRead(api, 1);
  return { api, user };
}

/** The same, whose Stop was pressed before the server had answered the question's request:
 * the page has heard of no turn. */
async function stoppedBeforeItsTurnWasNamed(
  reads: (api: FakeApi) => Answer[],
): Promise<{ api: FakeApi; user: UserEvent }> {
  timersByHand();
  const answering = later(() => streamed("answer.sse"));
  const api = fakeApi().on(TURNS, answering.answer);
  api.on(CONVERSATION, lost, ...reads(api));
  const user = open();
  await ask(user, ASKED);
  await user.click(await screen.findByRole("button", { name: "Stop" }));
  await screen.findByText("Stopping…");
  answering.release();
  expect(await screen.findByText(TRYING)).toBeVisible();
  await hasRead(api, 1);
  return { api, user };
}

describe("a read that finds no server", () => {
  it("is made again a second later, and an answer that is still being written is read along with from there", async () => {
    const { api, user } = await brokenOff((api) => [began(api, running())]);
    api.on(STREAM, heldAfter("answer.sse", 6));
    expect(screen.queryByText(UNREACHABLE)).toBeNull();

    await timersPass(SECOND - 1);
    await hasRead(api, 1);
    await timersPass(1);
    await hasRead(api, 2);

    expect(await screen.findByText(/^Echo: Why is/)).toBeVisible();
    expect(button("Stop")).toBeEnabled();
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(api.to(STREAM)).toHaveLength(1);

    // It is heard: nothing asks again.
    await everythingThatHasItTry();
    expect(api.to(CONVERSATION)).toHaveLength(2);
    // The page goes elsewhere, which ends the reading.
    await user.click(button("New chat"));
    await screen.findByText("What would you like to know?");
  });

  it("is made again, and an answer that ended meanwhile is shown whole, with what it took, its cost and its place in the list read again once", async () => {
    const { api } = await brokenOff((api) => [began(api, turn(), ECHO)]);
    const usageRead = api.to(USAGE).length;
    const listRead = api.to(LIST).length;

    await timersPass(SECOND);

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(
      await screen.findByRole("list", { name: "What this answer took" }),
    ).toHaveTextContent("9 credits");
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(screen.queryByText(UNREACHABLE)).toBeNull();
    expect(button("Send")).toBeInTheDocument();
    await waitFor(() => {
      expect(api.to(USAGE)).toHaveLength(usageRead + 1);
      expect(api.to(LIST)).toHaveLength(listRead + 1);
    });
    await settled();
    expect(api.to(USAGE)).toHaveLength(usageRead + 1);
    expect(api.to(LIST)).toHaveLength(listRead + 1);
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });

  it("is made again after waits that grow to half a minute, and then every half minute, without end", async () => {
    const { api } = await brokenOff(() => [lost]);
    let reads = 1;

    for (const seconds of [1, 2, 4, 8, 15, 30, 30, 30, 30]) {
      await timersPass(seconds * SECOND - 1);
      await hasRead(api, reads);
      await timersPass(1);
      reads += 1;
      await hasRead(api, reads);
      // Nothing new is said of any of them.
      expect(screen.getByText(TRYING)).toBeVisible();
      expect(screen.getAllByRole("button", { name: "Dismiss" })).toHaveLength(
        1,
      );
    }
  });

  it.each([
    { when: "the browser says that it is online again", tell: onlineAgain },
    { when: "its window is seen again", tell: seenAgain },
  ])(
    "is made again at once when $when, and after the next wait where that finds none either",
    async ({ tell }) => {
      const { api } = await brokenOff(() => [lost]);

      tell();
      await hasRead(api, 2);

      // The wait that was running went with that try: the next one is two seconds.
      await timersPass(2 * SECOND - 1);
      await hasRead(api, 2);
      await timersPass(1);
      await hasRead(api, 3);
    },
  );

  it("isn't made again by a page that nobody sees, whatever comes, until its window is seen again", async () => {
    const { api } = await brokenOff(() => [lost]);
    windowIs("hidden");
    seenAgain(); // the browser tells of a window that is hidden by the same event

    await timersPass(MINUTE);
    onlineAgain();
    await hasRead(api, 1);

    windowIs("visible");
    seenAgain();
    await hasRead(api, 2);
    await timersPass(2 * SECOND);
    await hasRead(api, 3);
  });

  it("is made once where several things ask for it at once, and not again while it is under way", async () => {
    const byAnEvent = later(lost);
    const byTheWait = later(lost);
    const { api } = await brokenOff(() => [
      byAnEvent.answer,
      byTheWait.answer,
      lost,
    ]);

    onlineAgain();
    seenAgain();
    await everythingThatHasItTry();
    await hasRead(api, 2);

    byAnEvent.release();
    await settled();
    await timersPass(2 * SECOND);
    onlineAgain();
    await everythingThatHasItTry();
    await hasRead(api, 3);

    byTheWait.release();
    await settled();
    await timersPass(4 * SECOND);
    await hasRead(api, 4);
  });

  // That it is made again there at all, by a wait and by each event, and once for each. Not
  // that an effect which React runs twice leaves one timer and one listener: StrictMode does
  // that to a component as it comes onto the page, and no read is owed by then.
  it("is made again in StrictMode too, in which the app runs in development", async () => {
    const { api } = await brokenOff(() => [lost], { strict: true });

    await timersPass(SECOND);
    await hasRead(api, 2);
    await timersPass(2 * SECOND);
    await hasRead(api, 3);
    onlineAgain();
    await hasRead(api, 4);
    seenAgain();
    await hasRead(api, 5);
  });

  it("is made again where the proxy answered in the server's place, as where nothing answered", async () => {
    timersByHand();
    const api = fakeApi().on(TURNS, () => brokenAfter("answer.sse", 5));
    const instead = (status: number) => () =>
      problem(
        status,
        "The server isn't answering right now. Try again in a moment.",
      );
    api.on(
      CONVERSATION,
      instead(502),
      instead(504),
      instead(500),
      began(api, turn(), ECHO),
    );
    const user = open();
    await ask(user, ASKED);

    // Not its own words, which would have the reader do what the page does.
    expect(await screen.findByText(TRYING)).toBeVisible();
    expect(screen.queryByText(/Try again in a moment/)).toBeNull();
    for (const [reads, seconds] of [1, 2, 4].entries()) {
      await hasRead(api, reads + 1);
      await timersPass(seconds * SECOND);
    }

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(screen.queryByText(TRYING)).toBeNull();
  });

  it("is made again though its notice was dismissed, which stays away", async () => {
    const { api, user } = await brokenOff((api) => [
      lost,
      lost,
      began(api, turn(), ECHO),
    ]);

    await user.click(button("Dismiss"));

    expect(box()).toHaveFocus();
    await timersPass(SECOND);
    await hasRead(api, 2);
    await timersPass(2 * SECOND);
    await hasRead(api, 3);
    expect(screen.queryByText(/can't be reached/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    await timersPass(4 * SECOND);
    expect(await screen.findByText(ECHO)).toBeVisible();
  });

  it("takes its notice away once it is heard, and puts the keyboard on the box where it was on the notice's button", async () => {
    await brokenOff((api) => [began(api, turn(), ECHO)]);
    act(() => {
      button("Dismiss").focus();
    });

    await timersPass(SECOND);

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(box()).toHaveFocus();
  });

  it.each([
    { how: "the session has ended", status: 401, says: ENDED },
    { how: "a refusal", status: 429, says: "Too many requests." },
  ])(
    "is over where a try is answered otherwise, with $how, which is said",
    async ({ status, says }) => {
      const { api } = await brokenOff(() => [
        () => problem(status, "Too many requests."),
      ]);

      await timersPass(SECOND);

      expect(await screen.findByText(says)).toBeVisible();
      expect(screen.queryByText(TRYING)).toBeNull();
      await everythingThatHasItTry();
      await hasRead(api, 2);
    },
  );

  it.each([
    { how: "the session's end", status: 401, says: ENDED },
    { how: "a refusal", status: 429, says: "Too many requests." },
  ])(
    "is told from one that was answered: $how is said, and nothing is asked again",
    async ({ status, says }) => {
      timersByHand();
      const api = fakeApi()
        .on(TURNS, () => brokenAfter("answer.sse", 5))
        .on(CONVERSATION, () => problem(status, "Too many requests."));
      const user = open();
      await ask(user, ASKED);

      expect(await screen.findByText(says)).toBeVisible();
      await everythingThatHasItTry();
      await hasRead(api, 1);
    },
  );

  it("brings a question that never reached the server back into the box once it is heard", async () => {
    timersByHand();
    const api = fakeApi()
      .on(TURNS, lost)
      .on(CONVERSATION, lost, () => problem(404, "No such conversation."));
    const user = open();
    await ask(user, ASKED);
    expect(await screen.findByText(TRYING)).toBeVisible();
    // Whether the server has it, the page doesn't know.
    await hasRead(api, 1);
    expect(screen.getByRole("article", { name: "You" })).toHaveTextContent(
      ASKED,
    );
    expect(box()).toHaveValue("");

    await timersPass(SECOND);

    await waitFor(() => {
      expect(box()).toHaveValue(ASKED);
    });
    expect(screen.queryByRole("article")).toBeNull();
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(button("Send")).toBeEnabled();
  });

  it("stops the answer once it is heard, where it was made for a Stop", async () => {
    const { api } = await stoppedByItsReader((api) => [
      lost,
      began(api, running()),
      began(api, stopped(), "Echo: Why"),
    ]);
    api.on(CANCEL, () => json(200, stopped()));
    await timersPass(SECOND);
    await hasRead(api, 2);
    expect(api.to(CANCEL)).toHaveLength(0);
    const usageRead = api.to(USAGE).length;

    await timersPass(2 * SECOND);

    expect(await screen.findByText(STOPPED)).toBeVisible();
    expect(await screen.findByText("Echo: Why")).toBeVisible();
    expect(api.to(CANCEL).map((call) => call.path.split("/")[5])).toEqual([
      RECORDED.turn,
    ]);
    expect(screen.queryByText(TRYING)).toBeNull();
    // What the stopped answer cost is read once, by the Stop: not once more by the try.
    await settled();
    expect(api.to(USAGE)).toHaveLength(usageRead + 1);
    await everythingThatHasItTry();
    await hasRead(api, 4);
    expect(api.to(CANCEL)).toHaveLength(1);
  });

  // Any length of time may lie between the press and the server's answer, and the page isn't
  // told of what another window asks meanwhile. No cancel is set up here: one asked for
  // would fail the test.
  it("stops nothing where the answer that Stop was pressed for is over, and another is being written: that one is read along with", async () => {
    const { api, user } = await stoppedByItsReader((api) => [
      askedSince(api, turn()),
    ]);
    api.on(STREAM, heldAfter("again.sse", 5));

    await timersPass(SECOND);

    expect(await screen.findByText("Why is grass green?")).toBeVisible();
    expect(await screen.findByText(ECHO)).toBeVisible();
    await waitFor(() => {
      expect(button("Stop")).toBeEnabled();
    });
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
      OTHER_TURN,
    ]);
    await hasRead(api, 2);
    // The page goes elsewhere, which ends the reading.
    await user.click(button("New chat"));
    await screen.findByText("What would you like to know?");
  });

  it("stops the answer to the question that Stop was pressed for, where it was pressed before the server had named a turn", async () => {
    const its = "01900000-0000-7000-8000-0000000000f2";
    const { api } = await stoppedBeforeItsTurnWasNamed((api) => [
      began(api, turn({ id: its, status: "running", finish_reason: null })),
      began(api, turn({ id: its, status: "stopped", finish_reason: null })),
    ]);
    api.on(CANCEL, () => json(200, stopped()));

    await timersPass(SECOND);

    expect(await screen.findByText(STOPPED)).toBeVisible();
    expect(api.to(CANCEL).map((call) => call.path.split("/")[5])).toEqual([
      its,
    ]);
    await hasRead(api, 3);
  });

  it("stops nothing where Stop was pressed before the server had named a turn, and another question is being answered by then", async () => {
    const { api } = await stoppedBeforeItsTurnWasNamed((api) => [
      askedSince(api, turn()),
    ]);
    api.on(STREAM, () => streamed("again.sse"));

    await timersPass(SECOND);

    expect(await screen.findByText("Why is grass green?")).toBeVisible();
    await waitFor(() => {
      expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
        OTHER_TURN,
      ]);
    });
    await hasRead(api, 2);
  });

  // The page's own answer broke off, and was over by the time the server was heard: what is
  // being written then is another window's question's, which the page reads along with.
  // Until that stream's first event the chat library still holds the answer that broke off,
  // with its turn: a Stop pressed there is for the turn that is joined.
  it("stops the answer that is read along with where Stop is pressed before its first piece, and not the one that broke off before it", async () => {
    const stoppedSince: (api: FakeApi) => Answer = (api) => (call) => {
      const sent = api.to(TURNS)[0]?.body as { message: { id: string } };
      return json(
        200,
        conversation(
          conversationOf(call),
          [
            question(sent.message.id, ASKED),
            answer(RECORDED.answer, ECHO, sent.message.id, turn()),
            question("q-other", "Why is grass green?", RECORDED.answer),
          ],
          turn({ id: OTHER_TURN, status: "stopped", finish_reason: null }),
        ),
      );
    };
    const { api, user } = await brokenOff((api) => [
      askedSince(api, turn()),
      askedSince(api, turn()),
      stoppedSince(api),
    ]);
    api.on(STREAM, heldAfter("again.sse", 0));
    api.on(CANCEL, () =>
      json(
        200,
        turn({ id: OTHER_TURN, status: "stopped", finish_reason: null }),
      ),
    );

    await timersPass(SECOND);
    await user.click(await screen.findByRole("button", { name: "Stop" }));

    expect(await screen.findByText(STOPPED)).toBeVisible();
    expect(api.to(CANCEL).map((call) => call.path.split("/")[5])).toEqual([
      OTHER_TURN,
    ]);
    expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
      OTHER_TURN,
    ]);
  });

  it("says nothing of a Stop that couldn't be sent where a question was sent meanwhile", async () => {
    const cancelling = later(() =>
      problem(503, "This can't be stopped right now."),
    );
    const { api, user } = await stoppedByItsReader((api) => [
      began(api, running()),
    ]);
    api.on(CANCEL, cancelling.answer);
    await timersPass(SECOND);
    await waitFor(() => {
      expect(api.to(CANCEL)).toHaveLength(1); // asked, and not yet told
    });

    await ask(user, "Count to five.");
    await screen.findByText(ECHO);
    cancelling.release();
    await settled();

    expect(screen.queryByText(/can't be stopped|can't be reached/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(screen.getByText(ECHO)).toBeVisible();
    await everythingThatHasItTry();
    await hasRead(api, 2);
  });

  it("leaves what is said of a Stop that couldn't be sent, once it is heard", async () => {
    const { api } = await stoppedByItsReader((api) => [began(api, running())]);
    api
      .on(CANCEL, lost)
      .on(STREAM, () => streamed("answer.sse", SECOND_ANSWER));

    await timersPass(SECOND);

    // The answer went on, and is read along with.
    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(screen.getByText(UNREACHABLE)).toBeVisible();
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(api.to(CANCEL)).toHaveLength(1);
  });

  it("leaves another problem that is said by then, once it is heard", async () => {
    const { api, user } = await brokenOff((api) => [began(api, turn(), ECHO)]);
    // A file is chosen meanwhile, and its upload refused.
    api.on("POST /api/documents", () => problem(401, "This needs a session."));
    const chooser = box()
      .closest("form")
      ?.querySelector<HTMLInputElement>('input[type="file"]');
    if (chooser == null) {
      throw new Error("no file chooser in the box's form");
    }
    await user.upload(chooser, new File(["# Chain\n"], "chain.md"));
    await screen.findByText(ENDED);

    await timersPass(SECOND);

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(screen.getByText(ENDED)).toBeVisible();
  });
});

describe("a read that the page no longer owes", () => {
  it("isn't made again once a question is sent", async () => {
    const { api, user } = await brokenOff(() => [lost]);
    api.on(TURNS, () => streamed("cut_off.sse", SECOND_ANSWER));

    await ask(user, "Count to five.");

    expect(await screen.findByText("One, two, three")).toBeVisible();
    expect(screen.queryByText(/can't be reached/)).toBeNull();
    await everythingThatHasItTry();
    await hasRead(api, 1);
  });

  it("isn't made again once another answer is asked for", async () => {
    timersByHand();
    const versions = ["a1", "a2"];
    const api = fakeApi()
      .on(
        CONVERSATION,
        () =>
          json(
            200,
            conversation(RECORDED.conversation, [
              question("q1", ASKED),
              amongVersions(
                answer("a2", "Because.", "q1", stopped()),
                versions,
              ),
            ]),
          ),
        lost,
      )
      // The version is gone, and the read that would say what there is finds no server.
      .on(BRANCH, () => problem(404, "This conversation has no such message."))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await user.click(
      await screen.findByRole("button", { name: "Previous version" }),
    );
    expect(await screen.findByText(TRYING)).toBeVisible();

    await user.click(button("Try again"));

    expect(await screen.findByText(ECHO)).toBeVisible();
    await everythingThatHasItTry();
    await hasRead(api, 2);
  });

  it.each([
    { how: "says that an answer is being written", late: "running" },
    { how: "finds no server", late: "lost" },
    { how: "is refused", late: "refused" },
  ])(
    "changes nothing where a question was sent while it was under way, and it $how: nothing is stopped, though it was made for a Stop",
    async ({ late }) => {
      let tell: () => void = () => undefined;
      const { api, user } = await stoppedByItsReader((api) => {
        const reading = later(
          late === "running"
            ? began(api, running())
            : late === "lost"
              ? lost
              : () => problem(429, "Too many requests."),
        );
        tell = reading.release;
        return [reading.answer];
      });
      await timersPass(SECOND);
      await hasRead(api, 2);

      await ask(user, "Count to five.");
      await screen.findByText(ECHO);
      expect(api.to(CONVERSATION)[1]?.signal?.aborted).toBe(true);
      // Answered all the same, as a request that is given up may be: a cancel, or a
      // stream, asked for would fail the test, since none is set up.
      tell();
      await settled();

      expect(screen.getByText(ECHO)).toBeVisible();
      expect(screen.getByText("Count to five.")).toBeVisible();
      expect(screen.queryByText(STILL)).toBeNull();
      expect(screen.queryByText(/can't be reached|Too many/)).toBeNull();
      await everythingThatHasItTry();
      await hasRead(api, 2);
    },
  );

  it("isn't made again once its conversation has left the page", async () => {
    const { api, user } = await brokenOff(() => [lost]);

    await user.click(button("New chat"));
    await screen.findByText("What would you like to know?");

    expect(screen.queryByText(/can't be reached/)).toBeNull();
    await everythingThatHasItTry();
    await hasRead(api, 1);
  });

  it("is given up where its conversation left the page while it was under way, and stops nothing", async () => {
    let tell: () => void = () => undefined;
    const { api, user } = await stoppedByItsReader((api) => {
      const reading = later(began(api, running()));
      tell = reading.release;
      return [reading.answer];
    });
    await timersPass(SECOND);
    await hasRead(api, 2);
    expect(api.to(CONVERSATION)[1]?.signal?.aborted).toBe(false);

    await user.click(button("New chat"));
    await screen.findByText("What would you like to know?");

    expect(api.to(CONVERSATION)[1]?.signal?.aborted).toBe(true);
    // No cancel is set up: one asked for would fail the test.
    tell();
    await everythingThatHasItTry();
    await hasRead(api, 2);
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("isn't begun where the first one finds no server only once its conversation has left the page", async () => {
    timersByHand();
    const reading = later(lost);
    const api = fakeApi()
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(CONVERSATION, reading.answer);
    const user = open();
    await ask(user, ASKED);
    await hasRead(api, 1);
    await user.click(button("New chat"));
    await screen.findByText("What would you like to know?");

    reading.release();

    await settled();
    await everythingThatHasItTry();
    await hasRead(api, 1);
    expect(screen.queryByText(/can't be reached/)).toBeNull();
  });
});

// Until it is heard, the page is as unsure how the conversation stands as while it first
// asked: a version shown meanwhile could be changed back under its reader.
describe("the versions of a message, while the page keeps trying", () => {
  const VERSIONS = ["q1", "q2"];
  const reworded = [
    amongVersions(question("q2", "Which tyre?"), VERSIONS),
    answer("a2", "One of 28 inches.", "q2"),
  ];

  /** Whether each of the two buttons under the question can be pressed, the way back
   * first. */
  function usable(): boolean[] {
    const group = screen.getByRole("group", {
      name: "Versions of this question",
    });
    return within(group)
      .getAllByRole<HTMLButtonElement>("button")
      .map((each) => !each.disabled);
  }

  /** That conversation with a question more, whose answer broke off, and no server for the
   * read after it: `reads` answer it from the second one on. */
  async function brokenOffThere(
    ...reads: ((stored: () => Conversation) => Response)[]
  ): Promise<{ api: FakeApi; user: UserEvent }> {
    timersByHand();
    const api = fakeApi().on(TURNS, () => brokenAfter("answer.sse", 5));
    const stored = () => {
      const sent = api.to(TURNS)[0]?.body as { message: { id: string } };
      return conversation(RECORDED.conversation, [
        ...reworded,
        question(sent.message.id, ASKED, "a2"),
        answer(RECORDED.answer, ECHO, sent.message.id),
      ]);
    };
    api.on(
      CONVERSATION,
      () => json(200, conversation(RECORDED.conversation, reworded)),
      lost,
      ...reads.map((read) => () => read(stored)),
    );
    const user = open(AT);
    await screen.findByText("One of 28 inches.");
    expect(usable()).toEqual([true, false]);
    await ask(user, ASKED);
    expect(await screen.findByText(TRYING)).toBeVisible();
    await hasRead(api, 2);
    return { api, user };
  }

  it("can't be gone to until a try is heard, and then can", async () => {
    const { api, user } = await brokenOffThere(lost, lost, (stored) =>
      json(200, stored()),
    );
    expect(usable()).toEqual([false, false]);
    await timersPass(SECOND);
    await hasRead(api, 3);
    expect(usable()).toEqual([false, false]);
    await timersPass(2 * SECOND);
    await hasRead(api, 4);
    expect(usable()).toEqual([false, false]);

    await timersPass(4 * SECOND);

    await waitFor(() => {
      expect(usable()).toEqual([true, false]);
    });
    api.on(BRANCH, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          amongVersions(question("q1", "Which tire?"), VERSIONS),
          answer("a1", "A round one.", "q1"),
        ]),
      ),
    );
    await user.click(button("Previous version"));
    expect(await screen.findByText("A round one.")).toBeVisible();
    // The page has heard how the conversation stands: the press asks for nothing first.
    await hasRead(api, 5);
  });

  it("can be gone to again where the tries end with a refusal", async () => {
    await brokenOffThere(() => problem(429, "Too many requests."));
    expect(usable()).toEqual([false, false]);

    await timersPass(SECOND);

    await screen.findByText("Too many requests.");
    await waitFor(() => {
      expect(usable()).toEqual([true, false]);
    });
  });

  // The page is still to hear how the conversation stands, also where no turn's reading had
  // it ask, but a version that is gone.
  it("are gone to only once the page has read how the conversation stands, where the tries ended with a refusal", async () => {
    timersByHand();
    const stored = () =>
      json(200, conversation(RECORDED.conversation, reworded));
    const api = fakeApi()
      .on(
        CONVERSATION,
        stored,
        lost,
        () => problem(429, "Too many requests."),
        stored,
      )
      .on(BRANCH, () => problem(404, "This conversation has no such message."));
    const user = open(AT);
    await screen.findByText("One of 28 inches.");
    await user.click(button("Previous version"));
    expect(await screen.findByText(TRYING)).toBeVisible();
    await hasRead(api, 2);
    await timersPass(SECOND);
    await screen.findByText("Too many requests.");
    await waitFor(() => {
      expect(usable()).toEqual([true, false]);
    });
    api.on(BRANCH, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          amongVersions(question("q1", "Which tire?"), VERSIONS),
          answer("a1", "A round one.", "q1"),
        ]),
      ),
    );

    await user.click(button("Previous version"));

    expect(await screen.findByText("A round one.")).toBeVisible();
    await hasRead(api, 4);
    const ofIt = api.calls.filter(
      ({ path }) => path.split("/")[3] === RECORDED.conversation,
    );
    expect(ofIt.slice(-2).map(({ method }) => method)).toEqual(["GET", "PUT"]);
  });
});

// The page couldn't read along with an answer that is being written, and looks every second
// and a half until it is done.
describe("an answer that the page only looks for, while no server can be reached", () => {
  const LOOKS_AGAIN = 1500;

  const beingWritten = () =>
    json(
      200,
      conversation(
        RECORDED.conversation,
        [question(RECORDED.question, ASKED)],
        running(),
      ),
    );
  const written = (by: Turn, words: string) => () =>
    json(
      200,
      conversation(RECORDED.conversation, [
        question(RECORDED.question, ASKED),
        answer(RECORDED.answer, words, RECORDED.question, by),
      ]),
    );

  /** That conversation, read twice, as it was opened and after its stream was refused:
   * `reads` answer the looks from there on. */
  async function lookedFor(
    ...reads: Answer[]
  ): Promise<{ api: FakeApi; user: UserEvent }> {
    timersByHand();
    const api = fakeApi()
      .on(CONVERSATION, beingWritten, beingWritten, ...reads)
      .on(STREAM, () => problem(503, "This can't be done right now."));
    const user = open(AT);
    expect(await screen.findByText(STILL)).toBeVisible();
    await hasRead(api, 2);
    return { api, user };
  }

  it("is looked for again once the server answers, until it is done", async () => {
    const { api } = await lookedFor(
      lost,
      lost,
      beingWritten,
      beingWritten,
      written(turn(), "Because of scattering."),
    );
    const usageRead = api.to(USAGE).length;

    await timersPass(LOOKS_AGAIN);
    await hasRead(api, 3);

    expect(screen.getByText(TRYING)).toBeVisible();
    expect(screen.getByText(STILL)).toBeVisible();
    expect(button("Stop")).toBeEnabled();
    // The tries alone ask now, by their own waits.
    await timersPass(SECOND);
    await hasRead(api, 4);
    await timersPass(2 * SECOND - 1);
    await hasRead(api, 4);
    await timersPass(1);
    await hasRead(api, 5);
    // Heard: it is being written still, and the page looks on as before.
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(screen.getByText(STILL)).toBeVisible();
    await timersPass(LOOKS_AGAIN - 1);
    await hasRead(api, 5);
    await timersPass(1);
    await hasRead(api, 6);
    await timersPass(LOOKS_AGAIN);

    expect(await screen.findByText("Because of scattering.")).toBeVisible();
    expect(screen.queryByText(STILL)).toBeNull();
    expect(button("Send")).toBeInTheDocument();
    // Once when the server was heard again, and once when the answer was done.
    await settled();
    expect(api.to(USAGE)).toHaveLength(usageRead + 2);
    await everythingThatHasItTry();
    await hasRead(api, 7);
    expect(api.to(STREAM)).toHaveLength(1);
  });

  it("is looked for once the server answers where no server was there for the read after its stream couldn't be read along with", async () => {
    timersByHand();
    const api = fakeApi()
      .on(
        CONVERSATION,
        beingWritten,
        lost,
        written(turn(), "Because of scattering."),
      )
      .on(STREAM, lost);
    open(AT);
    expect(await screen.findByText(TRYING)).toBeVisible();
    expect(await screen.findByText(STILL)).toBeVisible();
    const usageRead = api.to(USAGE).length;

    await timersPass(SECOND);

    expect(await screen.findByText("Because of scattering.")).toBeVisible();
    expect(screen.queryByText(TRYING)).toBeNull();
    await settled();
    expect(api.to(USAGE)).toHaveLength(usageRead + 1);
    await everythingThatHasItTry();
    await hasRead(api, 3);
  });

  it("is stopped once the server answers, where Stop was pressed while none was there: a second press asks nothing more", async () => {
    const { api, user } = await lookedFor(
      lost,
      lost,
      beingWritten,
      written(stopped(), "Echo: Why"),
    );
    api.on(CANCEL, () => json(200, stopped()));

    await user.click(button("Stop"));

    await hasRead(api, 3);
    expect(screen.getByText(TRYING)).toBeVisible();
    expect(screen.getByText(STILL)).toBeVisible();
    await user.click(button("Stop"));
    await hasRead(api, 3);
    await timersPass(SECOND);
    await hasRead(api, 4);
    // The look that was planned before the press comes to nothing meanwhile.
    await timersPass(2 * SECOND - 1);
    await hasRead(api, 4);
    expect(api.to(CANCEL)).toHaveLength(0);

    await timersPass(1);

    expect(await screen.findByText(STOPPED)).toBeVisible();
    expect(await screen.findByText("Echo: Why")).toBeVisible();
    expect(screen.queryByText(TRYING)).toBeNull();
    await everythingThatHasItTry();
    await hasRead(api, 6);
    expect(api.to(CANCEL)).toHaveLength(1);
  });

  it("isn't stopped where another one is being written by the time the server answers, which Stop wasn't pressed for: that one is read along with", async () => {
    const { api, user } = await lookedFor(lost, () =>
      json(
        200,
        conversation(
          RECORDED.conversation,
          [
            question(RECORDED.question, ASKED),
            answer(RECORDED.answer, "Because.", RECORDED.question),
            question("q-other", "Why is grass green?", RECORDED.answer),
          ],
          turn({
            id: OTHER_TURN,
            status: "running",
            finish_reason: null,
            credits: null,
          }),
        ),
      ),
    );
    api.on(STREAM, () => streamed("again.sse"));
    await user.click(button("Stop"));
    await hasRead(api, 3);

    await timersPass(SECOND);

    // No cancel is set up: one asked for would fail the test.
    expect(await screen.findByText("Why is grass green?")).toBeVisible();
    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(screen.queryByText(STILL)).toBeNull();
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
      RECORDED.turn,
      OTHER_TURN,
    ]);
    await hasRead(api, 4);
  });

  it("is looked for again where the server refuses the try that was made for a Stop", async () => {
    const { api, user } = await lookedFor(
      lost,
      () => problem(429, "Too many requests."),
      written(turn(), "Because of scattering."),
    );
    await user.click(button("Stop"));
    await hasRead(api, 3);
    await timersPass(SECOND);
    expect(await screen.findByText("Too many requests.")).toBeVisible();
    expect(screen.getByText(STILL)).toBeVisible();

    await timersPass(LOOKS_AGAIN - 1);
    await hasRead(api, 4);
    await timersPass(1);

    expect(await screen.findByText("Because of scattering.")).toBeVisible();
    await hasRead(api, 5);
  });

  it("isn't looked for again once the session has ended", async () => {
    const { api } = await lookedFor(lost, () =>
      problem(401, "This needs a session."),
    );
    await timersPass(LOOKS_AGAIN);
    await hasRead(api, 3);
    await timersPass(SECOND);
    expect(await screen.findByText(ENDED)).toBeVisible();

    await everythingThatHasItTry();
    await hasRead(api, 4);
  });

  it("is stopped at once by a Stop while the page keeps trying: the try under way gives way to it", async () => {
    const trying = later(beingWritten);
    const { api, user } = await lookedFor(
      lost,
      trying.answer,
      beingWritten,
      written(stopped(), "Echo: Why"),
    );
    api.on(CANCEL, () => json(200, stopped()));
    await timersPass(LOOKS_AGAIN);
    await hasRead(api, 3);
    await timersPass(SECOND);
    await hasRead(api, 4);

    await user.click(button("Stop"));

    expect(await screen.findByText(STOPPED)).toBeVisible();
    expect(screen.queryByText(/can't be reached/)).toBeNull();
    expect(api.to(CONVERSATION)[3]?.signal?.aborted).toBe(true);
    trying.release();
    await everythingThatHasItTry();
    await hasRead(api, 6);
    expect(screen.getByText(STOPPED)).toBeVisible();
    expect(screen.queryByText(STILL)).toBeNull();
    expect(api.to(CANCEL)).toHaveLength(1);
  });
});
