import { describe, expect, it } from "vitest";

import { ApiProblem } from "@/lib/api/client";
import type { Model, Problem, Turn } from "@/lib/api/client";
import { freeModel, model, secondModel, turn } from "@/tests/fake-api";
import { recorded } from "@/tests/recorded";

import {
  canRetry,
  DELETED,
  explain,
  isUnreachable,
  keptNothing,
  meetsInShort,
  NOT_KEPT,
  outcomeOf,
  waitOf,
} from "./outcomes";

const NOW = Date.parse("2026-11-10T12:00:00Z");

/** A refusal the API was recorded giving, such as `no_budget.json`, with some of it
 * changed. */
function refusal(
  name: string,
  changes: Record<string, unknown> = {},
): ApiProblem {
  const problem = JSON.parse(recorded(name)) as Problem;
  return new ApiProblem({ ...problem, ...changes });
}

/** A refusal as the API words one that no file records. */
function problem(
  status: number,
  detail: string,
  extra: Record<string, unknown> = {},
): ApiProblem {
  return new ApiProblem({
    type: "about:blank",
    title: "",
    status,
    detail,
    ...extra,
  });
}

describe("explain", () => {
  it("says in the page's words that a question brought a file no longer kept, where the API names the document", () => {
    expect(
      explain(
        problem(404, "No such document.", {
          document_id: "01900000-0000-7000-8000-0000000000d1",
        }),
      ),
    ).toBe(
      "A file of this question is no longer kept: a file waits an hour for its question. Take it off, and attach it again.",
    );
    expect(NOT_KEPT).toBe(
      "A file of this question is no longer kept: a file waits an hour for its question. Take it off, and attach it again.",
    );
  });

  it("says any other 404 in the API's words, and a 401 as the session's end", () => {
    expect(explain(problem(404, "No such conversation."))).toBe(
      "No such conversation.",
    );
    expect(
      explain(
        problem(
          401,
          "This needs a session. Start one with POST /api/session/guest.",
        ),
      ),
    ).toBe("Your session has ended.");
  });

  it("says that the conversation was deleted where the page holds that in an error's place, and not of the API's own 404", () => {
    expect(explain(DELETED)).toBe(
      "This conversation was deleted. A question asked here starts a new one.",
    );
    expect(explain(problem(404, "No such conversation."))).not.toBe(
      explain(DELETED),
    );
  });
});

describe("keptNothing", () => {
  it("is so of what the server refuses before it stores a question: by its rules, or with something it needs away", () => {
    for (const status of [400, 403, 404, 409, 422, 429, 503]) {
      expect(keptNothing(problem(status, "Refused."))).toBe(true);
    }
    expect(keptNothing(refusal("no_budget.json"))).toBe(true);
  });

  it("is not so of what may come once the question is stored, or before it is: no answer, a fault, a proxy's refusal, nothing at all", () => {
    for (const status of [500, 502, 504]) {
      expect(keptNothing(problem(status, "Something went wrong."))).toBe(false);
    }
    expect(keptNothing(new TypeError("Failed to fetch"))).toBe(false);
    expect(keptNothing(new DOMException("Aborted", "AbortError"))).toBe(false);
    expect(keptNothing(null)).toBe(false);
  });
});

describe("isUnreachable", () => {
  it("is so of a request that got no answer, and of one a proxy or a failing server answered", () => {
    expect(isUnreachable(new TypeError("Failed to fetch"))).toBe(true);
    for (const status of [500, 502, 503, 504]) {
      expect(isUnreachable(problem(status, "Not now."))).toBe(true);
    }
  });

  it("is not so of what the server refused by its rules, the session's end among it", () => {
    for (const status of [400, 401, 403, 404, 409, 422, 429, 499]) {
      expect(isUnreachable(problem(status, "Refused."))).toBe(false);
    }
  });
});

describe("waitOf", () => {
  /** The API's refusal of a question past its account's pace (`RateLimits.turn` in
   * apps/api/src/actio/api/rate_limits.py), waiting `seconds`. */
  const tooManyMessages = (seconds: number) =>
    problem(
      429,
      `Too many messages in a short time. Try again in ${String(seconds)} seconds.`,
      { limit: "turn_pace", retry_after: seconds },
    );

  it("reads the API's refusal of a question no model has budget left for", () => {
    // It says 60 seconds, and names the model asked.
    expect(waitOf(refusal("no_budget.json"), NOW)).toEqual({
      model: "standard",
      until: NOW + 60_000,
    });
  });

  it("says the model the refusal names, by its id", () => {
    expect(
      waitOf(refusal("no_budget.json", { model: "groq-large" }), NOW),
    ).toEqual({ model: "groq-large", until: NOW + 60_000 });
  });

  it("reads the refusal of too many messages, which names no model, and says none", () => {
    expect(waitOf(tooManyMessages(24), NOW)).toEqual({
      model: null,
      until: NOW + 24_000,
    });
  });

  it("counts the wait of either from the moment the refusal arrived", () => {
    const later = NOW + 7 * 60_000;

    expect(
      waitOf(refusal("no_budget.json", { retry_after: 15 }), later)?.until,
    ).toBe(later + 15_000);
    expect(waitOf(tooManyMessages(15), later)?.until).toBe(later + 15_000);
  });

  it("takes a wait of a day as it is", () => {
    expect(
      waitOf(refusal("no_budget.json", { retry_after: 86_400 }), NOW)?.until,
    ).toBe(NOW + 86_400_000);
  });

  it("leaves the other 429s alone", () => {
    // Too many answers at once: no wait.
    expect(
      waitOf(
        problem(429, "2 answers are already being written for you.", {
          at_once: 2,
        }),
        NOW,
      ),
    ).toBeNull();
    // A usage limit names a window, whatever else it names.
    expect(waitOf(refusal("limit_reached.json"), NOW)).toBeNull();
    expect(
      waitOf(refusal("limit_reached.json", { model: "standard" }), NOW),
    ).toBeNull();
    // So does a question too large for the plan, with no wait.
    expect(
      waitOf(
        refusal("limit_reached.json", {
          retry_after: undefined,
          model: "standard",
        }),
        NOW,
      ),
    ).toBeNull();
    // A window, even one that is no usage window's name.
    expect(
      waitOf(refusal("no_budget.json", { window: "month" }), NOW),
    ).toBeNull();
    // A model, and no wait.
    expect(
      waitOf(refusal("no_budget.json", { retry_after: undefined }), NOW),
    ).toBeNull();
  });

  it("takes a window of nothing for none", () => {
    expect(
      waitOf(refusal("no_budget.json", { window: null }), NOW)?.until,
    ).toBe(NOW + 60_000);
  });

  it("wants a model that is named, or none said at all: one that is nothing, or no text, is of neither kind", () => {
    expect(waitOf(refusal("no_budget.json", { model: null }), NOW)).toBeNull();
    expect(waitOf(refusal("no_budget.json", { model: 1 }), NOW)).toBeNull();
  });

  it("leaves everything else alone", () => {
    // A model can't answer, and says which: no 429. Nor is what the page can't do now.
    expect(waitOf(refusal("no_budget.json", { status: 503 }), NOW)).toBeNull();
    expect(
      waitOf(problem(503, "Try again in a moment.", { retry_after: 5 }), NOW),
    ).toBeNull();
    expect(waitOf(new TypeError("fetch failed"), NOW)).toBeNull();
    expect(waitOf(DELETED, NOW)).toBeNull();
    expect(waitOf(null, NOW)).toBeNull();
  });
});

describe("meetsInShort", () => {
  /** The models on offer: the default, which names "Second model" to stand in for it,
   * Local, and "Second model". */
  const OFFERED = [model({ then: ["second"] }), freeModel(), secondModel()];

  /** What the row of the default says, the list having said `changes` of it. */
  function said(changes: Partial<Model>): string | null {
    return meetsInShort(model({ then: ["second"], ...changes }), OFFERED);
  }

  it.each<[string, Partial<Model>, string | null]>([
    ["isn't downloaded", { status: "missing" }, "Isn't downloaded yet"],
    ["can't be reached", { status: "unreachable" }, "Can't be reached"],
    [
      "isn't downloaded, and is refused by those in its place",
      { asked_first: null, retry_after: 120, passed_over: "missing" },
      "Isn't downloaded yet, and nothing answers in its place for about 2 minutes",
    ],
    [
      "can't be reached, and is refused by those in its place",
      { asked_first: null, retry_after: 120, passed_over: "unreachable" },
      "Can't be reached, and nothing answers in its place for about 2 minutes",
    ],
    [
      "can't be reached, and is refused by those in its place for a second",
      { asked_first: null, retry_after: 1, passed_over: "unreachable" },
      "Can't be reached, and nothing answers in its place for under a minute",
    ],
    [
      "is refused for two minutes, and would be by it alone for longer",
      {
        asked_first: null,
        retry_after: 120,
        passed_over: "limit",
        passed_over_for: 3600,
      },
      "At its provider's limit for about 2 minutes",
    ],
    [
      "is refused for a second",
      { asked_first: null, retry_after: 1 },
      "At its provider's limit for under a minute",
    ],
    [
      "is refused for 59 seconds",
      { asked_first: null, retry_after: 59 },
      "At its provider's limit for under a minute",
    ],
    [
      "is refused for 60 seconds",
      { asked_first: null, retry_after: 60 },
      "At its provider's limit for about 1 minute",
    ],
    [
      "is refused for an hour",
      { asked_first: null, retry_after: 3600 },
      "At its provider's limit for about 1 hour",
    ],
    [
      "is refused for a day",
      { asked_first: null, retry_after: 86_400 },
      "At its provider's limit for about 24 hours",
    ],
    ["is given to it, which keeps failing", { failing: true }, "Keeps failing"],
    [
      "is given to another model first, its own server away",
      { asked_first: "second", passed_over: "unreachable" },
      "Can't be reached: Second model answers for now",
    ],
    [
      "is given to another model first, its own server without it",
      { asked_first: "second", passed_over: "missing" },
      "Isn't downloaded yet: Second model answers for now",
    ],
    [
      "is given to another model first, at its limit for two minutes",
      { asked_first: "second", passed_over: "limit", passed_over_for: 120 },
      "At its provider's limit for about 2 minutes: Second model answers for now",
    ],
    [
      "is given to another model first, at its limit for 59 seconds",
      { asked_first: "second", passed_over: "limit", passed_over_for: 59 },
      "At its provider's limit for under a minute: Second model answers for now",
    ],
    [
      "is given to another model first, as it keeps failing",
      { asked_first: "second", passed_over: "failing" },
      "Keeps failing: Second model answers for now",
    ],
    [
      "is given to another model first, its own server away, and that one keeps failing",
      { asked_first: "second", passed_over: "unreachable", failing: true },
      "Can't be reached: Second model answers for now, and keeps failing",
    ],
    // The list says neither of the two: the page says what it is told, and makes up
    // nothing.
    [
      "is given to another model first, at its limit for nobody says how long",
      { asked_first: "second", passed_over: "limit" },
      "At its provider's limit: Second model answers for now",
    ],
    [
      "is given to another model first, and nobody says why",
      { asked_first: "second" },
      "Second model answers for now",
    ],
    [
      "is given first to a model the list doesn't have",
      { asked_first: "elsewhere" },
      "elsewhere answers for now",
    ],
    [
      "is given to another model first, which keeps failing",
      { asked_first: "second", failing: true },
      "Second model answers for now, and keeps failing",
    ],
    ["is given to it, and nothing is in the way", {}, null],
    // The list says no such thing of a model: nothing of it is made up.
    ["is given to nobody, and nothing says why", { asked_first: null }, null],
  ])("says of a model whose shortest question %s: %s", (_, changes, words) => {
    expect(said(changes)).toBe(words);
  });

  it("says why a model can't answer before anything else", () => {
    expect(said({ status: "unreachable", retry_after: 60 })).toBe(
      "Can't be reached",
    );
    expect(said({ status: "missing", failing: true })).toBe(
      "Isn't downloaded yet",
    );
    expect(said({ status: "missing", asked_first: "second" })).toBe(
      "Isn't downloaded yet",
    );
    // By its own status, whatever else says why: none of its chain can answer.
    expect(said({ status: "missing", passed_over: "unreachable" })).toBe(
      "Isn't downloaded yet",
    );
  });

  it("says a wait before a model that keeps failing, and before another model that answers", () => {
    expect(said({ retry_after: 30, failing: true })).toBe(
      "At its provider's limit for under a minute",
    );
    expect(said({ retry_after: 30, asked_first: "second" })).toBe(
      "At its provider's limit for under a minute",
    );
  });

  it("says that a model keeps failing of the model that does: the row's own, or the other by its title", () => {
    expect(said({ failing: true })).toBe("Keeps failing");
    expect(said({ failing: true, asked_first: "second" })).toBe(
      "Second model answers for now, and keeps failing",
    );
    expect(said({ failing: true, asked_first: "elsewhere" })).toBe(
      "elsewhere answers for now, and keeps failing",
    );
  });

  it("names the other model by its title, from the models it is given", () => {
    const renamed = [model(), secondModel({ title: "Renamed" })];

    expect(meetsInShort(model({ asked_first: "second" }), renamed)).toBe(
      "Renamed answers for now",
    );
    expect(meetsInShort(model({ asked_first: "second" }), [])).toBe(
      "second answers for now",
    );
  });
});

describe("outcomeOf, of a turn that failed", () => {
  /** What the page says of a model that tried to use a tool, which its turn didn't offer. */
  const NO_TOOLS =
    "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words.";
  /** What it says after that, when the server counted the turn all the same. */
  const COUNTED = "What the model wrote was counted against your usage.";

  it.each([true, false])(
    "says a model that tried to use a tool in words of its own, and offers another try (with words: %s)",
    (answered) => {
      // Refused before it wrote anything: nothing was counted.
      const free = turn({ status: "failed", error: "tool_not_offered" });

      expect(free.credits).toBeNull();
      expect(outcomeOf(free, answered)).toBe(NO_TOOLS);
      expect(canRetry(free)).toBe(true);
    },
  );

  it.each([true, false])(
    "says after the failure's words that what the model wrote was counted, by the turn's credits alone (with words: %s)",
    (answered) => {
      const counted = turn({
        status: "failed",
        error: "tool_not_offered",
        credits: 119,
      });

      expect(outcomeOf(counted, answered)).toBe(`${NO_TOOLS} ${COUNTED}`);
      expect(canRetry(counted)).toBe(true);
    },
  );

  it.each([
    [
      "tool_call_failed",
      "The model tried to use a tool, and its server refused the call. Try again, or ask in other words.",
    ],
    [
      "too_many_steps",
      "The model kept using tools and didn't get to an answer. Try again, or ask in other words.",
    ],
    [
      "usage_limit",
      "You reached your usage limit while this answer was being written.",
    ],
  ])(
    "says how a turn that offered the chat's tools failed, %s, in the API's words, and that it was counted",
    (error, words) => {
      // The API's own words for the code, which it streams: a turn reads the same live
      // and after a reload.
      expect(outcomeOf(turn({ status: "failed", error }), true)).toBe(words);
      expect(
        outcomeOf(turn({ status: "failed", error, credits: 140 }), true),
      ).toBe(`${words} ${COUNTED}`);
      expect(canRetry(turn({ status: "failed", error }))).toBe(true);
    },
  );

  it("says of an answer that broke off what is known of it, and never that a connection was lost", () => {
    // A connection that dropped, a server that fell silent, and one that said in the
    // middle of its answer that it was too busy are stored under the one code.
    const brokeOff = turn({ status: "failed", error: "answer_interrupted" });

    expect(outcomeOf(brokeOff, true)).toBe(
      "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
    );
    expect(canRetry(brokeOff)).toBe(true);
  });

  it("says that it was counted of any failed turn the server counted, and of none other", () => {
    expect(
      outcomeOf(
        turn({ status: "failed", error: "model_error", credits: 7 }),
        true,
      ),
    ).toBe(`The model's server failed. ${COUNTED}`);
    expect(
      outcomeOf(turn({ status: "failed", error: "model_error" }), true),
    ).toBe("The model's server failed.");
    // Counted for no credits, as of a model that costs nothing: nothing was taken from
    // the usage, and nothing is said of it.
    expect(
      outcomeOf(
        turn({ status: "failed", error: "tool_not_offered", credits: 0 }),
        true,
      ),
    ).toBe(NO_TOOLS);
    // A stopped answer is counted too, and says nothing of it: its words are its own.
    expect(outcomeOf(turn({ status: "stopped", credits: 7 }), true)).toBe(
      "This answer was stopped before it was finished.",
    );
  });
});

// Another try is offered by the turn's record alone, whatever the turn left: what the
// page says of one with words and of one without is `outcomeOf`'s.
describe("canRetry", () => {
  it.each<[string, Partial<Turn>, boolean]>([
    ["is still running", { status: "running", finish_reason: null }, false],
    ["completed", { status: "completed" }, true],
    ["was stopped", { status: "stopped", finish_reason: null }, true],
    [
      "failed",
      { status: "failed", finish_reason: null, error: "model_error" },
      true,
    ],
    ["was interrupted", { status: "interrupted", finish_reason: null }, true],
    [
      "ended at the longest an answer may be",
      { finish_reason: "length" },
      true,
    ],
    [
      "ended at what a usage limit left it",
      { finish_reason: "length", capped_by_usage: true },
      true,
    ],
    [
      "ended at the longest an answer may take",
      { finish_reason: "time_limit" },
      true,
    ],
    // Another try of the same question meets the window's end again.
    [
      "ended at the end of the context window",
      { finish_reason: "context_window" },
      false,
    ],
    [
      "ended at the end of the context window, its record naming no model that answered",
      { finish_reason: "context_window", answered_by: null },
      false,
    ],
    // The model asked may have a larger one.
    [
      "ended at the end of the window of a model that stood in",
      { finish_reason: "context_window", answered_by: "second" },
      true,
    ],
    ["was completed by a model that stood in", { answered_by: "second" }, true],
    // For another limit than the window's, why the model asked didn't answer changes
    // nothing.
    [
      "ended at the longest an answer of a model that stood in may be, the one asked having had no room",
      { finish_reason: "length", answered_by: "second", passed_over: "room" },
      true,
    ],
    [
      "was completed by a model that stood in, the one asked having had no room",
      { answered_by: "second", passed_over: "context_overflow" },
      true,
    ],
  ])("says of a turn that %s: %s", (_, changes, again) => {
    expect(canRetry(turn(changes))).toBe(again);
  });
});

// A model that stood in for the one asked filled its own window: whether the one asked may
// answer another try goes by why it didn't answer this one (ADR 0028, revision "a turn says
// why its model didn't answer, and the page says so from the stand-in's first piece on").
describe("the end of the window of a model that stood in", () => {
  const filled = (code: string | null | undefined): Turn =>
    turn({
      finish_reason: "context_window",
      answered_by: "second",
      passed_over: code,
    });

  it.each(["room", "context_overflow"])(
    "is the end of it where the model asked had no room either, by %s: no try is advised, nor offered",
    (code) => {
      const withWords = outcomeOf(filled(code), true);
      const without = outcomeOf(filled(code), false);

      expect(withWords).toBe(
        "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: the answer stops here. Start a new chat to go on.",
      );
      expect(without).toBe(
        "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: it wrote no answer. Start a new chat to go on.",
      );
      expect(`${String(withWords)} ${String(without)}`).not.toMatch(
        /try again/i,
      );
      expect(canRetry(filled(code))).toBe(false);
    },
  );

  it.each([
    "unreachable",
    "missing",
    "limit",
    "failing",
    "model_unavailable",
    "model_missing",
    "model_refused",
    "model_too_slow",
    "answer_interrupted",
    "model_error",
    // As of a turn recorded before the record said why, and of a later API's own code.
    null,
    undefined,
    "asleep",
  ])(
    "is followed by another try where the model asked didn't answer for another reason: %s",
    (code) => {
      expect(outcomeOf(filled(code), true)).toBe(
        "Another model answered in place of the one you asked, and the conversation has filled its context window: the answer stops here. Try again, or start a new chat to go on.",
      );
      expect(outcomeOf(filled(code), false)).toBe(
        "Another model answered in place of the one you asked, and the conversation has filled its context window: it wrote no answer. Try again, or start a new chat to go on.",
      );
      expect(canRetry(filled(code))).toBe(true);
    },
  );
});

describe("outcomeOf, of a limit that ended an answer", () => {
  /** What the page says of a turn asked of the default model, which left an answer with
   * words in it or didn't. */
  function said(changes: Partial<Turn>, answered: boolean): string | null {
    return outcomeOf(turn(changes), answered);
  }

  const ASKED_TO_THINK =
    " Try again, or turn off “Think before answering” first.";

  // A model asked in the place of the one asked reached a limit of its own: the model
  // asked may write longer, or be given longer.
  it.each<[string, Partial<Turn>, boolean, string]>([
    [
      "the longest answer of a model that stood in, after words",
      { finish_reason: "length" },
      true,
      "Another model answered in place of the one you asked, and reached the longest an answer of its own may be: the answer stops here.",
    ],
    [
      "the longest answer of a model that stood in, while it was asked to think",
      { finish_reason: "length", thinking: true },
      false,
      `Another model answered in place of the one you asked, and was still thinking when it reached the longest an answer of its own may be: it wrote no answer.${ASKED_TO_THINK}`,
    ],
    [
      "the longest answer of a model that stood in, before a word",
      { finish_reason: "length" },
      false,
      "Another model answered in place of the one you asked, and reached the longest an answer of its own may be: it wrote no answer.",
    ],
    [
      "the time of a model that stood in, after words",
      { finish_reason: "time_limit" },
      true,
      "Another model answered in place of the one you asked, and took the longest an answer of its own may take: the answer stops here.",
    ],
    [
      "the time of a model that stood in, while it was asked to think",
      { finish_reason: "time_limit", thinking: true },
      false,
      `Another model answered in place of the one you asked, and was still thinking after the longest an answer of its own may take: it wrote no answer.${ASKED_TO_THINK}`,
    ],
    [
      "the time of a model that stood in, before a word",
      { finish_reason: "time_limit" },
      false,
      "Another model answered in place of the one you asked, and took the longest an answer of its own may take: it wrote no answer.",
    ],
  ])("says %s", (_, changes, answered, words) => {
    expect(said({ ...changes, answered_by: "second" }, answered)).toBe(words);
  });

  it.each([true, false])(
    "says what a usage limit left an answer as it is, whoever answered it (with words: %s)",
    (answered) => {
      // The credits were held for the model asked.
      const capped = {
        finish_reason: "length",
        capped_by_usage: true,
      } as const;
      const words =
        "This answer stops here: your usage limit left no room for more of it.";

      expect(said({ ...capped, answered_by: "second" }, answered)).toBe(words);
      expect(said(capped, answered)).toBe(words);
    },
  );

  it.each<[string, Partial<Turn>]>([
    ["the model asked wrote", {}],
    ["names no model that answered", { answered_by: null }],
  ])(
    "says the limits of a turn whose record %s in the words of the model asked",
    (_, whose) => {
      expect(said({ finish_reason: "length", ...whose }, true)).toBe(
        "The answer reached the longest a single answer may be, and stops here.",
      );
      expect(
        said({ finish_reason: "length", thinking: true, ...whose }, false),
      ).toBe(
        `The model was still thinking when it reached the longest a single answer may be, and wrote no answer.${ASKED_TO_THINK}`,
      );
      expect(said({ finish_reason: "length", ...whose }, false)).toBe(
        "The model reached the longest a single answer may be, and wrote no answer.",
      );
      expect(said({ finish_reason: "time_limit", ...whose }, true)).toBe(
        "The answer took the longest a single answer may take, and stops here.",
      );
      expect(
        said({ finish_reason: "time_limit", thinking: true, ...whose }, false),
      ).toBe(
        `The model was still thinking after the longest a single answer may take, and wrote no answer.${ASKED_TO_THINK}`,
      );
      expect(said({ finish_reason: "time_limit", ...whose }, false)).toBe(
        "The model took the longest a single answer may take, and wrote no answer.",
      );
    },
  );
});
