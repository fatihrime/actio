// What the box of a conversation holds when the conversation leaves the page is in the box
// again when the conversation is next there (ADR 0095): its words, the edit of a question
// that was under way, and what had been taken off an earlier question's files. For the new
// chat, whatever id the page gave it, and for each stored conversation; in the page's
// memory, and in the tab's, so that it is there once the page was loaded again. With it, the
// wait of a refused question that is counted down (ADR 0021). And the files attached in it
// (ADR 0096), which are there while the page lives, and in the tab by their names alone: that
// they are rows of the box from its first draw, looked at once, that the page deletes them
// only where they are let go, and what a row says of one that is no longer attached. Driven
// as a person would, against the fake API (tests/fake-api.ts).
//
// Which drafts are kept, for how many conversations and for whose session, and what of the
// tab's copy is believed, is lib/chat/drafts.test.ts's. That the box has its height before
// the conversation is put at its reader's place, in a page that is laid out, is
// e2e/draft.spec.ts's.
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import type {
  Conversation,
  StoredMessage,
  UploadedDocument,
} from "@/lib/api/client";
import { LOOK_EVERY_MS } from "@/lib/chat/attached";
import {
  clockAt,
  MINUTE,
  SECOND,
  timersByHand,
  timersPass,
} from "@/tests/clock";
import {
  account,
  amongVersions,
  answer,
  conversation,
  documentList,
  fakeApi,
  json,
  later,
  listed,
  nothing,
  problem,
  question,
  refused,
  streamed,
  summary,
  turn,
  unanswered,
  uploaded,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { ask, windowIs } from "@/tests/open";
import { thePageBeforeIsGone } from "@/tests/page";
import { RECORDED } from "@/tests/recorded";

const SESSION = "POST /api/session/guest";
const LOG_IN = "POST /api/session";
const LOG_OUT = "DELETE /api/session";
const LIST = "GET /api/conversations";
const CONVERSATION = "GET /api/conversations/*";
const DELETE = "DELETE /api/conversations/*";
const TURNS = "POST /api/conversations/*/turns";
const WARM_UP = "POST /api/models/*/warm-up";
const DOCUMENTS = "GET /api/documents";
const UPLOAD = "POST /api/documents";
const DELETE_FILE = "DELETE /api/documents/*";

// Two stored conversations, by the names the list has for them.
const BIKES = RECORDED.conversation;
const BREAD = "01900000-0000-7000-8000-0000000000c2";

const EDIT = "Edit this question";
const CANCEL = "Cancel the edit";
/** What the box says while a question is being edited. */
const EDITING =
  "Editing your question. The earlier one is kept, with what followed it.";
const EDITED = "From the question you’re editing";
const UNANSWERED = "From your last question, which got no answer";
const EMPTY = "What would you like to know?";

/** What a question asks in these tests, and its recorded answer (`answer.sse`). */
const SKY = "Why is the sky blue?";
const ECHO = "Echo: Why is the sky blue?";

const TYRE = "Which tyre fits?";
const TUBE = "And which tube?";
const MANUAL = uploaded("d1", "manual.pdf", { state: "ready" });
const NOTES = uploaded("d2", "notes.md", { state: "ready" });

/** The documents of two files attached in the box, care.md and bell.md. */
const CARE = "01900000-0000-7000-8000-0000000000da";
const BELL = "01900000-0000-7000-8000-0000000000db";
/** What a row says of a file that wasn't uploaded before its conversation was left, of one
 * attached before the page was loaded again, and of one the server no longer has. */
const LEFT = "Not uploaded: you left before it was. Attach it again.";
const LOADED_AGAIN =
  "No longer attached: files aren’t kept when the page is loaded again. Attach it again.";
const GONE =
  "No longer kept: a file waits an hour for its question. Attach it again.";
/** Why Send waits for a file that will never be sent. */
const TAKE_IT_OFF = "Take off the file that can’t be sent.";

/** Two questions, each answered, the first of which brought two files. */
function bikes(): StoredMessage[] {
  return [
    withFiles(question("q1", TYRE)),
    answer("a1", "One of 28 inches.", "q1"),
    question("q2", TUBE, "a1"),
    answer("a2", "The same size.", "q2"),
  ];
}

function withFiles(asked: StoredMessage): StoredMessage {
  return {
    ...asked,
    metadata: { ...asked.metadata, documents: [MANUAL, NOTES] },
  };
}

const bread = conversation(BREAD, [
  question("q8", "Does it need yeast?"),
  answer("a8", "Not a sourdough.", "q8"),
]);

/** The fake API with the two conversations, listed: the one about bikes as `reads` say it,
 * one reading after another, the last of them from then on. */
function withTwo(...reads: Conversation[]): FakeApi {
  const all = reads.length === 0 ? [conversation(BIKES, bikes())] : reads;
  let read = 0;
  const api = fakeApi();
  return api
    .on(LIST, () =>
      json(
        200,
        listed(
          [summary(BIKES, "Bikes"), summary(BREAD, "Bread")].filter(
            ({ id }) => !api.to(DELETE).some((call) => call.path.endsWith(id)),
          ),
        ),
      ),
    )
    .on(CONVERSATION, (call) => {
      if (call.path.endsWith(BREAD)) {
        return json(200, bread);
      }
      const said = all[Math.min(read, all.length - 1)];
      read += 1;
      return json(200, said);
    });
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

/** The button under the question that says `words`. */
function editOf(words: string): HTMLElement {
  const at = screen
    .getAllByRole("article", { name: "You" })
    .findIndex((asked) => asked.textContent === words);
  const button = screen.getAllByRole("button", { name: EDIT })[at];
  if (button === undefined) {
    throw new Error(`no question on the page says "${words}"`);
  }
  return button;
}

/** Whether the box says that a question is being edited. */
function saysEditing(): boolean {
  return (
    screen.queryByRole("button", { name: CANCEL }) !== null &&
    screen.getByText(EDITING).closest("[hidden]") === null
  );
}

/** Each row of the box's files: its name and what it says. */
function rows(): string[][] {
  return within(screen.getByLabelText("Files attached"))
    .queryAllByRole("listitem", { hidden: true })
    .map((item) =>
      Array.from(item.querySelectorAll("p"), (line) => line.textContent),
    );
}

/** Go to the stored conversation the list calls `name`, and wait until `words` of it are
 * there. */
async function goTo(
  user: UserEvent,
  name: "Bikes" | "Bread",
  words = name === "Bikes" ? "The same size." : "Not a sourdough.",
): Promise<void> {
  await user.click(await screen.findByRole("link", { name }));
  await screen.findByText(words);
}

/** Go to a new chat. */
async function newChat(user: UserEvent): Promise<void> {
  await user.click(screen.getByRole("button", { name: "New chat" }));
  await screen.findByText(EMPTY);
}

/** Put `text` in the box in the place of what it holds, as a person does. */
async function reword(user: UserEvent, text: string): Promise<void> {
  await user.clear(box());
  await user.type(box(), text);
}

/** The turns the page asked for, each its request's body. */
function turnsAsked(api: FakeApi): unknown[] {
  return api.to(TURNS).map((call) => call.body);
}

/** The body of a request that asks `text` after the message `parent`, compared whole. */
function asking(
  text: string,
  parent: string | null,
  brings: { documents?: string[] } = {},
): unknown {
  return {
    message: {
      id: expect.any(String) as unknown,
      parts: [{ type: "text", text }],
      ...brings,
    },
    parent_id: parent,
    thinking: false,
  };
}

/** What the tab holds of the drafts, as text. */
function inTheTab(): string | null {
  return window.sessionStorage.getItem("actio.drafts");
}

/** The fake API of `withTwo`, which takes the files of `care.md` and `bell.md`, one after the
 * other, and says at every look, after the page's own read with the session, what `looks`
 * say, one after another, the last of them from then on. No delete of a file is set up: a
 * test in which the page makes one fails, unless it says what that is answered. */
function withFilesToo(...looks: UploadedDocument[][]): FakeApi {
  return withTwo()
    .on(
      UPLOAD,
      () => json(201, uploaded(CARE, "care.md")),
      () => json(201, uploaded(BELL, "bell.md")),
    )
    .on(
      DOCUMENTS,
      () => json(200, documentList()),
      ...looks.map((documents) => () => json(200, documentList(documents))),
    );
}

const READY = uploaded(CARE, "care.md", { state: "ready" });

/** Press "Attach files", and choose files of these names in the browser's chooser. */
async function attach(user: UserEvent, ...names: string[]): Promise<void> {
  await user.click(await screen.findByRole("button", { name: "Attach files" }));
  const chooser = box()
    .closest("form")
    ?.querySelector<HTMLInputElement>('input[type="file"]');
  if (chooser === null || chooser === undefined) {
    throw new Error("no file chooser in the box's form");
  }
  await user.upload(
    chooser,
    names.map((name) => new File(["Oil it."], name, { type: "text/markdown" })),
  );
}

/** Attach care.md, and wait until a look says that it is ready. The page's waits of a second
 * are the test's by then (`timersByHand`). */
async function attachCare(user: UserEvent): Promise<void> {
  await attach(user, "care.md");
  await waitFor(() => {
    expect(rows()).toEqual([["care.md", "Reading…"]]);
  });
  await timersPass(LOOK_EVERY_MS);
  await waitFor(() => {
    expect(rows()).toEqual([["care.md", "Ready"]]);
  });
}

/** The documents the page deleted, by their ids, each with whether its request was to
 * outlive the page. */
function deletedFiles(api: FakeApi): [string | undefined, boolean][] {
  return api
    .to(DELETE_FILE)
    .map(({ path, keepalive }) => [path.split("/").at(-1), keepalive]);
}

/** The switch for the chat's tools, under the box. */
function toolsSwitch(): HTMLElement {
  return screen.getByRole("checkbox", { name: "Use tools" });
}

/** What a screen reader is told of the box's files. */
function told(): string {
  return (
    within(box().closest("form") ?? document.body).getAllByRole("status")[0]
      ?.textContent ?? ""
  );
}

/** Open the app at `path` from modules loaded anew, as a page that was just loaded: what
 * the page keeps in its memory, and what it listens for as it is left, are this page's
 * own, and those of the page before it, or of an earlier test's, hear nothing more. */
async function open(path = "/", { strict = false } = {}): Promise<UserEvent> {
  thePageBeforeIsGone();
  vi.resetModules();
  const page = await import("@/tests/open");
  return page.open(path, { strict });
}

/** The page is left for good, and is told so. */
function leaveThePage(): void {
  act(() => {
    window.dispatchEvent(
      new PageTransitionEvent("pagehide", { persisted: false }),
    );
  });
}

/** Load the page again at `path`, in the same tab. The browser tells the one that was
 * there that it is left, unless `told` says otherwise. */
async function loadAgain(
  path: string,
  { told = true } = {},
): Promise<UserEvent> {
  if (told) {
    leaveThePage();
  }
  cleanup();
  return open(path);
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

describe("words typed in a new chat", () => {
  it.each<{ how: string; goes: (user: UserEvent) => Promise<void> }>([
    {
      how: "after a stored conversation, by “New chat”",
      goes: async (user) => {
        await goTo(user, "Bikes");
        // Its own box holds nothing of them.
        expect(box()).toHaveValue("");
        expect(send()).toBeDisabled();
        await newChat(user);
      },
    },
    {
      how: "after a stored conversation, by Back",
      goes: async (user) => {
        await goTo(user, "Bikes");
        expect(box()).toHaveValue("");
        window.history.back();
        await screen.findByText(EMPTY);
      },
    },
    {
      how: "after the account's place, by Back",
      goes: async (user) => {
        await user.click(
          await screen.findByRole("link", { name: /^Account: / }),
        );
        await screen.findByRole("button", { name: "Log out" });
        window.history.back();
        await screen.findByText(EMPTY);
      },
    },
    {
      how: "after “New chat” pressed there",
      goes: async (user) => {
        const before = box();
        await newChat(user);
        // The next new chat, and not the same one still.
        expect(box()).not.toBe(before);
      },
    },
  ])("are in its box again $how, and can be sent", async ({ goes }) => {
    const api = withTwo()
      .on(SESSION, () => json(200, account()))
      .on(TURNS, () => streamed("answer.sse"));
    const user = await open();
    await user.type(await screen.findByLabelText("Message"), ` ${SKY}`);

    await goes(user);

    expect(box()).toHaveValue(` ${SKY}`);
    expect(send()).toBeEnabled();
    await user.click(send());
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(SKY, null)]);
  });

  it("are gone from it once they were sent: the next new chat's box is empty", async () => {
    withTwo().on(TURNS, () => streamed("answer.sse"));
    const user = await open();
    await user.type(await screen.findByLabelText("Message"), SKY);
    await goTo(user, "Bikes");
    await newChat(user);
    expect(box()).toHaveValue(SKY);
    await user.click(send());
    await screen.findByText(ECHO);

    await newChat(user);

    expect(box()).toHaveValue("");
    expect(send()).toBeDisabled();
  });

  it("are the next new chat's where the question before them has no answer yet, by which the page would know that the server has the conversation", async () => {
    const answering = later(() => streamed("answer.sse"));
    withTwo().on(TURNS, answering.answer);
    const user = await open();
    await ask(user, SKY);
    await user.type(box(), "And at night?");

    await newChat(user);

    expect(box()).toHaveValue("And at night?");
    // The server's answer, which the page reads nothing of any more.
    answering.release();
    await afterAMoment();
  });
});

describe("words typed in a stored conversation", () => {
  it("are in its box again, each conversation's in its own, and the new chat's box holds none of them", async () => {
    withTwo();
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");
    await goTo(user, "Bread");
    expect(box()).toHaveValue("");
    await user.type(box(), "And the salt");

    await goTo(user, "Bikes");

    expect(box()).toHaveValue("And the rims");
    expect(send()).toBeEnabled();

    await newChat(user);

    expect(box()).toHaveValue("");

    window.history.back();
    await screen.findByText("The same size.");
    expect(box()).toHaveValue("And the rims");

    await goTo(user, "Bread");
    expect(box()).toHaveValue("And the salt");
  });

  it("are gone from it once they were sent", async () => {
    const after = [
      ...bikes(),
      question("q3", SKY, "a2"),
      answer("a3", ECHO, "q3"),
    ];
    withTwo(
      conversation(BIKES, bikes()),
      conversation(BIKES, bikes()),
      conversation(BIKES, after),
    ).on(TURNS, () => streamed("answer.sse"));
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), SKY);
    await goTo(user, "Bread");
    await goTo(user, "Bikes");
    expect(box()).toHaveValue(SKY);
    await user.click(send());
    await screen.findByText(ECHO);
    await goTo(user, "Bread");

    await goTo(user, "Bikes", ECHO);

    expect(box()).toHaveValue("");
    expect(send()).toBeDisabled();
  });

  it("are the conversation's own where it began on this page, by its first answer: it has them when it is opened from the list, and the new chat doesn't", async () => {
    const api = fakeApi();
    const itsId = () => api.to(TURNS)[0]?.path.split("/")[3] ?? "";
    api
      .on(TURNS, () => streamed("answer.sse"))
      .on(LIST, () =>
        json(
          200,
          listed(api.to(TURNS).length === 0 ? [] : [summary(itsId(), "Sky")]),
        ),
      )
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(itsId(), [
            question("q1", SKY),
            answer(RECORDED.answer, ECHO, "q1"),
          ]),
        ),
      );
    const user = await open();
    await ask(user, SKY);
    await screen.findByText(ECHO);
    await user.type(box(), "And at night?");

    await newChat(user);

    expect(box()).toHaveValue("");

    await user.click(await screen.findByRole("link", { name: "Sky" }));
    await screen.findByText(ECHO);

    expect(box()).toHaveValue("And at night?");
  });

  it.each<{
    how: string;
    asksAgain: (user: UserEvent) => Promise<void>;
    left: string[];
  }>([
    {
      how: "another answer to its first question is asked for",
      asksAgain: async (user) => {
        await user.click(
          await screen.findByRole("button", { name: "Try again" }),
        );
      },
      left: [SKY],
    },
    {
      how: "the edit of its first question is sent",
      asksAgain: async (user) => {
        await user.click(editOf(SKY));
        await reword(user, "Why is the sea blue?");
        await user.click(send());
      },
      left: ["Why is the sea blue?"],
    },
  ])(
    "are the conversation's own still where it began on this page and $how: no answer is on the page until the next one begins, and the server has the conversation all the same",
    async ({ asksAgain, left }) => {
      const api = fakeApi();
      const itsId = () => api.to(TURNS)[0]?.path.split("/")[3] ?? "";
      // The answer that is asked for then, which hasn't begun when the conversation is left.
      const next = later(() => streamed("again.sse"));
      api
        .on(TURNS, () => streamed("answer.sse"), next.answer)
        .on(LIST, () =>
          json(
            200,
            listed(api.to(TURNS).length === 0 ? [] : [summary(itsId(), "Sky")]),
          ),
        )
        .on(CONVERSATION, () =>
          json(
            200,
            conversation(itsId(), [
              question("q1", SKY),
              answer(RECORDED.answer, ECHO, "q1"),
            ]),
          ),
        );
      const user = await open();
      await ask(user, SKY);
      await screen.findByText(ECHO);
      await asksAgain(user);
      // The control: the one answer the conversation had is off the page.
      await waitFor(() => {
        expect(onThePage()).toEqual(left);
      });
      await user.type(box(), "And at night?");

      await newChat(user);

      expect(box()).toHaveValue("");

      await user.click(await screen.findByRole("link", { name: "Sky" }));
      await screen.findByText(ECHO);

      expect(box()).toHaveValue("And at night?");
      // The server's answer, which the page reads nothing of any more.
      next.release();
      await afterAMoment();
    },
  );

  it("are kept as the box holds them, also what the page hasn't heard of yet", async () => {
    withTwo();
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), "And");
    // The browser's own editing, which has told nobody yet, as in composer.test.tsx.
    Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value",
    )?.set?.call(box(), "And the rims");
    // By Back's own event, not by a press: the keyboard would leave the box for that, and
    // the browser would tell of the change.
    act(() => {
      window.history.pushState(null, "", `/c/${BREAD}`);
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await screen.findByText("Not a sourdough.");

    await goTo(user, "Bikes");

    expect(box()).toHaveValue("And the rims");
  });

  it("are let go where the box holds blank space alone when it is left next", async () => {
    withTwo();
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");
    await goTo(user, "Bread");
    await goTo(user, "Bikes");
    await reword(user, "  ");
    await goTo(user, "Bread");

    await goTo(user, "Bikes");

    expect(box()).toHaveValue("");
    leaveThePage();
    expect(inTheTab()).toBeNull();
  });

  it("come back without the keyboard, a word to a screen reader, or a request", async () => {
    const clock = clockAt();
    const api = withTwo();
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");
    await goTo(user, "Bread");
    // The page asks for the model at most once a minute: a change in the box would now.
    clock.advance(2 * MINUTE);
    const loads = api.to(WARM_UP).length;

    await goTo(user, "Bikes");
    await afterAMoment();

    expect(box()).toHaveValue("And the rims");
    // On the row that was pressed.
    expect(screen.getByRole("link", { name: "Bikes" })).toHaveFocus();
    expect(
      screen
        .queryAllByRole("status")
        .map((line) => line.textContent)
        .filter((said) => said !== ""),
    ).toEqual([]);
    expect(api.to(WARM_UP)).toHaveLength(loads);
    // The control: a key does.
    await user.type(box(), "?");
    expect(api.to(WARM_UP)).toHaveLength(loads + 1);
  });
});

describe("the edit of a question", () => {
  /** Edit the first question, with words in the box before that, a file of the question's
   * taken off, and other words in the place of the question's; then leave the
   * conversation, and come back to it. */
  async function editLeaveAndComeBack(user: UserEvent, words?: string) {
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");
    await user.click(editOf(TYRE));
    await user.click(screen.getByRole("button", { name: "Remove manual.pdf" }));
    await reword(user, SKY);
    await goTo(user, "Bread");
    expect(saysEditing()).toBe(false);
    expect(rows()).toEqual([]);
    await goTo(user, "Bikes", words);
  }

  it("is under way again, with its words, its line, its button pressed, and the file taken off still off, and is sent as the edit", async () => {
    const api = withTwo().on(TURNS, () => streamed("answer.sse"));
    const user = await open(`/c/${BIKES}`);

    await editLeaveAndComeBack(user);

    expect(box()).toHaveValue(SKY);
    expect(saysEditing()).toBe(true);
    expect(box()).toHaveAccessibleDescription(EDITING);
    expect(editOf(TYRE)).toHaveAttribute("aria-pressed", "true");
    expect(editOf(TUBE)).toHaveAttribute("aria-pressed", "false");
    expect(rows()).toEqual([["notes.md", EDITED]]);

    await user.click(send());
    await screen.findByText(ECHO);

    expect(turnsAsked(api)).toEqual([asking(SKY, null, { documents: ["d2"] })]);
    expect(onThePage()).toEqual([SKY, ECHO]);
    expect(saysEditing()).toBe(false);
  });

  it.each([
    {
      by: "Cancel",
      ends: (user: UserEvent) =>
        user.click(screen.getByRole("button", { name: CANCEL })),
    },
    {
      by: "Escape",
      ends: async (user: UserEvent) => {
        await user.click(box());
        await user.keyboard("{Escape}");
      },
    },
  ])(
    "gives the box back what it held before the edit, at $by, once it came back",
    async ({ ends }) => {
      withTwo();
      const user = await open(`/c/${BIKES}`);
      await editLeaveAndComeBack(user);

      await ends(user);

      expect(box()).toHaveValue("And the rims");
      expect(saysEditing()).toBe(false);
      expect(editOf(TYRE)).toHaveAttribute("aria-pressed", "false");
      expect(rows()).toEqual([]);
      // The next edit has every file again.
      await user.click(editOf(TYRE));
      expect(rows()).toEqual([
        ["manual.pdf", EDITED],
        ["notes.md", EDITED],
      ]);
    },
  );

  it("is over where the conversation no longer shows that question: its words are a new question's", async () => {
    // Another window shows another version of the question by then.
    const elsewhere = [
      amongVersions(question("q9", "Which tyre fits the Tern 3?"), [
        "q1",
        "q9",
      ]),
      answer("a9", "One of 20 inches.", "q9"),
    ];
    const api = withTwo(
      conversation(BIKES, bikes()),
      conversation(BIKES, elsewhere),
    ).on(TURNS, () => streamed("answer.sse"));
    const user = await open(`/c/${BIKES}`);

    await editLeaveAndComeBack(user, "One of 20 inches.");

    expect(box()).toHaveValue(SKY);
    expect(saysEditing()).toBe(false);
    expect(box()).not.toHaveAccessibleDescription();
    expect(rows()).toEqual([]);
    await user.click(send());
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(SKY, "a9")]);
  });
});

describe("a file taken off the last question, which got no answer", () => {
  it("is off again once the conversation was left, with nothing in the box", async () => {
    const unanswered = conversation(
      BIKES,
      [...bikes(), withFiles(question("q3", "And the hub?", "a2"))],
      turn({ status: "failed", error: "model_error" }),
    );
    const api = withTwo(unanswered).on(TURNS, () => streamed("answer.sse"));
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    expect(rows()).toEqual([
      ["manual.pdf", UNANSWERED],
      ["notes.md", UNANSWERED],
    ]);
    await user.click(screen.getByRole("button", { name: "Remove manual.pdf" }));
    await goTo(user, "Bread");

    await goTo(user, "Bikes");

    expect(rows()).toEqual([["notes.md", UNANSWERED]]);
    expect(box()).toHaveValue("");
    expect(send()).toBeDisabled();
    await ask(user, SKY);
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(SKY, "a2", { documents: ["d2"] })]);
  });
});

describe("a file attached in a box", () => {
  it.each<{
    how: string;
    at: string;
    goes: (user: UserEvent) => Promise<void>;
    parent: string | null;
  }>([
    {
      how: "a stored conversation, after another one",
      at: `/c/${BIKES}`,
      goes: async (user) => {
        await goTo(user, "Bread");
        // Its own box has none of them.
        expect(rows()).toEqual([]);
        await goTo(user, "Bikes");
      },
      parent: "a2",
    },
    {
      how: "the new chat, after a stored conversation, by “New chat”",
      at: "/",
      goes: async (user) => {
        await goTo(user, "Bikes");
        expect(rows()).toEqual([]);
        await newChat(user);
      },
      parent: null,
    },
    {
      how: "the new chat, after a stored conversation, by Back",
      at: "/",
      goes: async (user) => {
        await goTo(user, "Bikes");
        window.history.back();
        await screen.findByText(EMPTY);
      },
      parent: null,
    },
    {
      how: "the new chat, after “New chat” pressed there",
      at: "/",
      goes: async (user) => {
        const before = box();
        await newChat(user);
        expect(box()).not.toBe(before);
      },
      parent: null,
    },
    {
      how: "a stored conversation, after the account's place, by Back",
      at: `/c/${BIKES}`,
      goes: async (user) => {
        await user.click(
          await screen.findByRole("link", { name: /^Account: / }),
        );
        await screen.findByRole("button", { name: "Log out" });
        window.history.back();
        await screen.findByText("The same size.");
      },
      parent: "a2",
    },
  ])(
    "is in it again, ready, with its words, and is sent with them: $how. The page deletes nothing, and uploads nothing twice",
    async ({ at, goes, parent }) => {
      timersByHand();
      const api = withFilesToo([READY])
        .on(SESSION, () => json(200, account()))
        .on(TURNS, () => streamed("answer.sse"));
      const user = await open(at);
      await screen.findByText(at === "/" ? EMPTY : "The same size.");
      await attachCare(user);
      await user.type(box(), SKY);

      await goes(user);

      expect(rows()).toEqual([["care.md", "Ready"]]);
      expect(box()).toHaveValue(SKY);
      expect(send()).toBeEnabled();
      await user.click(send());
      await screen.findByText(ECHO);
      expect(turnsAsked(api)).toEqual([
        asking(SKY, parent, { documents: [CARE] }),
      ]);
      expect(rows()).toEqual([]);
      const under = screen.getAllByRole("list", {
        name: "Files with this question",
      });
      expect(under.at(-1)).toHaveTextContent("care.md");
      expect(api.to(UPLOAD)).toHaveLength(1);
    },
  );

  it("is gone from it once it was sent: the conversation's next coming has none", async () => {
    timersByHand();
    const api = withFilesToo([READY]).on(TURNS, () => streamed("answer.sse"));
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await attachCare(user);
    await goTo(user, "Bread");
    await goTo(user, "Bikes");
    expect(rows()).toEqual([["care.md", "Ready"]]);
    await ask(user, SKY);
    await screen.findByText(ECHO);
    // The page left for good right then, its conversation still on it: the file is its
    // question's, in no draft and in no box, and nothing deletes it. No delete is set up:
    // one made would fail the test.
    leaveThePage();
    await afterAMoment();
    expect(deletedFiles(api)).toEqual([]);
    await goTo(user, "Bread");

    await goTo(user, "Bikes");

    expect(rows()).toEqual([]);
    leaveThePage();
    await afterAMoment();
    // It is its question's, the server's.
    expect(deletedFiles(api)).toEqual([]);
    expect(turnsAsked(api)).toEqual([asking(SKY, "a2", { documents: [CARE] })]);
    expect(inTheTab()).toBeNull();
  });

  it("taken off once it came back is deleted, and is in the box no more", async () => {
    timersByHand();
    const api = withFilesToo([READY]).on(DELETE_FILE, () => nothing());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await attachCare(user);
    await goTo(user, "Bread");
    await goTo(user, "Bikes");
    expect(deletedFiles(api)).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Remove care.md" }));

    await waitFor(() => {
      expect(deletedFiles(api)).toEqual([[CARE, false]]);
    });
    await goTo(user, "Bread");
    await goTo(user, "Bikes");
    expect(rows()).toEqual([]);
  });

  it("goes with the page that is left for good, that of a conversation that is away and that of the one on the page, each once, by a request that outlives it", async () => {
    timersByHand();
    const api = withFilesToo(
      [READY],
      [READY, uploaded(BELL, "bell.md", { state: "ready" })],
    ).on(DELETE_FILE, () => nothing());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await attachCare(user);
    await goTo(user, "Bread");
    await attach(user, "bell.md");
    await waitFor(() => {
      expect(rows()).toEqual([["bell.md", "Reading…"]]);
    });

    leaveThePage();

    await waitFor(() => {
      expect(deletedFiles(api)).toEqual([
        [CARE, true],
        [BELL, true],
      ]);
    });
    await afterAMoment();
    expect(deletedFiles(api)).toHaveLength(2);
  });

  describe("when its conversation comes back", () => {
    /** Attach care.md in the stored conversation, whose looks say `looks` one after
     * another, the first of them that it is ready, and leave it for the other. */
    async function attachAndLeave(...looks: UploadedDocument[][]) {
      timersByHand();
      const api = withFilesToo([READY], ...looks);
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await attachCare(user);
      await goTo(user, "Bread");
      return { api, user };
    }

    it("is looked at as it comes, by one look, and no more where it is ready, and nothing is told of it", async () => {
      const { api, user } = await attachAndLeave();
      // Nothing is looked at for a conversation that is away.
      await timersPass(5 * LOOK_EVERY_MS);
      expect(api.to(DOCUMENTS)).toHaveLength(2);

      await goTo(user, "Bikes");

      // No wait of a second has passed: only the test moves those.
      await waitFor(() => {
        expect(api.to(DOCUMENTS)).toHaveLength(3);
      });
      await afterAMoment();
      await timersPass(5 * LOOK_EVERY_MS);
      expect(api.to(DOCUMENTS)).toHaveLength(3);
      expect(rows()).toEqual([["care.md", "Ready"]]);
      expect(told()).toBe("");
    });

    it("and the server no longer has it, its row says so, and a screen reader is told", async () => {
      const { user } = await attachAndLeave([]);

      await goTo(user, "Bikes");

      await waitFor(() => {
        expect(rows()).toEqual([["care.md", GONE]]);
      });
      expect(told()).toBe(`care.md can’t be sent. ${GONE}`);
      await user.type(box(), SKY);
      expect(send()).toBeDisabled();
      expect(send()).toHaveAttribute("title", TAKE_IT_OFF);
    });

    it("and the look gets no answer, it is looked at again a second later, until one does", async () => {
      timersByHand();
      const api = withTwo()
        .on(UPLOAD, () => json(201, uploaded(CARE, "care.md")))
        .on(
          DOCUMENTS,
          () => json(200, documentList()),
          () => json(200, documentList([READY])),
          (): Response => {
            throw new TypeError("Failed to fetch");
          },
          () => json(200, documentList()),
        );
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await attachCare(user);
      await goTo(user, "Bread");
      await goTo(user, "Bikes");
      await waitFor(() => {
        expect(api.to(DOCUMENTS)).toHaveLength(3);
      });
      await afterAMoment();
      expect(rows()).toEqual([["care.md", "Ready"]]);
      expect(api.to(DOCUMENTS)).toHaveLength(3);

      await timersPass(LOOK_EVERY_MS);

      await waitFor(() => {
        expect(rows()).toEqual([["care.md", GONE]]);
      });
      await timersPass(5 * LOOK_EVERY_MS);
      expect(api.to(DOCUMENTS)).toHaveLength(4);
    });

    it("and is read still, it is looked at every second from then on, until it is ready", async () => {
      timersByHand();
      const api = withFilesToo(
        [uploaded(CARE, "care.md", { state: "embedding" })],
        [READY],
      );
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await attach(user, "care.md");
      await waitFor(() => {
        expect(rows()).toEqual([["care.md", "Reading…"]]);
      });
      await goTo(user, "Bread");

      await goTo(user, "Bikes");

      await waitFor(() => {
        expect(api.to(DOCUMENTS)).toHaveLength(2);
      });
      await afterAMoment();
      expect(rows()).toEqual([["care.md", "Reading…"]]);

      await timersPass(LOOK_EVERY_MS);

      await waitFor(() => {
        expect(rows()).toEqual([["care.md", "Ready"]]);
      });
      expect(told()).toBe("care.md is ready.");
      await timersPass(5 * LOOK_EVERY_MS);
      expect(api.to(DOCUMENTS)).toHaveLength(3);
    });

    it("the first look then is said of one that was attached after many looks of its last coming", async () => {
      const reading = uploaded(CARE, "care.md");
      const { api, user } = await attachAfterFiveLooks(reading);
      await goTo(user, "Bread");

      await goTo(user, "Bikes");

      // The list then has neither.
      await waitFor(() => {
        expect(rows()).toEqual([
          ["care.md", GONE],
          ["bell.md", GONE],
        ]);
      });
      expect(api.to(DOCUMENTS)).toHaveLength(7);
    });

    /** Attach care.md, which is read through five looks, and then bell.md, which the next
     * look would be the first to be said of. */
    async function attachAfterFiveLooks(reading: UploadedDocument) {
      timersByHand();
      const api = withFilesToo(
        ...Array.from({ length: 5 }, () => [reading]),
        [],
      );
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await attach(user, "care.md");
      await waitFor(() => {
        expect(rows()).toEqual([["care.md", "Reading…"]]);
      });
      for (let looks = 1; looks <= 5; looks++) {
        await timersPass(LOOK_EVERY_MS);
        await waitFor(() => {
          expect(api.to(DOCUMENTS)).toHaveLength(1 + looks);
        });
        await afterAMoment();
      }
      await attach(user, "bell.md");
      await waitFor(() => {
        expect(rows()).toEqual([
          ["care.md", "Reading…"],
          ["bell.md", "Reading…"],
        ]);
      });
      return { api, user };
    }
  });

  it("that is being uploaded when the conversation is left, and one that waits for that, are given up, and their rows say so when it is next there, which nothing is asked for", async () => {
    const api = withTwo().on(UPLOAD, unanswered());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await attach(user, "care.md", "bell.md");
    expect(rows()).toEqual([
      ["care.md", "Uploading…"],
      ["bell.md", "Waiting to upload…"],
    ]);
    const reads = api.to(DOCUMENTS).length;

    await goTo(user, "Bread");
    expect(api.to(UPLOAD)[0]?.signal?.aborted).toBe(true);
    await goTo(user, "Bikes");
    await afterAMoment();

    expect(rows()).toEqual([
      ["care.md", LEFT],
      ["bell.md", LEFT],
    ]);
    expect(api.to(UPLOAD)).toHaveLength(1);
    expect(api.to(DOCUMENTS)).toHaveLength(reads);
    expect(told()).toBe("");
    await user.type(box(), "And the rims");
    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("title", TAKE_IT_OFF);

    // Taken off, nothing is asked: neither is a document.
    await user.click(screen.getByRole("button", { name: "Remove care.md" }));
    await user.click(screen.getByRole("button", { name: "Remove bell.md" }));

    expect(send()).toBeEnabled();
  });

  it("whose upload is answered after all once its conversation was left is deleted, and its row says that it wasn't uploaded", async () => {
    // An answer that came as the upload was given up: the request ignores its signal.
    const upload = later(() => json(201, uploaded(CARE, "care.md")));
    const api = withTwo()
      .on(UPLOAD, upload.answer)
      .on(DELETE_FILE, () => nothing());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await attach(user, "care.md");
    await goTo(user, "Bread");
    expect(deletedFiles(api)).toEqual([]);

    upload.release();

    await waitFor(() => {
      expect(deletedFiles(api)).toEqual([[CARE, false]]);
    });
    await goTo(user, "Bikes");
    expect(rows()).toEqual([["care.md", LEFT]]);
  });
});

describe("the first draw of a conversation whose box holds a draft", () => {
  /** From here on, what changes in the box's form, on the switch for tools under it, or on a
   * button that edits a question, once it is on the page: what a draw after the first one
   * drew otherwise, also where the two are made in one task. What comes onto the page as a
   * whole is no such change. */
  function changedLater(): () => string[] {
    const changed: string[] = [];
    const note = (changes: MutationRecord[]) => {
      for (const { type, target, attributeName } of changes) {
        const element =
          target instanceof Element ? target : target.parentElement;
        if (element?.closest("form, main label, main button[aria-pressed]")) {
          changed.push(
            `${type} ${attributeName ?? ""} of ${element.outerHTML.slice(0, 80)}`,
          );
        }
      }
    };
    const watching = new MutationObserver(note);
    watching.observe(document.body, {
      attributes: true,
      characterData: true,
      childList: true,
      subtree: true,
    });
    onTestFinished(() => {
      watching.disconnect();
    });
    return () => {
      note(watching.takeRecords());
      return changed;
    };
  }

  it("has all of it: Send can be pressed, and the edit's line, its button and its rows are there, the words put in before the conversation is brought to its end", async () => {
    withTwo();
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.click(editOf(TYRE));
    await user.click(screen.getByRole("button", { name: "Remove manual.pdf" }));
    await reword(user, SKY);
    await goTo(user, "Bread");
    const later = changedLater();
    const written = vi.spyOn(HTMLTextAreaElement.prototype, "value", "set");
    const scrolled = vi.spyOn(Element.prototype, "scrollTop", "set");

    await goTo(user, "Bikes");
    await afterAMoment();

    expect(box()).toHaveValue(SKY);
    expect(send()).toBeEnabled();
    expect(saysEditing()).toBe(true);
    expect(rows()).toEqual([["notes.md", EDITED]]);
    expect(later()).toEqual([]);
    // The page takes its reader to the conversation's end once, before the first paint: by
    // then the box is as high as its words make it.
    expect(written.mock.calls).toEqual([[SKY]]);
    expect(scrolled).toHaveBeenCalled();
    expect(written.mock.invocationCallOrder[0]).toBeLessThan(
      scrolled.mock.invocationCallOrder[0] ?? 0,
    );
    // The control: a draw that changes the form is noted.
    await user.click(screen.getByRole("button", { name: CANCEL }));
    expect(later()).not.toEqual([]);
  });

  it("has it for the new chat too, whose words were in another one's box until that very moment", async () => {
    withTwo();
    const user = await open();
    await user.type(await screen.findByLabelText("Message"), SKY);
    const before = box();
    const later = changedLater();

    await newChat(user);

    expect(box()).not.toBe(before);
    expect(box()).toHaveValue(SKY);
    expect(send()).toBeEnabled();
    expect(later()).toEqual([]);
  });

  it.each<{ of: string; at: string; goes: (user: UserEvent) => Promise<void> }>(
    [
      {
        of: "a stored conversation",
        at: `/c/${BIKES}`,
        goes: async (user) => {
          await goTo(user, "Bread");
          // The control: there it is on, as it is kept.
          expect(toolsSwitch()).toBeChecked();
          await goTo(user, "Bikes");
        },
      },
      {
        of: "the new chat, whose file was in another one's box until that very moment",
        at: "/",
        goes: newChat,
      },
    ],
  )(
    "has the rows of its files, and the switch for tools off for them: $of",
    async ({ at, goes }) => {
      window.localStorage.setItem("actio.tools", "on");
      timersByHand();
      // The look at the file as it comes, which is answered once the draws before it were
      // looked at.
      const look = later(() => json(200, documentList([READY])));
      const api = withFilesToo().on(
        DOCUMENTS,
        () => json(200, documentList()),
        () => json(200, documentList([READY])),
        look.answer,
      );
      const user = await open(at);
      await screen.findByText(at === "/" ? EMPTY : "The same size.");
      await attachCare(user);
      await user.type(box(), SKY);
      const before = box();
      const changes = changedLater();

      await goes(user);
      await waitFor(() => {
        expect(api.to(DOCUMENTS)).toHaveLength(3);
      });
      await afterAMoment();

      expect(box()).not.toBe(before);
      expect(rows()).toEqual([["care.md", "Ready"]]);
      expect(send()).toBeEnabled();
      expect(toolsSwitch()).not.toBeChecked();
      expect(changes()).toEqual([]);

      look.release();
      await afterAMoment();
      expect(rows()).toEqual([["care.md", "Ready"]]);
      expect(send()).toBeEnabled();
    },
  );
});

describe("under React's StrictMode, which runs the page's effects, undoes them and runs them again", () => {
  it("a draft is in the box once, and is kept again when its conversation leaves", async () => {
    withTwo();
    const user = await open(`/c/${BIKES}`, { strict: true });
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");
    await user.click(editOf(TYRE));
    await reword(user, SKY);
    await goTo(user, "Bread");

    for (let times = 0; times < 2; times++) {
      await goTo(user, "Bikes");
      expect(box()).toHaveValue(SKY);
      expect(send()).toBeEnabled();
      expect(saysEditing()).toBe(true);
      await goTo(user, "Bread");
      expect(box()).toHaveValue("");
    }

    await goTo(user, "Bikes");
    await user.click(screen.getByRole("button", { name: CANCEL }));
    expect(box()).toHaveValue("And the rims");
    await user.clear(box());
    await goTo(user, "Bread");
    await goTo(user, "Bikes");
    expect(box()).toHaveValue("");
  });

  it("a draft's file is in the box each time, none is deleted or uploaded twice, it is looked at once a coming, and another can be attached beside it", async () => {
    timersByHand();
    // No delete is set up: one made would fail the test.
    const api = withFilesToo([READY]);
    const user = await open(`/c/${BIKES}`, { strict: true });
    await screen.findByText("The same size.");
    await attachCare(user);
    const looks = api.to(DOCUMENTS).length;

    for (let times = 1; times <= 2; times++) {
      await goTo(user, "Bread");
      expect(rows()).toEqual([]);
      await goTo(user, "Bikes");
      expect(rows()).toEqual([["care.md", "Ready"]]);
      await waitFor(() => {
        expect(api.to(DOCUMENTS)).toHaveLength(looks + times);
      });
      await afterAMoment();
      expect(api.to(DOCUMENTS)).toHaveLength(looks + times);
    }

    expect(api.to(UPLOAD)).toHaveLength(1);
    await attach(user, "bell.md");
    await waitFor(() => {
      expect(rows()).toEqual([
        ["care.md", "Ready"],
        ["bell.md", "Reading…"],
      ]);
    });
    expect(api.to(UPLOAD)).toHaveLength(2);
    expect(api.to(DELETE_FILE)).toHaveLength(0);
  });
});

describe("when the page is loaded again in the same tab", () => {
  it("a new chat's words are there, and can be sent", async () => {
    const api = withTwo().on(TURNS, () => streamed("answer.sse"));
    const first = await open();
    // In the box as the page is left: kept by nothing before that.
    await first.type(await screen.findByLabelText("Message"), SKY);
    expect(inTheTab()).toBeNull();

    const user = await loadAgain("/");

    expect(await screen.findByLabelText("Message")).toHaveValue(SKY);
    expect(send()).toBeEnabled();
    await user.click(send());
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(SKY, null)]);
    // And they are in one place still: not in the next new chat.
    await newChat(user);
    expect(box()).toHaveValue("");
  });

  it("a stored conversation's edit is under way again, and the words of the conversations that weren't on the page are theirs", async () => {
    withTwo();
    const first = await open(`/c/${BREAD}`);
    await screen.findByText("Not a sourdough.");
    await first.type(box(), "And the salt");
    await goTo(first, "Bikes");
    await first.type(box(), "And the rims");
    await first.click(editOf(TYRE));
    await first.click(
      screen.getByRole("button", { name: "Remove manual.pdf" }),
    );
    await reword(first, SKY);

    const user = await loadAgain(`/c/${BIKES}`);

    await screen.findByText("The same size.");
    expect(box()).toHaveValue(SKY);
    expect(saysEditing()).toBe(true);
    expect(editOf(TYRE)).toHaveAttribute("aria-pressed", "true");
    expect(rows()).toEqual([["notes.md", EDITED]]);
    await user.click(screen.getByRole("button", { name: CANCEL }));
    expect(box()).toHaveValue("And the rims");

    await goTo(user, "Bread");

    expect(box()).toHaveValue("And the salt");
  });

  it("for another account, nothing of them is there", async () => {
    withTwo().on(
      SESSION,
      () => json(200, account()),
      () => json(200, account({ id: "01900000-0000-7000-8000-0000000000e3" })),
    );
    const first = await open();
    await first.type(await screen.findByLabelText("Message"), SKY);

    await loadAgain("/");

    expect(await screen.findByLabelText("Message")).toHaveValue("");
    expect(inTheTab()).toBeNull();
  });

  it("they are there where the browser only hid it, and told it of nothing after that", async () => {
    withTwo();
    const first = await open();
    await first.type(await screen.findByLabelText("Message"), SKY);
    windowIs("hidden");
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    windowIs("visible");

    await loadAgain("/", { told: false });

    expect(await screen.findByLabelText("Message")).toHaveValue(SKY);
  });

  it("a row says of each file that it is no longer attached, the page that was left deleted it, and once it is taken off the question can be sent", async () => {
    timersByHand();
    const api = withFilesToo([READY])
      .on(DELETE_FILE, () => nothing())
      .on(TURNS, () => streamed("answer.sse"));
    const first = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await attachCare(first);
    await first.type(box(), SKY);

    const user = await loadAgain(`/c/${BIKES}`);

    await screen.findByText("The same size.");
    expect(rows()).toEqual([["care.md", LOADED_AGAIN]]);
    expect(deletedFiles(api)).toEqual([[CARE, true]]);
    expect(inTheTab()).toContain("care.md");
    expect(inTheTab()).not.toContain(CARE);
    // The page's own two reads with the session, the first page's look, and no other.
    await afterAMoment();
    await timersPass(5 * LOOK_EVERY_MS);
    expect(api.to(DOCUMENTS)).toHaveLength(3);
    expect(box()).toHaveValue(SKY);
    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("title", TAKE_IT_OFF);

    await user.click(screen.getByRole("button", { name: "Remove care.md" }));

    expect(rows()).toEqual([]);
    expect(send()).toBeEnabled();
    await user.click(send());
    await screen.findByText(ECHO);
    expect(turnsAsked(api)).toEqual([asking(SKY, "a2")]);
    expect(deletedFiles(api)).toHaveLength(1);
  });
});

// The wait of a refused question that the page counts down goes with the question in the
// box, over a leave and a reload, by this browser's clock (ADR 0021, revision of
// 2026-12-30). What each notice says and does is refused-for-now.test.tsx's.
describe("the wait of a refused question, counted down above the box", () => {
  const FOR_NOW = "Qwen 3.5 4B can’t take this message right now.";
  const TOO_SOON = "Too many messages in a short time.";
  const KINDS = [
    {
      kind: "a refusal for now",
      refuses: () => refused("no_budget.json"),
      says: FOR_NOW,
    },
    {
      kind: "too many messages",
      refuses: () =>
        problem(429, `${TOO_SOON} Try again in 60 seconds.`, {
          limit: "turn_pace",
          retry_after: 60,
        }),
      says: TOO_SOON,
    },
  ];
  const [FIRST] = KINDS as [(typeof KINDS)[number]];

  /** Ask SKY where `at` leads, which is refused for a minute, by this test's clock. */
  async function refusedAt(
    at: string,
    { refuses, says }: Omit<(typeof KINDS)[number], "kind">,
    { strict = false } = {},
  ) {
    const clock = clockAt();
    const api = withTwo().on(TURNS, refuses, () => streamed("answer.sse"));
    if (at === "/") {
      // The server has no such conversation as the new chat, whose first question it
      // refused.
      api.on(CONVERSATION, (call) =>
        call.path.endsWith(BIKES)
          ? json(200, conversation(BIKES, bikes()))
          : problem(404, "No such conversation."),
      );
    }
    const user = await open(at, { strict });
    await screen.findByText(at === "/" ? EMPTY : "The same size.");
    await ask(user, SKY);
    expect(await screen.findByText(says)).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent(/^in 1 minute$/);
    return { api, clock, user };
  }

  /** That the refusal is said, with so much of its wait left, and the question in the
   * box. */
  function isSaid(words: string, left: RegExp): void {
    expect(screen.getAllByText(words)).toHaveLength(1);
    expect(screen.getByRole("timer")).toHaveTextContent(left);
    expect(box()).toHaveValue(SKY);
    expect(send()).toBeEnabled();
  }

  /** That no wait is said, and nothing in its place. */
  function noneIsSaid(): void {
    expect(screen.queryByRole("timer")).toBeNull();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
  }

  it.each(KINDS)(
    "is there again with a stored conversation's question, for what is left of it, and not in another conversation meanwhile: $kind",
    async (refusal) => {
      const { api, clock, user } = await refusedAt(`/c/${BIKES}`, refusal);

      await goTo(user, "Bread");
      noneIsSaid();
      clock.advance(20 * SECOND);
      await goTo(user, "Bikes");

      isSaid(refusal.says, /^in 40 seconds$/);
      // And counts on, and goes by itself.
      clock.advance(41 * SECOND);
      await waitFor(() => {
        noneIsSaid();
      });
      expect(box()).toHaveValue(SKY);
      expect(api.to(TURNS)).toHaveLength(1);
      await goTo(user, "Bread");
      await goTo(user, "Bikes");
      noneIsSaid();
      expect(box()).toHaveValue(SKY);
    },
  );

  it.each(KINDS)(
    "is there again with the new chat's question, whatever id the page gave that chat: $kind",
    async (refusal) => {
      const { clock, user } = await refusedAt("/", refusal);

      await goTo(user, "Bikes");
      noneIsSaid();
      clock.advance(20 * SECOND);
      await newChat(user);

      isSaid(refusal.says, /^in 40 seconds$/);

      // And by “New chat” pressed there, whose box is on the page until that moment.
      await newChat(user);

      isSaid(refusal.says, /^in 40 seconds$/);
    },
  );

  it.each(
    KINDS.flatMap((refusal) => [
      { ...refusal, where: "a stored conversation's", at: `/c/${BIKES}` },
      { ...refusal, where: "the new chat's", at: "/" },
    ]),
  )(
    "is there again once the page was loaded again in the same tab, for what is left of it: $kind, $where",
    async ({ at, ...refusal }) => {
      const { clock } = await refusedAt(at, refusal);
      clock.advance(20 * SECOND);

      const user = await loadAgain(at);

      await screen.findByText(at === "/" ? EMPTY : "The same size.");
      // The title of the model refused is there once the models are read.
      await screen.findByText(refusal.says);
      isSaid(refusal.says, /^in 40 seconds$/);
      await user.click(screen.getByRole("button", { name: "Dismiss" }));
      noneIsSaid();
      expect(box()).toHaveFocus();
    },
  );

  it("is there from the first draw of its conversation", async () => {
    const { user } = await refusedAt(`/c/${BIKES}`, FIRST);
    await goTo(user, "Bread");
    const seen: { timers: number; words: string }[] = [];
    const watching = new MutationObserver(() => {
      if (screen.queryByText("The same size.") !== null) {
        seen.push({
          timers: screen.queryAllByRole("timer").length,
          words: box().value,
        });
      }
    });
    watching.observe(document.body, { childList: true, subtree: true });
    onTestFinished(() => {
      watching.disconnect();
    });

    await goTo(user, "Bikes");
    await afterAMoment();

    expect(seen).not.toHaveLength(0);
    for (const change of seen) {
      expect(change).toEqual({ timers: 1, words: SKY });
    }
  });

  it.each<{ how: string; ends: (user: UserEvent) => Promise<void> }>([
    {
      how: "was dismissed",
      ends: (user) =>
        user.click(screen.getByRole("button", { name: "Dismiss" })),
    },
    {
      how: "went with a question sent, and other words are in the box since",
      ends: async (user) => {
        await user.click(send());
        await screen.findByText(ECHO);
        await user.type(box(), "And at night?");
      },
    },
  ])(
    "isn't kept once it $how: neither over a leave nor over a reload",
    async ({ ends }) => {
      const { user } = await refusedAt(`/c/${BIKES}`, FIRST);

      await ends(user);
      noneIsSaid();
      const words = box().value;
      expect(words).not.toBe("");
      await goTo(user, "Bread");
      await goTo(user, "Bikes");

      noneIsSaid();
      expect(box()).toHaveValue(words);
      await loadAgain(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      noneIsSaid();
      expect(box()).toHaveValue(words);
    },
  );

  it("isn't kept without a question in the box, which it is about", async () => {
    const { user } = await refusedAt(`/c/${BIKES}`, FIRST);

    await user.clear(box());
    await goTo(user, "Bread");
    await goTo(user, "Bikes");

    noneIsSaid();
    leaveThePage();
    expect(inTheTab()).toBeNull();
  });

  it("isn't said once it is over by the time its conversation comes back, whose question is there all the same", async () => {
    const { clock, user } = await refusedAt(`/c/${BIKES}`, FIRST);
    await goTo(user, "Bread");
    const said: boolean[] = [];
    const watching = new MutationObserver(() => {
      said.push(screen.queryByRole("timer") !== null);
    });
    watching.observe(document.body, { childList: true, subtree: true });
    onTestFinished(() => {
      watching.disconnect();
    });

    clock.advance(MINUTE);
    await goTo(user, "Bikes");

    expect(box()).toHaveValue(SKY);
    // Not for a moment either.
    expect(said).not.toHaveLength(0);
    expect(said).not.toContain(true);
    noneIsSaid();
  });

  it("is there once, under React's StrictMode too, each time its conversation comes", async () => {
    const { clock, user } = await refusedAt(`/c/${BIKES}`, FIRST, {
      strict: true,
    });

    for (const left of [/^in 50 seconds$/, /^in 40 seconds$/]) {
      await goTo(user, "Bread");
      noneIsSaid();
      clock.advance(10 * SECOND);
      await goTo(user, "Bikes");
      isSaid(FOR_NOW, left);
    }
  });
});

describe("when the session changes hands", () => {
  const HANDS: {
    how: string;
    before: () => Response;
    goes: (user: UserEvent) => Promise<void>;
  }[] = [
    {
      how: "by logging out",
      before: () => json(200, account()),
      goes: async (user) => {
        await user.click(
          await screen.findByRole("link", { name: /^Account: / }),
        );
        await user.click(
          await screen.findByRole("button", { name: "Log out" }),
        );
        await screen.findByRole("link", { name: "Log in" });
      },
    },
    {
      how: "by logging in",
      before: () => nobodysSession(),
      goes: async (user) => {
        await user.click(
          within(screen.getByRole("banner")).getByRole("link", {
            name: "Log in",
          }),
        );
        await user.type(
          await screen.findByLabelText("Email address"),
          "ada@example.com",
        );
        await user.type(
          screen.getByLabelText("Password", { exact: true }),
          "correct horse battery{Enter}",
        );
        await screen.findByRole("link", { name: "Account: ada@example.com" });
      },
    },
  ];

  it.each(HANDS)(
    "$how, no box has a file of before, and the page asks nothing about them",
    async ({ before, goes }) => {
      timersByHand();
      const api = withFilesToo([READY])
        .on(SESSION, before, () => nobodysSession())
        .on(LOG_OUT, () => nothing())
        .on(LOG_IN, () => json(200, account()));
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await attachCare(user);
      await newChat(user);

      await goes(user);

      await screen.findByText(EMPTY);
      expect(rows()).toEqual([]);
      await goTo(user, "Bikes");
      expect(rows()).toEqual([]);
      leaveThePage();
      await afterAMoment();
      expect(api.to(DELETE_FILE)).toHaveLength(0);
    },
  );

  it.each(HANDS)(
    "$how, no box holds a draft of before, and the tab has none",
    async ({ before, goes }) => {
      withTwo()
        .on(SESSION, before, () => nobodysSession())
        .on(LOG_OUT, () => nothing())
        .on(LOG_IN, () => json(200, account()));
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await user.type(box(), "And the rims");
      await newChat(user);
      await user.type(box(), SKY);
      // The page was left once, and the tab has them.
      leaveThePage();
      expect(inTheTab()).not.toBeNull();

      await goes(user);

      await screen.findByText(EMPTY);
      expect(box()).toHaveValue("");
      expect(inTheTab()).toBeNull();
      await goTo(user, "Bikes");
      expect(box()).toHaveValue("");
    },
  );
});

/** A guest's session, as the API starts one. */
function nobodysSession(): Response {
  return json(
    201,
    account({
      id: "01900000-0000-7000-8000-0000000000e1",
      is_guest: true,
      email: null,
    }),
  );
}

describe("when a conversation is deleted from the list", () => {
  /** Delete the conversation the list calls "Bikes", as a person does. */
  async function deleteBikes(user: UserEvent): Promise<void> {
    await user.click(screen.getByRole("button", { name: "Delete “Bikes”" }));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Bikes" })).toBeNull();
    });
  }

  it("that is on the page, what its box held goes with it: not in the new chat's box, nor in the tab", async () => {
    withTwo().on(DELETE, () => nothing());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");

    await deleteBikes(user);

    await screen.findByText(EMPTY);
    expect(box()).toHaveValue("");
    leaveThePage();
    expect(inTheTab()).toBeNull();
  });

  it("that isn't on the page, its draft goes, and the others stay", async () => {
    withTwo().on(DELETE, () => nothing());
    const user = await open(`/c/${BIKES}`);
    await screen.findByText("The same size.");
    await user.type(box(), "And the rims");
    await goTo(user, "Bread");
    await user.type(box(), "And the salt");
    await newChat(user);
    leaveThePage();
    expect(inTheTab()).toContain("And the rims");

    await deleteBikes(user);

    leaveThePage();
    expect(inTheTab()).not.toContain("And the rims");
    expect(inTheTab()).toContain("And the salt");
  });

  it.each<{ where: string; goes: (user: UserEvent) => Promise<void> }>([
    { where: "that is on the page", goes: () => Promise.resolve() },
    {
      where: "that isn't on the page",
      goes: async (user) => {
        await newChat(user);
      },
    },
  ])(
    "$where, the files of its draft are deleted, once, and the new chat's box has none",
    async ({ goes }) => {
      timersByHand();
      const api = withFilesToo([READY])
        .on(DELETE, () => nothing())
        .on(DELETE_FILE, () => nothing());
      const user = await open(`/c/${BIKES}`);
      await screen.findByText("The same size.");
      await attachCare(user);
      await goes(user);
      expect(deletedFiles(api)).toEqual([]);

      await deleteBikes(user);

      await screen.findByText(EMPTY);
      await waitFor(() => {
        expect(deletedFiles(api)).toEqual([[CARE, false]]);
      });
      expect(rows()).toEqual([]);
      leaveThePage();
      await afterAMoment();
      expect(deletedFiles(api)).toHaveLength(1);
      expect(inTheTab()).toBeNull();
    },
  );

  it("while its first question waits for its answer, what its box held goes with it all the same", async () => {
    const answering = later(() => streamed("answer.sse"));
    const api = withTwo();
    api
      .on(TURNS, answering.answer)
      .on(DELETE, () => nothing())
      // The list's second page has it, which is how the page comes to list a conversation
      // it doesn't know the server has.
      .on(LIST, (call) =>
        json(
          200,
          call.query.cursor === undefined
            ? listed([summary(BREAD, "Bread")], "more")
            : listed(
                api
                  .to(TURNS)
                  .map(({ path }) =>
                    summary(path.split("/")[3] ?? "", "Bikes"),
                  ),
              ),
        ),
      );
    const user = await open();
    await ask(user, SKY);
    await user.type(box(), "And at night?");
    await user.click(
      await screen.findByRole("button", { name: "Show older conversations" }),
    );
    await screen.findByRole("link", { name: "Bikes" });

    await deleteBikes(user);

    await waitFor(() => {
      expect(onThePage()).toEqual([]);
    });
    expect(box()).toHaveValue("");
    leaveThePage();
    expect(inTheTab()).toBeNull();
    // The server's answer, which the page reads nothing of any more.
    answering.release();
    await afterAMoment();
  });
});
