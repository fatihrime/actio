import { describe, expect, it } from "vitest";

import { callsOf, callUnderWay } from "./calls";
import type { ChatMessage } from "./messages";

/** One part of a message, as the library keeps it. */
type Part = ChatMessage["parts"][number];

/** A call whose tool has its input and hasn't ended: under way, or, in an answer that is
 * over, one that didn't finish. */
function calling(toolName: string, input: unknown, id = "call-0"): Part {
  return {
    type: "dynamic-tool",
    toolCallId: id,
    toolName,
    state: "input-available",
    input,
  };
}

/** A call whose tool ran, and showed `output`. */
function ran(
  toolName: string,
  input: unknown,
  output: unknown,
  id = "call-0",
): Part {
  return {
    type: "dynamic-tool",
    toolCallId: id,
    toolName,
    state: "output-available",
    input,
    output,
  };
}

/** A call that didn't run, for the reason its tool gave. */
function failed(
  toolName: string,
  input: unknown,
  errorText: string,
  id = "call-0",
): Part {
  return {
    type: "dynamic-tool",
    toolCallId: id,
    toolName,
    state: "output-error",
    input,
    errorText,
  };
}

const THOUGHT: Part = { type: "reasoning", text: "They want a saddle." };
const WORDS: Part = { type: "text", text: "A saddle is a seat." };

/** What a search showed: its query, and its results' addresses and titles. */
function searched(query: unknown, results: unknown): unknown {
  return { query, results };
}

/** The sentence of each item of `parts`. */
function sentences(parts: Part[]): string[] {
  return (callsOf(parts)?.items ?? []).map((item) => item.said);
}

describe("callUnderWay", () => {
  it.each([
    {
      input: { query: "velora saddles" },
      words: "Searching the web for “velora saddles”…",
    },
    {
      input: { query: "  velora\n\t saddles " },
      words: "Searching the web for “velora saddles”…",
    },
    { input: { query: "   " }, words: "Searching the web…" },
    { input: { query: 7 }, words: "Searching the web…" },
    { input: {}, words: "Searching the web…" },
    { input: "velora saddles", words: "Searching the web…" },
  ])("says what a search under way looks for: $words", ({ input, words }) => {
    expect(callUnderWay([calling("search_web", input)])).toBe(words);
  });

  it.each([
    {
      input: { url: "https://www.example.com/saddles" },
      words: "Reading www.example.com…",
    },
    {
      input: { url: "http://example.org/velora", find: " saddle\n height " },
      words: "Reading example.org, looking for “saddle height”…",
    },
    {
      input: { url: "http://example.org/velora", find: " " },
      words: "Reading example.org…",
    },
    {
      input: { url: "http://example.org/velora", find: 7 },
      words: "Reading example.org…",
    },
    // What the tool reads, but `URL` doesn't, or isn't of the web: no name is said.
    { input: { url: "example.com/page" }, words: "Reading a page…" },
    { input: { url: "javascript:alert(1)" }, words: "Reading a page…" },
    { input: { url: "file:///etc/passwd" }, words: "Reading a page…" },
    { input: { url: "plain words" }, words: "Reading a page…" },
    { input: { url: 7, find: "saddle" }, words: "Reading a page…" },
    { input: {}, words: "Reading a page…" },
    { input: null, words: "Reading a page…" },
  ])("says what a page read under way is: $words", ({ input, words }) => {
    expect(callUnderWay([calling("read_page", input)])).toBe(words);
  });

  it("says that the time is looked at, whatever the zone", () => {
    expect(
      callUnderWay([calling("current_time", { timezone: "Asia/Tokyo" })]),
    ).toBe("Looking at the time…");
    expect(callUnderWay([calling("current_time", {})])).toBe(
      "Looking at the time…",
    );
  });

  it("says that a tool is used, never the name a model wrote", () => {
    expect(callUnderWay([calling("<b>look_up</b>", { word: "saddle" })])).toBe(
      "Using a tool…",
    );
  });

  it("says what the last call does, after a thought and an earlier call", () => {
    expect(
      callUnderWay([
        THOUGHT,
        ran("search_web", { query: "a" }, searched("a", []), "call-1"),
        calling("current_time", {}, "call-2"),
      ]),
    ).toBe("Looking at the time…");
  });

  it("says what the first of a request's calls does while it runs, and then the next one's", () => {
    // All of a request's calls are said before the first is run, and they are run in
    // the order made: the first that hasn't ended is the one whose tool runs.
    const first = { url: "https://example.com/a" };
    const second = { url: "https://example.org/b" };
    expect(
      callUnderWay([
        calling("read_page", first, "call-1"),
        calling("read_page", second, "call-2"),
        calling("current_time", {}, "call-3"),
      ]),
    ).toBe("Reading example.com…");
    expect(
      callUnderWay([
        ran("read_page", first, { url: first.url, title: "A" }, "call-1"),
        calling("read_page", second, "call-2"),
        calling("current_time", {}, "call-3"),
      ]),
    ).toBe("Reading example.org…");
    expect(
      callUnderWay([
        ran("read_page", first, { url: first.url, title: "A" }, "call-1"),
        failed("read_page", second, "No site was found.", "call-2"),
        calling("current_time", {}, "call-3"),
      ]),
    ).toBe("Looking at the time…");
  });

  it.each<{ how: string; parts: Part[] }>([
    { how: "an answer with no call", parts: [THOUGHT, WORDS] },
    { how: "nothing at all", parts: [] },
    {
      how: "a call that ran, last",
      parts: [ran("current_time", {}, { timezone: "UTC" })],
    },
    {
      how: "a call that failed, last",
      parts: [failed("current_time", {}, "No time zone is called that.")],
    },
    {
      how: "calls that have all ended, with the next step begun and words after them",
      parts: [
        ran("current_time", {}, { timezone: "UTC" }, "call-1"),
        failed("current_time", {}, "No time zone is called that.", "call-2"),
        { type: "step-start" },
        WORDS,
      ],
    },
  ])("says nothing of $how", ({ parts }) => {
    expect(callUnderWay(parts)).toBeNull();
  });
});

describe("callsOf", () => {
  it.each<{ how: string; parts: Part[] }>([
    { how: "words alone", parts: [WORDS] },
    { how: "a thought and words", parts: [THOUGHT, WORDS] },
    { how: "nothing", parts: [] },
  ])("says nothing of an answer with no call: $how", ({ parts }) => {
    expect(callsOf(parts)).toBeNull();
  });

  it("says a turn that looked at the time once and failed once, as the recorded one", () => {
    const parts: Part[] = [
      THOUGHT,
      failed(
        "current_time",
        { timezone: "Mars/Olympus_Mons" },
        "No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC.",
        "call-1",
      ),
      ran(
        "current_time",
        { timezone: "Asia/Tokyo" },
        { time: "2026-11-10T21:00:00+09:00", timezone: "Asia/Tokyo" },
        "call-2",
      ),
      WORDS,
    ];

    expect(callsOf(parts)).toEqual({
      summary: "1 look at the time, 1 call that failed",
      items: [
        {
          id: "call-1",
          said: "Couldn't look at the time. No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC.",
          sources: [],
        },
        { id: "call-2", said: "Looked at the time in Asia/Tokyo", sources: [] },
      ],
    });
  });

  it("says a search, a page read and a page that couldn't be, each with its sources", () => {
    const parts: Part[] = [
      ran(
        "search_web",
        { query: "velora saddles" },
        searched("velora saddles", [
          {
            url: "https://www.example.com/tern",
            title: "Velora Tern 3, ridden for a year",
          },
          { url: "http://example.org/velora/saddle", title: "" },
        ]),
        "call-0",
      ),
      ran(
        "read_page",
        { url: "http://example.org/velora/saddle", find: "saddle height" },
        { url: "http://example.org/velora/saddle", title: "Saddle height" },
        "call-1",
      ),
      failed(
        "read_page",
        { url: "https://forum.example.net/t/1" },
        "No site was found at that address.",
        "call-2",
      ),
    ];

    expect(callsOf(parts)).toEqual({
      summary: "1 web search, 1 page read, 1 call that failed",
      items: [
        {
          id: "call-0",
          said: "Searched the web for “velora saddles”",
          sources: [
            {
              title: "Velora Tern 3, ridden for a year",
              address: "https://www.example.com/tern",
              link: true,
            },
            {
              title: null,
              address: "http://example.org/velora/saddle",
              link: true,
            },
          ],
        },
        {
          id: "call-1",
          said: "Read a page, looking for “saddle height”",
          sources: [
            {
              title: "Saddle height",
              address: "http://example.org/velora/saddle",
              link: true,
            },
          ],
        },
        {
          id: "call-2",
          said: "Couldn't read https://forum.example.net/t/1. No site was found at that address.",
          sources: [],
        },
      ],
    });
  });

  describe("the sentence", () => {
    it.each<{ parts: Part[]; summary: string }>([
      {
        parts: [ran("search_web", { query: "a" }, searched("a", []))],
        summary: "1 web search",
      },
      {
        parts: [
          ran("search_web", { query: "a" }, searched("a", []), "call-0"),
          ran("search_web", { query: "b" }, searched("b", []), "call-1"),
        ],
        summary: "2 web searches",
      },
      {
        parts: [ran("read_page", {}, { url: "https://example.com/" })],
        summary: "1 page read",
      },
      {
        parts: [
          ran("read_page", {}, {}, "call-0"),
          ran("read_page", {}, {}, "call-1"),
        ],
        summary: "2 pages read",
      },
      {
        parts: [ran("current_time", {}, { timezone: "UTC" })],
        summary: "1 look at the time",
      },
      {
        parts: [
          ran("current_time", {}, {}, "call-0"),
          ran("current_time", {}, {}, "call-1"),
        ],
        summary: "2 looks at the time",
      },
      {
        parts: [ran("look_up", { word: "saddle" }, { word: "saddle" })],
        summary: "1 call of another tool",
      },
      {
        parts: [
          ran("look_up", {}, {}, "call-0"),
          ran("weather", {}, {}, "call-1"),
        ],
        summary: "2 calls of other tools",
      },
      {
        parts: [failed("search_web", { query: "a" }, "The web search isn't.")],
        summary: "1 call that failed",
      },
      {
        parts: [
          failed("read_page", {}, "No site.", "call-0"),
          failed("look_up", {}, "No word.", "call-1"),
        ],
        summary: "2 calls that failed",
      },
    ])("says $summary", ({ parts, summary }) => {
      expect(callsOf(parts)?.summary).toBe(summary);
    });

    it("says the kinds in the order of each one's first call that ran, and the calls that failed last", () => {
      const parts: Part[] = [
        failed("search_web", { query: "a" }, "Not now.", "call-0"),
        ran("read_page", {}, {}, "call-1"),
        ran("look_up", {}, {}, "call-2"),
        ran("search_web", { query: "b" }, searched("b", []), "call-3"),
        ran("read_page", {}, {}, "call-4"),
        calling("current_time", {}, "call-5"),
        ran("current_time", {}, {}, "call-6"),
        THOUGHT,
        WORDS,
      ];

      expect(callsOf(parts)?.summary).toBe(
        "2 pages read, 1 call of another tool, 1 web search, 1 look at the time, 2 calls that failed",
      );
      // Each call an item, in the answer's order.
      expect(callsOf(parts)?.items.map((item) => item.id)).toEqual([
        "call-0",
        "call-1",
        "call-2",
        "call-3",
        "call-4",
        "call-5",
        "call-6",
      ]);
    });
  });

  describe("a call that didn't run", () => {
    it.each<{ part: Part; words: string }>([
      {
        part: failed("search_web", { query: " velora\n saddles" }, "Not now."),
        words: "Couldn't search the web for “velora saddles”. Not now.",
      },
      {
        part: failed("search_web", { query: 7 }, "Not now."),
        words: "Couldn't search the web. Not now.",
      },
      {
        part: failed("search_web", "velora", "Not now."),
        words: "Couldn't search the web. Not now.",
      },
      {
        part: failed("read_page", { url: "http://caddy/" }, "Not public."),
        words: "Couldn't read http://caddy/. Not public.",
      },
      {
        part: failed("read_page", { url: " " }, "No address."),
        words: "Couldn't read a page. No address.",
      },
      {
        part: failed("read_page", { url: 7 }, "No address."),
        words: "Couldn't read a page. No address.",
      },
      {
        part: failed("current_time", { timezone: "Mars" }, "No such zone."),
        words: "Couldn't look at the time. No such zone.",
      },
      {
        part: failed("look_up", {}, "No tool is called that here."),
        words: "Couldn't call look_up. No tool is called that here.",
      },
      {
        part: failed("", {}, "No tool is called that here."),
        words: "Couldn't call a tool. No tool is called that here.",
      },
    ])("says what it couldn't do, and why: $words", ({ part, words }) => {
      expect(sentences([part])).toEqual([words]);
    });

    it("says of a call still waiting in an answer that is over that it didn't finish", () => {
      expect(
        sentences([
          calling("search_web", { query: "velora" }, "call-0"),
          calling("read_page", { url: "https://example.com/" }, "call-1"),
          calling("current_time", {}, "call-2"),
          calling("look_up", {}, "call-3"),
        ]),
      ).toEqual([
        "Couldn't search the web for “velora”. It didn't finish.",
        "Couldn't read https://example.com/. It didn't finish.",
        "Couldn't look at the time. It didn't finish.",
        "Couldn't call look_up. It didn't finish.",
      ]);
      expect(callsOf([calling("current_time", {})])?.summary).toBe(
        "1 call that failed",
      );
    });

    it("has no source, and its address is no link", () => {
      expect(
        callsOf([
          failed(
            "read_page",
            { url: "https://example.com/" },
            "The site took too long to answer.",
          ),
        ])?.items[0]?.sources,
      ).toEqual([]);
    });
  });

  describe("a search that ran", () => {
    it("says the query it searched, before the one its model wrote", () => {
      expect(
        sentences([
          ran(
            "search_web",
            { query: "  velora   saddles " },
            searched("velora saddles", [{ url: "https://example.com/" }]),
          ),
        ]),
      ).toEqual(["Searched the web for “velora saddles”"]);
    });

    it.each([
      { output: searched(null, [{ url: "https://example.com/" }]) },
      { output: searched("  ", [{ url: "https://example.com/" }]) },
      { output: { results: [{ url: "https://example.com/" }] } },
    ])(
      "says the query its model wrote where what it showed has none",
      ({ output }) => {
        expect(
          sentences([ran("search_web", { query: "velora" }, output)]),
        ).toEqual(["Searched the web for “velora”"]);
      },
    );

    it("says no query where there is none", () => {
      expect(
        sentences([
          ran("search_web", {}, { results: [{ url: "https://example.com/" }] }),
        ]),
      ).toEqual(["Searched the web"]);
    });

    it("says that it found nothing, with no source", () => {
      expect(
        callsOf([ran("search_web", { query: "q" }, searched("q", []))])?.items,
      ).toEqual([
        {
          id: "call-0",
          said: "Searched the web for “q”, and found nothing",
          sources: [],
        },
      ]);
      expect(sentences([ran("search_web", {}, { results: [] })])).toEqual([
        "Searched the web, and found nothing",
      ]);
    });

    it.each([
      { how: "no object", output: "five results" },
      { how: "nothing", output: null },
      { how: "results that are no list", output: searched("q", "results") },
      { how: "no results", output: { query: "q" } },
    ])(
      "says what it searched, and no source, where what it showed is $how",
      ({ output }) => {
        expect(
          callsOf([ran("search_web", { query: "q" }, output)])?.items,
        ).toEqual([
          { id: "call-0", said: "Searched the web for “q”", sources: [] },
        ]);
      },
    );

    it("keeps each result with an address, in their order, and passes over the others", () => {
      const results = [
        { url: "https://example.com/1", title: " One \n title " },
        { title: "No address" },
        { url: 7, title: "An address that is a number" },
        { url: " ", title: "A blank address" },
        "a result that is no object",
        null,
        { url: "https://example.org/2", title: 7 },
        { url: "https://example.net/3" },
        { url: "https://example.net/4", title: "   " },
      ];

      expect(
        callsOf([ran("search_web", { query: "q" }, searched("q", results))])
          ?.items[0]?.sources,
      ).toEqual([
        { title: "One title", address: "https://example.com/1", link: true },
        { title: null, address: "https://example.org/2", link: true },
        { title: null, address: "https://example.net/3", link: true },
        { title: null, address: "https://example.net/4", link: true },
      ]);
    });

    it.each([
      "javascript:alert(1)",
      "file:///etc/passwd",
      "data:text/html,<b>hi</b>",
      "plain words",
      "example.com/page",
      "//example.com/page",
      // `URL` reads each of these as a site of the web, and a browser, in a link, as a
      // path of the site the page itself is on.
      "http:page",
      "https:example.com/page",
      " https://example.com/page",
      // It begins as an address of the web, and names no site.
      "http://",
      "https://exa mple.com/page",
    ])("says %s as text, never as a link", (address) => {
      expect(
        callsOf([
          ran(
            "search_web",
            { query: "q" },
            searched("q", [{ url: address, title: "A title" }]),
          ),
        ])?.items[0]?.sources,
      ).toEqual([{ title: "A title", address, link: false }]);
    });

    it.each(["http://example.org/a", "https://example.com/a?b=c#d"])(
      "says %s as a link",
      (address) => {
        expect(
          callsOf([
            ran(
              "search_web",
              { query: "q" },
              searched("q", [{ url: address }]),
            ),
          ])?.items[0]?.sources[0]?.link,
        ).toBe(true);
      },
    );
  });

  describe("a page read", () => {
    const page = { url: "https://example.com/tern", title: "Tern 3" };

    it("says the page as its one source", () => {
      expect(
        callsOf([ran("read_page", { url: "https://example.com/tern" }, page)])
          ?.items,
      ).toEqual([
        {
          id: "call-0",
          said: "Read a page",
          sources: [
            {
              title: "Tern 3",
              address: "https://example.com/tern",
              link: true,
            },
          ],
        },
      ]);
    });

    it.each([
      { input: { find: "saddle" }, words: "Read a page, looking for “saddle”" },
      {
        input: { find: "  saddle \n height" },
        words: "Read a page, looking for “saddle height”",
      },
      { input: { find: "  " }, words: "Read a page" },
      { input: { find: 7 }, words: "Read a page" },
      { input: { from: 7500 }, words: "Read a page, from character 7,500" },
      { input: { from: "7500" }, words: "Read a page, from character 7,500" },
      { input: { from: 1 }, words: "Read a page, from character 1" },
      { input: { from: 0 }, words: "Read a page" },
      { input: { from: "0" }, words: "Read a page" },
      { input: { from: -1 }, words: "Read a page" },
      { input: { from: "-1" }, words: "Read a page" },
      { input: { from: 1.5 }, words: "Read a page" },
      { input: { from: "1.5" }, words: "Read a page" },
      { input: { from: "7,500" }, words: "Read a page" },
      { input: { from: " 7500" }, words: "Read a page" },
      { input: { from: "seven" }, words: "Read a page" },
      { input: { from: null }, words: "Read a page" },
      {
        input: { find: "saddle", from: 11247 },
        words: "Read a page, looking for “saddle”, from character 11,247",
      },
      { input: "https://example.com/tern", words: "Read a page" },
    ])("says $words", ({ input, words }) => {
      expect(sentences([ran("read_page", input, page)])).toEqual([words]);
    });

    it.each([
      { how: "no object", output: "Tern 3" },
      { how: "nothing", output: null },
      { how: "an object without an address", output: { title: "Tern 3" } },
      {
        how: "an address that is no string",
        output: { url: 7, title: "Tern 3" },
      },
    ])("has no source where what it showed is $how", ({ output }) => {
      expect(
        callsOf([ran("read_page", { url: "https://example.com/" }, output)])
          ?.items,
      ).toEqual([{ id: "call-0", said: "Read a page", sources: [] }]);
    });

    it("says a page without a title by its address alone, and one that is no web address as text", () => {
      expect(
        callsOf([
          ran("read_page", {}, { url: "https://example.com/", title: "" }),
          ran("read_page", {}, { url: "file:///etc/passwd", title: "passwd" }),
        ])?.items.flatMap((item) => item.sources),
      ).toEqual([
        { title: null, address: "https://example.com/", link: true },
        { title: "passwd", address: "file:///etc/passwd", link: false },
      ]);
    });
  });

  describe("the time looked at", () => {
    it.each([
      {
        output: { time: "2026-11-10T21:00:00+09:00", timezone: "Asia/Tokyo" },
        words: "Looked at the time in Asia/Tokyo",
      },
      {
        output: { time: "2026-11-10T12:00:00+00:00" },
        words: "Looked at the time",
      },
      { output: { timezone: " " }, words: "Looked at the time" },
      { output: { timezone: 9 }, words: "Looked at the time" },
      { output: "Asia/Tokyo", words: "Looked at the time" },
      { output: null, words: "Looked at the time" },
    ])("says $words", ({ output, words }) => {
      expect(sentences([ran("current_time", {}, output)])).toEqual([words]);
    });
  });

  describe("another tool", () => {
    it("says its name as the model wrote it, as text", () => {
      expect(
        sentences([ran("<b>look_up</b>", { word: "saddle" }, { word: "x" })]),
      ).toEqual(["Called <b>look_up</b>"]);
      expect(sentences([ran(" ", {}, {})])).toEqual(["Called a tool"]);
    });
  });
});
