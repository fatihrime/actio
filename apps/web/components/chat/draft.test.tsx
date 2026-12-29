// What the box of a conversation holds when the conversation leaves the page is in the box
// again when the conversation is next there (ADR 0095): its words, the edit of a question
// that was under way, and what had been taken off an earlier question's files. For the new
// chat, whatever id the page gave it, and for each stored conversation; in the page's
// memory, and in the tab's, so that it is there once the page was loaded again. Driven as a
// person would, against the fake API (tests/fake-api.ts).
//
// Which drafts are kept, for how many conversations and for whose session, and what of the
// tab's copy is believed, is lib/chat/drafts.test.ts's. That the box has its height before
// the conversation is put at its reader's place, in a page that is laid out, is
// e2e/draft.spec.ts's.
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import type { Conversation, StoredMessage } from "@/lib/api/client";
import { clockAt, MINUTE } from "@/tests/clock";
import {
  account,
  amongVersions,
  answer,
  conversation,
  fakeApi,
  json,
  later,
  listed,
  nothing,
  question,
  streamed,
  summary,
  turn,
  uploaded,
} from "@/tests/fake-api";
import type { FakeApi } from "@/tests/fake-api";
import { ask, windowIs } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

const SESSION = "POST /api/session/guest";
const LOG_IN = "POST /api/session";
const LOG_OUT = "DELETE /api/session";
const LIST = "GET /api/conversations";
const CONVERSATION = "GET /api/conversations/*";
const DELETE = "DELETE /api/conversations/*";
const TURNS = "POST /api/conversations/*/turns";
const WARM_UP = "POST /api/models/*/warm-up";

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

/** Open the app at `path` from modules loaded anew, as a page that was just loaded: what
 * the page keeps in its memory, and what it listens for as it is left, are this page's
 * own, and not those of a page of an earlier test. */
async function open(path = "/", { strict = false } = {}): Promise<UserEvent> {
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

describe("the first draw of a conversation whose box holds a draft", () => {
  /** From here on, what changes in the box's form, or on a button that edits a question,
   * once it is on the page: what a draw after the first one drew otherwise, also where the
   * two are made in one task. What comes onto the page as a whole is no such change. */
  function changedLater(): () => string[] {
    const changed: string[] = [];
    const note = (changes: MutationRecord[]) => {
      for (const { type, target, attributeName } of changes) {
        const element =
          target instanceof Element ? target : target.parentElement;
        if (element?.closest("form, main button[aria-pressed]")) {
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
});

describe("when the session changes hands", () => {
  it.each<{
    how: string;
    before: () => Response;
    goes: (user: UserEvent) => Promise<void>;
  }>([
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
  ])(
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
