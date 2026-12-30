// A refusal of a request for an answer, of which the server kept nothing, is said in the
// very draw that shows the conversation as read after it (ADR 0021, revision of
// 2026-12-30): the notice, the question's words back in the box and its message gone are
// one commit, however long the read takes. Before, the notice stood beside the question as
// a message and an empty box until the read was in. And what is said where that draw
// doesn't come. Driven as a person would, against the fake API (tests/fake-api.ts), whose
// read of the conversation is held.
//
// What a refusal says, and how its wait counts down, is refused-for-now.test.tsx's and
// components/usage/usage.test.tsx's; the files that come back with a question are
// attached.test.tsx's.
import { act, screen, waitFor } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { clockAt, SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  answer,
  conversation,
  fakeApi,
  json,
  later,
  models,
  problem,
  question,
  refused,
  streamed,
} from "@/tests/fake-api";
import type { Answer, FakeApi } from "@/tests/fake-api";
import { ask, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";
const MODELS = "GET /api/models";

const AT = `/c/${RECORDED.conversation}`;
/** What was said in the stored conversation. */
const TYRE = "Which tyre fits?";
const INCHES = "One of 28 inches.";
/** What is asked there, and the recorded answer. */
const SKY = "Why is the sky blue?";
const ECHO = "Echo: Why is the sky blue?";

const FOR_NOW = "Qwen 3.5 4B can’t take this message right now.";
const LIMIT = "You’ve reached your usage limit for this session.";
const TOO_SOON = "Too many messages in a short time.";
const AT_ONCE =
  "2 answers are already being written for you, as many as your plan allows at once. Wait for one to finish, or stop one.";
const NOT_NOW = "This can't be done right now. Try again in a moment.";
/** What the page says while it keeps trying to read the conversation. */
const TRYING =
  "Actio's server can't be reached. The page keeps trying, and goes on once it answers.";
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";

/** Every kind of refusal of which the server keeps nothing, and what the page says of it
 * first. Their waits, for those that have one, are a minute. */
const REFUSALS: { what: string; refuses: Answer; says: string }[] = [
  {
    what: "a refusal for now",
    refuses: () => refused("no_budget.json"),
    says: FOR_NOW,
  },
  {
    what: "a usage limit",
    refuses: () => refused("limit_reached.json", { retry_after: 60 }),
    says: LIMIT,
  },
  {
    what: "too many answers at once",
    refuses: () => problem(429, AT_ONCE, { at_once: 2 }),
    says: AT_ONCE,
  },
  {
    what: "too many messages",
    refuses: () =>
      problem(429, `${TOO_SOON} Try again in 60 seconds.`, {
        limit: "turn_pace",
        retry_after: 60,
      }),
    says: TOO_SOON,
  },
  {
    what: "something the server needs that is away",
    refuses: () => problem(503, NOT_NOW),
    says: NOT_NOW,
  },
];
/** Those of them that a test asks alone: one that is its question's own problem, and one
 * that is the session's. */
const [OWN, SESSIONS] = REFUSALS as [
  (typeof REFUSALS)[number],
  (typeof REFUSALS)[number],
];

const stored = () =>
  json(
    200,
    conversation(RECORDED.conversation, [
      question("q1", TYRE),
      answer("a1", INCHES, "q1"),
    ]),
  );

/** No server answers. */
const lost = (): Response => {
  throw new TypeError("Failed to fetch");
};

function box(): HTMLTextAreaElement {
  return screen.getByLabelText<HTMLTextAreaElement>("Message");
}

function button(name: string): HTMLElement {
  return screen.getByRole("button", { name });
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

/** Why a question can't be sent, as Send says it: nothing too while Stop stands there. */
function blocked(): string | null {
  return (
    screen.queryByRole("button", { name: "Send" })?.getAttribute("title") ??
    null
  );
}

/** Give the page a turn with what has arrived: whatever it does with it, it has done. */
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

/** The stored conversation on the page, where the page's requests for an answer are
 * answered with `turns`, one after another, and its reads after the first with `reads`.
 * `look` is asked at each commit from there on, and what it found, each time. */
async function opened<Found>({
  turns,
  reads,
  look,
}: {
  turns: Answer[];
  reads: Answer[];
  look?: () => Found;
}): Promise<{ api: FakeApi; user: UserEvent; commits: Found[] }> {
  const api = fakeApi()
    .on(CONVERSATION, stored, ...reads)
    .on(TURNS, ...turns);
  const commits: Found[] = [];
  let watching = false;
  const user = open(AT, {
    onCommit: () => {
      if (watching && look !== undefined) {
        commits.push(look());
      }
    },
  });
  await screen.findByText(INCHES);
  await settled();
  watching = true;
  return { api, user, commits };
}

/** The commits from the first that `begun` is true of. */
function from<Found>(commits: Found[], begun: (at: Found) => boolean): Found[] {
  const first = commits.findIndex(begun);
  expect(first).toBeGreaterThan(-1);
  return commits.slice(first);
}

describe("a refusal is said in the draw that shows the conversation as read after it", () => {
  it.each(REFUSALS)(
    "of a question, whose words are in the box and whose message is gone by then: $what",
    async ({ refuses, says: words }) => {
      const reading = later(stored);
      const { api, user, commits } = await opened({
        turns: [refuses],
        reads: [reading.answer],
        look: () => ({
          said: says(words),
          asked: onThePage().includes(SKY),
          box: box().value,
          limited: blocked() !== null,
        }),
      });

      await ask(user, SKY);
      await hasRead(api, 2);

      // The server has refused it, and the page is still to read what that left.
      expect(says(words)).toBe(false);
      expect(screen.queryByRole("timer")).toBeNull();
      expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
      expect(blocked()).toBeNull();
      expect(onThePage()).toEqual([TYRE, INCHES, SKY]);
      expect(box()).toHaveValue("");

      reading.release();

      expect(await screen.findByText(words)).toBeVisible();
      await settled();
      expect(onThePage()).toEqual([TYRE, INCHES]);
      // Of a usage limit, Send is blocked with it.
      const limited = words === LIMIT;
      for (const at of from(commits, ({ asked }) => asked)) {
        expect(at).toEqual(
          at.said
            ? { said: true, asked: false, box: SKY, limited }
            : { said: false, asked: true, box: "", limited: false },
        );
      }
      expect(commits.at(-1)?.said).toBe(true);
    },
  );

  it.each(REFUSALS)(
    "of “Try again”, whose answer is back by then: $what",
    async ({ refuses, says: words }) => {
      const reading = later(stored);
      const { api, user, commits } = await opened({
        turns: [refuses],
        reads: [reading.answer],
        look: () => ({
          said: says(words),
          answered: onThePage().includes(INCHES),
        }),
      });

      await user.click(
        await screen.findByRole("button", { name: "Try again" }),
      );
      await hasRead(api, 2);

      expect(says(words)).toBe(false);
      expect(blocked()).toBeNull();
      expect(onThePage()).toEqual([TYRE]);

      reading.release();

      expect(await screen.findByText(words)).toBeVisible();
      await settled();
      expect(onThePage()).toEqual([TYRE, INCHES]);
      for (const at of from(commits, ({ answered }) => !answered)) {
        expect(at.said).toBe(at.answered);
      }
      expect(commits.at(-1)?.said).toBe(true);
    },
  );

  it.each(REFUSALS)(
    "of an edit, whose question is back by then, and the box an edit of it again: $what",
    async ({ refuses, says: words }) => {
      const reading = later(stored);
      const { api, user, commits } = await opened({
        turns: [refuses],
        reads: [reading.answer],
        look: () => ({
          said: says(words),
          messages: onThePage(),
          box: box().value,
          editing: screen.queryByRole("button", { name: "Cancel the edit" })
            ? "an edit"
            : "no edit",
        }),
      });
      await user.click(button("Edit this question"));
      await user.clear(box());
      await user.type(box(), SKY);

      await user.click(button("Send"));
      await hasRead(api, 2);

      expect(says(words)).toBe(false);
      expect(onThePage()).toEqual([SKY]);

      reading.release();

      expect(await screen.findByText(words)).toBeVisible();
      await settled();
      for (const at of from(commits, ({ messages }) =>
        messages.includes(SKY),
      )) {
        expect(at).toEqual(
          at.said
            ? {
                said: true,
                messages: [TYRE, INCHES],
                box: SKY,
                editing: "an edit",
              }
            : { said: false, messages: [SKY], box: "", editing: "no edit" },
        );
      }
      expect(commits.at(-1)?.said).toBe(true);
    },
  );

  it.each(REFUSALS)(
    "of a question that Stop was pressed for while its request was on its way: $what",
    async ({ refuses, says: words }) => {
      const refusing = later(refuses);
      const reading = later(stored);
      const { api, user, commits } = await opened({
        turns: [refusing.answer],
        reads: [reading.answer],
        look: () => ({
          said: says(words),
          asked: onThePage().includes(SKY),
          box: box().value,
        }),
      });
      await ask(user, SKY);
      await user.click(await screen.findByRole("button", { name: "Stop" }));
      await screen.findByText("Stopping…");

      refusing.release();
      await hasRead(api, 2);

      expect(says(words)).toBe(false);
      expect(onThePage()).toEqual([TYRE, INCHES, SKY]);

      reading.release();

      expect(await screen.findByText(words)).toBeVisible();
      await settled();
      for (const at of from(commits, ({ asked }) => asked)) {
        expect(at).toEqual(
          at.said
            ? { said: true, asked: false, box: SKY }
            : { said: false, asked: true, box: "" },
        );
      }
      expect(commits.at(-1)?.said).toBe(true);
    },
  );
});

describe("a wait is counted from the moment its refusal arrived, and not from the draw", () => {
  // Each asks for a minute.
  const WAITS = REFUSALS.filter(({ says: words }) =>
    [FOR_NOW, LIMIT, TOO_SOON].includes(words),
  );

  it.each(WAITS)(
    "the time the read took is off it: $what",
    async ({ refuses, says: words }) => {
      const clock = clockAt();
      const reading = later(stored);
      const { api, user } = await opened({
        turns: [refuses],
        reads: [reading.answer],
      });
      await ask(user, SKY);
      await hasRead(api, 2);

      clock.advance(7 * SECOND);
      reading.release();

      await screen.findByText(words);
      expect(screen.getByRole("timer")).toHaveTextContent(/^in 53 seconds$/);
    },
  );

  it.each(WAITS)(
    "and one that is over by the time the read is in is said no more: the question is in the box, and can be sent: $what",
    async ({ refuses, says: words }) => {
      const clock = clockAt();
      const reading = later(stored);
      const { api, user, commits } = await opened({
        turns: [refuses, () => streamed("answer.sse")],
        reads: [reading.answer],
        look: () => says(words) || says("Try again in"),
      });
      await ask(user, SKY);
      await hasRead(api, 2);

      clock.advance(61 * SECOND);
      reading.release();

      await waitFor(() => {
        expect(box()).toHaveValue(SKY);
      });
      await settled();
      expect(commits).not.toContain(true);
      expect(blocked()).toBeNull();
      await user.click(button("Send"));
      expect(await screen.findByText(ECHO)).toBeVisible();
    },
  );
});

describe("a refusal whose read shows nothing", () => {
  it("is let go where that read finds no server, which is what the page says, but for a usage limit, which is told all the same", async () => {
    timersByHand();
    const { api, user } = await opened({
      turns: [SESSIONS.refuses],
      reads: [lost, stored],
    });

    await ask(user, SKY);

    expect(await screen.findByText(TRYING)).toBeVisible();
    expect(screen.getByText(LIMIT)).toBeVisible();
    expect(blocked()).toBe("You’ve reached your usage limit.");

    // Once a server answers, the limit stands, and the question is back in the box.
    await timersPass(SECOND);
    await hasRead(api, 3);
    expect(screen.queryByText(TRYING)).toBeNull();
    expect(screen.getByText(LIMIT)).toBeVisible();
    expect(box()).toHaveValue(SKY);
  });

  it("isn't said once a server answers after all, where it was its question's own problem", async () => {
    timersByHand();
    const { api, user, commits } = await opened({
      turns: [OWN.refuses],
      reads: [lost, stored],
      look: () => says(OWN.says),
    });

    await ask(user, SKY);

    expect(await screen.findByText(TRYING)).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Dismiss" })).toHaveLength(1);
    await timersPass(SECOND);
    await hasRead(api, 3);
    expect(box()).toHaveValue(SKY);
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(commits).not.toContain(true);
  });

  it.each([
    { what: OWN.what, refusal: OWN, limited: false },
    { what: SESSIONS.what, refusal: SESSIONS, limited: true },
  ])(
    "gives way to that read's own refusal, but for a usage limit: $what",
    async ({ refusal, limited }) => {
      const { user } = await opened({
        turns: [refusal.refuses],
        reads: [() => problem(429, "Too many requests.")],
      });

      await ask(user, SKY);

      expect(await screen.findByText("Too many requests.")).toBeVisible();
      await settled();
      expect(says(refusal.says)).toBe(limited);
      expect(screen.getAllByRole("button", { name: "Dismiss" })).toHaveLength(
        1,
      );
    },
  );

  it.each([
    { what: OWN.what, refusal: OWN, limited: false },
    { what: SESSIONS.what, refusal: SESSIONS, limited: true },
  ])(
    "is let go where the reader sent another question since, but for a usage limit, and the late read changes nothing: $what",
    async ({ refusal, limited }) => {
      const reading = later(stored);
      const { api, user } = await opened({
        turns: [refusal.refuses, () => streamed("answer.sse")],
        reads: [reading.answer],
      });
      await ask(user, SKY);
      await hasRead(api, 2);

      await ask(user, "And at night?");

      expect(await screen.findByText(ECHO)).toBeVisible();
      expect(says(refusal.says)).toBe(limited);

      reading.release();
      await settled();

      expect(says(refusal.says)).toBe(limited);
      // In the place of the one that stood there without an answer.
      expect(onThePage()).toEqual([TYRE, INCHES, "And at night?", ECHO]);
      expect(box()).toHaveValue("");
      expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    },
  );
});

describe("a refusal whose conversation has left the page", () => {
  it.each([
    { what: OWN.what, refusal: OWN, limited: false },
    { what: SESSIONS.what, refusal: SESSIONS, limited: true },
  ])(
    "before the read after it was in is said nowhere, but for a usage limit, which is told at once: $what",
    async ({ refusal, limited }) => {
      const reading = later(stored);
      const { api, user } = await opened({
        turns: [refusal.refuses],
        reads: [reading.answer],
      });
      await ask(user, SKY);
      await hasRead(api, 2);

      await user.click(button("New chat"));

      await screen.findByText("What would you like to know?");
      expect(says(refusal.says)).toBe(limited);

      reading.release();
      await settled();

      expect(says(refusal.says)).toBe(limited);
      expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    },
  );

  it.each([
    { what: OWN.what, refusal: OWN, limited: false },
    { what: SESSIONS.what, refusal: SESSIONS, limited: true },
  ])(
    "before it came, which no read follows, is said nowhere either, but for a usage limit: $what",
    async ({ refusal, limited }) => {
      const refusing = later(refusal.refuses);
      const { api, user } = await opened({
        turns: [refusing.answer],
        reads: [],
      });
      await ask(user, SKY);
      await user.click(button("New chat"));
      await screen.findByText("What would you like to know?");

      refusing.release();

      if (limited) {
        expect(await screen.findByText(refusal.says)).toBeVisible();
      }
      await settled();
      expect(says(refusal.says)).toBe(limited);
      expect(api.to(CONVERSATION)).toHaveLength(1);
    },
  );
});

describe("what is known at once", () => {
  it.each([
    { what: "no answer at all", fails: lost, says: UNREACHABLE },
    {
      what: "a fault of the server's own",
      fails: () => problem(500, "Something went wrong."),
      says: "Something went wrong.",
    },
    {
      what: "the proxy's answer in the server's place",
      fails: () => problem(502, "The server isn't answering right now."),
      says: "The server isn't answering right now.",
    },
  ])(
    "is said at once, beside the question, which the server may have: $what",
    async ({ fails, says: words }) => {
      const reading = later(stored);
      const { api, user } = await opened({
        turns: [fails],
        reads: [reading.answer],
      });

      await ask(user, SKY);
      await hasRead(api, 2);

      expect(screen.getByText(words)).toBeVisible();
      expect(onThePage()).toEqual([TYRE, INCHES, SKY]);

      reading.release();

      await waitFor(() => {
        expect(box()).toHaveValue(SKY);
      });
      expect(screen.getByText(words)).toBeVisible();
    },
  );

  it("has the models read again before the conversation is, where the refusal is that the model can't answer", async () => {
    const reading = later(stored);
    const { api, user } = await opened({
      turns: [
        () =>
          problem(503, "This model's server can't be reached.", {
            model: "standard",
            model_status: "unreachable",
          }),
      ],
      reads: [reading.answer],
    });
    api.on(
      MODELS,
      () => json(200, models()),
      () => json(200, models({ status: "unreachable" })),
    );

    await ask(user, SKY);
    await hasRead(api, 2);

    expect(api.to(MODELS)).toHaveLength(2);
    expect(
      await screen.findByText("Qwen 3.5 4B can't be reached."),
    ).toBeVisible();
    expect(says("This model's server can't be reached.")).toBe(false);

    reading.release();

    expect(
      await screen.findByText("This model's server can't be reached."),
    ).toBeVisible();
    expect(box()).toHaveValue(SKY);
  });
});
