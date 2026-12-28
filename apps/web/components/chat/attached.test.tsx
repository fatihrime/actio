// Files attached to a question in its box (ADR 0061), driven as a person would, against
// the fake API (tests/fake-api.ts): chosen in the browser's own chooser, uploaded one at
// a time, read by the server, which the page looks at every second, sent with their
// question, and deleted by the page when they won't be. What each row says, as plain
// values, is lib/chat/attached.test.ts's. Then, once the question is sent, its files
// under it, and the documents a question names again in the place of one that got no
// answer (ADR 0062), and of one that it edits (ADR 0093).
//
// No test here can read a file's bytes from a request: a `File` of the simulated page
// reaches Node's `Request` as the 13 bytes "[object File]", its headers as they were
// written. That a file's bytes arrive is e2e/attach.spec.ts's.
import { act, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type {
  Conversation,
  StoredMessage,
  Turn,
  UploadedDocument,
} from "@/lib/api/client";
import { LOOK_EVERY_MS } from "@/lib/chat/attached";
import { NOT_KEPT } from "@/lib/chat/outcomes";
import { GIVEN_UP_AFTER_MS } from "@/lib/chat/turns";
import { SECOND } from "@/tests/clock";
import {
  amongVersions,
  answeredBefore,
  conversation,
  documentList,
  fakeApi,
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
const TOO_MANY = "Too many messages in a short time. Try again in 40 seconds.";
const NOT_A_KIND =
  "Actio reads PDF, Word (.docx), Markdown and plain text files. This file is none of these.";
const NEEDS_A_SESSION =
  "This needs a session. Start one with POST /api/session/guest.";
const GONE =
  "No longer kept: a file waits an hour for its question. Attach it again.";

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

/** What the box's status line tells a screen reader. */
function told(): string {
  return within(form()).getByRole("status").textContent;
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
    await screen.findByText("Answered by Qwen 3.5 4B.");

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
    await screen.findByText("Answered by Qwen 3.5 4B.");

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
    const api = fakeApi()
      .on(UPLOAD, () => json(201, uploaded(A, "a.md")))
      .on(DOCUMENTS, ...looksSay(uploaded(A, "a.md")))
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

    await user.click(screen.getByRole("button", { name: "New chat" }));

    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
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
          "Not uploaded: your plan keeps 5 files at once. Take a file off this question, or delete a conversation whose questions brought files.",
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
 * test's own. Nothing is set up to delete them: once sent they are the server's, and
 * the page deletes none. */
async function bothReady(
  turn: Answer,
  conversation?: Answer,
  at = "/",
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
      ["a.md", "Reading…"],
      ["b.md", "Reading…"],
    ]);
  });
  await pastTheNextLook();
  await waitFor(() => {
    expect(rows()).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);
  });
  return { api, user };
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
    api
      .on("PUT /api/conversations/*/branch", () =>
        json(200, reworded("q1", "Which tyre?")),
      )
      // As the page leaves, once the test is over: they were never sent.
      .on(DELETE, () => nothing());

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

    expect(await screen.findByText(TOO_MANY)).toBeInTheDocument();
    expect(rows()).toEqual([]);
    await waitFor(() => {
      expect(api.to(CONVERSATION)).toHaveLength(1);
    });

    read.release();

    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });
    expect(box()).toHaveValue(QUESTION);
    // Given back, they are the page's again, to delete when the conversation goes.
    api.on(DELETE, () => nothing());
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
    expect(await screen.findByText(TOO_MANY)).toBeInTheDocument();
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
    // The three are the page's, to delete when the conversation goes.
    api.on(DELETE, () => nothing());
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
    // a.md is the page's again, to delete when the conversation goes; b.md the server
    // no longer has.
    api.on(DELETE, () => nothing());
  });

  it("refused: its files are the page's again, one taken off is deleted, and the other with its conversation", async () => {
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

    await waitFor(() => {
      expect(deleted(api)).toEqual([A, B]);
    });
  });

  // Stop pressed before the server has answered the question's request: the page gives
  // the request up only once the server has answered it (ADR 0022, revision "a
  // question's request is given up only once the server has answered it").
  it("stopped before the server answered its request is stopped there, and none of its files comes back, or is deleted", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { api, user } = await bothReady(answering.answer);
    const withItsTurn = (status: "running" | "stopped") => (call: Call) =>
      json(
        200,
        conversation(
          call.path.split("/")[3] ?? "",
          [
            question(
              (api.to(TURNS)[0]?.body as { message: { id: string } }).message
                .id,
              QUESTION,
            ),
          ],
          turn({ status, finish_reason: null, credits: null }),
        ),
      );
    api
      .on(CONVERSATION, withItsTurn("running"), withItsTurn("stopped"))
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

    expect(
      await screen.findByText(
        "This answer was stopped before it was finished.",
      ),
    ).toBeInTheDocument();
    expect(api.to(CANCEL)).toHaveLength(1);
    expect(rows()).toEqual([]);
    expect(box()).toHaveValue("");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    await settled();

    // No delete is set up: one made would fail the test too.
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

    expect(await screen.findByText(TOO_MANY)).toBeInTheDocument();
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

// The API answers a question from the documents attached on its own branch alone, and a
// question that takes the place of one that got no answer begins a branch beside that
// one's: the page names that one's documents again (ADR 0062).
describe("a question that takes the place of one that got no answer", () => {
  it.each([
    {
      how: "failed",
      ended: turn({ status: "failed", error: "model_error" }),
    },
    {
      how: "was stopped",
      ended: turn({ status: "stopped", finish_reason: null }),
    },
  ])(
    "whose turn $how, as the conversation's read says it, names its documents again, which stand under the new question at once",
    async ({ ended }) => {
      const answering = later(() => streamed("answer.sse"));
      const api = fakeApi()
        .on(CONVERSATION, () => json(200, leftUnanswered(ended)))
        .on(TURNS, answering.answer);
      const user = open(`/c/${RECORDED.conversation}`);
      await screen.findByRole("list", { name: FILES });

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
      // documents under it, and none of them a row of the box.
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

  it("names its own files' documents first, then those of the question whose place it takes", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { api, user } = await bothReady(
      answering.answer,
      () =>
        json(
          200,
          leftUnanswered(turn({ status: "failed", error: "model_error" })),
        ),
      `/c/${RECORDED.conversation}`,
    );

    await ask(user, QUESTION);

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(namedIn(api)).toEqual([A, B, RECORDED.manual, RECORDED.notes]);
    const asked = screen.getByRole("article", { name: "You" });
    const files = screen.getByRole("list", { name: FILES });
    expect(asked.nextElementSibling).toBe(files);
    expect(filesIn(files)).toEqual([
      "a.md",
      "b.md",
      "Tern 3 manual.pdf",
      "notes.md",
    ]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });

  it("and is refused brings its own files back alone: the earlier question's are no rows, stand under that question again, and are never deleted", async () => {
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () =>
        json(
          200,
          leftUnanswered(turn({ status: "failed", error: "model_error" })),
        ),
      `/c/${RECORDED.conversation}`,
    );
    api.on(DELETE, () => nothing());

    await ask(user, "How often is the chain oiled?");

    // The server kept nothing of the new question: its words and its own two files are
    // back, and the two it named again are no rows of the box.
    await waitFor(() => {
      expect(rows()).toEqual([
        ["a.md", "Ready"],
        ["b.md", "Ready"],
      ]);
    });
    expect(namedIn(api)).toEqual([A, B, RECORDED.manual, RECORDED.notes]);
    expect(box()).toHaveValue("How often is the chain oiled?");
    // The read that followed shows the earlier question again, its files under it.
    const asked = screen.getByRole("article", { name: "You" });
    expect(asked).toHaveTextContent(QUESTION);
    const files = screen.getByRole("list", { name: FILES });
    expect(asked.nextElementSibling).toBe(files);
    expect(filesIn(files)).toEqual(["Tern 3 manual.pdf", "notes.md"]);

    await user.click(screen.getByRole("button", { name: "New chat" }));

    // Left with their conversation, the page's own files are deleted, and those alone:
    // the other two are the earlier question's, the server's.
    await waitFor(() => {
      expect(deleted(api)).toEqual([A, B]);
    });
    await settled();
    expect(deleted(api)).toEqual([A, B]);
  });

  it("still the page's own, whose stream ended with no words and which nothing read since, names its documents again", async () => {
    const answering = later(() =>
      streamed("answer.sse", "01900000-0000-7000-8000-000000000004"),
    );
    // No read of the conversation is set up: one made would fail the test.
    const { api, user } = await bothReady(() => streamed("no_words.sse"));
    api.on(TURNS, () => streamed("no_words.sse"), answering.answer);
    await ask(user, QUESTION);
    expect(await screen.findByText("The model gave no answer.")).toBeVisible();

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

/** Begin the edit of the page's first question, and have `text` in the box in the place of
 * its words. */
async function rewordTheFirst(user: UserEvent, text: string): Promise<void> {
  const [first] = await screen.findAllByRole("button", {
    name: "Edit this question",
  });
  await user.click(first ?? document.body);
  await user.clear(box());
  await user.type(box(), text);
}

// An answered question that is edited gives its place to the new one, as one that got no
// answer does, and its documents with it (ADR 0093).
describe("the edit of a question that was answered", () => {
  it("names its own files' documents first, then those of the edited question, which stand under it at once", async () => {
    const answering = later(() => streamed("answer.sse"));
    const { api, user } = await bothReady(
      answering.answer,
      () => json(200, withDocuments()),
      `/c/${RECORDED.conversation}`,
    );

    await rewordTheFirst(user, "How often is the chain oiled?");
    // The box's own files stay its rows, and the question's are none.
    expect(rows()).toEqual([
      ["a.md", "Ready"],
      ["b.md", "Ready"],
    ]);
    await user.click(send());

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(1);
    });
    expect(api.to(TURNS)[0]?.body).toEqual({
      message: {
        id: expect.any(String) as unknown,
        parts: [{ type: "text", text: "How often is the chain oiled?" }],
        documents: [A, B, RECORDED.manual, RECORDED.notes],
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
      "a.md",
      "b.md",
      "Tern 3 manual.pdf",
      "notes.md",
    ]);
    expect(rows()).toEqual([]);

    answering.release();

    await screen.findByText("Echo: Why is the sky blue?");
  });

  it("refused comes back as the edit it was, with its own files alone, and is sent as one again", async () => {
    const { api, user } = await bothReady(
      () => problem(429, TOO_MANY, { retry_after: 40 }),
      () => json(200, withDocuments()),
      `/c/${RECORDED.conversation}`,
    );
    // Given back, they are the page's again, to delete when the conversation goes.
    api.on(DELETE, () => nothing());
    await rewordTheFirst(user, "How often is the chain oiled?");

    await user.click(send());

    await waitFor(() => {
      expect(rows()).toEqual([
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
    expect(namedIn(api, 1)).toEqual([A, B, RECORDED.manual, RECORDED.notes]);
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

  it("names its own files alone, which stay in the box until that answer is shown", async () => {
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
      .on(UPLOAD, upload.answer)
      // As the page leaves, once the test is over.
      .on(DELETE, () => nothing());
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

  it("with their conversation are deleted, and an upload under way is given up", async () => {
    const { api, user } = await oneReadyOneUploading();

    await user.click(screen.getByRole("button", { name: "New chat" }));

    await waitFor(() => {
      expect(deleted(api)).toEqual([A]);
    });
    expect(api.to(UPLOAD)[1]?.signal?.aborted).toBe(true);
    expect(rows()).toEqual([]);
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
});
