// The files attached to a question that isn't sent yet: what becomes of each, from its
// choice until its question is sent or it is taken off, and what its row says, in the
// page's words (ADR 0061).
//
// A file is uploaded as soon as it is chosen, the files one at a time, in the order
// chosen, and the server reads it on its own time. A document's reading is the server's
// to say: while a file is being read, the page reads the account's documents again
// every second (`Documents.look`), and a row follows what the list says of its id. The
// question waits until every file is ready, and is sent naming them. A file that has an
// id and won't be sent is deleted by the page (`letFilesGo`): taken off, or, with what else
// its box held, once that is let go or the page is left (./drafts.ts). The files of a
// question that was sent are the server's from then on, until the page reads that the
// server hasn't got the question, and hands them back. Handed back from a question the
// server was not heard to refuse, they are shown and can be sent again, and the page
// deletes none of them: the server may store that question yet (`maybeSent`).
//
// When its conversation leaves the page, a question's files are kept with the rest of what
// its box held (`asLeft`), and are its rows again when the conversation is next there (ADR
// 0096). A file not uploaded by then is given up, and its row says so. The tab's copy of
// them holds their names alone, and a page loaded again says of each that it is no longer
// attached (`byName`).
//
// Before them in the box's list stand the documents of the earlier question, the one whose
// place the box's question would take, which the new question names again (ADR 0094). They
// are that question's, and the server's: nothing holds them here (`useAttached`), each draw
// works their rows out anew (`boxRows`), and the page deletes none. Taken off, one of them
// is left out of the new question, and nothing else becomes of it.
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
  | { why: "said"; words: string }
  /** Not uploaded yet when its conversation left the page: its upload was given up, or
   * never begun. */
  | { why: "left" }
  /** Attached before the page was loaded again, which has its name alone. */
  | { why: "loaded-again" };

/** Where a file is. */
export type Stage =
  /** Waits for the upload before it. */
  | { is: "queued"; file: File }
  /** Being uploaded: `stop` gives the upload up. */
  | { is: "uploading"; stop: AbortController }
  /** Kept by the server, as it last said: its id, and where its reading is. A look
   * that began after `looksBefore` looks had begun says what is so of it since. `unseen`
   * is there for one that came back with its conversation, until a look has said that: it
   * was kept a while ago, and the documents are read for it at once. */
  | {
      is: "kept";
      document: UploadedDocument;
      looksBefore: number;
      unseen?: true;
    }
  /** The server no longer has it. */
  | { is: "gone" }
  | { is: "refused"; refusal: Refusal };

/** Which question the earlier one is, the one whose place the box's question would take:
 * the one that is being edited, or the conversation's last one, which got no answer. */
export type Earlier = "edited" | "unanswered";

/** A document of the earlier question's, which the new one names again unless it is taken
 * off. It was ready when that question was sent. */
export interface Again {
  is: "again";
  document: UploadedDocument;
  of: Earlier;
}

/** A row of the box's list: a file attached to the question in the box (`Attached`), or a
 * document of the earlier question's (`Again`). */
export interface Row {
  /** The row's own, on the page: the same file chosen twice is two rows. */
  key: string;
  /** The file's name, as it was chosen. */
  name: string;
  stage: Stage | Again;
  /** Whether the server may hold it for a question: it came back from a question that
   * the server was not heard to refuse, one whose request got no answer, none at all, a
   * 500, a proxy's 502, or none within `GIVEN_UP_AFTER_MS` of a Stop
   * (`lib/chat/turns.ts`), which the server may store after the page read that it
   * hadn't (ADR 0061, "Measured"). The page never deletes such a file: taken off or
   * left, it goes with its question's conversation, or with the hour. */
  maybeSent?: boolean;
}

/** A file attached to the question in the box: a row of its own, one for each choice
 * of it. */
export interface Attached extends Row {
  stage: Stage;
}

/** Where a file stands for its question: still coming, ready to be sent, or never
 * to be sent, which keeps the question from being sent until it is taken off. */
export type Condition = "coming" | "ready" | "stuck";

export function conditionOf({ stage }: Row): Condition {
  switch (stage.is) {
    case "again":
      return "ready";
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

/** Whether the server is reading the file now: what the looks every second are for. */
export function isRead({ stage }: Attached): boolean {
  return (
    stage.is === "kept" &&
    (stage.document.state === "waiting" || stage.document.state === "embedding")
  );
}

/** Whether the file came back with its conversation, and no look has said since what is so
 * of it: what the one look at once is for, whatever its state was. */
function isUnseen({ stage }: Attached): boolean {
  return stage.is === "kept" && stage.unseen === true;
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

/** Where a document of the earlier question's is from. */
const FROM: Record<Earlier, string> = {
  edited: "From the question you’re editing",
  unanswered: "From your last question, which got no answer",
};

/** What a row says of its file. */
export function saidOf({ stage }: Row): string {
  switch (stage.is) {
    case "again":
      return FROM[stage.of];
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
      return `Not uploaded: your plan keeps ${String(refusal.atMost)} ${refusal.atMost === 1 ? "file" : "files"} at once. Take a file off a question you haven’t sent, or delete a conversation whose questions brought files.`;
    case "too-many":
      return `Not uploaded: a question brings ${String(ATTACHED_AT_MOST)} files at the most.`;
    case "no-answer":
      return "Not uploaded: the server didn’t answer. Check your connection, and attach it again.";
    case "said":
      return refusal.words;
    case "left":
      return "Not uploaded: you left before it was. Attach it again.";
    case "loaded-again":
      return "No longer attached: files aren’t kept when the page is loaded again. Attach it again.";
  }
}

/** Why the question can't be sent for its files, `rows`, all those of the box's list, if
 * it can't: one is still coming, one will never be sent, or they are more than a question
 * brings. Nothing when every file is ready, or there is none. */
export function blockedBy(rows: readonly Row[]): string | null {
  const conditions = rows.map(conditionOf);
  if (conditions.includes("coming")) {
    return "Your files are still being read.";
  }
  if (conditions.includes("stuck")) {
    return "Take off the file that can’t be sent.";
  }
  // More than a question brings, each ready: a refused question's files that came back
  // beside those attached since, or the earlier question's beside the box's own. Sent so,
  // the question would be refused for its form.
  if (rows.length > ATTACHED_AT_MOST) {
    return `A question brings ${String(ATTACHED_AT_MOST)} files at the most: take some off.`;
  }
  return null;
}

/** The id of the document the page may delete for a row, if it may: one the server
 * keeps, of a file that no question the server may hold brought (`maybeSent`). So none for
 * a row of the earlier question's. */
export function deletable({ stage, maybeSent }: Row): string | null {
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

/** `rows` as they are kept once their conversation leaves the page (./drafts.ts), in their
 * order: a file that wasn't uploaded by then as one that never was, since its upload is
 * given up, and so nothing of a `File` or of a request; and one the server keeps as the box
 * that has it next begins with it, which no look of that box has said anything of. */
export function asLeft(rows: readonly Attached[]): readonly Attached[] {
  return rows.map((row): Attached => {
    const { stage } = row;
    switch (stage.is) {
      case "queued":
      case "uploading":
        return { ...row, stage: { is: "refused", refusal: { why: "left" } } };
      case "kept":
        return {
          ...row,
          stage: {
            is: "kept",
            document: stage.document,
            looksBefore: 0,
            unseen: true,
          },
        };
      case "gone":
      case "refused":
        return row;
    }
  });
}

/** The names of the rows' files, in the rows' order: all that the tab's copy holds of
 * them. Never a document's id: a tab made from this one begins with a copy of what this one
 * stored, so either could send the document's question, and the other delete the document,
 * which takes it from that question too (ADR 0096). */
export function namesOf(rows: readonly Attached[]): string[] {
  return rows.map(({ name }) => name);
}

/** The rows of the files `names`, in their order, as a page that was loaded again has them,
 * each made with a key of `key`'s: none is attached any longer. */
export function byName(
  names: readonly string[],
  key: () => string,
): readonly Attached[] {
  return names.map((name) => ({
    key: key(),
    name,
    stage: { is: "refused", refusal: { why: "loaded-again" } },
  }));
}

/** The ids of the rows' documents, in the rows' order. */
export function idsOf(rows: readonly Row[]): string[] {
  return rows.flatMap(({ stage }) =>
    stage.is === "kept" || stage.is === "again" ? [stage.document.id] : [],
  );
}

/** What was taken off an earlier question's documents, so that the new question doesn't
 * name them again. */
export interface TakenOff {
  /** That question, by its id: what was taken off it counts only while it is the earlier
   * one. */
  question: string;
  /** Those documents, by their ids. */
  documents: readonly string[];
}

/** What of `off` was taken off `question`'s documents, by their ids: nothing where it was
 * taken off another's. */
export function offOf(
  question: ChatMessage,
  off: TakenOff | null,
): readonly string[] {
  return off?.question === question.id ? off.documents : [];
}

/** What is taken off once a question that was sent, `sent`, turns out not to have arrived:
 * what was when it was sent (`sent.off`), unless something was taken off since, `now`, as
 * in an edit begun meanwhile, which keeps its own. Where that was taken off the very
 * question that didn't arrive, it goes on with it: that question is once more one in the
 * place of the other, whose documents both are taken off then. An own file of that question
 * is no document of the other's, and its id says nothing there: it is the box's own again,
 * and taken off as one (`resync` in `components/chat/chat.tsx`). */
export function offAgain(
  now: TakenOff | null,
  sent: { id: string; off: TakenOff | null },
): TakenOff | null {
  if (now === null) {
    return sent.off;
  }
  return now.question === sent.id && sent.off !== null
    ? {
        question: sent.off.question,
        documents: [...sent.off.documents, ...now.documents],
      }
    : now;
}

/** The rows of the box's list: first the documents of the earlier question, `question`, in
 * the order it named them, but for those taken off it (`off`), and for one that a file of
 * the box's own has, which is that file's row alone; and then the box's own files, `own`.
 * `null` where the box's question takes no question's place, or while the page doesn't go by
 * one (`earlierQuestion` in `./sending.ts`): then the box's own alone. A question is sent
 * by this list too, and names what is on it (`brought`). */
export function boxRows(
  question: ChatMessage | null,
  of: Earlier,
  off: TakenOff | null,
  own: readonly Attached[],
): readonly Row[] {
  if (question === null) {
    return own;
  }
  const without = [...offOf(question, off), ...idsOf(own)];
  return [
    ...documentsOf(question)
      .filter(({ id }) => !without.includes(id))
      .map((document): Row => ({
        key: document.id,
        name: document.name,
        stage: { is: "again", document, of },
      })),
    ...own,
  ];
}

/** The documents a question that is sent with `rows`, the box's list, brings, in the rows'
 * order: the earlier question's, and then its own files'. The API answers a question from
 * the documents attached on its own branch alone, and one that takes another's place begins
 * a branch beside that one's: named again, that one's documents go on with it (ADR 0062,
 * ADR 0093).
 *
 * Never more than `ATTACHED_AT_MOST`: past that, the last of the earlier question's are left
 * out. Send waits before it comes to that (`blockedBy`), but for the one moment in which a
 * question can be sent and those rows aren't shown, since the page is still to hear how the
 * conversation stands (ADR 0094). */
export function brought(rows: readonly Row[]): UploadedDocument[] {
  const own = rows.flatMap(({ stage }) =>
    stage.is === "kept" ? [stage.document] : [],
  );
  const again = rows.flatMap(({ stage }) =>
    stage.is === "again" ? [stage.document] : [],
  );
  return [
    ...again.slice(0, Math.max(0, ATTACHED_AT_MOST - own.length)),
    ...own,
  ];
}

/** The earlier question, as a sentence says it. */
const OF_IT: Record<Earlier, string> = {
  edited: "of the question you’re editing",
  unanswered: "of your last question, which got no answer,",
};

/** What a screen reader is told of the earlier question's documents among `rows`, the box's
 * list: how many come along, and with which question they came. Nothing where there is
 * none. */
export function comingAlong(rows: readonly Row[]): string {
  const from = rows.flatMap(({ stage }) =>
    stage.is === "again" ? [stage.of] : [],
  );
  const [first] = from;
  if (first === undefined) {
    return "";
  }
  return from.length === 1
    ? `1 file ${OF_IT[first]} comes along.`
    : `${String(from.length)} files ${OF_IT[first]} come along.`;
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
 * `ATTACHED_AT_MOST` rows already that are sendable or may still become so, the `along`
 * rows of the earlier question's that stand before these among them. */
export function withChosen(
  rows: readonly Attached[],
  files: readonly File[],
  read: DocumentList,
  key: () => string,
  along = 0,
): readonly Attached[] {
  let coming =
    along + rows.filter((row) => conditionOf(row) !== "stuck").length;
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
 * failed as the list says them, no longer `unseen`, and gone where the list no longer has
 * it. A file kept after the look began may not be in it yet, and is left as it is. The same
 * array when nothing changed. */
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
      now.failed_for === stage.document.failed_for &&
      !isUnseen(row)
    ) {
      return row;
    }
    return {
      ...row,
      stage: { is: "kept", document: now, looksBefore: stage.looksBefore },
    };
  });
  return next.some((row, at) => row !== rows[at]) ? next : rows;
}

/** What a screen reader is told of the rows' change from `before` to `after`, a
 * sentence for each file, by its name: one that became ready, and one that can't be
 * sent, as it became so or as it came. Nothing for a file that is still coming, however
 * its words changed, or that is as it was.
 *
 * Where the box's list has more rows than one, each sentence says which of them the file
 * is, as the list shows them, the `along` rows of the earlier question's that stand before
 * these among them: two files of one name are told apart by nothing else, and the same
 * words put into the line again would be no change of it, of which a screen reader says
 * nothing. */
export function announced(
  before: readonly Attached[],
  after: readonly Attached[],
  along = 0,
): string[] {
  const was = new Map(before.map((row) => [row.key, conditionOf(row)]));
  const count = along + after.length;
  return after.flatMap((row, at) => {
    const now = conditionOf(row);
    if (now === "coming" || now === was.get(row.key)) {
      return [];
    }
    const file =
      count === 1
        ? row.name
        : `${row.name}, file ${String(along + at + 1)} of ${String(count)},`;
    return [
      now === "ready"
        ? `${file} is ready.`
        : `${file} can’t be sent. ${saidOf(row)}`,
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

/** Delete the documents of `rows` that the page may (`deletable`), since none of them will be
 * sent: waited for by nothing. `outlives` asks by requests that go on after the page is gone,
 * for a page that is being left. A file is a row of one box, or of one draft, and of no other:
 * so whoever asks for all of them asks for each once. */
export function letFilesGo(rows: readonly Row[], outlives = false): void {
  for (const row of rows) {
    const id = deletable(row);
    if (id !== null) {
      letGo(id, outlives);
    }
  }
}

const NONE: readonly Attached[] = [];

/** What the box shows of the files of its question, and what can be done with them. */
export interface BoxFiles {
  /** Its list (`boxRows`). */
  rows: readonly Row[];
  /** What a screen reader was told last: a file that became ready, or can't be sent.
   * Nothing once the rows are others (`Attaching.told`). */
  told: string;
  /** What a screen reader is told of the earlier question's documents among the rows, or
   * nothing (`comingAlong`). */
  along: string;
  /** Whether files can be attached: the documents are read, and the account's plan
   * lets it keep some. */
  can: boolean;
  /** Attach the files chosen. */
  choose: (files: readonly File[]) => void;
  /** Take a row off, of either kind, by its key: the question won't bring its file. */
  remove: (key: string) => void;
}

/** The files attached to the question in one conversation's box, and what can be done
 * with them. */
export interface Attaching {
  /** The rows, in the order the files were chosen. */
  rows: readonly Attached[];
  /** What a screen reader was told last: a file that became ready, or can't be sent. Every
   * sentence is a change of the words that were there, or a screen reader would say nothing
   * of it, whatever the files are called: each says which of the rows it is of
   * (`announced`), and nothing is left of it once the rows are others, a file chosen, one
   * taken off, all of them sent with their question or come back from it, or the earlier
   * question's come or gone. */
  told: string;
  /** Whether files can be attached: the documents are read, and the account's plan
   * lets it keep some. */
  can: boolean;
  /** Say how many rows of the earlier question's stand before these in the box's list, at
   * each draw, as they are worked out (`boxRows`). They count among those a question brings,
   * and among those that a sentence counts. */
  standAfter: (along: number) => void;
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
  /** The rows as they are kept if the conversation leaves the page now (`asLeft`). Asked
   * of what the box holds, and not of a render. */
  leaving: () => readonly Attached[];
  /** Have `kept`, the rows that were kept as the conversation last left the page, in the
   * place of those there. A screen reader is told nothing of it. */
  bringBack: (kept: readonly Attached[]) => void;
}

/** The files attached to the question in the box, for as long as its conversation is
 * on the page. `kept` is the rows that it begins with, those that were kept as the
 * conversation last left the page, if any were. `read` is the account's documents as last
 * read, and `look` reads them again (`useDocuments`). `onSessionEnd` is told of an upload,
 * or a look, refused because the session has ended, as any other request's 401 is told. */
export function useAttached({
  kept = NONE,
  read,
  look,
  onSessionEnd,
}: {
  kept?: readonly Attached[];
  read: DocumentList | null;
  look: () => Promise<DocumentList>;
  onSessionEnd: (refusal: ApiProblem) => void;
}): Attaching {
  const [rows, setRows] = useState(kept);
  const [told, setTold] = useState("");
  // How many rows of the earlier question's stand before these. Said while the box is drawn
  // (`standAfter`), so that the draw in which they come or go says nothing of before.
  const [along, setAlong] = useState(0);
  // The rows as they are now, for what goes on after a request: the state of the render
  // a request began in is older by its answer, and so are the props.
  const held = useRef(kept);
  const given = useRef({ read, onSessionEnd, along });
  useLayoutEffect(() => {
    given.current = { read, onSessionEnd, along };
  }, [read, onSessionEnd, along]);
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
      const news = tell ? announced(before, after, given.current.along) : [];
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

  function standAfter(count: number) {
    if (count !== along) {
      setAlong(count);
      setTold("");
    }
  }

  const choose = useCallback(
    (files: readonly File[]) => {
      if (read === null || read.at_most === 0) {
        return;
      }
      setTold(""); // and then what is said of these at once, if anything is
      change((rows) =>
        withChosen(rows, files, read, newId, given.current.along),
      );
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
      setTold("");
      change((rows) => rows.filter((each) => each !== row), false);
      if (row.stage.is === "uploading") {
        row.stage.stop.abort();
      }
      letFilesGo([row]);
      upload();
    },
    [change, upload],
  );

  const take = useCallback(() => {
    const taken = held.current;
    setTold("");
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
        // them, they are in no draft of its, and they won't be sent from here.
        letFilesGo(back);
        return;
      }
      // Nothing is said of them, and nothing is left of what was said of the rows that
      // came meanwhile, which stand after these now.
      setTold("");
      change((rows) => [...back, ...rows], false);
    },
    [change],
  );

  const leaving = useCallback(() => asLeft(held.current), []);

  const bringBack = useCallback(
    (kept: readonly Attached[]) => {
      // As a rule they are the rows that the conversation was first drawn with, and then
      // nothing is drawn again. Compared as JSON: what is kept is plain values. Nothing is
      // said of them either way, and nothing left of what was said of others.
      setTold("");
      change(
        (rows) => (JSON.stringify(rows) === JSON.stringify(kept) ? rows : kept),
        false,
      );
    },
    [change],
  );

  // While a file is being read, the documents are read again every second, each look
  // once the one before has its answer. A look that changes nothing changes no state:
  // nothing is drawn again for it. And once at once for files that came back with their
  // conversation, whatever each was then: its hour may be over, or it may have been
  // deleted elsewhere. From a timer all the same, so that React's StrictMode, which undoes
  // this in the very task that ran it and runs it again, has the documents read once.
  const looking = rows.some((row) => isUnseen(row) || isRead(row));
  useEffect(() => {
    if (!looking) {
      return;
    }
    let over = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const wait = (ms = LOOK_EVERY_MS) => {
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
      }, ms);
    };
    wait(held.current.some(isUnseen) ? 0 : LOOK_EVERY_MS);
    return () => {
      over = true;
      clearTimeout(timer);
    };
  }, [looking, look, change]);

  // When the conversation leaves the page, an upload under way is given up, and none is
  // begun any more. Nothing is deleted here: its files are kept with what else its box held,
  // and are deleted where that is let go, or where the page is left (./drafts.ts). In the
  // commit in which it leaves, as they are kept, and not after it: an upload answered
  // between the two would be a document that no row has. React's StrictMode, and Next's Fast
  // Refresh at an edit of the code, undo this and run it again while the conversation
  // stays: the uploads are given up then too, and the rows say so once they are brought
  // back.
  useLayoutEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
      for (const { stage } of held.current) {
        if (stage.is === "uploading") {
          stage.stop.abort();
        }
      }
    };
  }, []);

  return {
    rows,
    told,
    can: read !== null && read.at_most > 0,
    standAfter,
    choose,
    remove,
    take,
    giveBack,
    leaving,
    bringBack,
  };
}
