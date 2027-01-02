// Files attached to a question in its box (ADR 0061), driven as a person would, against
// the fake API (tests/fake-api.ts): chosen in the browser's own chooser, uploaded one at
// a time, read by the server, which the page looks at every second, sent with their
// question, and deleted by the page when they won't be. What each row says, as plain
// values, is lib/chat/attached.test.ts's, and that they are in the box again when their
// conversation is (ADR 0096), draft.test.tsx's. Then, once the question is sent, its files
// under it, and the documents a question names again in the place of one that got no
// answer (ADR 0062), and of one that it edits (ADR 0093), which are rows of the box until
// it is sent (ADR 0094): whose they are and when they are shown, what is taken off them,
// and that the page deletes none.
//
// No test here can read a file's bytes from a request: a `File` of the simulated page
// reaches Node's `Request` as the 13 bytes "[object File]", its headers as they were
// written. That a file's bytes arrive is e2e/attach.spec.ts's.
import { act, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import type {
  Conversation,
  StoredMessage,
  Turn,
  UploadedDocument,
} from "@/lib/api/client";
import { LOOK_EVERY_MS } from "@/lib/chat/attached";
import { KEEPS_TRYING, NOT_KEPT } from "@/lib/chat/outcomes";
import { GIVEN_UP_AFTER_MS } from "@/lib/chat/turns";
import { SECOND } from "@/tests/clock";
import {
  amongVersions,
  answer,
  answeredBefore,
  conversation,
  documentList,
  fakeApi,
  heldAfter,
  json,
  later,
  models,
  nothing,
  problem,
  question,
  sentByHand,
  streamed,
  turn,
  unanswered,
  uploaded,
} from "@/tests/fake-api";
import type { Answer, Call, FakeApi } from "@/tests/fake-api";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const DOCUMENTS = "GET /api/documents";
const UPLOAD = "POST /api/documents";
const DELETE = "DELETE /api/documents/*";
const TURNS = "POST /api/conversations/*/turns";
const CANCEL = "POST /api/conversations/*/turns/*/cancel";
const CONVERSATION = "GET /api/conversations/*";
const MODELS = "GET /api/models";

// The documents of a.md and b.md: none of the recorded conversation's, which a question
// that takes the place of its question names again (`RECORDED.manual`, `.notes`).
const A = "01900000-0000-7000-8000-0000000000da";
const B = "01900000-0000-7000-8000-0000000000db";
const QUESTION = "How often do I oil the chain?";
/** What the API refuses a question with that was sent too soon, and what the page says of it
 * first, once the conversation was read after it. */
const TOO_MANY = "Too many messages in a short time. Try again in 40 seconds.";
const TOO_SOON = "Too many messages in a short time.";
const NOT_A_KIND =
  "Actio reads PDF, Word (.docx), Markdown and plain text files. This file is none of these.";
const NEEDS_A_SESSION =
  "This needs a session. Start one with POST /api/session/guest.";
const GONE =
  "No longer kept: a file waits an hour for its question. Attach it again.";
const STOPPED = "This answer was stopped before it was finished.";
const TEN_AT_MOST = "A question brings 10 files at the most: take some off.";

/** What a row says of a document of the question that is being edited, and of one of the
 * conversation's last question, which got no answer. */
const EDITED = "From the question you’re editing";
const UNANSWERED = "From your last question, which got no answer";

/** From now on, the page's timers are the test's to move (`setTimeout` and
 * `clearTimeout`): the looks every second, while a file is read, are planned by them.
 * Before the page is opened. They go on with the time that passes too, unlike those of
 * tests/clock.ts: much less than a second of it passes between two moves. */
function timersMovedByTheTest(): void {
  vi.useFakeTimers({
    toFake: ["setTimeout", "clearTimeout"],
    shouldAdvanceTime: true,
  });
}

/** Move the page's timers past the next look, and give the page what it brings. */
async function pastTheNextLook(): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(LOOK_EVERY_MS);
  });
}

/** Let the page have the answers already given: a request it was about to make is
 * made by then. */
async function settled(): Promise<void> {
  await act(async () => {
    await new Promise((done) => {
      setTimeout(done, 0);
    });
  });
}

/** The page is left for good, and is told so. */
function leaveThePage(): void {
  act(() => {
    window.dispatchEvent(
      new PageTransitionEvent("pagehide", { persisted: false }),
    );
  });
}

/** What `GET /api/documents` answers: none kept when the session's page first reads
 * them, and then, at every look, `documents`. */
function looksSay(...documents: UploadedDocument[]) {
  return [
    () => json(200, documentList()),
    () => json(200, documentList(documents)),
  ] as const;
}

function file(name: string, text = "# Chain\n\nOil it every month.\n"): File {
  return new File([text], name, { type: "text/markdown" });
}

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

function send(): HTMLElement {
  return screen.getByRole("button", { name: "Send" });
}

function form(): HTMLElement {
  const found = box().closest("form");
  if (found === null) {
    throw new Error("the box is in no form");
  }
  return found;
}

/** Press "Attach files", and choose `files` in the browser's chooser: the chooser's
 * own input, which no person sees, as the browser fills it. */
async function attach(user: UserEvent, ...files: File[]): Promise<void> {
  await user.click(await screen.findByRole("button", { name: "Attach files" }));
  const chooser = form().querySelector<HTMLInputElement>('input[type="file"]');
  if (chooser === null) {
    throw new Error("no file chooser in the box's form");
  }
  await user.upload(chooser, files);
}

/** Each row of the files attached, from the top: its name and what it says. None
 * where the list is hidden, with no row, which a screen reader isn't told of, and
 * which has no name to be found by but its label. */
function rows(): string[][] {
  const list = screen.getByLabelText("Files attached");
  return within(list)
    .queryAllByRole("listitem", { hidden: true })
    .map((item) =>
      Array.from(item.querySelectorAll("p"), (line) => line.textContent),
    );
}

/** What the box's two status lines tell a screen reader: of the files attached, and of
 * those that come along from the question whose place this one takes. */
function lines(): string[] {
  return within(form())
    .getAllByRole("status")
    .map((line) => line.textContent);
}

/** What the first of them says, of the files attached. */
function told(): string | undefined {
  return lines()[0];
}

/** What `look` finds at each change of the page from here on, until it is stopped, or the
 * test is over. A change is what one draw of the page changed: the browser tells of it
 * right after that draw. Of draws that are made in one task it tells once, after the last
 * of them: what is there between two of those, `putInTheBox` finds. */
function atEachChange<Found>(look: () => Found): {
  seen: Found[];
  stop: () => void;
} {
  const seen: Found[] = [];
  const watching = new MutationObserver(() => {
    seen.push(look());
  });
  watching.observe(document.body, {
    attributes: true,
    characterData: true,
    childList: true,
    subtree: true,
  });
  const stop = () => {
    watching.disconnect();
  };
  onTestFinished(stop);
  return { seen, stop };
}

/** Every text that is put into the box's form from here on, a row's or a status line's,
 * until the test is over: also one that is gone again before the browser tells of it, as
 * between two draws of one task. */
function putInTheBox(): string[] {
  const put: string[] = [];
  const watching = new MutationObserver((changes) => {
    for (const change of changes) {
      put.push(
        ...Array.from(change.addedNodes, (added) => added.textContent ?? ""),
        change.oldValue ?? "",
        change.type === "characterData"
          ? (change.target.textContent ?? "")
          : "",
      );
    }
  });
  watching.observe(form(), {
    characterData: true,
    characterDataOldValue: true,
    childList: true,
    subtree: true,
  });
  onTestFinished(() => {
    watching.disconnect();
  });
  return put;
}

/** What every status on the page says, those that say anything. */
function spoken(): string[] {
  return screen
    .queryAllByRole("status")
    .map((line) => line.textContent)
    .filter((words) => words !== "");
}

/** The name each upload sent, in its header, as it sent it. */
function named(api: FakeApi): (string | null)[] {
  return api.to(UPLOAD).map((call) => call.headers.get("Document-Name"));
}

/** The documents the page deleted, by their ids, in order. */
function deleted(api: FakeApi): (string | undefined)[] {
  return api.to(DELETE).map((call) => call.path.split("/").at(-1));
}

describe("the control that attaches files", () => {
  it("is in its place in the row from the box's first render, beside Send, unseen and out of reach until the documents are read", async () => {
    const read = later(() => json(200, documentList()));
    fakeApi().on(DOCUMENTS, read.answer);
    open();
    await screen.findByText(/^Answered by Qwen 3\.5 4B/);

    // Found by its label alone: a screen reader isn't told of it.
    const control = screen.getByLabelText("Attach files");
    expect(
      screen.queryByRole("button", { name: "Attach files" }),
    ).not.toBeInTheDocument();
    expect(control).toBeDisabled();
    expect(control).toHaveClass("invisible");
    // In one group with Send, right before it, at the row's end.
    const group = send().parentElement;
    expect(group).not.toBeNull();
    expect(
      within(group ?? document.body).getAllByRole("button", { hidden: true }),
    ).toEqual([control, send()]);

    read.release();

    expect(await screen.findByRole("button", { name: "Attach files" })).toBe(
      control,
    );
    expect(control).toBeEnabled();
    expect(control).not.toHaveClass("invisible");
  });

  it("stays unseen and out of reach where the plan keeps no documents", async () => {
    // The documents are read before the models, which the page then shows.
    const listed = later(() => json(200, models()));
    const api = fakeApi()
      .on(DOCUMENTS, () => json(200, documentList([], { at_most: 0 })))
      .on(MODELS, listed.answer);
    open();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(1);
    });
    listed.release();
    await screen.findByText(/^Answered by Qwen 3\.5 4B/);

    expect(
      screen.queryByRole("button", { name: "Attach files" }),
    ).not.toBeInTheDocument();
    const control = screen.getByLabelText("Attach files");
    expect(control).toBeDisabled();
    expect(control).toHaveClass("invisible");
  });
});

describe("a file chosen", () => {
  it("is uploaded at once, its name in a header as encodeURIComponent writes it, and its row says what becomes of it", async () => {
    const name = "Velora Tern %20 İzmir.md";
    const upload = later(() => json(201, uploaded(A, name)));
    const api = fakeApi()
      .on(UPLOAD, upload.answer)
      .on(DOCUMENTS, ...looksSay(uploaded(A, name)))
      .on(DELETE, () => nothing());
    const user = open();

    await attach(user, file(name));

    expect(rows()).toEqual([[name, "Uploading…"]]);
    expect(api.to(UPLOAD)).toHaveLength(1);
    const [call] = api.to(UPLOAD);
    expect(call?.headers.get("Document-Name")).toBe(
      "Velora%20Tern%20%2520%20%C4%B0zmir.md",
    );
    expect(call?.headers.get("Content-Type")).toBe("application/octet-stream");
    // Cut by the styles where it is long, and whole in its title.
    expect(
      within(screen.getByRole("list", { name: "Files attached" })).getByText(
        name,
      ),
    ).toHaveAttribute("title", name);

    upload.release();

    await waitFor(() => {
      expect(rows()).toEqual([[name, "Reading…"]]);
    });
  });

  it.each([
    ["was answered", () => json(201, uploaded(A, "a.md"))],
    ["was refused", () => problem(415, NOT_A_KIND)],
    [
      "got no answer",
      (): Response => {
        throw new TypeError("Failed to fetch");
      },
    ],
  ])(
    "is uploaded one at a time, in the order chosen: the second once the first %s",
    async (_, first) => {
      const held = later(first);
      const api = fakeApi()
        .on(UPLOAD, held.answer, () => json(201, uploaded(B, "b.md")))
        .on(DOCUMENTS, ...looksSay(uploaded(B, "b.md"), uploaded(A, "a.md")))
        .on(DELETE, () => nothing());
      const user = open();

      await attach(user, file("a.md"), file("b.md"));

      expect(rows()).toEqual([
        ["a.md", "Uploading…"],
        ["b.md", "Waiting to upload…"],
      ]);
      await settled();
      expect(named(api)).toEqual(["a.md"]);

      held.release();

      await waitFor(() => {
        expect(rows()[1]).toEqual(["b.md", "Reading…"]);
      });
      expect(named(api)).toEqual(["a.md", "b.md"]);
    },
  );

  it("longer than the API takes is never sent, and its row says how long a file may be, by the documents' read", async () => {
    // No upload is set up: one made would fail the test.
    fakeApi().on(DOCUMENTS, () =>
      json(200, documentList([], { bytes_at_most: 10 })),
    );
    const user = open();

    await attach(user, file("big.md", "x".repeat(11)));

    expect(rows()).toEqual([
      ["big.md", "Too large: a file may be 0.00001 MB at the most."],
    ]);
  });

  it("puts the keyboard on the box, and the same file can be chosen again, twice in a row", async () => {
    const api = fakeApi()
      .on(
        UPLOAD,
        () => json(201, uploaded(A, "a.md")),
        () => json(201, uploaded(B, "a.md")),
      )
      .on(DOCUMENTS, ...looksSay(uploaded(B, "a.md"), uploaded(A, "a.md")))
      .on(DELETE, () => nothing());
    const user = open();
    const same = file("a.md");

    await attach(user, same);

    // At once, in the very handling of the choice.
    expect(box()).toHaveFocus();

    await attach(user, same);

    expect(box()).toHaveFocus();
    await waitFor(() => {
      expect(api.to(UPLOAD)).toHaveLength(2);
    });
    expect(rows().map(([name]) => name)).toEqual(["a.md", "a.md"]);
    expect(box()).toHaveFocus();
  });

  it("is uploaded once, and nothing is deleted, under React's StrictMode", async () => {
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")))
      .on(DELETE, () => nothing());
    const user = open("/", { strict: true });

    await attach(user, file("a.md"));

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });
    await settled();
    expect(api.to(UPLOAD)).toHaveLength(1);
    expect(api.to(DELETE)).toHaveLength(0);
  });
});

describe("the looks at a file being read", () => {
  it("read the documents once a second, once for two files, and no more once each is settled", async () => {
    timersMovedByTheTest();
    const api = fakeApi()
      .on(
        UPLOAD,
        () => json(201, uploaded(A, "a.md")),
        () => json(201, uploaded(B, "b.md")),
      )
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        () =>
          json(200, documentList([uploaded(B, "b.md"), uploaded(A, "a.md")])),
        () =>
          json(
            200,
            documentList([
              uploaded(B, "b.md", { state: "embedding" }),
              uploaded(A, "a.md", { state: "ready" }),
            ]),
          ),
        () =>
          json(
            200,
            documentList([
              uploaded(B, "b.md", { state: "failed", failed_for: "no_text" }),
              uploaded(A, "a.md", { state: "ready" }),
            ]),
          ),
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"), file("b.md"));
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Reading…"],
        ["b.md", "Reading…"],
      ]);
    });
    // The page's own read, with the session.
    expect(api.to(DOCUMENTS)).toHaveLength(1);

    await pastTheNextLook();

    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(2);
    });
    expect(rows()).toEqual([
      ["a.md", "Reading…"],
      ["b.md", "Reading…"],
    ]);

    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Reading…"],
      ]);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(3);

    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        [
          "b.md",
          "No text was found in it, as in a scan, whose pages are pictures.",
        ],
      ]);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(4);

    // Each is settled: no more looks.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * LOOK_EVERY_MS);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(4);
  });

  it("stop where the session has ended, and the page says so", async () => {
    timersMovedByTheTest();
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        () => problem(401, NEEDS_A_SESSION),
      )
      .on(DELETE, () => problem(401, NEEDS_A_SESSION));
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });

    await pastTheNextLook();

    expect(
      await screen.findByRole("button", { name: "Start a new session" }),
    ).toBeInTheDocument();
    expect(api.to(DOCUMENTS)).toHaveLength(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * LOOK_EVERY_MS);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(2);
  });

  it("wait for the look before to be answered: none is made while one is under way", async () => {
    timersMovedByTheTest();
    const slow = later(() => json(200, documentList([uploaded(A, "a.md")])));
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        slow.answer,
        () =>
          json(200, documentList([uploaded(A, "a.md", { state: "ready" })])),
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });

    await pastTheNextLook();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(2);
    });
    // Five seconds without its answer: no look beside it.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * LOOK_EVERY_MS);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(2);

    slow.release();
    await settled();
    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Ready"]]);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(3);
  });

  it("leave a file whose upload was answered after a look began as it is: that look's list hasn't got it yet", async () => {
    timersMovedByTheTest();
    // Read before b.md was kept, and answered after.
    const slow = later(() => json(200, documentList([uploaded(A, "a.md")])));
    const second = later(() => json(201, uploaded(B, "b.md")));
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")), second.answer)
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        slow.answer,
        () =>
          json(200, documentList([uploaded(B, "b.md"), uploaded(A, "a.md")])),
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"), file("b.md"));
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Reading…"],
        ["b.md", "Uploading…"],
      ]);
    });

    await pastTheNextLook();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(2);
    });
    second.release();
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Reading…"],
        ["b.md", "Reading…"],
      ]);
    });
    slow.release();
    await settled();

    // Not gone: the list that hasn't got it was read before it was kept.
    expect(rows()).toEqual([
      ["a.md", "Reading…"],
      ["b.md", "Reading…"],
    ]);

    await pastTheNextLook();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(3);
    });
    expect(rows()).toEqual([
      ["a.md", "Reading…"],
      ["b.md", "Reading…"],
    ]);
  });

  it("go on after one that got no answer, and one refused for now, and say nothing of either", async () => {
    timersMovedByTheTest();
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        (): Response => {
          throw new TypeError("Failed to fetch");
        },
        () => problem(503, "Try again in a moment."),
        () =>
          json(200, documentList([uploaded(A, "a.md", { state: "ready" })])),
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });

    await pastTheNextLook();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(2);
    });
    await pastTheNextLook();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(3);
    });
    expect(rows()).toEqual([["a.md", "Reading…"]]);
    expect(spoken()).toEqual([]);

    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Ready"]]);
    });
  });

  it("end with their conversation: none is made once it has left the page", async () => {
    timersMovedByTheTest();
    // No delete is set up: one made would fail the test.
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")));
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });
    await pastTheNextLook();
    await waitFor(() => {
      expect(api.to(DOCUMENTS)).toHaveLength(2);
    });

    // To a place where no conversation is: the next new chat would have the file.
    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Log in" }),
    );
    await screen.findByLabelText("Email address");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * LOOK_EVERY_MS);
    });
    expect(api.to(DOCUMENTS)).toHaveLength(2);
  });

  it("say that a file the list no longer has is no longer kept", async () => {
    timersMovedByTheTest();
    // No delete is set up: a file the server no longer has is not deleted again.
    fakeApi().on(UPLOAD, () => json(201, uploaded(A, "a.md")));
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });

    // The fake API's list has none.
    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", GONE]]);
    });
  });

  it.each([
    ["locked", "Can’t be read: this PDF needs a password to open."],
    ["unreadable", "Can’t be read: the file may be damaged."],
    [
      "no_text",
      "No text was found in it, as in a scan, whose pages are pictures.",
    ],
    ["too_long", "It holds more text than Actio reads in one file."],
    ["too_slow", "Reading it took too long."],
    [
      "error",
      "Couldn’t be read: a fault of Actio’s own, or its model for documents can’t be reached. Attaching it again may help.",
    ],
  ] as const)(
    "say why a file couldn't be read, failed for %s",
    async (failedFor, words) => {
      timersMovedByTheTest();
      fakeApi()
        .on(UPLOAD, () => json(201, uploaded(A, "a.pdf")))
        .on(
          DOCUMENTS,
          ...looksSay(
            uploaded(A, "a.pdf", { state: "failed", failed_for: failedFor }),
          ),
        )
        .on(DELETE, () => nothing());
      const user = open();
      await attach(user, file("a.pdf"));
      await waitFor(() => {
        expect(rows()).toEqual([["a.pdf", "Reading…"]]);
      });

      await pastTheNextLook();

      await waitFor(() => {
        expect(rows()).toEqual([["a.pdf", words]]);
      });
    },
  );
});

describe("an upload refused", () => {
  it("at the plan's number says the plan's number, from the documents' read", async () => {
    fakeApi()
      .on(DOCUMENTS, () => json(200, documentList([], { at_most: 5 })))
      .on(UPLOAD, () =>
        problem(
          409,
          'You have 5 documents, as many as your plan, "Guest", allows. Delete one to upload another.',
        ),
      );
    const user = open();

    await attach(user, file("a.md"));

    await waitFor(() => {
      expect(rows()).toEqual([
        [
          "a.md",
          "Not uploaded: your plan keeps 5 files at once. Take a file off a question you haven’t sent, or delete a conversation whose questions brought files.",
        ],
      ]);
    });
  });

  it("as a file of none of the kinds says the API's words", async () => {
    fakeApi().on(UPLOAD, () => problem(415, NOT_A_KIND));
    const user = open();

    await attach(user, file("a.bin"));

    await waitFor(() => {
      expect(rows()).toEqual([["a.bin", NOT_A_KIND]]);
    });
  });

  it("that got no answer says so", async () => {
    fakeApi().on(UPLOAD, (): Response => {
      throw new TypeError("Failed to fetch");
    });
    const user = open();

    await attach(user, file("a.md"));

    await waitFor(() => {
      expect(rows()).toEqual([
        [
          "a.md",
          "Not uploaded: the server didn’t answer. Check your connection, and attach it again.",
        ],
      ]);
    });
  });

  it("because the session has ended says the API's words, and the page says that the session has ended", async () => {
    fakeApi().on(UPLOAD, () => problem(401, NEEDS_A_SESSION));
    const user = open();
    await user.type(await screen.findByLabelText("Message"), QUESTION);

    await attach(user, file("a.md"));

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", NEEDS_A_SESSION]]);
    });
    expect(screen.getByText("Your session has ended.")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Start a new session" }),
    ).toBeInTheDocument();
    expect(send()).toHaveAttribute("title", "Your session has ended.");
  });
});

describe("Send, with files attached", () => {
  it("waits while a file is being uploaded or read, and Enter sends nothing", async () => {
    const upload = later(() => json(201, uploaded(A, "a.md")));
    const api = fakeApi()
      .on(UPLOAD, upload.answer)
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")))
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));
    await user.type(box(), QUESTION);

    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("title", "Your files are still being read.");
    await user.keyboard("{Enter}");
    expect(box()).toHaveValue(QUESTION);

    upload.release();

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });
    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("title", "Your files are still being read.");
    await user.keyboard("{Enter}");
    expect(api.to(TURNS)).toHaveLength(0);
    expect(box()).toHaveValue(QUESTION);
  });

  it("waits for a file that can't be sent to be taken off", async () => {
    fakeApi()
      .on(DOCUMENTS, () => json(200, documentList([], { bytes_at_most: 10 })))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open();
    await attach(user, file("big.md", "x".repeat(11)));
    await user.type(box(), QUESTION);

    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute(
      "title",
      "Take off the file that can’t be sent.",
    );
    await user.keyboard("{Enter}");
    expect(box()).toHaveValue(QUESTION);

    await user.click(screen.getByRole("button", { name: "Remove big.md" }));

    expect(send()).toBeEnabled();
    expect(send()).not.toHaveAttribute("title");
  });

  it("is open once every file is ready and the box has words, and sends nothing by itself", async () => {
    timersMovedByTheTest();
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md", { state: "ready" })))
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });

    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Ready"]]);
    });
    // Files alone send nothing.
    expect(send()).toBeDisabled();
    expect(send()).not.toHaveAttribute("title");

    await user.type(box(), QUESTION);

    expect(send()).toBeEnabled();
    expect(send()).not.toHaveAttribute("title");
    expect(api.to(TURNS)).toHaveLength(0);
  });

  it("doesn't hold “Try again” under a turn, which asks another answer and brings no files", async () => {
    const stored = "01900000-0000-7000-8000-0000000000c1";
    const asked = "01900000-0000-7000-8000-0000000000c2";
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(
          200,
          conversation(
            stored,
            [question(asked, QUESTION)],
            turn({ status: "failed", error: "model_too_slow" }),
          ),
        ),
      )
      .on(UPLOAD, unanswered())
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${stored}`);
    await attach(user, file("a.md"));
    expect(rows()).toEqual([["a.md", "Uploading…"]]);
    await user.type(box(), "Another question");
    expect(send()).toBeDisabled();

    await user.click(await screen.findByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(api.to(TURNS)[0]?.body).toMatchObject({ answer_to: asked });
    expect(api.to(TURNS)[0]?.body).not.toHaveProperty("message");
    // Its file stays in the box, for the question written there.
    expect(rows()).toEqual([["a.md", "Uploading…"]]);
  });
});

/** A guest who attached a.md and b.md, each read and ready, and is about to ask, in a
 * new chat or at the address `at`. The turn, and the conversation's read, are the
 * test's own, and so are the rows that stand before theirs, `before`, where the
 * conversation ends with a question that got no answer. Nothing is set up to delete them:
 * once sent they are the server's, and the page deletes none. A conversation that leaves
 * deletes no file of any kind, and nothing does as a test ends: a test that says a file is
 * never deleted leaves the page for good too (`leaveThePage`), which deletes those that are
 * the page's. */
async function bothReady(
  turn: Answer,
  conversation?: Answer,
  at = "/",
  before: string[][] = [],
): Promise<{ api: FakeApi; user: UserEvent }> {
  timersMovedByTheTest();
  const api = fakeApi()
    .on(
      UPLOAD,
      () => json(201, uploaded(A, "a.md")),
      () => json(201, uploaded(B, "b.md")),
    )
    .on(
      DOCUMENTS,
      ...looksSay(
        // Newest first: another order than the rows'.
        uploaded(B, "b.md", { state: "ready" }),
        uploaded(A, "a.md", { state: "ready" }),
      ),
    )
    .on(TURNS, turn);
  if (conversation !== undefined) {
    api.on(CONVERSATION, conversation);
  }
  const user = open(at);
  await attach(user, file("a.md"), file("b.md"));
  await waitFor(() => {
    expect(rows()).toEqual([
      ...before,
      ["a.md", "Reading…"],
      ["b.md", "Reading…"],
    ]);
  });
  await pastTheNextLook();
  await waitFor(() => {
    expect(rows()).toEqual([...before, ["a.md", "Ready"], ["b.md", "Ready"]]);
  });
  return { api, user };
}

/** `asked`, a question as the conversation's read says it, with the documents it
 * brought. */
function withFiles(
  asked: StoredMessage,
  ...documents: UploadedDocument[]
): StoredMessage {
  return { ...asked, metadata: { ...asked.metadata, documents } };
}

/** The conversation as the server has it once it got the question that `bothReady`'s guest
 * sent first, with a.md and b.md: that question alone, whose turn is `status`. */
function sentWithBoth(
  api: FakeApi,
  status: "running" | "stopped" = "stopped",
): Answer {
  return (call: Call) => {
    const { id } = (api.to(TURNS)[0]?.body as { message: { id: string } })
      .message;
    return json(
      200,
      conversation(
        call.path.split("/")[3] ?? "",
        [
          withFiles(
            question(id, QUESTION),
            uploaded(A, "a.md", { state: "ready" }),
            uploaded(B, "b.md", { state: "ready" }),
          ),
        ],
        turn({ status, finish_reason: null, credits: null }),
      ),
    );
  };
}

describe("a question with files", () => {
  it("names their documents in the rows' order, and the rows go with it", async () => {
    const { api, user } = await bothReady(() => streamed("answer.sse"));

    await ask(user, QUESTION);

    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: QUESTION }],
        documents: [A, B],
      },
      parent_id: null,
      thinking: false,
    });
    expect(rows()).toEqual([]);
  });

  it("without files is sent as it was before there were files", async () => {
    const api = fakeApi().on(TURNS, () => streamed("answer.sse"));
    const user = open();

    await ask(user, QUESTION);

    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: QUESTION }],
      },
      parent_id: null,
      thinking: false,
    });
  });

  it("not sent yet keeps them in the box when another version of a message is shown", async () => {
    const reworded = (id: string, text: string) =>
      conversation(
        RECORDED.conversation,
        [amongVersions(question(id, text), ["q1", "q2"])],
        turn({ status: "stopped", finish_reason: null }),
      );
    const { api, user } = await bothReady(
      () => streamed("answer.sse"),
      () => json(200, reworded("q2", "Which tyre fits?")),
      `/c/${RECORDED.conversation}`,
    );
    // No delete is set up: one made would fail the test. The files are never sent, and
    // nothing deletes them while their conversation is on the page.
    api.on("PUT /api/conversations/*/branch", () =>
      json(200, reworded("q1", "Which tyre?")),
    );

    await user.click(screen.getByRole("button", { name: "Previous version" }));

    expect(await screen.findByText("Which tyre?")).toBeVisible();
    await settled();
    expect(deleted(api)).toEqual([]);
    expect(rows()).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);
    await user.type(box(), QUESTION);
    expect(send()).toBeEnabled();
  });

  it("refused comes back with its files, ready, once the server is read not to have it", async () => {
    const read = later(() => problem(404, "No such conversation."));
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      read.answer,
    );

    await ask(user, QUESTION);

    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    await settled();
    expect(rows()).toEqual([]);
    expect(screen.queryByText(TOO_SOON)).toBeNull();

    read.release();

    expect(await screen.findByText(TOO_SOON)).toBeInTheDocument();
    expect(rows()).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);
    expect(box()).toHaveValue(QUESTION);
    // Given back from a question that was refused, they are the page's again: it deletes
    // them where it is left for good.
    api.on(DELETE, () => nothing());
    leaveThePage();
    await waitFor(() => {
      expect(deleted(api)).toEqual([A, B]);
    });
  });

  it("refused brings its files back whatever the box holds, before a file attached since", async () => {
    const read = later(() => problem(404, "No such conversation."));
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      read.answer,
    );
    // The last upload the fake has set up is b.md's: a file attached meanwhile is
    // another document, which the looks find being read.
    const c = uploaded("01900000-0000-7000-8000-0000000000d3", "c.md");
    api
      .on(
        UPLOAD,
        () => json(201, uploaded(A, "a.md")),
        () => json(201, uploaded(B, "b.md")),
        () => json(201, c),
      )
      .on(DOCUMENTS, () => json(200, documentList([c])));
    await ask(user, QUESTION);
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    await user.type(box(), "Other words");
    await attach(user, file("c.md"));
    await waitFor(() => {
      expect(rows()).toEqual([["c.md", "Reading…"]]);
    });

    read.release();

    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
        ["c.md", "Reading…"],
      ]);
    });
    // Words come back only into an empty box.
    expect(box()).toHaveValue("Other words");
    // The three are the page's, which deletes them where it is left for good.
    api.on(DELETE, () => nothing());
    leaveThePage();
    await waitFor(() => {
      expect(deleted(api)).toEqual([A, B, c.id]);
    });
  });

  it("refused for a file no longer kept says so in the page's words, that row says so, and Send waits for it to be taken off", async () => {
    const { api, user } = await bothReady(
      () => problem(404, "No such document.", { document_id: B }),
      () => problem(404, "No such conversation."),
    );

    await ask(user, QUESTION);

    expect(await screen.findByText(NOT_KEPT)).toBeInTheDocument();
    expect(screen.queryByText("No such document.")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", GONE],
      ]);
    });
    expect(box()).toHaveValue(QUESTION);
    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute(
      "title",
      "Take off the file that can’t be sent.",
    );
    // a.md is the page's again, which deletes it where it is left for good; b.md the
    // server no longer has.
    api.on(DELETE, () => nothing());
    leaveThePage();
    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
    await settled();
    expect(deleted(api)).toEqual([A]);
  });

  it("refused: its files are the page's again, one taken off is deleted, and the other is kept with its conversation, and goes with the page", async () => {
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => problem(404, "No such conversation."),
    );
    api.on(DELETE, () => nothing());
    await ask(user, QUESTION);
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });

    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await settled();

    expect(rows()).toEqual([["b.md", "Ready"]]);
    expect(deleted(api)).toEqual([A]);

    leaveThePage();

    await waitFor(() => {
      expect(deleted(api)).toEqual([A, B]);
    });
  });

  // Stop pressed before the server has answered the question's request: the page gives
  // the request up only once the server has answered it (ADR 0022, revision "a
  // question's request is given up only once the server has answered it").
  it("stopped before the server answered its request is stopped there: its files are that question's from then on, and none is deleted", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { api, user } = await bothReady(answering.answer);
    api
      .on(CONVERSATION, sentWithBoth(api, "running"), sentWithBoth(api))
      .on(CANCEL, () =>
        json(200, turn({ status: "stopped", finish_reason: null })),
      );
    await ask(user, QUESTION);
    await user.click(await screen.findByRole("button", { name: "Stop" }));

    expect(await screen.findByText("Stopping…")).toBeInTheDocument();
    await settled();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    expect(api.to(CONVERSATION)).toHaveLength(0);
    expect(rows()).toEqual([]);
    expect(box()).toHaveValue("");

    answering.release();

    expect(await screen.findByText(STOPPED)).toBeInTheDocument();
    expect(api.to(CANCEL)).toHaveLength(1);
    // The server has them with their question: rows of that question's, which got no
    // answer, and none of the box's own.
    expect(rows()).toEqual([
      ["a.md", UNANSWERED],
      ["b.md", UNANSWERED],
    ]);
    expect(box()).toHaveValue("");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await settled();

    // No delete is set up: one made would fail the test too.
    expect(api.to(DELETE)).toHaveLength(0);

    // Nor when the page is left for good, which deletes the files that no question has.
    leaveThePage();
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it("stopped before the server answered its request, and then refused, comes back with its files, the page's again", async () => {
    const answering = later(() => problem(429, TOO_MANY, { retry_after: 40 }));
    const { api, user } = await bothReady(answering.answer, () =>
      problem(404, "No such conversation."),
    );
    await ask(user, QUESTION);
    await user.click(await screen.findByRole("button", { name: "Stop" }));
    await screen.findByText("Stopping…");
    await settled();
    expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
    expect(rows()).toEqual([]);

    answering.release();

    expect(await screen.findByText(TOO_SOON)).toBeInTheDocument();
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });
    expect(box()).toHaveValue(QUESTION);
    expect(api.to(DELETE)).toHaveLength(0);
    api.on(DELETE, () => nothing());

    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
  });

  // The server may store and answer a question whose request got no answer, after the
  // page read that it hadn't got it (ADR 0061, "Measured"): one the page gave up
  // `GIVEN_UP_AFTER_MS` after a Stop, the server still silent, and one whose answer
  // never reached the page. Its files are shown again, and are no longer the page's to
  // delete.
  it.each([
    {
      how: "got no answer within 20 seconds of a Stop",
      answers: unanswered(),
    },
    {
      how: "got no answer",
      answers: (): Response => {
        throw new TypeError("Failed to fetch");
      },
    },
  ])(
    "that $how comes back with its files, of which the page deletes none from then on",
    async ({ how, answers }) => {
      const { api, user } = await bothReady(answers, () =>
        problem(404, "No such conversation."),
      );
      await ask(user, QUESTION);
      await waitFor(() => {
        expect(api.to(TURNS)).toHaveLength(1);
      });
      if (how.endsWith("of a Stop")) {
        await user.click(await screen.findByRole("button", { name: "Stop" }));
        await screen.findByText("Stopping…");
        // The page's timers are the test's, and go on with the time that passes too:
        // a second short of the bound, which that time doesn't make up.
        await act(async () => {
          await vi.advanceTimersByTimeAsync(GIVEN_UP_AFTER_MS - SECOND);
        });
        expect(api.to(TURNS)[0]?.signal?.aborted).toBe(false);
        expect(api.to(CONVERSATION)).toHaveLength(0);
        expect(rows()).toEqual([]);
        expect(box()).toHaveValue("");

        await act(async () => {
          await vi.advanceTimersByTimeAsync(SECOND);
        });

        expect(api.to(TURNS)[0]?.signal?.aborted).toBe(true);
      }

      await waitFor(() => {
        expect(rows()).toEqual([
          ["a.md", "Ready"],
          ["b.md", "Ready"],
        ]);
      });
      expect(box()).toHaveValue(QUESTION);
      expect(send()).toBeEnabled();

      // Taken off, its row goes and its document stays; so does the other's, left
      // with its conversation, and at a page that goes.
      await user.click(screen.getByRole("button", { name: "Remove a.md" }));
      expect(rows()).toEqual([["b.md", "Ready"]]);
      act(() => {
        window.dispatchEvent(
          new PageTransitionEvent("pagehide", { persisted: false }),
        );
      });
      await user.click(screen.getByRole("button", { name: "New chat" }));
      await screen.findByText("What would you like to know?");
      await settled();

      // No delete is set up: one made would fail the test too.
      expect(api.to(DELETE)).toHaveLength(0);
    },
  );

  it.each([
    {
      how: "refused",
      answers: () => problem(429, TOO_MANY, { retry_after: 40 }),
      gone: [A, B],
    },
    {
      how: "that got no answer",
      answers: (): Response => {
        throw new TypeError("Failed to fetch");
      },
      gone: [],
    },
  ])(
    "$how, whose conversation left the page before the server was read: no row shows its files, and the page deletes those that are its own",
    async ({ answers, gone }) => {
      const read = later(() => problem(404, "No such conversation."));
      const { api, user } = await bothReady(answers, read.answer);
      api.on(DELETE, () => nothing());
      await ask(user, QUESTION);
      await waitFor(() => {
        expect(api.to(CONVERSATION)).toHaveLength(1);
      });

      await user.click(screen.getByRole("button", { name: "New chat" }));
      await settled();
      expect(api.to(DELETE)).toHaveLength(0);

      read.release();

      await waitFor(() => {
        expect(deleted(api)).toEqual(gone);
      });
      await settled();
      expect(deleted(api)).toEqual(gone);
      expect(rows()).toEqual([]);
    },
  );
});

/** What the list under a question is called, for a screen reader. */
const FILES = "Files with this question";

/** The recorded conversation whose question brought two documents, the manual and the
 * notes, in that order, and whose answer's model was shown passages of both. */
function withDocuments(): Conversation {
  return JSON.parse(recorded("with_documents.json")) as Conversation;
}

/** That conversation's question, as its read says it, with its two documents. */
function recordedQuestion(): StoredMessage {
  const [asked] = withDocuments().messages;
  if (asked === undefined) {
    throw new Error("with_documents.json holds no question");
  }
  return asked;
}

/** That question alone, which got no answer: its turn `ended` so. */
function leftUnanswered(ended: Turn): Conversation {
  return conversation(RECORDED.conversation, [recordedQuestion()], ended);
}

/** The files a list under a question names, from the first. */
function filesIn(list: HTMLElement): string[] {
  return within(list)
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

/** The documents the turn's request `at` named, by their ids. */
function namedIn(api: FakeApi, at = 0): unknown {
  return (api.to(TURNS)[at]?.body as { message: { documents?: unknown } })
    .message.documents;
}

describe("the files under a question", () => {
  it("of a stored question are its next sibling, a list named for them, each file by its name, whole in its title, and its article holds its words alone", async () => {
    fakeApi().on(CONVERSATION, () => json(200, withDocuments()));
    open(`/c/${RECORDED.conversation}`);

    const files = await screen.findByRole("list", { name: FILES });
    const asked = screen.getByRole("article", { name: "You" });
    expect(asked.nextElementSibling).toBe(files);
    expect(asked.textContent).toBe("How often do I oil the chain?");
    expect(filesIn(files)).toEqual(["Tern 3 manual.pdf", "notes.md"]);
    for (const name of ["Tern 3 manual.pdf", "notes.md"]) {
      // Cut by the styles where it is long, and whole in its title.
      expect(within(files).getByText(name)).toHaveAttribute("title", name);
    }
    // Nothing can be done with a file there.
    expect(within(files).queryAllByRole("button")).toEqual([]);
    expect(within(files).queryAllByRole("link")).toEqual([]);
    // The log says what is added to it, and this is no news: the person attached them.
    expect(files).toHaveAttribute("aria-live", "off");
    // The answer brought none, and says nothing of the sort.
    expect(screen.getAllByRole("list", { name: FILES })).toHaveLength(1);
  });

  it("are no list where the question brought none: between it and its answer stands the button that edits it alone", async () => {
    fakeApi().on(
      CONVERSATION,
      () =>
        new Response(recorded("conversation.json"), {
          headers: { "content-type": "application/json" },
        }),
    );
    open(`/c/${RECORDED.conversation}`);

    const answered = await screen.findByRole("article", { name: "Actio" });

    const after = screen.getByRole("article", {
      name: "You",
    }).nextElementSibling;
    expect([...(after?.children ?? [])]).toEqual([
      screen.getByRole("button", { name: "Edit this question" }),
    ]);
    expect(after?.nextElementSibling).toBe(answered);
    expect(screen.queryByRole("list", { name: FILES })).not.toBeInTheDocument();
  });

  it("of a question just sent stand under it before the server has answered, and the box has none", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { user } = await bothReady(answering.answer);

    await ask(user, QUESTION);

    const files = await screen.findByRole("list", { name: FILES });
    expect(
      screen.getByRole("article", { name: "You" }).nextElementSibling,
    ).toBe(files);
    expect(filesIn(files)).toEqual(["a.md", "b.md"]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "a.md",
      "b.md",
    ]);
  });

  it("of a question that follows an answer are its own alone: it names none of the question before it", async () => {
    const answering = later(() =>
      streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
    );
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(TURNS, answering.answer);
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });

    await ask(user, "And the saddle?");

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: "And the saddle?" }],
      },
      parent_id: RECORDED.answer,
      thinking: false,
    });
    // The earlier question's list alone: the new one has none.
    const [first, asked] = screen.getAllByRole("article", { name: "You" });
    expect(screen.getAllByRole("list", { name: FILES })).toEqual([
      first?.nextElementSibling,
    ]);
    expect(asked).toHaveTextContent("And the saddle?");

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });
});

/** The rows of that question's two documents, which say where they are `from`. */
function itsRows(from: string): string[][] {
  return [
    ["Tern 3 manual.pdf", from],
    ["notes.md", from],
  ];
}

/** `leftUnanswered`, its turn failed. */
const failed = () =>
  leftUnanswered(turn({ status: "failed", error: "model_error" }));

// The API answers a question from the documents attached on its own branch alone, and a
// question that takes the place of one that got no answer begins a branch beside that
// one's: the page names that one's documents again (ADR 0062), and shows them as rows of
// the box before it does (ADR 0094).
describe("a question that takes the place of one that got no answer", () => {
  it.each([
    {
      how: "failed",
      ended: turn({ status: "failed", error: "model_error" }),
      strict: false,
    },
    {
      how: "was stopped, under React's StrictMode",
      ended: turn({ status: "stopped", finish_reason: null }),
      strict: true,
    },
  ])(
    "whose turn $how, as the conversation's read says it, has its documents as rows from the box's first draw, and names them again, which stand under the new question at once",
    async ({ ended, strict }) => {
      const answering = later(() => streamed("answer.sse"));
      // No delete is set up: one made would fail the test.
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, leftUnanswered(ended)))
        .on(TURNS, answering.answer);
      const { seen, stop } = atEachChange(() =>
        screen.queryByLabelText("Message") === null ? "no box" : rows(),
      );
      const user = open(`/c/${RECORDED.conversation}`, { strict });
      await screen.findByRole("list", { name: FILES });
      stop();
      // Before a word is typed, and never a box without them.
      expect(seen.filter((found) => found !== "no box")[0]).toEqual(
        itsRows(UNANSWERED),
      );
      expect(rows()).toEqual(itsRows(UNANSWERED));

      await ask(user, "How often is the chain oiled?");

      await waitFor(() => {
        expect(api.to(TURNS)).toHaveLength(1);
      });
      expect(api.to(TURNS)[0]?.body).toEqual({
        message: {
          id: expect.any(String) as unknown,
          parts: [{ type: "text", text: "How often is the chain oiled?" }],
          documents: [RECORDED.manual, RECORDED.notes],
        },
        // It takes the place of the conversation's first question.
        parent_id: null,
        thinking: false,
      });
      // Before the server has answered: the new question in the old one's place, its
      // documents under it, and none of them a row of the box any more.
      const asked = screen.getByRole("article", { name: "You" });
      expect(asked).toHaveTextContent("How often is the chain oiled?");
      const files = screen.getByRole("list", { name: FILES });
      expect(asked.nextElementSibling).toBe(files);
      expect(filesIn(files)).toEqual(["Tern 3 manual.pdf", "notes.md"]);
      expect(rows()).toEqual([]);

      answering.release();

      await screen.findByText("Echo: Why is the sky blue?");
    },
  );

  it("names that one's documents first, as their rows stand, and then its own files'", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { api, user } = await bothReady(
      answering.answer,
      () => json(200, failed()),
      `/c/${RECORDED.conversation}`,
      itsRows(UNANSWERED),
    );

    await ask(user, QUESTION);

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(namedIn(api)).toEqual([RECORDED.manual, RECORDED.notes, A, B]);
    const asked = screen.getByRole("article", { name: "You" });
    const files = screen.getByRole("list", { name: FILES });
    expect(asked.nextElementSibling).toBe(files);
    expect(filesIn(files)).toEqual([
      "Tern 3 manual.pdf",
      "notes.md",
      "a.md",
      "b.md",
    ]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });

  it("names what is left where one was taken off, which asks nothing, puts the keyboard on the box, and leaves the earlier question its two", async () => {
    // No delete is set up: one made would fail the test.
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, failed()))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    // The documents are read by then, and the conversation is.
    await screen.findByRole("button", { name: "Attach files" });
    const before = api.calls.length;

    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );

    expect(rows()).toEqual([["notes.md", UNANSWERED]]);
    expect(box()).toHaveFocus();
    // It is that question's still, under it.
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "Tern 3 manual.pdf",
      "notes.md",
    ]);
    await settled();
    expect(
      api.calls
        .slice(before)
        .filter(({ path }) => /documents|conversations\//.test(path)),
    ).toEqual([]);

    await ask(user, "How often is the chain oiled?");

    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api)).toEqual([RECORDED.notes]);
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "notes.md",
    ]);
  });

  it("names none, and brings no list, where every one was taken off", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, failed()))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });

    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));

    expect(rows()).toEqual([]);
    expect(screen.getByLabelText("Files attached")).not.toBeVisible();

    await ask(user, "How often is the chain oiled?");

    await screen.findByText("Echo: Why is the sky blue?");
    // To the byte what a question without files says.
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: "How often is the chain oiled?" }],
      },
      parent_id: null,
      thinking: false,
    });
    expect(screen.queryByRole("list", { name: FILES })).not.toBeInTheDocument();
  });

  it("and is refused brings its own files back, after the earlier question's rows, which stand under that question again and are never deleted", async () => {
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => json(200, failed()),
      `/c/${RECORDED.conversation}`,
      itsRows(UNANSWERED),
    );
    api.on(DELETE, () => nothing());
    await user.type(box(), "How often is the chain oiled?");
    const both = [...itsRows(UNANSWERED), ["a.md", "Ready"], ["b.md", "Ready"]];
    const { seen, stop } = atEachChange(rows);

    await user.click(send());

    // The server kept nothing of the new question: its words and its own two files are
    // back, and the two it named again are the earlier question's rows again.
    await waitFor(() => {
      expect(rows()).toEqual(both);
    });
    await settled();
    stop();
    // All of them at once, in the draw that shows what was read, and none before.
    const none = seen.findIndex((found) => found.length === 0);
    const back = seen.findIndex((found, at) => at > none && found.length > 0);
    expect(none).toBeGreaterThan(-1);
    expect(back).toBeGreaterThan(none);
    for (const found of seen.slice(back)) {
      expect(found).toEqual(both);
    }
    expect(namedIn(api)).toEqual([RECORDED.manual, RECORDED.notes, A, B]);
    expect(box()).toHaveValue("How often is the chain oiled?");
    // The read that followed shows the earlier question again, its files under it.
    const asked = screen.getByRole("article", { name: "You" });
    expect(asked).toHaveTextContent(QUESTION);
    const files = screen.getByRole("list", { name: FILES });
    expect(asked.nextElementSibling).toBe(files);
    expect(filesIn(files)).toEqual(["Tern 3 manual.pdf", "notes.md"]);

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await settled();
    expect(deleted(api)).toEqual([]);

    leaveThePage();

    // Kept with their conversation, the box's own files are deleted with the page, and
    // those alone: the other two are the earlier question's, the server's.
    await waitFor(() => {
      expect(deleted(api)).toEqual([A, B]);
    });
    await settled();
    expect(deleted(api)).toEqual([A, B]);
  });

  it("has every one of its rows again where it is shown again, once the question sent in its place without one was answered", async () => {
    const versions = [RECORDED.question, "q9"];
    fakeApi()
      .on(CONVERSATION, () => json(200, failed()))
      .on(TURNS, () => streamed("answer.sse"))
      .on("PUT /api/conversations/*/branch", () =>
        json(200, {
          ...failed(),
          messages: [amongVersions(recordedQuestion(), versions)],
        }),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );
    await ask(user, "How often is the chain oiled?");
    await screen.findByText("Echo: Why is the sky blue?");

    await user.click(screen.getByRole("button", { name: "Previous version" }));

    // What was taken off was let go with the question that was sent.
    await waitFor(() => {
      expect(rows()).toEqual(itsRows(UNANSWERED));
    });
  });

  it("has every one of its rows again after an edit of it that was cancelled, what was taken off then too", async () => {
    fakeApi().on(CONVERSATION, () => json(200, failed()));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(editOf(0));
    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));
    expect(rows()).toEqual([["Tern 3 manual.pdf", EDITED]]);

    await user.click(screen.getByRole("button", { name: "Cancel the edit" }));

    expect(rows()).toEqual(itsRows(UNANSWERED));
  });

  it("still the page's own, whose stream ended with no words and which nothing read since, has its documents as rows before a word is typed, and names them again", async () => {
    const answering = later(() =>
      streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
    );
    // No read of the conversation is set up: one made would fail the test.
    const { api, user } = await bothReady(() => streamed("no_words.sse"));
    api.on(TURNS, () => streamed("no_words.sse"), answering.answer);
    await ask(user, QUESTION);
    expect(await screen.findByText("The model gave no answer.")).toBeVisible();
    expect(rows()).toEqual([
      ["a.md", UNANSWERED],
      ["b.md", UNANSWERED],
    ]);

    await ask(user, "How often is the chain oiled?");

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(2);
    });
    expect(namedIn(api, 0)).toEqual([A, B]);
    expect(namedIn(api, 1)).toEqual([A, B]);
    expect(
      (api.to(TURNS)[1]?.body as { parent_id: unknown }).parent_id,
    ).toBeNull();
    const asked = screen.getByRole("article", { name: "You" });
    expect(asked).toHaveTextContent("How often is the chain oiled?");
    const files = screen.getByRole("list", { name: FILES });
    expect(asked.nextElementSibling).toBe(files);
    expect(filesIn(files)).toEqual(["a.md", "b.md"]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });
});

/** Put `text` in the box in the place of what it holds, as a person does. */
async function rewordTheBox(user: UserEvent, text: string): Promise<void> {
  await user.clear(box());
  await user.type(box(), text);
}

/** Begin the edit of the page's first question, and have `text` in the box in the place of
 * its words. */
async function rewordTheFirst(user: UserEvent, text: string): Promise<void> {
  const [first] = await screen.findAllByRole("button", {
    name: "Edit this question",
  });
  await user.click(first ?? document.body);
  await rewordTheBox(user, text);
}

/** The button under the page's question `at`, counted from its first, that edits it. */
function editOf(at: number): HTMLElement {
  const button = screen.getAllByRole("button", { name: "Edit this question" })[
    at
  ];
  if (button === undefined) {
    throw new Error(`the page has no question ${String(at)}`);
  }
  return button;
}

/** Two documents that a second question brought, and the recorded conversation with that
 * question, "And the saddle?", after its first, answered as well. */
const SADDLE = uploaded("01900000-0000-7000-8000-0000000000e3", "saddle.md", {
  state: "ready",
});
const POST = uploaded("01900000-0000-7000-8000-0000000000e4", "post.md", {
  state: "ready",
});
function withTwoQuestions(): Conversation {
  const recordedOnes = withDocuments();
  return {
    ...recordedOnes,
    messages: [
      ...recordedOnes.messages,
      withFiles(
        question("q2", "And the saddle?", RECORDED.answer),
        SADDLE,
        POST,
      ),
      answer("a2", "Five newton metres.", "q2"),
    ],
  };
}

// An answered question that is edited gives its place to the new one, as one that got no
// answer does, and its documents with it (ADR 0093), which are rows of the box for as long
// as it is edited (ADR 0094).
describe("the edit of a question that was answered", () => {
  it("has that question's documents as rows at the press, before the box's own, and names them so, which stand under it at once", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { api, user } = await bothReady(
      answering.answer,
      () => json(200, withDocuments()),
      `/c/${RECORDED.conversation}`,
    );

    await user.click(editOf(0));

    expect(rows()).toEqual([
      ...itsRows(EDITED),
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);
    // Each as a row of the box's own is that is ready: its name whole in its title, on the
    // same ground, its line in the muted tone.
    const [theirs, , own] = within(
      screen.getByRole("list", { name: "Files attached" }),
    ).getAllByRole("listitem");
    expect(theirs?.className).toBe(own?.className);
    expect(within(theirs ?? form()).getByText(EDITED).className).toBe(
      within(own ?? form()).getByText("Ready").className,
    );
    expect(
      within(theirs ?? form()).getByText("Tern 3 manual.pdf"),
    ).toHaveAttribute("title", "Tern 3 manual.pdf");

    await rewordTheBox(user, "How often is the chain oiled?");
    await user.click(send());

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: "How often is the chain oiled?" }],
        documents: [RECORDED.manual, RECORDED.notes, A, B],
      },
      parent_id: null,
      thinking: false,
    });
    // Before the server has answered.
    const asked = screen.getByRole("article", { name: "You" });
    expect(asked).toHaveTextContent("How often is the chain oiled?");
    const files = screen.getByRole("list", { name: FILES });
    expect(asked.nextElementSibling).toBe(files);
    expect(filesIn(files)).toEqual([
      "Tern 3 manual.pdf",
      "notes.md",
      "a.md",
      "b.md",
    ]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });

  it("has a file attached meanwhile after that question's, and names it there", async () => {
    timersMovedByTheTest();
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md", { state: "ready" })))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(editOf(0));

    await attach(user, file("a.md"));

    await waitFor(() => {
      expect(rows()).toEqual([...itsRows(EDITED), ["a.md", "Reading…"]]);
    });
    await pastTheNextLook();
    await waitFor(() => {
      expect(rows()).toEqual([...itsRows(EDITED), ["a.md", "Ready"]]);
    });
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api)).toEqual([RECORDED.manual, RECORDED.notes, A]);
  });

  it("names what is left where one was taken off, which the page deletes at no time: not then, not at a page that goes, not with the conversation; and that question keeps it", async () => {
    // No delete is set up: one made would fail the test.
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on("PUT /api/conversations/*/branch", () => json(200, withDocuments()))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(editOf(0));

    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );

    expect(rows()).toEqual([["notes.md", EDITED]]);
    expect(box()).toHaveFocus();
    const leaves = () => {
      act(() => {
        window.dispatchEvent(
          new PageTransitionEvent("pagehide", { persisted: false }),
        );
      });
    };
    leaves();
    await settled();

    await rewordTheBox(user, "How often is the chain oiled?");
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");

    expect(namedIn(api)).toEqual([RECORDED.notes]);
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "notes.md",
    ]);
    // The question that was edited has both, a press away.
    await user.click(screen.getByRole("button", { name: "Previous version" }));
    await waitFor(() => {
      expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
        "Tern 3 manual.pdf",
        "notes.md",
      ]);
    });

    // Taken off again, and the conversation left with it.
    await user.click(editOf(0));
    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );
    leaves();
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await settled();
    expect(rows()).toEqual([]);
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it.each([
    {
      by: "“Cancel”",
      ends: (user: UserEvent) =>
        user.click(screen.getByRole("button", { name: "Cancel the edit" })),
    },
    { by: "Escape", ends: (user: UserEvent) => user.keyboard("{Escape}") },
    {
      by: "a second press on its button",
      ends: (user: UserEvent) => user.click(editOf(0)),
    },
  ])(
    "ended by $by takes that question's rows away and leaves the box its own, and the next edit has every one, what was taken off too",
    async ({ ends }) => {
      const { api, user } = await bothReady(
        () => streamed("answer.sse"),
        () => json(200, withDocuments()),
        `/c/${RECORDED.conversation}`,
      );
      // Its own are never sent, and no delete is set up: one made would fail the test.
      const own = [
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ];
      await user.click(editOf(0));
      await user.click(
        screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
      );
      expect(rows()).toEqual([["notes.md", EDITED], ...own]);

      await ends(user);

      expect(rows()).toEqual(own);

      await user.click(editOf(0));

      expect(rows()).toEqual([...itsRows(EDITED), ...own]);
      expect(api.to(DELETE)).toHaveLength(0);
    },
  );

  it("of another question, begun meanwhile, has that one's rows, and what was taken off the first is let go", async () => {
    fakeApi().on(CONVERSATION, () => json(200, withTwoQuestions()));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Five newton metres.");
    // The conversation ends with an answer: nothing comes along.
    expect(rows()).toEqual([]);
    await user.click(editOf(1));
    expect(rows()).toEqual([
      ["saddle.md", EDITED],
      ["post.md", EDITED],
    ]);
    await user.click(screen.getByRole("button", { name: "Remove saddle.md" }));

    await user.click(editOf(0));

    expect(rows()).toEqual(itsRows(EDITED));

    await user.click(editOf(1));

    expect(rows()).toEqual([
      ["saddle.md", EDITED],
      ["post.md", EDITED],
    ]);
  });

  it("over since another version of the question is shown has no row of it left, and none is taken off when it is shown again", async () => {
    // The question stands last, and got no answer: so its documents are rows without an
    // edit too.
    const versions = [RECORDED.question, "q9"];
    const its = {
      ...failed(),
      messages: [amongVersions(recordedQuestion(), versions)],
    };
    const other = conversation(
      RECORDED.conversation,
      [amongVersions(question("q9", "Which tyre fits?"), versions)],
      turn({ status: "stopped", finish_reason: null }),
    );
    fakeApi()
      .on(CONVERSATION, () => json(200, its))
      .on(
        "PUT /api/conversations/*/branch",
        () => json(200, other),
        () => json(200, its),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(editOf(0));
    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));
    expect(rows()).toEqual([["Tern 3 manual.pdf", EDITED]]);

    await user.click(screen.getByRole("button", { name: "Next version" }));

    expect(await screen.findByText("Which tyre fits?")).toBeVisible();
    expect(rows()).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Previous version" }));

    await screen.findByRole("list", { name: FILES });
    expect(rows()).toEqual(itsRows(UNANSWERED));
  });

  it("refused comes back as the edit it was, that question's rows and its own files with it, and is sent as one again", async () => {
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => json(200, withDocuments()),
      `/c/${RECORDED.conversation}`,
    );
    // Given back, they are the page's again, and stay in its box: no delete is set up, and
    // one made would fail the test.
    await rewordTheFirst(user, "How often is the chain oiled?");

    await user.click(send());

    await waitFor(() => {
      expect(rows()).toEqual([
        ...itsRows(EDITED),
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });
    expect(box()).toHaveValue("How often is the chain oiled?");
    expect(screen.getByRole("button", { name: "Cancel the edit" })).toBe(
      within(form()).getByText("Cancel"),
    );
    // The edited question is as it was, with its own two.
    expect(
      screen.getByRole("article", { name: "You" }).nextElementSibling,
    ).toBe(screen.getByRole("list", { name: FILES }));
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "Tern 3 manual.pdf",
      "notes.md",
    ]);

    await user.click(send());

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(2);
    });
    expect(namedIn(api, 0)).toEqual([RECORDED.manual, RECORDED.notes, A, B]);
    expect(namedIn(api, 1)).toEqual(namedIn(api, 0));
  });
});

// What was taken off the earlier question's documents goes with the question that is sent,
// and comes back with it where it didn't arrive (ADR 0094).
describe("what was taken off the documents of the question whose place a question took", () => {
  const LOST = (): Response => {
    throw new TypeError("Failed to fetch");
  };
  const REFUSED = () => problem(429, TOO_MANY, { retry_after: 40 });

  it.each([
    { as: "an edit", how: "refused", fails: REFUSED, edited: true },
    { as: "an edit", how: "with no answer", fails: LOST, edited: true },
    {
      as: "one in the place of a question that got no answer",
      how: "refused",
      fails: REFUSED,
      edited: false,
    },
    {
      as: "one in the place of a question that got no answer",
      how: "with no answer",
      fails: LOST,
      edited: false,
    },
  ])(
    "is taken off again where the question, $as, comes back, $how, and the second Send names what the first did",
    async ({ fails, edited }) => {
      const from = edited ? EDITED : UNANSWERED;
      const { api, user } = await bothReady(
        fails,
        () => json(200, edited ? withDocuments() : failed()),
        `/c/${RECORDED.conversation}`,
        edited ? [] : itsRows(UNANSWERED),
      );
      // Its own files, refused, are the page's again as it goes.
      api
        .on(DELETE, () => nothing())
        .on(TURNS, fails, () => streamed("answer.sse"));
      if (edited) {
        await user.click(editOf(0));
      }
      await user.click(
        screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
      );
      const left = [
        ["notes.md", from],
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ];
      expect(rows()).toEqual(left);
      await rewordTheBox(user, "How often is the chain oiled?");

      await user.click(send());

      await waitFor(() => {
        expect(rows()).toEqual(left);
      });
      expect(box()).toHaveValue("How often is the chain oiled?");
      await user.click(send());
      await screen.findByText("Echo: Why is the sky blue?");
      expect(namedIn(api, 0)).toEqual([RECORDED.notes, A, B]);
      expect(namedIn(api, 1)).toEqual([RECORDED.notes, A, B]);
      expect(api.to(DELETE)).toHaveLength(0);
    },
  );

  it("stays as an edit of another question, begun while it waited, has it", async () => {
    const refusing = later(REFUSED);
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withTwoQuestions()))
      .on(TURNS, refusing.answer, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByText("Five newton metres.");
    await user.click(editOf(1));
    await user.click(screen.getByRole("button", { name: "Remove saddle.md" }));
    await user.click(send());
    await user.click(editOf(0));
    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));
    const its = [["Tern 3 manual.pdf", EDITED]];
    expect(rows()).toEqual(its);

    refusing.release();

    await screen.findByText("Five newton metres.");
    await settled();
    expect(rows()).toEqual(its);
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 0)).toEqual([POST.id]);
    expect(namedIn(api, 1)).toEqual([RECORDED.manual]);
  });

  it("goes on with what was taken off the question itself, whose own button was pressed while it waited", async () => {
    const refusing = later(REFUSED);
    const { api, user } = await bothReady(
      refusing.answer,
      () => json(200, withDocuments()),
      `/c/${RECORDED.conversation}`,
    );
    api
      .on(DELETE, () => nothing())
      .on(TURNS, refusing.answer, () => streamed("answer.sse"));
    await user.click(editOf(0));
    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );
    await user.click(send());
    await user.click(editOf(0));
    // The new question's, as it was sent naming them.
    expect(rows()).toEqual([
      ["notes.md", EDITED],
      ["a.md", EDITED],
      ["b.md", EDITED],
    ]);
    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));

    refusing.release();

    // The box's words are the edit of the first question again, both of whose documents
    // were taken off by then; and the files that were the box's own are its own again.
    const own = [
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ];
    await waitFor(() => {
      expect(rows()).toEqual(own);
    });
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 1)).toEqual([A, B]);
  });
});

// While a question waits, its own files are the documents of the question on the page, and
// can be taken off that one. Where it turns out not to have arrived, they are the box's
// own again, but for those (ADR 0094).
describe("a file taken off the very question that brought it, which didn't arrive", () => {
  const LOST = (): Response => {
    throw new TypeError("Failed to fetch");
  };
  const REFUSED = () => problem(429, TOO_MANY, { retry_after: 40 });

  it("and was refused is no row when the others are back, not for one draw, and is deleted, and the next Send doesn't name it", async () => {
    const refusing = later(REFUSED);
    const { api, user } = await bothReady(refusing.answer, () =>
      problem(404, "No such conversation."),
    );
    api
      .on(DELETE, () => nothing())
      .on(TURNS, refusing.answer, () => streamed("answer.sse"));
    await ask(user, QUESTION);
    await user.click(editOf(0));
    expect(rows()).toEqual([
      ["a.md", EDITED],
      ["b.md", EDITED],
    ]);
    await user.click(screen.getByRole("button", { name: "Remove a.md" }));
    // The question's still, as far as the page knows: nothing is asked of it.
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);
    const put = putInTheBox();

    refusing.release();

    await waitFor(() => {
      expect(rows()).toEqual([["b.md", "Ready"]]);
    });
    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
    expect(put.join(" ")).toContain("b.mdReady");
    expect(put.join(" ")).not.toContain("a.mdReady");
    expect(box()).toHaveValue(QUESTION);
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 0)).toEqual([A, B]);
    expect(namedIn(api, 1)).toEqual([B]);
    expect(deleted(api)).toEqual([A]);
  });

  it("since its request got no answer is no row either, and is never deleted: the server may store the question yet", async () => {
    const losing = later(LOST);
    // No delete is set up: one made would fail the test.
    const { api, user } = await bothReady(losing.answer, () =>
      problem(404, "No such conversation."),
    );
    await ask(user, QUESTION);
    await user.click(editOf(0));
    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    losing.release();

    await waitFor(() => {
      expect(rows()).toEqual([["b.md", "Ready"]]);
    });
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);

    // Kept with its conversation, it is not deleted with the page either, which deletes the
    // files that no question may have.
    leaveThePage();
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it("is no row either where the read that says so is made at a press on a version, the one after its request having been refused", async () => {
    const versions = [RECORDED.question, "q9"];
    const stored = {
      ...withDocuments(),
      messages: withDocuments().messages.map((message) =>
        message.role === "user" ? amongVersions(message, versions) : message,
      ),
    };
    // No delete is set up: the server may have the question.
    const { api, user } = await bothReady(
      LOST,
      () => json(200, stored),
      `/c/${RECORDED.conversation}`,
    );
    api
      .on(
        CONVERSATION,
        () => json(200, stored),
        // Refused, and so not made again by the page itself, as one that found no server is.
        REFUSED,
        () => json(200, stored),
      )
      .on("PUT /api/conversations/*/branch", () =>
        json(
          200,
          conversation(RECORDED.conversation, [
            amongVersions(question("q9", "Which tyre fits?"), versions),
            answer("a9", "One of 28 inches.", "q9"),
          ]),
        ),
      )
      .on(TURNS, LOST, () => streamed("answer.sse"));
    await ask(user, "And the saddle?");
    // Neither the request nor the read after it says whether the server has the question:
    // the one on the page is the last one, and got no answer.
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", UNANSWERED],
        ["b.md", UNANSWERED],
      ]);
    });
    await user.click(screen.getByRole("button", { name: "Remove a.md" }));
    const put = putInTheBox();

    await user.click(screen.getByRole("button", { name: "Next version" }));

    await screen.findByText("One of 28 inches.");
    expect(rows()).toEqual([["b.md", "Ready"]]);
    expect(put.join(" ")).not.toContain("a.mdReady");
    expect(box()).toHaveValue("And the saddle?");
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 1)).toEqual([B]);
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it("goes with what was taken off the documents of the question it edits, whose edit it is again", async () => {
    const refusing = later(REFUSED);
    const { api, user } = await bothReady(
      refusing.answer,
      () => json(200, withDocuments()),
      `/c/${RECORDED.conversation}`,
    );
    api
      .on(DELETE, () => nothing())
      .on(TURNS, refusing.answer, () => streamed("answer.sse"));
    await user.click(editOf(0));
    await user.click(send());
    await user.click(editOf(0));
    expect(rows()).toEqual([
      ...itsRows(EDITED),
      ["a.md", EDITED],
      ["b.md", EDITED],
    ]);
    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));
    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    refusing.release();

    const left = [
      ["Tern 3 manual.pdf", EDITED],
      ["b.md", "Ready"],
    ];
    await waitFor(() => {
      expect(rows()).toEqual(left);
    });
    // The page's own alone: the other stays the question's.
    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 1)).toEqual([RECORDED.manual, B]);
    expect(deleted(api)).toEqual([A]);
  });
});

// Whose documents they are is worked out at each draw, and none is a row while an answer may
// be on its way, or while the page reads how one ended (ADR 0094).
describe("no row of an earlier question's documents", () => {
  /** Whether the list shows a document of an earlier question's. */
  const comesAlong = () =>
    rows().some(([, said]) => said === UNANSWERED || said === EDITED);

  it("is shown at any draw from the send of a question with files to its answer's end", async () => {
    const writing = sentByHand("answer.sse");
    const { user } = await bothReady(writing.answer);
    await user.type(box(), QUESTION);
    const { seen, stop } = atEachChange(comesAlong);

    await user.click(send());
    await screen.findByRole("list", { name: FILES });
    writing.send(5);
    await screen.findByText(/^Echo: Why/);
    writing.end();
    expect(await screen.findByRole("button", { name: "Send" })).toBeVisible();
    await settled();
    stop();

    expect(seen).not.toHaveLength(0);
    expect(seen).not.toContain(true);
  });

  it("is shown at any draw for a question refused at once, whose own files come back as its own", async () => {
    const reading = later(() => problem(404, "No such conversation."));
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      reading.answer,
    );
    // Given back, they are the page's again, and stay in its box: no delete is set up, and
    // one made would fail the test.
    await user.type(box(), QUESTION);
    const { seen, stop } = atEachChange(comesAlong);

    await user.click(send());
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    // The question is on the page still, with its files, and the server not heard yet.
    expect(screen.getByRole("list", { name: FILES })).toBeVisible();
    await settled();
    reading.release();
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });
    await settled();
    stop();

    expect(seen).not.toHaveLength(0);
    expect(seen).not.toContain(true);
  });

  it.each([
    {
      when: "before the server answered its request",
      answers: () => later(() => streamed("answer.sse")),
    },
    {
      when: "before the first word of its answer",
      answers: () => ({
        answer: heldAfter("answer.sse", 2),
        release: () => undefined,
      }),
    },
  ])(
    "is shown for a question stopped $when until the draw that shows how the server says its turn ended",
    async ({ answers }) => {
      const answering = answers();
      const { api, user } = await bothReady(answering.answer);
      const reading = later(sentWithBoth(api));
      api
        .on(CONVERSATION, sentWithBoth(api, "running"), reading.answer)
        .on(CANCEL, () =>
          json(200, turn({ status: "stopped", finish_reason: null })),
        );
      await user.type(box(), QUESTION);
      const { seen, stop } = atEachChange(() => ({
        along: comesAlong(),
        said: screen.queryByText(STOPPED) !== null,
      }));

      await user.click(send());
      await user.click(await screen.findByRole("button", { name: "Stop" }));
      answering.release();
      await waitFor(() => {
        expect(api.to(CONVERSATION)).toHaveLength(2);
      });
      // Long enough for a page that has drawn the reading's end to say what it says of one.
      await act(async () => {
        await new Promise((done) => {
          setTimeout(done, 100);
        });
      });
      expect(rows()).toEqual([]);
      reading.release();
      await screen.findByText(STOPPED);
      await settled();
      stop();

      expect(rows()).toEqual([
        ["a.md", UNANSWERED],
        ["b.md", UNANSWERED],
      ]);
      // Never the one without the other.
      for (const { along, said } of seen) {
        expect(along).toBe(said);
      }
      expect(seen.at(-1)).toEqual({ along: true, said: true });
    },
  );

  it("is shown while an answer to it is being written that the page reads along with, or looks for, until it is over", async () => {
    timersMovedByTheTest();
    const joining = later(() => nothing());
    const api = fakeApi()
      .on(
        CONVERSATION,
        () => json(200, leftUnanswered(turn({ status: "running" }))),
        () => json(200, leftUnanswered(turn({ status: "running" }))),
        () => json(200, failed()),
      )
      .on("GET /api/conversations/*/turns/*/stream", joining.answer);
    open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    expect(rows()).toEqual([]);

    // There is nothing to read along with: the page looks until it is over.
    joining.release();

    expect(
      await screen.findByText(/^An answer to this is still being written/),
    ).toBeVisible();
    expect(api.to(CONVERSATION)).toHaveLength(2);
    expect(rows()).toEqual([]);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2 * SECOND);
    });

    await waitFor(() => {
      expect(rows()).toEqual(itsRows(UNANSWERED));
    });
  });

  it("is shown for a question sent while the server is still asked how the one before it ended, which names them all the same", async () => {
    const answering = later(() => streamed("answer.sse"));
    // The read that follows the refusal isn't answered before the test is over.
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      unanswered(),
    );
    api.on(
      TURNS,
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      answering.answer,
    );
    await ask(user, QUESTION);
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });
    expect(rows()).toEqual([]);

    await ask(user, "How often is the chain oiled?");

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(2);
    });
    expect(namedIn(api, 1)).toEqual([A, B]);
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "a.md",
      "b.md",
    ]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });
});

describe("the rows of an earlier question's documents", () => {
  it("follow what the conversation ends with, as another version is shown", async () => {
    const versions = [RECORDED.question, "q2"];
    const ends = turn({ status: "stopped", finish_reason: null });
    const first = conversation(
      RECORDED.conversation,
      [amongVersions(recordedQuestion(), versions)],
      ends,
    );
    const second = conversation(
      RECORDED.conversation,
      [
        amongVersions(
          withFiles(question("q2", "Which saddle?"), SADDLE),
          versions,
        ),
      ],
      ends,
    );
    const answered = {
      ...withDocuments(),
      messages: withDocuments().messages.map((message) =>
        message.role === "user" ? amongVersions(message, versions) : message,
      ),
    };
    fakeApi()
      .on(CONVERSATION, () => json(200, first))
      .on(
        "PUT /api/conversations/*/branch",
        () => json(200, second),
        () => json(200, answered),
      );
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(
      screen.getByRole("button", { name: "Remove Tern 3 manual.pdf" }),
    );
    expect(rows()).toEqual([["notes.md", UNANSWERED]]);

    await user.click(screen.getByRole("button", { name: "Next version" }));

    await screen.findByText("Which saddle?");
    expect(rows()).toEqual([["saddle.md", UNANSWERED]]);

    // Answered meanwhile, as by another window: nothing comes along after an answer.
    await user.click(screen.getByRole("button", { name: "Previous version" }));

    await screen.findByRole("article", { name: "Actio" });
    expect(rows()).toEqual([]);
  });

  /** The recorded question with its two documents, and an answer of blank space alone, one
   * of `versions`. */
  const answeredWithNothing = (versions: string[]) =>
    conversation(RECORDED.conversation, [
      recordedQuestion(),
      amongVersions(
        answer(RECORDED.secondAnswer, "\n", RECORDED.question),
        versions,
      ),
    ]);

  it("are there where the conversation ends with that question's one answer, which has nothing to read, and the question sent there names them", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () =>
        json(200, answeredWithNothing([RECORDED.secondAnswer])),
      )
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    expect(rows()).toEqual(itsRows(UNANSWERED));

    await ask(user, "How often is the chain oiled?");

    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api)).toEqual([RECORDED.manual, RECORDED.notes]);
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "Tern 3 manual.pdf",
      "notes.md",
    ]);
  });

  it("are not there where that answer has another version, which the question sent there follows, naming none of them", async () => {
    const versions = [RECORDED.answer, RECORDED.secondAnswer];
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, answeredWithNothing(versions)))
      .on("PUT /api/conversations/*/branch", () =>
        json(200, {
          ...withDocuments(),
          messages: withDocuments().messages.map((message) =>
            message.role === "assistant"
              ? amongVersions(message, versions)
              : message,
          ),
        }),
      )
      .on(TURNS, () =>
        streamed("answer.sse", "01900000-0000-7000-8000-000000000005"),
      );
    const { seen, stop } = atEachChange(() =>
      screen.queryByLabelText("Message") === null ? [] : rows(),
    );
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });

    await ask(user, "And the saddle?");

    await screen.findByText("Echo: Why is the sky blue?");
    stop();
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: "And the saddle?" }],
      },
      parent_id: RECORDED.answer,
      thinking: false,
    });
    // At no draw, from the first one on.
    expect(seen).not.toHaveLength(0);
    expect(seen.flat()).toEqual([]);
  });

  it("are those of the question on the page where the server refused to say how its turn ended, and one taken off is never deleted: the server may have it", async () => {
    const lost = (): Response => {
      throw new TypeError("Failed to fetch");
    };
    // No delete is set up: one made would fail the test.
    const { api, user } = await bothReady(lost, () =>
      problem(429, TOO_MANY, { retry_after: 40 }),
    );
    api.on(TURNS, lost, () => streamed("answer.sse"));

    await ask(user, QUESTION);

    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", UNANSWERED],
        ["b.md", UNANSWERED],
      ]);
    });
    await user.click(screen.getByRole("button", { name: "Remove a.md" }));
    expect(rows()).toEqual([["b.md", UNANSWERED]]);
    await ask(user, "How often is the chain oiled?");
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 1)).toEqual([B]);
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it("are not there while the page keeps trying to ask how its turn ended, and a question sent then names them all", async () => {
    const lost = (): Response => {
      throw new TypeError("Failed to fetch");
    };
    const { api, user } = await bothReady(lost, lost);
    api.on(TURNS, lost, () => streamed("answer.sse"));

    await ask(user, QUESTION);

    // No server answers: the page is as unsure of the question as while it first asked.
    await screen.findByText(KEEPS_TRYING);
    await settled();
    expect(rows()).toEqual([]);
    await ask(user, "How often is the chain oiled?");
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api, 1)).toEqual([A, B]);
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it("come in the very draw that shows what the page read once a server answered it again: none before, and no draw without them after", async () => {
    const lost = (): Response => {
      throw new TypeError("Failed to fetch");
    };
    const { api, user } = await bothReady(lost, lost);
    await ask(user, QUESTION);
    await screen.findByText(KEEPS_TRYING);
    await settled();
    expect(rows()).toEqual([]);
    const { seen, stop } = atEachChange(() => ({
      trying: screen.queryByText(KEEPS_TRYING) !== null,
      ended: screen.queryByText(STOPPED) !== null,
      rows: rows(),
    }));
    // The server has the question, whose turn was stopped elsewhere.
    api.on(CONVERSATION, sentWithBoth(api));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(SECOND);
    });
    await screen.findByText(STOPPED);
    await settled();
    stop();

    // The notice of the read that failed goes, how the turn ended is said, and the rows
    // come, all in one change of the page.
    const both = [
      ["a.md", UNANSWERED],
      ["b.md", UNANSWERED],
    ];
    const shown = seen.findIndex(({ trying }) => !trying);
    expect(shown).toBeGreaterThan(-1);
    for (const change of seen.slice(0, shown)) {
      expect(change).toEqual({ trying: true, ended: false, rows: [] });
    }
    for (const change of seen.slice(shown)) {
      expect(change).toEqual({ trying: false, ended: true, rows: both });
    }
  });

  it("are not there for a document that is a file of the box's own too, which came back from a question the server stored after all: one row, and taken off, none", async () => {
    // The first request gets no answer, and the read after it doesn't find the question.
    // The server stores it then, as the read after the second one's refusal says.
    const { api, user } = await bothReady(
      (): Response => {
        throw new TypeError("Failed to fetch");
      },
      () => problem(404, "No such conversation."),
    );
    await ask(user, QUESTION);
    const own = [
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ];
    await waitFor(() => {
      expect(rows()).toEqual(own);
    });
    api.on(CONVERSATION, sentWithBoth(api)).on(
      TURNS,
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => streamed("answer.sse"),
    );
    await user.click(send());
    // The first question, with its two files, and the box's own, which are the same.
    await screen.findByText(STOPPED);
    expect(filesIn(screen.getByRole("list", { name: FILES }))).toEqual([
      "a.md",
      "b.md",
    ]);
    expect(rows()).toEqual(own);
    expect(lines()[1]).toBe("");

    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    expect(rows()).toEqual([["b.md", "Ready"]]);
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    // As the page had them, each once.
    expect(namedIn(api, 1)).toEqual([A, B]);
    expect(namedIn(api, 2)).toEqual([B]);
    // No delete is set up either: one made would fail the test.
    expect(api.to(DELETE)).toHaveLength(0);
  });
});

// A question sent where the conversation ends with one that was answered before follows the
// newest of its answers, which the server is asked to show first (ADR 0093).
describe("a question that follows an answer the server is asked to show first", () => {
  const BRANCH = "PUT /api/conversations/*/branch";

  /** The recorded question left at the conversation's end by a try that was stopped, with
   * the answer it had. */
  const leftOpen = () =>
    answeredBefore(
      leftUnanswered(turn({ status: "stopped", finish_reason: null })),
      [RECORDED.answer],
    );

  // The last question's documents are no rows of the box (`bothReady` finds its own two
  // alone): a question sent there takes no place, and brings none of them (ADR 0094).
  it("names its own files alone, which are the box's only rows, and stay there until that answer is shown", async () => {
    const showing = later(() => json(200, withDocuments()));
    const answering = later(() =>
      streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
    );
    const { api, user } = await bothReady(
      answering.answer,
      () => json(200, leftOpen()),
      `/c/${RECORDED.conversation}`,
    );
    api.on(BRANCH, showing.answer);

    await ask(user, "And the saddle?");

    await waitFor(() => {
      expect(api.to(BRANCH)).toHaveLength(1);
    });
    await settled();
    expect(rows()).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);

    showing.release();

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(namedIn(api)).toEqual([A, B]);
    expect(rows()).toEqual([]);
    // Each question has its own under it.
    expect(
      screen.getAllByRole("list", { name: FILES }).map((list) => filesIn(list)),
    ).toEqual([
      ["Tern 3 manual.pdf", "notes.md"],
      ["a.md", "b.md"],
    ]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });

  it("isn't sent where a file was attached meanwhile that is still being uploaded, and the box keeps both", async () => {
    timersMovedByTheTest();
    const showing = later(() => json(200, withDocuments()));
    const upload = later(() => json(201, uploaded(A, "a.md")));
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen()))
      .on(BRANCH, showing.answer)
      // No delete is set up: one made would fail the test.
      .on(UPLOAD, upload.answer);
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await ask(user, "And the saddle?");
    await attach(user, file("a.md"));
    expect(rows()).toEqual([["a.md", "Uploading…"]]);

    showing.release();

    // The answer is shown, by which the question would have been sent. No turn is set up:
    // one asked for would fail the test.
    expect(
      await screen.findByRole("article", { name: "Actio" }),
    ).toBeInTheDocument();
    await settled();
    expect(api.to(TURNS)).toHaveLength(0);
    expect(rows()).toEqual([["a.md", "Uploading…"]]);
    expect(box()).toHaveValue("And the saddle?");
    expect(send()).toBeDisabled();
  });

  /** The recorded conversation, whose answer was followed by another question, "And the
   * post?", with `count` documents, `part 1.md`, `part 2.md`…, which got no answer: what
   * the server shows for that answer. */
  function goesOn(count: number): Conversation {
    return conversation(
      RECORDED.conversation,
      [
        ...withDocuments().messages,
        withFiles(
          question("q2", "And the post?", RECORDED.answer),
          ...Array.from({ length: count }, (_, at) =>
            uploaded(`D${String(at + 1)}`, `part ${String(at + 1)}.md`, {
              state: "ready",
            }),
          ),
        ),
      ],
      turn({ status: "stopped", finish_reason: null }),
    );
  }

  it.each([10, 2])(
    "is sent also where that answer's branch goes on and ends with a question that got no answer and brought %d files, none of which is a row, or counted, for one draw",
    async (count) => {
      timersMovedByTheTest();
      const answering = later(() =>
        streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
      );
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, leftOpen()))
        .on(BRANCH, () => json(200, goesOn(count)))
        .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
        .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md", { state: "ready" })))
        .on(TURNS, answering.answer);
      const user = open(`/c/${RECORDED.conversation}`);
      await screen.findByRole("list", { name: FILES });
      await attach(user, file("a.md"));
      await waitFor(() => {
        expect(rows()).toEqual([["a.md", "Reading…"]]);
      });
      await pastTheNextLook();
      await waitFor(() => {
        expect(rows()).toEqual([["a.md", "Ready"]]);
      });
      await user.type(box(), "And the saddle?");
      const { seen, stop } = atEachChange(() => ({
        rows: rows(),
        along: lines()[1],
      }));
      const put = putInTheBox();

      await user.click(send());

      await waitFor(() => {
        expect(api.to(TURNS)).toHaveLength(1);
      });
      expect(api.to(TURNS)[0]?.body).toEqual({
        message: {
          id: expect.any(String) as unknown,
          parts: [{ type: "text", text: "And the saddle?" }],
          documents: [A],
        },
        parent_id: RECORDED.answer,
        thinking: false,
      });
      answering.release();
      await screen.findByText("Echo: Why is the sky blue?");
      await settled();
      stop();

      // Until it is sent, the box's own row alone; and then none.
      const own = [["a.md", "Ready"]];
      for (const { rows: shown, along } of seen) {
        expect([own, []]).toContainEqual(shown);
        expect(along).toBe("");
      }
      expect(seen.at(-1)?.rows).toEqual([]);
      // Nor between two draws that the browser tells of as one.
      expect(put.join(" ")).not.toMatch(/last question|along/);
    },
  );

  it("isn't sent where a file attached meanwhile is still being uploaded, and the files of the question that answer's branch ends with come along then", async () => {
    timersMovedByTheTest();
    const showing = later(() => json(200, goesOn(2)));
    fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen()))
      .on(BRANCH, showing.answer)
      .on(UPLOAD, unanswered());
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await ask(user, "And the saddle?");
    await attach(user, file("a.md"));
    expect(rows()).toEqual([["a.md", "Uploading…"]]);

    showing.release();

    // No turn is set up: one asked for would fail the test.
    await screen.findByText("And the post?");
    await waitFor(() => {
      expect(rows()).toEqual([
        ["part 1.md", UNANSWERED],
        ["part 2.md", UNANSWERED],
        ["a.md", "Uploading…"],
      ]);
    });
    expect(lines()[1]).toBe(
      "2 files of your last question, which got no answer, come along.",
    );
    expect(box()).toHaveValue("And the saddle?");
  });

  it("gives way to an edit that is sent while the server is still asked: the files of the question that edit leaves at the end are rows, without that answer", async () => {
    // The branch isn't shown before the test is over.
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, leftOpen()))
      .on(BRANCH, unanswered())
      .on(TURNS, () => streamed("no_words.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await ask(user, "And the saddle?");
    await waitFor(() => {
      expect(api.to(BRANCH)).toHaveLength(1);
    });

    // The reader edits the question instead and sends that, which takes the question's
    // place by the ordinary way; and its model gives no answer.
    await user.click(editOf(0));
    expect(rows()).toEqual(itsRows(EDITED));
    await user.click(send());
    expect(await screen.findByText("The model gave no answer.")).toBeVisible();

    // The new question is the last one, and got no answer: its files come along with the
    // next one, though the server never said what the first Send asked of it.
    await waitFor(() => {
      expect(rows()).toEqual(itsRows(UNANSWERED));
    });
    expect(api.to(TURNS)).toHaveLength(1);
    expect(api.to(BRANCH)).toHaveLength(1);
  });
});

describe("Remove", () => {
  it.each([
    ["is answered", () => nothing()],
    [
      "is answered 404",
      () => problem(404, "You have no document with this id."),
    ],
    [
      "gets no answer",
      (): Response => {
        throw new TypeError("Failed to fetch");
      },
    ],
  ])(
    "takes the row off at once, deletes its document, puts the keyboard on the box, and says nothing when the delete %s",
    async (_, answer) => {
      const removal = later(answer);
      const api = fakeApi()
        .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
        .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")))
        .on(DELETE, removal.answer);
      const user = open();
      await attach(user, file("a.md"));
      await waitFor(() => {
        expect(rows()).toEqual([["a.md", "Reading…"]]);
      });

      await user.click(screen.getByRole("button", { name: "Remove a.md" }));

      // Not waited for.
      expect(rows()).toEqual([]);
      expect(box()).toHaveFocus();
      await waitFor(() => {
        expect(deleted(api)).toEqual([A]);
      });

      removal.release();
      await settled();

      expect(spoken()).toEqual([]);
      expect(box()).toHaveFocus();
    },
  );

  it("gives up an upload under way, sends no delete for it, never sends a file waiting for its upload, and begins the next one's", async () => {
    const api = fakeApi()
      .on(UPLOAD, unanswered(), () => json(201, uploaded(B, "c.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(B, "c.md")))
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"), file("b.md"), file("c.md"));
    expect(rows()).toEqual([
      ["a.md", "Uploading…"],
      ["b.md", "Waiting to upload…"],
      ["c.md", "Waiting to upload…"],
    ]);

    await user.click(screen.getByRole("button", { name: "Remove b.md" }));
    await settled();
    expect(named(api)).toEqual(["a.md"]);

    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    expect(api.to(UPLOAD)[0]?.signal?.aborted).toBe(true);
    await waitFor(() => {
      expect(rows()).toEqual([["c.md", "Reading…"]]);
    });
    expect(named(api)).toEqual(["a.md", "c.md"]);
    expect(api.to(DELETE)).toHaveLength(0);
  });

  it("deletes a file whose upload was answered after all, once it was taken off", async () => {
    // An answer that came as the upload was given up: the request ignores its signal.
    const upload = later(() => json(201, uploaded(A, "a.md")));
    const api = fakeApi()
      .on(UPLOAD, upload.answer)
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));

    await user.click(screen.getByRole("button", { name: "Remove a.md" }));

    expect(api.to(UPLOAD)[0]?.signal?.aborted).toBe(true);
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);

    upload.release();

    // Its id known now, it is deleted, and nothing comes back.
    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
    expect(rows()).toEqual([]);
  });

  it("of a file never uploaded sends nothing", async () => {
    // Neither an upload nor a delete is set up: one made would fail the test.
    fakeApi().on(DOCUMENTS, () =>
      json(200, documentList([], { bytes_at_most: 10 })),
    );
    const user = open();
    await attach(user, file("big.md", "x".repeat(11)));

    await user.click(screen.getByRole("button", { name: "Remove big.md" }));

    expect(rows()).toEqual([]);
    expect(box()).toHaveFocus();
    await settled();
  });
});

describe("the question's number of files", () => {
  it("is ten: an eleventh file is not uploaded and says so, and with a row taken off, a file chosen next is", async () => {
    const names = Array.from(
      { length: 12 },
      (_, at) => `part ${String(at + 1)}.md`,
    );
    const ids = names.map(
      (_, at) =>
        `01900000-0000-7000-8000-0000000001${String(at).padStart(2, "0")}`,
    );
    const documents = names.map((name, at) => uploaded(ids[at] ?? "", name));
    // The eleventh is never uploaded: the eleventh upload is the twelfth file's.
    const answers = documents
      .filter((_, at) => at !== 10)
      .map((document) => () => json(201, document));
    const api = fakeApi()
      .on(UPLOAD, ...answers)
      .on(DOCUMENTS, ...looksSay(...documents))
      .on(DELETE, () => nothing());
    const user = open();

    await attach(user, ...names.slice(0, 11).map((name) => file(name)));

    await waitFor(() => {
      expect(rows().slice(0, 10)).toEqual(
        names.slice(0, 10).map((name) => [name, "Reading…"]),
      );
    });
    expect(rows()[10]).toEqual([
      "part 11.md",
      "Not uploaded: a question brings 10 files at the most.",
    ]);
    expect(named(api)).toEqual(
      names.slice(0, 10).map((name) => encodeURIComponent(name)),
    );

    await user.click(screen.getByRole("button", { name: "Remove part 3.md" }));
    await waitFor(() => {
      expect(deleted(api)).toEqual([ids[2]]);
    });
    await attach(user, file("part 12.md"));

    await waitFor(() => {
      expect(rows().at(-1)).toEqual(["part 12.md", "Reading…"]);
    });
    expect(named(api).at(-1)).toBe("part%2012.md");
    expect(api.to(UPLOAD)).toHaveLength(11);
  });

  /** The recorded conversation, whose question brought `count` documents instead of two:
   * their ids `D1`, `D2`…, and their names `part 1.md`, `part 2.md`… */
  function withMany(count: number): Conversation {
    const stored = withDocuments();
    const documents = Array.from({ length: count }, (_, at) =>
      uploaded(`D${String(at + 1)}`, `part ${String(at + 1)}.md`, {
        state: "ready",
      }),
    );
    return {
      ...stored,
      messages: stored.messages.map((message) =>
        message.role === "user" ? withFiles(message, ...documents) : message,
      ),
    };
  }

  it("counts the files that come along: past ten in all Send waits, and says so, until some are taken off, and what is sent is every row that is left", async () => {
    const { api, user } = await bothReady(
      () => streamed("answer.sse"),
      () => json(200, withMany(10)),
      `/c/${RECORDED.conversation}`,
    );
    expect(send()).not.toHaveAttribute("title");

    await user.click(editOf(0));

    // Each of the twelve is there.
    expect(rows()).toHaveLength(12);
    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("title", TEN_AT_MOST);
    await user.keyboard("{Enter}");
    expect(api.to(TURNS)).toHaveLength(0);
    expect(box()).toHaveValue(QUESTION);

    await user.click(screen.getByRole("button", { name: "Remove part 2.md" }));
    expect(send()).toHaveAttribute("title", TEN_AT_MOST);
    await user.click(screen.getByRole("button", { name: "Remove part 9.md" }));

    expect(send()).toBeEnabled();
    expect(send()).not.toHaveAttribute("title");
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(namedIn(api)).toEqual([
      ..."D1 D3 D4 D5 D6 D7 D8 D10".split(" "),
      A,
      B,
    ]);
  });

  it("counts them at a choice too: a file chosen past ten in all is not uploaded, and says so", async () => {
    const api = fakeApi()
      .on(CONVERSATION, () => json(200, withMany(9)))
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")))
      .on(DELETE, () => nothing());
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    await user.click(editOf(0));

    await attach(user, file("a.md"), file("b.md"));

    await waitFor(() => {
      expect(rows().slice(-2)).toEqual([
        ["a.md", "Reading…"],
        ["b.md", "Not uploaded: a question brings 10 files at the most."],
      ]);
    });
    expect(named(api)).toEqual(["a.md"]);
  });
});

describe("files left behind", () => {
  /** A guest whose a.md is ready, and whose b.md is being uploaded, with no answer. */
  async function oneReadyOneUploading(): Promise<{
    api: FakeApi;
    user: UserEvent;
  }> {
    timersMovedByTheTest();
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")), unanswered())
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md", { state: "ready" })))
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"), file("b.md"));
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Reading…"],
        ["b.md", "Uploading…"],
      ]);
    });
    await pastTheNextLook();
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Uploading…"],
      ]);
    });
    return { api, user };
  }

  // What becomes of them when the conversation is next there is draft.test.tsx's.
  it("with their conversation are kept with it, and none is deleted, but an upload under way is given up", async () => {
    const { api, user } = await oneReadyOneUploading();

    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Log in" }),
    );
    await screen.findByLabelText("Email address");

    expect(api.to(UPLOAD)[1]?.signal?.aborted).toBe(true);
    await settled();
    expect(deleted(api)).toEqual([]);
    expect(api.to(UPLOAD)).toHaveLength(2);
  });

  it.each([
    { how: "left for good", persisted: false },
    { how: "kept in the back/forward cache", persisted: true },
  ])(
    "with the page $how are deleted by a request that outlives it, or not at all",
    async ({ persisted }) => {
      const { api } = await oneReadyOneUploading();

      act(() => {
        window.dispatchEvent(
          new PageTransitionEvent("pagehide", { persisted }),
        );
      });
      await settled();

      if (persisted) {
        expect(api.to(DELETE)).toHaveLength(0);
      } else {
        await waitFor(() => {
          expect(deleted(api)).toEqual([A]);
        });
        expect(api.to(DELETE)[0]?.keepalive).toBe(true);
      }
      // Nothing else goes: the rows stay, as they were.
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Uploading…"],
      ]);
    },
  );

  it("are never deleted once their question was sent, also when the conversation is left while its answer is on its way", async () => {
    const writing = sentByHand("answer.sse");
    const { api, user } = await bothReady(writing.answer);
    await ask(user, QUESTION);
    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    // Files can be attached while an answer is written.
    expect(screen.getByRole("button", { name: "Attach files" })).toBeEnabled();

    await user.click(screen.getByRole("button", { name: "New chat" }));

    await screen.findByText("What would you like to know?");
    await settled();
    // No delete is set up: one made would fail the test too.
    expect(api.to(DELETE)).toHaveLength(0);

    // Nor when the page is left for good, which deletes the files that no question has: a
    // conversation that leaves deletes none of any kind.
    leaveThePage();
    await settled();
    expect(api.to(DELETE)).toHaveLength(0);
  });
});

describe("what a screen reader is told", () => {
  it("is that a file is ready, by its name, once, and nothing while it is uploaded and read", async () => {
    timersMovedByTheTest();
    const upload = later(() => json(201, uploaded(A, "a.md")));
    fakeApi()
      .on(UPLOAD, upload.answer)
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        () =>
          json(
            200,
            documentList([uploaded(A, "a.md", { state: "embedding" })]),
          ),
        () =>
          json(200, documentList([uploaded(A, "a.md", { state: "ready" })])),
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));
    expect(told()).toBe("");

    upload.release();
    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Reading…"]]);
    });
    expect(told()).toBe("");
    await pastTheNextLook();
    await waitFor(() => {
      expect(told()).toBe("");
    });

    await pastTheNextLook();

    await waitFor(() => {
      expect(rows()).toEqual([["a.md", "Ready"]]);
    });
    expect(told()).toBe("a.md is ready.");
  });

  it("is that a file can't be sent, by its name, and why", async () => {
    fakeApi().on(DOCUMENTS, () =>
      json(200, documentList([], { bytes_at_most: 10 })),
    );
    const user = open();

    await attach(user, file("big.md", "x".repeat(11)));

    expect(told()).toBe(
      "big.md can’t be sent. Too large: a file may be 0.00001 MB at the most.",
    );
  });

  // A screen reader says nothing of a line whose words are put into it again. So every
  // sentence is another one than the words that were there, whatever the files are called.
  it("is which of two files of one name became ready, by its place in the list, as each does", async () => {
    timersMovedByTheTest();
    const reading = { state: "embedding" } as const;
    const ready = { state: "ready" } as const;
    fakeApi()
      .on(
        UPLOAD,
        () => json(201, uploaded(A, "care.md", reading)),
        () => json(201, uploaded(B, "care.md", reading)),
      )
      .on(
        DOCUMENTS,
        () => json(200, documentList()),
        () =>
          json(
            200,
            documentList([
              uploaded(A, "care.md", ready),
              uploaded(B, "care.md", reading),
            ]),
          ),
        () =>
          json(
            200,
            documentList([
              uploaded(A, "care.md", ready),
              uploaded(B, "care.md", ready),
            ]),
          ),
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("care.md"), file("care.md"));
    await waitFor(() => {
      expect(rows()).toEqual([
        ["care.md", "Reading…"],
        ["care.md", "Reading…"],
      ]);
    });

    await pastTheNextLook();
    await waitFor(() => {
      expect(told()).toBe("care.md, file 1 of 2, is ready.");
    });

    await pastTheNextLook();
    await waitFor(() => {
      expect(told()).toBe("care.md, file 2 of 2, is ready.");
    });
  });

  it("is that a file can't be sent, at each choice of it, and nothing of it once it is taken off", async () => {
    fakeApi().on(DOCUMENTS, () =>
      json(200, documentList([], { bytes_at_most: 10 })),
    );
    const user = open();
    const big = file("big.md", "x".repeat(11));
    const why = "Too large: a file may be 0.00001 MB at the most.";

    await attach(user, big);
    expect(told()).toBe(`big.md can’t be sent. ${why}`);

    await attach(user, big);
    expect(told()).toBe(`big.md, file 2 of 2, can’t be sent. ${why}`);

    const [first] = screen.getAllByRole("button", { name: "Remove big.md" });
    if (first === undefined) {
      throw new Error("the list has no row");
    }
    await user.click(first);
    expect(rows()).toHaveLength(1);
    expect(told()).toBe("");

    // The same place, and the same words: they come into an empty line.
    await attach(user, big);
    expect(told()).toBe(`big.md, file 2 of 2, can’t be sent. ${why}`);
  });

  it("is nothing of the files once a file begins to come", async () => {
    timersMovedByTheTest();
    const second = later(() => json(201, uploaded(B, "b.md")));
    fakeApi()
      .on(
        UPLOAD,
        () => json(201, uploaded(A, "a.md", { state: "ready" })),
        second.answer,
      )
      .on(DELETE, () => nothing());
    const user = open();
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(told()).toBe("a.md is ready.");
    });

    await attach(user, file("b.md"));

    expect(rows()).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Uploading…"],
    ]);
    expect(told()).toBe("");
    second.release();
  });

  it("is nothing of the files of a question that was sent, nor as they come back from one that was refused", async () => {
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => problem(404, "No such conversation."),
    );
    api.on(DELETE, () => nothing());
    expect(told()).toBe(
      "a.md, file 1 of 2, is ready. b.md, file 2 of 2, is ready.",
    );
    await user.type(box(), QUESTION);
    const { seen, stop } = atEachChange(
      () => [rows().length, told()] as [number, string | undefined],
    );

    await user.click(send());

    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });
    await settled();
    stop();
    // The rows went, and came back, and the line said nothing from the send on.
    const gone = seen.findIndex(([count]) => count === 0);
    expect(gone).toBeGreaterThan(-1);
    expect(seen.slice(gone).some(([count]) => count === 2)).toBe(true);
    expect(new Set(seen.slice(gone).map(([, words]) => words))).toEqual(
      new Set([""]),
    );
  });

  it("is nothing of a file that came while the question before it was asked, once that question's files stand before it again", async () => {
    const refused = later(() => problem(429, TOO_MANY, { retry_after: 40 }));
    const { api, user } = await bothReady(refused.answer, () =>
      problem(404, "No such conversation."),
    );
    api.on(DELETE, () => nothing());
    await user.type(box(), QUESTION);
    await user.click(send());
    await waitFor(() => {
      expect(rows()).toEqual([]);
    });
    // While the server is asked: a file of a byte more than one may be, said at once, alone
    // in the list.
    await attach(user, file("big.md", "x".repeat(10_000_001)));
    expect(told()).toMatch(/^big\.md can’t be sent\. Too large/);

    refused.release();

    await waitFor(() => {
      expect(rows().map(([name]) => name)).toEqual(["a.md", "b.md", "big.md"]);
    });
    // The third of three now, which the line's words didn't say.
    expect(told()).toBe("");
  });

  it("is where a file stands in the whole list, the files that come along before it, and nothing of it once those come or go", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(DOCUMENTS, () => json(200, documentList([], { bytes_at_most: 10 })));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    const big = file("big.md", "x".repeat(11));
    const why = "Too large: a file may be 0.00001 MB at the most.";
    await user.click(editOf(0));
    await attach(user, big);
    expect(rows()).toHaveLength(3);
    expect(told()).toBe(`big.md, file 3 of 3, can’t be sent. ${why}`);

    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));
    expect(told()).toBe("");

    await user.click(screen.getByRole("button", { name: "Remove big.md" }));
    await attach(user, big);
    expect(told()).toBe(`big.md, file 2 of 2, can’t be sent. ${why}`);

    await user.click(screen.getByRole("button", { name: "Cancel the edit" }));
    expect(rows()).toHaveLength(1);
    expect(told()).toBe("");

    // The second of two again, by other rows, and so the same words.
    await attach(user, big);
    expect(rows()).toHaveLength(2);
    expect(told()).toBe(`big.md, file 2 of 2, can’t be sent. ${why}`);
  });

  it("is how many files come along with an edit, in a line of its own that is there from the box's first render: as they come, as one is taken off, and not at a look", async () => {
    timersMovedByTheTest();
    fakeApi()
      .on(CONVERSATION, () => json(200, withDocuments()))
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")), () =>
        json(200, documentList([uploaded(A, "a.md", { state: "ready" })])),
      )
      .on(DELETE, () => nothing());
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    const [, line] = within(form()).getAllByRole("status");
    expect(lines()).toEqual(["", ""]);

    await user.click(editOf(0));

    expect(lines()).toEqual([
      "",
      "2 files of the question you’re editing come along.",
    ]);
    // The same element: what comes into it is said.
    expect(within(form()).getAllByRole("status")[1]).toBe(line);

    // A file of the box's own changes nothing of it, chosen, looked at or ready.
    const { seen, stop } = atEachChange(() => lines()[1]);
    await attach(user, file("a.md"));
    await waitFor(() => {
      expect(rows().at(-1)).toEqual(["a.md", "Reading…"]);
    });
    await pastTheNextLook();
    await pastTheNextLook();
    await waitFor(() => {
      expect(told()).toBe("a.md, file 3 of 3, is ready.");
    });
    stop();
    expect([...new Set(seen)]).toEqual([
      "2 files of the question you’re editing come along.",
    ]);

    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));

    expect(lines()).toEqual([
      "",
      "1 file of the question you’re editing comes along.",
    ]);

    await user.click(screen.getByRole("button", { name: "Cancel the edit" }));

    expect(lines()).toEqual(["", ""]);
  });

  it("is how many files come along from the conversation's last question, which got no answer, until the next one is sent", async () => {
    fakeApi()
      .on(CONVERSATION, () => json(200, failed()))
      .on(TURNS, () => streamed("answer.sse"));
    const user = open(`/c/${RECORDED.conversation}`);
    await screen.findByRole("list", { name: FILES });
    expect(lines()).toEqual([
      "",
      "2 files of your last question, which got no answer, come along.",
    ]);

    await user.click(screen.getByRole("button", { name: "Remove notes.md" }));

    expect(lines()).toEqual([
      "",
      "1 file of your last question, which got no answer, comes along.",
    ]);

    await ask(user, QUESTION);

    await screen.findByText("Echo: Why is the sky blue?");
    expect(lines()).toEqual(["", ""]);
  });
});
