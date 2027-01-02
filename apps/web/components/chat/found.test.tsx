// What a press on a row of what a search found leads to (ADR 0018, revision "a press on what
// was found leads to its message"): the conversation, read anew and opened at the message
// that was found, on that message's branch, with the message set apart, also where the
// conversation is on the page already. Driven as a person would, through the box that
// searches, against the fake API (tests/fake-api.ts).
//
// The search itself, and what its rows say, is components/sidebar/search.test.tsx's. How a
// conversation opens at a place, a step at a time, is components/chat/newest-first.test.tsx's.
// What the line around the message looks like is no test's: the simulated page has no
// styles. And that the message stands in view, in a real browser, is e2e/search.spec.ts's:
// where it stands here goes by sizes made up (`layOut`).
import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { FoundMessage, StoredMessage, Turn } from "@/lib/api/client";
import {
  account,
  amongVersions,
  answer,
  conversation,
  fakeApi,
  foundConversation,
  foundMessage,
  foundPage,
  GUEST,
  heldAfter,
  json,
  later,
  listed,
  nothing,
  pieces,
  problem,
  question,
  sentByHand,
  streamed,
  summary,
  turn,
} from "@/tests/fake-api";
import type { Answer, Call, FakeApi } from "@/tests/fake-api";
import { ask, narrowWindow } from "@/tests/open";
import { thePageBeforeIsGone } from "@/tests/page";
import { RECORDED } from "@/tests/recorded";

const SEARCH = "POST /api/conversations/search";
const LIST = "GET /api/conversations";
const CONVERSATION = "GET /api/conversations/*";
const BRANCH = "PUT /api/conversations/*/branch";
const TURNS = "POST /api/conversations/*/turns";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const CANCEL = "POST /api/conversations/*/turns/*/cancel";
const SESSION = "POST /api/session/guest";
const LOG_OUT = "DELETE /api/session";

// Two stored conversations, by the names the list has for them.
const BIKES = "01900000-0000-7000-8000-0000000000c5";
const BREAD = "01900000-0000-7000-8000-0000000000c6";

const EMPTY = "What would you like to know?";
const MISSING =
  "This conversation doesn’t exist, or belongs to another session.";

/** A question, and its recorded answer (`answer.sse`). */
const SKY = "Why is the sky blue?";
const ECHO = "Echo: Why is the sky blue?";

/** A conversation of `count` exchanges: "Question 0", "Answer 0", and so on, by the ids `q0`,
 * `a0`, each following the one before. */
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

/** The conversation about bikes, as long as one that is drawn in several steps: 50 messages. */
const LONG = exchanges(25);

/** The conversation about bikes, as the API answers it: with these messages. */
function bikes(
  messages: StoredMessage[],
  unanswered: Turn | null = null,
): Answer {
  return () => json(200, conversation(BIKES, messages, unanswered));
}

const bread = conversation(BREAD, [
  question("bread-q", "Does it need yeast?"),
  answer("bread-a", "Not a sourdough.", "bread-q"),
]);

/** The message `id` of a conversation, as a search finds it: an answer's words. */
function anAnswer(id: string): FoundMessage {
  return foundMessage("What *was* said", { id, role: "assistant" });
}

/** What a search finds: the conversation about bikes, by `message` of it, or by its title
 * alone where that is `null`, and the one about bread, by its answer. */
function finding(message: FoundMessage | null): Answer {
  return () =>
    json(
      200,
      foundPage([
        foundConversation(BIKES, "Bikes", {
          title_found: message === null ? pieces("*Bikes*") : [],
          message,
        }),
        foundConversation(BREAD, "Bread", { message: anAnswer("bread-a") }),
      ]),
    );
}

/** The fake API with the two conversations, listed, whose every search finds `message`
 * (`finding`). The one about bikes is answered as `reads` say it, one reading after another,
 * the last of them from then on. Another branch of it can be asked for only where a test
 * says what that is answered: any other test fails at such a request. */
function withTwo(message: FoundMessage | null, ...reads: Answer[]): FakeApi {
  const all = reads.length === 0 ? [bikes(LONG)] : reads;
  let read = 0;
  return fakeApi()
    .on(LIST, () =>
      json(200, listed([summary(BIKES, "Bikes"), summary(BREAD, "Bread")])),
    )
    .on(SEARCH, finding(message))
    .on(CONVERSATION, (call) => {
      if (call.path.endsWith(BREAD)) {
        return json(200, bread);
      }
      const said = all[Math.min(read, all.length - 1)];
      read += 1;
      return (said ?? bikes(LONG))(call);
    });
}

/** How often the page read the conversation `id`. */
function reads(api: FakeApi, id = BIKES): number {
  return api.to(CONVERSATION).filter(({ path }) => path.endsWith(id)).length;
}

/** What the page asked about the conversation about bikes, in order: `GET`, or `PUT` with the
 * message whose branch it asked for. */
function askedOfBikes(api: FakeApi): string[] {
  return api.calls
    .filter(({ path }) => path.includes(BIKES))
    .map(({ method, body }: Call) =>
      method === "PUT"
        ? `PUT ${(body as { message_id: string }).message_id}`
        : method,
    );
}

/** The messages of the conversation that are drawn, by their ids, from the top: those that
 * are out of sight among them. */
function drawn(): (string | undefined)[] {
  return Array.from(
    document.querySelectorAll<HTMLElement>('[role="log"] article'),
    (message) => message.dataset.messageId,
  );
}

/** What is set apart in the conversation: each message that says anything of being the
 * current one, by its id, with what it says. */
function setApart(): (string | null | undefined)[][] {
  return Array.from(
    document.querySelectorAll<HTMLElement>(
      '[role="log"] [aria-current], [role="log"][aria-current]',
    ),
    (each) => [each.dataset.messageId, each.getAttribute("aria-current")],
  );
}

/** The message `id`, set apart, and no other. */
const alone = (id: string) => [[id, "true"]];

/** Open the app at `path` from modules loaded anew, as a page that was just loaded: where a
 * reader left a conversation is kept in the page's memory, and would be there for the next
 * test. */
async function open(
  path = "/",
  options: { strict?: boolean; onCommit?: () => void } = {},
): Promise<UserEvent> {
  thePageBeforeIsGone();
  vi.resetModules();
  const page = await import("@/tests/open");
  return page.open(path, options);
}

function theBox(): HTMLElement {
  return screen.getByRole("searchbox", { name: "Search the conversations" });
}

/** The found row of the conversation the list calls `name`. */
function row(name: "Bikes" | "Bread"): HTMLElement {
  return within(
    screen.getByRole("list", { name: "Conversations found" }),
  ).getByRole("link", { name: new RegExp(`^${name}`) });
}

/** Search, once the list is there, and wait for the rows. What is searched for says nothing
 * here: every search of a test finds the same. */
async function search(user: UserEvent): Promise<void> {
  await screen.findByRole("link", { name: "Bread" });
  await user.click(theBox());
  await user.paste("was");
  await user.keyboard("{Enter}");
  await screen.findByRole("list", { name: "Conversations found" });
}

/** Empty the search's box, by which the list is back, and open the conversation it calls
 * `name` by its row there. */
async function openFromTheList(
  user: UserEvent,
  name: "Bikes" | "Bread",
): Promise<void> {
  const clear = screen.queryByRole("button", { name: "Clear the search" });
  if (clear !== null) {
    await user.click(clear);
  }
  await user.click(await screen.findByRole("link", { name }));
}

/** Notes which messages are drawn, each time that changes, and which of them is set apart
 * then: `onCommit` is `open`'s, by which it looks at each draw of the page. */
function noteDraws(): {
  onCommit: () => void;
  draws: {
    messages: (string | undefined)[];
    apart: ReturnType<typeof setApart>;
  }[];
} {
  const draws: ReturnType<typeof noteDraws>["draws"] = [];
  return {
    draws,
    onCommit: () => {
      const messages = drawn();
      if (
        messages.length > 0 &&
        draws.at(-1)?.messages.join() !== messages.join()
      ) {
        draws.push({ messages, apart: setApart() });
      }
    },
  };
}

/** Give the page a moment, when nothing is to change: whatever it does with what arrived
 * takes it milliseconds. */
async function afterAMoment(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, 100);
      }),
  );
}

/** The page is left for good, and is told so. */
function leaveThePage(): void {
  act(() => {
    window.dispatchEvent(
      new PageTransitionEvent("pagehide", { persisted: false }),
    );
  });
}

/** What the tab holds of the places, by conversation: nothing where it holds none. */
function placesInTheTab(): unknown {
  const text = window.sessionStorage.getItem("actio.places");
  return text === null
    ? null
    : (JSON.parse(text) as { places: unknown }).places;
}

/** How high each message is, and the room for them in the window, in pixels, on a page that
 * is laid out (`layOut`). */
const TALL = 100;
const ROOM = 500;

/** The messages that are shown, from the top: none of those drawn out of sight. */
function shown(): HTMLElement[] {
  return Array.from(
    document.querySelectorAll<HTMLElement>('[role="log"] article'),
  ).filter((message) => message.closest("[hidden]") === null);
}

/** From now on the page is laid out, with sizes made up: the messages that are shown stand
 * one under another, each `TALL` pixels high, in an element that has `ROOM` for them and
 * scrolls, never past its end nor above its top. Nothing else has a size. */
function layOut(): void {
  const scrolledTo = new WeakMap<Element, number>();
  const isScroller = (element: Element) =>
    element.firstElementChild?.getAttribute("role") === "log";
  const height = () => Math.max(ROOM, shown().length * TALL);
  const reachable = (top: number) =>
    Math.max(0, Math.min(top, height() - ROOM));
  /** How high the messages that are shown before `element` are. */
  const down = (element: Element) =>
    shown().filter(
      (message) =>
        element.compareDocumentPosition(message) &
        Node.DOCUMENT_POSITION_PRECEDING,
    ).length * TALL;
  vi.spyOn(Element.prototype, "scrollTop", "get").mockImplementation(function (
    this: Element,
  ) {
    return isScroller(this) ? reachable(scrolledTo.get(this) ?? 0) : 0;
  });
  vi.spyOn(Element.prototype, "scrollTop", "set").mockImplementation(function (
    this: Element,
    to: number,
  ) {
    scrolledTo.set(this, reachable(to));
  });
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(
    function (this: Element) {
      return isScroller(this) ? height() : 0;
    },
  );
  vi.spyOn(Element.prototype, "clientHeight", "get").mockImplementation(
    function (this: Element) {
      return isScroller(this) ? ROOM : 0;
    },
  );
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(
    function (this: HTMLElement) {
      return down(this);
    },
  );
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(
    function (this: Element) {
      if (isScroller(this)) {
        return new DOMRect(0, 0, 800, ROOM);
      }
      const scrolling = this.closest('[role="log"]')?.parentElement;
      return this.matches("article") &&
        this.closest("[hidden]") === null &&
        scrolling != null
        ? new DOMRect(0, down(this) - scrolling.scrollTop, 800, TALL)
        : new DOMRect();
    },
  );
}

/** How far below the window's top edge the top of the message `id` stands, in pixels, on a
 * page that is laid out: nothing while it isn't shown. */
function belowTheEdge(id: string): number | null {
  const message = shown().find((each) => each.dataset.messageId === id);
  return message === undefined ? null : message.getBoundingClientRect().top;
}

/** The reader scrolls until the window's top edge is `into` the message `id`, in pixels, and
 * the browser says so. Again until the page has heard them: it listens a moment after the
 * conversation is there. */
async function scrollTo(id: string, into: number): Promise<void> {
  const scrolling = screen.getByRole("log").parentElement;
  if (scrolling === null) {
    throw new Error("The conversation has no element that scrolls it.");
  }
  await waitFor(() => {
    act(() => {
      scrolling.scrollTop += (belowTheEdge(id) ?? 0) + into;
      fireEvent.scroll(scrolling);
    });
    expect(belowTheEdge(id)).toBe(-into);
    expect(
      screen.getByRole("button", { name: "Go to the newest message" }),
    ).toBeVisible();
  });
}

describe("a press on a found row whose message is on the branch that is shown", () => {
  it.each([
    {
      of: "a question",
      message: foundMessage("Question *5*", { id: "q5" }),
      // Two before it, and eight from it on.
      first: ["q4", "a4", "q5", "a5", "q6", "a6", "q7", "a7", "q8", "a8"],
    },
    {
      of: "an answer",
      message: anAnswer("a5"),
      first: ["a4", "q5", "a5", "q6", "a6", "q7", "a7", "q8", "a8", "q9"],
    },
  ])(
    "opens the conversation at $of, set apart alone from its first draw, and reads it once",
    async ({ message, first }) => {
      const api = withTwo(message);
      const { onCommit, draws } = noteDraws();
      const user = await open("/", { onCommit });
      await search(user);

      await user.click(row("Bikes"));

      await waitFor(() => {
        expect(drawn()).toHaveLength(LONG.length);
      });
      // Its newest messages weren't there yet: it came around the message.
      expect(draws[0]).toEqual({ messages: first, apart: alone(message.id) });
      expect(setApart()).toEqual(alone(message.id));
      expect(window.location.pathname).toBe(`/c/${BIKES}`);
      await afterAMoment();
      expect(askedOfBikes(api)).toEqual(["GET"]);
      // Nothing is said of it but by the attribute: the article is the message's words.
      expect(
        document.querySelector(`[data-message-id="${message.id}"]`)
          ?.textContent,
      ).toBe(message.id === "q5" ? "Question 5" : "Answer 5");
    },
  );

  it("has the message's top a little below the window's top edge, and keeps it there while the rest comes in", async () => {
    layOut();
    withTwo(anAnswer("a5"));
    // Where it stands in the first draw that has it, once the page has put its reader there.
    let first: number | null = null;
    const user = await open("/", {
      onCommit: () => {
        first ??= belowTheEdge("a5");
      },
    });
    await search(user);
    await user.click(row("Bikes"));

    await waitFor(() => {
      expect(shown()).toHaveLength(LONG.length);
    });
    expect(first).toBe(16);
    expect(belowTheEdge("a5")).toBe(16);
    expect(
      screen.getByRole("button", { name: "Go to the newest message" }),
    ).toBeVisible();
  });

  it("asks for no other branch, though an older version of a message below it is shown", async () => {
    // Asked for the message's branch, the server would show the newest one again.
    const api = withTwo(
      anAnswer("a0"),
      bikes([
        ...exchanges(1),
        amongVersions(question("q1", "Which tyre fits?", "a0"), ["q1", "q2"]),
        answer("a1", "One of 28 inches.", "q1"),
      ]),
    );
    const user = await open();
    await search(user);

    await user.click(row("Bikes"));

    await screen.findByText("One of 28 inches.");
    expect(setApart()).toEqual(alone("a0"));
    expect(
      screen.getByRole("group", { name: "Versions of this question" }),
    ).toHaveTextContent("1 of 2");
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET"]);
  });
});

describe("a press on a found row whose message is on another branch", () => {
  const both = ["q1", "q2"];
  /** The branch that is shown, on which the question was edited, and the one before it. */
  const edited = [
    amongVersions(question("q2", "Which tyre fits the Tern 3?"), both),
    answer("a2", "One of 26 inches.", "q2"),
  ];
  const before = [
    amongVersions(question("q1", "Which tyre fits?"), both),
    answer("a1", "One of 28 inches.", "q1"),
  ];

  it("shows that branch, as the server then says it, with the message set apart", async () => {
    const api = withTwo(anAnswer("a1"), bikes(edited)).on(
      BRANCH,
      bikes(before),
    );
    const { onCommit, draws } = noteDraws();
    const user = await open("/", { onCommit });
    await search(user);

    await user.click(row("Bikes"));

    await screen.findByText("One of 28 inches.");
    // Read first, and only then the branch asked for, once. What the read said is never
    // shown.
    expect(askedOfBikes(api)).toEqual(["GET", "PUT a1"]);
    expect(draws).toEqual([{ messages: ["q1", "a1"], apart: alone("a1") }]);
    expect(
      screen.getByRole("group", { name: "Versions of this question" }),
    ).toHaveTextContent("1 of 2");
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET", "PUT a1"]);
  });

  it("asks for that branch once under React's StrictMode too, which reads the conversation twice", async () => {
    const api = withTwo(anAnswer("a1"), bikes(edited)).on(
      BRANCH,
      bikes(before),
    );
    const user = await open("/", { strict: true });
    await search(user);

    await user.click(row("Bikes"));

    await screen.findByText("One of 28 inches.");
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET", "GET", "PUT a1"]);
    expect(setApart()).toEqual(alone("a1"));
  });

  it("asks for no branch where the reader went elsewhere before the conversation was read: the one that is shown stays so", async () => {
    const reading = later(bikes(edited));
    const api = withTwo(anAnswer("a1"), reading.answer).on(
      BRANCH,
      bikes(before),
    );
    const user = await open();
    await search(user);
    await user.click(row("Bikes"));
    await screen.findByText("Loading the conversation…");

    await user.click(row("Bread"));
    await screen.findByText("Not a sourdough.");
    reading.release();
    await afterAMoment();

    expect(askedOfBikes(api)).toEqual(["GET"]);
    expect(setApart()).toEqual(alone("bread-a"));
  });

  it("shows it all the same while an answer is being written in the conversation, and stops nothing", async () => {
    const api = withTwo(
      anAnswer("a1"),
      bikes(
        [amongVersions(question("q2", SKY), both)],
        turn({ status: "running", finish_reason: null, credits: null }),
      ),
    )
      .on(STREAM, heldAfter("answer.sse", 5))
      .on(CANCEL, () => nothing())
      .on(BRANCH, bikes(before));
    const user = await open(`/c/${BIKES}`);
    await screen.findByText(/^Echo:/);
    await search(user);

    await user.click(row("Bikes"));

    await screen.findByText("One of 28 inches.");
    expect(setApart()).toEqual(alone("a1"));
    await afterAMoment();
    expect(api.to(BRANCH)).toHaveLength(1);
    expect(api.to(CANCEL)).toHaveLength(0);
  });
});

describe("a press on the found row of the conversation on the page", () => {
  it("reads it again, once, and opens it at the message, with what its box held in the box again", async () => {
    const api = withTwo(anAnswer("a5"));
    const { onCommit, draws } = noteDraws();
    const user = await open(`/c/${BIKES}`, { onCommit });
    await screen.findByText("Answer 24");
    await waitFor(() => {
      expect(drawn()).toHaveLength(LONG.length);
    });
    await user.type(screen.getByLabelText("Message"), "And the chain?");
    await search(user);
    expect(reads(api)).toBe(1);
    draws.length = 0;

    await user.click(row("Bikes"));

    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
    });
    expect(draws[0]?.messages[0]).toBe("a4");
    expect(draws[0]?.messages).toHaveLength(10);
    expect(screen.getByLabelText("Message")).toHaveValue("And the chain?");
    await afterAMoment();
    expect(reads(api)).toBe(2);
  });

  it("reads along again with an answer that is being written there, and stops nothing", async () => {
    const again = sentByHand("answer.sse");
    const api = withTwo(
      anAnswer("a5"),
      bikes(
        [...LONG, question("q25", SKY, "a24")],
        turn({ status: "running", finish_reason: null, credits: null }),
      ),
    )
      .on(STREAM, heldAfter("answer.sse", 5), again.answer)
      .on(CANCEL, () => nothing());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText(/^Echo:/);
    await search(user);

    await user.click(row("Bikes"));

    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
      expect(api.to(STREAM)).toHaveLength(2);
    });
    again.send(5);
    // The steps have reached the end again, and the answer after it.
    expect(await screen.findByText(/^Echo:/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    again.end();
    expect(await screen.findByText(ECHO)).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "Send" }),
    ).toBeInTheDocument();
    expect(setApart()).toEqual(alone("a5"));
    expect(reads(api)).toBe(2);
    expect(api.to(CANCEL)).toHaveLength(0);
  });

  it("reads one that began on this page from the server too, and a new chat after it is a new one", async () => {
    // The id the page gave it, and its question's, once it has asked.
    let its = "";
    let asked = "";
    const api = fakeApi()
      .on(TURNS, () => streamed("answer.sse"))
      .on(LIST, () => json(200, listed([summary(BREAD, "Bread")])))
      .on(SEARCH, () =>
        json(
          200,
          foundPage([
            foundConversation(its, "Bikes", {
              message: anAnswer(RECORDED.answer),
            }),
          ]),
        ),
      )
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(its, [
            question(asked, SKY),
            answer(RECORDED.answer, ECHO, asked),
          ]),
        ),
      );
    const user = await open();
    await screen.findByRole("link", { name: "Bread" });
    await ask(user, SKY);
    await screen.findByText(ECHO);
    const first = api.to(TURNS)[0];
    its = first?.path.split("/")[3] ?? "";
    asked = (first?.body as { message: { id: string } }).message.id;
    expect(window.location.pathname).toBe(`/c/${its}`);
    await search(user);
    expect(api.to(CONVERSATION)).toHaveLength(0);

    await user.click(row("Bikes"));

    await waitFor(() => {
      expect(setApart()).toEqual(alone(RECORDED.answer));
    });
    await afterAMoment();
    expect(api.to(CONVERSATION).map(({ path }) => path)).toEqual([
      `/api/conversations/${its}`,
    ]);
    expect(window.location.pathname).toBe(`/c/${its}`);

    // That the page reads it at all is what holds the new id: without one it would go on
    // showing its own, and ask nothing. "New chat" makes an id of its own either way, so
    // what follows says only that a chat begun after the press is as any other.
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText(EMPTY);
    await ask(user, SKY);
    await screen.findByText(ECHO);
    expect(setApart()).toEqual([]);
    const next = api.to(TURNS)[1]?.path.split("/")[3];
    expect(next).not.toBe(its);
    expect(window.location.pathname).toBe(`/c/${next ?? ""}`);
  });

  it("reads it again at each press, once, also on the same row, on which the keyboard stays", async () => {
    const api = withTwo(anAnswer("a5"));
    const user = await open();
    await search(user);
    await user.click(row("Bikes"));
    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
    });
    await afterAMoment();
    expect(reads(api)).toBe(1);
    expect(row("Bikes")).toHaveFocus();
    // What was searched for, and what was found, stay.
    expect(theBox()).toHaveValue("was");

    await user.keyboard("{Enter}");

    await waitFor(() => {
      expect(reads(api)).toBe(2);
      expect(setApart()).toEqual(alone("a5"));
    });
    await afterAMoment();
    expect(reads(api)).toBe(2);
    expect(row("Bikes")).toHaveFocus();
    expect(api.to(SEARCH)).toHaveLength(1);
  });
});

describe("a press on a row that was found by its title alone", () => {
  it("does nothing for the conversation on the page", async () => {
    const api = withTwo(null);
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("Answer 24");
    await search(user);

    await user.click(row("Bikes"));
    await afterAMoment();

    expect(reads(api)).toBe(1);
    expect(setApart()).toEqual([]);
    expect(screen.getByText("Answer 24")).toBeInTheDocument();
  });

  it("opens another one where its reader left it, with nothing set apart", async () => {
    layOut();
    const api = withTwo(null);
    const user = await open(`/c/${BIKES}`);
    await waitFor(() => {
      expect(shown()).toHaveLength(LONG.length);
    });
    await scrollTo("a12", 30);
    await openFromTheList(user, "Bread");
    await screen.findByText("Not a sourdough.");
    await search(user);

    await user.click(row("Bikes"));

    await waitFor(() => {
      expect(belowTheEdge("a12")).toBe(-30);
    });
    expect(setApart()).toEqual([]);
    expect(reads(api)).toBe(2);
  });
});

describe("once the conversation has left the page", () => {
  it("nothing is set apart where it is opened again by its row of the list, and it opens where its reader left it", async () => {
    layOut();
    const api = withTwo(anAnswer("a5"));
    const user = await open();
    await search(user);
    await user.click(row("Bikes"));
    await waitFor(() => {
      expect(shown()).toHaveLength(LONG.length);
    });
    expect(setApart()).toEqual(alone("a5"));
    // It is set apart for as long as the conversation stays, wherever its reader goes.
    await scrollTo("a15", 30);
    expect(setApart()).toEqual(alone("a5"));
    await openFromTheList(user, "Bread");
    await screen.findByText("Not a sourdough.");
    expect(setApart()).toEqual([]);

    await openFromTheList(user, "Bikes");

    await waitFor(() => {
      expect(belowTheEdge("a15")).toBe(-30);
    });
    await waitFor(() => {
      expect(shown()).toHaveLength(LONG.length);
    });
    expect(setApart()).toEqual([]);
    expect(askedOfBikes(api)).toEqual(["GET", "GET"]);
  });

  it("nothing is set apart in it after a press on another conversation's row, in which that one's message is", async () => {
    const api = withTwo(anAnswer("a5"));
    const user = await open();
    await search(user);
    await user.click(row("Bikes"));
    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
    });

    await user.click(row("Bread"));
    await screen.findByText("Not a sourdough.");
    expect(setApart()).toEqual(alone("bread-a"));

    await openFromTheList(user, "Bikes");
    await screen.findByText("Answer 5");
    await waitFor(() => {
      expect(drawn()).toHaveLength(LONG.length);
    });
    expect(setApart()).toEqual([]);
    expect(askedOfBikes(api)).toEqual(["GET", "GET"]);
    expect(reads(api, BREAD)).toBe(1);
  });
});

describe("the reader's place in the conversation", () => {
  it("is the message that was found, from the moment the conversation is there with it, and the page that is loaded again opens there, with nothing set apart", async () => {
    const reading = later(bikes(LONG));
    withTwo(anAnswer("a5"), reading.answer);
    const user = await open();
    await search(user);
    await user.click(row("Bikes"));
    await screen.findByText("Loading the conversation…");
    // Not by the press: nobody has seen the message yet.
    leaveThePage();
    expect(placesInTheTab()).toBeNull();

    reading.release();
    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
    });
    leaveThePage();

    expect(placesInTheTab()).toEqual([
      [BIKES, { message: "a5", path: [], offset: -16, wide: 0, high: 0 }],
    ]);

    cleanup();
    withTwo(anAnswer("a5"));
    const { onCommit, draws } = noteDraws();
    await open(`/c/${BIKES}`, { onCommit });
    await screen.findByText("Answer 5");
    expect(draws[0]?.messages[0]).toBe("a4");
    expect(draws[0]?.messages).toHaveLength(10);
    expect(setApart()).toEqual([]);
  });
});

describe("a click on a found row that is the browser's own", () => {
  it.each([
    { how: "with Ctrl held", held: { ctrlKey: true } },
    { how: "with Meta held", held: { metaKey: true } },
    { how: "with Shift held", held: { shiftKey: true } },
    { how: "with Alt held", held: { altKey: true } },
    // As a browser says it that tells a page of the middle button by a click.
    { how: "with the middle button", held: { button: 1 } },
  ])("$how asks nothing, and changes nothing on the page", async ({ held }) => {
    const api = withTwo(anAnswer("a5"));
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("Answer 24");
    await search(user);
    const lookedAt = api.calls.length;
    // Whether the page took a click for itself, seen after it has had its say. No new
    // tab is opened here.
    const taken: boolean[] = [];
    const see = (event: MouseEvent) => {
      taken.push(event.defaultPrevented);
      event.preventDefault();
    };
    window.addEventListener("click", see);

    fireEvent.click(row("Bikes"), held);
    fireEvent.click(row("Bread"), held);
    await afterAMoment();
    window.removeEventListener("click", see);

    expect(taken).toEqual([false, false]);
    expect(api.calls).toHaveLength(lookedAt);
    expect(window.location.pathname).toBe(`/c/${BIKES}`);
    expect(setApart()).toEqual([]);
  });
});

describe("where the message or its conversation can't be had", () => {
  it("the conversation is read once more where the server has no such message, and comes as that says, where its reader left it, with nothing said or set apart", async () => {
    const api = withTwo(
      anAnswer("a5"),
      bikes(LONG),
      bikes(LONG),
      // Another window went on with it meanwhile.
      bikes(exchanges(26)),
    ).on(BRANCH, () => problem(404, "There is no such message."));
    const { onCommit, draws } = noteDraws();
    const user = await open("/", { onCommit });
    await search(user);
    // Its reader's place in it is "Answer 5", by an earlier press.
    await user.click(row("Bikes"));
    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
    });
    await openFromTheList(user, "Bread");
    await screen.findByText("Not a sourdough.");
    api.on(SEARCH, finding(anAnswer("gone")));
    await search(user);
    draws.length = 0;

    await user.click(row("Bikes"));

    // What only the last read has, at the conversation's end.
    await screen.findByText("Answer 25");
    expect(draws[0]?.messages[0]).toBe("a4");
    expect(draws[0]?.messages).toHaveLength(10);
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET", "GET", "PUT gone", "GET"]);
    expect(setApart()).toEqual([]);
    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
    expect(screen.queryByText(/There is no such message/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
  });

  it("the page says that there is no such conversation where that read finds none either", async () => {
    const api = withTwo(anAnswer("gone"), bikes(LONG), () =>
      problem(404, "There is no such conversation."),
    ).on(BRANCH, () => problem(404, "There is no such conversation."));
    const user = await open();
    await search(user);

    await user.click(row("Bikes"));

    expect(await screen.findByText(MISSING)).toBeVisible();
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET", "PUT gone", "GET"]);
  });

  it("the page says that the conversation couldn't be read where its branch can't be asked for, and asks for both again at the press, with the keyboard on the page's middle", async () => {
    const api = withTwo(anAnswer("a1"), bikes(exchanges(1))).on(
      BRANCH,
      () => problem(500, "Something went wrong."),
      bikes(exchanges(2)),
    );
    const user = await open();
    await search(user);
    await user.click(row("Bikes"));

    const main = screen.getByRole("main");
    const again = await within(main).findByRole("button", {
      name: "Try again",
    });
    expect(drawn()).toEqual([]);
    expect(askedOfBikes(api)).toEqual(["GET", "PUT a1"]);

    await user.click(again);

    expect(main).toHaveFocus();
    await screen.findByText("Answer 1");
    expect(setApart()).toEqual(alone("a1"));
    expect(main).toHaveFocus();
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET", "PUT a1", "GET", "PUT a1"]);
  });

  it("the page says that there is no such conversation where the first read finds none, and asks for no branch", async () => {
    const api = withTwo(anAnswer("a5"), () =>
      problem(404, "There is no such conversation."),
    );
    const user = await open();
    await search(user);

    await user.click(row("Bikes"));

    expect(await screen.findByText(MISSING)).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Start a new chat" }),
    ).toBeVisible();
    await afterAMoment();
    expect(askedOfBikes(api)).toEqual(["GET"]);
  });
});

describe("when the session changes hands while a message is set apart", () => {
  it.each<{ how: string; goes: (user: UserEvent) => Promise<void> }>([
    {
      how: "by logging out",
      goes: async (user) => {
        await user.click(screen.getByRole("link", { name: /^Account: / }));
        await user.click(
          await screen.findByRole("button", { name: "Log out" }),
        );
      },
    },
    {
      how: "by a new session in the place of one that ended",
      goes: async (user) => {
        await ask(user, SKY);
        await user.click(
          await screen.findByRole("button", { name: "Start a new session" }),
        );
      },
    },
  ])(
    "$how, the next one has nothing of it: neither the message set apart, nor a place",
    async ({ goes }) => {
      const api = withTwo(anAnswer("a5"))
        .on(
          SESSION,
          () => json(200, account()),
          () => json(201, GUEST),
        )
        .on(LOG_OUT, () => nothing())
        .on(TURNS, () => problem(401, "Your session has ended."));
      const { onCommit, draws } = noteDraws();
      const user = await open("/", { onCommit });
      await search(user);
      await user.click(row("Bikes"));
      await waitFor(() => {
        expect(setApart()).toEqual(alone("a5"));
      });
      // The page was left once, and the tab has the place.
      leaveThePage();
      expect(placesInTheTab()).not.toBeNull();

      await goes(user);

      await within(await screen.findByRole("banner")).findByRole("link", {
        name: "Log in",
      });
      await screen.findByText(EMPTY);
      expect(setApart()).toEqual([]);
      expect(placesInTheTab()).toBeNull();

      // Opened by whoever has the next session, it opens at its end.
      const before = reads(api);
      draws.length = 0;
      await openFromTheList(user, "Bikes");
      await screen.findByText("Answer 24");
      expect(draws[0]?.messages.at(-1)).toBe("a24");
      expect(draws[0]?.messages).toHaveLength(10);
      expect(setApart()).toEqual([]);
      expect(reads(api)).toBe(before + 1);
    },
  );
});

describe("in a narrow window", () => {
  it("the press puts the list over the chat away, also for the conversation on the page", async () => {
    narrowWindow();
    const api = withTwo(anAnswer("a5"));
    const user = await open();
    const listButton = await screen.findByRole("button", {
      name: "Conversations",
    });
    await user.click(listButton);
    await search(user);

    await user.click(row("Bikes"));

    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(setApart()).toEqual(alone("a5"));
    });

    // Brought back, it has the words and the rows still.
    await user.click(listButton);
    await user.click(row("Bikes"));

    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(reads(api)).toBe(2);
      expect(setApart()).toEqual(alone("a5"));
    });
  });
});
