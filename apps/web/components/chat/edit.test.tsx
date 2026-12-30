// A question on the page edited in the box (ADR 0093): the button under every question,
// the box that says what it holds, what is asked and shown once the edit is sent, when the
// edit is over without that, and the way it comes back where it didn't arrive. Then a
// question sent where the conversation ends with one that was answered before, or with an
// answer that has nothing to read, which follows the newest of the question's other
// answers. Driven as a person would, against the fake API (tests/fake-api.ts).
//
// Which messages a question follows, and whose place it takes, is `placeOf`'s, and which
// answers the question at the end has beside, `otherAnswers`'
// (lib/chat/sending.test.ts). The documents an edit names are
// components/chat/attached.test.tsx's, the edit of an early question in a long
// conversation, and that no answer is drawn again for one, components/chat/
// newest-first.test.tsx's, which lays the page out and knows what was drawn. The whole of
// it on the real stack is e2e/versions.spec.ts's.
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Conversation, StoredMessage, Turn } from "@/lib/api/client";
import { KEEPS_TRYING } from "@/lib/chat/outcomes";
import { clockAt, MINUTE, timersByHand } from "@/tests/clock";
import {
  amongVersions,
  answer,
  answeredBefore,
  brokenAfter,
  conversation,
  fakeApi,
  freeModel,
  json,
  later,
  model,
  problem,
  question,
  refused,
  sentByHand,
  streamed,
  turn,
  uploaded,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { ask, narrowWindow, open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const CONVERSATION = "GET /api/conversations/*";
const BRANCH = "PUT /api/conversations/*/branch";
const TURNS = "POST /api/conversations/*/turns";
const WARM_UP = "POST /api/models/*/warm-up";

const AT = `/c/${RECORDED.conversation}`;

const EDIT = "Edit this question";
const CANCEL = "Cancel the edit";
const OF_A_QUESTION = "Versions of this question";
/** What the box says while a question is being edited. */
const EDITING =
  "Editing your question. The earlier one is kept, with what followed it.";
const WAITING = "Waiting for the model…";
const UNREACHABLE =
  "Actio's server can't be reached. Check that it is running, and your connection.";
const STOPPED = "This answer was stopped before it was finished.";
/** What the page says of a turn that completed and left nothing to read. */
const NO_ANSWER = "The model gave no answer.";
const GONE = "This conversation has no such message.";

/** What an edited question asks in these tests, and its recorded answer
 * (`answer.sse`). */
const REWORDED = "Why is the sky blue?";
const ECHO = "Echo: Why is the sky blue?";

const stopped = () => turn({ status: "stopped", finish_reason: null });

function saved(messages: StoredMessage[], unanswered: Turn | null = null) {
  return conversation(RECORDED.conversation, messages, unanswered);
}

/** Three questions, each answered. */
const TYRE = "Which tyre fits?";
const TUBE = "And which tube?";
const CLAMP = "How tight is the clamp?";
const EXCHANGES = [
  question("q1", TYRE),
  answer("a1", "One of 28 inches.", "q1"),
  question("q2", TUBE, "a1"),
  answer("a2", "The same size.", "q2"),
  question("q3", CLAMP, "a2"),
  answer("a3", "Five newton metres.", "q3"),
];
/** What they say, from the top. */
const WORDS = [
  TYRE,
  "One of 28 inches.",
  TUBE,
  "The same size.",
  CLAMP,
  "Five newton metres.",
];

/** `messages`, the message `id` one of `versions`. */
function withVersions(
  messages: StoredMessage[],
  id: string,
  versions: string[],
): StoredMessage[] {
  return messages.map((message) =>
    message.id === id ? amongVersions(message, versions) : message,
  );
}

function box(): HTMLTextAreaElement {
  return screen.getByLabelText<HTMLTextAreaElement>("Message");
}

function send(): HTMLElement {
  return screen.getByRole("button", { name: "Send" });
}

/** What each message on the page says, from the top. */
function onThePage(): string[] {
  return screen.queryAllByRole("article").map((message) => message.textContent);
}

/** The buttons that edit a question, from the top: one under each. */
function edits(): HTMLElement[] {
  return screen.queryAllByRole("button", { name: EDIT });
}

/** The button under the question that says `words`. */
function editOf(words: string): HTMLElement {
  const at = screen
    .getAllByRole("article", { name: "You" })
    .findIndex((asked) => asked.textContent === words);
  const button = edits()[at];
  if (button === undefined) {
    throw new Error(`no question on the page says "${words}"`);
  }
  return button;
}

/** The questions whose button is pressed, by their words. */
function pressed(): string[] {
  const asked = screen.getAllByRole("article", { name: "You" });
  return edits().flatMap((button, at) =>
    button.getAttribute("aria-pressed") === "true"
      ? [asked[at]?.textContent ?? ""]
      : [],
  );
}

/** Whether the box says that a question is being edited. */
function saysEditing(): boolean {
  return (
    screen.queryByRole("button", { name: CANCEL }) !== null &&
    screen.getByText(EDITING).closest("[hidden]") === null
  );
}

/** The keyboard is on the box, after its last character. */
function expectTheKeyboardAtTheEndOfTheBox(): void {
  expect(box()).toHaveFocus();
  expect([box().selectionStart, box().selectionEnd]).toEqual([
    box().value.length,
    box().value.length,
  ]);
}

/** The turns the page asked for, each its request's body. */
function turnsAsked(api: FakeApi): unknown[] {
  return api.to(TURNS).map((call) => call.body);
}

/** The body of a request that asks `text` after the message `parent`, compared whole. */
function asking(text: string, parent: string | null, changes = {}): unknown {
  return {
    message: {
      id: expect.any(String) as unknown,
      parts: [{ type: "text", text }],
    },
    parent_id: parent,
    thinking: false,
    ...changes,
  };
}

/** The versions the page asked to be shown, by their ids. */
function shownVersions(api: FakeApi): unknown[] {
  return api.to(BRANCH).map((call) => call.body);
}

/** What the control under the page's one question that has versions says. */
function versionsSaid(): string {
  return screen
    .getByRole("group", { name: OF_A_QUESTION })
    .textContent.replace(/[‹›]/g, "");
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

/** Put `text` in the box in the place of what it holds, as a person does. */
async function reword(user: ReturnType<typeof open>, text: string) {
  await user.clear(box());
  await user.type(box(), text);
}

describe("under a question", () => {
  it("stands a button that edits it, after its files and before the control of its versions, outside its article, and none under an answer", async () => {
    const [first, ...rest] = withVersions(EXCHANGES, "q1", ["q0", "q1", "q9"]);
    if (first === undefined) {
      throw new Error("no first question");
    }
    first.metadata.documents = [
      uploaded("d1", "Tern 3 manual.pdf", { state: "ready" }),
    ];
    fakeApi().on(CONVERSATION, () => json(200, saved([first, ...rest])));
    const user = open(AT);
    await screen.findByText("Five newton metres.");

    // One for each of the three questions, right after its own, and none after an answer.
    const messages = screen.getAllByRole("article");
    const ends = messages.map(
      (message, at) =>
        edits().filter(
          (button) =>
            message.compareDocumentPosition(button) &
              Node.DOCUMENT_POSITION_FOLLOWING &&
            (messages[at + 1]?.compareDocumentPosition(button) ??
              Node.DOCUMENT_POSITION_PRECEDING) &
              Node.DOCUMENT_POSITION_PRECEDING,
        ).length,
    );
    expect(ends).toEqual([1, 0, 1, 0, 1, 0]);
    // Their articles are their words alone.
    expect(onThePage()).toEqual(WORDS);
    for (const button of edits()) {
      expect(button.closest("article")).toBeNull();
      expect(button).toHaveTextContent(/^Edit$/);
      expect(button).toBeEnabled();
      expect(button).toHaveAttribute("aria-pressed", "false");
      // The log says what is added to it, and this is no news.
      expect(button).toHaveAttribute("aria-live", "off");
    }
    // After the files, then the control, in one line, and in the keyboard's order too.
    const files = screen.getByRole("list", {
      name: "Files with this question",
    });
    expect([...(files.nextElementSibling?.children ?? [])]).toEqual([
      edits()[0],
      screen.getByRole("group", { name: OF_A_QUESTION }),
    ]);
    edits()[0]?.focus();
    await user.tab();
    expect(
      screen.getByRole("button", { name: "Previous version" }),
    ).toHaveFocus();
  });

  it("just sent it stands from the first draw, and can be pressed while the answer is written, which holds Send alone", async () => {
    const writing = sentByHand("answer.sse");
    fakeApi().on(TURNS, writing.answer);
    const user = open();
    await user.type(await screen.findByLabelText("Message"), "Why?");

    fireEvent.click(send());

    // In the press itself, before the server has answered.
    expect(onThePage()).toEqual(["Why?"]);
    expect(edits()).toHaveLength(1);
    writing.send(5);
    await screen.findByText(/^Echo: Why/);

    await user.click(editOf("Why?"));

    expect(box()).toHaveValue("Why?");
    expect(saysEditing()).toBe(true);
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
    writing.end();
    // The edit goes on, and can be sent once the answer has ended.
    expect(await screen.findByRole("button", { name: "Send" })).toBeEnabled();
    expect(saysEditing()).toBe(true);
    expect(pressed()).toEqual(["Why?"]);
  });
});

describe("a press on it", () => {
  it("puts the question's words into the box, the keyboard after them, and asks nothing but that the model is loaded", async () => {
    const clock = clockAt();
    const api = fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    // The page asks for the model at most once a minute.
    clock.advance(2 * MINUTE);
    await afterAMoment();
    const before = api.calls.length;
    const loads = api.to(WARM_UP).length;

    await user.click(editOf(TUBE));

    expect(box()).toHaveValue(TUBE);
    expectTheKeyboardAtTheEndOfTheBox();
    expect(send()).toBeEnabled();
    expect(pressed()).toEqual([TUBE]);
    // The question and what follows it stay on the page.
    expect(onThePage()).toEqual(WORDS);
    await afterAMoment();
    expect(
      api.calls.slice(before).map(({ method, path }) => `${method} ${path}`),
    ).toEqual(["POST /api/models/standard/warm-up"]);
    expect(api.to(WARM_UP)).toHaveLength(loads + 1);
  });

  it("under another question puts that one's words there, and what the box held at first is what Cancel puts back", async () => {
    fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.type(box(), "And the rims");

    await user.click(editOf(TUBE));
    await user.type(box(), " Or none?");
    await user.click(editOf(TYRE));

    expect(box()).toHaveValue(TYRE);
    expectTheKeyboardAtTheEndOfTheBox();
    expect(pressed()).toEqual([TYRE]);
    expect(saysEditing()).toBe(true);

    await user.click(screen.getByRole("button", { name: CANCEL }));

    expect(box()).toHaveValue("And the rims");
    expect(pressed()).toEqual([]);
  });

  it("under the question that is being edited ends the edit, as Cancel does", async () => {
    fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.type(box(), "And the rims");
    await user.click(editOf(TUBE));
    await reword(user, "And which valve?");

    await user.click(editOf(TUBE));

    expect(box()).toHaveValue("And the rims");
    expectTheKeyboardAtTheEndOfTheBox();
    expect(saysEditing()).toBe(false);
    expect(pressed()).toEqual([]);
  });
});

describe("the box while a question is being edited", () => {
  it("says so in a line that is in its form from the first, first in it, and is described by it then alone", async () => {
    fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    const line = screen.getByText(EDITING);
    const cancel = screen.getByText("Cancel");
    expect(line).not.toBeVisible();
    expect(cancel).not.toBeVisible();
    expect(box()).not.toHaveAccessibleDescription();
    const [first] = box().closest("form")?.children ?? [];
    expect(first).toContainElement(line);
    expect(first).toContainElement(cancel);
    // What describes the box at each moment the keyboard arrives there.
    const asTheKeyboardCame: (string | null)[] = [];
    box().addEventListener("focus", () => {
      asTheKeyboardCame.push(box().getAttribute("aria-describedby"));
    });

    await user.click(editOf(TUBE));

    // The same element, shown.
    expect(line).toBeVisible();
    expect(screen.getByRole("button", { name: CANCEL })).toBe(cancel);
    expect(cancel).toBeVisible();
    expect(box()).toHaveAccessibleDescription(EDITING);
    // And it described the box already when the keyboard came onto it.
    expect(asTheKeyboardCame).toEqual([line.id]);

    await user.click(cancel);

    expect(line).not.toBeVisible();
    expect(cancel).not.toBeVisible();
    expect(box()).not.toHaveAccessibleDescription();
    // Nor did it any longer when the keyboard came back from "Cancel".
    expect(asTheKeyboardCame).toEqual([line.id, null]);
  });

  it.each([
    { by: "Cancel", held: "And the rims " },
    { by: "Cancel", held: "" },
    { by: "Escape", held: "And the rims " },
    { by: "Escape", held: "" },
  ])(
    'holds again what it held before, "$held", at $by, the keyboard after it, and nothing is asked',
    async ({ by, held }) => {
      const api = fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
      const user = open(AT);
      await screen.findByText("Five newton metres.");
      if (held !== "") {
        await user.type(box(), held);
      }
      await user.click(editOf(CLAMP));
      await reword(user, REWORDED);
      const before = api.calls.length;

      if (by === "Cancel") {
        await user.click(screen.getByRole("button", { name: CANCEL }));
      } else {
        await user.keyboard("{Escape}");
      }

      expect(box()).toHaveValue(held);
      expectTheKeyboardAtTheEndOfTheBox();
      expect(saysEditing()).toBe(false);
      expect(pressed()).toEqual([]);
      expect(send()).toHaveProperty("disabled", held === "");
      await afterAMoment();
      expect(api.calls).toHaveLength(before);
      expect(onThePage()).toEqual(WORDS);
    },
  );

  it.each([
    ["that says it is composing", { isComposing: true }],
    // Safari has ended the composition by then, and says so.
    [
      "that has an input method's key code alone, as Safari's",
      { keyCode: 229 },
    ],
  ])(
    "leaves an Escape to the input method that composes, a keydown %s",
    async (_, keydown) => {
      fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
      const user = open(AT);
      await screen.findByText("Five newton metres.");
      await user.click(editOf(CLAMP));

      fireEvent.keyDown(box(), { key: "Escape", ...keydown });

      expect(saysEditing()).toBe(true);
      expect(box()).toHaveValue(CLAMP);
    },
  );

  it("takes Escape for the edit alone: the list over a narrow window's chat stays, which the next one puts away, and with it nothing else", async () => {
    narrowWindow();
    fakeApi().on(CONVERSATION, () => json(200, saved(EXCHANGES)));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.click(editOf(CLAMP));
    await user.click(screen.getByRole("button", { name: "Conversations" }));
    const list = () =>
      screen.queryByRole("navigation", { name: "Conversations" });
    expect(list()).toBeVisible();

    fireEvent.keyDown(box(), { key: "Escape" });

    expect(saysEditing()).toBe(false);
    expect(list()).toBeVisible();

    // No edit is under way: the box keeps its words, and has no use for the key.
    await user.type(box(), "And the rims");
    fireEvent.keyDown(box(), { key: "Escape" });

    expect(box()).toHaveValue("And the rims");
    expect(list()).toBeNull();
  });
});

describe("an edit that is sent", () => {
  it.each([
    { which: "the last question", edited: "q3", words: CLAMP, stays: 4 },
    { which: "an earlier question", edited: "q2", words: TUBE, stays: 2 },
    { which: "the first question", edited: "q1", words: TYRE, stays: 0 },
  ])(
    "takes the place of $which: it follows what that one followed, what came after leaves the page at once, and the way back asks for that one",
    async ({ edited, words, stays }) => {
      const answering = later(() => streamed("answer.sse"));
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, saved(EXCHANGES)))
        .on(TURNS, answering.answer)
        .on(BRANCH, () =>
          json(200, saved(withVersions(EXCHANGES, edited, [edited, "new"]))),
        );
      const user = open(AT);
      await screen.findByText("Five newton metres.");
      await user.type(box(), "And the rims");
      await user.click(editOf(words));
      await reword(user, `  ${REWORDED} `);

      fireEvent.click(send());

      // In the task of the press, before the server has answered.
      expect(onThePage()).toEqual([...WORDS.slice(0, stays), REWORDED]);
      expect(screen.getByText(WAITING)).toBeVisible();
      expect(versionsSaid()).toBe("2 of 2");
      expect(box()).toHaveValue("");
      expect(saysEditing()).toBe(false);
      expect(pressed()).toEqual([]);

      answering.release();
      await screen.findByText(ECHO);

      expect(onThePage()).toEqual([...WORDS.slice(0, stays), REWORDED, ECHO]);
      expect(turnsAsked(api)).toEqual([
        asking(REWORDED, stays === 0 ? null : `a${String(stays / 2)}`),
      ]);
      const { id } = (api.to(TURNS)[0]?.body as { message: { id: string } })
        .message;
      expect(EXCHANGES.map((message) => message.id)).not.toContain(id);
      expect(versionsSaid()).toBe("2 of 2");
      // The turn's request is the one the edit took.
      expect(api.to(CONVERSATION)).toHaveLength(1);
      expect(shownVersions(api)).toEqual([]);
      // What the box held before the edit was let go with it.
      expect(box()).toHaveValue("");
      await user.click(editOf(REWORDED));
      await user.click(screen.getByRole("button", { name: CANCEL }));
      expect(box()).toHaveValue("");

      await user.click(
        screen.getByRole("button", { name: "Previous version" }),
      );

      expect(await screen.findByText("Five newton metres.")).toBeVisible();
      expect(shownVersions(api)).toEqual([{ message_id: edited }]);
      expect(onThePage()).toEqual(WORDS);
    },
  );

  it("is one version more of a question that has some already, and of one just edited", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(200, saved(withVersions(EXCHANGES, "q3", ["q0", "q3"]))),
      )
      .on(
        TURNS,
        () => streamed("answer.sse"),
        () => streamed("answer.sse", RECORDED.secondAnswer),
      );
    const user = open(AT);
    await screen.findByText("Five newton metres.");

    await user.click(editOf(CLAMP));
    await reword(user, "How tight?");
    await user.click(send());
    await screen.findByText(ECHO);
    expect(versionsSaid()).toBe("3 of 3");

    // As the page made it: the server has said nothing of it yet.
    await user.click(editOf("How tight?"));
    await reword(user, REWORDED);
    await user.click(send());
    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(2);
    });
    await screen.findByText(ECHO);

    expect(versionsSaid()).toBe("4 of 4");
    expect(turnsAsked(api)).toEqual([
      asking("How tight?", "a2"),
      asking(REWORDED, "a2"),
    ]);
    expect(onThePage()).toEqual([...WORDS.slice(0, 4), REWORDED, ECHO]);
  });
});

describe("an edit that didn't arrive", () => {
  it("at a usage limit comes back as the edit it was, and is sent as one once Send is offered again", async () => {
    clockAt(); // the limit starts over at a moment
    const api = fakeApi()
      .on("GET /api/models", () =>
        json(200, { default: "standard", models: [model(), freeModel()] }),
      )
      .on(CONVERSATION, () => json(200, saved(EXCHANGES)))
      .on(
        TURNS,
        () => refused("limit_reached.json"),
        () => streamed("answer.sse"),
      );
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.type(box(), "And the rims");
    await user.click(editOf(TUBE));
    await reword(user, REWORDED);

    await user.click(send());

    // The server kept nothing of it: what followed the edited question is back.
    await waitFor(() => {
      expect(box()).toHaveValue(REWORDED);
    });
    expect(onThePage()).toEqual(WORDS);
    expect(saysEditing()).toBe(true);
    expect(pressed()).toEqual([TUBE]);
    expect(send()).toBeDisabled();

    await user.click(
      await screen.findByRole("button", { name: "Use Local (free)" }),
    );
    expect(send()).toBeEnabled();
    await user.click(send());
    await screen.findByText(ECHO);

    expect(turnsAsked(api)).toEqual([
      asking(REWORDED, "a1"),
      asking(REWORDED, "a1", { model: "local" }),
    ]);
    expect(onThePage()).toEqual([...WORDS.slice(0, 2), REWORDED, ECHO]);
    expect(versionsSaid()).toBe("2 of 2");
  });

  it("since its request got no answer comes back so too, with nothing kept for Cancel", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, saved(EXCHANGES)))
      .on(TURNS, () => {
        throw new TypeError("fetch failed");
      });
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.type(box(), "And the rims");
    await user.click(editOf(CLAMP));
    await reword(user, REWORDED);

    await user.click(send());

    expect(await screen.findByText(UNREACHABLE)).toBeVisible();
    await waitFor(() => {
      expect(box()).toHaveValue(REWORDED);
    });
    expect(onThePage()).toEqual(WORDS);
    expect(pressed()).toEqual([CLAMP]);
    expect(saysEditing()).toBe(true);

    await user.click(screen.getByRole("button", { name: CANCEL }));

    expect(box()).toHaveValue("");
    expect(saysEditing()).toBe(false);
  });

  it("comes back as a question of its own where the conversation no longer has the one it edits", async () => {
    const without = [
      question("q8", "Which rims?"),
      answer("a8", "Of 28 inches.", "q8"),
    ];
    fakeApi()
      .on(
        CONVERSATION,
        () => json(200, saved(EXCHANGES)),
        () => json(200, saved(without)),
      )
      .on(TURNS, () => problem(404, GONE));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.click(editOf(CLAMP));
    await reword(user, REWORDED);

    await user.click(send());

    expect(await screen.findByText("Of 28 inches.")).toBeVisible();
    await waitFor(() => {
      expect(box()).toHaveValue(REWORDED);
    });
    expect(saysEditing()).toBe(false);
  });

  it("is told from a question of its own: one that comes back into a box emptied during an edit is no edit", async () => {
    const reading = later(() => json(200, saved(EXCHANGES)));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, saved(EXCHANGES)), reading.answer)
      .on(
        TURNS,
        () => problem(429, "Too many messages.", { retry_after: 40 }),
        () => streamed("answer.sse"),
      );
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await ask(user, REWORDED);
    // Refused, which is said once the conversation was read after it: until then the
    // question stands on the page.
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    await user.click(editOf(TUBE));
    await user.clear(box());
    expect(saysEditing()).toBe(true);

    reading.release();

    await waitFor(() => {
      expect(box()).toHaveValue(REWORDED);
    });
    expect(saysEditing()).toBe(false);
    await user.click(send());
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([
      asking(REWORDED, "a3"),
      asking(REWORDED, "a3"),
    ]);
  });

  it("leaves the words of a question that didn't arrive for Cancel, where an edit begun while it waited holds the box and kept nothing", async () => {
    const refusing = later(() =>
      problem(429, "Too many messages.", { retry_after: 40 }),
    );
    fakeApi()
      .on(CONVERSATION, () => json(200, saved(EXCHANGES)))
      .on(TURNS, refusing.answer);
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await ask(user, REWORDED);
    await user.click(editOf(TUBE));
    expect(box()).toHaveValue(TUBE);

    refusing.release();

    // The server kept nothing of the question, and the box isn't empty for it.
    await waitFor(() => {
      expect(onThePage()).toEqual(WORDS);
    });
    expect(box()).toHaveValue(TUBE);
    expect(pressed()).toEqual([TUBE]);

    await user.click(screen.getByRole("button", { name: CANCEL }));

    expect(box()).toHaveValue(REWORDED);
    expect(saysEditing()).toBe(false);
  });

  it("is the edit of the same question still where its own button was pressed, and the read that says it didn't arrive is made at a press on a version", async () => {
    const lost = (): Response => {
      throw new TypeError("fetch failed");
    };
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, saved(EXCHANGES)),
        // The read after the edit that got no answer: refused. One that found no server
        // the page would make again by itself, and no version could be pressed until then.
        () => problem(429, "Too many requests.", { retry_after: 40 }),
        // Asked at the press: the server has no such question.
        () => json(200, saved(EXCHANGES)),
      )
      .on(TURNS, lost, () => streamed("answer.sse"))
      .on(BRANCH, () => json(200, saved(EXCHANGES)));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.click(editOf(CLAMP));
    await reword(user, REWORDED);
    await user.click(send());
    await screen.findByText("Too many requests.");
    // The page is still to hear how the conversation stands. The edit is on it, the second
    // of two, and its own button puts its words back into the box.
    const previous = () =>
      within(screen.getByRole("group", { name: OF_A_QUESTION })).getByRole(
        "button",
        { name: "Previous version" },
      );
    await waitFor(() => {
      expect(previous()).toBeEnabled();
    });
    await user.click(editOf(REWORDED));
    expect(box()).toHaveValue(REWORDED);
    expect(pressed()).toEqual([REWORDED]);

    await user.click(previous());

    // The read made first has the question that was edited, and not the edit: in the draw
    // that shows so, the box's words are that question's edit again.
    await waitFor(() => {
      expect(onThePage()).toEqual(WORDS);
    });
    expect(box()).toHaveValue(REWORDED);
    expect(pressed()).toEqual([CLAMP]);
    expect(saysEditing()).toBe(true);

    await user.click(send());

    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([
      asking(REWORDED, "a2"),
      asking(REWORDED, "a2"),
    ]);
  });

  it.each(["Send", "Cancel"])(
    "is the edit of the same question still where its own button was pressed while it waited: at %s",
    async (then) => {
      const refusing = later(() =>
        problem(429, "Too many messages.", { retry_after: 40 }),
      );
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, saved(EXCHANGES)))
        .on(TURNS, refusing.answer, () => streamed("answer.sse"));
      const user = open(AT);
      await screen.findByText("Five newton metres.");
      await user.click(editOf(TUBE));
      await reword(user, REWORDED);
      await user.click(send());
      // Something written since, and then the button under the edit itself, on the page
      // since the press, while its request waits.
      await user.type(box(), "And the rims");
      await user.click(editOf(REWORDED));
      expect(box()).toHaveValue(REWORDED);
      expect(pressed()).toEqual([REWORDED]);

      refusing.release();

      // The server kept nothing of it: the question it was an edit of is back, and the
      // box's words are that one's edit, as they were when they were sent.
      await waitFor(() => {
        expect(onThePage()).toEqual(WORDS);
      });
      expect(box()).toHaveValue(REWORDED);
      expect(pressed()).toEqual([TUBE]);
      expect(saysEditing()).toBe(true);

      if (then === "Cancel") {
        // With what the box held when its button was pressed.
        await user.click(screen.getByRole("button", { name: CANCEL }));
        expect(box()).toHaveValue("And the rims");
        expect(saysEditing()).toBe(false);
        return;
      }
      await user.click(send());

      await screen.findByText(ECHO);
      expect(turnsAsked(api)).toEqual([
        asking(REWORDED, "a1"),
        asking(REWORDED, "a1"),
      ]);
    },
  );
});

describe("an edit whose question is no longer on the page is over", () => {
  /** The conversation as another version of its first question has it. */
  const other = saved([
    amongVersions(question("q0", "Which tire?"), ["q0", "q1"]),
    answer("a0", "One of 700 millimetres.", "q0"),
  ]);
  /** And of its last question. */
  const otherLast = saved([
    ...EXCHANGES.slice(0, 4),
    amongVersions(question("q4", "How tight?", "a2"), ["q3", "q4"]),
    answer("a4", "Hand tight.", "q4"),
  ]);

  it.each([
    {
      since: "another version of a question before it is shown",
      messages: withVersions(EXCHANGES, "q1", ["q0", "q1"]),
      way: "Previous version",
      shown: other,
      says: "One of 700 millimetres.",
      last: "a0",
      strict: false,
    },
    {
      since: "another version of it is shown, under React's StrictMode",
      messages: withVersions(EXCHANGES, "q3", ["q3", "q4"]),
      way: "Next version",
      shown: otherLast,
      says: "Hand tight.",
      last: "a4",
      strict: true,
    },
  ])(
    "once $since: the box keeps its words, which are a new question's",
    async ({ messages, way, shown, says, last, strict }) => {
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, saved(messages)))
        .on(BRANCH, () => json(200, shown))
        .on(TURNS, () => streamed("answer.sse"));
      const user = open(AT, { strict });
      await screen.findByText("Five newton metres.");
      await user.type(box(), "And the rims");
      await user.click(editOf(CLAMP));
      await reword(user, REWORDED);

      await user.click(screen.getByRole("button", { name: way }));

      expect(await screen.findByText(says)).toBeVisible();
      expect(box()).toHaveValue(REWORDED);
      expect(saysEditing()).toBe(false);
      expect(pressed()).toEqual([]);

      await user.click(send());
      await screen.findByText(ECHO);

      // After the last message, and in no question's place.
      expect(turnsAsked(api)).toEqual([asking(REWORDED, last)]);
      expect(onThePage()).toEqual([
        ...shown.messages.map((message) =>
          message.parts
            .map((part) => ("text" in part ? part.text : ""))
            .join(""),
        ),
        REWORDED,
        ECHO,
      ]);
      // What the box held before the edit was let go: nothing brings it back.
      await user.click(editOf(REWORDED));
      await user.click(screen.getByRole("button", { name: CANCEL }));
      expect(box()).toHaveValue("");
    },
  );

  it("goes on where another version is shown after it", async () => {
    const messages = withVersions(EXCHANGES, "a3", ["a3", "a4"]);
    const again = [
      ...EXCHANGES.slice(0, 5),
      amongVersions(answer("a4", "Hand tight.", "q3"), ["a3", "a4"]),
    ];
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, saved(messages)))
      .on(BRANCH, () => json(200, saved(again)))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText("Five newton metres.");
    await user.click(editOf(CLAMP));
    await reword(user, REWORDED);

    await user.click(screen.getByRole("button", { name: "Next version" }));

    expect(await screen.findByText("Hand tight.")).toBeVisible();
    expect(saysEditing()).toBe(true);
    expect(pressed()).toEqual([CLAMP]);
    await user.click(send());
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a2")]);
  });
});

// "Try again" makes a question the conversation's end again, and a try that writes nothing
// leaves it there (ADR 0092). Its answers are the server's still, and what the reader had
// read: a question sent then follows the newest of them.
describe("a question sent where the conversation ends with one that was answered before", () => {
  /** The conversation left at `CLAMP`, which has the answers `earlier`. */
  function leftOpen(earlier: string[]): Conversation {
    return answeredBefore(saved(EXCHANGES.slice(0, 5), stopped()), earlier);
  }

  it("follows the newest of its answers, which the server is asked to show first, and nothing changes before that", async () => {
    const both = ["a3", "a4"];
    const showing = later(() =>
      json(
        200,
        saved([
          ...EXCHANGES.slice(0, 5),
          amongVersions(answer("a4", "Hand tight.", "q3"), both),
        ]),
      ),
    );
    const answering = later(() => streamed("answer.sse"));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen(both)))
      .on(BRANCH, showing.answer)
      .on(TURNS, answering.answer);
    const user = open(AT);
    await screen.findByText(STOPPED);

    await ask(user, REWORDED);

    await waitFor(() => {
      expect(shownVersions(api)).toEqual([{ message_id: "a4" }]);
    });
    await afterAMoment();
    expect(onThePage()).toEqual(WORDS.slice(0, 5));
    expect(screen.getByText(STOPPED)).toBeVisible();
    expect(box()).toHaveValue(REWORDED);
    expect(api.to(TURNS)).toEqual([]);

    // Another Send, and a press on the way back, ask nothing meanwhile.
    await user.click(send());
    await user.click(screen.getByRole("button", { name: "Earlier answers" }));
    await afterAMoment();
    expect(shownVersions(api)).toHaveLength(1);
    // What the page shows at each of its changes from here on.
    const seen: string[][] = [];
    const watching = new MutationObserver(() => {
      seen.push(onThePage());
    });
    watching.observe(document.body, { childList: true, subtree: true });

    showing.release();

    const then = [...WORDS.slice(0, 5), "Hand tight.", REWORDED];
    await waitFor(() => {
      expect(onThePage()).toEqual(then);
    });
    watching.disconnect();
    // The answer and the question after it came in one task.
    expect(seen[0]).toEqual(then);
    expect(screen.getByText(WAITING)).toBeVisible();
    expect(screen.queryByText(STOPPED)).toBeNull();
    expect(box()).toHaveValue("");
    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a4")]);
    // The branch first, and then the turn; and the conversation is read for neither.
    expect(
      api.calls
        .filter(({ path }) => path.startsWith("/api/conversations/"))
        .map(({ method }) => method),
    ).toEqual(["GET", "PUT", "POST"]);
    // It takes no question's place.
    expect(screen.queryByRole("group", { name: OF_A_QUESTION })).toBeNull();

    answering.release();

    await screen.findByText(ECHO);
    expect(onThePage()).toEqual([...then, ECHO]);
    expect(api.to(TURNS)).toHaveLength(1);
    expect(shownVersions(api)).toHaveLength(1);
  });

  it("is sent also while a press that shows a version still waits, whose late answer changes nothing", async () => {
    const both = ["a3", "a4"];
    // Its first question has a version before it, to press for.
    const left = withVersions(EXCHANGES.slice(0, 5), "q1", ["q0", "q1"]);
    const other = later(() =>
      json(
        200,
        saved(
          [amongVersions(question("q0", "Which rim fits?"), ["q0", "q1"])],
          stopped(),
        ),
      ),
    );
    const showing = later(() =>
      json(
        200,
        saved([
          ...left,
          amongVersions(answer("a4", "Hand tight.", "q3"), both),
        ]),
      ),
    );
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(200, answeredBefore(saved(left, stopped()), both)),
      )
      .on(BRANCH, other.answer, showing.answer)
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText(STOPPED);
    await user.type(box(), REWORDED);
    await user.click(
      within(screen.getByRole("group", { name: OF_A_QUESTION })).getByRole(
        "button",
        { name: "Previous version" },
      ),
    );
    await waitFor(() => {
      expect(shownVersions(api)).toEqual([{ message_id: "q0" }]);
    });

    // What the reader did meanwhile wins: the question is sent from the conversation as
    // it stands on the page, after the newest answer of the question at its end.
    await user.click(send());

    const asked = [{ message_id: "q0" }, { message_id: "a4" }];
    await waitFor(() => {
      expect(shownVersions(api)).toEqual(asked);
    });

    // The press's answer comes first, and changes nothing: not what the page shows, nor
    // that the question still waits, so that another Send asks nothing more.
    other.release();

    await afterAMoment();
    expect(onThePage()).toEqual(WORDS.slice(0, 5));
    expect(box()).toHaveValue(REWORDED);
    await user.click(send());
    await afterAMoment();
    expect(shownVersions(api)).toEqual(asked);
    expect(api.to(TURNS)).toEqual([]);

    showing.release();

    await screen.findByText(ECHO);
    expect(shownVersions(api)).toEqual(asked);
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a4")]);
    expect(onThePage()).toEqual([
      ...WORDS.slice(0, 5),
      "Hand tight.",
      REWORDED,
      ECHO,
    ]);
    expect(box()).toHaveValue("");
  });

  it("leaves a later press's wait alone when the press it took the wait over from is answered at last", async () => {
    const both = ["a3", "a4"];
    const left = withVersions(EXCHANGES.slice(0, 5), "q1", ["q0", "q1"]);
    const other = () =>
      json(
        200,
        saved(
          [amongVersions(question("q0", "Which rim fits?"), ["q0", "q1"])],
          stopped(),
        ),
      );
    const first = later(other);
    const third = later(other);
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(200, answeredBefore(saved(left, stopped()), both)),
      )
      .on(
        BRANCH,
        first.answer,
        // The question's: the server can't show the answer, and nothing is sent.
        () => problem(503, "This can't be done right now. Try again."),
        third.answer,
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText(STOPPED);
    await user.type(box(), REWORDED);
    const previous = () =>
      within(screen.getByRole("group", { name: OF_A_QUESTION })).getByRole(
        "button",
        { name: "Previous version" },
      );
    await user.click(previous());
    await waitFor(() => {
      expect(shownVersions(api)).toHaveLength(1);
    });
    await user.click(send());
    await screen.findByText("This can't be done right now. Try again.");
    // Nothing waits any more, so a press asks again.
    await user.click(previous());
    await waitFor(() => {
      expect(shownVersions(api)).toHaveLength(3);
    });

    // The first press's answer, at last: it changes nothing, and the wait isn't its own
    // to let go of, so another press still asks nothing.
    first.release();

    await afterAMoment();
    await user.click(previous());
    await afterAMoment();
    expect(shownVersions(api)).toHaveLength(3);
    expect(onThePage()).toEqual(WORDS.slice(0, 5));
    expect(api.to(TURNS)).toEqual([]);

    third.release();

    expect(await screen.findByText("Which rim fits?")).toBeVisible();
  });

  it("follows that answer also where the branch that is shown for it goes on", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen(["a3"])))
      .on(BRANCH, () =>
        json(
          200,
          saved([
            ...EXCHANGES,
            question("q4", "And the stem?", "a3"),
            answer("a4", "Six.", "q4"),
          ]),
        ),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText(STOPPED);

    await ask(user, REWORDED);

    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a3")]);
    expect(onThePage()).toEqual([...WORDS, REWORDED, ECHO]);
  });

  it.each([
    {
      how: "no answer",
      fails: (): Response => {
        throw new TypeError("fetch failed");
      },
      says: UNREACHABLE,
    },
    {
      how: "a failure of the server's",
      fails: () => problem(503, "This can't be done right now. Try again."),
      says: "This can't be done right now. Try again.",
    },
    {
      how: "the session's end",
      fails: () => problem(401, "This needs a session."),
      says: "Your session has ended.",
    },
  ])(
    "isn't sent where the server can't show that answer, which is said, $how, and the box keeps its words",
    async ({ fails, says }) => {
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, leftOpen(["a3"])))
        .on(BRANCH, fails, () => json(200, saved(EXCHANGES)))
        .on(TURNS, () => streamed("answer.sse"));
      const user = open(AT);
      await screen.findByText(STOPPED);

      await ask(user, REWORDED);

      expect(await screen.findByText(says)).toBeVisible();
      await afterAMoment();
      expect(onThePage()).toEqual(WORDS.slice(0, 5));
      expect(box()).toHaveValue(REWORDED);
      expect(api.to(TURNS)).toEqual([]);
      expect(api.to(CONVERSATION)).toHaveLength(1);
      if (says === "Your session has ended.") {
        expect(send()).toBeDisabled();
        return;
      }

      // Sent again, it is asked for again.
      await user.click(send());

      await screen.findByText(ECHO);
      expect(turnsAsked(api)).toEqual([asking(REWORDED, "a3")]);
      expect(onThePage()).toEqual([...WORDS, REWORDED, ECHO]);
    },
  );

  it("isn't sent where that answer is gone: the conversation is read again and shown, with the problem", async () => {
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, leftOpen(["a3"])),
        () => json(200, saved(EXCHANGES.slice(0, 4))),
      )
      .on(BRANCH, () => problem(404, GONE));
    const user = open(AT);
    await screen.findByText(STOPPED);

    await ask(user, REWORDED);

    expect(await screen.findByText(GONE)).toBeVisible();
    expect(onThePage()).toEqual(WORDS.slice(0, 4));
    expect(box()).toHaveValue(REWORDED);
    expect(send()).toBeEnabled();
    expect(api.to(CONVERSATION)).toHaveLength(2);
    expect(api.to(TURNS)).toEqual([]);
  });

  it.each([
    {
      did: "asked again",
      acts: async (user: ReturnType<typeof open>) => {
        await user.click(screen.getByRole("button", { name: "Try again" }));
        await screen.findByText(ECHO);
      },
      box: REWORDED,
      left: [...WORDS.slice(0, 5), ECHO],
      asked: [{ answer_to: "q3", thinking: false }],
    },
    {
      did: "began to edit a question",
      acts: async (user: ReturnType<typeof open>) => {
        await user.click(editOf(TYRE));
      },
      box: TYRE,
      left: WORDS,
      asked: [],
    },
    {
      did: "emptied the box",
      acts: async (user: ReturnType<typeof open>) => {
        await user.clear(box());
      },
      box: "",
      left: WORDS,
      asked: [],
    },
  ])(
    "isn't sent where the reader $did meanwhile",
    async ({ acts, box: holds, left, asked }) => {
      const showing = later(() => json(200, saved(EXCHANGES)));
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, leftOpen(["a3"])))
        .on(BRANCH, showing.answer)
        .on(TURNS, () => streamed("answer.sse"));
      const user = open(AT);
      await screen.findByText(STOPPED);
      await ask(user, REWORDED);

      await acts(user);
      showing.release();
      await afterAMoment();

      expect(onThePage()).toEqual(left);
      expect(box()).toHaveValue(holds);
      expect(turnsAsked(api)).toEqual(asked);
    },
  );

  it("takes its place all the same as its edit, and no branch is asked for", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen(["a3"])))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText(STOPPED);
    await user.click(editOf(CLAMP));
    await reword(user, REWORDED);

    await user.click(send());

    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a2")]);
    expect(onThePage()).toEqual([...WORDS.slice(0, 4), REWORDED, ECHO]);
    expect(versionsSaid()).toBe("2 of 2");
  });

  it("takes its place where it has no answer, as the read says it, and no branch is asked for", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen([])))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText(STOPPED);

    await ask(user, REWORDED);

    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a2")]);
    expect(onThePage()).toEqual([...WORDS.slice(0, 4), REWORDED, ECHO]);
    expect(versionsSaid()).toBe("2 of 2");
  });
});

// A model that calls a tool and writes no word after it, or blank space alone, leaves an
// answer that is stored, and of which the page draws nothing. To a question that is sent it
// is as no answer: only an answer's words go back to a model.
describe("a question sent where the conversation ends with an answer that has nothing to read", () => {
  const KINDS: { of: string; parts: StoredMessage["parts"] }[] = [
    { of: "blank space alone", parts: [{ type: "text", text: "\n" }] },
    {
      of: "a tool's call alone",
      parts: [
        {
          type: "dynamic-tool",
          toolCallId: "call-0",
          toolName: "current_time",
          state: "output-available",
          input: {},
          output: { timezone: "UTC" },
        },
      ],
    },
  ];

  /** The conversation that ends with the answer `a4` to `CLAMP`, of these parts, one of
   * `versions`. */
  function endsWith(
    parts: StoredMessage["parts"],
    versions: string[],
  ): Conversation {
    return saved([
      ...EXCHANGES.slice(0, 5),
      amongVersions({ ...answer("a4", "", "q3"), parts }, versions),
    ]);
  }

  it.each(KINDS)(
    "of $of follows the other answer, which the server is asked to show first, and nothing is taken from the box before",
    async ({ parts }) => {
      const both = ["a3", "a4"];
      const showing = later(() =>
        json(200, saved(withVersions(EXCHANGES, "a3", both))),
      );
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, endsWith(parts, both)))
        .on(BRANCH, showing.answer)
        .on(TURNS, () => streamed("answer.sse"));
      const user = open(AT);
      await screen.findByText(NO_ANSWER);

      await ask(user, REWORDED);

      await waitFor(() => {
        expect(shownVersions(api)).toEqual([{ message_id: "a3" }]);
      });
      await afterAMoment();
      expect(onThePage()).toEqual(WORDS.slice(0, 5));
      expect(screen.getByText(NO_ANSWER)).toBeVisible();
      expect(box()).toHaveValue(REWORDED);
      expect(api.to(TURNS)).toEqual([]);

      showing.release();

      await screen.findByText(ECHO);
      expect(turnsAsked(api)).toEqual([asking(REWORDED, "a3")]);
      expect(shownVersions(api)).toHaveLength(1);
      expect(onThePage()).toEqual([...WORDS, REWORDED, ECHO]);
      expect(box()).toHaveValue("");
      // It takes no question's place, and the conversation is read for none of it.
      expect(screen.queryByRole("group", { name: OF_A_QUESTION })).toBeNull();
      expect(api.to(CONVERSATION)).toHaveLength(1);
    },
  );

  it.each(KINDS)(
    "of $of, its question's one answer, takes that question's place, as the second of two, and no branch is asked for",
    async ({ parts }) => {
      // No branch is set up: one asked for would fail the test.
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, endsWith(parts, ["a4"])))
        .on(TURNS, () => streamed("answer.sse"));
      const user = open(AT);
      await screen.findByText(NO_ANSWER);

      await ask(user, REWORDED);

      await screen.findByText(ECHO);
      expect(turnsAsked(api)).toEqual([asking(REWORDED, "a2")]);
      expect(onThePage()).toEqual([...WORDS.slice(0, 4), REWORDED, ECHO]);
      expect(versionsSaid()).toBe("2 of 2");
    },
  );

  it("follows the newest of several others, also one that is newer than the answer shown", async () => {
    const three = ["a3", "a4", "a5"];
    const [first] = KINDS;
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, endsWith(first?.parts ?? [], three)))
      .on(BRANCH, () =>
        json(
          200,
          saved([
            ...EXCHANGES.slice(0, 5),
            amongVersions(answer("a5", "Hand tight.", "q3"), three),
          ]),
        ),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(AT);
    await screen.findByText(NO_ANSWER);

    await ask(user, REWORDED);

    await screen.findByText(ECHO);
    expect(shownVersions(api)).toEqual([{ message_id: "a5" }]);
    expect(turnsAsked(api)).toEqual([asking(REWORDED, "a5")]);
    expect(onThePage()).toEqual([
      ...WORDS.slice(0, 5),
      "Hand tight.",
      REWORDED,
      ECHO,
    ]);
  });

  it("follows the answer from before a try that has just ended so, by its stream's word alone", async () => {
    const both = [RECORDED.answer, RECORDED.secondAnswer];
    const asked = question(RECORDED.question, CLAMP);
    const first = answer(
      RECORDED.answer,
      "Five newton metres.",
      RECORDED.question,
    );
    // The recorded second answer, of a model that wrote line breaks alone.
    const again = sentByHand(
      "again.sse",
      ["Echo: ", "\n"],
      ["Why ", "\n"],
      ["is ", "\n"],
      ["the ", "\n"],
      ["sky ", "\n"],
      ["blue?", "\n"],
    );
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, saved([asked, first])))
      .on(BRANCH, () => json(200, saved([asked, amongVersions(first, both)])))
      .on(TURNS, again.answer, () =>
        streamed("answer.sse", "01900000-0000-7000-8000-000000000005"),
      );
    const user = open(AT);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    again.end();
    await screen.findByText(NO_ANSWER);

    await ask(user, REWORDED);

    await screen.findByText(ECHO);
    expect(shownVersions(api)).toEqual([{ message_id: RECORDED.answer }]);
    expect(turnsAsked(api).at(-1)).toEqual(asking(REWORDED, RECORDED.answer));
    expect(onThePage()).toEqual([CLAMP, "Five newton metres.", REWORDED, ECHO]);
    expect(api.to(CONVERSATION)).toHaveLength(1);
  });

  it("asks for no other answer while the page last heard of the try as running: one whose reading broke off after its first piece, the read after it lost, may still be being written", async () => {
    const lost = (): Response => {
      throw new TypeError("fetch failed");
    };
    const asked = question(RECORDED.question, CLAMP);
    const first = answer(
      RECORDED.answer,
      "Five newton metres.",
      RECORDED.question,
    );
    // No branch is set up: one asked for would fail the test, and at the server it would
    // take the question, and the answer under way, off the branch that is shown.
    timersByHand();
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, saved([asked, first])),
        // The read after the try whose reading broke off: no answer. The page would make it
        // again a second later, which never passes here.
        lost,
      )
      .on(
        TURNS,
        // The try's first piece names the new answer as the second of the question's two,
        // and its turn as running: then the connection is gone.
        () => brokenAfter("again.sse", 1),
        () => streamed("answer.sse", "01900000-0000-7000-8000-000000000005"),
      );
    const user = open(AT);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(2);
    });
    await screen.findByText(KEEPS_TRYING);
    // Nothing is said of versions under an answer that may still be being written.
    expect(screen.queryByRole("group", { name: /^Versions of/ })).toBeNull();

    await ask(user, REWORDED);

    await screen.findByText(ECHO);
    // In its question's place, as before: the first question, which follows nothing.
    expect(shownVersions(api)).toEqual([]);
    expect(turnsAsked(api).at(-1)).toEqual(asking(REWORDED, null));
  });
});
