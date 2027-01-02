// The switch for the chat's tools, "Use tools" (ADR 0072), driven as a person would,
// against the fake API (tests/fake-api.ts): in the line under the box, while the model
// that answers can be asked for tools; this browser's, off at first; and what a question
// and "Try again" ask with it. While the conversation has documents, its questions' or
// the box's, it shows off, says why, and the page asks for no tools. Whether a
// conversation has documents is lib/chat/attached.test.ts's, as plain values; that the
// line stays one line, the switch beside the meter, is e2e/tools.spec.ts's, which has
// a layout.
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Conversation } from "@/lib/api/client";
import { LOOK_EVERY_MS } from "@/lib/chat/attached";
import {
  conversation,
  documentList,
  fakeApi,
  freeModel,
  json,
  later,
  model,
  models,
  question,
  streamed,
  uploaded,
} from "@/tests/fake-api";
import type { Call, FakeApi } from "@/tests/fake-api";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

import { NO_TOOLS_WITH_DOCUMENTS, TOOLS_HINT } from "./tools-switch";

const MODELS = "GET /api/models";
const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";
const DOCUMENTS = "GET /api/documents";
const UPLOAD = "POST /api/documents";
/** Where the switch is kept, in this browser. */
const KEPT = "actio.tools";
/** The id of a second answer, apart from the recorded streams' own. */
const SECOND_ANSWER = "01900000-0000-7000-8000-000000000004";
/** The document of a file attached in the box. */
const A = "01900000-0000-7000-8000-0000000000da";

/** The switch, once it is there. */
function toolsSwitch(): Promise<HTMLElement> {
  return screen.findByRole("checkbox", { name: "Use tools" });
}

/** The switch, there or not. */
function maybeSwitch(): HTMLElement | null {
  return screen.queryByRole("checkbox", { name: "Use tools" });
}

/** The label around the switch, whose `title` is its hint. */
function labelOf(control: HTMLElement): HTMLElement {
  const label = control.closest("label");
  if (label === null) {
    throw new Error("the switch has no label around it");
  }
  return label;
}

/** What each request for an answer asked of the chat's tools, in order: `true`, or
 * nothing at all where the request names no `tools`. */
function askedForTools(api: FakeApi): (boolean | "none")[] {
  return api.to(TURNS).map((call: Call) => {
    const body = call.body as Record<string, unknown>;
    return "tools" in body ? (body.tools as boolean) : "none";
  });
}

/** Press "Attach files", and choose `file` in the browser's chooser. */
async function attach(user: UserEvent, file: File): Promise<void> {
  await user.click(await screen.findByRole("button", { name: "Attach files" }));
  const form = screen.getByLabelText("Message").closest("form");
  const chooser = form?.querySelector<HTMLInputElement>('input[type="file"]');
  if (chooser === null || chooser === undefined) {
    throw new Error("no file chooser in the box's form");
  }
  await user.upload(chooser, file);
}

/** That the switch shows off for a conversation with documents: unchecked whatever is
 * kept, dimmed, in reach of the keyboard, and saying why. */
function offForDocuments(control: HTMLElement): void {
  expect(control).not.toBeChecked();
  expect(control).toHaveAttribute("aria-disabled", "true");
  // Never `disabled`: a screen reader's user lands on it, and hears why.
  expect(control).not.toBeDisabled();
  control.focus();
  expect(control).toHaveFocus();
  expect(control).toHaveAccessibleDescription(NO_TOOLS_WITH_DOCUMENTS);
  expect(labelOf(control)).toHaveAttribute("title", NO_TOOLS_WITH_DOCUMENTS);
  // Dimmed: the box, and its own two words, each by itself.
  expect(control).toHaveClass("opacity-50");
  expect(within(labelOf(control)).getByText("Use tools")).toHaveClass(
    "opacity-50",
  );
  // And in sight, after its own words: for sight alone, since its description says it, so
  // its name is the two words it always is. For reading, so not dimmed, and in nothing
  // that is: at half the line's colour they had 2.0 to 1 against the page. Whether the
  // line has room for them is the styles' to say: e2e/tools.spec.ts.
  expect(labelOf(control).textContent).toBe("Use tools · not with files");
  expect(control).toHaveAccessibleName("Use tools");
  const why = within(labelOf(control)).getByText("· not with files");
  for (
    let around: HTMLElement | null = why;
    around !== null && around !== labelOf(control).parentElement;
    around = around.parentElement
  ) {
    expect(around).not.toHaveClass("opacity-50");
  }
}

/** That the switch says nothing but its own words, as without documents. */
function saysItsNameAlone(control: HTMLElement): void {
  expect(labelOf(control).textContent).toBe("Use tools");
  expect(control).toHaveAccessibleName("Use tools");
}

function stored(name: string): Conversation {
  return JSON.parse(recorded(name)) as Conversation;
}

describe("the switch for the chat's tools", () => {
  it("is there once the models are read, for a model that can be asked for them, off at first, under the box and out of its row, with its hint", async () => {
    const listed = later(() => json(200, models()));
    fakeApi().on(MODELS, listed.answer);
    open();
    await screen.findByLabelText("Message");

    expect(maybeSwitch()).not.toBeInTheDocument();

    listed.release();

    const control = await toolsSwitch();
    expect(control).not.toBeChecked();
    expect(control).not.toHaveAttribute("aria-disabled");
    expect(control).not.toHaveAccessibleDescription();
    expect(labelOf(control)).toHaveAttribute("title", TOOLS_HINT);
    expect(control).not.toHaveClass("opacity-50");
    expect(within(labelOf(control)).getByText("Use tools")).not.toHaveClass(
      "opacity-50",
    );
    saysItsNameAlone(control);
    // In the line under the box, beside how full the model's window is: never in the
    // box's own row.
    const form = screen.getByLabelText("Message").closest("form");
    expect(form).not.toContainElement(control);
    expect(form?.nextElementSibling).toContainElement(control);
    expect(window.localStorage.getItem(KEPT)).toBeNull();
  });

  it("isn't there for a model that can't be asked for tools, and its question asks for none, whatever is kept", async () => {
    window.localStorage.setItem(KEPT, "on"); // from an earlier model
    const api = fakeApi()
      .on(MODELS, () => json(200, models({ tools: false })))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open();
    await screen.findByText(/^Answered by Qwen 3\.5 4B/);

    expect(maybeSwitch()).not.toBeInTheDocument();
    await ask(user, "What time is it in Tokyo?");
    await screen.findByText("Echo: Why is the sky blue?");

    expect(askedForTools(api)).toEqual(["none"]);
  });

  it("turned on, has a question and its other answer ask for tools, and turned off again, none, keeping each in this browser", async () => {
    const api = fakeApi().on(
      TURNS,
      () => streamed("no_words.sse"),
      () => streamed("answer.sse"),
      () => streamed("answer.sse", SECOND_ANSWER),
    );
    const user = open();
    const control = await toolsSwitch();

    await user.click(control);

    expect(control).toBeChecked();
    expect(window.localStorage.getItem(KEPT)).toBe("on");
    await ask(user, "What time is it in Tokyo?");
    // The model gave no answer: another is asked for as a new question would be.
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[1]?.body).toEqual({
      answer_to: (api.to(TURNS)[0]?.body as { message: { id: string } }).message
        .id,
      thinking: false,
      tools: true,
    });

    await user.click(control);

    expect(control).not.toBeChecked();
    expect(window.localStorage.getItem(KEPT)).toBe("off");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Send" })).toBeVisible();
    });
    await ask(user, "And in Istanbul?");
    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(3);
    });
    expect(askedForTools(api)).toEqual([true, true, "none"]);
  });

  it("is kept over a new visit, one for every conversation", async () => {
    fakeApi();
    const user = open();
    await user.click(await toolsSwitch());
    cleanup();
    fakeApi().on(CONVERSATION, () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Why is the sky blue?"),
        ]),
      ),
    );

    open(`/c/${RECORDED.conversation}`);

    expect(await toolsSwitch()).toBeChecked();
  });

  it("comes and goes with the model that answers, chosen in the picker, as it was left", async () => {
    window.localStorage.setItem(KEPT, "on");
    fakeApi().on(MODELS, () =>
      json(200, {
        default: "standard",
        models: [model(), freeModel({ tools: false })],
      }),
    );
    const user = open();
    expect(await toolsSwitch()).toBeChecked();

    await user.click(await screen.findByRole("button", { name: /^Model: / }));
    await user.click(screen.getByRole("menuitemradio", { name: "Local" }));

    await waitFor(() => {
      expect(maybeSwitch()).not.toBeInTheDocument();
    });

    await user.click(await screen.findByRole("button", { name: /^Model: / }));
    await user.click(
      screen.getByRole("menuitemradio", { name: "Qwen 3.5 4B" }),
    );

    expect(await toolsSwitch()).toBeChecked();
  });
});

describe("the switch for the chat's tools, in a conversation with documents", () => {
  it("shows off while the box holds a file, and a press changes nothing; then is as it was left once the file is taken off", async () => {
    window.localStorage.setItem(KEPT, "on");
    // A file longer than the API takes: never sent, and nothing to upload or delete.
    fakeApi().on(DOCUMENTS, () =>
      json(200, documentList([], { bytes_at_most: 10 })),
    );
    const user = open();
    const control = await toolsSwitch();
    expect(control).toBeChecked();

    await attach(
      user,
      new File(["x".repeat(11)], "big.md", { type: "text/markdown" }),
    );

    offForDocuments(control);
    await user.click(control);
    await user.keyboard(" ");
    expect(control).not.toBeChecked();
    expect(window.localStorage.getItem(KEPT)).toBe("on");

    await user.click(screen.getByRole("button", { name: "Remove big.md" }));

    expect(control).toBeChecked();
    expect(control).not.toHaveAttribute("aria-disabled");
    expect(control).not.toHaveAccessibleDescription();
    expect(labelOf(control)).toHaveAttribute("title", TOOLS_HINT);
    saysItsNameAlone(control);
  });

  it("keeps nothing of a press while the box holds a file, where it was never turned on: it is off once the file is taken off", async () => {
    // Nothing kept: a press that were kept would turn the switch on unseen, since it is
    // drawn off whatever is kept, and the next conversation would ask for tools.
    fakeApi().on(DOCUMENTS, () =>
      json(200, documentList([], { bytes_at_most: 10 })),
    );
    const user = open();
    const control = await toolsSwitch();
    await attach(
      user,
      new File(["x".repeat(11)], "big.md", { type: "text/markdown" }),
    );
    offForDocuments(control);

    await user.click(control);
    expect(window.localStorage.getItem(KEPT)).toBeNull();
    await user.keyboard(" ");
    expect(window.localStorage.getItem(KEPT)).toBeNull();
    expect(control).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "Remove big.md" }));

    expect(control).not.toHaveAttribute("aria-disabled");
    expect(control).not.toBeChecked();
    expect(window.localStorage.getItem(KEPT)).toBeNull();
  });

  it("has a question that brings a file ask for no tools, though the switch was on", async () => {
    window.localStorage.setItem(KEPT, "on");
    vi.useFakeTimers({
      toFake: ["setTimeout", "clearTimeout"],
      shouldAdvanceTime: true,
    });
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        () =>
          json(200, documentList([uploaded(A, "a.md", { state: "ready" })])),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open();
    await toolsSwitch();
    await attach(
      user,
      new File(["# Chain\n\nOil it every month.\n"], "a.md", {
        type: "text/markdown",
      }),
    );
    // The page looks at the documents every second while a file is read.
    await waitFor(() => {
      expect(api.to(UPLOAD)).toHaveLength(1);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LOOK_EVERY_MS);
    });
    await screen.findByText("Ready");
    offForDocuments(await toolsSwitch());

    await ask(user, "How often do I oil the chain?");

    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[0]?.body).toMatchObject({
      message: { documents: [A] },
    });
    expect(askedForTools(api)).toEqual(["none"]);
    // The question brought a document: the conversation has one from now on.
    offForDocuments(await toolsSwitch());
    expect(window.localStorage.getItem(KEPT)).toBe("on");
  });

  it("shows off in a stored conversation whose earlier question brought documents, and its next question asks for no tools", async () => {
    window.localStorage.setItem(KEPT, "on");
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, stored("with_documents.json")))
      .on(TURNS, () => streamed("answer.sse", SECOND_ANSWER));
    const user = open(`/c/${RECORDED.conversation}`);

    offForDocuments(await toolsSwitch());
    await user.click(await toolsSwitch());
    expect(window.localStorage.getItem(KEPT)).toBe("on");

    await ask(user, "And the saddle?");

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(askedForTools(api)).toEqual(["none"]);
  });
});
