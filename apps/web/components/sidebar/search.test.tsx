// The box over the list of conversations, and what it finds, in the list's place: driven as
// a person would, through the whole page, against the fake API (tests/fake-api.ts). What
// the server finds, and what of it is marked, is the API's to say and its own tests' to
// hold; that the page and the API do it together is e2e/search.spec.ts's.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { TITLE_LOOK_MS } from "@/lib/chat/list";
import { ASKS_AFTER_MS, QUERY_MAX } from "@/lib/chat/search";
import { clockAt, SECOND, timersByHand, timersPass } from "@/tests/clock";
import {
  account,
  fakeApi,
  foundConversation,
  foundMessage,
  foundPage,
  GUEST,
  json,
  later,
  listed,
  pieces,
  sentByHand,
  streamed,
  summary,
} from "@/tests/fake-api";
import type { Answer, Call, FakeApi } from "@/tests/fake-api";
import { ask, narrowWindow, open, returnToWindow } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const SEARCH = "POST /api/conversations/search";
const LIST = "GET /api/conversations";
const CONVERSATION = "GET /api/conversations/*";
const DELETE = "DELETE /api/conversations/*";
const TURNS = "POST /api/conversations/*/turns";
const SESSION = "POST /api/session/guest";
const LOG_IN = "POST /api/session";
const LOG_OUT = "DELETE /api/session";

const SKY = RECORDED.conversation;
const TYRES = "01900000-0000-7000-8000-0000000000c2";
const BREAD = "01900000-0000-7000-8000-0000000000c3";
const CHAINS = "01900000-0000-7000-8000-0000000000c4";

/** The list, whose rows a search takes the place of. */
const THREE = [
  summary(TYRES, "Flat tyres"),
  summary(SKY, "Why is the sky blue?"),
  summary(BREAD, "Bread without yeast"),
];

/** What the server finds here: by the title and by a question, by an answer alone, and by
 * the title alone. The answer is the recorded conversation's: a press on its row opens that
 * conversation at it, which is components/chat/found.test.tsx's. */
const tyres = foundConversation(TYRES, "Flat tyres", {
  title_found: pieces("Flat *tyre*s"),
  message: foundMessage("How do I fix a flat *tyre*, and which *tyre* fits?"),
});
const sky = foundConversation(SKY, "Why is the sky blue?", {
  message: foundMessage("…*Blue* light scatters, and *blue* is what you see…", {
    id: RECORDED.answer,
    role: "assistant",
  }),
});
const bread = foundConversation(BREAD, "Bread without yeast", {
  title_found: pieces("*Bread* without yeast"),
});
const chains = foundConversation(CHAINS, "Chains", {
  title_found: pieces("*Chain*s"),
});

const NOTHING_FOUND =
  "Nothing found. Every word has to begin a word of one message, or of the title.";

function storedSky(): Response {
  return new Response(recorded("conversation.json"), {
    headers: { "content-type": "application/json" },
  });
}

/** No server answers. */
function lost(): Response {
  throw new TypeError("fetch failed");
}

/** The words a search asked for. */
function wordsOf(call: Call): string {
  return (call.body as { query: string }).query;
}

/** What was searched for, in the order it was asked for. */
function asked(api: FakeApi): string[] {
  return api.to(SEARCH).map(wordsOf);
}

/** An API with the three conversations, whose searches are answered by their words: with
 * these conversations, or as `Answer` says. Words that are not among them find nothing. */
function searchable(
  by: Record<string, ReturnType<typeof foundConversation>[] | Answer> = {},
): FakeApi {
  return fakeApi()
    .on(LIST, () => json(200, listed(THREE)))
    .on(CONVERSATION, storedSky)
    .on(SEARCH, (call) => {
      const found = by[wordsOf(call)] ?? [];
      return typeof found === "function"
        ? found(call)
        : json(200, foundPage(found));
    });
}

function theList(): HTMLElement {
  return screen.getByRole("navigation", { name: "Conversations" });
}

function theBox(): HTMLInputElement {
  return within(theList()).getByRole<HTMLInputElement>("searchbox", {
    name: "Search the conversations",
  });
}

/** The page, once the list is on it. */
async function opened(
  path = "/",
  options: Parameters<typeof open>[1] = {},
): Promise<UserEvent> {
  const user = open(path, options);
  await screen.findByRole("link", { name: "Flat tyres" });
  return user;
}

/** Put `words` into the box in the place of what it holds, in one go, as a paste over all
 * of it does: one change of its text, however slow the machine, and never an empty box. */
async function write(user: UserEvent, words: string): Promise<void> {
  await user.tripleClick(theBox());
  await user.paste(words);
}

/** The same without a person, whose waits between two events are timers too: for a test
 * that has taken the timers over. */
function writeAtOnce(words: string): void {
  fireEvent.change(theBox(), { target: { value: words } });
}

/** From now on every wait the page plans is the test's to move (`timersPass`), the pause
 * after which a search is asked for among them, which is under a second. */
function takeTheTimers(): void {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
}

function foundList(): HTMLElement {
  return screen.getByRole("list", { name: "Conversations found" });
}

function queryFoundList(): HTMLElement | null {
  return screen.queryByRole("list", { name: "Conversations found" });
}

/** The found rows, from the top: the lines of each. */
function rows(): (string | null)[][] {
  return within(foundList())
    .getAllByRole("link")
    .map((link) =>
      Array.from(link.querySelectorAll("p")).map((line) => line.textContent),
    );
}

/** What is marked in the found row that begins with `title`. */
function marked(title: string): (string | null)[] {
  const link = within(foundList()).getByRole("link", {
    name: new RegExp(`^${title}`),
  });
  return Array.from(link.querySelectorAll("mark")).map(
    (mark) => mark.textContent,
  );
}

/** Wait until the page says so of the search. */
async function stands(words: string): Promise<HTMLElement> {
  return within(theList()).findByText(words, { selector: '[role="status"]' });
}

/** That the list is on the page, and nothing of a search. */
function theListIsBack(): void {
  expect(
    within(theList())
      .getAllByRole("link")
      .map((link) => link.textContent),
  ).toEqual(THREE.map((item) => item.title));
  expect(queryFoundList()).not.toBeInTheDocument();
  expect(within(theList()).queryByRole("status")).not.toBeInTheDocument();
}

/** Let `ms` milliseconds pass, with the page left to do what it does meanwhile. */
async function idle(ms: number): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, ms);
      }),
  );
}

/** The window is returned to long after what is on the page was read, for a page opened
 * with its timers by hand (`timersByHand`). SWR reads nothing at a return that comes
 * within two seconds of the last answer, which it counts by a timer, nor within five of
 * when the rows came, which it counts by the clock: so both are moved, and `clockAt`,
 * which moves the clock alone, isn't enough. */
async function returnMuchLater(): Promise<void> {
  await timersPass(10 * SECOND);
  const then = Date.now() + 10 * SECOND;
  vi.spyOn(Date, "now").mockReturnValue(then);
  await returnToWindow();
}

describe("the box over the list", () => {
  it.each<[string, Answer]>([
    ["with conversations in it", () => json(200, listed(THREE))],
    ["with none yet", () => json(200, listed([]))],
    ["that couldn't be read", lost],
    // Never answered: the list is being read for as long as the test looks.
    ["that is being read", later(() => json(200, listed(THREE))).answer],
  ])("is there over a list %s", async (_, list) => {
    const api = fakeApi().on(LIST, list);
    open();

    const box = await screen.findByRole("searchbox", {
      name: "Search the conversations",
    });
    await waitFor(() => {
      expect(api.to(LIST)).toHaveLength(1);
    });

    // In the list's region, in a form for searching, and over what scrolls, not in it.
    expect(theBox()).toBe(box);
    expect(within(theList()).getByRole("search")).toContainElement(box);
    expect(box.closest(".overflow-y-auto")).toBeNull();
    expect(box).toHaveValue("");
    expect(box).toHaveAttribute("placeholder", "Search");
    // Of a kind that no browser gives a button or an Escape of its own.
    expect(box).toHaveAttribute("type", "text");
    expect(
      screen.queryByRole("button", { name: "Clear the search" }),
    ).not.toBeInTheDocument();
  });

  it("asks for its words once the typing has paused, in the request's body and nowhere else", async () => {
    const api = searchable({ tyre: [tyres] });
    await opened();
    takeTheTimers();

    writeAtOnce("tyre");
    await timersPass(ASKS_AFTER_MS - 1);
    expect(api.to(SEARCH)).toHaveLength(0);
    await timersPass(1);
    vi.useRealTimers();

    await stands("1 conversation found.");
    expect(ASKS_AFTER_MS).toBe(300);
    expect(api.to(SEARCH)).toHaveLength(1);
    const [call] = api.to(SEARCH);
    // The words alone: how long a page is, is the API's to say.
    expect(call?.body).toEqual({ query: "tyre" });
    expect(call?.query).toEqual({});
  });

  it("asks once for what is typed without a pause, for the last words", async () => {
    const api = searchable({ tyre: [tyres] });
    await opened();
    takeTheTimers();

    writeAtOnce("ty");
    await timersPass(ASKS_AFTER_MS - 1);
    writeAtOnce("tyre");
    await timersPass(ASKS_AFTER_MS - 1);
    expect(api.to(SEARCH)).toHaveLength(0);
    await timersPass(1);
    vi.useRealTimers();

    await stands("1 conversation found.");
    expect(asked(api)).toEqual(["tyre"]);
  });

  it("asks at once at Enter, and not again after the pause", async () => {
    const api = searchable({ tyre: [tyres] });
    await opened();
    theBox().focus();
    takeTheTimers();

    writeAtOnce(" tyre  ");
    fireEvent.keyDown(theBox(), { key: "Enter" });
    await timersPass(0);
    expect(asked(api)).toEqual(["tyre"]); // without the blank space around it
    await timersPass(2 * ASKS_AFTER_MS);
    vi.useRealTimers();

    await stands("1 conversation found.");
    expect(asked(api)).toEqual(["tyre"]);
    expect(theBox()).toHaveFocus();
  });

  it("sends nothing at Enter, as a form would", async () => {
    searchable();
    await opened();

    // Whether the browser is left to submit it: it isn't.
    expect(fireEvent.submit(within(theList()).getByRole("search"))).toBe(false);
  });

  it.each([
    ["that says it is composing", { isComposing: true }],
    ["of Safari's, which only its key code tells", { keyCode: 229 }],
  ])(
    "leaves an input method the Enter %s, and asks after the pause",
    async (_, its) => {
      const api = searchable({ tyre: [tyres] });
      await opened();
      takeTheTimers();

      writeAtOnce("tyre");
      fireEvent.keyDown(theBox(), { key: "Enter", ...its });
      await timersPass(ASKS_AFTER_MS - 1);
      expect(api.to(SEARCH)).toHaveLength(0);
      await timersPass(1);
      vi.useRealTimers();

      await stands("1 conversation found.");
      expect(asked(api)).toEqual(["tyre"]);
    },
  );

  it("asks nothing for the words that are searched for already", async () => {
    const api = searchable({ tyre: [tyres] });
    const user = await opened();
    await write(user, "tyre");
    await stands("1 conversation found.");

    // From here on, a search has no answer, and fails the test.
    api.on(SEARCH);
    await user.keyboard("{Enter}");
    await write(user, " tyre ");
    await user.keyboard("{Enter}");
    await write(user, "tyre");
    await idle(ASKS_AFTER_MS + 100);

    expect(api.unexpected).toEqual([]);
    expect(rows()).toHaveLength(1);
  });

  it("asks nothing for blank space alone, and shows the list", async () => {
    const api = searchable({ tyre: [tyres] });
    const user = await opened();

    await write(user, "   ");
    await user.keyboard("{Enter}");
    await idle(ASKS_AFTER_MS + 100);
    expect(api.to(SEARCH)).toHaveLength(0);
    theListIsBack();

    // And over words that were searched for: the list is back at once.
    await write(user, "tyre");
    await stands("1 conversation found.");
    await write(user, "   ");

    theListIsBack();
    await idle(ASKS_AFTER_MS + 100);
    expect(asked(api)).toEqual(["tyre"]);
  });

  it("holds no more than the API takes", async () => {
    const api = searchable();
    const user = await opened();

    await write(user, "a".repeat(QUERY_MAX + 1));

    expect(theBox().value).toHaveLength(QUERY_MAX);
    await stands(NOTHING_FOUND);
    expect(asked(api)).toEqual(["a".repeat(QUERY_MAX)]);
  });

  it("keeps the text that is typed while the page is drawn again", async () => {
    // The box holds the browser's own text: a search that is answered, or a list that is
    // read, writes nothing into it.
    const answer = later(() => json(200, foundPage([tyres])));
    searchable({ tyre: answer.answer });
    const user = await opened();
    await write(user, "tyre");
    await user.keyboard("{Enter}");
    await stands("Searching…");

    takeTheTimers();
    writeAtOnce("tyre and tu");
    vi.useRealTimers();
    answer.release();

    await stands("1 conversation found.");
    expect(theBox()).toHaveValue("tyre and tu");
  });
});

describe("what was found", () => {
  it("stands in the list's place, in the server's order, with what was searched for marked", async () => {
    const api = searchable({
      "b t": [
        sky,
        tyres,
        bread,
        foundConversation(CHAINS, null, {
          message: foundMessage("*B* and *T*"),
        }),
      ],
    }).on(LIST, () => json(200, listed(THREE, "after-bread")));
    const user = await opened();
    expect(
      screen.getByRole("button", { name: "Show older conversations" }),
    ).toBeInTheDocument();

    await write(user, "b t");

    await stands("4 conversations found.");
    // The text of each line is the title's and the excerpt's own: nothing is added
    // between two pieces. What was found by its title alone has the one line, and what
    // has no title a name to be opened by.
    expect(rows()).toEqual([
      [
        "Why is the sky blue?",
        "Answer: …Blue light scatters, and blue is what you see…",
      ],
      ["Flat tyres", "You: How do I fix a flat tyre, and which tyre fits?"],
      ["Bread without yeast"],
      ["New conversation", "You: B and T"],
    ]);
    expect(marked("Why is the sky blue")).toEqual(["Blue", "blue"]);
    expect(marked("Flat tyres")).toEqual(["tyre", "tyre", "tyre"]);
    expect(marked("Bread without yeast")).toEqual(["Bread"]);
    expect(marked("New conversation")).toEqual(["B", "T"]);
    const links = within(foundList()).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual(
      [SKY, TYRES, BREAD, CHAINS].map((id) => `/c/${id}`),
    );
    // The whole of a title that is cut to one line.
    expect(links.map((link) => link.title)).toEqual([
      "Why is the sky blue?",
      "Flat tyres",
      "Bread without yeast",
      "New conversation",
    ]);

    // Nothing of the list is on the page, nor its buttons, and a found row has none.
    expect(within(theList()).getAllByRole("link")).toHaveLength(4);
    expect(
      within(theList())
        .getAllByRole("button")
        .map((button) => button.getAttribute("aria-label")),
    ).toEqual(["Clear the search"]);
    expect(api.to(LIST)).toHaveLength(1);
  });

  it.each<[string, Answer, string]>([
    [
      "with none in it",
      () => json(200, listed([])),
      "No conversations yet. What you ask is kept here.",
    ],
    ["that couldn't be read", lost, "The list couldn’t be read."],
    // Never answered: the list is being read for as long as the test looks.
    [
      "that is being read",
      later(() => json(200, listed(THREE))).answer,
      "Loading…",
    ],
  ])("takes the place of a list %s too", async (_, list, says) => {
    searchable({ tyre: [tyres] }).on(LIST, list);
    const user = open();
    await within(await screen.findByRole("navigation")).findByText(says);

    await write(user, "tyre");

    await stands("1 conversation found.");
    expect(within(theList()).queryByText(says)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear the search" }));
    expect(within(theList()).getByText(says)).toBeInTheDocument();
  });

  it("leaves the notice of a delete that failed where it is", async () => {
    searchable({ tyre: [tyres] }).on(DELETE, lost);
    const user = await opened();
    await user.click(
      screen.getByRole("button", { name: "Delete “Flat tyres”" }),
    );
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await within(theList()).findByText(/Actio's server can't be reached/);

    await write(user, "tyre");

    await stands("1 conversation found.");
    expect(
      within(theList()).getByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
  });

  it("opens a conversation without loading a page, marks it, and keeps its words", async () => {
    const api = searchable({ blue: [tyres, sky] });
    const user = await opened();
    await write(user, "blue");
    await stands("2 conversations found.");
    const row = () =>
      within(foundList()).getByRole("link", { name: /^Why is the sky blue/ });
    expect(row()).not.toHaveAttribute("aria-current");

    await user.click(row());

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe(`/c/${SKY}`);
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(row()).toHaveAttribute("aria-current", "page");
    expect(
      within(foundList()).getByRole("link", { name: /^Flat tyres/ }),
    ).not.toHaveAttribute("aria-current");
    // Its keyboard shows as a row of the list's does.
    expect(row()).toHaveClass(
      "focus-visible:outline-2",
      "focus-visible:-outline-offset-2",
      "focus-visible:outline-ring",
    );
    expect(theBox()).toHaveValue("blue");
    expect(asked(api)).toEqual(["blue"]);
  });

  it("leaves a click with a modifier key to the browser, which opens a new tab", async () => {
    searchable({ tyre: [tyres] });
    const user = await opened();
    await write(user, "tyre");
    await stands("1 conversation found.");
    // Whether the page took the click for itself, seen after it has had its say.
    let taken: boolean | undefined;
    window.addEventListener(
      "click",
      (event) => {
        taken = event.defaultPrevented;
        event.preventDefault();
      },
      { once: true },
    );

    fireEvent.click(within(foundList()).getByRole("link"), { metaKey: true });

    expect(taken).toBe(false);
    expect(window.location.pathname).toBe("/");
  });

  it("is seen from its first row, wherever the list and the rows before were scrolled to", async () => {
    timersByHand();
    const api = searchable({ tyre: [tyres], chain: [chains] });
    const user = await opened();
    const scroller = theList().querySelector(".overflow-y-auto");
    if (scroller === null) {
      throw new Error("nothing in the list's region scrolls");
    }

    scroller.scrollTop = 120;
    await write(user, "tyre");
    await stands("1 conversation found.");
    expect(scroller.scrollTop).toBe(0);

    // Read again, the same words' rows stay where their reader has them.
    scroller.scrollTop = 120;
    await returnMuchLater();
    await waitFor(() => {
      expect(asked(api)).toEqual(["tyre", "tyre"]);
    });
    await idle(50);
    expect(scroller.scrollTop).toBe(120);

    await write(user, "chain");
    await waitFor(() => {
      expect(rows()).toEqual([["Chains"]]);
    });
    expect(scroller.scrollTop).toBe(0);

    scroller.scrollTop = 120;
    await user.click(screen.getByRole("button", { name: "Clear the search" }));
    expect(scroller.scrollTop).toBe(0);
  });
});

describe("how the search stands", () => {
  it.each([
    ["one", [tyres], null, "1 conversation found."],
    ["several", [tyres, sky, bread], null, "3 conversations found."],
    [
      "several, with older ones to read",
      [tyres, sky, bread],
      "after-bread",
      "3 conversations found so far.",
    ],
    ["none", [], null, NOTHING_FOUND],
  ])("is said of %s", async (_, items, cursor, says) => {
    const answer = later(() => json(200, foundPage(items, cursor)));
    searchable({ tyre: answer.answer });
    const user = await opened();

    await write(user, "tyre");

    // Until the answer is there, that it is on its way, with no row of the list's.
    const line = await stands("Searching…");
    expect(within(theList()).queryByRole("link")).not.toBeInTheDocument();
    expect(queryFoundList()).not.toBeInTheDocument();
    answer.release();

    await waitFor(() => {
      expect(line).toHaveTextContent(says);
    });
    // The same line all the while, so that a screen reader hears it change.
    expect(line).toBeInTheDocument();
    expect(within(theList()).getAllByRole("status")).toEqual([line]);
    if (items.length === 0) {
      expect(queryFoundList()).not.toBeInTheDocument();
    } else {
      expect(rows()).toHaveLength(items.length);
    }
  });
});

describe("while an answer is on its way", () => {
  it("never shows what other words than the last ones found", async () => {
    const late = later(() => json(200, foundPage([tyres, sky])));
    const api = searchable({ ty: late.answer, chain: [chains] });
    const user = await opened();
    await write(user, "ty");
    await waitFor(() => {
      expect(asked(api)).toEqual(["ty"]);
    });

    await write(user, "chain");
    await stands("1 conversation found.");
    late.release();
    await idle(50);

    expect(rows()).toEqual([["Chains"]]);
    await stands("1 conversation found.");
  });

  it("keeps the rows of the search before, and says that they are busy", async () => {
    const answer = later(() => json(200, foundPage([chains])));
    const last = later(() => json(200, foundPage([bread])));
    const api = searchable({
      ty: () => json(200, foundPage([tyres, sky], "after-sky")),
      chain: answer.answer,
      bread: last.answer,
    });
    const user = await opened();
    await write(user, "ty");
    await stands("2 conversations found so far.");
    const before = rows();
    expect(foundList()).toHaveAttribute("aria-busy", "false");

    await write(user, "chain");
    await waitFor(() => {
      expect(asked(api)).toEqual(["ty", "chain"]);
    });

    expect(foundList()).toHaveAttribute("aria-busy", "true");
    expect(rows()).toEqual(before);
    // What is said of them stays too. Older ones than they are would be other words': a
    // press for them asks nothing, and the button says so.
    await stands("2 conversations found so far.");
    const older = screen.getByRole("button", {
      name: "Show older conversations",
    });
    expect(older).toHaveAttribute("aria-disabled", "true");
    await user.click(older);
    await idle(50);
    expect(asked(api)).toEqual(["ty", "chain"]);

    // And through a second search that is typed before the first is answered.
    await write(user, "bread");
    await waitFor(() => {
      expect(asked(api)).toEqual(["ty", "chain", "bread"]);
    });
    answer.release();
    await idle(50);
    expect(foundList()).toHaveAttribute("aria-busy", "true");
    expect(rows()).toEqual(before);
    last.release();

    await waitFor(() => {
      expect(rows()).toEqual([["Bread without yeast"]]);
    });
    expect(foundList()).toHaveAttribute("aria-busy", "false");
    await stands("1 conversation found.");
  });

  it("says that it searches, where the search before found nothing", async () => {
    searchable({
      chain: later(() => json(200, foundPage([chains]))).answer,
    });
    const user = await opened();
    await write(user, "zzz");
    await stands(NOTHING_FOUND);

    await write(user, "chain");

    await stands("Searching…");
  });

  it("brings no rows back for other words once the box was emptied", async () => {
    searchable({
      ty: [tyres, sky],
      chain: later(() => json(200, foundPage([chains]))).answer,
    });
    const user = await opened();
    await write(user, "ty");
    await stands("2 conversations found.");

    await user.clear(theBox());
    await write(user, "chain");

    await stands("Searching…");
    expect(queryFoundList()).not.toBeInTheDocument();
    expect(within(theList()).queryByRole("link")).not.toBeInTheDocument();
  });

  it("brings no rows back for other words after a search that failed", async () => {
    searchable({
      ty: [tyres, sky],
      chai: lost,
      chain: later(() => json(200, foundPage([chains]))).answer,
    });
    const user = await opened();
    await write(user, "ty");
    await stands("2 conversations found.");
    await write(user, "chai");
    await screen.findByText("The search couldn’t be made.");
    expect(queryFoundList()).not.toBeInTheDocument();

    await write(user, "chain");

    await stands("Searching…");
    expect(queryFoundList()).not.toBeInTheDocument();
    expect(
      screen.queryByText("The search couldn’t be made."),
    ).not.toBeInTheDocument();
  });

  it("shows nothing of what the same words found, or how they failed, before the box was emptied", async () => {
    // Asked anew: a conversation deleted since would otherwise be there for a moment.
    const answers = later(() => json(200, foundPage([sky])));
    const api = searchable().on(
      SEARCH,
      () => json(200, foundPage([tyres, sky])),
      answers.answer,
      lost,
      later(() => json(200, foundPage([sky]))).answer,
    );
    const user = await opened();
    await write(user, "ty");
    await stands("2 conversations found.");
    await user.clear(theBox());

    await write(user, "ty");
    await stands("Searching…");
    expect(queryFoundList()).not.toBeInTheDocument();
    answers.release();
    await stands("1 conversation found.");

    await user.clear(theBox());
    await write(user, "ty");
    await screen.findByText("The search couldn’t be made.");
    await user.clear(theBox());
    await write(user, "ty");
    await stands("Searching…");
    expect(
      screen.queryByText("The search couldn’t be made."),
    ).not.toBeInTheDocument();
    expect(asked(api)).toEqual(["ty", "ty", "ty", "ty"]);
  });
});

describe("clearing the search", () => {
  const clear = () =>
    screen.queryByRole("button", { name: "Clear the search" });

  it("empties the box and shows the list, with the keyboard on the box", async () => {
    const api = searchable({ tyre: [tyres] });
    const user = await opened();
    expect(clear()).not.toBeInTheDocument();
    await user.click(theBox());
    await user.keyboard("t");
    expect(clear()).toBeInTheDocument();
    expect(clear()).toHaveAttribute("title", "Clear the search");
    await user.keyboard("{Backspace}");
    expect(clear()).not.toBeInTheDocument();
    await write(user, "tyre");
    await stands("1 conversation found.");
    const before = asked(api).length;
    const lists = api.to(LIST).length;

    await user.click(screen.getByRole("button", { name: "Clear the search" }));

    expect(theBox()).toHaveValue("");
    expect(theBox()).toHaveFocus();
    expect(clear()).not.toBeInTheDocument();
    theListIsBack();
    await idle(ASKS_AFTER_MS + 100);
    expect(asked(api)).toHaveLength(before);
    expect(api.to(LIST)).toHaveLength(lists);
  });

  it("asks nothing for what was typed a moment before", async () => {
    const api = searchable({ tyre: [tyres] });
    await opened();
    takeTheTimers();

    writeAtOnce("tyre");
    fireEvent.click(screen.getByRole("button", { name: "Clear the search" }));
    await timersPass(2 * ASKS_AFTER_MS);

    expect(api.to(SEARCH)).toHaveLength(0);
    theListIsBack();
  });

  it("lets the same words be put into the box again in one go", async () => {
    // Emptied behind React's back, the box would have the same words as no change.
    const api = searchable({ tyre: [tyres] });
    const user = await opened();
    await write(user, "tyre");
    await stands("1 conversation found.");
    await user.click(screen.getByRole("button", { name: "Clear the search" }));

    await write(user, "tyre");

    await stands("1 conversation found.");
    expect(asked(api)).toEqual(["tyre", "tyre"]);
  });

  it("happens with Escape too, and the list that lies over the chat stays", async () => {
    narrowWindow();
    const api = searchable({ tyre: [tyres] });
    const user = open();
    await user.click(
      await screen.findByRole("button", { name: "Conversations" }),
    );
    await screen.findByRole("link", { name: "Flat tyres" });
    await write(user, "tyre");
    await stands("1 conversation found.");

    await user.keyboard("{Escape}");

    expect(theBox()).toHaveValue("");
    expect(theBox()).toHaveFocus();
    theListIsBack();

    // In the empty box the key is the page's: the list goes, and the keyboard is on the
    // button that brings it back.
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Conversations" })).toHaveFocus();
    expect(asked(api)).toEqual(["tyre"]);
  });

  it.each([
    ["that says it is composing", { isComposing: true }],
    ["that only its key code tells", { keyCode: 229 }],
  ])("leaves an input method the Escape %s", async (_, its) => {
    narrowWindow();
    searchable({ tyre: [tyres] });
    const user = open();
    await user.click(
      await screen.findByRole("button", { name: "Conversations" }),
    );
    await screen.findByRole("link", { name: "Flat tyres" });
    await write(user, "tyre");
    await stands("1 conversation found.");

    fireEvent.keyDown(theBox(), { key: "Escape", ...its });

    // It ends what was being composed: neither the search nor the list goes with it.
    expect(theBox()).toHaveValue("tyre");
    expect(rows()).toHaveLength(1);
  });
});

describe("older ones", () => {
  const older = () =>
    screen.queryByRole("button", { name: "Show older conversations" });
  const cursorOf = (call: Call) =>
    (call.body as { cursor?: string }).cursor ?? null;

  it("are read a page at a time, each from where the one before ended, with the same words", async () => {
    const second = later(() =>
      json(200, foundPage([sky, bread], "after-bread")),
    );
    const api = searchable({
      b: (call) =>
        cursorOf(call) === null
          ? json(200, foundPage([tyres, sky], "after-sky"))
          : cursorOf(call) === "after-sky"
            ? second.answer(call)
            : json(200, foundPage([chains])),
    });
    const user = await opened();
    await write(user, "b");
    await stands("2 conversations found so far.");

    await user.click(older() ?? theBox());

    const busy = await screen.findByRole("button", { name: "Loading…" });
    expect(busy).toHaveAttribute("aria-disabled", "true");
    await user.click(busy);
    expect(
      api.to(SEARCH).filter((call) => cursorOf(call) !== null),
    ).toHaveLength(1);
    expect(rows()).toHaveLength(2); // what was read stays
    expect(foundList()).toHaveAttribute("aria-busy", "false");
    second.release();
    // A conversation that both pages have is there once, where it was first.
    await stands("3 conversations found so far.");
    expect(rows().map(([title]) => title)).toEqual([
      "Flat tyres",
      "Why is the sky blue?",
      "Bread without yeast",
    ]);
    expect(api.to(SEARCH).at(-1)?.body).toEqual({
      query: "b",
      cursor: "after-sky",
    });

    await user.click(older() ?? theBox());

    await stands("4 conversations found.");
    expect(api.to(SEARCH).at(-1)?.body).toEqual({
      query: "b",
      cursor: "after-bread",
    });
    expect(older()).not.toBeInTheDocument();
    // The rows are followed by the button still, out of sight: they never start or stop
    // being last in what scrolls.
    expect(foundList().nextElementSibling).toHaveTextContent(
      "Show older conversations",
    );
    expect(foundList().nextElementSibling).not.toBeVisible();
  });

  it("leave the keyboard on their button while they are read and while there are more, and then on the first that the last page brought", async () => {
    const second = later(() => json(200, foundPage([sky], "after-sky")));
    searchable({
      b: (call) =>
        cursorOf(call) === null
          ? json(200, foundPage([tyres], "after-tyres"))
          : cursorOf(call) === "after-tyres"
            ? second.answer(call)
            : json(200, foundPage([bread, chains])),
    });
    const user = await opened();
    await write(user, "b");
    await stands("1 conversation found so far.");
    act(() => {
      older()?.focus();
    });

    await user.keyboard("{Enter}");

    const button = await screen.findByRole("button", { name: "Loading…" });
    expect(button).toHaveFocus();
    second.release();
    await stands("2 conversations found so far.");
    expect(button).toHaveFocus();
    expect(button).not.toHaveAttribute("aria-disabled");

    await user.keyboard("{Enter}");

    await stands("4 conversations found.");
    expect(older()).not.toBeInTheDocument();
    expect(
      within(foundList()).getByRole("link", { name: /^Bread/ }),
    ).toHaveFocus();
  });

  it("leave the keyboard in the box, where their reader put it while they were read", async () => {
    const second = later(() => json(200, foundPage([sky])));
    searchable({
      b: (call) =>
        cursorOf(call) === null
          ? json(200, foundPage([tyres], "after-tyres"))
          : second.answer(call),
    });
    const user = await opened();
    await write(user, "b");
    await stands("1 conversation found so far.");
    await user.click(older() ?? theBox());
    await screen.findByRole("button", { name: "Loading…" });

    await user.click(theBox());
    second.release();

    await stands("2 conversations found.");
    expect(theBox()).toHaveFocus();
  });

  it("are asked for from the first page again, where one of them couldn't be read", async () => {
    let away = true;
    searchable({
      b: (call) =>
        cursorOf(call) === null
          ? json(200, foundPage([tyres, sky], "after-sky"))
          : away
            ? lost()
            : json(200, foundPage([bread])),
    });
    const user = await opened();
    await write(user, "b");
    await stands("2 conversations found so far.");

    await user.click(older() ?? theBox());

    // One rule for every failure: it is said in the rows' place.
    await screen.findByText("The search couldn’t be made.");
    expect(queryFoundList()).not.toBeInTheDocument();
    // The button that was pressed went with the rows, and the keyboard with it: on the
    // box, and not on nothing.
    expect(theBox()).toHaveFocus();
    away = false;
    await user.click(
      within(theList()).getByRole("button", { name: "Try again" }),
    );
    await stands("2 conversations found so far.");
    await user.click(older() ?? theBox());
    await stands("3 conversations found.");
  });
});

// A row that other words don't find goes, and would take the keyboard with it (ADR 0015,
// revision "four places of the list leave the keyboard on something, and take it from
// nobody").
describe("with the keyboard on a found row, or on the button under them", () => {
  const row = (title: RegExp) =>
    within(foundList()).getByRole("link", { name: title });

  /** What "b" found, two rows, with the keyboard on the first, Flat tyres', by the Tab key,
   * once the box holds "bi" and before that is answered: with `next`, when the test lets
   * it. */
  async function onTheFirstRow(next: ReturnType<typeof foundConversation>[]) {
    const answer = later(() => json(200, foundPage(next)));
    const api = searchable({ b: [tyres, sky], bi: answer.answer });
    const user = await opened();
    await write(user, "b");
    await stands("2 conversations found.");
    await user.click(theBox());
    await user.keyboard("{End}i");
    await user.tab();
    await user.tab();
    await waitFor(() => {
      expect(asked(api)).toEqual(["b", "bi"]);
    });
    expect(row(/^Flat tyres/)).toHaveFocus();
    return { user, release: answer.release };
  }

  it.each([
    ["one other row", [sky], "1 conversation found."],
    ["no row at all", [], NOTHING_FOUND],
  ])(
    "leaves the keyboard on the box where %s takes its place",
    async (_, next, says) => {
      const { release } = await onTheFirstRow(next);

      release();

      await stands(says);
      expect(theBox()).toHaveFocus();
      expect(theBox()).toHaveValue("bi");
    },
  );

  it("leaves it on the box too from the button for older ones, which goes with the rows where other words find none", async () => {
    const answer = later(() => json(200, foundPage([])));
    const api = searchable({
      b: () => json(200, foundPage([tyres], "after-tyres")),
      bi: answer.answer,
    });
    const user = await opened();
    await write(user, "b");
    await stands("1 conversation found so far.");
    await user.click(theBox());
    await user.keyboard("{End}i");
    await user.tab();
    await user.tab();
    await user.tab();
    await waitFor(() => {
      expect(asked(api)).toEqual(["b", "bi"]);
    });
    expect(
      screen.getByRole("button", { name: "Show older conversations" }),
    ).toHaveFocus();

    answer.release();

    await stands(NOTHING_FOUND);
    expect(theBox()).toHaveFocus();
  });

  it("leaves it on the row that is found again, wherever that stands now", async () => {
    const { release } = await onTheFirstRow([bread, chains, tyres]);

    release();

    await stands("3 conversations found.");
    expect(row(/^Flat tyres/)).toHaveFocus();
  });

  it.each([
    {
      on: "the question's box",
      element: () => screen.getByLabelText("Message"),
    },
    // As a press of the pointer on words of the page leaves it.
    { on: "nothing", element: () => document.body },
  ])(
    "leaves it on $on, where its reader put it meanwhile",
    async ({ element }) => {
      const { release } = await onTheFirstRow([sky]);
      act(() => {
        row(/^Flat tyres/).blur();
        element().focus();
      });

      release();

      await stands("1 conversation found.");
      await idle(50);
      expect(element()).toHaveFocus();
    },
  );

  it("leaves it on the first row that the last page brought, in StrictMode as in development", async () => {
    // React runs a new component's effects, undoes them and runs them again there: a row
    // that asked on its way off the page whether it has the keyboard would be asked as it
    // comes, when the button for older ones has just put the keyboard on it.
    searchable({
      b: (call) =>
        (call.body as { cursor?: string }).cursor === undefined
          ? json(200, foundPage([tyres], "after-tyres"))
          : json(200, foundPage([sky, bread])),
    });
    const user = await opened("/", { strict: true });
    await write(user, "b");
    await stands("1 conversation found so far.");
    act(() => {
      screen.getByRole("button", { name: "Show older conversations" }).focus();
    });

    await user.keyboard("{Enter}");

    await stands("3 conversations found.");
    expect(row(/^Why is the sky blue/)).toHaveFocus();
  });
});

describe("a search that failed", () => {
  const again = () =>
    within(theList()).getByRole("button", { name: "Try again" });

  it("says so and shows no rows, and asks again at the press, with the keyboard on the box", async () => {
    const answer = later(() => json(200, foundPage([tyres])));
    const api = searchable().on(SEARCH, lost, answer.answer);
    const user = await opened();
    await write(user, "tyre");

    await screen.findByText("The search couldn’t be made.");
    expect(
      within(theList()).getByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
    expect(within(theList()).queryByRole("link")).not.toBeInTheDocument();
    expect(queryFoundList()).not.toBeInTheDocument();
    // The notice is the one thing said: no count, and nothing of a search on its way.
    expect(within(theList()).getAllByRole("status")).toHaveLength(1);
    expect(screen.queryByText(/found|Searching/)).not.toBeInTheDocument();
    // The chat doesn't depend on it.
    expect(screen.getByLabelText("Message")).toBeInTheDocument();

    // A press as Safari's engine makes one, which puts the keyboard on no button and
    // takes it from where it was: the page puts it on the box itself, at the press, and
    // not only where the button had it as it went.
    act(() => {
      theBox().blur();
    });
    expect(document.body).toHaveFocus();
    fireEvent.click(again());

    expect(theBox()).toHaveFocus();
    expect(theBox()).toHaveValue("tyre");
    await stands("Searching…");
    answer.release();
    await stands("1 conversation found.");
    expect(asked(api)).toEqual(["tyre", "tyre"]);
    expect(theBox()).toHaveFocus();
  });

  it("brings no rows of other words back when it is asked again", async () => {
    let tries = 0;
    const second = later(() => json(200, foundPage([chains])));
    searchable({
      ty: [tyres, sky],
      chai: (call) => ((tries += 1) === 1 ? lost() : second.answer(call)),
    });
    const user = await opened();
    await write(user, "ty");
    await stands("2 conversations found.");
    await write(user, "chai");
    await screen.findByText("The search couldn’t be made.");

    await user.click(again());

    // What "ty" found was on the page before the failure, and stays away after it.
    await stands("Searching…");
    expect(queryFoundList()).not.toBeInTheDocument();
    second.release();
    await stands("1 conversation found.");
    expect(rows().map(([title]) => title)).toEqual(["Chains"]);
  });

  it("is asked again at Enter in the box too, for the same words", async () => {
    const answer = later(() => json(200, foundPage([tyres])));
    const api = searchable().on(SEARCH, lost, answer.answer);
    const user = await opened();
    await write(user, "tyre");
    await screen.findByText("The search couldn’t be made.");

    await user.type(theBox(), "{Enter}");

    await stands("Searching…");
    expect(
      screen.queryByText("The search couldn’t be made."),
    ).not.toBeInTheDocument();
    answer.release();
    await stands("1 conversation found.");
    expect(asked(api)).toEqual(["tyre", "tyre"]);
    expect(theBox()).toHaveFocus();

    // Found, the same words ask for nothing more.
    await user.type(theBox(), "{Enter}");
    await idle(ASKS_AFTER_MS + 100);
    expect(asked(api)).toEqual(["tyre", "tyre"]);
  });

  it("isn't tried again by itself", async () => {
    timersByHand();
    const api = searchable({ tyre: lost });
    const user = await opened();
    await write(user, "tyre");
    await screen.findByText("The search couldn’t be made.");

    await timersPass(60 * SECOND);

    expect(api.to(SEARCH)).toHaveLength(1);
  });

  it("goes by itself once the window's return has it read, and leaves the keyboard on the box and not on nothing", async () => {
    const clock = clockAt();
    const api = searchable().on(SEARCH, lost, lost, () =>
      json(200, foundPage([tyres])),
    );
    const user = await opened();
    await write(user, "tyre");
    await screen.findByText("The search couldn’t be made.");
    again().focus();

    // While it still can't be made, the notice and its button stay, with the keyboard.
    clock.advance(6 * SECOND);
    await returnToWindow();
    await waitFor(() => {
      expect(api.to(SEARCH)).toHaveLength(2);
    });
    await idle(50);
    expect(again()).toHaveFocus();

    clock.advance(6 * SECOND);
    await returnToWindow();

    await stands("1 conversation found.");
    expect(theBox()).toHaveFocus();
  });

  it("takes the keyboard from nobody when it goes by itself", async () => {
    const clock = clockAt();
    searchable().on(SEARCH, lost, () => json(200, foundPage([tyres])));
    const user = await opened();
    await write(user, "tyre");
    await screen.findByText("The search couldn’t be made.");
    await user.click(screen.getByLabelText("Message"));

    clock.advance(6 * SECOND);
    await returnToWindow();

    await stands("1 conversation found.");
    expect(screen.getByLabelText("Message")).toHaveFocus();
  });
});

describe("what was found is read again", () => {
  it("when an answer has ended, as the list is", async () => {
    const api = searchable();
    api
      .on(TURNS, () => streamed("cut_off.sse"))
      // The conversation that was continued has moved to the top.
      .on(SEARCH, () =>
        json(
          200,
          foundPage(api.to(TURNS).length === 0 ? [tyres, sky] : [sky, tyres]),
        ),
      );
    const user = await opened(`/c/${SKY}`);
    await screen.findByText("Echo: Why is the sky blue?");
    await write(user, "b");
    await stands("2 conversations found.");
    const lists = api.to(LIST).length;

    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");

    await waitFor(() => {
      expect(rows().map(([title]) => title)).toEqual([
        "Why is the sky blue?",
        "Flat tyres",
      ]);
    });
    expect(api.to(LIST).length).toBeGreaterThan(lists);
    expect(new Set(asked(api))).toEqual(new Set(["b"]));
  });

  it("when the window is returned to", async () => {
    timersByHand();
    const api = searchable().on(
      SEARCH,
      () => json(200, foundPage([tyres])),
      () => json(200, foundPage([sky, tyres])),
    );
    const user = await opened();
    await write(user, "b");
    await stands("1 conversation found.");

    await returnMuchLater();

    await stands("2 conversations found.");
    expect(asked(api)).toEqual(["b", "b"]);
  });

  it("and not on a timer, while a title is on its way", async () => {
    timersByHand();
    const pending = { title_pending: true };
    const api = searchable({ tyre: [{ ...tyres, ...pending }] }).on(LIST, () =>
      json(200, listed([summary(TYRES, "Flat tyres", pending)])),
    );
    const user = await opened();
    await write(user, "tyre");
    await stands("1 conversation found.");
    const lists = api.to(LIST).length;

    // The looks are the list's own: each once the half a second is over in which SWR
    // leaves one out after an answer, which runs by itself.
    for (const look of [1, 2]) {
      await idle(TITLE_LOOK_MS / 2 + 50);
      await timersPass(TITLE_LOOK_MS);
      await waitFor(() => {
        expect(api.to(LIST)).toHaveLength(lists + look);
      });
    }
    expect(api.to(SEARCH)).toHaveLength(1);
  });

  it("and not because a search was made while an answer is being written", async () => {
    // What the conversation calls when something changed stays one function: a new one
    // would run the conversation's effects again, and read both lists at every search.
    const turn = sentByHand("answer.sse");
    const api = searchable({ tyre: [tyres], chain: [chains] }).on(
      TURNS,
      turn.answer,
    );
    const user = await opened();
    await ask(user, "Why is the sky blue?");
    turn.send(5);
    await screen.findByText(/^Echo:/);
    await waitFor(() => {
      expect(api.to(LIST)).toHaveLength(2); // the server has the question
    });

    await write(user, "tyre");
    await stands("1 conversation found.");
    await write(user, "chain");
    await waitFor(() => {
      expect(rows()).toEqual([["Chains"]]);
    });
    await idle(50);

    expect(api.to(LIST)).toHaveLength(2);
    expect(asked(api)).toEqual(["tyre", "chain"]);
    turn.end();
    await waitFor(() => {
      expect(asked(api)).toEqual(["tyre", "chain", "chain"]);
    });
  });
});

describe("the session's end", () => {
  it("takes the words and what they found with it, when somebody logs out", async () => {
    const api = searchable({ tyre: [tyres] })
      .on(
        SESSION,
        () => json(200, account()),
        () => json(201, GUEST),
      )
      .on(LOG_OUT, () => new Response(null, { status: 204 }));
    const user = await opened("/account");
    await write(user, "tyre");
    await stands("1 conversation found.");

    await user.click(screen.getByRole("button", { name: "Log out" }));

    await screen.findByRole("link", { name: "Log in" });
    await screen.findByRole("link", { name: "Flat tyres" });
    expect(theBox()).toHaveValue("");
    theListIsBack();
    await idle(ASKS_AFTER_MS + 100);
    expect(asked(api)).toEqual(["tyre"]);
  });

  it("takes them too where a login makes the guest an account, with the list on the page throughout", async () => {
    let searches = 0;
    const second = later(() => json(200, foundPage([tyres])));
    const api = searchable({
      tyre: (call) =>
        (searches += 1) === 1
          ? json(200, foundPage([tyres, sky]))
          : second.answer(call),
    }).on(LOG_IN, () => json(200, account()));
    const user = await opened("/login");
    await write(user, "tyre");
    await stands("2 conversations found.");

    await user.type(screen.getByLabelText("Email address"), "ada@example.com");
    await user.type(
      screen.getByLabelText("Password"),
      "correct horse battery{Enter}",
    );

    await screen.findByRole("link", { name: "Account: ada@example.com" });
    await screen.findByRole("link", { name: "Flat tyres" });
    expect(theBox()).toHaveValue("");
    theListIsBack();
    await idle(ASKS_AFTER_MS + 100);
    expect(asked(api)).toEqual(["tyre"]);

    // Nor do its rows come back for the next session's first words, which are the same
    // words here: another session's search is none of this one's, so they are asked for.
    await write(user, "tyre");
    await stands("Searching…");
    expect(queryFoundList()).not.toBeInTheDocument();
    expect(asked(api)).toEqual(["tyre", "tyre"]);
    second.release();
    await stands("1 conversation found.");
  });

  it("isn't waited for by a page that is loaded again: the browser keeps nothing of a search", async () => {
    const api = searchable({ tyre: [tyres] });
    const user = await opened();
    await write(user, "tyre");
    await stands("1 conversation found.");
    window.dispatchEvent(new PageTransitionEvent("pagehide"));
    document.body.replaceChildren(); // the page is closed

    await opened();

    expect(theBox()).toHaveValue("");
    theListIsBack();
    expect(asked(api)).toEqual(["tyre"]);
  });
});

describe("a list that is put away and brought back", () => {
  const listButton = () =>
    screen.getByRole("button", { name: "Conversations" });

  it.each([
    ["", false],
    [", in StrictMode as in development", true],
  ])(
    "has the words and what they found again, and asks for nothing%s",
    async (_, strict) => {
      const api = searchable({ tyre: [tyres] });
      const user = await opened("/", { strict });
      await write(user, "tyre");
      await stands("1 conversation found.");

      await user.click(listButton());
      expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
      await user.click(listButton());

      expect(theBox()).toHaveValue("tyre");
      expect(rows()).toHaveLength(1);
      expect(
        screen.getByRole("button", { name: "Clear the search" }),
      ).toBeInTheDocument();
      await idle(ASKS_AFTER_MS + 100);
      expect(asked(api)).toEqual(["tyre"]);

      // The words it was brought back with are its own to change.
      await user.click(
        screen.getByRole("button", { name: "Clear the search" }),
      );
      expect(theBox()).toHaveValue("");
      theListIsBack();
    },
  );

  it("has them again too where a found row put it away, in a narrow window", async () => {
    narrowWindow();
    const api = searchable({ blue: [tyres, sky] });
    const user = open();
    await user.click(
      await screen.findByRole("button", { name: "Conversations" }),
    );
    await screen.findByRole("link", { name: "Flat tyres" });
    await write(user, "blue");
    await stands("2 conversations found.");

    await user.click(
      within(foundList()).getByRole("link", { name: /^Why is the sky blue/ }),
    );

    // Choosing one puts the list away: the chat is what was asked for. The row went with
    // the list, and the keyboard is on what holds the chat.
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();

    await user.click(listButton());

    expect(theBox()).toHaveValue("blue");
    expect(rows()).toHaveLength(2);
    expect(
      within(foundList()).getByRole("link", { name: /^Why is the sky blue/ }),
    ).toHaveAttribute("aria-current", "page");
    expect(asked(api)).toEqual(["blue"]);
  });

  it("has the words that were typed a moment before it was put away, asked for once", async () => {
    const api = searchable({ tyre: [tyres] });
    await opened();
    takeTheTimers();

    writeAtOnce("tyre");
    fireEvent.click(listButton());
    fireEvent.click(listButton());
    expect(theBox()).toHaveValue("tyre");
    await timersPass(2 * ASKS_AFTER_MS);
    vi.useRealTimers();

    await stands("1 conversation found.");
    expect(asked(api)).toEqual(["tyre"]);
  });
});
