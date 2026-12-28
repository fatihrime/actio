// The files attached to a question that isn't sent yet: what becomes of each, from its
// choice until its question is sent or it is taken off, and what its row says, in the
// page's words (ADR 0061).
//
// A file is uploaded as soon as it is chosen, the files one at a time, in the order
// chosen, and the server reads it on its own time. A document's reading is the server's
// to say: while a file is being read, the page reads the account's documents again
// every second (`Documents.look`), and a row follows what the list says of its id. The
// question waits until every file is ready, and is sent naming them. A file that has an
// id and won't be sent is deleted by the page: taken off, left with its conversation, or
// with the page. The files of a question that was sent are the server's from then on,
// until the page reads that the server hasn't got the question, and hands them back.
// Handed back from a question the server was not heard to refuse, they are shown and can
// be sent again, and the page deletes none of them: the server may store that question
// yet (`maybeSent`).
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { ApiProblem, deleteDocument, uploadDocument } from "@/lib/api/client";
import type { DocumentList, UploadedDocument } from "@/lib/api/client";
import { newId } from "@/lib/ids";

import { documentsOf } from "./messages";
import type { ChatMessage } from "./messages";

/** How many files one question brings at the most: the API's own number, which
 * `tests/contract/limits.test.ts` holds this to. */
export const ATTACHED_AT_MOST = 10;

/** How often the account's documents are read again while a file attached to a question
 * is being read: one reading a look, whatever the number of files. A short file is ready
 * in under a second, a long one in up to minutes (ADR 0061, "Measured"). */
export const LOOK_EVERY_MS = 1000;

/** Why a file won't be sent, where its reading isn't why. */
export type Refusal =
  /** Longer than the API takes: never sent. */
  | { why: "too-large"; bytesAtMost: number }
  /** Refused at its upload: the account keeps as many documents as its plan allows. */
  | { why: "plan"; atMost: number }
  /** Chosen when its question already brought as many as one may: never sent. */
  | { why: "too-many" }
  /** Its upload got no answer. */
  | { why: "no-answer" }
  /** Refused at its upload any other way, in the API's words. */
  | { why: "said"; words: string };

/** Where a file is. */
export type Stage =
  /** Waits for the upload before it. */
  | { is: "queued"; file: File }
  /** Being uploaded: `stop` gives the upload up. */
  | { is: "uploading"; stop: AbortController }
  /** Kept by the server, as it last said: its id, and where its reading is. A look
   * that began after `looksBefore` looks had begun says what is so of it since. */
  | { is: "kept"; document: UploadedDocument; looksBefore: number }
  /** The server no longer has it. */
  | { is: "gone" }
  | { is: "refused"; refusal: Refusal };

/** A file attached to the question in the box: a row of its own, one for each choice
 * of it. */
export interface Attached {
  /** The row's own, on the page: the same file chosen twice is two rows. */
  key: string;
  /** The file's name, as it was chosen. */
  name: string;
  stage: Stage;
  /** Whether the server may hold it for a question: it came back from a question that
   * the server was not heard to refuse, one whose request got no answer, none at all, a
   * 500, a proxy's 502, or none within `GIVEN_UP_AFTER_MS` of a Stop
   * (`lib/chat/turns.ts`), which the server may store after the page read that it
   * hadn't (ADR 0061, "Measured"). The page never deletes such a file: taken off or
   * left, it goes with its question's conversation, or with the hour. */
  maybeSent?: boolean;
}

/** Where a file stands for its question: still coming, ready to be sent, or never
 * to be sent, which keeps the question from being sent until it is taken off. */
export type Condition = "coming" | "ready" | "stuck";

export function conditionOf({ stage }: Attached): Condition {
  switch (stage.is) {
    case "queued":
    case "uploading":
      return "coming";
    case "kept":
      return stage.document.state === "ready"
        ? "ready"
        : stage.document.state === "failed"
          ? "stuck"
          : "coming";
    case "gone":
    case "refused":
      return "stuck";
  }
}

/** Whether the server is reading the file now: what the looks are for. */
export function isRead({ stage }: Attached): boolean {
  return (
    stage.is === "kept" &&
    (stage.document.state === "waiting" || stage.document.state === "embedding")
  );
}

/** Why a document's reading failed, in the page's words, by the API's `failed_for`. */
const FAILED_FOR: Record<
  NonNullable<UploadedDocument["failed_for"]>,
  string
> = {
  locked: "Can’t be read: this PDF needs a password to open.",
  unreadable: "Can’t be read: the file may be damaged.",
  no_text: "No text was found in it, as in a scan, whose pages are pictures.",
  too_long: "It holds more text than Actio reads in one file.",
  too_slow: "Reading it took too long.",
  error:
    "Couldn’t be read: a fault of Actio’s own, or its model for documents can’t be reached. Attaching it again may help.",
};

/** Megabytes as the API counts them, a million bytes, as few figures as say them. */
const MEGABYTES = new Intl.NumberFormat("en-US", {
  maximumSignificantDigits: 3,
});

/** What a row says of its file. */
export function saidOf({ stage }: Attached): string {
  switch (stage.is) {
    case "queued":
      return "Waiting to upload…";
    case "uploading":
      return "Uploading…";
    case "kept":
      return readingInWords(stage.document);
    case "gone":
      return "No longer kept: a file waits an hour for its question. Attach it again.";
    case "refused":
      return refusalInWords(stage.refusal);
  }
}

function readingInWords({ state, failed_for }: UploadedDocument): string {
  switch (state) {
    case "waiting":
    case "embedding":
      return "Reading…";
    case "ready":
      return "Ready";
    case "failed":
      // A failed document says why; one that didn't would have failed by a fault of
      // Actio's own.
      return FAILED_FOR[failed_for ?? "error"];
  }
}

function refusalInWords(refusal: Refusal): string {
  switch (refusal.why) {
    case "too-large":
      return `Too large: a file may be ${MEGABYTES.format(refusal.bytesAtMost / 1_000_000)} MB at the most.`;
    case "plan":
      return `Not uploaded: your plan keeps ${String(refusal.atMost)} ${refusal.atMost === 1 ? "file" : "files"} at once. Take a file off this question, or delete a conversation whose questions brought files.`;
    case "too-many":
      return `Not uploaded: a question brings ${String(ATTACHED_AT_MOST)} files at the most.`;
    case "no-answer":
      return "Not uploaded: the server didn’t answer. Check your connection, and attach it again.";
    case "said":
      return refusal.words;
  }
}

/** Why the question can't be sent for its files, if it can't: one is still coming, or
 * one will never be sent. Nothing when every file is ready, or there is none. */
export function blockedBy(rows: readonly Attached[]): string | null {
  const conditions = rows.map(conditionOf);
  if (conditions.includes("coming")) {
    return "Your files are still being read.";
  }
  if (conditions.includes("stuck")) {
    return "Take off the file that can’t be sent.";
  }
  // More than a question brings, each ready: a refused question's files that came back
  // beside those attached since. Sent so, the question would be refused for its form.
  if (rows.length > ATTACHED_AT_MOST) {
    return `A question brings ${String(ATTACHED_AT_MOST)} files at the most: take some off.`;
  }
  return null;
}

/** The id of the document the page may delete for a row, if it may: one the server
 * keeps, of a file that no question the server may hold brought (`maybeSent`). */
export function deletable({ stage, maybeSent }: Attached): string | null {
  return stage.is === "kept" && maybeSent !== true ? stage.document.id : null;
}

/** The rows of a question the server doesn't have, as they come back: each one that the
 * server may hold all the same marked so, unless the server was heard to refuse the
 * question (`refused`), and the one whose document the server no longer had, by its id
 * (`gone`), said to be gone. */
export function returned(
  rows: readonly Attached[],
  gone: string | null,
  refused: boolean,
): readonly Attached[] {
  return rows.map((row): Attached => {
    const back = refused ? row : { ...row, maybeSent: true };
    return row.stage.is === "kept" && row.stage.document.id === gone
      ? { ...back, stage: { is: "gone" } }
      : back;
  });
}

/** The ids of the rows' documents, in the rows' order: those of a question's own files.
 * What a question names is `brought`'s, which may add an earlier question's to them. */
export function idsOf(rows: readonly Attached[]): string[] {
  return rows.flatMap(({ stage }) =>
    stage.is === "kept" ? [stage.document.id] : [],
  );
}

/** The documents a question brings, in order: those of its own rows, in the rows' order,
 * then those of the question it takes the place of, `replaced`, which got no answer or
 * was edited, that it doesn't name yet, in their order, until there are
 * `ATTACHED_AT_MOST`. The API answers a question from the documents attached on its own
 * branch alone, and the new question begins a branch beside the one it takes the place
 * of: named again, the earlier question's documents go on with it (ADR 0062, ADR 0093).
 * Past `ATTACHED_AT_MOST`, the last of those are left out. A question that follows an
 * answer, or begins a conversation, takes no question's place, and brings its own files'
 * alone. */
export function brought(
  rows: readonly Attached[],
  replaced: readonly UploadedDocument[] = [],
): UploadedDocument[] {
  const own = rows.flatMap(({ stage }) =>
    stage.is === "kept" ? [stage.document] : [],
  );
  const carried = replaced.filter(
    ({ id }) => !own.some((mine) => mine.id === id),
  );
  return [
    ...own,
    ...carried.slice(0, Math.max(0, ATTACHED_AT_MOST - own.length)),
  ];
}

/** Whether the conversation has documents, as far as the page knows: a question of
 * `messages`, all of them and not those drawn alone, brought some, or the box holds a
 * file, `rows`, whatever becomes of it. Its answers are written from the documents
 * attached on their branch, and the API offers a turn shown passages of them no tools
 * (ADR 0068): so the page's switch for tools shows off, and the page asks for none, so
 * that what it says is what happens (ADR 0072). */
export function hasDocuments(
  messages: readonly ChatMessage[],
  rows: readonly Attached[],
): boolean {
  return (
    rows.length > 0 ||
    messages.some((message) => documentsOf(message).length > 0)
  );
}

/** `rows`, and after them a row for each of `files`, in their order, each made with a
 * key of `key`'s: queued for its upload, or refused at once, never to be sent, when it
 * is longer than the API takes (`read.bytes_at_most`), or when the question has its
 * `ATTACHED_AT_MOST` rows already that are sendable or may still become so. */
export function withChosen(
  rows: readonly Attached[],
  files: readonly File[],
  read: DocumentList,
  key: () => string,
): readonly Attached[] {
  let coming = rows.filter((row) => conditionOf(row) !== "stuck").length;
  const added = files.map((file): Attached => {
    const made = { key: key(), name: file.name };
    if (file.size > read.bytes_at_most) {
      return {
        ...made,
        stage: {
          is: "refused",
          refusal: { why: "too-large", bytesAtMost: read.bytes_at_most },
        },
      };
    }
    if (coming >= ATTACHED_AT_MOST) {
      return {
        ...made,
        stage: { is: "refused", refusal: { why: "too-many" } },
      };
    }
    coming++;
    return { ...made, stage: { is: "queued", file } };
  });
  return [...rows, ...added];
}

/** `rows` as the list of documents `list` says them, which look `look` read, counted
 * from 1: each kept file that look began after, with its document's state and why it
 * failed as the list says them, and gone where the list no longer has it. A file kept
 * after the look began may not be in it yet, and is left as it is. The same array when
 * nothing changed. */
export function followed(
  rows: readonly Attached[],
  list: DocumentList,
  look: number,
): readonly Attached[] {
  const next = rows.map((row): Attached => {
    const { stage } = row;
    if (stage.is !== "kept" || look <= stage.looksBefore) {
      return row;
    }
    const now = list.documents.find(
      (document) => document.id === stage.document.id,
    );
    if (now === undefined) {
      return { ...row, stage: { is: "gone" } };
    }
    if (
      now.state === stage.document.state &&
      now.failed_for === stage.document.failed_for
    ) {
      return row;
    }
    return { ...row, stage: { ...stage, document: now } };
  });
  return next.some((row, at) => row !== rows[at]) ? next : rows;
}

/** What a screen reader is told of the rows' change from `before` to `after`, a
 * sentence for each file, by its name: one that became ready, and one that can't be
 * sent, as it became so or as it came. Nothing for a file that is still coming, however
 * its words changed, or that is as it was. */
export function announced(
  before: readonly Attached[],
  after: readonly Attached[],
): string[] {
  const was = new Map(before.map((row) => [row.key, conditionOf(row)]));
  return after.flatMap((row) => {
    const now = conditionOf(row);
    if (now === "coming" || now === was.get(row.key)) {
      return [];
    }
    return [
      now === "ready"
        ? `${row.name} is ready.`
        : `${row.name} can’t be sent. ${saidOf(row)}`,
    ];
  });
}

/** Why an upload was refused, as a row says it: by the plan's number, `read.at_most`,
 * for the 409 of a plan whose number is reached, in the API's words for any other
 * refusal, and as no answer for anything else, as a `TypeError` where the connection
 * failed. */
export function refusalOf(error: unknown, read: DocumentList | null): Refusal {
  if (!(error instanceof ApiProblem)) {
    return { why: "no-answer" };
  }
  if (error.status === 409 && read !== null) {
    return { why: "plan", atMost: read.at_most };
  }
  return { why: "said", words: error.message };
}

/** `rows` with the row `key` at `stage`: the same array when no row has that key, as
 * when it was taken off meanwhile. */
function moved(
  rows: readonly Attached[],
  key: string,
  stage: Stage,
): readonly Attached[] {
  return rows.some((row) => row.key === key)
    ? rows.map((row) => (row.key === key ? { ...row, stage } : row))
    : rows;
}

/** Delete a document that won't be sent, waiting for nothing: nothing is said when the
 * delete fails, or the document is gone already. */
function letGo(id: string, outlives = false): void {
  deleteDocument(id, { outlives }).catch(() => undefined);
}

const NONE: readonly Attached[] = [];

/** The files attached to the question in one conversation's box, and what can be done
 * with them. */
export interface Attaching {
  /** The rows, in the order the files were chosen. */
  rows: readonly Attached[];
  /** What a screen reader was told last: a file that became ready, or can't be sent. */
  told: string;
  /** Whether files can be attached: the documents are read, and the account's plan
   * lets it keep some. */
  can: boolean;
  /** Why the question can't be sent for its files, if it can't. */
  blocked: string | null;
  /** Attach the files chosen, and upload them, one at a time. */
  choose: (files: readonly File[]) => void;
  /** Take a row off: its file won't be sent. Its document is deleted, its upload given
   * up, or never begun, and the next file's upload begins. */
  remove: (key: string) => void;
  /** Take the rows for the question that is being sent, every one of which is ready:
   * the box has none from now on, and they are the server's. */
  take: () => readonly Attached[];
  /** The rows of a question the server doesn't have, back before any attached since:
   * the file whose document the server no longer had, by its id, is said to be gone.
   * `refused` says whether the server was heard to refuse the question: where it wasn't,
   * it may store the question yet, and the page deletes none of these files from then
   * on. Rows that come back once their conversation has left the page are not shown:
   * those the page may delete are deleted. */
  giveBack: (
    rows: readonly Attached[],
    gone: string | null,
    refused: boolean,
  ) => void;
}

/** The files attached to the question in the box, for as long as its conversation is
 * on the page. `read` is the account's documents as last read, and `look` reads them
 * again (`useDocuments`). `onSessionEnd` is told of an upload, or a look, refused
 * because the session has ended, as any other request's 401 is told. */
export function useAttached({
  read,
  look,
  onSessionEnd,
}: {
  read: DocumentList | null;
  look: () => Promise<DocumentList>;
  onSessionEnd: (refusal: ApiProblem) => void;
}): Attaching {
  const [rows, setRows] = useState(NONE);
  const [told, setTold] = useState("");
  // The rows as they are now, for what goes on after a request: the state of the render
  // a request began in is older by its answer, and so are the props.
  const held = useRef(NONE);
  const given = useRef({ read, onSessionEnd });
  useLayoutEffect(() => {
    given.current = { read, onSessionEnd };
  }, [read, onSessionEnd]);
  // How many looks have begun: a file kept after a look began may not be in its list.
  const looks = useRef(0);
  // Whether the conversation has left the page: nothing more is uploaded then.
  const left = useRef(false);

  const change = useCallback(
    (make: (rows: readonly Attached[]) => readonly Attached[], tell = true) => {
      const before = held.current;
      const after = make(before);
      if (after === before) {
        return;
      }
      held.current = after;
      setRows(after);
      const news = tell ? announced(before, after) : [];
      if (news.length > 0) {
        setTold(news.join(" "));
      }
    },
    [],
  );

  // The next file's upload, unless one is under way: one at a time, never two at
  // once. Called whenever one may begin: a choice, a row taken off, an upload over.
  // Never from an effect, which React's StrictMode runs twice.
  const upload = useCallback(
    function next(): void {
      if (
        left.current ||
        held.current.some((row) => row.stage.is === "uploading")
      ) {
        return;
      }
      const first = held.current.find((row) => row.stage.is === "queued");
      if (first?.stage.is !== "queued") {
        return;
      }
      const { key } = first;
      const { file } = first.stage;
      const stop = new AbortController();
      change((rows) => moved(rows, key, { is: "uploading", stop }), false);
      void uploadDocument(file, stop.signal)
        .then(
          (document) => {
            if (stop.signal.aborted) {
              // Taken off, or left with its conversation, once the server had kept it.
              letGo(document.id);
              return;
            }
            change((rows) =>
              moved(rows, key, {
                is: "kept",
                document,
                looksBefore: looks.current,
              }),
            );
          },
          (error: unknown) => {
            if (stop.signal.aborted) {
              return; // given up on: nothing to say
            }
            change((rows) =>
              moved(rows, key, {
                is: "refused",
                refusal: refusalOf(error, given.current.read),
              }),
            );
            if (error instanceof ApiProblem && error.status === 401) {
              given.current.onSessionEnd(error);
            }
          },
        )
        .finally(next);
    },
    [change],
  );

  const choose = useCallback(
    (files: readonly File[]) => {
      if (read === null || read.at_most === 0) {
        return;
      }
      change((rows) => withChosen(rows, files, read, newId));
      upload();
    },
    [read, change, upload],
  );

  const remove = useCallback(
    (key: string) => {
      const row = held.current.find((each) => each.key === key);
      if (row === undefined) {
        return;
      }
      change((rows) => rows.filter((each) => each !== row), false);
      if (row.stage.is === "uploading") {
        row.stage.stop.abort();
      }
      const id = deletable(row);
      if (id !== null) {
        letGo(id);
      }
      upload();
    },
    [change, upload],
  );

  const take = useCallback(() => {
    const taken = held.current;
    change(() => NONE, false);
    return taken;
  }, [change]);

  const giveBack = useCallback(
    (taken: readonly Attached[], gone: string | null, refused: boolean) => {
      if (taken.length === 0) {
        return;
      }
      const back = returned(taken, gone, refused);
      if (left.current) {
        // The conversation left the page while the server was read: no row will show
        // them, and they won't be sent from here.
        for (const row of back) {
          const id = deletable(row);
          if (id !== null) {
            letGo(id);
          }
        }
        return;
      }
      change((rows) => [...back, ...rows], false);
    },
    [change],
  );

  // While a file is being read, the documents are read again every second, each look
  // once the one before has its answer. A look that changes nothing changes no state:
  // nothing is drawn again for it.
  const reading = rows.some(isRead);
  useEffect(() => {
    if (!reading) {
      return;
    }
    let over = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const wait = () => {
      timer = setTimeout(() => {
        const number = ++looks.current;
        look().then(
          (list) => {
            if (!over) {
              change((now) => followed(now, list, number));
              wait();
            }
          },
          (error: unknown) => {
            if (over) {
              return;
            }
            // The session has ended: nothing more can be read with it, and the page
            // says so as it says any other request's 401.
            if (error instanceof ApiProblem && error.status === 401) {
              given.current.onSessionEnd(error);
              return;
            }
            // Unanswered, or refused for now: the next look may be answered.
            wait();
          },
        );
      }, LOOK_EVERY_MS);
    };
    wait();
    return () => {
      over = true;
      clearTimeout(timer);
    };
  }, [reading, look, change]);

  // A file that has an id and won't be sent is deleted by the page: when its
  // conversation leaves the page, its upload under way given up; and when the page is
  // left for good, by a request that outlives it. A page that goes into the browser's
  // back/forward cache (`persisted`) deletes nothing, and finds its files when it comes
  // back. The files of a question that was sent are no longer here: they are the
  // server's; and one that came back from a question the server may hold all the same
  // is never deleted (`deletable`). React's StrictMode runs this twice when the
  // conversation comes, before any file can be attached. So does Next's Fast Refresh at
  // an edit of the code, under `make dev`, whatever is attached then: its files are
  // deleted with their rows still shown.
  useEffect(() => {
    left.current = false;
    const pageLeft = (event: PageTransitionEvent) => {
      if (event.persisted) {
        return;
      }
      for (const row of held.current) {
        const id = deletable(row);
        if (id !== null) {
          letGo(id, true);
        }
      }
    };
    window.addEventListener("pagehide", pageLeft);
    return () => {
      window.removeEventListener("pagehide", pageLeft);
      left.current = true;
      for (const row of held.current) {
        if (row.stage.is === "uploading") {
          row.stage.stop.abort();
        }
        const id = deletable(row);
        if (id !== null) {
          letGo(id);
        }
      }
    };
  }, []);

  return {
    rows,
    told,
    can: read !== null && read.at_most > 0,
    blocked: blockedBy(rows),
    choose,
    remove,
    take,
    giveBack,
  };
}
