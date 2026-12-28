// An answer whose model called the chat's tools holds each call as a part of its own
// (ADR 0068). The page never draws a call in the answer's article, which is the model's
// words alone: once the answer's turn has ended, one folded line under it says what its
// tools did, and opens to each call, with what it looked for and the places it read or
// found; and while the answer arrives, the line that waits says what a call under way
// does, and waits for the model after it until something of the answer is drawn again
// (ADR 0071). The words are lib/chat/calls.ts's, and tested there; here, when the line is
// on the page, where, how a person and a screen reader find it, and what the line that
// waits says as a turn's calls arrive.
//
// The recordings are the API's: a turn whose model thought, called `current_time` twice,
// once for a zone there is none of, and answered in words after (`tools.sse`), and that
// conversation read back (`with_tools.json`); and a turn whose model searched the web,
// read one of the results, looking for words, couldn't read another, and answered in
// words (`sources.sse`), and that conversation read back (`with_sources.json`).
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Conversation } from "@/lib/api/client";
import {
  answer,
  conversation,
  fakeApi,
  json,
  question,
  sentByHand,
  streamed,
} from "@/tests/fake-api";
import { holdFrames } from "@/tests/frames";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";

/** What the list under the line is called, for a screen reader. */
const LIST = "What the tools did";
/** What the answer took, under it: the line after this one. */
const TOOK = "What this answer took";

// The recorded answer of `tools.sse` and `with_tools.json`.
/** What it says, after its calls. */
const TIME_WORDS =
  "Echo: Tuesday, 10 November 2026, 21:00 in Asia/Tokyo (UTC+09:00)";
/** What it thought, before them. */
const THOUGHT = "They want the time in two places.";
/** What its line says. */
const TIME_LINE = "1 look at the time, 1 call that failed";
/** What each of its calls says, opened. */
const TIME_ITEMS = [
  "Couldn't look at the time. No time zone is called that.",
  "Looked at the time in Asia/Tokyo",
];

// The recorded answer of `sources.sse` and `with_sources.json`.
/** What it says, after its calls. */
const SOURCES_WORDS =
  "Set the saddle so that your leg is almost straight at the bottom of a turn.";
/** What its line says. */
const SOURCES_LINE = "1 web search, 1 page read, 1 call that failed";
/** What the search found, the page read and the page that couldn't be read. */
const FOUND = [
  {
    title: "Velora Tern 3, ridden for a year",
    address: "https://www.example.com/reviews/velora-tern-3",
  },
  {
    title: "Saddle height | Velora Cycles",
    address: "http://example.org/velora/saddle-height",
  },
  {
    title: "Tern 3 saddle: too high?",
    address: "https://forum.example.net/t/tern-3-saddle",
  },
];
const READ = FOUND[1];
const UNREAD = FOUND[2];
/** What each of its calls says, opened, above its sources. */
const SOURCES_ITEMS = [
  "Searched the web for “velora tern 3 saddle height”",
  "Read a page, looking for “saddle height”",
  `Couldn't read ${UNREAD?.address ?? ""}. No site was found at that address.`,
];

function stored(name: string): Conversation {
  return JSON.parse(recorded(name)) as Conversation;
}

/** The answer on the page. */
function theAnswer(): HTMLElement {
  return screen.getByRole("article", { name: "Actio" });
}

/** The folded line that says what the answer's tools did, found by its sentence. */
async function lineSaying(summary: string): Promise<HTMLDetailsElement> {
  const line = (await screen.findByText(summary)).closest("details");
  if (line === null) {
    throw new Error("the line is no folded line");
  }
  return line;
}

/** What a folded line holds, its elements by their names: its `summary` alone until it
 * is first opened, and its list after it from then on. */
function heldBy(line: HTMLElement): string[] {
  return Array.from(line.children, (child) => child.tagName);
}

/** The items of the opened line's list, each a call: its own, not its sources'. */
function calls(): HTMLElement[] {
  return Array.from(
    screen.getByRole("list", { name: LIST }).children,
  ) as HTMLElement[];
}

/** What a call's item says, above its sources. */
function sentenceOf(item: HTMLElement): string {
  return item.firstChild?.textContent ?? "";
}

/** The places a call's item names: each one's title and address, as its item says
 * them. */
function sourcesOf(item: HTMLElement): { title: string; address: string }[] {
  const list = item.querySelector("ul");
  if (list === null) {
    return [];
  }
  return Array.from(list.children, (source) => {
    const [title, address] = Array.from(
      source.children,
      (each) => each.textContent,
    );
    return { title: title ?? "", address: address ?? "" };
  });
}

/** Give the page a moment with what has just arrived, when nothing is to change for
 * it: whatever it does with an answer takes it milliseconds. */
async function afterAMoment(): Promise<void> {
  await act(
    () =>
      new Promise<void>((resolve) => {
        setTimeout(resolve, 100);
      }),
  );
}

/** A recorded turn the test sends by hand, up to the event it names: `to(type, nth)`
 * sends every event up to the `nth` of that type, counted from 1, and `end` the rest. */
function sentUpTo(name: string): {
  answer: ReturnType<typeof sentByHand>["answer"];
  to: (type: string, nth?: number) => void;
  end: () => void;
} {
  const sending = sentByHand(name);
  const events = recorded(name)
    .split("\n\n")
    .filter((event) => event.trim() !== "");
  let sent = 0;
  return {
    answer: sending.answer,
    to: (type, nth = 1) => {
      let seen = 0;
      const at = events.findIndex((event) => {
        if (event.includes(`"type":"${type}"`)) {
          seen += 1;
        }
        return seen === nth;
      });
      if (at < 0) {
        throw new Error(`${name} has no event ${type} number ${String(nth)}`);
      }
      sending.send(at + 1 - sent);
      sent = at + 1;
    },
    end: sending.end,
  };
}

describe("what an answer's tools did", () => {
  it("is one folded line under a stored answer, closed, holding its sentence alone, after the article and before what the answer took", async () => {
    fakeApi().on(CONVERSATION, () => json(200, stored("with_tools.json")));
    const user = open(`/c/${RECORDED.conversation}`);

    const line = await lineSaying(TIME_LINE);
    const shown = theAnswer();
    // Its open state is the browser's alone: nothing of the page's opens it.
    expect(line).not.toHaveAttribute("open");
    expect(heldBy(line)).toEqual(["SUMMARY"]);
    expect(line.textContent).toBe(TIME_LINE);
    // Hidden or not, there is no list, and nothing draws one a moment later.
    await afterAMoment();
    expect(heldBy(line)).toEqual(["SUMMARY"]);
    expect(
      screen.queryByRole("list", { name: LIST, hidden: true }),
    ).not.toBeInTheDocument();
    // After the answer, never in it: the article is the model's thought and words, and
    // nothing of the calls.
    expect(shown).not.toContainElement(line);
    expect(within(shown).getByText(TIME_WORDS)).toBeVisible();
    expect(within(shown).getByText(THOUGHT)).toBeInTheDocument();
    expect(shown.textContent).not.toContain("time zone");
    expect(shown.textContent).not.toContain("look at the time");
    // The answer, what its tools did, what it took: in that order.
    expect(shown.nextElementSibling).toBe(line);
    expect(line.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );
    // The log says what is added to it, and this is no news.
    expect(line).toHaveAttribute("aria-live", "off");
    // The turn completed: nothing is said of how it ended, and another try is offered
    // after everything that is said of the answer.
    expect(
      screen.queryByText("The model gave no answer."),
    ).not.toBeInTheDocument();
    expect(
      screen
        .getByRole("list", { name: TOOK })
        .compareDocumentPosition(
          screen.getByRole("button", { name: "Try again" }),
        ),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    await user.click(screen.getByText(TIME_LINE));

    expect(line).toHaveAttribute("open");
    expect(line).toContainElement(screen.getByRole("list", { name: LIST }));
    expect(calls().map(sentenceOf)).toEqual(TIME_ITEMS);
    // The time names no place.
    expect(calls().map(sourcesOf)).toEqual([[], []]);
    expect(within(line).queryByRole("link")).toBeNull();
  });

  it("opens to each call with the places it read or found, a web address a link that leads there in a new tab with no referrer, and the article the model's words alone", async () => {
    fakeApi().on(CONVERSATION, () => json(200, stored("with_sources.json")));
    const user = open(`/c/${RECORDED.conversation}`);

    const line = await lineSaying(SOURCES_LINE);
    const shown = theAnswer();
    expect(shown.textContent).toBe(SOURCES_WORDS);
    expect(shown.nextElementSibling).toBe(line);
    expect(line.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );

    await user.click(screen.getByText(SOURCES_LINE));

    const [search, read, unread] = calls();
    if (search === undefined || read === undefined || unread === undefined) {
      throw new Error("the line has fewer than three calls");
    }
    expect(calls().map(sentenceOf)).toEqual(SOURCES_ITEMS);
    expect(sourcesOf(search)).toEqual(FOUND);
    expect(sourcesOf(read)).toEqual([READ]);
    // The page that couldn't be read is said in the sentence, as text alone.
    expect(sourcesOf(unread)).toEqual([]);
    expect(within(unread).queryByRole("link")).toBeNull();
    // Each place's address is a link, whose words are the address, whole.
    const links = within(line).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      ...FOUND.map(({ address }) => address),
      READ?.address,
    ]);
    for (const link of links) {
      expect(link).toHaveAttribute("href", link.textContent);
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
    }
    // Lists a screen reader is told are lists: the calls, and each one's places.
    expect(within(search).getByRole("list")).toBeInTheDocument();
  });

  it("says an address a tool showed that isn't of the web as text, never as a link", async () => {
    // The recorded conversation, with two of the addresses its search showed written
    // otherwise: one of a file, and one that a browser would read, in a link, as a path
    // of the site the page itself is on.
    const NOT_OF_THE_WEB = ["file:///etc/passwd", "http:page"];
    const kept = stored("with_sources.json");
    let written = 0;
    for (const message of kept.messages) {
      for (const part of message.parts) {
        if (part.type !== "dynamic-tool" || part.toolName !== "search_web") {
          continue;
        }
        const results = (part as { output?: { results?: { url: string }[] } })
          .output?.results;
        for (const [at, address] of NOT_OF_THE_WEB.entries()) {
          const result = results?.[at];
          if (result !== undefined) {
            result.url = address;
            written += 1;
          }
        }
      }
    }
    expect(written).toBe(NOT_OF_THE_WEB.length);
    fakeApi().on(CONVERSATION, () => json(200, kept));
    const user = open(`/c/${RECORDED.conversation}`);

    await user.click(await screen.findByText(SOURCES_LINE));

    const [search] = calls();
    if (search === undefined) {
      throw new Error("the line has no call");
    }
    // Each is said, whole, under its title, where its link would stand.
    expect(sourcesOf(search).map(({ address }) => address)).toEqual([
      ...NOT_OF_THE_WEB,
      UNREAD?.address,
    ]);
    // And only the third, an address of the web, is a link.
    expect(
      within(search)
        .getAllByRole("link")
        .map((link) => link.getAttribute("href")),
    ).toEqual([UNREAD?.address]);
    for (const address of NOT_OF_THE_WEB) {
      expect(within(search).getByText(address).closest("a")).toBeNull();
    }
  });

  it("has its list in the very click on the line that opens it, before the line's toggle", async () => {
    fakeApi().on(CONVERSATION, () => json(200, stored("with_sources.json")));
    open(`/c/${RECORDED.conversation}`);
    const line = await lineSaying(SOURCES_LINE);
    const toggles: string[] = [];
    line.addEventListener("toggle", () => toggles.push("toggle"));

    fireEvent.click(screen.getByText(SOURCES_LINE));

    expect(toggles).toEqual([]);
    expect(line).toHaveAttribute("open");
    expect(heldBy(line)).toEqual(["SUMMARY", "UL"]);
    expect(calls().map(sentenceOf)).toEqual(SOURCES_ITEMS);
    // And the toggle that follows changes nothing.
    await waitFor(() => {
      expect(toggles).toEqual(["toggle"]);
    });
    expect(heldBy(line)).toEqual(["SUMMARY", "UL"]);
    // Folded again, it keeps its list.
    fireEvent.click(screen.getByText(SOURCES_LINE));
    await waitFor(() => {
      expect(line).not.toHaveAttribute("open");
    });
    expect(heldBy(line)).toEqual(["SUMMARY", "UL"]);
  });

  it("has its list at the line's own toggle where the line was opened another way than by a press on it", async () => {
    fakeApi().on(CONVERSATION, () => json(200, stored("with_tools.json")));
    open(`/c/${RECORDED.conversation}`);
    const line = await lineSaying(TIME_LINE);

    // As a script would open it, or a browser by itself: no click on its sentence.
    act(() => {
      line.open = true;
    });

    await waitFor(() => {
      expect(heldBy(line)).toEqual(["SUMMARY", "UL"]);
    });
    expect(calls().map(sentenceOf)).toEqual(TIME_ITEMS);
  });

  it.each([
    { name: "answer.sse", words: "Echo: Why is the sky blue?" },
    { name: "figures.sse", words: "Thirty-four tokens, in four seconds." },
  ])(
    "is not said under an answer that called no tool, as $name: what it took is the answer's next sibling",
    async ({ name, words }) => {
      fakeApi().on(TURNS, () => streamed(name));
      const user = open();

      await ask(user, "A question.");

      const took = await screen.findByRole("list", { name: TOOK });
      expect(theAnswer().textContent).toBe(words);
      expect(theAnswer().nextElementSibling).toBe(took);
      expect(document.querySelector("details")).toBeNull();
    },
  );

  it("is not said under a stored answer that called no tool", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Why is the sky blue?"),
          answer(
            RECORDED.answer,
            "Blue light scatters most.",
            RECORDED.question,
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    const took = await screen.findByRole("list", { name: TOOK });
    expect(theAnswer().nextElementSibling).toBe(took);
    expect(document.querySelector("details")).toBeNull();
  });
});

describe("what the tools of an answer that arrives did", () => {
  it.each([
    { name: "tools.sse", summary: TIME_LINE, words: TIME_WORDS },
    { name: "sources.sse", summary: SOURCES_LINE, words: SOURCES_WORDS },
  ])(
    "is said of $name once it has ended, folded, as of the stored answer",
    async ({ name, summary, words }) => {
      fakeApi().on(TURNS, () => streamed(name));
      const user = open();

      await ask(user, "A question.");

      const line = await lineSaying(summary);
      expect(within(theAnswer()).getByText(words)).toBeVisible();
      expect(theAnswer().nextElementSibling).toBe(line);
      expect(line.nextElementSibling).toBe(
        screen.getByRole("list", { name: TOOK }),
      );
      expect(line).not.toHaveAttribute("open");
      expect(heldBy(line)).toEqual(["SUMMARY"]);

      await user.click(screen.getByText(summary));

      expect(calls().map(sentenceOf)).toEqual(
        name === "tools.sse" ? TIME_ITEMS : SOURCES_ITEMS,
      );
    },
  );

  it("is not said while it arrives, nor once its last chunk is in before the stream has ended, and comes a frame after its last words, with what it took", async () => {
    const answering = sentUpTo("sources.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, "A question.");
    answering.to("text-delta", 2);
    await waitFor(() => {
      expect(theAnswer().textContent).toBe(SOURCES_WORDS);
    });
    expect(screen.queryByText(SOURCES_LINE)).not.toBeInTheDocument();
    // The turn as it was recorded, with every call: the answer is still arriving.
    answering.to("finish");
    await afterAMoment();
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
    expect(screen.queryByText(SOURCES_LINE)).not.toBeInTheDocument();
    // From here a frame comes only when the test says so.
    const nextFrame = holdFrames();

    answering.end();

    expect(
      await screen.findByRole("button", { name: "Send" }),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(screen.queryByText(SOURCES_LINE)).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: TOOK })).not.toBeInTheDocument();

    act(() => {
      nextFrame();
    });

    // Both at once, in the order the page draws them: no frame came between.
    const line = await lineSaying(SOURCES_LINE);
    expect(theAnswer().nextElementSibling).toBe(line);
    expect(line.nextElementSibling).toBe(
      screen.getByRole("list", { name: TOOK }),
    );
  });
});

describe("the line that waits in an answer whose model calls a tool", () => {
  it("says what a call under way does, under the thought drawn before it, waits for the model after the call's end, and goes when the words come", async () => {
    const answering = sentUpTo("tools.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, "What time is it on Mars, and in Tokyo?");

    answering.to("reasoning-end");
    const thought = await within(
      await screen.findByRole("article", { name: "Actio" }),
    ).findByText(THOUGHT);
    // The thought is drawn, open as it arrives, and nothing waits.
    expect(within(theAnswer()).queryByRole("status")).toBeNull();

    answering.to("tool-input-available");

    const line = await within(theAnswer()).findByRole("status");
    expect(line).toHaveTextContent("Looking at the time…");
    // Under the thought, which stays open, in the answer's article: the line is the
    // article's last element, after the thought's.
    expect(theAnswer().lastElementChild).toBe(line);
    expect(line.previousElementSibling).toContainElement(thought);
    expect(line.previousElementSibling).toHaveAttribute("open");
    expect(screen.getByText("Thinking…")).toBeVisible();

    // The second call is said before the first has run: it waits for it.
    answering.to("tool-input-available", 2);
    await afterAMoment();
    expect(line).toHaveTextContent("Looking at the time…");

    // Both have run: the model is asked again, and nothing of it is drawn yet.
    answering.to("tool-output-available");
    await waitFor(() => {
      expect(line).toHaveTextContent("Waiting for the model…");
    });
    // A new step, and its words' piece begun with no words yet, draw nothing.
    answering.to("text-start");
    await afterAMoment();
    expect(line).toHaveTextContent("Waiting for the model…");
    // One and the same element all along, whose words changed, and no other: none
    // under the question either.
    expect(within(theAnswer()).getAllByRole("status")).toEqual([line]);
    expect(screen.getAllByText("Waiting for the model…")).toEqual([line]);

    answering.to("text-delta");

    await waitFor(() => {
      expect(line).not.toBeInTheDocument();
    });
    expect(within(theAnswer()).queryByRole("status")).toBeNull();

    answering.end();
    await waitFor(() => {
      expect(within(theAnswer()).getByText(TIME_WORDS)).toBeVisible();
    });
    expect(screen.queryByText(/Waiting for the model/)).not.toBeInTheDocument();
    expect(screen.queryByText("Looking at the time…")).not.toBeInTheDocument();
  });

  it("says what each call under way looks for, and waits for the model between them", async () => {
    const answering = sentUpTo("sources.sse");
    fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, "How high should a Velora Tern 3's saddle stand?");

    answering.to("start-step");
    const line = await within(
      await screen.findByRole("article", { name: "Actio" }),
    ).findByRole("status");
    expect(line).toHaveTextContent("Waiting for the model…");

    answering.to("tool-input-available");
    await waitFor(() => {
      expect(line).toHaveTextContent(
        "Searching the web for “velora tern 3 saddle height”…",
      );
    });

    answering.to("tool-output-available");
    await waitFor(() => {
      expect(line).toHaveTextContent("Waiting for the model…");
    });
    answering.to("start-step", 2);
    await afterAMoment();
    expect(line).toHaveTextContent("Waiting for the model…");

    answering.to("tool-input-available", 2);
    await waitFor(() => {
      expect(line).toHaveTextContent(
        "Reading example.org, looking for “saddle height”…",
      );
    });
    // The request's second call is said before its first has run, and waits for it: the
    // line goes on saying the page that is being read.
    answering.to("tool-input-available", 3);
    await afterAMoment();
    expect(line).toHaveTextContent(
      "Reading example.org, looking for “saddle height”…",
    );
    // The first has been read: the second's turn.
    answering.to("tool-output-available", 2);
    await waitFor(() => {
      expect(line).toHaveTextContent("Reading forum.example.net…");
    });

    answering.to("tool-output-error");
    await waitFor(() => {
      expect(line).toHaveTextContent("Waiting for the model…");
    });
    // The article held the line alone all along: nothing of a call is drawn.
    expect(theAnswer().children).toHaveLength(1);

    answering.to("text-delta");

    await waitFor(() => {
      expect(line).not.toBeInTheDocument();
    });
    answering.end();
    await waitFor(() => {
      expect(theAnswer().textContent).toBe(SOURCES_WORDS);
    });
  });
});
