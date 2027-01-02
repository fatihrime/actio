// A long stored conversation comes onto the page newest first: its newest messages at
// once, and its older ones behind them, in steps going back (ADR 0015, revision "a
// long conversation opens newest first"). Each step is drawn out of sight, as a
// transition, and shown, a step at a time, only while the reader is still. The page
// goes on meanwhile, and nothing on it is drawn again for it. Another branch of a
// conversation that is open already comes in by the same steps, below the message it
// begins at (ADR 0091, revision "a branch that comes onto the page comes in steps").
//
// The code that draws markdown is a stand-in here, which notes each text it drew once
// React has put it on the page, in order, with whether it was arriving: what React
// drew, and in which order, is certain from that, where a look at the page between
// two steps could only hope to catch one. A drawing React began and threw away is not
// noted. For one older answer the stand-in can wait for a promise the test keeps
// (`use`): the step that holds that answer can't land until then, so the older
// messages are held back for certain. The page holds that code for as long as it is
// open, so each test opens the app from modules loaded anew, as as-written.test.tsx
// does. So does the place where a reader left each conversation, which a conversation
// opens at when they come back to it: the tests of that lay the page out with sizes
// they make up (`layOut`).
import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { Fragment, use, useLayoutEffect } from "react";
import { beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import type { StoredMessage, Turn } from "@/lib/api/client";
import type * as Places from "@/lib/chat/places";
import { clockAt } from "@/tests/clock";
import {
  account,
  amongVersions,
  answer,
  conversation,
  fakeApi,
  GUEST,
  heldAfter,
  json,
  later,
  nothing,
  problem,
  question,
  sentByHand,
  streamed,
  turn,
} from "@/tests/fake-api";
import type { Call, FakeApi } from "@/tests/fake-api";
import { RECORDED } from "@/tests/recorded";

import { STILL_AFTER_MS } from "./follow";

const CONVERSATION = "GET /api/conversations/*";
const BRANCH = "PUT /api/conversations/*/branch";
const TURNS = "POST /api/conversations/*/turns";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const SIGN_UP = "POST /api/account";

/** How a test asks a question: `ask` of the app's modules loaded anew. */
type Ask = (user: UserEvent, text: string) => Promise<void>;

/** The question each test asks, and its recorded answer (`answer.sse`). */
const ASKED = "Why is the sky blue?";
const ECHO = "Echo: Why is the sky blue?";

const drawing: {
  /** How many times the page fetched the code that draws markdown. */
  fetched: number;
  /** Each text the stand-in drew, once it was on the page, and whether it was
   * arriving then. */
  drawn: { text: string; writing: boolean }[];
  /** The text whose drawing waits, and what it waits for. */
  waits: { text: string; until: Promise<void> } | null;
} = { fetched: 0, drawn: [], waits: null };

/** Stands in for `./markdown`: shows the text as it is, and notes it each time React
 * has put a drawing of it on the page. A text of several paragraphs is drawn as
 * markdown is, a block for each inside one element, with what was between them in
 * between, so that its whole text is still the text. */
function StandIn({
  text,
  writing,
  className,
}: {
  text: string;
  writing: boolean;
  className?: string;
}) {
  if (drawing.waits?.text === text) {
    use(drawing.waits.until);
  }
  useLayoutEffect(() => {
    drawing.drawn.push({ text, writing });
  });
  const paragraphs = text.split("\n\n");
  return paragraphs.length === 1 ? (
    <p className={className}>{text}</p>
  ) : (
    <div className={className}>
      {paragraphs.map((paragraph, index) => (
        <Fragment key={index}>
          {index > 0 && "\n\n"}
          <p>{paragraph}</p>
        </Fragment>
      ))}
    </div>
  );
}

/** The texts the stand-in drew, in order. */
function drawnTexts(): string[] {
  return drawing.drawn.map(({ text }) => text);
}

/** The stored answers the stand-in drew, in order, as often as it drew each. */
function drawnAnswers(): string[] {
  return drawnTexts().filter((text) => text.startsWith("Answer "));
}

/** From now on, every module is loaded anew by the next import, as on a page that was
 * just opened, with the stand-in for the code that draws markdown. */
function aPageJustOpened(): void {
  drawing.fetched = 0;
  drawing.drawn = [];
  vi.resetModules();
  vi.doMock("./markdown", () => {
    drawing.fetched += 1;
    return { default: StandIn };
  });
}

/** Every listener the page puts on anything, from each test's start on: what was
 * listened for, and by what (`thePageListens`). */
let listeners: ReturnType<typeof noteListeners>;

function noteListeners() {
  return vi.spyOn(EventTarget.prototype, "addEventListener");
}

beforeEach(() => {
  drawing.waits = null;
  aPageJustOpened();
  listeners = noteListeners();
});

/** Keep the stand-in from drawing `text` until the test calls what this returns. A
 * test that doesn't call it leaves it waiting: its page is gone after the test. */
function holdDrawing(text: string): () => void {
  let arrive: () => void = () => undefined;
  const until = new Promise<void>((resolve) => {
    arrive = resolve;
  });
  drawing.waits = { text, until };
  onTestFinished(() => {
    arrive();
  });
  return arrive;
}

/** A stored conversation of `count` exchanges: "Question 0", "Answer 0", and so on,
 * each following the one before. */
function exchanges(count: number): StoredMessage[] {
  return Array.from({ length: count }, (_, index) => [
    question(
      `q${String(index)}`,
      `Question ${String(index)}`,
      index === 0 ? null : `a${String(index - 1)}`,
    ),
    answer(`a${String(index)}`, `Answer ${String(index)}`, `q${String(index)}`),
  ]).flat();
}

/** The answers "Answer `from`" up to, and without, "Answer `to`". */
function answers(from: number, to: number): string[] {
  return Array.from(
    { length: to - from },
    (_, index) => `Answer ${String(from + index)}`,
  );
}

/** What each of `messages` says. */
function textsOf(messages: StoredMessage[]): string[] {
  return messages.map((message) =>
    message.parts.map((part) => ("text" in part ? part.text : "")).join(""),
  );
}

/** What each message on the page says, from the top. */
function onThePage(): string[] {
  return screen.queryAllByRole("article").map((message) => message.textContent);
}

function log(): HTMLElement {
  return screen.getByRole("log", { name: "Conversation" });
}

/** Wait until the page listens for its reader's scrolling. A conversation is on the
 * page a moment before the effect that listens has run (`useFollow`), and a test goes
 * on as soon as it sees the messages: a wheel turned in that moment, which no reader's
 * hand is fast enough for, was heard by nobody. The page then took its reader for
 * still and showed the older messages, and the test failed for it: three times in a
 * full run of the suites on a busy machine, in two tests of this file, and once in
 * thirty repeats inside the whole suite on a machine kept busy on purpose, where the
 * hook was made to say when it listened. */
async function thePageListens(): Promise<void> {
  const scrolling = log().parentElement;
  await waitFor(() => {
    expect(
      listeners.mock.calls.some(
        ([type], call) =>
          type === "wheel" && listeners.mock.contexts[call] === scrolling,
      ),
    ).toBe(true);
  });
}

/** From now on, note the first message on the page each time the page shows more. */
function watchShowing(): string[] {
  const firsts: string[] = [];
  const observer = new MutationObserver(() => {
    const first = onThePage()[0];
    if (first !== undefined && firsts.at(-1) !== first) {
      firsts.push(first);
    }
  });
  observer.observe(document.body, {
    subtree: true,
    attributes: true,
    attributeFilter: ["hidden"],
  });
  onTestFinished(() => {
    observer.disconnect();
  });
  return firsts;
}

/** What the page posted to start its first turn. */
function posted(api: FakeApi): {
  message?: { id: string };
  parent_id?: string;
} {
  const call: Call | undefined = api.to(TURNS)[0];
  expect(call, "no turn was requested").toBeDefined();
  return call?.body as { message?: { id: string }; parent_id?: string };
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

/** Open the conversation of `messages` by its address, as a page that has just been
 * loaded. The API answers with it once the page has had the code that draws markdown,
 * and a moment for the rest of what it asks for when it starts: so nothing else
 * arrives while the conversation comes onto the page. Where it ends with a question, the
 * last turn that tried to answer that is `unanswered`. Later readings of it get
 * `afterwards`. */
async function openStored(
  api: FakeApi,
  messages: StoredMessage[],
  {
    strict = false,
    suspense = false,
    unanswered = null,
    afterwards = [],
  }: {
    strict?: boolean;
    suspense?: boolean;
    unanswered?: Turn | null;
    afterwards?: Parameters<FakeApi["on"]>[1][];
  } = {},
) {
  const reading = later(() =>
    json(200, conversation(RECORDED.conversation, messages, unanswered)),
  );
  api.on(CONVERSATION, reading.answer, ...afterwards);
  const page = await import("@/tests/open");
  const user = page.open(`/c/${RECORDED.conversation}`, { strict, suspense });
  await waitFor(() => {
    // Twice under StrictMode, which runs the effect that asks twice.
    expect(api.to(CONVERSATION).length).toBeGreaterThan(0);
    expect(drawing.fetched).toBe(1);
  });
  await act(async () => {
    await vi.dynamicImportSettled();
  });
  await afterAMoment();
  reading.release();
  return { ...page, user };
}

describe("a long stored conversation", () => {
  it.each([
    { how: "", strict: false },
    // React runs the effect that takes a step twice there: still one step.
    { how: " under React's StrictMode", strict: true },
  ])(
    "comes onto the page newest first, and its older messages behind, in steps going back$how",
    async ({ strict }) => {
      const messages = exchanges(25); // 50 messages
      await openStored(fakeApi(), messages, { strict });

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      // The answers each step drew, in the order React first drew them: the newest
      // 10 messages, then the 20 before them, then the first 20.
      expect([...new Set(drawnTexts())]).toEqual([
        ...answers(20, 25),
        ...answers(10, 20),
        ...answers(0, 10),
      ]);
    },
  );

  it.each([
    { count: 25, said: ["off", null] },
    { count: 6, said: ["off", null] }, // two messages held back
    { count: 5, said: [null] }, // ten messages: whole at once
  ])(
    "has a screen reader say nothing of its older messages, from the moment it is on the page: $count exchanges",
    async ({ count, said }) => {
      // The log is a live region: what is added to it is said. Each value its
      // `aria-live` has had: the one it came onto the page with, which React gave it
      // before it put it there, then the one before each change, then its last.
      const before: (string | null)[] = [];
      let shown: Element | null = null;
      const observer = new MutationObserver((records) => {
        for (const record of records) {
          if (record.type === "attributes" && record.target === shown) {
            before.push(record.oldValue);
          }
          for (const node of record.addedNodes) {
            const found =
              node instanceof Element
                ? node.matches('[role="log"]')
                  ? node
                  : node.querySelector('[role="log"]')
                : null;
            if (found !== null) {
              shown = found;
            }
          }
        }
      });
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["aria-live"],
        attributeOldValue: true,
      });
      onTestFinished(() => {
        observer.disconnect();
      });
      const messages = exchanges(count);

      await openStored(fakeApi(), messages);

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      await afterAMoment();
      expect([...before, log().getAttribute("aria-live")]).toEqual(said);
    },
  );

  it.each([
    {
      how: "a wheel turned",
      scrolls: () => {
        fireEvent.wheel(log().parentElement ?? log(), { deltaY: -100 });
      },
    },
    {
      how: "a key that scrolls",
      scrolls: () => {
        fireEvent.keyDown(document.body, { key: "PageUp" });
      },
    },
  ])(
    "keeps its older messages out of sight while the reader scrolls ($how), and shows them a step at a time once they are still",
    async ({ scrolls }) => {
      // The clock stands still: a reader who scrolled is never still until it moves.
      const clock = clockAt();
      const messages = exchanges(25);
      const newest = textsOf(messages.slice(40));
      // Nothing older is drawn before the reader has scrolled.
      const arrive = holdDrawing("Answer 10");
      await openStored(fakeApi(), messages);
      await waitFor(() => {
        expect(onThePage()).toEqual(newest);
      });
      await thePageListens();

      scrolls();
      arrive();

      // All of it is drawn, and none of it is shown, however long they scroll: what is
      // hidden isn't found by its role.
      await waitFor(() => {
        expect(drawnAnswers()).toHaveLength(25);
      });
      await act(
        () =>
          new Promise<void>((resolve) => {
            setTimeout(resolve, 4 * STILL_AFTER_MS);
          }),
      );
      expect(onThePage()).toEqual(newest);
      expect(log()).toHaveAttribute("aria-live", "off");
      const shownFrom = watchShowing();

      clock.advance(STILL_AFTER_MS);

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      // A step at a time, the newest first: the 20 messages before the newest, then
      // the first 20.
      expect(shownFrom).toEqual(["Question 10", "Question 0"]);
      // Drawn once each, showing them included.
      expect(new Set(drawnAnswers())).toEqual(new Set(answers(0, 25)));
      expect(drawnAnswers()).toHaveLength(25);
      expect(log()).not.toHaveAttribute("aria-live");
    },
  );

  it("draws each answer once, and none again for showing it, typing, a question and its answer", async () => {
    const messages = exchanges(25);
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const { ask, user } = await openStored(api, messages);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await afterAMoment();

    // All shown by now, and each drawn once.
    expect(drawnAnswers()).toHaveLength(25);
    expect(new Set(drawnAnswers())).toEqual(new Set(answers(0, 25)));

    await ask(user, ASKED);

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Send" });
    expect(drawnAnswers()).toHaveLength(25);
  });

  it.each<{
    how: string;
    last: StoredMessage;
    asks: (user: UserEvent, ask: Ask) => Promise<void>;
    left: number;
    came: number;
  }>([
    {
      how: "the answer to a question asked",
      // The conversation's last answer is whole.
      last: answer("a24", "Answer 24", "q24"),
      asks: async (user, ask) => {
        await ask(user, ASKED);
      },
      // The newest 10 stay, and the question and its answer come after them.
      left: 10,
      came: 2,
    },
    {
      how: "an answer tried again",
      // Its last answer was stopped. Tried again, the new one takes its place, among
      // the messages the conversation came with.
      last: answer(
        "a24",
        "Answer 24",
        "q24",
        turn({ status: "stopped", finish_reason: null }),
      ),
      asks: async (user) => {
        await user.click(screen.getByRole("button", { name: "Try again" }));
      },
      left: 9,
      came: 1,
    },
  ])(
    "draws $how, while its older messages aren't all shown, as arriving",
    async ({ last, asks, left, came }) => {
      // The reader scrolls, and the clock stands still: nothing older is shown.
      clockAt();
      const messages = [...exchanges(25).slice(0, -1), last];
      const newest = textsOf(messages.slice(40));
      // Nothing older is drawn before the reader has scrolled. All of it is drawn
      // before anything is typed or pressed: a drawing that waits while React answers
      // an event inside the test's `act` is left there, and the page stands still.
      const arrive = holdDrawing("Answer 10");
      // The answer's first words, and then nothing more while the test looks.
      const api = fakeApi().on(TURNS, heldAfter("answer.sse", 5));
      const { ask, user } = await openStored(api, messages);
      await waitFor(() => {
        expect(onThePage()).toEqual(newest);
      });
      await thePageListens();
      fireEvent.wheel(log().parentElement ?? log(), { deltaY: -100 });
      arrive();
      await waitFor(() => {
        expect(drawnAnswers()).toHaveLength(25);
      });

      await asks(user, ask);

      expect(await screen.findByText(/^Echo: Why/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
      // The newest that were shown, then what came: none older.
      expect(onThePage().slice(0, left)).toEqual(newest.slice(0, left));
      expect(onThePage()).toHaveLength(left + came);
      const arriving = drawing.drawn.filter(({ text }) =>
        text.startsWith("Echo: "),
      );
      expect(arriving).not.toEqual([]);
      expect(arriving.filter(({ writing }) => !writing)).toEqual([]);

      // Another conversation ends the reading while the page is still there.
      await user.click(screen.getByRole("button", { name: "New chat" }));
      expect(
        await screen.findByText("What would you like to know?"),
      ).toBeInTheDocument();
    },
  );

  it("takes a question while its older messages are held back, and still brings them all", async () => {
    const messages = exchanges(25);
    const newest = textsOf(messages.slice(40));
    // An answer of the first step back: that step can't land until it is drawn.
    const arrive = holdDrawing("Answer 10");
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const { ask, user, SUSPENDED } = await openStored(api, messages, {
      suspense: true,
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(newest);
    });
    await afterAMoment();
    // Held back, and the page as it was: a step that waits is a transition, which
    // leaves the page alone. Any other update that waited would have put the
    // boundary's fallback in its place.
    expect(onThePage()).toEqual(newest);
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
    expect(log()).toHaveAttribute("aria-live", "off");

    await ask(user, ASKED);

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Send" });
    // It follows the conversation's last message, whether or not all are drawn.
    expect(posted(api).parent_id).toBe("a24");
    expect(onThePage()).toEqual([...newest, ASKED, ECHO]);
    expect(log()).toHaveAttribute("aria-live", "off");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();

    arrive();

    await waitFor(() => {
      expect(onThePage()).toEqual([...textsOf(messages), ASKED, ECHO]);
    });
    expect(log()).not.toHaveAttribute("aria-live");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
  });

  it("is shown whole when it is read again while its older messages are held back", async () => {
    const messages = exchanges(25);
    const newest = textsOf(messages.slice(40));
    const arrive = holdDrawing("Answer 10");
    const api = fakeApi().on(TURNS, () => streamed("model_unavailable.sse"));
    const { ask, user, SUSPENDED } = await openStored(api, messages, {
      suspense: true,
      // The model failed, so the page reads the conversation again: it holds the
      // question now, and the turn that failed to answer it. Here the conversation
      // says something else of that turn than its stream did, which a server never
      // would: the answer the page held for the failed turn had nothing in it and
      // isn't drawn, so nothing else on the page tells what was read again from
      // what the stream left.
      afterwards: [
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [
                ...messages,
                question(posted(api).message?.id ?? "", ASKED, "a24"),
              ],
              turn({ status: "failed", error: "model_missing" }),
            ),
          ),
      ],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(newest);
    });

    await ask(user, ASKED);

    // As the server has it, still from the same message on.
    expect(
      await screen.findByText("The model isn't on its server."),
    ).toBeInTheDocument();
    expect(onThePage()).toEqual([...newest, ASKED]);
    expect(api.to(CONVERSATION)).toHaveLength(2);
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();

    arrive();

    await waitFor(() => {
      expect(onThePage()).toEqual([...textsOf(messages), ASKED]);
    });
    expect(log()).not.toHaveAttribute("aria-live");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
  });

  it("holds nothing back once it is gone when it is read again", async () => {
    const messages = exchanges(25);
    // Never drawn: it is gone before its step could land.
    holdDrawing("Answer 10");
    const api = fakeApi().on(
      TURNS,
      () => streamed("model_unavailable.sse"),
      () => streamed("answer.sse"),
    );
    const { ask, user, SUSPENDED } = await openStored(api, messages, {
      suspense: true,
      afterwards: [() => problem(404, "No such conversation.")],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages.slice(40)));
    });

    await ask(user, ASKED);

    expect(
      await screen.findByText("What would you like to know?"),
    ).toBeInTheDocument();
    expect(onThePage()).toEqual([]);
    // At once, and not when the steps have run down: the drawing that waits is
    // still waiting.
    expect(log()).not.toHaveAttribute("aria-live");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();

    // The question that found no conversation is back in the box. Sent again, it is
    // the first message of a new conversation, at the place in the list where a step
    // was held back. It is shown as it comes.
    expect(screen.getByLabelText("Message")).toHaveValue(ASKED);
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(onThePage()).toEqual([ASKED, ECHO]);
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
  });
});

// The versions of a message are gone between by the control under it (ADR 0091), whose
// tests are versions.test.tsx's. What is drawn for it is known here.
describe("a stored conversation whose last answer has versions", () => {
  /** Six exchanges, the last answered twice, with its answer `text`, `id`, shown. */
  function answeredTwice(id: string, text: string): StoredMessage[] {
    return [
      ...exchanges(6).slice(0, -1),
      amongVersions(answer(id, text, "q5"), ["a5", "a6"]),
    ];
  }

  it("draws the version that is gone to, and no answer before it again", async () => {
    const messages = answeredTwice("a5", "Answer 5");
    const other = answeredTwice("a6", "Answer 5, again");
    const api = fakeApi().on(BRANCH, stored(other));
    const { user } = await openStored(api, messages);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await afterAMoment();
    expect(drawnAnswers()).toHaveLength(6);

    await user.click(screen.getByRole("button", { name: "Next version" }));

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(other));
    });
    await afterAMoment();
    expect(drawnAnswers().slice(6)).toEqual(["Answer 5, again"]);
  });

  it("draws no answer again when the control under one can no longer be used, nor when it can again", async () => {
    const messages = answeredTwice("a5", "Answer 5");
    const writing = sentByHand("answer.sse");
    const api = fakeApi().on(TURNS, writing.answer);
    const { ask, user } = await openStored(api, messages);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await afterAMoment();
    const next = screen.getByRole("button", { name: "Next version" });
    expect(next).toBeEnabled();

    await ask(user, ASKED);
    expect(next).toBeDisabled();
    writing.end();

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await waitFor(() => {
      expect(next).toBeEnabled();
    });
    expect(drawnAnswers()).toHaveLength(6);
  });
});

describe("a new conversation", () => {
  it("has no step of its own: its first message is the first thing in the log", async () => {
    // A step of which nothing is there has no element. An empty one would stand in
    // the log as one more thing, and the log's gap would follow it: every new
    // conversation would begin a little lower.
    fakeApi().on(TURNS, () => streamed("answer.sse"));
    const page = await import("@/tests/open");
    const user = page.open();

    await page.ask(user, ASKED);

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(log().firstElementChild).toBe(
      screen.getByRole("article", { name: "You" }),
    );
  });
});

// A stored conversation that its reader left away from its end opens where they left
// it: at the block of a message at the top of the screen, with the top of the screen
// as far below the block's top as it was. The messages around that place are drawn at
// once, and the rest in steps behind them, the nearest first, below and above in turn.
// Those above are shown while the reader is still, as for a conversation that opens at
// its end; those below as soon as they are drawn. The page is laid out with sizes the
// test makes up (`layOut`), and the reader comes back with the browser's Back unless a
// test says otherwise.

/** On a page that `layOut` lays out: how tall a message that is shown is, unless it is
 * drawn in blocks, and the room for the conversation on the screen, in pixels. */
const TALL = 100;
const ROOM = 500;

/** How tall a block of a message drawn in several is, in pixels: a paragraph, and a
 * block that is smaller until it has been near the window, and then has its real
 * height, for as long as its element lives. That is what the markdown library does
 * with code, `content-visibility: auto`, which a rule of the stylesheet undoes
 * (app/globals.css), and what the page did before it. It stands here for whatever in
 * a message above the place can be another height when the conversation is drawn
 * anew: a diagram, which is drawn later, and code wherever that rule wouldn't hold. */
const PARAGRAPH = 50;
const CODE_UNSEEN = 218;
const CODE_SEEN = 352;

/** The messages the log shows, from the top: none of those drawn out of sight. */
function shownMessages(): HTMLElement[] {
  return [
    ...document.querySelectorAll<HTMLElement>('[role="log"] article'),
  ].filter((message) => message.closest("[hidden]") === null);
}

/** The blocks a message is drawn in, as the stand-in draws a text of several
 * paragraphs: none for one drawn otherwise. */
function blocksOf(message: Element): Element[] {
  return [...message.querySelectorAll(":scope > div > p")];
}

/** From now on, the page is laid out as a browser would lay it out, with sizes made up:
 * the messages that are shown stand one under another from the top of the
 * conversation, each `TALL` pixels, or as high as its blocks, of which one that begins
 * with "Code" is code. The element that scrolls has `room` for them, until the test
 * gives it another (`windowOf`), as when the window is made larger. Nothing else has a
 * size. The page is told that a size changed only when the test calls `resized`, as a
 * browser tells it once it has laid the page out; and code has been near the window
 * when the test calls `painted`, as a browser draws a frame. */
function layOut({ room: first = ROOM }: { room?: number } = {}): {
  resized: () => void;
  painted: () => void;
  windowOf: (to: number) => void;
} {
  let room = first;
  const scrolledTo = new WeakMap<Element, number>();
  // The blocks of code that have been near the window.
  const seen = new WeakSet<Element>();
  const isScroller = (element: Element) =>
    element.firstElementChild?.getAttribute("role") === "log";
  const tallness = (block: Element) =>
    block.textContent.startsWith("Code")
      ? seen.has(block)
        ? CODE_SEEN
        : CODE_UNSEEN
      : PARAGRAPH;
  const heightOf = (message: Element) => {
    const blocks = blocksOf(message);
    return blocks.length === 0
      ? TALL
      : blocks.reduce((sum, block) => sum + tallness(block), 0);
  };
  const height = () =>
    Math.max(
      room,
      shownMessages().reduce((sum, message) => sum + heightOf(message), 0),
    );
  // A browser never scrolls past the end, nor above the top.
  const reachable = (top: number) =>
    Math.max(0, Math.min(top, height() - room));
  // How far down `element` is: how high the messages shown before it are.
  const down = (element: Element) =>
    shownMessages()
      .filter(
        (message) =>
          element.compareDocumentPosition(message) &
          Node.DOCUMENT_POSITION_PRECEDING,
      )
      .reduce((sum, message) => sum + heightOf(message), 0);
  // Where `element` is in the conversation, from its top, and how high: a message
  // that is shown, what holds its blocks, or one of them. Nothing for anything else.
  const placeOf = (element: Element): { top: number; high: number } | null => {
    const message = element.closest("article");
    if (message === null || !shownMessages().some((one) => one === message)) {
      return null;
    }
    const blocks = blocksOf(message);
    if (element === message || element === blocks[0]?.parentElement) {
      return { top: down(message), high: heightOf(message) };
    }
    const at = blocks.indexOf(element);
    return at === -1
      ? null
      : {
          top:
            down(message) +
            blocks
              .slice(0, at)
              .reduce((sum, block) => sum + tallness(block), 0),
          high: tallness(element),
        };
  };

  const scrollTop = Object.getOwnPropertyDescriptor(
    Element.prototype,
    "scrollTop",
  );
  const scrollHeight = Object.getOwnPropertyDescriptor(
    Element.prototype,
    "scrollHeight",
  );
  const clientHeight = Object.getOwnPropertyDescriptor(
    Element.prototype,
    "clientHeight",
  );
  const clientWidth = Object.getOwnPropertyDescriptor(
    Element.prototype,
    "clientWidth",
  );
  const offsetTop = Object.getOwnPropertyDescriptor(
    HTMLElement.prototype,
    "offsetTop",
  );
  vi.spyOn(Element.prototype, "scrollTop", "get").mockImplementation(function (
    this: Element,
  ) {
    return isScroller(this)
      ? reachable(scrolledTo.get(this) ?? 0)
      : (scrollTop?.get?.call(this) as number);
  });
  vi.spyOn(Element.prototype, "scrollTop", "set").mockImplementation(function (
    this: Element,
    to: number,
  ) {
    if (isScroller(this)) {
      scrolledTo.set(this, reachable(to));
    } else {
      scrollTop?.set?.call(this, to);
    }
  });
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(
    function (this: Element) {
      return isScroller(this)
        ? height()
        : (scrollHeight?.get?.call(this) as number);
    },
  );
  vi.spyOn(Element.prototype, "clientHeight", "get").mockImplementation(
    function (this: Element) {
      return isScroller(this)
        ? room
        : (clientHeight?.get?.call(this) as number);
    },
  );
  vi.spyOn(Element.prototype, "clientWidth", "get").mockImplementation(
    function (this: Element) {
      // The column, the log inside what scrolls, which a place's width is read from.
      return this.getAttribute("role") === "log"
        ? 800
        : (clientWidth?.get?.call(this) as number);
    },
  );
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.parentElement?.getAttribute("role") === "log"
        ? down(this)
        : (offsetTop?.get?.call(this) as number);
    },
  );
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(
    function (this: Element) {
      if (isScroller(this)) {
        return new DOMRect(0, 0, 800, room);
      }
      const scrolling = this.closest('[role="log"]')?.parentElement;
      const placed = placeOf(this);
      // As the simulated page has it, for anything else: nothing has a size.
      return scrolling === null || scrolling === undefined || placed === null
        ? new DOMRect()
        : new DOMRect(0, placed.top - scrolling.scrollTop, 800, placed.high);
    },
  );

  // Told of every observer the page makes, to tell them that a size changed.
  const observers = new Set<() => void>();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      readonly #changed: () => void;
      constructor(changed: () => void) {
        this.#changed = changed;
        observers.add(changed);
      }
      observe() {
        // Sizes change when the test says so.
      }
      unobserve() {
        // Nothing to let go of.
      }
      disconnect() {
        observers.delete(this.#changed);
      }
    },
  );
  return {
    resized: () => {
      act(() => {
        for (const changed of observers) {
          changed();
        }
      });
    },
    windowOf: (to) => {
      room = to;
    },
    painted: () => {
      for (const message of shownMessages()) {
        for (const block of blocksOf(message)) {
          const box = block.getBoundingClientRect();
          if (box.bottom > 0 && box.top < room) {
            seen.add(block);
          }
        }
      }
    },
  };
}

/** The element that scrolls the conversation. */
function scroller(): HTMLElement {
  const found = log().parentElement;
  if (found === null) {
    throw new Error("The conversation has no element that scrolls it.");
  }
  return found;
}

/** The reader scrolls to `top`, and the browser says so. */
function scrollTo(top: number): void {
  const scrolling = scroller();
  act(() => {
    scrolling.scrollTop = top;
    fireEvent.scroll(scrolling);
  });
}

/** How far below the top of message `id` the top of the screen is, in pixels: nothing
 * while it isn't shown. */
function offsetOf(id: string): number | null {
  const message = shownMessages().find(
    (shown) => shown.dataset.messageId === id,
  );
  return message === undefined
    ? null
    : scroller().getBoundingClientRect().top -
        message.getBoundingClientRect().top;
}

/** How far the reader is from the end of the conversation, in pixels. */
function belowTheReader(): number {
  const scrolling = scroller();
  return scrolling.scrollHeight - scrolling.scrollTop - scrolling.clientHeight;
}

/** From now on, note what `look` sees at each change of the page, once it sees
 * anything: whatever moves the reader does so in the task that changes the page, so
 * this is what a frame after it would show. */
function watch<T>(look: () => T | null): T[] {
  const seen: T[] = [];
  const observer = new MutationObserver(() => {
    const now = look();
    if (now !== null) {
      seen.push(now);
    }
  });
  observer.observe(document.body, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ["hidden"],
  });
  onTestFinished(() => {
    observer.disconnect();
  });
  return seen;
}

/** Wait for the next frame. */
async function aFrame(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => {
          resolve();
        });
      }),
  );
}

/** Where each test's reader leaves a conversation of 40 exchanges: at "Answer 20", its
 * 42nd message, with the top of the screen 30 pixels below the answer's top. The
 * messages drawn at once when it opens there again begin with its 40th: 2 before the
 * place, and 8 from it on. With the step below them, they end before its 70th. */
const PLACE = { message: "a20", offset: 30 };
const PLACED = 41;
const FIRST = 39;
const STEP_BELOW_ENDS = 69;

/** What each step draws, when a conversation of 40 exchanges opens at `PLACE`: the
 * answers drawn at once, then those of the step below them, of the step above them, of
 * the next step below, and of the next above. */
const AROUND_THE_PLACE = [
  ...answers(19, 24),
  ...answers(24, 34),
  ...answers(9, 19),
  ...answers(34, 40),
  ...answers(0, 9),
];

/** The conversation of `messages`, as the API answers it. */
function stored(messages: StoredMessage[]): () => Response {
  return () => json(200, conversation(RECORDED.conversation, messages));
}

/** Open the conversation of `messages`, as `openStored` does, wait until all of it is
 * shown, and go to `PLACE`, as its reader would. */
async function openAndGoToThePlace(
  api: FakeApi,
  messages: StoredMessage[],
  options: Parameters<typeof openStored>[2] = {},
) {
  const page = await openStored(api, messages, options);
  await waitFor(() => {
    expect(onThePage()).toEqual(textsOf(messages));
  });
  await thePageListens();
  scrollTo(PLACED * TALL + PLACE.offset);
  expect(offsetOf(PLACE.message)).toBe(PLACE.offset);
  return page;
}

/** Leave the conversation for a new chat, and start noting what is drawn anew. */
async function leave(user: UserEvent): Promise<void> {
  await user.click(screen.getByRole("button", { name: "New chat" }));
  await screen.findByText("What would you like to know?");
  drawing.drawn = [];
}

// The button is hidden once the end is reached, and the keyboard would be on nothing with
// it (ADR 0015, revision "the keyboard goes on where what it was on is turned off or leaves
// the page").
describe("the way to the newest message, pressed", () => {
  const way = () =>
    screen.getByRole("button", { name: "Go to the newest message" });

  /** The page, its reader away from the end, and a screen whose main pointer is that. */
  async function awayFromTheEnd(pointer: "coarse" | "fine") {
    const { mainPointerIs } = await import("@/tests/open");
    mainPointerIs(pointer);
    layOut();
    return openAndGoToThePlace(fakeApi(), exchanges(40));
  }

  it.each([
    ["Enter", "fine", "{Enter}"],
    ["Space", "fine", " "],
    // As on a tablet with a keyboard of its own.
    ["Enter", "coarse", "{Enter}"],
  ] as const)(
    "by %s puts the keyboard on the box, and the reader at the end, where the main pointer is %s",
    async (_, pointer, key) => {
      const { user } = await awayFromTheEnd(pointer);
      act(() => {
        way().focus();
      });

      await user.keyboard(key);

      expect(belowTheReader()).toBe(0);
      expect(screen.getByLabelText("Message")).toHaveFocus();
      expect(screen.getByLabelText("Message")).toHaveValue("");
    },
  );

  it("by a mouse leaves the keyboard in the box it was in, off which the press itself takes it", async () => {
    const { user } = await awayFromTheEnd("fine");
    await user.click(screen.getByLabelText("Message"));
    await user.keyboard("And");

    await user.click(way());

    expect(belowTheReader()).toBe(0);
    await user.keyboard(" so?");
    expect(screen.getByLabelText("Message")).toHaveValue("And so?");
  });

  it("by a finger leaves the box without it: a phone may show its own keyboard", async () => {
    const { user } = await awayFromTheEnd("coarse");

    await user.click(way());

    expect(belowTheReader()).toBe(0);
    await afterAMoment();
    expect(screen.getByLabelText("Message")).not.toHaveFocus();
  });
});

// Safari's engine works out anew the style of everything inside an element when that
// element stops being the last one in its parent, or starts. So nothing is added after
// an element that holds much, or taken away from after it: what comes and goes there is
// on the page from the first, and what a conversation gets comes before its log's last
// element (ADR 0015, revision "nothing is added after an element that holds much").
describe("an element that holds much is never the last in its parent", () => {
  it("has the way to the newest message on the page from the first, only displayed while the reader is away from the end: nothing is added beside the conversation, or taken away, as they leave the end and come back", async () => {
    layOut();
    const messages = exchanges(40);
    await openStored(fakeApi(), messages);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await thePageListens();
    const way = () =>
      screen.queryByRole("button", { name: "Go to the newest message" });
    const beside = scroller().parentElement;
    const button = document.querySelector(
      'button[aria-label="Go to the newest message"]',
    );
    // At the end: there, and not displayed, which also keeps it from the keyboard and
    // from a screen reader.
    expect(button).not.toBeNull();
    expect(button?.parentElement).toBe(beside);
    expect(button).not.toBeVisible();
    expect(way()).not.toBeInTheDocument();
    // And the element that scrolls is not the last one in its parent.
    expect(beside?.lastElementChild).not.toBe(scroller());
    expect(beside?.lastElementChild).not.toBeNull();
    const changes: MutationRecord[] = [];
    const watching = new MutationObserver((records) => {
      changes.push(...records);
    });
    onTestFinished(() => {
      watching.disconnect();
    });
    if (beside !== null) {
      watching.observe(beside, { childList: true });
    }

    scrollTo(10 * TALL);

    // Away from the end: the same element, displayed now.
    expect(way()).toBe(button);
    expect(button).toBeVisible();

    scrollTo(scroller().scrollHeight - ROOM);

    expect(belowTheReader()).toBe(0);
    expect(way()).not.toBeInTheDocument();
    expect(button).not.toBeVisible();
    expect([...changes, ...watching.takeRecords()]).toEqual([]);
  });

  it.each([
    { which: "a stored conversation", stored: true },
    { which: "a new one", stored: false },
  ])(
    "ends the log of $which with an element that is never displayed: a question, its answer and what is said of them come before it",
    async ({ stored: isStored }) => {
      const messages = isStored ? exchanges(25) : [];
      const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
      const page = await import("@/tests/open");
      const user = isStored
        ? (await openStored(api, messages)).user
        : page.open();
      await screen.findByRole("log", { name: "Conversation" });
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      const end = log().lastElementChild;
      expect(end).not.toBeNull();
      expect(end).not.toBeVisible();
      expect(end?.textContent).toBe("");
      // Everything added to the log itself from here on, with what it was put before.
      const added: { node: Node; before: Node | null }[] = [];
      const note = (records: MutationRecord[]) => {
        for (const { addedNodes, nextSibling } of records) {
          for (const node of addedNodes) {
            added.push({ node, before: nextSibling });
          }
        }
      };
      const watching = new MutationObserver(note);
      onTestFinished(() => {
        watching.disconnect();
      });
      watching.observe(log(), { childList: true });
      const lines = () =>
        screen.queryAllByRole("list", { name: "What this answer took" }).length;
      const stood = lines();

      await page.ask(user, ASKED);

      expect(await screen.findByText(ECHO)).toBeInTheDocument();
      await screen.findByRole("button", { name: "Send" });
      // What the answer took comes a frame after its last words.
      await waitFor(() => {
        expect(lines()).toBe(stood + 1);
      });
      note(watching.takeRecords());
      // The control: the question and its answer were added to the log itself.
      expect(added.length).toBeGreaterThan(1);
      expect(added.filter(({ before }) => before === null)).toEqual([]);
      expect(log().lastElementChild).toBe(end);
      expect(end).not.toBeVisible();
    },
  );

  it("ends each step's element with one that is never displayed too: a question that an edit puts into a step, its answer and what is said of it come before that", async () => {
    const messages = exchanges(6); // steps at 0 and 2
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const { user } = await openStored(api, messages);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await afterAMoment();
    // The steps' elements: the log's children that hold messages.
    const steps = [...log().children].filter(
      (child) => child.querySelector(":scope > article") !== null,
    );
    expect(steps).toHaveLength(2);
    for (const each of steps) {
      expect(each.lastElementChild).not.toBeVisible();
      expect(each.lastElementChild?.textContent).toBe("");
    }
    const step = steps[1] ?? document.body;
    const end = step.lastElementChild;
    // Everything added to that step's element from here on, with what it was put before.
    const added: { node: Node; before: Node | null }[] = [];
    const note = (records: MutationRecord[]) => {
      for (const { addedNodes, nextSibling } of records) {
        for (const node of addedNodes) {
          added.push({ node, before: nextSibling });
        }
      }
    };
    const watching = new MutationObserver(note);
    onTestFinished(() => {
      watching.disconnect();
    });
    watching.observe(step, { childList: true });

    // The fifth question, the ninth message, edited and sent: it and its answer stand in
    // the second step, after the eight messages that stay.
    await user.click(
      screen.getAllByRole("button", { name: /^Edit this/ })[4] ?? document.body,
    );
    await user.click(screen.getByRole("button", { name: "Send" }));

    const answer = (await screen.findByText(ECHO)).closest("article");
    await screen.findByRole("button", { name: "Send" });
    // What the answer took comes a frame after its last words, after its article.
    await waitFor(() => {
      expect(answer?.nextElementSibling).not.toBe(end);
    });
    note(watching.takeRecords());
    // The control: the question and its answer were added to this step's element.
    expect(step.contains(answer)).toBe(true);
    expect(added.map(({ node }) => node)).toContain(answer);
    expect(added.length).toBeGreaterThan(2);
    expect(added.filter(({ before }) => before === null)).toEqual([]);
    expect(step.lastElementChild).toBe(end);
    expect(end).not.toBeVisible();
  });

  it("ends the log with that element from the first, also while messages are still held back below what is shown, and offers another answer before it only once the last message is shown", async () => {
    layOut();
    const messages = exchanges(40);
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);
    // At each change of the page while the conversation comes in around the place: how
    // many of its messages are shown, whether its last one is, and whether another answer
    // can be asked for, which is said at the log's end, and what the log ends with.
    const ends = watch(() => {
      const end = document.querySelector('[role="log"]')?.lastElementChild;
      return end === null || end === undefined || shownMessages().length === 0
        ? null
        : {
            shown: shownMessages().length,
            whole: shownMessages().at(-1)?.textContent === "Answer 39",
            again: screen.queryByRole("button", { name: "Try again" }) !== null,
            end:
              end instanceof HTMLElement && end.hidden && end.textContent === ""
                ? "not displayed, and empty"
                : end.textContent.slice(0, 40),
          };
    });

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    // The control: it opened with messages held back below, which came in steps.
    expect(ends[0]?.shown).toBe(10);
    expect(new Set(ends.map(({ shown }) => shown)).size).toBeGreaterThan(2);
    expect(
      ends.filter(({ end }) => end !== "not displayed, and empty"),
    ).toEqual([]);
    // "Try again" is about the conversation's last answer: it comes with that one, and
    // never stands under another while that one is held back.
    expect(ends[0]?.whole).toBe(false);
    expect(ends.at(-1)?.whole).toBe(true);
    expect(ends.filter(({ whole, again }) => again !== whole)).toEqual([]);
  });
});

describe("a long stored conversation its reader left away from its end", () => {
  it.each([
    { how: "", strict: false },
    // React runs the effects that go to the place and take a step twice there: still
    // the place, and one step.
    { how: " under React's StrictMode", strict: true },
  ])(
    "opens where they left it, the messages around it first, and the rest in steps behind, the nearest first, below and above in turn$how",
    async ({ strict }) => {
      layOut();
      const messages = exchanges(40); // 80 messages
      const { user } = await openAndGoToThePlace(fakeApi(), messages, {
        strict,
        afterwards: [stored(messages)],
      });
      await leave(user);
      const seen = watch(() => {
        const offset = offsetOf(PLACE.message);
        return offset === null
          ? null
          : {
              offset,
              messages: shownMessages().length,
              live: log().getAttribute("aria-live"),
            };
      });

      window.history.back();

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      expect([...new Set(drawnAnswers())]).toEqual(AROUND_THE_PLACE);
      // From the moment it is on the page, with the 10 around the place, the place
      // stands where it stood, and a screen reader is told nothing of what comes.
      expect(seen[0]).toEqual({
        offset: PLACE.offset,
        messages: 10,
        live: "off",
      });
      expect(seen.filter(({ offset }) => offset !== PLACE.offset)).toEqual([]);
      expect(
        seen.filter(({ messages, live }) => messages < 80 && live !== "off"),
      ).toEqual([]);
      expect(log()).not.toHaveAttribute("aria-live");
      expect(offsetOf(PLACE.message)).toBe(PLACE.offset);
      expect(
        screen.getByRole("button", { name: "Go to the newest message" }),
      ).toBeVisible();
    },
  );

  it("draws each of its answers once when it opens there", async () => {
    layOut();
    const messages = exchanges(40);
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await afterAMoment();
    expect(drawnAnswers()).toEqual(AROUND_THE_PLACE);
  });

  it.each([
    {
      how: "ten that fill the window, and no more",
      room: ROOM,
      first: 10,
    },
    {
      how: "and in a window ten don't fill, as many steps more as fill it, before anything is shown, and no more",
      room: 2500,
      // 10 and 20 are 3,000 pixels.
      first: 30,
    },
  ])(
    "opens at its end with its newest messages at once: $how",
    async ({ room, first }) => {
      layOut({ room });
      const messages = exchanges(40);
      const seen = watch(() =>
        shownMessages().length === 0
          ? null
          : { messages: shownMessages().length, below: belowTheReader() },
      );

      await openStored(fakeApi(), messages);

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      // At the first change a reader could see, with the reader at the end.
      expect(seen[0]).toEqual({ messages: first, below: 0 });
      expect([...new Set(drawnAnswers())]).toEqual([
        ...answers(35, 40),
        ...answers(25, 35),
        ...answers(15, 25),
        ...answers(5, 15),
        ...answers(0, 5),
      ]);
    },
  );

  it("opens where its reader left it when the page is loaded again in the same tab", async () => {
    layOut();
    const messages = exchanges(40);
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);
    // The page is left: what it keeps for the tab is written then.
    window.dispatchEvent(new Event("pagehide"));
    cleanup();
    // Loaded again: the app's modules anew, as on a page that was just opened.
    aPageJustOpened();
    const seen = watch(() => offsetOf(PLACE.message));

    await openStored(fakeApi(), messages);

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    expect(seen[0]).toBe(PLACE.offset);
    expect(seen.filter((offset) => offset !== PLACE.offset)).toEqual([]);
    expect([...new Set(drawnAnswers())]).toEqual(AROUND_THE_PLACE);
  });

  it("opens at its end when its reader left it there, and follows an answer that arrives", async () => {
    const { resized } = layOut();
    const messages = exchanges(25);
    const api = fakeApi().on(STREAM, () => streamed("answer.sse"));
    const { user } = await openStored(api, messages, {
      // Another window asked a question meanwhile, whose answer is being written.
      afterwards: [
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [...messages, question("q25", "Question 25", "a24")],
              turn({ status: "running", finish_reason: null, credits: null }),
            ),
          ),
      ],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await thePageListens();
    // Up, where the page notes where they are, and back down to the end.
    scrollTo(700);
    await aFrame();
    scrollTo(scroller().scrollHeight - ROOM - 20);
    await leave(user);
    const below = watch(() =>
      shownMessages().length === 0 ? null : belowTheReader(),
    );

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual([...textsOf(messages), "Question 25", ECHO]);
    });
    // At its end from the moment it is on the page, newest first.
    expect(below[0]).toBe(0);
    expect([...new Set(drawnAnswers())]).toEqual([
      ...answers(20, 25),
      ...answers(10, 20),
      ...answers(0, 10),
    ]);
    // The answer came at the end, and the page goes on to it once it is laid out.
    resized();
    expect(belowTheReader()).toBe(0);
    expect(
      screen.queryByRole("button", { name: "Go to the newest message" }),
    ).not.toBeInTheDocument();
  });

  it("opens at its end when the message of its place is no longer in it", async () => {
    layOut();
    const messages = exchanges(40);
    // Its reader went on in another window from an earlier version of that answer.
    const changed = messages.map((message) =>
      message.id === PLACE.message ? { ...message, id: "a20-again" } : message,
    );
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(changed)],
    });
    await leave(user);
    const below = watch(() =>
      shownMessages().length === 0 ? null : belowTheReader(),
    );

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(changed));
    });
    // As without a place: its newest 10 first, at its end, then the older ones.
    expect([...new Set(drawnAnswers())]).toEqual([
      ...answers(35, 40),
      ...answers(25, 35),
      ...answers(15, 25),
      ...answers(5, 15),
      ...answers(0, 5),
    ]);
    expect(below.filter((by) => by !== 0)).toEqual([]);
  });

  it.each([
    {
      how: "after its reader went to the form for signing up and back",
      signsUp: false,
      drawn: AROUND_THE_PLACE,
      at: PLACE.offset,
    },
    {
      how: "at its end once the session changed hands",
      signsUp: true,
      // As without a place: its newest first.
      drawn: [
        ...answers(35, 40),
        ...answers(25, 35),
        ...answers(15, 25),
        ...answers(5, 15),
        ...answers(0, 5),
      ],
      // At the end, the place's message is far above the top of the screen.
      at: 80 * TALL - ROOM - PLACED * TALL,
    },
  ])("opens $how", async ({ signsUp, drawn, at }) => {
    layOut();
    const messages = exchanges(40);
    // The same person as the guest was, with a session of their own now.
    const api = fakeApi().on(SIGN_UP, () =>
      json(201, account({ id: GUEST.id })),
    );
    const { user } = await openAndGoToThePlace(api, messages, {
      afterwards: [stored(messages)],
    });
    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Sign up" }),
    );
    await screen.findByRole("heading", { name: "Create an account" });
    drawing.drawn = [];

    if (signsUp) {
      await user.type(
        screen.getByLabelText("Email address"),
        "ada@example.com",
      );
      await user.type(
        screen.getByLabelText("Password", { exact: true }),
        "correct horse battery",
      );
      await user.click(screen.getByRole("button", { name: "Sign up" }));
    } else {
      window.history.back();
    }

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    expect([...new Set(drawnAnswers())]).toEqual(drawn);
    // How far the top of the screen is below the place's message.
    expect(offsetOf(PLACE.message)).toBe(at);
  });

  it.each([
    {
      how: "",
      room: ROOM,
      // Its last step, 11 messages, fills a window of 500 pixels.
      endFrom: STEP_BELOW_ENDS,
      cameFrom: [
        "Answer 34",
        "Answer 24",
        "Answer 19",
        "Answer 9",
        "Question 0",
      ],
    },
    {
      how: ", with as many steps as fill the window",
      room: 2000,
      // Its last step doesn't fill a window of 2,000, with the one before it it does:
      // that one was drawn, out of sight, and is shown again.
      endFrom: 49,
      cameFrom: ["Answer 24", "Answer 19", "Answer 9", "Question 0"],
    },
  ])(
    "goes to the newest message as if it had been opened at its end: its last messages at once, and the rest above, a step at a time, none drawn twice$how",
    async ({ room, endFrom, cameFrom }) => {
      const { resized } = layOut({ room });
      const messages = exchanges(40);
      const api = fakeApi().on(TURNS, heldAfter("answer.sse", 5));
      const { user } = await openAndGoToThePlace(api, messages, {
        afterwards: [stored(messages)],
      });
      await leave(user);
      // An answer of the first step above: that step can't land until it is drawn,
      // and the steps after it, below and above, wait for it. Most of the
      // conversation is held back below what is shown.
      const arrive = holdDrawing("Answer 10");
      window.history.back();
      await waitFor(() => {
        expect(onThePage()).toEqual(
          textsOf(messages.slice(FIRST, STEP_BELOW_ENDS)),
        );
      });
      await afterAMoment();
      expect(onThePage()).toEqual(
        textsOf(messages.slice(FIRST, STEP_BELOW_ENDS)),
      );
      const changes = watch(() =>
        shownMessages().length === 0
          ? null
          : {
              shown: shownMessages().map(({ textContent }) => textContent),
              below: belowTheReader(),
            },
      );
      const shownFrom = watchShowing();

      await user.click(
        screen.getByRole("button", { name: "Go to the newest message" }),
      );

      // At the first change, its last messages and no more than fill the window, with
      // the reader at the end.
      expect(changes[0]).toEqual({
        shown: textsOf(messages.slice(endFrom)),
        below: 0,
      });
      expect(
        screen.queryByRole("button", { name: "Go to the newest message" }),
      ).not.toBeInTheDocument();

      // The rest comes in above, the nearest first, while the reader begins their next
      // question. (A drawing of the stand-in's that waits, and that a render of the page
      // came in between, is tried again only at the page's next render once it may go
      // on: the typing.)
      arrive();
      await user.type(screen.getByLabelText("Message"), "And");
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      expect(shownFrom).toEqual(cameFrom);
      // None drawn twice, those shown around the place included.
      expect(drawnAnswers()).toHaveLength(40);
      expect(new Set(drawnAnswers())).toEqual(new Set(answers(0, 40)));
      // And the end is followed from then on.
      resized();
      expect(belowTheReader()).toBe(0);
      await user.click(screen.getByRole("button", { name: "Send" }));
      expect(await screen.findByText(/^Echo: Why/)).toBeInTheDocument();
      resized();
      expect(belowTheReader()).toBe(0);

      // Another conversation ends the reading while the page is still there.
      await leave(user);
    },
  );

  it("takes a question right after it opens there, after its last message, with the end shown as if it had opened there, and still brings the rest above", async () => {
    const { resized } = layOut();
    const messages = exchanges(40);
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const { ask, user, SUSPENDED } = await openAndGoToThePlace(api, messages, {
      suspense: true,
      afterwards: [stored(messages)],
    });
    await leave(user);
    const arrive = holdDrawing("Answer 10");
    window.history.back();
    await waitFor(() => {
      expect(onThePage()).toEqual(
        textsOf(messages.slice(FIRST, STEP_BELOW_ENDS)),
      );
    });
    await afterAMoment();
    // Held back on both sides, and the page as it was.
    expect(onThePage()).toEqual(
      textsOf(messages.slice(FIRST, STEP_BELOW_ENDS)),
    );
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
    expect(log()).toHaveAttribute("aria-live", "off");
    const before = shownIds();
    const runs = watch(shownIds);

    await ask(user, ASKED);

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Send" });
    // At the first change the question makes, the conversation's last step, 11 messages
    // that fill the window, and none of those held back: the end, as if it had opened
    // there.
    const storedIds = messages.map(({ id }) => id);
    expect(
      runs
        .find((ids) => ids.join() !== before?.join())
        ?.filter((id) => storedIds.includes(id)),
    ).toEqual(storedIds.slice(STEP_BELOW_ENDS));
    // It follows the conversation's last message, with a run of the conversation in
    // order above it, at every change, and the page is at the end once it is laid out.
    expect(posted(api).parent_id).toBe("a39");
    const inOrder = [
      ...storedIds,
      posted(api).message?.id ?? "",
      RECORDED.answer,
    ];
    expect(runs.filter((ids) => !isARunOf(ids, inOrder))).toEqual([]);
    expect(onThePage().slice(-3)).toEqual(["Answer 39", ASKED, ECHO]);
    const conversationThen = [...textsOf(messages), ASKED, ECHO];
    resized();
    expect(belowTheReader()).toBe(0);
    expect(log()).toHaveAttribute("aria-live", "off");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();

    arrive();
    // A render of the page, at which React tries again the drawing that waited.
    await user.type(screen.getByLabelText("Message"), "And");

    await waitFor(() => {
      expect(onThePage()).toEqual(conversationThen);
    });
    expect(log()).not.toHaveAttribute("aria-live");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
  });

  // The end of an edit is where the edited question stood (ADR 0093), which may be in an
  // early step: what is shown has to reach it, and nothing of what followed it may be left.
  describe.each([
    { how: "", strict: false },
    { how: ", under React's StrictMode", strict: true },
  ])("shows the edit of an early question at once$how", ({ strict }) => {
    /** Open the conversation of `count` exchanges at its reader's place, the step that
     * holds the answer `waits` kept from landing, and with it every step after it, so that
     * its messages from `from` up to `to` are shown. Then edit its message `at`, a question
     * among them, until the box holds other words. */
    async function editing(
      at: number,
      waits: string,
      to: number,
      { count = 40, from = FIRST } = {},
    ) {
      const { resized } = layOut();
      const messages = exchanges(count);
      const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
      const { user } = await openAndGoToThePlace(api, messages, {
        strict,
        afterwards: [stored(messages)],
      });
      await leave(user);
      const arrive = holdDrawing(waits);
      window.history.back();
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages.slice(from, to)));
      });
      await thePageListens();
      const words = textsOf(messages)[at];
      const which = screen
        .getAllByRole("article", { name: "You" })
        .findIndex((asked) => asked.textContent === words);
      const edit = screen.getAllByRole("button", {
        name: "Edit this question",
      })[which];
      if (edit === undefined) {
        throw new Error(`no question on the page says "${String(words)}"`);
      }
      await user.click(edit);
      const box = screen.getByLabelText("Message");
      expect(box).toHaveValue(words);
      await user.clear(box);
      await user.type(box, ASKED);
      return { api, arrive, at, messages, resized, user };
    }

    /** Send the edit, and require that the page shows the new question, with the messages
     * from `from` on that it follows, in the task of the press, and nothing else of the
     * conversation at any change after it but what comes in above. */
    async function sent(
      {
        api,
        arrive,
        at,
        messages,
        resized,
        user,
      }: Awaited<ReturnType<typeof editing>>,
      from: number,
    ) {
      const runs = watch(shownIds);

      // As the browser sends it, and not inside `act`, which would work through every
      // render and effect it brings before handing back: the page has drawn it once the
      // promises of its own task are done with, and no other task has come between.
      screen.getByRole("button", { name: "Send" }).click();
      await Promise.resolve();

      expect(onThePage()).toEqual([
        ...textsOf(messages.slice(from, at)),
        ASKED,
      ]);
      expect(screen.getByText("Waiting for the model…")).toBeVisible();

      expect(await screen.findByText(ECHO)).toBeInTheDocument();
      await screen.findByRole("button", { name: "Send" });
      expect(posted(api).parent_id).toBe(messages[at - 1]?.id);
      const asked = posted(api).message?.id ?? "";
      const inOrder = [
        ...messages.slice(0, at).map(({ id }) => id),
        asked,
        RECORDED.answer,
      ];
      const since = runs.filter((ids) => ids.includes(asked));
      expect(since).not.toEqual([]);
      expect(since.filter((ids) => !isARunOf(ids, inOrder))).toEqual([]);
      // The end is followed.
      resized();
      expect(belowTheReader()).toBe(0);

      // And the rest comes in above, as ever.
      arrive();
      // A render of the page, at which React tries again the drawing that waited.
      await user.type(screen.getByLabelText("Message"), "And");
      await waitFor(() => {
        expect(onThePage()).toEqual([
          ...textsOf(messages.slice(0, at)),
          ASKED,
          ECHO,
        ]);
      });
      expect(log()).not.toHaveAttribute("aria-live");
    }

    it("while steps are still held back below what is shown", async () => {
      // "Question 23", with "Answer 10" in the step above and a step below not decided yet.
      const page = await editing(46, "Answer 10", STEP_BELOW_ENDS);

      // What was shown above it stays, the 7 messages from the place's first on.
      await sent(page, FIRST);
    });

    it("while steps are still held back below, with the step above as well where what it follows doesn't fill the window", async () => {
      // "Question 20", the second message shown, with every step but the first still to
      // come: "Answer 30" is in the first below.
      const page = await editing(40, "Answer 30", FIRST + 10);

      await sent(page, 19);
    });

    it("while steps are still held back below, and brings back all that followed the old one by the way to the version before, a step at a time, what was never drawn too", async () => {
      // 60 exchanges, and "Question 23" again. The step above the place's is shown here,
      // the one below too, and "Answer 40" is in the next one below: two more after that
      // aren't decided yet when the edit is sent.
      const page = await editing(46, "Answer 40", STEP_BELOW_ENDS, {
        count: 60,
        from: 19,
      });
      const { api, at, messages, user } = page;
      // The control: nothing of those three steps was ever drawn.
      expect(
        drawnAnswers().filter((text) => answers(34, 60).includes(text)),
      ).toEqual([]);

      // All that was shown above it stays shown in the press's own task, the step above the
      // place's among it, though less would fill the window.
      await sent(page, 19);
      api.on(
        BRANCH,
        stored(
          messages.map((message, index) =>
            index === at
              ? amongVersions(message, [
                  message.id,
                  posted(api).message?.id ?? "",
                ])
              : message,
          ),
        ),
      );
      // The first step after the one the old question is in was drawn before the edit.
      // What it holds is held back all the same, and waits here.
      const arrive = holdDrawing("Answer 24");

      await user.click(
        screen.getByRole("button", { name: "Previous version" }),
      );

      // Its first part, to the end of that step, which fills the window.
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages.slice(0, FIRST + 10)));
      });
      await afterAMoment();
      expect(onThePage()).toEqual(textsOf(messages.slice(0, FIRST + 10)));
      expect(
        screen.getByRole("button", { name: "Go to the newest message" }),
      ).toBeVisible();
      arrive();
      await user.type(screen.getByLabelText("Message"), " so");
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
    });

    it("after the way to the newest message left its step out of sight", async () => {
      // The clock stands still: a reader who scrolled is never still until it moves, and
      // no step above what is shown is shown.
      const clock = clockAt();
      const page = await editing(46, "Answer 10", STEP_BELOW_ENDS);
      fireEvent.wheel(scroller(), { deltaY: -100 });
      await page.user.click(
        screen.getByRole("button", { name: "Go to the newest message" }),
      );
      await afterAMoment();
      // The control: the last step alone, and the edited question not in it.
      expect(onThePage()).toEqual(
        textsOf(page.messages.slice(STEP_BELOW_ENDS)),
      );
      clock.advance(STILL_AFTER_MS);

      await sent(page, FIRST);
    });
  });

  it("draws no answer again for an edit begun and cancelled, and none but the new one for an edit sent", async () => {
    const messages = exchanges(6);
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const { user } = await openStored(api, messages);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await afterAMoment();
    expect(drawnAnswers()).toHaveLength(6);
    const edit = () => screen.getAllByRole("button", { name: /^Edit this/ })[4];

    await user.click(edit() ?? document.body);
    expect(edit()).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Cancel the edit" }));
    expect(edit()).toHaveAttribute("aria-pressed", "false");
    expect(drawnAnswers()).toHaveLength(6);

    await user.click(edit() ?? document.body);
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Send" });
    expect(onThePage()).toEqual([
      ...textsOf(messages.slice(0, 8)),
      "Question 4",
      ECHO,
    ]);
    expect(drawnAnswers()).toHaveLength(6);
  });

  it("is shown whole when it is read again right after it opens there", async () => {
    layOut();
    const messages = exchanges(40);
    const api = fakeApi().on(TURNS, () => streamed("model_unavailable.sse"));
    const { ask, user, SUSPENDED } = await openAndGoToThePlace(api, messages, {
      suspense: true,
      afterwards: [
        stored(messages),
        // The model failed, so the page reads the conversation again: it holds the
        // question now, and the turn that failed to answer it.
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [
                ...messages,
                question(posted(api).message?.id ?? "", ASKED, "a39"),
              ],
              turn({ status: "failed", error: "model_missing" }),
            ),
          ),
      ],
    });
    await leave(user);
    const arrive = holdDrawing("Answer 10");
    window.history.back();
    await waitFor(() => {
      expect(onThePage()).toEqual(
        textsOf(messages.slice(FIRST, STEP_BELOW_ENDS)),
      );
    });

    await ask(user, ASKED);

    // As the server has it: its end, with the question after its last message, and a
    // run of it in order above.
    expect(
      await screen.findByText("The model isn't on its server."),
    ).toBeInTheDocument();
    const conversationThen = [...textsOf(messages), ASKED];
    expect(isARunOf(onThePage(), conversationThen)).toBe(true);
    expect(onThePage().slice(-2)).toEqual(["Answer 39", ASKED]);
    expect(api.to(CONVERSATION)).toHaveLength(3);
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();

    arrive();
    // A render of the page, at which React tries again the drawing that waited.
    await user.type(screen.getByLabelText("Message"), "And");

    await waitFor(() => {
      expect(onThePage()).toEqual(conversationThen);
    });
    expect(log()).not.toHaveAttribute("aria-live");
    expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
  });

  it("is left at its reader's place while the rest still comes in, and opens there again", async () => {
    layOut();
    const messages = exchanges(40);
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);
    const arrive = holdDrawing("Answer 10");
    window.history.back();
    await waitFor(() => {
      expect(onThePage()).toEqual(
        textsOf(messages.slice(FIRST, STEP_BELOW_ENDS)),
      );
    });
    expect(offsetOf(PLACE.message)).toBe(PLACE.offset);
    // The reader goes on to "Answer 22", the 46th message, while steps above and below
    // are still held back, and leaves.
    await thePageListens();
    scrollTo((45 - FIRST) * TALL + 10);
    expect(offsetOf("a22")).toBe(10);

    await leave(user);
    const seen = watch(() => offsetOf("a22"));
    window.history.back();

    // Around that place now: from the 24th message, with a step above and the two
    // below. The next step above holds "Answer 10".
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages.slice(23)));
    });
    arrive();
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    expect(seen[0]).toBe(10);
    expect(seen.filter((offset) => offset !== 10)).toEqual([]);
    expect(offsetOf("a22")).toBe(10);
  });

  it("has a screen reader say nothing of the messages that come below the place", async () => {
    layOut();
    const messages = exchanges(40);
    // Near the top: the messages drawn at once are its first 10, and the rest come in
    // below them alone.
    const { user } = await openStored(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await thePageListens();
    scrollTo(2 * TALL + 30); // "Question 1", with 30 px
    await leave(user);
    const said = watch(() =>
      shownMessages().length === 0
        ? null
        : {
            messages: shownMessages().length,
            live: log().getAttribute("aria-live"),
          },
    );

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    expect([...new Set(drawnAnswers())]).toEqual(answers(0, 40));
    expect(said[0]).toEqual({ messages: 10, live: "off" });
    expect(
      said.filter(({ messages, live }) => messages < 80 && live !== "off"),
    ).toEqual([]);
    expect(log()).not.toHaveAttribute("aria-live");
    expect(offsetOf("q1")).toBe(30);
  });

  it.each([
    {
      how: "among its last 8 messages: those above come in steps, and its end is drawn at once",
      count: 40,
      // "Answer 36", the 74th of 80.
      place: { message: "a36", index: 73 },
      first: 10,
      drawn: [
        ...answers(35, 40),
        ...answers(25, 35),
        ...answers(15, 25),
        ...answers(5, 15),
        ...answers(0, 5),
      ],
    },
    {
      how: "in a conversation of fewer than 10 messages: all of them at once",
      count: 4,
      // "Question 1", the 3rd of 8.
      place: { message: "q1", index: 2 },
      first: 8,
      drawn: answers(0, 4),
    },
  ])("opens at a place $how", async ({ count, place, first, drawn }) => {
    layOut();
    const messages = exchanges(count);
    const { user } = await openStored(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await thePageListens();
    scrollTo(place.index * TALL + 30);
    expect(offsetOf(place.message)).toBe(30);
    await leave(user);
    const seen = watch(() => {
      const offset = offsetOf(place.message);
      return offset === null
        ? null
        : {
            offset,
            messages: shownMessages().length,
            last: shownMessages().at(-1)?.dataset.messageId,
          };
    });

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    expect([...new Set(drawnAnswers())]).toEqual(drawn);
    // At the place, with the conversation's last message, from the moment it is on the
    // page.
    expect(seen[0]).toEqual({
      offset: 30,
      messages: first,
      last: `a${String(count - 1)}`,
    });
    expect(seen.filter(({ offset }) => offset !== 30)).toEqual([]);
    expect(log()).not.toHaveAttribute("aria-live");
  });

  it("opens at the block of its message that was at the top of the screen, though a block above it in that message is drawn smaller until it has been in view", async () => {
    const { painted } = layOut();
    // "Answer 20" is drawn in four blocks, the second of them smaller until it has been
    // near the window: as code was before a rule of the stylesheet, and as whatever is
    // drawn later may be. That one is "Code" here.
    const messages = exchanges(40).map((message) =>
      message.id === PLACE.message
        ? answer(
            "a20",
            "Answer 20\n\nCode of answer 20\n\nAnswer 20 goes on\n\nAnswer 20 ends",
            "q20",
          )
        : message,
    );
    const { user } = await openStored(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    // The reader reads that block, which then has its real height, and goes on: the top
    // of the screen 20 pixels into the paragraph after it.
    await thePageListens();
    scrollTo(PLACED * TALL + PARAGRAPH);
    painted();
    scrollTo(PLACED * TALL + PARAGRAPH + CODE_SEEN + 20);
    expect(blockOffsetOf("Answer 20 goes on")).toBe(20);
    await leave(user);
    const seen = watch(() => blockOffsetOf("Answer 20 goes on"));

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    // Drawn anew, that block is smaller again, above the screen. The paragraph at the
    // top of the screen stands where it stood, from the moment it is on the page.
    expect(
      blockNamed("Code of answer 20")?.getBoundingClientRect().height,
    ).toBe(CODE_UNSEEN);
    expect(seen[0]).toBe(20);
    expect(seen.filter((offset) => offset !== 20)).toEqual([]);
  });

  it.each([
    {
      how: "taller than the one it was left in, the 10 drawn at once filling it: as near the place as there is room for, and no more drawn at once",
      room: 900,
      // Its last 10 are 1,000 pixels: the place, 330 down in them, can't come to the
      // window's top, and what is above it changes nothing of that.
      first: 10,
    },
    {
      how: "the 10 drawn at once don't fill: the steps above are shown before anything is, as many as fill it, and no more",
      room: 2500,
      // 10 and 20 are 3,000 pixels.
      first: 30,
    },
  ])(
    "opens at a place near its end, with nothing held back below, in a window $how",
    async ({ room, first }) => {
      const { windowOf } = layOut();
      const messages = exchanges(40);
      const { user } = await openStored(fakeApi(), messages, {
        afterwards: [stored(messages)],
      });
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      await thePageListens();
      // "Answer 36", the 74th of 80, 30 pixels in: 170 pixels above the end.
      scrollTo(73 * TALL + 30);
      await leave(user);
      // A window taller on the way back, as when a draft of several lines left the box,
      // or the window was made larger.
      windowOf(room);
      const seen = watch(() =>
        shownMessages().length === 0 ? null : shownMessages().length,
      );

      window.history.back();

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      expect(seen[0]).toBe(first);
    },
  );

  it.each([
    { how: "", strict: false },
    // React undoes and runs again the effects that put the reader at the place while
    // more is shown below for it. Where the reader is in that moment is no place of
    // theirs, and nothing is noted of it.
    { how: " under React's StrictMode", strict: true },
  ])(
    "opens at the place in a window taller than the messages drawn at once below it$how",
    async ({ strict }) => {
      // Every place the page notes for this conversation, from the module that keeps
      // them.
      const kept: (Places.Spot | null)[] = [];
      vi.doMock("@/lib/chat/places", async (importOriginal) => {
        const places = await importOriginal<typeof Places>();
        return {
          ...places,
          keepPlace: (...noted: Parameters<typeof places.keepPlace>) => {
            if (noted[1] === RECORDED.conversation) {
              kept.push(noted[2]);
            }
            places.keepPlace(...noted);
          },
        };
      });
      // The 15 messages from the place on are 1,500 pixels high, in a window of 2,000:
      // more of them are drawn at once, before the page is painted.
      layOut({ room: 2000 });
      const messages = exchanges(40);
      const { user } = await openAndGoToThePlace(fakeApi(), messages, {
        strict,
        afterwards: [stored(messages)],
      });
      await leave(user);
      kept.length = 0;
      const seen = watch(() => offsetOf(PLACE.message));

      window.history.back();

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      expect(seen[0]).toBe(PLACE.offset);
      expect(seen.filter((offset) => offset !== PLACE.offset)).toEqual([]);
      expect([...new Set(drawnAnswers())]).toEqual(AROUND_THE_PLACE);
      // Noted since: the reader's place, when they leave, and nothing before.
      await leave(user);
      expect(kept).toEqual([
        {
          message: PLACE.message,
          path: [],
          offset: PLACE.offset,
          wide: 800,
          high: TALL,
        },
      ]);
    },
  );

  it("keeps its reader at the place while an answer is written at its end, draws nothing at once for it, and has the answer after its last message once the steps below are in", async () => {
    layOut();
    const messages = exchanges(40);
    const writing = sentByHand("answer.sse");
    const api = fakeApi().on(STREAM, writing.answer);
    const { user } = await openAndGoToThePlace(api, messages, {
      afterwards: [
        // Another window asked a question meanwhile, whose answer is being written.
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [...messages, question("q40", "Question 40", "a39")],
              turn({ status: "running", finish_reason: null, credits: null }),
            ),
          ),
      ],
    });
    await leave(user);
    // The first step below, which holds "Answer 30", can't land until it is drawn, and
    // every step after it waits for it: two steps below are still to come when the
    // answer arrives.
    const arrive = holdDrawing("Answer 30");
    const inOrder = [...messages.map(({ id }) => id), "q40", RECORDED.answer];
    const seen = watch(() => {
      const ids = shownIds();
      const offset = offsetOf(PLACE.message);
      return ids === null || offset === null ? null : { ids, offset };
    });
    // Its first words are there as soon as the page reads along.
    writing.send(5);

    window.history.back();

    // The page reads along, and the answer waits for the steps to reach the end.
    expect(
      await screen.findByRole("button", { name: "Stop" }),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(screen.queryByText(/^Echo: /)).not.toBeInTheDocument();
    expect(offsetOf(PLACE.message)).toBe(PLACE.offset);
    // The control: the 10 drawn at once alone, and the two steps below still to come.
    expect(shownIds()).toEqual(
      messages.slice(FIRST, FIRST + 10).map(({ id }) => id),
    );

    arrive();
    // More of the answer: a render of the page, at which React tries again the drawing
    // that waited.
    writing.send(2);
    await waitFor(() => {
      expect(shownMessages().map(({ dataset }) => dataset.messageId)).toEqual(
        inOrder,
      );
    });
    writing.end();
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    // At every change, what is shown is one run of the conversation's messages, in
    // order, the reader at their place, and no more than a step more than before.
    expect(seen.filter(({ ids }) => !isARunOf(ids, inOrder))).toEqual([]);
    expect(seen.filter(({ offset }) => offset !== PLACE.offset)).toEqual([]);
    expect(
      seen.filter(
        ({ ids }, at) => ids.length - (seen[at - 1]?.ids.length ?? 0) > 20,
      ),
    ).toEqual([]);
  });

  it("draws what a later look at it brings while the steps below are short of its end, after its last message, once they reach it, and nothing at once for it", async () => {
    layOut();
    const messages = exchanges(40);
    const asked = question("q40", "Question 40", "a39");
    const running = conversation(
      RECORDED.conversation,
      [...messages, asked],
      turn({ status: "running", finish_reason: null, credits: null }),
    );
    // The turn's stream can't be read along with: the page looks at the conversation
    // every second and a half until the answer is written.
    const api = fakeApi().on(STREAM, () => nothing());
    const { user } = await openAndGoToThePlace(api, messages, {
      afterwards: [
        () => json(200, running),
        () => json(200, running),
        () =>
          json(
            200,
            conversation(RECORDED.conversation, [
              ...messages,
              asked,
              answer("a40", "Answer 40", "q40"),
            ]),
          ),
      ],
    });
    await leave(user);
    // The first step below waits, and every step after it.
    const arrive = holdDrawing("Answer 30");
    const inOrder = [...messages.map(({ id }) => id), "q40", "a40"];
    const seen = watch(() => {
      const ids = shownIds();
      const offset = offsetOf(PLACE.message);
      return ids === null || offset === null ? null : { ids, offset };
    });

    window.history.back();

    // A look found the answer written: read when the page came back, when the stream
    // couldn't be read, and once more a second and a half later.
    await waitFor(
      () => {
        expect(api.to(CONVERSATION)).toHaveLength(4);
      },
      { timeout: 5000 },
    );
    await afterAMoment();
    expect(screen.queryByText("Answer 40")).not.toBeInTheDocument();
    expect(shownIds()).toEqual(
      messages.slice(FIRST, FIRST + 10).map(({ id }) => id),
    );

    // The step after it waits in its turn, so that each is seen to come by itself. Left to
    // themselves the two can be drawn within one slice of React's scheduler, in one task,
    // and what watches the page is then told of them as one change: for that, this test
    // failed 3 times of 30 when it was run alone, before it held the second.
    const arriveLast = holdDrawing("Answer 36");
    arrive();
    // A render of the page, at which React tries again the drawing that waited.
    await user.type(screen.getByLabelText("Message"), "And");
    await waitFor(() => {
      expect(shownIds()?.at(-1)).toBe(inOrder[STEP_BELOW_ENDS - 1]);
    });
    arriveLast();
    await user.type(screen.getByLabelText("Message"), " so");

    await waitFor(() => {
      expect(shownIds()).toEqual(inOrder);
    });
    expect(seen.filter(({ ids }) => !isARunOf(ids, inOrder))).toEqual([]);
    expect(seen.filter(({ offset }) => offset !== PLACE.offset)).toEqual([]);
    expect(
      seen.filter(
        ({ ids }, at) => ids.length - (seen[at - 1]?.ids.length ?? 0) > 20,
      ),
    ).toEqual([]);
    // The page's look waits a second and a half: more than the five seconds a test
    // has may go by on a busy machine.
  }, 15_000);

  it("shows its end, and nothing less, when the newest message is asked for before the step decided next is", async () => {
    layOut();
    // 60 exchanges, so that steps below are still to come after the next one: the
    // place's 10, then steps of 20 below to 120, and above.
    const messages = exchanges(60);
    const inOrder = messages.map(({ id }) => id);
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);
    // From the press on: what is shown at every change, and how far the reader is from
    // the end.
    const seen: { ids: string[]; below: number }[] = [];
    const watching = new MutationObserver(() => {
      if (document.querySelector('[role="log"]') !== null) {
        seen.push({ ids: shownIds() ?? [], below: belowTheReader() });
      }
    });
    // The press comes at the commit of the first step drawn above, in a transition:
    // what an observer of the page is told comes right after a commit's changes, and
    // before that commit's effects, of which one decides the next step below. So the
    // press comes before that decision is made, and the decision's update after the
    // button's.
    let pressed = false;
    const pressing = new MutationObserver((records) => {
      const placed = document
        .querySelector(`[data-message-id="${PLACE.message}"]`)
        ?.closest('[role="log"] > *');
      const above = records
        .flatMap(({ addedNodes }) => [...addedNodes])
        .some(
          (added) =>
            added instanceof Element &&
            added.parentElement?.getAttribute("role") === "log" &&
            placed !== null &&
            placed !== undefined &&
            (added.compareDocumentPosition(placed) &
              Node.DOCUMENT_POSITION_FOLLOWING) !==
              0,
        );
      // The button is on the page all along: it can be pressed while it is displayed.
      const button = document.querySelector<HTMLElement>(
        'button[aria-label="Go to the newest message"]',
      );
      if (above && button !== null && !button.hidden) {
        pressing.disconnect();
        pressed = true;
        watching.observe(document.body, {
          subtree: true,
          childList: true,
          attributes: true,
          attributeFilter: ["hidden"],
        });
        // As the browser sends it, and not inside `act`, which would work through every
        // render and effect it brings before handing back: what the page shows between
        // them is what this is about.
        button.click();
      }
    });
    pressing.observe(document.body, { subtree: true, childList: true });
    onTestFinished(() => {
      pressing.disconnect();
      watching.disconnect();
    });

    window.history.back();

    await waitFor(() => {
      expect(shownIds()).toEqual(inOrder);
    });
    // The control: the press was made at that moment.
    expect(pressed).toBe(true);
    expect(seen.length).toBeGreaterThan(0);
    // One run that ends with the conversation's last message, never nothing, and the
    // reader at the end, at every change from the press on.
    expect(
      seen.filter(
        ({ ids }) =>
          ids.length === 0 ||
          !isARunOf(ids, inOrder) ||
          ids.at(-1) !== inOrder.at(-1),
      ),
    ).toEqual([]);
    expect(seen.filter(({ below }) => below !== 0)).toEqual([]);
  });

  it("opens at its end once its reader went from their place to the newest message", async () => {
    layOut();
    const messages = exchanges(40);
    const { user } = await openAndGoToThePlace(fakeApi(), messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);
    window.history.back();
    await waitFor(() => {
      expect(offsetOf(PLACE.message)).toBe(PLACE.offset);
    });
    await user.click(
      screen.getByRole("button", { name: "Go to the newest message" }),
    );
    await leave(user);
    const below = watch(() =>
      shownMessages().length === 0 ? null : belowTheReader(),
    );

    window.history.back();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    // As without a place: at its end from the first change, its newest first.
    expect(below[0]).toBe(0);
    expect([...new Set(drawnAnswers())]).toEqual([
      ...answers(35, 40),
      ...answers(25, 35),
      ...answers(15, 25),
      ...answers(5, 15),
      ...answers(0, 5),
    ]);
  });

  it("lets the places kept for the tab go as soon as the session changes hands, before a conversation asks for one", async () => {
    layOut();
    const messages = exchanges(40);
    const api = fakeApi().on(SIGN_UP, () =>
      json(201, account({ id: GUEST.id })),
    );
    const { user } = await openAndGoToThePlace(api, messages, {
      afterwards: [stored(messages)],
    });
    await leave(user);
    // The page was left once, and the tab has the place.
    window.dispatchEvent(new Event("pagehide"));
    expect(window.sessionStorage.getItem("actio.places")).not.toBeNull();

    // Signed up from a new chat, which goes back to a new chat: no conversation asks
    // for its place.
    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Sign up" }),
    );
    await user.type(screen.getByLabelText("Email address"), "ada@example.com");
    await user.type(
      screen.getByLabelText("Password", { exact: true }),
      "correct horse battery",
    );
    await user.click(screen.getByRole("button", { name: "Sign up" }));

    await screen.findByRole("link", { name: "Account: ada@example.com" });
    await screen.findByText("What would you like to know?");
    expect(window.sessionStorage.getItem("actio.places")).toBeNull();
  });
});

// A conversation that the page has open already may become another one from a message on:
// a press shows another version of that message, an edit is refused, or a read of the
// conversation finds that another window went on with it. What is new comes in as a stored
// conversation's messages below a place do: a first part in the draw that shows it, and
// the rest below it, a step at a time (ADR 0091, revision "a branch that comes onto the
// page comes in steps").
describe("a long branch that comes onto the page", () => {
  /** A conversation whose question `at` was asked twice, "q" and "r" with its number. The
   * first of the two is followed by the rest of `count` exchanges (`first`), and the other,
   * and all that follows it, says so (`again`, with as many exchanges as asked for). */
  function askedTwice(count: number, at: number) {
    const number = String(at);
    const versions = [`q${number}`, `r${number}`];
    const inTwo = (messages: StoredMessage[]) =>
      messages.map((message) =>
        versions.includes(message.id)
          ? amongVersions(message, versions)
          : message,
      );
    const first = inTwo(exchanges(count));
    const again = (whole: number) => [
      ...first.slice(0, 2 * at),
      ...inTwo(
        Array.from({ length: whole - at }, (_, index) => {
          const its = String(at + index);
          const before = String(at + index - 1);
          return [
            question(
              `r${its}`,
              `Question ${its}, again`,
              index === 0 ? `a${before}` : `b${before}`,
            ),
            answer(`b${its}`, `Answer ${its}, again`, `r${its}`),
          ];
        }).flat(),
      ),
    ];
    return { first, again };
  }

  /** Answers a press that shows a version with the first of `branches` that has it. */
  function branchesOf(...branches: StoredMessage[][]) {
    return (call: Call): Response => {
      const { message_id: version } = call.body as { message_id: string };
      const branch = branches.find((messages) =>
        messages.some(({ id }) => id === version),
      );
      return branch === undefined
        ? problem(404, "This conversation has no such message.")
        : json(200, conversation(RECORDED.conversation, branch));
    };
  }

  /** Press `name`, in the control under the page's `at`th question that has versions. */
  async function press(
    user: UserEvent,
    name: "Previous version" | "Next version",
    at = 0,
  ): Promise<void> {
    const control = screen.getAllByRole("group", {
      name: "Versions of this question",
    })[at];
    await user.click(
      within(control ?? document.body).getByRole("button", { name }),
    );
  }

  /** From now on, note at each change of the page the messages it shows, whether it
   * offers another answer to the last one, which it says at the conversation's end, and
   * whether it offers the way there. A page that shows none is noted too. */
  function watchTheRun() {
    return watch(() => {
      const button = document.querySelector<HTMLElement>(
        'button[aria-label="Go to the newest message"]',
      );
      return button === null
        ? null
        : {
            ids: shownIds() ?? [],
            again: [...document.querySelectorAll('[role="log"] button')].some(
              ({ textContent }) => textContent === "Try again",
            ),
            way: !button.hidden,
            live: log().getAttribute("aria-live"),
          };
    });
  }

  const idsOf = (messages: StoredMessage[]) => messages.map(({ id }) => id);

  /** Let a drawing that waited go on, with a render of the page, at which React tries it
   * again. */
  async function letIn(user: UserEvent, arrive: () => void): Promise<void> {
    arrive();
    await user.type(screen.getByLabelText("Message"), "And");
  }

  /** Open a conversation of `count` exchanges, whose second question was asked twice, and
   * have the short branch of that question on the page, whole: two exchanges, of which the
   * second is the question's other wording. The page opens on that branch (`again`), or on
   * the long one (`first`), and goes to the other by a press. "Previous version" leads to
   * the long branch then. What the server answers that press, and those after it, is
   * `then`: each by the version it asks for, where the test says nothing else. */
  async function onTheShortBranch(
    opensOn: "first" | "again",
    {
      count = 25,
      then,
      api = fakeApi(),
      ...options
    }: {
      count?: number;
      then?: Parameters<FakeApi["on"]>[1][];
      api?: FakeApi;
    } & Parameters<typeof openStored>[2] = {},
  ) {
    const { first, again } = askedTwice(count, 1);
    const short = again(2);
    const asked = then ?? [branchesOf(first, short)];
    api.on(
      BRANCH,
      ...(opensOn === "first" ? [branchesOf(short), ...asked] : asked),
    );
    const page = await openStored(
      api,
      opensOn === "first" ? first : short,
      options,
    );
    if (opensOn === "first") {
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(first));
      });
      await press(page.user, "Next version");
    }
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(short));
    });
    await afterAMoment();
    return { ...page, api, first, short };
  }

  // The first part of a long branch, and then its steps: by the boundaries of the
  // conversation as it came, where it came with that branch (0, 20 and 40 for 50 messages),
  // or by those made for it after the four messages it came with (0, 4, 24 and 44).
  const PLACES: {
    where: string;
    opensOn: "first" | "again";
    lengths: number[];
    waits: string;
  }[] = [
    {
      where: "in a conversation that opened on it",
      opensOn: "first",
      lengths: [20, 40, 50],
      waits: "Answer 20",
    },
    {
      where: "in a conversation that opened on a short one",
      opensOn: "again",
      lengths: [4, 24, 44, 50],
      waits: "Answer 12",
    },
  ];

  it.each(
    PLACES.flatMap((place) => [
      { ...place, how: "", strict: false },
      // React runs the page's updates twice there: still one step at a time.
      { ...place, how: ", under React's StrictMode", strict: true },
    ]),
  )(
    "comes in steps after a press, $where, its first part at once and the rest below it, nothing before it drawn again$how",
    async ({ opensOn, lengths, waits, strict }) => {
      const { first, user, SUSPENDED } = await onTheShortBranch(opensOn, {
        strict,
        suspense: true,
      });
      const before = screen.getAllByRole("article").slice(0, 2);
      drawing.drawn = [];
      // The second step waits, so that each is seen to come by itself: two may be drawn
      // within one task.
      const arrive = holdDrawing(waits);
      const seen = watchTheRun();

      await press(user, "Previous version");

      const whole = idsOf(first);
      await waitFor(() => {
        expect(shownIds()).toEqual(whole.slice(0, lengths[1]));
      });
      await afterAMoment();
      // The page as it was while the next one waits: a step is a transition, which leaves
      // the page alone.
      expect(shownIds()).toEqual(whole.slice(0, lengths[1]));
      expect(screen.queryByText(SUSPENDED)).not.toBeInTheDocument();
      await letIn(user, arrive);
      await waitFor(() => {
        expect(shownIds()).toEqual(whole);
      });
      const since = seen.filter(({ ids }) => ids.includes("q1"));
      expect([...new Set(since.map(({ ids }) => ids.length))]).toEqual(
        // The last two may come within one task.
        since.some(({ ids }) => ids.length === lengths.at(-2))
          ? lengths
          : lengths.toSpliced(-2, 1),
      );
      expect(since.filter(({ ids }) => !isARunOf(ids, whole))).toEqual([]);
      // Until its last message is shown, the end of what is shown isn't the
      // conversation's: nothing is said there, the way to the end is offered, and a
      // screen reader is told nothing of what comes.
      expect(
        since.filter(({ ids, again, way, live }) =>
          ids.length < whole.length
            ? again || !way || live !== "off"
            : !again || live !== null,
        ),
      ).toEqual([]);
      // What was there before it is there still, the same elements, drawn once.
      expect(screen.getAllByRole("article").slice(0, 2)).toEqual(before);
      expect([...new Set(drawnAnswers())]).toEqual(answers(1, 25));
      // All of it stands in the steps' elements, as when the conversation opens on it, and
      // the log ends as ever.
      expect(
        shownMessages().filter(({ parentElement }) => parentElement === log()),
      ).toEqual([]);
      expect(log().lastElementChild).not.toBeVisible();
      expect(log().lastElementChild?.textContent).toBe("");
    },
  );

  /** A conversation that went on on this page past the two messages it was opened with: two
   * questions were asked here, and the second one edited and asked again. That one's first
   * wording leads, by "Previous version", to a branch of `count` exchanges in all: another
   * window had gone on from it. It begins after messages that came on this page and stay,
   * so no step can hold it. */
  async function goneOnHere(count: number) {
    const api = fakeApi().on(
      TURNS,
      () => streamed("answer.sse", "e1"),
      () => streamed("answer.sse", "e2"),
      () => streamed("answer.sse", "e3"),
    );
    const { ask, user } = await openStored(api, exchanges(1));
    await waitFor(() => {
      expect(onThePage()).toHaveLength(2);
    });
    for (const answered of [1, 2]) {
      await ask(user, ASKED);
      await waitFor(() => {
        expect(screen.getAllByText(ECHO)).toHaveLength(answered);
      });
      await screen.findByRole("button", { name: "Send" });
    }
    await user.click(
      screen.getAllByRole("button", { name: "Edit this question" })[2] ??
        document.body,
    );
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => {
      expect(shownIds()?.at(-1)).toBe("e3");
    });
    await screen.findByRole("button", { name: "Send" });
    const [one = "", two = "", edited = ""] = api
      .to(TURNS)
      .map((call) => (call.body as { message: { id: string } }).message.id);
    const long = [
      ...exchanges(1),
      question(one, ASKED, "a0"),
      answer("e1", ECHO, one),
      amongVersions(question(two, ASKED, "e1"), [two, edited]),
      answer("e2", ECHO, two),
      ...exchanges(count).slice(6),
    ];
    api.on(BRANCH, stored(long));
    await afterAMoment();
    drawing.drawn = [];
    return { api, long, user };
  }

  it("that begins after messages that came on this page comes in below them, ten of it at once and then a step at a time, the log's own as they are", async () => {
    const { long, user } = await goneOnHere(25); // 50 messages, the fork at the fifth
    const stay = screen.getAllByRole("article").slice(0, 4);
    const arrive = holdDrawing("Answer 17"); // in the second step after its first part
    const seen = watchTheRun();

    await press(user, "Previous version");

    const whole = idsOf(long);
    await waitFor(() => {
      expect(shownIds()).toEqual(whole.slice(0, 34));
    });
    await afterAMoment();
    expect(shownIds()).toEqual(whole.slice(0, 34));
    await letIn(user, arrive);
    await waitFor(() => {
      expect(shownIds()).toEqual(whole);
    });
    const since = seen.filter(({ ids }) => ids.includes("e2"));
    expect([...new Set(since.map(({ ids }) => ids.length))]).toEqual([
      14, 34, 50,
    ]);
    expect(
      since.filter(({ ids, again, way, live }) =>
        ids.length < whole.length
          ? again || !way || live !== "off"
          : !again || live !== null,
      ),
    ).toEqual([]);
    expect(drawnAnswers()).toEqual(answers(3, 25));
    // The messages that came here have the parent they had, and so has what follows them.
    expect(screen.getAllByRole("article").slice(0, 4)).toEqual(stay);
    expect(
      shownMessages()
        .slice(2)
        .filter(({ parentElement }) => parentElement !== log()),
    ).toEqual([]);
    expect(log().lastElementChild).not.toBeVisible();
  });

  it("that begins after messages that came on this page is drawn to its end at once where the newest message is asked for meanwhile: no step of it can be passed over", async () => {
    const { long, user } = await goneOnHere(25);
    holdDrawing("Answer 10"); // in the first step after its first part
    await press(user, "Previous version");
    await waitFor(() => {
      expect(shownIds()).toEqual(idsOf(long).slice(0, 14));
    });
    await afterAMoment();
    expect(shownIds()).toHaveLength(14);
    // From now on, nothing drawn anew waits.
    drawing.waits = null;

    screen.getByRole("button", { name: "Go to the newest message" }).click();
    await Promise.resolve();

    expect(shownIds()).toEqual(idsOf(long));
    expect(
      screen.queryByRole("button", { name: "Go to the newest message" }),
    ).not.toBeInTheDocument();
  });

  it("fills the window under what was pressed before anything is shown, a step at a time, and no more", async () => {
    layOut();
    const { first, again } = askedTwice(25, 1);
    const api = fakeApi().on(BRANCH, branchesOf(first, again(2)));
    const { user } = await openStored(api, again(2));
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(again(2)));
    });
    await afterAMoment();
    // Its first part is two messages, after the two before it: 400 pixels, in a window of
    // 500. The next step is shown with it, and the one after that waits.
    const arrive = holdDrawing("Answer 12");
    const seen = watch(() =>
      shownIds()?.includes("q1") === true
        ? { shown: shownMessages().length, at: offsetOf("q1") }
        : null,
    );

    await press(user, "Previous version");

    await waitFor(() => {
      expect(seen.length).toBeGreaterThan(0);
    });
    await afterAMoment();
    expect(shownMessages()).toHaveLength(24);
    await letIn(user, arrive);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first));
    });
    // From the first change on, with the question where the other wording of it stood.
    expect(seen[0]).toEqual({ shown: 24, at: -2 * TALL });
    expect(seen.filter(({ at }) => at !== -2 * TALL)).toEqual([]);
  });

  it.each([
    {
      where: "in a conversation that opened on it",
      opensOn: "first" as const,
      waits: "Answer 20", // in the last step
      parts: [20, 40],
    },
    {
      where: "in a conversation that opened on a short one",
      opensOn: "again" as const,
      waits: "Answer 12", // in the second of the steps made for it
      parts: [4, 24],
    },
  ])(
    "gives way to a press for another one while a step of it waits to be drawn, and to one that goes back to it, with nothing missing in what is shown at any time, $where",
    async ({ opensOn, waits, parts: [part = 0, step = 0] }) => {
      const { first, short, user } = await onTheShortBranch(opensOn);
      const arrive = holdDrawing(waits);
      const seen = watchTheRun();
      await press(user, "Previous version");
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(first.slice(0, step)));
      });
      await afterAMoment();

      await press(user, "Next version");

      // Whole at once: nothing of it is held back, though a step of the other still was.
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(short));
      });
      expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
      await afterAMoment();
      expect(onThePage()).toEqual(textsOf(short));

      await press(user, "Previous version");

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(first.slice(0, step)));
      });
      await letIn(user, arrive);
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(first));
      });
      expect(
        seen.filter(
          ({ ids }) =>
            ids.length === 0 ||
            (!isARunOf(ids, idsOf(first)) && !isARunOf(ids, idsOf(short))),
        ),
      ).toEqual([]);
      // Again in steps: its first part, by itself, both times it came.
      expect(
        seen
          .filter(({ ids }, at) => {
            const before = seen[at - 1]?.ids ?? idsOf(short);
            return !before.includes("q1") && ids.includes("q1");
          })
          .map(({ ids }) => ids.length),
      ).toEqual([part, part]);
    },
  );

  /** Once the page shows `length` messages, do what `act` says, at the very commit that
   * shows them: what an observer of the page is told comes right after a commit's changes,
   * and before that commit's effects, of which one decides the next step. So what `act`
   * brings about comes first, and the step that was decided for what was there before
   * after it. The step after that commit's has to wait for a drawing: two can be drawn in
   * one task, and then no observer sees the first alone. From then on, `seen` has what
   * `watchTheRun` notes at each change. */
  function atTheCommitOf(length: number, act: () => void) {
    const after: { seen: ReturnType<typeof watchTheRun>; acted: boolean } = {
      seen: [],
      acted: false,
    };
    const waiting = new MutationObserver(() => {
      if (shownIds()?.length === length) {
        waiting.disconnect();
        after.acted = true;
        after.seen = watchTheRun();
        act();
      }
    });
    waiting.observe(document.body, { subtree: true, childList: true });
    onTestFinished(() => {
      waiting.disconnect();
    });
    return after;
  }

  /** Whether message `id` comes onto the page before any task but this one has run, and so
   * before the effects of the commit that this is called at, which are a task of their
   * own. */
  async function comesInThisTask(id: string): Promise<boolean> {
    for (let turn = 0; turn < 500; turn++) {
      await Promise.resolve();
      if (shownIds()?.includes(id) === true) {
        return true;
      }
    }
    return false;
  }

  it.each([
    {
      where: "in a conversation that opened on it",
      opensOn: "first" as const,
      // Ten messages, and steps of twenty: the second waits, and then the third.
      shown: [30, 50] as const,
      waits: ["Answer 20", "Answer 30"] as const,
    },
    {
      where: "in a conversation that opened on a short one",
      opensOn: "again" as const,
      // Four messages, and steps of twenty that were made for it.
      shown: [24, 44] as const,
      waits: ["Answer 15", "Answer 25"] as const,
    },
  ])(
    "leaves a short branch whole that comes while it is coming in, though its next step is decided only after that, $where",
    async ({ opensOn, shown, waits }) => {
      // Nothing of the short branch is held back, so that nothing is decided after it that
      // would put right what a late step of the long one did.
      const { first, again } = askedTwice(60, 1);
      const back = later(branchesOf(again(2)));
      const { short, user } = await onTheShortBranch(opensOn, {
        count: 60,
        then: [branchesOf(first), back.answer],
      });
      const arrive = holdDrawing(waits[0]);
      await press(user, "Previous version");
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(first.slice(0, shown[0])));
      });
      await press(user, "Next version");
      holdDrawing(waits[1]);
      const inTime: Promise<boolean>[] = [];
      const after = atTheCommitOf(shown[1], () => {
        back.release();
        inTime.push(comesInThisTask("r1"));
      });

      arrive();

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(short));
      });
      await afterAMoment();
      expect(await Promise.all(inTime)).toEqual([true]);
      // At every change since it came: whole, with what is said at its end, and no way
      // there to offer.
      const since = after.seen.filter(({ ids }) => ids.includes("r1"));
      expect(since).not.toEqual([]);
      expect(since).toEqual(
        since.map(() => ({
          ids: idsOf(short),
          again: true,
          way: false,
          live: null,
        })),
      );
      expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
      expect(
        screen.queryByRole("button", { name: "Go to the newest message" }),
      ).not.toBeInTheDocument();
    },
  );

  it("is at its end once the newest message was asked for, though its last step is decided only after that, and what is above comes in only while the reader is still", async () => {
    // The clock stands still: a reader who scrolled is never still until it moves.
    const clock = clockAt();
    const { first, user } = await onTheShortBranch("first"); // steps at 0, 20 and 40
    const arrive = holdDrawing("Answer 10"); // in the second
    await press(user, "Previous version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(0, 20)));
    });
    fireEvent.wheel(scroller(), { deltaY: -100 });
    // At the second step's commit the last one is still to be decided, and it waits. Every
    // step above is drawn: once the end is asked for, nothing is left to decide.
    holdDrawing("Answer 20");
    const after = atTheCommitOf(40, () => {
      // From now on, nothing drawn anew waits.
      drawing.waits = null;
      document
        .querySelector<HTMLElement>(
          'button[aria-label="Go to the newest message"]',
        )
        ?.click();
    });

    arrive();

    await waitFor(() => {
      expect(after.acted).toBe(true);
    });
    await afterAMoment();
    // The last step alone, at every change: those above are drawn, and not shown.
    expect(onThePage()).toEqual(textsOf(first.slice(40)));
    expect(after.seen).not.toEqual([]);
    expect(after.seen.map(({ ids }) => ids)).toEqual(
      after.seen.map(() => idsOf(first).slice(40)),
    );

    clock.advance(STILL_AFTER_MS);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first));
    });
  });

  it("is at its end once the newest message was asked for, though the next of what follows messages that came on this page is decided only after that", async () => {
    const { long, user } = await goneOnHere(35); // 70 messages: 14, 34 and 54 are shown first
    const arrive = holdDrawing("Answer 10");
    await press(user, "Previous version");
    await waitFor(() => {
      expect(shownIds()).toEqual(idsOf(long).slice(0, 14));
    });
    holdDrawing("Answer 18"); // in the step after the next
    const after = atTheCommitOf(34, () => {
      drawing.waits = null;
      document
        .querySelector<HTMLElement>(
          'button[aria-label="Go to the newest message"]',
        )
        ?.click();
    });

    arrive();

    await waitFor(() => {
      expect(after.acted).toBe(true);
    });
    await afterAMoment();
    expect(shownIds()).toEqual(idsOf(long));
    expect(after.seen).not.toEqual([]);
    expect(
      after.seen.filter(({ ids, way }) => ids.length < long.length || way),
    ).toEqual([]);
  });

  it("is shown from its own first part on where the step decided next for the one before it is decided only after it came", async () => {
    // Two long branches of 60 exchanges. While the first comes in, the way to the other is
    // pressed, and the server's answer is there at the commit of a step.
    const { first, again } = askedTwice(60, 1);
    const other = again(60);
    const waiting = later(branchesOf(other));
    const api = fakeApi().on(
      BRANCH,
      branchesOf(other),
      branchesOf(first),
      waiting.answer,
    );
    const { user } = await openStored(api, first);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first));
    });
    await press(user, "Next version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(other));
    });
    // Its first part is ten messages here, and its steps twenty each. The second of them
    // waits, until the press is made.
    const arrive = holdDrawing("Answer 20");
    await press(user, "Previous version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(0, 30)));
    });
    await press(user, "Next version");
    holdDrawing("Answer 30"); // in the step after the next
    const inTime: Promise<boolean>[] = [];
    let arriveLast: () => void = () => undefined;
    const after = atTheCommitOf(50, () => {
      // Of the other branch the second step waits as well: with more than one taken after
      // its first part, none would be there.
      arriveLast = holdDrawing("Answer 15, again");
      waiting.release();
      inTime.push(comesInThisTask("r1"));
    });

    arrive();

    await waitFor(() => {
      expect(shownIds()).toEqual(idsOf(other).slice(0, 30));
    });
    await afterAMoment();
    expect(shownIds()).toEqual(idsOf(other).slice(0, 30));
    await letIn(user, arriveLast);
    await waitFor(() => {
      expect(shownIds()).toEqual(idsOf(other));
    });
    expect(await Promise.all(inTime)).toEqual([true]);
    const since = after.seen
      .map(({ ids }) => ids)
      .filter((ids) => !isARunOf(ids, idsOf(first)));
    expect(since[0]).toEqual(idsOf(other).slice(0, 10));
    expect(since.filter((ids) => !isARunOf(ids, idsOf(other)))).toEqual([]);
  });

  it("is told by its messages' ids: a read that says the messages that arrived on this page otherwise than the page has them holds none back", async () => {
    // Thirteen questions asked on the page, each answered but the last, whose model fails:
    // the page reads the conversation then. Of the 25 messages after its two first, more
    // than a step holds, the page has each otherwise than the read says it.
    const asked = 13;
    const api = fakeApi().on(
      TURNS,
      ...Array.from(
        { length: asked - 1 },
        (_, index) => () => streamed("answer.sse", `e${String(index)}`),
      ),
      () => streamed("model_unavailable.sse"),
    );
    const sentAs = () =>
      api
        .to(TURNS)
        .map((call) => (call.body as { message: { id: string } }).message.id);
    const read = () => [
      ...exchanges(1),
      ...sentAs().flatMap((id, index) => [
        // Of the first of them the server knows another version, which the page doesn't.
        amongVersions(
          question(id, ASKED, index === 0 ? "a0" : `e${String(index - 1)}`),
          index === 0 ? [id, "elsewhere"] : [id],
        ),
        ...(index < asked - 1 ? [answer(`e${String(index)}`, ECHO, id)] : []),
      ]),
    ];
    const { ask, user } = await openStored(api, exchanges(1), {
      afterwards: [
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              read(),
              turn({ status: "failed", error: "model_missing" }),
            ),
          ),
      ],
    });
    await waitFor(() => {
      expect(onThePage()).toHaveLength(2);
    });
    for (let answered = 1; answered < asked; answered++) {
      await ask(user, ASKED);
      await waitFor(() => {
        expect(screen.getAllByText(ECHO)).toHaveLength(answered);
      });
      await screen.findByRole("button", { name: "Send" });
    }
    const seen = watchTheRun();

    await ask(user, ASKED);

    expect(
      await screen.findByText("The model isn't on its server."),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(shownIds()).toEqual(idsOf(read()));
    // The control: what the read says of them is on the page.
    expect(
      screen.getByRole("group", { name: "Versions of this question" }),
    ).toHaveTextContent("1 of 2");
    expect(
      seen.filter(({ ids, live }) => ids.length < 2 * asked || live !== null),
    ).toEqual([]);
  });

  describe("after an edit that is refused", () => {
    /** Open the conversation of `messages`, edit its message `at`, a question, and send it,
     * which the server refuses, once the test says so (`refusal`). */
    async function refusing(messages: StoredMessage[], at: number) {
      const page = layOut();
      const refusal = later(() =>
        problem(429, "Another answer is still being written."),
      );
      const api = fakeApi().on(TURNS, refusal.answer);
      const { user } = await openStored(api, messages, {
        afterwards: [stored(messages)],
      });
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      await thePageListens();
      const edit = screen.getAllByRole("button", {
        name: "Edit this question",
      })[at / 2];
      await user.click(edit ?? document.body);
      const box = screen.getByLabelText("Message");
      await user.clear(box);
      await user.type(box, ASKED);
      await user.click(screen.getByRole("button", { name: "Send" }));
      expect(onThePage().at(-1)).toBe(ASKED);
      page.resized();
      const asked = shownIds()?.at(-1) ?? "";
      return {
        ...page,
        api,
        box,
        messages,
        stood: offsetOf(asked),
        refusal,
        user,
      };
    }

    it("brings what followed an early question back in steps, that question where the new one stood, and its words in the box", async () => {
      // "Question 12", the 25th message, in the second step of the conversation's.
      const at = 24;
      const { box, messages, refusal, resized, stood, user } = await refusing(
        exchanges(40),
        at,
      );
      // The new question is the last thing in the window, and what follows is held back at
      // the first step after the one it is in.
      expect(stood).toBe(-(ROOM - TALL));
      const arrive = holdDrawing("Answer 15");
      const seen = watch(() =>
        shownIds()?.includes("q12") === true
          ? { shown: shownIds() ?? [], at: offsetOf("q12") }
          : null,
      );

      refusal.release();

      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages.slice(0, 30)));
      });
      resized();
      expect(offsetOf("q12")).toBe(stood);
      expect(
        screen.getByRole("button", { name: "Go to the newest message" }),
      ).toBeVisible();
      expect(box).toHaveValue(ASKED);
      expect(
        screen.getByRole("button", { name: "Cancel the edit" }),
      ).toBeVisible();

      arrive();
      await user.type(box, " so");
      await waitFor(() => {
        expect(onThePage()).toEqual(textsOf(messages));
      });
      resized();
      expect(offsetOf("q12")).toBe(stood);
      expect(seen[0]?.shown).toEqual(idsOf(messages).slice(0, 30));
      expect(seen.filter(({ at }) => at !== stood)).toEqual([]);
      expect(
        screen.getByRole("button", { name: "Go to the newest message" }),
      ).toBeVisible();
    });

    it.each([
      {
        how: "stands in the window with its short answer, at the conversation's end, which is followed as it was",
        text: "Answer 39",
        // The question and its answer, the last 200 pixels of a window of 500.
        at: -(ROOM - 2 * TALL),
        below: 0,
      },
      {
        how: "stands where the new one stood where its answer is higher than the window, and the end isn't gone to",
        // Twelve paragraphs, 600 pixels.
        text: [
          "Answer 39",
          ...Array.from({ length: 11 }, () => "goes on"),
        ].join("\n\n"),
        at: -(ROOM - TALL),
        below: 12 * PARAGRAPH,
      },
    ])(
      "the conversation's last question, at once with its answer, $how",
      async ({ text, at, below }) => {
        const { messages, refusal, resized, stood } = await refusing(
          [...exchanges(40).slice(0, -1), answer("a39", text, "q39")],
          78,
        );
        expect(stood).toBe(-(ROOM - TALL));
        const seen = watch(() =>
          shownIds()?.includes("q39") === true
            ? { shown: shownIds() ?? [], at: offsetOf("q39") }
            : null,
        );

        refusal.release();

        await waitFor(() => {
          expect(onThePage()).toEqual(textsOf(messages));
        });
        expect(seen[0]).toEqual({ shown: idsOf(messages), at });
        resized();
        expect(offsetOf("q39")).toBe(at);
        expect(belowTheReader()).toBe(below);
        // Whether the reader was put at the end: they are offered the way there otherwise.
        const way = screen.queryByRole("button", {
          name: "Go to the newest message",
        });
        if (below === 0) {
          expect(way).not.toBeInTheDocument();
        } else {
          expect(way).toBeVisible();
        }
      },
    );
  });

  it("is no more than the question that stood at its end, where one sent in that one's place is refused: a reader at the end is at it still, with what is said there", async () => {
    // The conversation ends with a question whose answer was stopped before its first word.
    const { resized, windowOf } = layOut();
    const messages = [...exchanges(25), question("q25", "Question 25", "a24")];
    const stopped = turn({ status: "stopped", finish_reason: null });
    const refusal = later(() =>
      problem(429, "Another answer is still being written."),
    );
    const api = fakeApi().on(TURNS, refusal.answer);
    const { ask, user } = await openStored(api, messages, {
      unanswered: stopped,
      afterwards: [
        () => json(200, conversation(RECORDED.conversation, messages, stopped)),
      ],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    await ask(user, ASKED);
    expect(onThePage().at(-1)).toBe(ASKED);
    resized();
    expect(belowTheReader()).toBe(0);
    // What the page says of the refusal, and the words back in the box, take from the
    // window's height. Where the other one stood, the question would still be in it, in
    // part, and the end below it.
    windowOf(ROOM - 50);

    refusal.release();

    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    expect(belowTheReader()).toBe(0);
    expect(offsetOf("q25")).toBe(-(ROOM - 50 - TALL));
    expect(
      await screen.findByRole("button", { name: "Try again" }),
    ).toBeVisible();
    // Followed still: the notice of how its turn ended has a height in a browser.
    windowOf(ROOM - 150);
    resized();
    expect(belowTheReader()).toBe(0);
  });

  it("that another window went on with takes a reader who was at the end along with none of its steps", async () => {
    const { resized } = layOut();
    const messages = exchanges(45);
    // Another window asked twenty questions meanwhile. The page has the first 50 messages,
    // and the question it sends now, which the server refuses.
    const mine = messages.slice(0, 50);
    const refusal = later(() =>
      problem(429, "Another answer is still being written."),
    );
    const api = fakeApi().on(TURNS, refusal.answer);
    const { ask, user } = await openStored(api, mine, {
      afterwards: [stored(messages)],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(mine));
    });
    await ask(user, ASKED);
    resized();
    expect(belowTheReader()).toBe(0);
    const stood = offsetOf(shownIds()?.at(-1) ?? "");
    const arrive = holdDrawing("Answer 35");
    const seen = watch(() => offsetOf("q25"));

    refusal.release();

    // The first step made for them, "Question 25" where the refused question stood.
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages.slice(0, 70)));
    });
    resized();
    await letIn(user, arrive);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(messages));
    });
    resized();
    expect(offsetOf("q25")).toBe(stood);
    expect(seen.filter((at) => at !== stood)).toEqual([]);
  });

  it.each([
    {
      where: "in a conversation that opened on it",
      opensOn: "first" as const,
      room: ROOM,
      // The last of its steps, which fills the window.
      from: 40,
    },
    {
      where: "in a conversation that opened on a short one",
      opensOn: "again" as const,
      room: ROOM,
      // The last of the steps made for it, six messages.
      from: 44,
    },
    {
      where: "with as many steps as fill a higher window",
      opensOn: "again" as const,
      room: 700,
      from: 24,
    },
  ])(
    "shows its end in the task of the press on the way to the newest message while it still comes in, draws no more for that, and brings the rest in above, $where",
    async ({ opensOn, room, from }) => {
      const { resized } = layOut({ room });
      const { first, user } = await onTheShortBranch(opensOn);
      holdDrawing("Answer 12"); // the 26th message
      await press(user, "Previous version");
      await waitFor(() => {
        expect(shownIds()).toContain("q1");
      });
      await afterAMoment();
      expect(onThePage().length).toBeLessThan(26);
      const seen = watchTheRun();
      const shownFrom = watchShowing();
      drawing.drawn = [];
      // From now on, nothing drawn anew waits.
      drawing.waits = null;

      screen.getByRole("button", { name: "Go to the newest message" }).click();
      await Promise.resolve();

      expect(shownIds()).toEqual(idsOf(first).slice(from));
      expect(drawnAnswers().toSorted()).toEqual(
        answers(from / 2, 25).toSorted(),
      );
      expect(belowTheReader()).toBe(0);
      await waitFor(() => {
        expect(shownIds()).toEqual(idsOf(first));
      });
      // A step at a time, the nearest first.
      expect(shownFrom.length).toBeGreaterThan(1);
      expect(shownFrom.at(-1)).toBe("Question 0");
      resized();
      expect(belowTheReader()).toBe(0);
      expect(
        seen.filter(
          ({ ids }) => !isARunOf(ids, idsOf(first)) || ids.at(-1) !== "a24",
        ),
      ).toEqual([]);
      expect(
        screen.queryByRole("button", { name: "Go to the newest message" }),
      ).not.toBeInTheDocument();
    },
  );

  it("takes a question while it still comes in, after its last message, with its end shown at once and the rest coming in above", async () => {
    const { resized } = layOut();
    const { api, first, user } = await onTheShortBranch("again", {
      api: fakeApi().on(TURNS, () => streamed("answer.sse")),
    });
    holdDrawing("Answer 12"); // in the second of the steps made for it
    await press(user, "Previous version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(0, 24)));
    });
    await user.type(screen.getByLabelText("Message"), ASKED);
    await afterAMoment();
    expect(onThePage()).toHaveLength(24);
    const seen = watchTheRun();
    drawing.drawn = [];
    // From now on, nothing drawn anew waits.
    drawing.waits = null;

    screen.getByRole("button", { name: "Send" }).click();
    await Promise.resolve();

    expect(onThePage()).toEqual([...textsOf(first.slice(44)), ASKED]);
    expect(screen.getByText("Waiting for the model…")).toBeVisible();
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Send" });
    expect(posted(api).parent_id).toBe("a24");
    const whole = [
      ...idsOf(first),
      posted(api).message?.id ?? "",
      RECORDED.answer,
    ];
    await waitFor(() => {
      expect(shownIds()).toEqual(whole);
    });
    // At the first change that has it: its question, after the last of the steps, and that
    // step alone with it, which fills the window. What is above comes a step at a time.
    const since = seen.filter(({ ids }) => ids.includes(whole[50] ?? ""));
    expect(since[0]?.ids).toEqual(whole.slice(44, 51));
    expect(since.filter(({ ids }) => !isARunOf(ids, whole))).toEqual([]);
    expect(drawnAnswers().slice(0, 3)).toEqual(answers(22, 25));
    resized();
    expect(belowTheReader()).toBe(0);
  });

  it("draws none of what is held back of it for an edit of a question before that", async () => {
    const { first, again } = askedTwice(25, 1);
    const api = fakeApi()
      .on(BRANCH, branchesOf(first, again(2)))
      .on(TURNS, () => streamed("answer.sse"));
    const { user } = await openStored(api, again(2));
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(again(2)));
    });
    // The first step after its first part never comes.
    holdDrawing("Answer 2");
    await press(user, "Previous version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(0, 4)));
    });
    await user.click(
      screen.getAllByRole("button", { name: "Edit this question" })[1] ??
        document.body,
    );
    const box = screen.getByLabelText("Message");
    await user.clear(box);
    await user.type(box, ASKED);

    screen.getByRole("button", { name: "Send" }).click();
    await Promise.resolve();

    expect(onThePage()).toEqual(["Question 0", "Answer 0", ASKED]);
    expect(screen.getByText("Waiting for the model…")).toBeVisible();
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Send" });
    await afterAMoment();
    expect(onThePage()).toEqual(["Question 0", "Answer 0", ASKED, ECHO]);
    expect(
      drawnAnswers().filter((text) => answers(2, 25).includes(text)),
    ).toEqual([]);
  });

  it("that begins above what is shown, in a step that isn't drawn, is shown from that step on", async () => {
    const { first, again } = askedTwice(25, 1);
    const other = again(25);
    // Its older messages are never drawn: the last ten alone are on the page.
    holdDrawing("Answer 10");
    const api = fakeApi().on(TURNS, () =>
      problem(429, "Another answer is still being written."),
    );
    const { ask, user } = await openStored(api, first, {
      // Another window shows the other wording of "Question 1" by now.
      afterwards: [stored(other)],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(40)));
    });
    await user.type(screen.getByLabelText("Message"), " ");
    const seen = watchTheRun();
    const arrive = holdDrawing("Answer 10, again");

    await ask(user, ASKED);

    await waitFor(() => {
      expect(shownIds()).toContain("r1");
    });
    await afterAMoment();
    expect(onThePage()).toEqual(textsOf(other.slice(0, 20)));
    arrive();
    await user.type(screen.getByLabelText("Message"), " so");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(other));
    });
    const since = seen.filter(({ ids }) => ids.includes("r1"));
    expect(since.filter(({ ids }) => !isARunOf(ids, idsOf(other)))).toEqual([]);
    expect(seen.filter(({ ids }) => ids.length === 0)).toEqual([]);
  });

  it("that begins in what is still held back below draws nothing new of it for that", async () => {
    // While "Question 1"'s first branch comes in, a press asks for a version that is gone,
    // and the conversation is read again: another window worded "Question 15" otherwise.
    const { first, again } = askedTwice(25, 1);
    const reworded = [
      ...first.slice(0, 30),
      ...askedTwice(25, 15).again(25).slice(30),
    ];
    const api = fakeApi().on(
      BRANCH,
      branchesOf(again(2)),
      branchesOf(first),
      () => problem(404, "This conversation has no such message."),
    );
    const { user } = await openStored(api, first, {
      afterwards: [stored(reworded)],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first));
    });
    await press(user, "Next version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(again(2)));
    });
    const arrive = holdDrawing("Answer 10"); // in the step after the first part
    await press(user, "Previous version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(0, 20)));
    });
    drawing.drawn = [];
    const seen = watchTheRun();

    await press(user, "Next version");

    expect(
      await screen.findByText("This conversation has no such message."),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(onThePage()).toEqual(textsOf(first.slice(0, 20)));
    expect(drawnAnswers()).toEqual([]);
    await letIn(user, arrive);
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(reworded));
    });
    expect(seen.filter(({ ids }) => !isARunOf(ids, idsOf(reworded)))).toEqual(
      [],
    );
  });

  it("leaves nothing held back where the conversation turns out to be gone while it comes in", async () => {
    const { first, again } = askedTwice(25, 1);
    const gone = () => problem(404, "No such conversation.");
    const api = fakeApi()
      .on(BRANCH, branchesOf(first), gone)
      .on(TURNS, () => streamed("answer.sse"));
    const { ask, user } = await openStored(api, again(2), {
      afterwards: [gone],
    });
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(again(2)));
    });
    // The first step after its first part never comes.
    holdDrawing("Answer 2");
    await press(user, "Previous version");
    await waitFor(() => {
      expect(onThePage()).toEqual(textsOf(first.slice(0, 4)));
    });
    expect(log()).toHaveAttribute("aria-live", "off");
    const seen = watchTheRun();

    await press(user, "Next version");

    expect(
      await screen.findByText("What would you like to know?"),
    ).toBeInTheDocument();
    // At once, and not when the steps have run down: from the first change on that has the
    // empty page.
    const since = seen.slice(seen.findIndex(({ ids }) => ids.length === 0));
    expect(since[0]).toEqual({ ids: [], again: false, way: false, live: null });
    expect(since.filter(({ way, live }) => way || live !== null)).toEqual([]);
    await ask(user, ASKED);
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(onThePage()).toEqual([ASKED, ECHO]);
  });

  it("leaves nothing held back either of one that begins after messages that came on this page, where the conversation turns out to be gone while it comes in", async () => {
    const { api, long, user } = await goneOnHere(25);
    const gone = () => problem(404, "No such conversation.");
    api.on(BRANCH, stored(long), gone).on(CONVERSATION, gone);
    // The first step after its first part never comes: what follows the log's own
    // messages is held back from the fifteenth message on.
    holdDrawing("Answer 10");
    await press(user, "Previous version");
    await waitFor(() => {
      expect(shownIds()).toEqual(idsOf(long).slice(0, 14));
    });
    await afterAMoment();
    expect(log()).toHaveAttribute("aria-live", "off");
    const seen = watchTheRun();

    await press(user, "Next version");

    expect(
      await screen.findByText("What would you like to know?"),
    ).toBeInTheDocument();
    // At once, and not a step later: from the first change on that has the empty page.
    const since = seen.slice(seen.findIndex(({ ids }) => ids.length === 0));
    expect(since[0]).toEqual({ ids: [], again: false, way: false, live: null });
    expect(since.filter(({ way, live }) => way || live !== null)).toEqual([]);
  });
});

/** The block of a message shown that says `text`, as the stand-in draws a text of
 * several paragraphs. */
function blockNamed(text: string): Element | undefined {
  return shownMessages()
    .flatMap(blocksOf)
    .find((block) => block.textContent === text);
}

/** How far below the top of the block that says `text` the top of the screen is, in
 * pixels: nothing while it isn't shown. */
function blockOffsetOf(text: string): number | null {
  const block = blockNamed(text);
  return block === undefined
    ? null
    : scroller().getBoundingClientRect().top -
        block.getBoundingClientRect().top;
}

/** The ids of the messages shown, from the top: nothing while none is. */
function shownIds(): string[] | null {
  const ids = shownMessages().map(({ dataset }) => dataset.messageId ?? "");
  return ids.length === 0 ? null : ids;
}

/** Whether `shown` is one run of `whole`, in its order, with nothing missing inside. */
function isARunOf(shown: string[], whole: string[]): boolean {
  const from = whole.indexOf(shown[0] ?? "");
  return (
    from !== -1 && shown.every((one, index) => whole[from + index] === one)
  );
}
