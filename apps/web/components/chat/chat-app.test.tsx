// The chat, driven as a person would: through the page, against a fake API that
// answers with the API's recorded streams (tests/fake-api.ts).
import { act, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type {
  Conversation,
  MessageMetadata,
  Model,
  StoredMessage,
  Turn,
} from "@/lib/api/client";
import { isId } from "@/lib/ids";
import { clockAt, timersByHand, timersPass } from "@/tests/clock";
import {
  answer,
  brokenAfter,
  chained,
  conversation,
  fakeApi,
  GUEST,
  heldAfter,
  json,
  later,
  model,
  models,
  nothing,
  problem,
  question,
  refused,
  secondModel,
  streamed,
  turn,
} from "@/tests/fake-api";
import type { Answer, Call, FakeApi } from "@/tests/fake-api";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CANCEL = "POST /api/conversations/*/turns/*/cancel";
const STREAM = "GET /api/conversations/*/turns/*/stream";
const CONVERSATION = "GET /api/conversations/*";
const LIST = "GET /api/conversations";
const USAGE = "GET /api/usage";
const SECOND_ANSWER = "01900000-0000-7000-8000-000000000004";
/** An exchange before the recorded one, in a stored conversation. */
const EARLIER = {
  question: "01900000-0000-7000-8000-0000000000b1",
  answer: "01900000-0000-7000-8000-0000000000b2",
};
/** What the page says of a turn that completed, and left no answer. */
const NO_ANSWER = "The model gave no answer.";
/** What it says of a model asked to think, that thought all a single answer may hold. */
const THOUGHT_TOO_LONG =
  "The model was still thinking when it reached the longest a single answer may be, and wrote no answer. Try again, or turn off “Think before answering” first.";
/** What it says of a model asked to think, that thought all the time an answer may take. */
const THOUGHT_TOO_SLOW =
  "The model was still thinking after the longest a single answer may take, and wrote no answer. Try again, or turn off “Think before answering” first.";
/** What it says of an interrupted turn. */
const BROKE_OFF =
  "This answer broke off: the server that was writing it was restarted, or stopped answering.";
/** What it says of an answer of a model that stood in for the one asked, and filled its
 * own context window: with words, and without. */
const STOOD_IN_FILLED =
  "Another model answered in place of the one you asked, and the conversation has filled its context window: the answer stops here. Try again, or start a new chat to go on.";
const STOOD_IN_FILLED_EMPTY =
  "Another model answered in place of the one you asked, and the conversation has filled its context window: it wrote no answer. Try again, or start a new chat to go on.";
/** The same, where the one asked had no room for the conversation either. */
const NEITHER_HAD_ROOM =
  "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: the answer stops here. Start a new chat to go on.";
const NEITHER_HAD_ROOM_EMPTY =
  "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: it wrote no answer. Start a new chat to go on.";
/** The code of a turn whose model tried to use a tool, which its turn didn't offer, and
 * what the page says of it: then, where the server counted it all the same, more. */
const TOOL_NOT_OFFERED = "tool_not_offered";
const NO_TOOLS =
  "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words.";
const COUNTED = "What the model wrote was counted against your usage.";

/** The recorded answer as a model left it that thought and wrote no words, of `by`. */
function thoughtAlone(
  by: Turn,
  parentId: string = RECORDED.question,
): StoredMessage {
  return {
    ...answer(RECORDED.answer, "", parentId, by),
    parts: [
      { type: "reasoning", text: "They want the news. A web search would do." },
    ],
  };
}

/** The turn a recorded stream that failed ends with, as its last metadata says it: what
 * the conversation says of it once it is stored. */
function failedTurnOf(name: string): Turn {
  const ended = recorded(name)
    .split("\n\n")
    .map((event) => event.replace(/^data: /, ""))
    .filter((payload) => payload.startsWith("{"))
    .map(
      (payload) =>
        JSON.parse(payload) as {
          type: string;
          messageMetadata?: MessageMetadata;
        },
    )
    .filter((chunk) => chunk.type === "message-metadata")
    .at(-1)?.messageMetadata?.turn;
  if (ended === undefined || ended === null) {
    throw new Error(`${name} ends with no turn`);
  }
  return ended;
}

/** What the page posted to start a turn. */
interface Posted {
  message?: { id: string; parts: unknown[] };
  parent_id?: string | null;
  answer_to?: string;
  thinking: boolean;
}

function posted(call: Call | undefined): Posted {
  expect(call, "no turn was requested").toBeDefined();
  return call?.body as Posted;
}

/** The conversation id in a call's path. */
function conversationOf(call: Call | undefined): string {
  return call?.path.split("/")[3] ?? "";
}

/** The id of the question the page sent in its first turn. */
function sentQuestion(api: FakeApi): string {
  return posted(api.to(TURNS)[0]).message?.id ?? "";
}

/** The recorded conversation's question, while its answer is being written: by
 * another window, or by this page before it was reloaded. */
function beingWritten(): Conversation {
  return conversation(
    RECORDED.conversation,
    [question(RECORDED.question, "Why is the sky blue?")],
    turn({ status: "running", finish_reason: null, credits: null }),
  );
}

/** The same conversation once the answer is written. */
function written(text: string): Conversation {
  return conversation(RECORDED.conversation, [
    question(RECORDED.question, "Why is the sky blue?"),
    answer(RECORDED.answer, text, RECORDED.question),
  ]);
}

/** What the page says when a request found no server. */
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";

/** Where the page reads along with the recorded turn. */
const RECORDED_STREAM = `/api/conversations/${RECORDED.conversation}/turns/${RECORDED.turn}/stream`;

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

describe("a first visit", () => {
  it("starts a guest session, and shows where to write", async () => {
    const api = fakeApi();

    open();

    expect(await screen.findByLabelText("Message")).toBeInTheDocument();
    expect(api.to("POST /api/session/guest")).toHaveLength(1);
    expect(screen.getByText(/Answered by Qwen 3.5 4B/)).toBeInTheDocument();
    // What holds the page takes the keyboard only while the page puts it there: a
    // press on what is in it would put it there otherwise.
    expect(screen.getByRole("main")).not.toHaveAttribute("tabindex");
  });

  it("keeps the header's buttons in their places, out of reach, until the session is known", async () => {
    let start: (response: Response) => void = () => undefined;
    const api = fakeApi().on(
      "POST /api/session/guest",
      () =>
        new Promise<Response>((resolve) => {
          start = resolve;
        }),
    );

    open();

    await waitFor(() => {
      expect(api.to("POST /api/session/guest")).toHaveLength(1);
    });
    expect(screen.getByText("Starting…")).toBeInTheDocument();
    // There, so that nothing moves when they can be used. Not found by their role:
    // a person neither sees them nor reaches them.
    const list = screen.getByLabelText("Conversations", { selector: "button" });
    const newChat = screen.getByText("New chat", { selector: "button" });
    for (const button of [list, newChat]) {
      expect(button).toBeDisabled();
    }
    expect(
      screen.queryByRole("button", { name: "Conversations" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "New chat" }),
    ).not.toBeInTheDocument();

    start(json(201, GUEST));

    // The same buttons, which kept their size.
    expect(await screen.findByRole("button", { name: "Conversations" })).toBe(
      list,
    );
    expect(screen.getByRole("button", { name: "New chat" })).toBe(newChat);
    for (const button of [list, newChat]) {
      expect(button).toBeEnabled();
    }
  });

  it("says how long to wait when the network has started too many guests", async () => {
    const api = fakeApi().on(
      "POST /api/session/guest",
      () =>
        problem(
          429,
          "Too many new guests from your network. Try again in 2 minutes.",
          { retry_after: 120 },
        ),
      () => json(201, GUEST),
    );

    const user = open();

    expect(
      await screen.findByText(
        "Too many new guests from your network. Try again in 2 minutes.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Message")).not.toBeInTheDocument();
    expect(api.to("POST /api/session/guest")).toHaveLength(1); // not retried by itself

    await user.click(screen.getByRole("button", { name: "Try again" }));

    // The button went with its notice, and "Starting…" stands there: the keyboard is
    // on what holds them, and stays there when the chat comes.
    const main = screen.getByRole("main");
    expect(main).toHaveFocus();
    expect(main).toHaveAttribute("tabindex", "-1");
    expect(await screen.findByLabelText("Message")).toBeInTheDocument();
    expect(main).toHaveFocus();
    // It shows where the browser says that the keyboard is to be shown, inside its
    // own edge.
    expect(main).toHaveClass(
      "focus-visible:outline-2",
      "focus-visible:-outline-offset-2",
      "focus-visible:outline-ring",
    );

    // The keyboard goes on: from then on it can't take it, as before.
    await user.tab();

    expect(main).not.toHaveFocus();
    expect(main).not.toHaveAttribute("tabindex");
  });

  it("says so when the server can't be reached", async () => {
    fakeApi().on("POST /api/session/guest", () => {
      throw new TypeError("fetch failed");
    });

    open();

    expect(
      await screen.findByText(/Actio's server can't be reached/),
    ).toBeInTheDocument();
  });
});

describe("the empty conversation's sentence on the model that answers", () => {
  const HERE = "Answered by Qwen 3.5 4B, which runs on this installation.";
  const OUTSIDE =
    "Answered by Qwen 3.5 4B, which runs outside this installation: what you write is sent to its server.";
  const AT_TIMES =
    "Answered by Qwen 3.5 4B, which runs on this installation, or by a model outside it when this one can't answer.";
  /** The default model as the list says it of one whose server is away, and that
   * `second` answers for now. */
  const answeredFor: Partial<Model> = {
    then: ["second"],
    asked_first: "second",
    passed_over: "unreachable",
  };

  it.each<[string, Partial<Model>, Partial<Model>, string]>([
    ["runs here", {}, {}, HERE],
    ["runs outside", { outside: true }, {}, OUTSIDE],
    [
      "runs here, with a model outside in its place when it can't answer",
      { then: ["second"] },
      { outside: true },
      AT_TIMES,
    ],
    // It says where the model runs, and not who answers now.
    ["runs here, and one here answers for now", answeredFor, {}, HERE],
    [
      "runs here, and one outside answers for now",
      answeredFor,
      { outside: true },
      AT_TIMES,
    ],
    [
      "runs outside, and one here answers for now",
      { ...answeredFor, outside: true },
      {},
      OUTSIDE,
    ],
  ])("says of one that %s: %s", async (_, its, seconds, sentence) => {
    fakeApi().on("GET /api/models", () =>
      json(200, {
        default: "standard",
        models: [model(its), secondModel(seconds)],
      }),
    );

    open();

    // One paragraph, whole, under what the page asks.
    const said = await screen.findByText(/^Answered by /);
    expect(said.textContent).toBe(sentence);
    expect(said.previousElementSibling).toHaveTextContent(
      "What would you like to know?",
    );
  });
});

describe("asking a question", () => {
  it("sends it under ids the page made, and shows the answer", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    const call = api.to(TURNS)[0];
    const body = posted(call);
    expect(body).toEqual({
      message: {
        id: body.message?.id,
        parts: [{ type: "text", text: "Why is the sky blue?" }],
      },
      parent_id: null,
      thinking: false,
    });
    expect(isId(body.message?.id ?? "")).toBe(true);
    expect(isId(conversationOf(call))).toBe(true);
    // The question is on the page, and the box is empty for the next one.
    expect(
      within(screen.getByRole("article", { name: "You" })).getByText(
        "Why is the sky blue?",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toHaveValue("");
  });

  it("gives the conversation its address once the server has it", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();
    expect(window.location.pathname).toBe("/");

    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");

    expect(window.location.pathname).toBe(
      `/c/${conversationOf(api.to(TURNS)[0])}`,
    );
    // The page already has the conversation: it isn't loaded again.
    expect(api.to(CONVERSATION)).toHaveLength(0);
  });

  it("sends the next question as following the answer", async () => {
    const api = fakeApi().on(
      TURNS,
      () => streamed("answer.sse"),
      () => streamed("cut_off.sse", SECOND_ANSWER),
    );
    const user = open();

    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");
    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");

    const [first, second] = api.to(TURNS);
    expect(conversationOf(second)).toBe(conversationOf(first));
    expect(posted(second).parent_id).toBe(RECORDED.answer);
    expect(posted(second).message?.id).not.toBe(posted(first).message?.id);
    expect(screen.getAllByRole("article")).toHaveLength(4);
  });

  it("sends with Enter, and keeps Shift+Enter for a new line", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();

    await user.type(
      await screen.findByLabelText("Message"),
      "Two{Shift>}{Enter}{/Shift}lines{Enter}",
    );

    await screen.findByText("Echo: Why is the sky blue?");
    expect(posted(api.to(TURNS)[0]).message?.parts).toEqual([
      { type: "text", text: "Two\nlines" },
    ]);
  });

  it("sends nothing while the box is empty", async () => {
    const api = fakeApi();
    const user = open();

    await user.type(await screen.findByLabelText("Message"), "   {Enter}");

    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(api.to(TURNS)).toHaveLength(0);
  });
});

describe("reasoning", () => {
  it("is asked for with the switch, and shown apart from the answer", async () => {
    const api = fakeApi().on(TURNS, () => streamed("reasoning.sse"));
    const user = open();

    await user.click(await screen.findByLabelText("Think before answering"));
    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(posted(api.to(TURNS)[0]).thinking).toBe(true);
    // Folded away once the answer is there, and still on the page to open.
    const reasoning = screen.getByText("Blue light scatters most.");
    expect(reasoning.closest("details")).not.toHaveAttribute("open");
    expect(screen.getByText("Thought before answering")).toBeInTheDocument();
  });

  it("stays switched on for the next visit", async () => {
    fakeApi();
    const user = open();

    await user.click(await screen.findByLabelText("Think before answering"));

    expect(window.localStorage.getItem("actio.thinking")).toBe("on");
  });

  it("isn't offered for a model that can't reason", async () => {
    const api = fakeApi()
      .on("GET /api/models", () => json(200, models({ thinking: false })))
      .on(TURNS, () => streamed("answer.sse"));
    window.localStorage.setItem("actio.thinking", "on"); // from an earlier model
    const user = open();

    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");

    expect(
      screen.queryByLabelText("Think before answering"),
    ).not.toBeInTheDocument();
    expect(posted(api.to(TURNS)[0]).thinking).toBe(false);
  });
});

describe("markdown", () => {
  // What markdown becomes, and what it may not do, is in markdown.test.tsx. Here: that
  // the chat shows answers through it.

  it("shows an answer as markdown while it arrives, and what was kept of it", async () => {
    // The recorded answer's first twelve events end in the middle of what is bold:
    // "Echo: Name **two ". Its reasoning, "A *bike* has parts.", is whole by then.
    const api = fakeApi();
    api
      .on(TURNS, heldAfter("markdown.sse", 12))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(conversationOf(call), [
            question(sentQuestion(api), "Name **two bike** parts."),
            answer(
              RECORDED.answer,
              "Echo: Name **two ",
              sentQuestion(api),
              turn({ status: "stopped", finish_reason: null }),
            ),
          ]),
        ),
      );
    const user = open();

    await user.click(await screen.findByLabelText("Think before answering"));
    await ask(user, "Name **two bike** parts.");

    expect(await screen.findByText("two")).toHaveClass("font-semibold");
    expect(screen.getByText("bike").tagName).toBe("EM");
    const arriving = screen.getByRole("article", { name: "Actio" });
    expect(arriving).toHaveTextContent("Echo: Name two");
    expect(arriving).not.toHaveTextContent("*");
    // The question is shown as it was typed.
    expect(screen.getByRole("article", { name: "You" })).toHaveTextContent(
      "Name **two bike** parts.",
    );

    await user.click(screen.getByRole("button", { name: "Stop" }));

    await screen.findByText("This answer was stopped before it was finished.");
    expect(screen.getByText("two")).toHaveClass("font-semibold");
    expect(
      screen.getByRole("article", { name: "Actio" }),
    ).not.toHaveTextContent("*");
  });

  it("shows a stored answer as markdown", async () => {
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Which parts?"),
          answer(
            RECORDED.answer,
            "## Parts\n\n1. The `saddle`\n2. The chain",
            RECORDED.question,
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByRole("heading", { level: 2, name: "Parts" }),
    ).toBeVisible();
    expect(
      within(screen.getByRole("article", { name: "Actio" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["The saddle", "The chain"]);
  });
});

describe("an answer that doesn't arrive whole", () => {
  it("explains a model's failure, and tries again when asked", async () => {
    const api = fakeApi();
    api
      .on(
        TURNS,
        () => streamed("model_unavailable.sse"),
        () => streamed("answer.sse"),
      )
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(
            conversationOf(call),
            [question(sentQuestion(api), "Why is the sky blue?")],
            turn({ status: "failed", error: "model_unavailable" }),
          ),
        ),
      );
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText(/can't be reached, or is too busy/),
    ).toBeInTheDocument();
    // The question was stored, so it stays, and the conversation has its address.
    expect(screen.getAllByRole("article")).toHaveLength(1);
    await waitFor(() => {
      expect(window.location.pathname).toMatch(/^\/c\//);
    });

    await user.click(screen.getByRole("button", { name: "Try again" }));

    // The button goes with its notice: the keyboard is on the box at the press.
    expect(screen.getByLabelText("Message")).toHaveFocus();
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(posted(api.to(TURNS)[1])).toEqual({
      answer_to: sentQuestion(api),
      thinking: false,
    });
    expect(screen.queryByText(/too busy/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toHaveFocus();
  });

  it("says when the model gave no answer, and asks it again when asked", async () => {
    // The model answered with nothing, and ended as a finished answer does. The
    // server stores no answer then, and the question stands open.
    const api = fakeApi();
    api.on(
      TURNS,
      () => streamed("no_words.sse"),
      () => streamed("answer.sse"),
    );
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(await screen.findByText(NO_ANSWER)).toBeVisible();
    // An answer with nothing in it isn't drawn: the question stands alone.
    expect(screen.getAllByRole("article")).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(posted(api.to(TURNS)[1])).toEqual({
      answer_to: sentQuestion(api),
      thinking: false,
    });
    // An answer that has words says nothing of the sort: looked at once it is over, since
    // nothing of the kind is said while one arrives, and a moment after that, since how a
    // turn ended is said a frame after its end. It can be asked for again all the same.
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    await afterAMoment();
    expect(screen.queryByText(NO_ANSWER)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says the same of a stored question whose turn completed without an answer", async () => {
    const api = fakeApi();
    api
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(
            RECORDED.conversation,
            [question(RECORDED.question, "Why is the sky blue?")],
            turn({ output_tokens: 0, first_word_at: null }),
          ),
        ),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText(NO_ANSWER)).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(posted(api.to(TURNS)[0])).toEqual({
      answer_to: RECORDED.question,
      thinking: false,
    });
  });

  it("says so too when the model thought, and then gave no answer", async () => {
    const thought: StoredMessage = {
      ...answer(RECORDED.answer, "", RECORDED.question),
      parts: [{ type: "reasoning", text: "Something to sit on." }],
    };
    const api = fakeApi();
    api
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(RECORDED.conversation, [
            question(RECORDED.question, "Why is the sky blue?"),
            thought,
          ]),
        ),
      )
      .on(TURNS, () => streamed("answer.sse"));

    const user = open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText(NO_ANSWER)).toBeVisible();
    // What it thought is there to read.
    expect(screen.getByText("Thought before answering")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Try again" }));

    // Another answer to the same question, beside the one that only thought.
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(posted(api.to(TURNS)[0])).toEqual({
      answer_to: RECORDED.question,
      thinking: false,
    });
  });

  it("takes an answer of nothing but blank space for no answer, and doesn't draw it", async () => {
    // A model can write a line break and no more, and the server stores that.
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Why is the sky blue?"),
          answer(RECORDED.answer, "\n\n", RECORDED.question),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText(NO_ANSWER)).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    // Nothing to read in it: only the question is on the page.
    expect(screen.getAllByRole("article")).toHaveLength(1);
  });

  // Three limits can end an answer, and the turn's record says which: the end of the
  // model's context window, the longest a single answer may be, or the longest it may
  // take. Another try is offered whether or not words came, and never at the window's
  // end, which it meets again.
  it.each([
    {
      ending: "the end of the context window, after words",
      by: { finish_reason: "context_window" },
      left: "words",
      said: "The conversation has filled the model's context window, and the answer stops here. Start a new chat to go on.",
      again: false,
    },
    {
      ending: "the end of the context window, before a word",
      by: { finish_reason: "context_window" },
      left: "nothing",
      said: "The conversation has filled the model's context window, and the model wrote no answer. Start a new chat to go on.",
      again: false,
    },
    {
      // The window's end came first, or at the same moment: it is what ended the
      // answer, and what another try would meet again.
      ending:
        "the end of the context window, where a usage limit had left it less room too",
      by: { finish_reason: "context_window", capped_by_usage: true },
      left: "nothing",
      said: "The conversation has filled the model's context window, and the model wrote no answer. Start a new chat to go on.",
      again: false,
    },
    // A model that stood in for the one asked filled its own window, which may be
    // smaller: the model asked may answer another try (ADR 0028, revision "a turn says
    // which model answered, and the page says so").
    {
      ending: "the end of the window of a model that stood in, after words",
      by: { finish_reason: "context_window", answered_by: "second" },
      left: "words",
      said: STOOD_IN_FILLED,
      again: true,
    },
    {
      ending: "the end of the window of a model that stood in, before a word",
      by: { finish_reason: "context_window", answered_by: "second" },
      left: "nothing",
      said: STOOD_IN_FILLED_EMPTY,
      again: true,
    },
    {
      ending:
        "the end of the window of a model that stood in for one that kept failing",
      by: {
        finish_reason: "context_window",
        answered_by: "second",
        passed_over: "failing",
      },
      left: "words",
      said: STOOD_IN_FILLED,
      again: true,
    },
    // The model asked had no room for the conversation either, and can't answer another
    // try: no button, neither the notice's nor the quiet one under the answer (the same
    // record, revision "a turn says why its model didn't answer, and the page says so from
    // the stand-in's first piece on").
    {
      ending:
        "the end of the window of a model that stood in for one with no room, after words",
      by: {
        finish_reason: "context_window",
        answered_by: "second",
        passed_over: "room",
      },
      left: "words",
      said: NEITHER_HAD_ROOM,
      again: false,
    },
    {
      ending:
        "the end of the window of a model that stood in for one whose server called it too long, before a word",
      by: {
        finish_reason: "context_window",
        answered_by: "second",
        passed_over: "context_overflow",
      },
      left: "nothing",
      said: NEITHER_HAD_ROOM_EMPTY,
      again: false,
    },
    {
      // Recorded before the record named one: taken for the asked model's own.
      ending:
        "the end of the context window, of a turn whose record names no model that answered",
      by: { finish_reason: "context_window", answered_by: null },
      left: "words",
      said: "The conversation has filled the model's context window, and the answer stops here. Start a new chat to go on.",
      again: false,
    },
    {
      ending: "the longest an answer may be, after words",
      by: { finish_reason: "length" },
      left: "words",
      said: "The answer reached the longest a single answer may be, and stops here.",
      again: true,
    },
    {
      ending: "the longest an answer may be, before a word",
      by: { finish_reason: "length" },
      left: "nothing",
      said: "The model reached the longest a single answer may be, and wrote no answer.",
      again: true,
    },
    {
      ending: "the longest an answer may be, while it was asked to think",
      by: { finish_reason: "length", thinking: true },
      left: "a thought",
      said: THOUGHT_TOO_LONG,
      again: true,
    },
    {
      ending: "what a usage limit left it, after words",
      by: { finish_reason: "length", capped_by_usage: true },
      left: "words",
      said: "This answer stops here: your usage limit left no room for more of it.",
      again: true,
    },
    {
      ending: "what a usage limit left it, before a word",
      by: { finish_reason: "length", capped_by_usage: true },
      left: "nothing",
      said: "This answer stops here: your usage limit left no room for more of it.",
      again: true,
    },
    // The longest an answer may take, which its model's server is given. A turn whose
    // model wrote nothing in that time failed (`model_too_slow`): one that completed
    // there has words, or a thought.
    {
      ending: "the longest an answer may take, after words",
      by: { finish_reason: "time_limit" },
      left: "words",
      said: "The answer took the longest a single answer may take, and stops here.",
      again: true,
    },
    {
      ending: "the longest an answer may take, while it was asked to think",
      by: { finish_reason: "time_limit", thinking: true },
      left: "a thought",
      said: THOUGHT_TOO_SLOW,
      again: true,
    },
    {
      ending:
        "the longest an answer may take, after a thought it wasn't asked for",
      by: { finish_reason: "time_limit" },
      left: "a thought",
      said: "The model took the longest a single answer may take, and wrote no answer.",
      again: true,
    },
    // A model that stood in for the one asked reached a limit of its own, which the
    // model asked may not have: said in words of their own, and another try offered
    // as for the model asked.
    {
      ending: "the longest answer of a model that stood in, after words",
      by: { finish_reason: "length", answered_by: "second" },
      left: "words",
      said: "Another model answered in place of the one you asked, and reached the longest an answer of its own may be: the answer stops here.",
      again: true,
    },
    {
      ending:
        "the time of a model that stood in, after a thought it wasn't asked for",
      by: { finish_reason: "time_limit", answered_by: "second" },
      left: "a thought",
      said: "Another model answered in place of the one you asked, and took the longest an answer of its own may take: it wrote no answer.",
      again: true,
    },
  ] as const)(
    "says when a stored answer ended at $ending, and offers another try but at the window's end",
    async ({ by, left, said, again }) => {
      const ended = turn(by);
      const asked = question(RECORDED.question, "Count to a hundred.");
      const thought: StoredMessage = {
        ...answer(RECORDED.answer, "", RECORDED.question, ended),
        parts: [{ type: "reasoning", text: "Let me count them all." }],
      };
      fakeApi().on(CONVERSATION, () =>
        json(
          200,
          left === "nothing"
            ? // The model wrote nothing: the question stands open, with its turn.
              conversation(RECORDED.conversation, [asked], ended)
            : conversation(RECORDED.conversation, [
                asked,
                left === "words"
                  ? answer(
                      RECORDED.answer,
                      "One, two",
                      RECORDED.question,
                      ended,
                    )
                  : thought,
              ]),
        ),
      );

      open(`/c/${RECORDED.conversation}`);

      expect(await screen.findByText(said)).toBeVisible();
      expect(screen.queryByText(NO_ANSWER)).not.toBeInTheDocument();
      if (again) {
        expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
      } else {
        expect(
          screen.queryByRole("button", { name: "Try again" }),
        ).not.toBeInTheDocument();
        // And no row for buttons where there is none: empty, it still took a row of
        // the notice, and left its words 8 px too many under them.
        const notice = screen.getByText(said).closest('[role="status"]');
        expect(notice?.children).toHaveLength(1);
      }
    },
  );

  it("asks the model asked again when told to, under the answer of one that stood in for it and filled its own window", async () => {
    const api = fakeApi();
    api
      .on("GET /api/models", () => json(200, chained()))
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(RECORDED.conversation, [
            question(RECORDED.question, "Why is the sky blue?"),
            answer(
              RECORDED.answer,
              "Blue light",
              RECORDED.question,
              turn({ finish_reason: "context_window", answered_by: "second" }),
            ),
          ]),
        ),
      )
      .on(TURNS, () => streamed("answer.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);
    expect(await screen.findByText(STOOD_IN_FILLED)).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    // Another answer to the same question, of the model the page asks: the default one.
    expect(posted(api.to(TURNS)[0])).toEqual({
      answer_to: RECORDED.question,
      thinking: false,
    });
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    await afterAMoment();
    expect(screen.queryByText(STOOD_IN_FILLED)).not.toBeInTheDocument();
  });

  it("says so as it arrives when the model was still thinking at the longest an answer may be, and asks again as the switch says then", async () => {
    // Asked to think, the model thought until it had written all a single answer may
    // hold, and wrote no answer. Another try may go better without thinking.
    const api = fakeApi();
    api.on(
      TURNS,
      () => streamed("thought_too_long.sse"),
      () => streamed("answer.sse"),
    );
    const user = open();
    await user.click(await screen.findByLabelText("Think before answering"));

    await ask(user, "How many words are there?");

    expect(await screen.findByText(THOUGHT_TOO_LONG)).toBeVisible();
    // What it thought is there to read.
    expect(screen.getByText("Thought before answering")).toBeInTheDocument();
    expect(posted(api.to(TURNS)[0]).thinking).toBe(true);

    // As the sentence says: the switch off first, then another try.
    await user.click(screen.getByLabelText("Think before answering"));
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(posted(api.to(TURNS)[1])).toEqual({
      answer_to: sentQuestion(api),
      thinking: false,
    });
  });

  it("keeps the beginning of an answer that broke off", async () => {
    const api = fakeApi();
    api
      .on(TURNS, () => streamed("broke_off.sse"))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(conversationOf(call), [
            question(sentQuestion(api), "Say one two three."),
            answer(
              RECORDED.answer,
              "Echo: one two ",
              sentQuestion(api),
              turn({ status: "failed", error: "answer_interrupted" }),
            ),
          ]),
        ),
      );
    const user = open();

    await ask(user, "Say one two three.");

    expect(await screen.findByText(/The answer broke off/)).toBeInTheDocument();
    expect(screen.getByText("Echo: one two")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Try again" }),
    ).toBeInTheDocument();
  });

  it("shows what the server kept of an answer that arrived whole after the server had given up on it", async () => {
    // Its process was only slow, and the server gave up on the turn: the answer as its
    // last save held it is kept, and the turn was interrupted. What arrived after that
    // isn't the server's, so the stream ends in an error in place of `finish`.
    const api = fakeApi();
    const earlier = [
      question(EARLIER.question, "Name a bike part."),
      answer(
        EARLIER.answer,
        "The saddle.",
        EARLIER.question,
        turn({ context_tokens: 3_214 }),
      ),
    ];
    const givenUp = turn({
      status: "interrupted",
      finish_reason: null,
      input_tokens: null,
      cached_input_tokens: null,
      output_tokens: null,
      credits: null,
      first_word_at: null,
    });
    api
      .on(TURNS, () => streamed("given_up.sse"))
      .on(
        CONVERSATION,
        () => json(200, conversation(RECORDED.conversation, earlier)),
        () =>
          json(
            200,
            conversation(RECORDED.conversation, [
              ...earlier,
              question(sentQuestion(api), "Are you there?", EARLIER.answer),
              answer(RECORDED.answer, "Sorry, ", sentQuestion(api), givenUp),
            ]),
          ),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("The saddle.");

    await ask(user, "Are you there?");

    expect(await screen.findByText(BROKE_OFF)).toBeVisible();
    expect(api.to(CONVERSATION)).toHaveLength(2);
    const [before, kept] = screen.getAllByRole("article", { name: "Actio" });
    // The answer as it was kept, shorter than what arrived.
    expect(kept).toHaveTextContent(/^Sorry,$/);
    expect(screen.queryByText(/I'm late/)).not.toBeInTheDocument();
    // What the earlier answer took is said under it, and nothing under this one: its
    // turn counted nothing. The window holds what it held before it.
    const took = screen.getAllByRole("list", { name: "What this answer took" });
    expect(took).toHaveLength(1);
    expect(before?.nextElementSibling).toBe(took[0]);
    expect(screen.getByRole("meter", { name: "Context" })).toHaveAttribute(
      "aria-valuetext",
      "39% full: 3,214 of 8,192 tokens",
    );
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says when an answer ran into the longest a single answer may be", async () => {
    fakeApi().on(TURNS, () => streamed("cut_off.sse"));
    const user = open();

    await ask(user, "Count to five.");

    expect(
      await screen.findByText(
        "The answer reached the longest a single answer may be, and stops here.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("One, two, three")).toBeInTheDocument();
    // Another may do better: the one way to ask for it, and none under the answer beside.
    await afterAMoment();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says when an answer took the longest a single answer may take", async () => {
    // Its model was still writing when its server's time for a whole answer was over.
    // The stream ends as a finished answer's does: the turn's record says which limit.
    fakeApi().on(TURNS, () => streamed("took_too_long.sse"));
    const user = open();

    await ask(user, "Count to five.");

    expect(
      await screen.findByText(
        "The answer took the longest a single answer may take, and stops here.",
      ),
    ).toBeVisible();
    expect(screen.getByText("One, two, three")).toBeInTheDocument();
    expect(screen.queryByText(NO_ANSWER)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says when the model took too long and wrote nothing, and offers another try", async () => {
    // Its server's time for a whole answer was over before the model had written
    // anything, and no other model answered in its place.
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(
          RECORDED.conversation,
          [question(RECORDED.question, "Count to a hundred.")],
          turn({ status: "failed", error: "model_too_slow" }),
        ),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText("The model took too long, and wrote no answer."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says that a model tried to use a tool, and that what it wrote was counted, under its stored thought, with what it cost", async () => {
    // Its model thought, then called a tool, which its turn didn't offer: the turn failed,
    // and the server counted the thought all the same.
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(
            RECORDED.question,
            "Search the web for news about bicycles.",
          ),
          thoughtAlone(
            turn({
              status: "failed",
              error: TOOL_NOT_OFFERED,
              thinking: true,
              finish_reason: null,
              input_tokens: null,
              cached_input_tokens: null,
              output_tokens: null,
              credits: 119,
            }),
          ),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText(`${NO_TOOLS} ${COUNTED}`)).toBeVisible();
    expect(screen.getByText("Thought before answering")).toBeInTheDocument();
    const took = await screen.findByRole("list", {
      name: "What this answer took",
    });
    expect(within(took).getByText("119 credits")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says that a model tried to use a tool, and nothing of a count, where the server counted nothing", async () => {
    // Its model's server refused the answer before the model had written anything.
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(
          RECORDED.conversation,
          [
            question(
              RECORDED.question,
              "Search the web for news about bicycles.",
            ),
          ],
          turn({ status: "failed", error: TOOL_NOT_OFFERED, credits: null }),
        ),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText(NO_TOOLS)).toBeVisible();
    await afterAMoment();
    expect(screen.queryByText(/was counted/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says so as it arrives, with what the answer cost under its thought, and reads the usage again", async () => {
    // The stream ends in an error, and the page reads the conversation, which has the
    // thought as the recorded turn kept it.
    const ended = failedTurnOf("tool_not_offered.sse");
    expect(ended).toMatchObject({ status: "failed", error: TOOL_NOT_OFFERED });
    const api = fakeApi();
    api
      .on(TURNS, () => streamed("tool_not_offered.sse"))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(conversationOf(call), [
            question(
              sentQuestion(api),
              "Search the web for news about bicycles.",
            ),
            thoughtAlone(ended, sentQuestion(api)),
          ]),
        ),
      );
    const user = open();
    await screen.findByLabelText("Message");
    await waitFor(() => {
      expect(api.to(USAGE)).not.toHaveLength(0);
    });
    const usageRead = api.to(USAGE).length;

    await ask(user, "Search the web for news about bicycles.");

    expect(await screen.findByText(`${NO_TOOLS} ${COUNTED}`)).toBeVisible();
    const took = await screen.findByRole("list", {
      name: "What this answer took",
    });
    expect(
      within(took).getByText(`${String(ended.credits)} credits`),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    await waitFor(() => {
      expect(api.to(USAGE).length).toBeGreaterThan(usageRead);
    });
  });

  it("says when it was a usage limit that left an answer no more room", async () => {
    // Near a limit the API gives an answer less room than the model allows, and the
    // turn says so.
    const cramped = turn({ finish_reason: "length", capped_by_usage: true });
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Count to a hundred."),
          answer(RECORDED.answer, "One, two", RECORDED.question, cramped),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText(
        "This answer stops here: your usage limit left no room for more of it.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/the longest a single answer may be/),
    ).not.toBeInTheDocument();
  });

  it("stops when asked, and shows what the server kept of it", async () => {
    const api = fakeApi();
    const kept = (call: Call, by: Parameters<typeof turn>[0], text?: string) =>
      conversation(
        conversationOf(call),
        [
          question(sentQuestion(api), "Why is the sky blue?"),
          ...(text === undefined
            ? []
            : [answer(RECORDED.answer, text, sentQuestion(api), turn(by))]),
        ],
        text === undefined ? turn(by) : null,
      );
    api
      // The start of the answer and its first words arrive; then nothing.
      .on(TURNS, heldAfter("answer.sse", 5))
      .on(
        CONVERSATION,
        // The page has stopped reading. At the server the answer is written on.
        (call) =>
          json(200, kept(call, { status: "running", finish_reason: null })),
        (call) =>
          json(
            200,
            kept(call, { status: "stopped", finish_reason: null }, "Echo: Why"),
          ),
      )
      // So the page stops the turn, and the API answers once that is recorded.
      .on(CANCEL, () =>
        json(200, turn({ status: "stopped", finish_reason: null })),
      );
    const user = open();

    await ask(user, "Why is the sky blue?");
    await screen.findByText(/^Echo:/);
    const usageRead = api.to("GET /api/usage").length;
    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(true);
    expect(
      await screen.findByText(
        "This answer was stopped before it was finished.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Echo: Why")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
    // The turn that was stopped is the one the conversation said was running.
    expect(api.to(CANCEL).map((call) => call.path)).toEqual([
      `/api/conversations/${conversationOf(api.to(TURNS)[0])}/turns/${RECORDED.turn}/cancel`,
    ]);
    expect(api.to(CONVERSATION)).toHaveLength(2);
    // A stopped answer is paid for as far as it got: the counts are read after it.
    expect(api.to("GET /api/usage").length).toBeGreaterThan(usageRead + 1);
  });

  it("shows an answer that was stopped from elsewhere as it ended, and asks once whether the conversation is there, which changes nothing where it is", async () => {
    // Another window stopped it. The stream this page was reading ends as a whole
    // answer's does, and says how in its last chunk. It would say the same had the
    // conversation been deleted there (components/chat/deleted.test.tsx).
    const api = fakeApi().on(TURNS, () => streamed("stopped.sse"));
    api.on(CONVERSATION, (call) =>
      json(
        200,
        conversation(conversationOf(call), [
          question(sentQuestion(api), "Count to a hundred."),
          answer(
            RECORDED.answer,
            "One, two, three",
            sentQuestion(api),
            turn({ status: "stopped", finish_reason: null }),
          ),
        ]),
      ),
    );
    const user = open();

    await ask(user, "Count to a hundred.");

    expect(
      await screen.findByText(
        "This answer was stopped before it was finished.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    await afterAMoment();
    expect(screen.getByRole("article", { name: "Actio" })).toHaveTextContent(
      "One, two, three",
    );
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
    // Nothing is said beyond how it ended, and the question isn't back in the box.
    expect(
      screen.getByText("This answer was stopped before it was finished."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(screen.getByLabelText("Message")).toHaveValue("");
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("stops an answer of which nothing has arrived yet, by what the server says is running", async () => {
    // The page has heard nothing of the turn: not even its id. The server has it.
    const running = "01900000-0000-7000-8000-0000000000f1";
    const api = fakeApi();
    const unanswered = (call: Call, status: "running" | "stopped") =>
      conversation(
        conversationOf(call),
        [question(sentQuestion(api), "Why is the sky blue?")],
        turn({ id: running, status, finish_reason: null, credits: null }),
      );
    api
      .on(TURNS, heldAfter("answer.sse", 0))
      .on(
        CONVERSATION,
        (call) => json(200, unanswered(call, "running")),
        (call) => json(200, unanswered(call, "stopped")),
      )
      .on(CANCEL, () =>
        json(
          200,
          turn({ id: running, status: "stopped", finish_reason: null }),
        ),
      );
    const user = open();

    await ask(user, "Why is the sky blue?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));

    expect(
      await screen.findByText(
        "This answer was stopped before it was finished.",
      ),
    ).toBeInTheDocument();
    expect(api.to(CANCEL).map((call) => call.path.split("/")[5])).toEqual([
      running,
    ]);
    expect(screen.getByRole("article", { name: "You" })).toHaveTextContent(
      "Why is the sky blue?",
    );
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("says so when an answer couldn't be stopped, and reads along with it to its end", async () => {
    const api = fakeApi();
    const writing = (call: Call) =>
      conversation(
        conversationOf(call),
        [question(sentQuestion(api), "Why is the sky blue?")],
        turn({ status: "running", finish_reason: null }),
      );
    api
      .on(TURNS, heldAfter("answer.sse", 5))
      .on(CONVERSATION, (call) => json(200, writing(call)))
      .on(CANCEL, () =>
        problem(503, "This can't be done right now. Try again in a moment."),
      )
      // It is written on, and the page reads along with it again: from its start.
      .on(STREAM, () => streamed("answer.sse"));
    const user = open();

    await ask(user, "Why is the sky blue?");
    await screen.findByText(/^Echo:/);
    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(
      await screen.findByText(
        "This can't be done right now. Try again in a moment.",
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(api.to(CANCEL)).toHaveLength(1);
    expect(api.to(STREAM).map((call) => call.path)).toEqual([
      `/api/conversations/${conversationOf(api.to(TURNS)[0])}/turns/${RECORDED.turn}/stream`,
    ]);
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    // The refusal stays: the answer went on, which is what it says.
    expect(
      screen.getByText("This can't be done right now. Try again in a moment."),
    ).toBeInTheDocument();
  });

  it("sends the next question after a message the server has, however soon it is sent", async () => {
    // A failed answer's stream begins like any other, so for a moment the page holds
    // an answer that the server never stored. The page learns that when it reads the
    // conversation again, and here that takes a while.
    let tell: () => void = () => undefined;
    const serverTold = new Promise<void>((resolve) => {
      tell = resolve;
    });
    const api = fakeApi();
    api
      .on(
        TURNS,
        () => streamed("model_unavailable.sse"),
        () => streamed("answer.sse"),
      )
      .on(CONVERSATION, async (call) => {
        await serverTold;
        return json(
          200,
          conversation(
            conversationOf(call),
            [question(sentQuestion(api), "Why is the sky blue?")],
            turn({ status: "failed", error: "model_unavailable" }),
          ),
        );
      });
    const user = open();

    await ask(user, "Why is the sky blue?");
    await screen.findByText(/can't be reached, or is too busy/);
    expect(api.to(CONVERSATION)).toHaveLength(1); // asked, and not yet told
    await ask(user, "Why is grass green?");

    await screen.findByText("Echo: Why is the sky blue?");
    const second = posted(api.to(TURNS)[1]);
    expect(second).toEqual({
      message: {
        id: second.message?.id,
        parts: [{ type: "text", text: "Why is grass green?" }],
      },
      // The conversation's first question again: it takes the place of the one that
      // got no answer. Not a question after an answer that doesn't exist.
      parent_id: null,
      thinking: false,
    });
    expect(screen.getAllByRole("article", { name: "You" })).toHaveLength(1);

    // What the server says about the earlier state arrives late, and changes nothing.
    tell();
    await waitFor(() => {
      expect(
        screen.getByText("Echo: Why is the sky blue?"),
      ).toBeInTheDocument();
    });
    expect(screen.queryByText(/too busy/)).not.toBeInTheDocument();
  });
});

// Stop pressed before the server has answered the request that asks for an answer:
// the page gives the request up only once the server has answered it, and then stops
// the turn the server has, or says the refusal (ADR 0022, revision "a question's
// request is given up only once the server has answered it"). The files of such a
// question are components/chat/attached.test.tsx's.
describe("a Stop before the server has answered the question", () => {
  /** The turn the server began for the question, which the page hasn't heard of. */
  const RUNNING = "01900000-0000-7000-8000-0000000000f1";
  const STOPPED = "This answer was stopped before it was finished.";
  /** What the API refuses a question with that was sent too soon, and what the page says of
   * it first. */
  const TOO_MANY =
    "Too many messages in a short time. Try again in 40 seconds.";
  const TOO_SOON = "Too many messages in a short time.";

  /** The page's reads of a conversation and its stops of a turn, in the order it made
   * them. */
  function readsAndStops(api: FakeApi): string[] {
    return api.calls.flatMap((call) =>
      call.method === "POST" && call.path.endsWith("/cancel")
        ? ["cancel"]
        : call.method === "GET" &&
            /^\/api\/conversations\/[^/]+$/.test(call.path)
          ? ["read"]
          : [],
    );
  }

  /** The conversation of the question the page sent first, with the turn the server
   * began for it, `running` or `stopped`, which wrote nothing. */
  function withItsTurn(
    api: FakeApi,
    status: "running" | "stopped",
  ): (call: Call) => Response {
    return (call) =>
      json(
        200,
        conversation(
          conversationOf(call),
          [question(sentQuestion(api), "Why is the sky blue?")],
          turn({ id: RUNNING, status, finish_reason: null, credits: null }),
        ),
      );
  }

  /** A fake API whose answer to the question's request waits for `release`, and whose
   * server then has the question, its turn running until it is stopped. */
  function heldAndRunning(): { api: FakeApi; release: () => void } {
    const answering = later(() => streamed("answer.sse"));
    const api = fakeApi();
    api
      .on(TURNS, answering.answer)
      .on(
        CONVERSATION,
        withItsTurn(api, "running"),
        withItsTurn(api, "stopped"),
      )
      .on(CANCEL, () =>
        json(
          200,
          turn({ id: RUNNING, status: "stopped", finish_reason: null }),
        ),
      );
    return { api, release: answering.release };
  }

  it("waits for the server's answer, saying that it is stopping, and then stops the turn the server has", async () => {
    const { api, release } = heldAndRunning();
    const user = open();
    await ask(user, "Why is the sky blue?");
    const line = await screen.findByText("Waiting for the model…");

    await user.click(screen.getByRole("button", { name: "Stop" }));

    // One element whose words change, which a screen reader is told of once: the line
    // that waited says this, and nothing else.
    await waitFor(() => {
      expect(line).toHaveTextContent(/^Stopping…$/);
    });
    expect(line).toHaveAttribute("role", "status");
    await afterAMoment();
    // The request is not given up, and nothing is read or stopped meanwhile.
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    expect(readsAndStops(api)).toEqual([]);
    expect(line).toHaveTextContent("Stopping…");
    expect(screen.getByLabelText("Message")).toHaveValue("");
    // The button stays Stop, where the keyboard is.
    expect(screen.getByRole("button", { name: "Stop" })).toHaveFocus();

    release();

    expect(await screen.findByText(STOPPED)).toBeInTheDocument();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(true);
    expect(readsAndStops(api)).toEqual(["read", "cancel", "read"]);
    expect(api.to(CANCEL).map((call) => call.path.split("/")[5])).toEqual([
      RUNNING,
    ]);
    expect(screen.getByRole("article", { name: "You" })).toHaveTextContent(
      "Why is the sky blue?",
    );
    expect(screen.queryByRole("article", { name: "Actio" })).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(screen.getByLabelText("Message")).toHaveValue("");
    expect(screen.queryByText("Stopping…")).not.toBeInTheDocument();
  });

  it("says that it waits for the model again under the next answer asked for", async () => {
    const stopped = later(() => streamed("answer.sse"));
    const next = later(() => streamed("answer.sse"));
    const api = fakeApi();
    api
      .on(TURNS, stopped.answer, next.answer)
      .on(
        CONVERSATION,
        withItsTurn(api, "running"),
        withItsTurn(api, "stopped"),
      )
      .on(CANCEL, () =>
        json(
          200,
          turn({ id: RUNNING, status: "stopped", finish_reason: null }),
        ),
      );
    const user = open();
    await ask(user, "Why is the sky blue?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");
    stopped.release();
    await screen.findByText(STOPPED);

    await user.click(screen.getByRole("button", { name: "Try again" }));

    // The Stop is over with its request: the line waits for the model, as under any
    // answer asked for.
    expect(
      await screen.findByText("Waiting for the model…"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Stopping…")).not.toBeInTheDocument();

    next.release();

    expect(
      await screen.findByRole("article", { name: "Actio" }),
    ).toBeInTheDocument();
  });

  it("asks nothing more of the server when it is pressed again", async () => {
    const { api, release } = heldAndRunning();
    const user = open();
    await ask(user, "Why is the sky blue?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");

    await user.click(screen.getByRole("button", { name: "Stop" }));
    await afterAMoment();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    expect(readsAndStops(api)).toEqual([]);
    release();

    expect(await screen.findByText(STOPPED)).toBeInTheDocument();
    await afterAMoment();
    expect(readsAndStops(api)).toEqual(["read", "cancel", "read"]);
  });

  it("stops another answer asked for by “Try again” the same way", async () => {
    const stored = "01900000-0000-7000-8000-0000000000c1";
    const asked = "01900000-0000-7000-8000-0000000000c2";
    const answering = later(() => streamed("answer.sse"));
    const withTurn = (by: Turn) => () =>
      json(
        200,
        conversation(stored, [question(asked, "Why is the sky blue?")], by),
      );
    const api = fakeApi()
      .on(
        CONVERSATION,
        withTurn(turn({ status: "failed", error: "model_too_slow" })),
        withTurn(
          turn({
            id: RUNNING,
            status: "running",
            finish_reason: null,
            credits: null,
          }),
        ),
        withTurn(
          turn({
            id: RUNNING,
            status: "stopped",
            finish_reason: null,
            credits: null,
          }),
        ),
      )
      .on(TURNS, answering.answer)
      .on(CANCEL, () =>
        json(
          200,
          turn({ id: RUNNING, status: "stopped", finish_reason: null }),
        ),
      );
    const user = open(`/c/${stored}`);
    await user.click(await screen.findByRole("button", { name: "Try again" }));

    await user.click(await screen.findByRole("button", { name: "Stop" }));

    expect(await screen.findByText("Stopping…")).toBeInTheDocument();
    await afterAMoment();
    expect(api.to(TURNS)[0]?.body).toMatchObject({ answer_to: asked });
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    // The conversation as it was opened, and nothing since.
    expect(readsAndStops(api)).toEqual(["read"]);

    answering.release();

    expect(await screen.findByText(STOPPED)).toBeInTheDocument();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(true);
    expect(readsAndStops(api)).toEqual(["read", "read", "cancel", "read"]);
    expect(api.to(CANCEL).map((call) => call.path.split("/")[5])).toEqual([
      RUNNING,
    ]);
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  // Another window asked for another answer to the same question a moment before, which
  // this page wasn't told of: the server refuses this page's request, and began no turn for
  // it. The answer that is being written is the other window's, and no cancel is set up
  // here: one asked for would fail the test.
  it("stops nothing where “Try again” was refused because another answer was being written, which is read along with", async () => {
    const stored = "01900000-0000-7000-8000-0000000000c1";
    const asked = "01900000-0000-7000-8000-0000000000c2";
    const BEING_ANSWERED = "This conversation is still being answered.";
    const refusing = later(() => problem(409, BEING_ANSWERED));
    const withTurn = (by: Turn) => () =>
      json(
        200,
        conversation(stored, [question(asked, "Why is the sky blue?")], by),
      );
    const api = fakeApi()
      .on(
        CONVERSATION,
        withTurn(turn({ status: "failed", error: "model_too_slow" })),
        withTurn(
          turn({
            id: RUNNING,
            status: "running",
            finish_reason: null,
            credits: null,
          }),
        ),
      )
      .on(TURNS, refusing.answer)
      .on(STREAM, () => streamed("answer.sse"));
    const user = open(`/c/${stored}`);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    expect(await screen.findByText("Stopping…")).toBeInTheDocument();

    refusing.release();

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(screen.getByText(BEING_ANSWERED)).toBeInTheDocument();
    expect(readsAndStops(api)).toEqual(["read", "read"]);
    expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
      RUNNING,
    ]);
  });

  it("says the refusal that comes instead, as without a Stop, and puts the question back", async () => {
    const answering = later(() => problem(429, TOO_MANY, { retry_after: 40 }));
    const api = fakeApi()
      .on(TURNS, answering.answer)
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open();
    await ask(user, "Why is the sky blue?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");
    await afterAMoment();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    expect(readsAndStops(api)).toEqual([]);
    expect(screen.getByLabelText("Message")).toHaveValue("");

    answering.release();

    expect(await screen.findByText(TOO_SOON)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByLabelText("Message")).toHaveValue(
        "Why is the sky blue?",
      );
    });
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(readsAndStops(api)).toEqual(["read"]);
    expect(screen.queryByText("Stopping…")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeEnabled();
  });

  it("stops nothing where the question was refused and the answer to another one, asked elsewhere, is being written", async () => {
    const answering = later(() =>
      problem(409, "Another answer is still being written."),
    );
    const before = [
      question(RECORDED.question, "Why is the sky blue?"),
      answer(RECORDED.answer, "Because of scattering.", RECORDED.question),
    ];
    const api = fakeApi()
      .on(TURNS, answering.answer)
      .on(
        CONVERSATION,
        () => json(200, conversation(RECORDED.conversation, before)),
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [
                ...before,
                question("q-other", "Why is grass green?", RECORDED.answer),
              ],
              turn({ id: RUNNING, status: "running", finish_reason: null }),
            ),
          ),
      )
      .on(STREAM, () => streamed("answer.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Because of scattering.");
    await ask(user, "And at sunset?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");

    answering.release();

    // No cancel is set up: one asked for would fail the test. That answer is read along
    // with, and the question that was refused is back in the box.
    expect(await screen.findByText("Why is grass green?")).toBeVisible();
    expect(await screen.findByText("Echo: Why is the sky blue?")).toBeVisible();
    expect(screen.getByLabelText("Message")).toHaveValue("And at sunset?");
    expect(readsAndStops(api)).toEqual(["read", "read"]);
  });

  it("hands a usage limit's refusal that comes instead to the usage limits, as without a Stop", async () => {
    clockAt();
    const answering = later(() => refused("limit_reached.json"));
    const api = fakeApi()
      .on(TURNS, answering.answer)
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open();
    await ask(user, "Why is the sky blue?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);

    answering.release();

    expect(
      await screen.findByText(
        "You’ve reached your usage limit for this session.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByLabelText("Message")).toHaveValue(
        "Why is the sky blue?",
      );
    });
    expect(screen.getByRole("button", { name: "Send" })).toHaveAttribute(
      "title",
      "You’ve reached your usage limit.",
    );
  });

  it("stops the turn all the same when the conversation was left before the server answered", async () => {
    const { api, release } = heldAndRunning();
    const user = open();
    await ask(user, "Why is the sky blue?");
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await afterAMoment();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    expect(readsAndStops(api)).toEqual([]);

    release();

    await waitFor(() => {
      expect(readsAndStops(api)).toEqual(["read", "cancel", "read"]);
    });
    expect(api.to(CANCEL)[0]?.path).toBe(
      `/api/conversations/${conversationOf(api.to(TURNS)[0])}/turns/${RUNNING}/cancel`,
    );
    // The new chat shows nothing of it.
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("is no stop when the conversation is left without one: the request is given up once answered, and nothing is stopped", async () => {
    // Nothing is set up to read the conversation, or to stop its turn: either would
    // fail the test.
    const answering = later(() => streamed("answer.sse"));
    const api = fakeApi().on(TURNS, answering.answer);
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText("Waiting for the model…");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await afterAMoment();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);

    answering.release();

    await waitFor(() => {
      expect(api.to(TURNS)[0]?.signal?.aborted).toBe(true);
    });
    await afterAMoment();
    expect(readsAndStops(api)).toEqual([]);
    expect(screen.queryByRole("article")).toBeNull();
  });
});

describe("a question the API refuses", () => {
  it("goes back into the box, with the reason", async () => {
    // A refusal that names a wait is said in the page's own words, and counted down
    // (components/chat/refused-for-now.test.tsx): this one is said in the API's.
    const atOnce =
      "2 answers are already being written for you, as many as your plan allows at once. Wait for one to finish, or stop one.";
    const api = fakeApi()
      .on(TURNS, () => problem(429, atOnce, { at_once: 2 }))
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(await screen.findByText(atOnce)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByLabelText("Message")).toHaveValue(
        "Why is the sky blue?",
      );
    });
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    // Nothing was stored, so there is no conversation to give an address to.
    expect(window.location.pathname).toBe("/");
    expect(api.to(TURNS)).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(screen.queryByText(atOnce)).not.toBeInTheDocument();
    // The button went with its notice: the keyboard is where the question waits.
    expect(screen.getByLabelText("Message")).toHaveFocus();
  });

  it("says so when the session has ended, and starts a new one when asked", async () => {
    const ended = () =>
      problem(
        401,
        "This needs a session. Start one with POST /api/session/guest.",
      );
    const api = fakeApi().on(TURNS, ended).on(CONVERSATION, ended);
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText("Your session has ended."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();

    await user.click(
      screen.getByRole("button", { name: "Start a new session" }),
    );

    // The button goes with the page it was on: the keyboard is on what holds that.
    expect(screen.getByRole("main")).toHaveFocus();
    await waitFor(() => {
      expect(api.to("POST /api/session/guest")).toHaveLength(2);
    });
    expect(
      screen.queryByText("Your session has ended."),
    ).not.toBeInTheDocument();
    expect(await screen.findByLabelText("Message")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("a model that can't answer", () => {
  it("is explained, with the command that downloads it", async () => {
    const api = fakeApi().on("GET /api/models", () =>
      json(200, models({ status: "missing", thinking: false })),
    );
    const user = open();

    expect(
      await screen.findByText("Qwen 3.5 4B isn't downloaded yet."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("ollama pull qwen3.5:4b-q4_K_M"),
    ).toBeInTheDocument();

    await user.type(screen.getByLabelText("Message"), "Hello{Enter}");

    // What was written stays; nothing is sent to be refused.
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.getByLabelText("Message")).toHaveValue("Hello");
    expect(api.to(TURNS)).toHaveLength(0);
  });

  it("is explained when its server doesn't answer", async () => {
    fakeApi().on("GET /api/models", () =>
      json(200, models({ status: "unreachable", thinking: false })),
    );

    open();

    expect(
      await screen.findByText("Qwen 3.5 4B can't be reached."),
    ).toBeInTheDocument();
    expect(screen.getByText(/Start Ollama/)).toBeInTheDocument();
  });

  it("is noticed at once when a question to it is refused for it, though the models were read as ready", async () => {
    // Its server went away after the models were read. The question is refused with
    // the 503 that names the model's status, and the models are read again at once:
    // no focus of the window, and no wait.
    const api = fakeApi()
      .on(
        "GET /api/models",
        () => json(200, models()),
        () => json(200, models({ status: "unreachable" })),
      )
      .on(TURNS, () =>
        problem(503, "This model's server can't be reached.", {
          model: "standard",
          model_status: "unreachable",
        }),
      )
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open();
    await screen.findByText(/^Answered by Qwen 3\.5 4B/);
    expect(api.to("GET /api/models")).toHaveLength(1);

    await ask(user, "Why is the sky blue?");

    // The refusal, as ever, and the notice of the model, from the list read again.
    expect(
      await screen.findByText("This model's server can't be reached."),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("Qwen 3.5 4B can't be reached."),
    ).toBeInTheDocument();
    expect(api.to("GET /api/models")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("is read again by no other refusal of a question", async () => {
    // A 503 that names no model's status, as when the usage can't be counted.
    const api = fakeApi()
      .on(TURNS, () =>
        problem(503, "This can't be done right now. Try again in a moment."),
      )
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open();
    await screen.findByText(/^Answered by Qwen 3\.5 4B/);

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText(
        "This can't be done right now. Try again in a moment.",
      ),
    ).toBeInTheDocument();
    await afterAMoment();
    expect(api.to("GET /api/models")).toHaveLength(1);
  });
});

describe("a conversation's address", () => {
  it("shows the stored conversation", async () => {
    const api = fakeApi().on(
      CONVERSATION,
      () =>
        new Response(recorded("conversation.json"), {
          headers: { "content-type": "application/json" },
        }),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(api.to(CONVERSATION)[0]?.path).toBe(
      `/api/conversations/${RECORDED.conversation}`,
    );
    const [asked, answered] = screen.getAllByRole("article");
    expect(asked).toHaveAccessibleName("You");
    expect(asked).toHaveTextContent("Why is the sky blue?");
    expect(answered).toHaveAccessibleName("Actio");
    expect(
      screen.getByText("Blue light scatters most.").closest("details"),
    ).not.toHaveAttribute("open");
  });

  it("continues the stored conversation from its last answer", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () =>
          new Response(recorded("conversation.json"), {
            headers: { "content-type": "application/json" },
          }),
      )
      .on(TURNS, () => streamed("cut_off.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);

    await screen.findByText("Echo: Why is the sky blue?");
    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");

    const call = api.to(TURNS)[0];
    expect(conversationOf(call)).toBe(RECORDED.conversation);
    expect(posted(call).parent_id).toBe(RECORDED.answer);
  });

  it("offers to answer a stored question that never got an answer", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(
            RECORDED.conversation,
            [question(RECORDED.question, "Why is the sky blue?")],
            turn({ status: "interrupted", finish_reason: null }),
          ),
        ),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);

    expect(await screen.findByText(BROKE_OFF)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Try again" }));

    await screen.findByText("Echo: Why is the sky blue?");
    expect(posted(api.to(TURNS)[0])).toEqual({
      answer_to: RECORDED.question,
      thinking: false,
    });
  });

  it("replaces a question that never got an answer with a reworded one", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(
            RECORDED.conversation,
            [
              question("q1", "Hello"),
              answer("a1", "Hi.", "q1"),
              question("q2", "Why is teh sky blue?", "a1"),
            ],
            turn({ status: "failed", error: "model_error" }),
          ),
        ),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);

    await screen.findByText("Why is teh sky blue?");
    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");

    // Both versions of the question follow the same answer.
    expect(posted(api.to(TURNS)[0]).parent_id).toBe("a1");
    expect(screen.queryByText("Why is teh sky blue?")).not.toBeInTheDocument();
  });

  it("reads along with an answer that another window is writing, to its end", async () => {
    const reading = later(() => streamed("answer.sse"));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, beingWritten()))
      .on(STREAM, reading.answer);
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Waiting for the model…");
    const usageRead = api.to(USAGE).length;
    const listRead = api.to(LIST).length;

    reading.release();

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Message"), "And at sunset?");
    expect(await screen.findByRole("button", { name: "Send" })).toBeEnabled();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    // Nothing more is asked about that answer: it is here, and its turn with it.
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(api.to(STREAM).map((call) => call.path)).toEqual([RECORDED_STREAM]);
    // What it cost, and where its conversation stands in the list, are read again.
    await waitFor(() => {
      expect(api.to(USAGE).length).toBeGreaterThan(usageRead);
    });
    expect(api.to(LIST).length).toBeGreaterThan(listRead);
  });

  it("says when there is no such conversation, and offers a new one", async () => {
    fakeApi().on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText(
        "This conversation doesn’t exist, or belongs to another session.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Message")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Start a new chat" }));

    expect(await screen.findByLabelText("Message")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
    // The button went with its notice: the keyboard is on what held it.
    const main = screen.getByRole("main");
    expect(main).toHaveFocus();

    // A press on what is in it, as on its words: from then on it can't take the
    // keyboard, and the press puts it where it did before, on nothing.
    await user.pointer({
      keys: "[MouseLeft]",
      target: screen.getByText("What would you like to know?"),
    });

    expect(main).not.toHaveAttribute("tabindex");
    expect(main).not.toHaveFocus();
    expect(document.body).toHaveFocus();
  });

  it("can be tried again when loading it failed", async () => {
    fakeApi().on(
      CONVERSATION,
      () => {
        throw new TypeError("fetch failed");
      },
      () =>
        new Response(recorded("conversation.json"), {
          headers: { "content-type": "application/json" },
        }),
    );
    const user = open(`/c/${RECORDED.conversation}`);

    await user.click(await screen.findByRole("button", { name: "Try again" }));

    // The button went with its notice, and "Loading the conversation…" stands there:
    // the keyboard is on what holds them, and stays there when the conversation comes.
    expect(screen.getByRole("main")).toHaveFocus();
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("an answer that is being written, and that this page isn't reading", () => {
  // Another window asked for it, or this page did and was then reloaded. The page
  // reads along with it, once; when that can't be done, it looks every so often.

  it("is shown as it arrives once the page reads along, and is written on when the page goes elsewhere", async () => {
    const reading = later(heldAfter("answer.sse", 5));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, beingWritten()))
      .on(STREAM, reading.answer);
    const user = open(`/c/${RECORDED.conversation}`);
    const log = () => screen.getByRole("log", { name: "Conversation" });

    // While the stream is asked for: as right after a question was sent.
    expect(
      await screen.findByText("Waiting for the model…"),
    ).toBeInTheDocument();
    expect(log()).toHaveAttribute("aria-busy", "true");
    await user.type(screen.getByLabelText("Message"), "And at sunset?");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();

    reading.release();

    expect(await screen.findByText(/^Echo: Why/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(log()).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("Waiting for the model…")).toBeNull();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    expect(api.to(STREAM).map((call) => call.path)).toEqual([RECORDED_STREAM]);

    await user.click(screen.getByRole("button", { name: "New chat" }));

    expect(
      await screen.findByText("What would you like to know?"),
    ).toBeInTheDocument();
    // Its button keeps the keyboard: a new chat moves none.
    expect(screen.getByRole("button", { name: "New chat" })).toHaveFocus();
    // The page stopped reading. It asked nobody to stop writing: a request for that
    // would have no answer here, and fail the test. Nor did it look again.
    expect(api.to(STREAM)[0]?.signal?.aborted).toBe(true);
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("is stopped by Stop, as the turn the server says is running, and shows what was kept", async () => {
    const stopped = turn({ status: "stopped", finish_reason: null });
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, beingWritten()),
        // The page has stopped reading. At the server the answer is written on.
        () => json(200, beingWritten()),
        () =>
          json(
            200,
            conversation(RECORDED.conversation, [
              question(RECORDED.question, "Why is the sky blue?"),
              answer(RECORDED.answer, "Echo: Why", RECORDED.question, stopped),
            ]),
          ),
      )
      .on(STREAM, heldAfter("answer.sse", 5))
      .on(CANCEL, () => json(200, stopped));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText(/^Echo:/);

    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(api.to(STREAM)[0]?.signal?.aborted).toBe(true);
    expect(
      await screen.findByText(
        "This answer was stopped before it was finished.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Echo: Why")).toBeInTheDocument();
    expect(api.to(CANCEL).map((call) => call.path)).toEqual([
      `/api/conversations/${RECORDED.conversation}/turns/${RECORDED.turn}/cancel`,
    ]);
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    expect(api.to(STREAM)).toHaveLength(1);
  });

  it("is what Stop is pressed for from the moment it is joined: another answer asked for to the same question elsewhere is not stopped, and is read along with", async () => {
    const other = "01900000-0000-7000-8000-0000000000f9";
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, beingWritten()),
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [question(RECORDED.question, "Why is the sky blue?")],
              turn({ id: other, status: "running", finish_reason: null }),
            ),
          ),
      )
      // Joined, and not a word of it yet, nor its first event.
      .on(STREAM, heldAfter("answer.sse", 0), () => streamed("again.sse"));
    const user = open(`/c/${RECORDED.conversation}`);

    await user.click(await screen.findByRole("button", { name: "Stop" }));

    // No cancel is set up: one asked for would fail the test.
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
      RECORDED.turn,
      other,
    ]);
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });

  it("is shown as it was left when it ended before the page could read along", async () => {
    // The server answers that there is nothing to read along with any more.
    const reading = later(nothing);
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, beingWritten()),
        () => json(200, written("Because of scattering.")),
      )
      .on(STREAM, reading.answer);
    open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Waiting for the model…");
    const usageRead = api.to(USAGE).length;
    const listRead = api.to(LIST).length;

    reading.release();

    expect(
      await screen.findByText("Because of scattering."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Waiting for the model…")).toBeNull();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    expect(api.to(CONVERSATION)).toHaveLength(2);
    expect(api.to(STREAM)).toHaveLength(1);
    // It ended without this page reading it: what it cost, and where its
    // conversation stands in the list, are read now.
    await waitFor(() => {
      expect(api.to(USAGE).length).toBeGreaterThan(usageRead);
    });
    expect(api.to(LIST).length).toBeGreaterThan(listRead);
  });

  it("is looked for until it is done when its stream was lost, and not read along with again", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, beingWritten()),
        () => json(200, beingWritten()),
        () => json(200, written("Because of scattering.")),
      )
      .on(STREAM, () => streamed("lost.sse"));
    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText(/An answer to this is still being written/),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("Because of scattering.", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    // What the stream said is the conversation's to say, and the page read that.
    expect(screen.queryByText(/connection to this answer was lost/)).toBeNull();
    expect(api.to(STREAM)).toHaveLength(1);
    expect(api.to(CONVERSATION)).toHaveLength(3);
  });

  it.each([
    [
      "refused",
      () =>
        problem(503, "This can't be done right now. Try again in a moment."),
    ],
    [
      "lost on the way",
      () => {
        throw new TypeError("fetch failed");
      },
    ],
  ])(
    "is looked for until it is done when the stream was %s, and nothing is said of that",
    async (_, failing) => {
      const api = fakeApi()
        .on(
          CONVERSATION,
          () => json(200, beingWritten()),
          () => json(200, beingWritten()),
          () => json(200, written("Because of scattering.")),
        )
        .on(STREAM, failing);
      const user = open(`/c/${RECORDED.conversation}`);

      expect(
        await screen.findByText(/An answer to this is still being written/),
      ).toBeInTheDocument();
      // The box is as for any answer that is being written: Stop is there in the place of
      // Send, and Enter sends nothing. No turn is set up: one asked for would fail the test.
      await user.type(
        screen.getByLabelText("Message"),
        "And at sunset?{Enter}",
      );
      expect(screen.getByLabelText("Message")).toHaveValue("And at sunset?");
      expect(screen.getByRole("button", { name: "Stop" })).toBeEnabled();
      expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
      expect(
        await screen.findByText(
          "Because of scattering.",
          {},
          { timeout: 4000 },
        ),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
      expect(screen.queryByText(/can't be done right now/)).toBeNull();
      expect(screen.queryByText(/can't be reached/)).toBeNull();
      expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
      expect(api.to(STREAM)).toHaveLength(1);
    },
  );

  describe("which it only looks for", () => {
    const LOOKS_AGAIN = 1500;
    const STILL = /An answer to this is still being written/;
    const STOPPED = "This answer was stopped before it was finished.";
    const isStopped = turn({ status: "stopped", finish_reason: null });
    const stoppedThere = () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Why is the sky blue?"),
          answer(SECOND_ANSWER, "Echo: Why", RECORDED.question, isStopped),
        ]),
      );

    /** The page, once it looks: it has read the conversation as it was opened, and after
     * its stream was refused. `reads` answer it from there on. The next look comes only
     * when the test has it come. */
    async function lookingFor(...reads: Answer[]) {
      timersByHand();
      const api = fakeApi()
        .on(
          CONVERSATION,
          () => json(200, beingWritten()),
          () => json(200, beingWritten()),
          ...reads,
        )
        .on(STREAM, () => problem(503, "This can't be done right now."));
      const user = open(`/c/${RECORDED.conversation}`);
      expect(await screen.findByText(STILL)).toBeInTheDocument();
      return { api, user };
    }

    it("is stopped by Stop there too, by the server alone, and shows what was kept", async () => {
      const stopping = later(() => json(200, isStopped));
      const { api, user } = await lookingFor(
        () => json(200, beingWritten()),
        stoppedThere,
      );
      api.on(CANCEL, stopping.answer);
      const usageRead = api.to(USAGE).length;
      const listRead = api.to(LIST).length;
      expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
      await user.type(screen.getByLabelText("Message"), "And at sunset?");

      await user.click(screen.getByRole("button", { name: "Stop" }));

      await waitFor(() => {
        expect(api.to(CANCEL)).toHaveLength(1);
      });
      expect(screen.getByRole("button", { name: "Stop" })).toHaveFocus();
      // Until what was kept is read, the page says what it knows. A second press asks
      // nothing more, nor does the look whose time comes meanwhile.
      await user.click(screen.getByRole("button", { name: "Stop" }));
      await timersPass(LOOKS_AGAIN);
      await afterAMoment();
      expect(screen.getByText(STILL)).toBeInTheDocument();
      expect(api.to(CONVERSATION)).toHaveLength(3);
      stopping.release();

      expect(await screen.findByText(STOPPED)).toBeInTheDocument();
      expect(await screen.findByText("Echo: Why")).toBeInTheDocument();
      expect(screen.queryByText(STILL)).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
      // The keyboard is where the press left it, as after a Stop of an answer that the
      // page reads: on the box's one button, which is Send again.
      expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
      expect(screen.getByRole("button", { name: "Send" })).toHaveFocus();
      await timersPass(LOOKS_AGAIN);
      await afterAMoment();
      expect(api.to(CONVERSATION)).toHaveLength(4);
      expect(api.to(CANCEL).map((call) => call.path)).toEqual([
        `/api/conversations/${RECORDED.conversation}/turns/${RECORDED.turn}/cancel`,
      ]);
      // What it cost, and where its conversation stands in the list, are read once.
      expect(api.to(USAGE)).toHaveLength(usageRead + 1);
      expect(api.to(LIST)).toHaveLength(listRead + 1);
    });

    it("leaves the keyboard on the box where that is empty, and Send can't be pressed", async () => {
      const { api, user } = await lookingFor(
        () => json(200, beingWritten()),
        stoppedThere,
      );
      api.on(CANCEL, () => json(200, isStopped));
      act(() => {
        screen.getByRole("button", { name: "Stop" }).focus();
      });

      await user.keyboard("{Enter}");

      expect(await screen.findByText(STOPPED)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
      expect(screen.getByLabelText("Message")).toHaveFocus();
    });

    it("is shown as it ended where it was over when Stop was pressed, and nothing is stopped", async () => {
      const { api, user } = await lookingFor(() =>
        json(200, written("Because of scattering.")),
      );
      const usageRead = api.to(USAGE).length;
      const listRead = api.to(LIST).length;

      await user.click(screen.getByRole("button", { name: "Stop" }));

      // No cancel is set up: one asked for would fail the test.
      expect(
        await screen.findByText("Because of scattering."),
      ).toBeInTheDocument();
      expect(screen.queryByText(STILL)).not.toBeInTheDocument();
      expect(screen.queryByText(STOPPED)).not.toBeInTheDocument();
      // The page didn't read it: what it cost, and where its conversation stands in the
      // list, are read now, once.
      await afterAMoment();
      expect(api.to(CONVERSATION)).toHaveLength(3);
      expect(api.to(USAGE)).toHaveLength(usageRead + 1);
      expect(api.to(LIST)).toHaveLength(listRead + 1);
    });

    it.each([
      {
        how: "says that it is still being written",
        late: () => json(200, beingWritten()),
      },
      {
        how: "finds no server",
        late: () => {
          throw new TypeError("fetch failed");
        },
      },
    ])(
      "stays stopped where a look that was under way at the press $how afterwards",
      async ({ late }) => {
        const look = later(late);
        const { api, user } = await lookingFor(
          look.answer,
          () => json(200, beingWritten()),
          stoppedThere,
        );
        api.on(CANCEL, () => json(200, isStopped));
        await timersPass(LOOKS_AGAIN);
        await waitFor(() => {
          expect(api.to(CONVERSATION)).toHaveLength(3); // asked, and not yet told
        });

        await user.click(screen.getByRole("button", { name: "Stop" }));

        expect(await screen.findByText(STOPPED)).toBeInTheDocument();
        look.release();
        await afterAMoment();
        expect(screen.getByText(STOPPED)).toBeInTheDocument();
        expect(screen.queryByText(STILL)).not.toBeInTheDocument();
        expect(screen.queryByText(/can't be reached/)).not.toBeInTheDocument();
        await timersPass(LOOKS_AGAIN);
        await afterAMoment();
        expect(api.to(CONVERSATION)).toHaveLength(5);
      },
    );

    it("isn't stopped where it is over at the press and another one is being written, asked elsewhere: that one is read along with", async () => {
      const other = "01900000-0000-7000-8000-0000000000f9";
      const { api, user } = await lookingFor(() =>
        json(
          200,
          conversation(
            RECORDED.conversation,
            [
              question(RECORDED.question, "Why is the sky blue?"),
              answer(
                RECORDED.answer,
                "Because of scattering.",
                RECORDED.question,
              ),
              question("q-other", "Why is grass green?", RECORDED.answer),
            ],
            turn({ id: other, status: "running", finish_reason: null }),
          ),
        ),
      );
      api.on(STREAM, () => streamed("answer.sse", SECOND_ANSWER));

      await user.click(screen.getByRole("button", { name: "Stop" }));

      // No cancel is set up: one asked for would fail the test.
      expect(await screen.findByText("Why is grass green?")).toBeVisible();
      expect(
        await screen.findByText("Echo: Why is the sky blue?"),
      ).toBeVisible();
      expect(api.to(STREAM).map((call) => call.path.split("/")[5])).toEqual([
        RECORDED.turn,
        other,
      ]);
      expect(api.to(CONVERSATION)).toHaveLength(3);
    });

    it.each([
      { when: "while a look is under way", underWay: true },
      { when: "between two looks", underWay: false },
    ])(
      "is looked for on where the Stop was refused, pressed $when",
      async ({ underWay }) => {
        const look = later(() => json(200, beingWritten()));
        const refusing = later(() => problem(429, "Too many requests."));
        const { api, user } = await lookingFor(
          ...(underWay ? [look.answer] : []),
          refusing.answer,
          () => json(200, written("Because of scattering.")),
        );
        const before = underWay ? 3 : 2;
        if (underWay) {
          await timersPass(LOOKS_AGAIN);
          await waitFor(() => {
            expect(api.to(CONVERSATION)).toHaveLength(before);
          });
        }
        await user.click(screen.getByRole("button", { name: "Stop" }));
        look.release();
        // The time of a look comes while the Stop has no answer: nothing is looked for.
        await timersPass(LOOKS_AGAIN);
        await afterAMoment();
        expect(api.to(CONVERSATION)).toHaveLength(before + 1);
        refusing.release();
        expect(await screen.findByText("Too many requests.")).toBeVisible();
        expect(screen.getByText(STILL)).toBeVisible();

        await timersPass(LOOKS_AGAIN);

        expect(await screen.findByText("Because of scattering.")).toBeVisible();
        expect(api.to(CONVERSATION)).toHaveLength(before + 2);
      },
    );

    it("says so where it couldn't be stopped, and is looked for on", async () => {
      const { api, user } = await lookingFor(
        () => json(200, beingWritten()),
        () => json(200, written("Because of scattering.")),
      );
      api.on(CANCEL, () => problem(503, "This can't be stopped right now."));

      await user.click(screen.getByRole("button", { name: "Stop" }));

      expect(
        await screen.findByText("This can't be stopped right now."),
      ).toBeInTheDocument();
      expect(screen.getByText(STILL)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Stop" })).toBeEnabled();
      await timersPass(LOOKS_AGAIN);
      expect(
        await screen.findByText("Because of scattering."),
      ).toBeInTheDocument();
      expect(api.to(CANCEL)).toHaveLength(1);
    });

    it("leaves no note for the next answer, which is written on when its conversation is merely left", async () => {
      const { api, user } = await lookingFor(
        () => json(200, beingWritten()),
        stoppedThere,
      );
      api
        .on(CANCEL, () => json(200, isStopped))
        .on(TURNS, heldAfter("cut_off.sse", 4));
      await user.click(screen.getByRole("button", { name: "Stop" }));
      await screen.findByText(STOPPED);
      await ask(user, "Count to five.");
      await screen.findByText(/^One/);

      await user.click(screen.getByRole("button", { name: "New chat" }));
      await screen.findByText("What would you like to know?");
      await afterAMoment();

      expect(api.to(TURNS)[0]?.signal?.aborted).toBe(true);
      expect(api.to(CANCEL)).toHaveLength(1);
      expect(api.to(CONVERSATION)).toHaveLength(4);
    });
  });

  it("is shown as stopped when it was stopped elsewhere, and the conversation is read once more, which has it so", async () => {
    // The stream ends as a whole answer's does, and says how in its last chunk.
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, beingWritten()),
        () =>
          json(
            200,
            conversation(RECORDED.conversation, [
              question(RECORDED.question, "Why is the sky blue?"),
              answer(
                RECORDED.answer,
                "One, two, three",
                RECORDED.question,
                turn({ status: "stopped", finish_reason: null }),
              ),
            ]),
          ),
      )
      .on(STREAM, () => streamed("stopped.sse"));
    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText(
        "This answer was stopped before it was finished.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    await afterAMoment();
    expect(screen.getByRole("article", { name: "Actio" })).toHaveTextContent(
      "One, two, three",
    );
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(api.to(CONVERSATION)).toHaveLength(2);
    expect(api.to(STREAM)).toHaveLength(1);
  });

  it("is read through the line that keeps a silent connection open", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, beingWritten()))
      .on(STREAM, () => streamed("keep_alive.sse"));
    open(`/c/${RECORDED.conversation}`);

    expect(
      await screen.findByText("Sorry to keep you waiting."),
    ).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("is this page's own, read along with again when its connection broke off", async () => {
    const reading = later(() => streamed("answer.sse"));
    const api = fakeApi();
    api
      // The first words arrive; then the network is gone for a moment.
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      // The server is there again, and the answer is being written on.
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(
            conversationOf(call),
            [question(sentQuestion(api), "Why is the sky blue?")],
            turn({ status: "running", finish_reason: null }),
          ),
        ),
      )
      .on(STREAM, reading.answer);
    const user = open();

    await ask(user, "Why is the sky blue?");

    // While the page asks to read along, the break is what it knows of.
    expect(await screen.findByText(UNREACHABLE)).toBeInTheDocument();
    expect(
      await screen.findByText("Waiting for the model…"),
    ).toBeInTheDocument();

    reading.release();

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    // The server was reached after all: what the notice said is no longer true.
    expect(screen.queryByText(UNREACHABLE)).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(api.to(STREAM).map((call) => call.path)).toEqual([
      `/api/conversations/${conversationOf(api.to(TURNS)[0])}/turns/${RECORDED.turn}/stream`,
    ]);
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
  });

  it("takes back what it said of a broken connection as soon as it reads along again", async () => {
    const api = fakeApi();
    api
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(
            conversationOf(call),
            [question(sentQuestion(api), "Why is the sky blue?")],
            turn({ status: "running", finish_reason: null }),
          ),
        ),
      )
      // Read along with, and still being written.
      .on(STREAM, heldAfter("answer.sse", 6));
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(await screen.findByText(/^Echo: Why is/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(screen.queryByText(UNREACHABLE)).toBeNull();

    // The page goes elsewhere, which ends the reading: the answer is written on.
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
  });

  it("is looked for after this page's own connection broke off, and the break is still said when it can't be read along with", async () => {
    const api = fakeApi();
    api
      .on(TURNS, () => brokenAfter("answer.sse", 5))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(
            conversationOf(call),
            [question(sentQuestion(api), "Why is the sky blue?")],
            turn({ status: "running", finish_reason: null }),
          ),
        ),
      )
      .on(STREAM, () =>
        problem(503, "This can't be done right now. Try again in a moment."),
      );
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText(/An answer to this is still being written/),
    ).toBeInTheDocument();
    expect(screen.getByText(UNREACHABLE)).toBeInTheDocument();
    expect(api.to(STREAM)).toHaveLength(1);
  });

  it("keeps saying that a Stop couldn't be sent, while it reads along with the answer that went on", async () => {
    const api = fakeApi();
    api
      .on(TURNS, heldAfter("answer.sse", 5))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(
            conversationOf(call),
            [question(sentQuestion(api), "Why is the sky blue?")],
            turn({ status: "running", finish_reason: null }),
          ),
        ),
      )
      // The connection went away just then: the stop never reached the server.
      .on(CANCEL, () => {
        throw new TypeError("fetch failed");
      })
      .on(STREAM, () => streamed("answer.sse"));
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText(/^Echo:/);

    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(screen.getByText(UNREACHABLE)).toBeInTheDocument();
    expect(api.to(CANCEL)).toHaveLength(1);
    expect(api.to(STREAM)).toHaveLength(1);
  });

  it("keeps saying that a question didn't reach the server, while it reads along with one asked elsewhere", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, written("Because of scattering.")),
        // Meanwhile another window asked, and its answer is being written.
        () =>
          json(
            200,
            conversation(
              RECORDED.conversation,
              [
                question(RECORDED.question, "Why is the sky blue?"),
                answer(
                  RECORDED.answer,
                  "Because of scattering.",
                  RECORDED.question,
                ),
                question("q-other", "Why is grass green?", RECORDED.answer),
              ],
              turn({ status: "running", finish_reason: null }),
            ),
          ),
      )
      // This window's question never got to the server.
      .on(TURNS, () => {
        throw new TypeError("fetch failed");
      })
      .on(STREAM, () => streamed("answer.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Because of scattering.");

    await ask(user, "And at sunset?");

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(screen.getByText("Why is grass green?")).toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toHaveValue("And at sunset?");
    expect(screen.getByText(UNREACHABLE)).toBeInTheDocument();
    expect(api.to(STREAM)).toHaveLength(1);
  });

  it("is left alone when its conversation is left while the page asks to read along", async () => {
    const reading = later(heldAfter("answer.sse", 5));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, beingWritten()))
      .on(STREAM, reading.answer);
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Waiting for the model…");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    // The stream arrives after the page went on: it is not read, and starts nothing.
    reading.release();
    await afterAMoment();

    expect(api.to(STREAM)[0]?.signal?.aborted).toBe(true);
    expect(api.to(CONVERSATION)).toHaveLength(1);
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("is read along with once React has run the page's effects twice, as it does in development", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, beingWritten()))
      .on(STREAM, () => streamed("answer.sse"));
    open(`/c/${RECORDED.conversation}`, { strict: true });

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    // The first request was given up when React undid the effects; the second read.
    const [dropped, read, ...more] = api.to(STREAM);
    expect(dropped?.signal?.aborted).toBe(true);
    expect(read?.signal?.aborted).toBe(false);
    expect(more).toEqual([]);
    // Read when it was loaded, which StrictMode does twice too, and not since.
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });

  it("is forgotten when a question is asked before the server said how it stands", async () => {
    // The stream of the answer was lost, and the page asks the server how it stands.
    // That takes a while: meanwhile, a question is asked.
    let tell: () => void = () => undefined;
    const serverTold = new Promise<void>((resolve) => {
      tell = resolve;
    });
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, beingWritten()),
        async () => {
          await serverTold;
          return json(200, beingWritten());
        },
      )
      .on(STREAM, () => streamed("lost.sse"))
      .on(TURNS, () => streamed("cut_off.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2); // asked, and not yet told
    });

    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");
    // What the server says about the earlier state arrives late, and changes nothing.
    tell();
    await afterAMoment();

    expect(screen.getByText("One, two, three")).toBeInTheDocument();
    expect(screen.queryByText(/still being written/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
    expect(api.to(STREAM)).toHaveLength(1);
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });
});

describe("moving between conversations", () => {
  it("starts an empty one under a new id with New chat", async () => {
    const api = fakeApi().on(
      TURNS,
      () => streamed("answer.sse"),
      () => streamed("cut_off.sse", SECOND_ANSWER),
    );
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");

    await user.click(screen.getByRole("button", { name: "New chat" }));

    expect(window.location.pathname).toBe("/");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();

    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");

    const [first, second] = api.to(TURNS);
    expect(conversationOf(second)).not.toBe(conversationOf(first));
    expect(posted(second).parent_id).toBeNull();
  });

  it("shows a conversation as it is now when coming back to it, not as it was loaded", async () => {
    const before = JSON.parse(recorded("conversation.json")) as {
      messages: unknown[];
    };
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, before),
        // Loaded again later, it has the question that was asked meanwhile.
        () =>
          json(200, {
            ...before,
            messages: [
              ...before.messages,
              question("q2", "Count to five.", RECORDED.answer),
              answer(SECOND_ANSWER, "One, two, three", "q2"),
            ],
          }),
      )
      .on(TURNS, () => streamed("cut_off.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Echo: Why is the sky blue?");
    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");
    await user.click(screen.getByRole("button", { name: "New chat" }));
    expect(screen.queryByRole("article")).not.toBeInTheDocument();

    window.history.back();

    expect(await screen.findByText("One, two, three")).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(4);
    expect(api.to(CONVERSATION)).toHaveLength(2);
  });

  it("goes back to the earlier one with the browser's Back", async () => {
    const api = fakeApi();
    api
      .on(TURNS, () => streamed("answer.sse"))
      .on(CONVERSATION, (call) =>
        json(
          200,
          conversation(conversationOf(call), [
            question(sentQuestion(api), "Why is the sky blue?"),
            answer(
              RECORDED.answer,
              "Echo: Why is the sky blue?",
              sentQuestion(api),
            ),
          ]),
        ),
      );
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");
    const address = window.location.pathname;
    await user.click(screen.getByRole("button", { name: "New chat" }));
    expect(screen.queryByRole("article")).not.toBeInTheDocument();

    window.history.back();

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe(address);
    // This time it came from the server.
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("loads a conversation that was started here, once the page has left it", async () => {
    const api = fakeApi();
    api
      .on(TURNS, () => streamed("cut_off.sse", SECOND_ANSWER))
      .on(CONVERSATION, (call) =>
        conversationOf(call) === RECORDED.conversation
          ? new Response(recorded("conversation.json"), {
              headers: { "content-type": "application/json" },
            })
          : json(
              200,
              conversation(conversationOf(call), [
                question(sentQuestion(api), "Count to five."),
                answer(SECOND_ANSWER, "One, two, three", sentQuestion(api)),
              ]),
            ),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Echo: Why is the sky blue?");
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");
    const started = window.location.pathname;

    window.history.back();
    await screen.findByText("Echo: Why is the sky blue?");
    window.history.forward();

    // The page let go of it when it showed the other one. It is read again, not
    // shown as an empty conversation under its address.
    expect(await screen.findByText("One, two, three")).toBeInTheDocument();
    expect(window.location.pathname).toBe(started);
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(api.to(CONVERSATION).map((call) => conversationOf(call))).toEqual([
      RECORDED.conversation,
      RECORDED.conversation,
      started.slice(3),
    ]);
  });
});
