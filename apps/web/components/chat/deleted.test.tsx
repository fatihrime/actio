// A conversation that was deleted in another window while it is on this page (ADR 0022,
// revision "a conversation that is gone says so"): a read of it finds none, the page
// empties, and the very draw that empties it says why. A delete stops the answer that is
// being written first, so the page finds out from an answer that somebody else stopped,
// after which it asks the server, once. Driven as a person would, against the fake API
// (tests/fake-api.ts).
//
// That a conversation which is there still is shown as it was after that read is
// chat-app.test.tsx's, and what a press on a version meets there, versions.test.tsx's.
import { act, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { timersByHand, timersPass, SECOND } from "@/tests/clock";
import {
  answer,
  brokenAfter,
  conversation,
  fakeApi,
  json,
  later,
  listed,
  nothing,
  problem,
  question,
  refused,
  sentByHand,
  streamed,
  summary,
  turn,
} from "@/tests/fake-api";
import type { Answer, FakeApi } from "@/tests/fake-api";
import { ask, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const CONVERSATION = "GET /api/conversations/*";
const LIST = "GET /api/conversations";
const DELETE = "DELETE /api/conversations/*";

const AT = `/c/${RECORDED.conversation}`;
/** What was said in the stored conversation. */
const TYRE = "Which tyre fits?";
const INCHES = "One of 28 inches.";
/** What is asked there, and the recorded answer that was stopped (`stopped.sse`). */
const COUNT = "Count to a hundred.";
const COUNTED = "One, two, three";
/** Another question, and the recorded answer to it. */
const SKY = "Why is the sky blue?";
const ECHO = "Echo: Why is the sky blue?";

const GONE =
  "This conversation was deleted. A question asked here starts a new one.";
/** What the API says of a conversation it doesn't have. */
const NO_SUCH = "No such conversation.";
const STOPPED = "This answer was stopped before it was finished.";
const EMPTY = "What would you like to know?";
const TOO_SOON = "Too many messages in a short time.";
const TRYING =
  "Actio's server can't be reached. The page keeps trying, and goes on once it answers.";

const stored = () =>
  json(
    200,
    conversation(RECORDED.conversation, [
      question("q1", TYRE),
      answer("a1", INCHES, "q1"),
    ]),
  );
const missing = () => problem(404, NO_SUCH);
const tooSoon = () =>
  problem(429, `${TOO_SOON} Try again in 40 seconds.`, {
    limit: "turn_pace",
    retry_after: 40,
  });

/** The recorded question, whose answer another window asked for, being written. */
const beingWritten = () =>
  json(
    200,
    conversation(
      RECORDED.conversation,
      [question(RECORDED.question, COUNT)],
      turn({ status: "running", finish_reason: null, credits: null }),
    ),
  );

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

/** What each message on the page says, from the top. */
function onThePage(): string[] {
  return Array.from(
    document.querySelectorAll("article"),
    (message) => message.textContent,
  );
}

function says(words: string): boolean {
  return document.body.textContent.includes(words);
}

async function settled(): Promise<void> {
  await act(async () => {
    await new Promise((done) => {
      setTimeout(done, 20);
    });
  });
}

/** Wait until the page has read the conversation `count` times, and no more. */
async function hasRead(api: FakeApi, count: number): Promise<void> {
  await waitFor(() => {
    expect(api.to(CONVERSATION)).toHaveLength(count);
  });
  await settled();
  expect(api.to(CONVERSATION)).toHaveLength(count);
}

/** Wait until the page has emptied and says why, by that one notice, and nothing of the
 * conversation that was there. */
async function saidToBeGone(): Promise<void> {
  expect(await screen.findByText(GONE)).toBeVisible();
  await settled();
  expect(screen.getByText(EMPTY)).toBeVisible();
  expect(onThePage()).toEqual([]);
  expect(screen.getAllByRole("button", { name: "Dismiss" })).toHaveLength(1);
  expect(says(STOPPED)).toBe(false);
  expect(says(NO_SUCH)).toBe(false);
}

/** The stored conversation on the page, whose reads after the first are answered with
 * `reads`, and the requests for an answer with `turns`. With what each commit from there on
 * shows: the messages, and whether the page says that it was deleted. */
async function opened({
  turns,
  reads,
}: {
  turns: Answer[];
  reads: Answer[];
}): Promise<{
  api: FakeApi;
  user: UserEvent;
  commits: { messages: string[]; said: boolean }[];
}> {
  const api = fakeApi()
    .on(CONVERSATION, stored, ...reads)
    .on(TURNS, ...turns);
  const commits: { messages: string[]; said: boolean }[] = [];
  let watching = false;
  const user = open(AT, {
    onCommit: () => {
      if (watching) {
        commits.push({ messages: onThePage(), said: says(GONE) });
      }
    },
  });
  await screen.findByText(INCHES);
  await settled();
  watching = true;
  return { api, user, commits };
}

describe("a conversation deleted while its answer is read", () => {
  it("empties the page, and says so in the very draw that does, once the answer ends as one that somebody else stopped: the question is back in the box, and Dismiss puts the keyboard there", async () => {
    const reading = later(missing);
    const { api, user, commits } = await opened({
      turns: [() => streamed("stopped.sse")],
      reads: [reading.answer],
    });

    await ask(user, COUNT);

    // The stream says the same of an answer that was stopped and of one whose conversation
    // was deleted: the page asks.
    expect(await screen.findByText(STOPPED)).toBeVisible();
    await hasRead(api, 2);
    expect(onThePage()).toEqual([TYRE, INCHES, COUNT, COUNTED]);
    expect(says(GONE)).toBe(false);

    reading.release();

    await saidToBeGone();
    expect(screen.getByText(GONE).closest('[role="status"]')).not.toBeNull();
    for (const { messages, said } of commits) {
      expect(said).toBe(messages.length === 0);
    }
    expect(box()).toHaveValue(COUNT);

    await user.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(says(GONE)).toBe(false);
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue(COUNT);
    // Once: nothing is read again after it.
    await hasRead(api, 2);
  });

  it("says so of one that began on this page too, which it knows the server had by its answer", async () => {
    const api = fakeApi()
      .on(TURNS, () => streamed("stopped.sse"))
      .on(CONVERSATION, missing);
    const user = open();
    await screen.findByLabelText("Message");

    await ask(user, COUNT);

    await saidToBeGone();
    expect(box()).toHaveValue(COUNT);
    await hasRead(api, 1);
  });

  it("leaves the words written meanwhile in the box", async () => {
    const writing = sentByHand("stopped.sse");
    const { user } = await opened({
      turns: [writing.answer],
      reads: [missing],
    });
    await ask(user, COUNT);
    writing.send(5);
    await screen.findByText(COUNTED);
    await user.type(box(), "And backwards?");

    writing.end();

    await saidToBeGone();
    expect(box()).toHaveValue("And backwards?");
  });

  it("is a new conversation's from then on: a question asked there is its first", async () => {
    const { api, user } = await opened({
      turns: [
        () => streamed("stopped.sse"),
        () => streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
      ],
      reads: [missing],
    });
    await ask(user, COUNT);
    await saidToBeGone();
    await user.clear(box());

    await ask(user, SKY);

    expect(await screen.findByText(ECHO)).toBeVisible();
    expect(onThePage()).toEqual([SKY, ECHO]);
    expect(says(GONE)).toBe(false);
    expect(api.to(TURNS)[1]?.body).toMatchObject({
      message: { parts: [{ type: "text", text: SKY }] },
      parent_id: null,
    });
    await hasRead(api, 2);
  });

  it("is said of an answer that the page reads along with", async () => {
    const api = fakeApi()
      .on(CONVERSATION, beingWritten, missing)
      .on(STREAM, () => streamed("stopped.sse"));
    open(AT);

    await saidToBeGone();
    expect(box()).toHaveValue("");
    await hasRead(api, 2);
  });

  it("is said of an answer that the page only looks for", async () => {
    timersByHand();
    const api = fakeApi()
      .on(CONVERSATION, beingWritten, beingWritten, missing)
      .on(STREAM, () => problem(503, "This can't be done right now."));
    open(AT);
    expect(
      await screen.findByText(/An answer to this is still being written/),
    ).toBeVisible();
    await hasRead(api, 2);

    await timersPass(1500);

    await saidToBeGone();
    // It looks no more.
    await timersPass(60 * SECOND);
    await hasRead(api, 3);
  });

  it("is said in the place of what broke the page's own reading off", async () => {
    const { user } = await opened({
      turns: [() => brokenAfter("answer.sse", 5)],
      reads: [missing],
    });

    await ask(user, SKY);

    await saidToBeGone();
    expect(says("can't be reached")).toBe(false);
  });

  it("is said once a server answers, where none did at first, in the place of what the page said meanwhile", async () => {
    timersByHand();
    const { user } = await opened({
      turns: [() => brokenAfter("answer.sse", 5)],
      reads: [
        (): Response => {
          throw new TypeError("fetch failed");
        },
        missing,
      ],
    });
    await ask(user, SKY);
    expect(await screen.findByText(TRYING)).toBeVisible();

    await timersPass(SECOND);

    await saidToBeGone();
    expect(says(TRYING)).toBe(false);
  });
});

describe("a question asked into a conversation that is gone", () => {
  it("is answered with that, and not in the API's words for it, in the draw that empties the page, and is back in the box", async () => {
    const { api, user, commits } = await opened({
      turns: [missing],
      reads: [missing],
    });

    await ask(user, SKY);

    await saidToBeGone();
    expect(box()).toHaveValue(SKY);
    for (const { messages, said } of commits) {
      expect(said).toBe(messages.length === 0);
    }
    await hasRead(api, 2);
  });

  it("is told of a usage limit besides, where that is what refused it", async () => {
    const { user } = await opened({
      turns: [() => refused("limit_reached.json")],
      reads: [missing],
    });

    await ask(user, SKY);

    await saidToBeGone();
    expect(
      screen.getByText("You’ve reached your usage limit for this session."),
    ).toBeVisible();
  });

  it("is told so also as another answer to the only question of one that began on this page, whose answer has left the page by then", async () => {
    const api = fakeApi()
      .on(TURNS, () => streamed("answer.sse"), missing)
      .on(CONVERSATION, missing);
    const user = open();
    await ask(user, SKY);
    await screen.findByText(ECHO);

    await user.click(await screen.findByRole("button", { name: "Try again" }));

    await saidToBeGone();
    await hasRead(api, 1);
  });

  it("is told what refused it, and not once more that the conversation is gone, where the page has said so", async () => {
    const { user } = await opened({
      turns: [missing, tooSoon],
      reads: [missing],
    });
    await ask(user, SKY);
    await saidToBeGone();

    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText(TOO_SOON)).toBeVisible();
    await settled();
    expect(says(GONE)).toBe(false);
    expect(box()).toHaveValue(SKY);
  });
});

describe("a conversation that the server never had", () => {
  it.each([
    { what: "for too many messages", refuses: tooSoon, says: TOO_SOON },
    {
      what: "for a file it brought that is no longer kept",
      refuses: () =>
        problem(404, "No such document.", {
          document_id: "01900000-0000-7000-8000-0000000000d1",
        }),
      says: "A file of this question is no longer kept: a file waits an hour for its question. Take it off, and attach it again.",
    },
  ])(
    "isn't said to be deleted: a new chat's first question, refused $what",
    async ({ refuses, says: words }) => {
      const api = fakeApi().on(TURNS, refuses).on(CONVERSATION, missing);
      const user = open();
      await waitFor(() => {
        expect(api.to(LIST)).not.toHaveLength(0);
      });
      await settled();
      const listRead = api.to(LIST).length;

      await ask(user, SKY);

      expect(await screen.findByText(words)).toBeVisible();
      await settled();
      expect(says(GONE)).toBe(false);
      expect(box()).toHaveValue(SKY);
      expect(onThePage()).toEqual([]);
      // Nor is the list read for it, beyond the once that the end of every request for an
      // answer has it read: no conversation of the list is gone.
      expect(api.to(LIST)).toHaveLength(listRead + 1);
    },
  );
});

describe("a conversation deleted from this page's own list while its answer is read", () => {
  it("makes way for a new chat, which says nothing of it", async () => {
    const writing = sentByHand("stopped.sse");
    const { api, user } = await opened({
      turns: [writing.answer],
      // The read that follows the end of its answer, which the delete stopped first.
      reads: [missing],
    });
    api
      .on(LIST, () =>
        json(
          200,
          listed(
            api.to(DELETE).length === 0
              ? [summary(RECORDED.conversation, "Tyres")]
              : [],
          ),
        ),
      )
      .on(DELETE, () => {
        writing.end();
        return nothing();
      });
    await ask(user, COUNT);
    writing.send(5);
    await screen.findByText(COUNTED);
    const row = await screen.findByRole("button", { name: "Delete “Tyres”" });

    await user.click(row);
    await user.click(
      within(
        screen.getByRole("navigation", { name: "Conversations" }),
      ).getByRole("button", { name: "Delete" }),
    );

    await waitFor(() => {
      expect(window.location.pathname).toBe("/");
    });
    await settled();
    expect(screen.getByText(EMPTY)).toBeVisible();
    expect(says(GONE)).toBe(false);
    expect(box()).toHaveValue("");
  });
});
