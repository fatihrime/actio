// A conversation's messages, in the shape the chat library keeps them.
import type { UIMessage } from "ai";

import type {
  MessageMetadata,
  Rating,
  StoredMessage,
  Turn,
  UploadedDocument,
} from "@/lib/api/client";

/** What an answer's stream carries beside the answer's own words. The API writes these
 * chunks in `actio.api.ui_stream`. */
export interface ChatData extends Record<string, unknown> {
  /** A share of a usage limit was passed by this turn: said once to the page, and
   * never part of a message. What it says is checked when it arrives (`passedIn` in
   * `lib/usage.ts`). */
  "usage-warning": unknown;
  /** How many answers have to end before this one starts, while it waits at its
   * model's gate, and 0 once its turn has come: one part of the message, which each
   * newer number replaces. What it says is checked where it is read (`waitsBehind` in
   * `lib/chat/waits.ts`). */
  waits: unknown;
}

/** What the page reads of a message's metadata: for an answer the turn that wrote it, and
 * what was said of it, good or bad (ADR 0100), for a question the documents it brought
 * (ADR 0062), and for both their versions, the messages that follow the same one (ADR
 * 0091). A stored message's metadata, as the API says it, is one: it says more, the
 * message it follows and when it was written, which the page doesn't read. And so is a
 * question made on the page, with the documents it brings, and, where it takes the place
 * of another, that one's versions and itself: what the page's own request makes of it. The
 * page makes up nothing else that the server alone knows of a message, until the next read
 * of the conversation replaces it with the server's. */
export type ChatMetadata = Pick<MessageMetadata, "turn" | "documents"> &
  Partial<Pick<MessageMetadata, "versions" | "feedback">>;

/** A message as the `ai` library holds it. Everything of Actio's own is under
 * `metadata` (`ChatMetadata`). The API stores messages in this shape and streams answers
 * into it. */
export type ChatMessage = UIMessage<ChatMetadata, ChatData>;

/** Messages as the API stores them, for the library to start from. A call of one of the
 * chat's tools is handed on as it is: the API keeps it in the shape the library keeps a
 * call of a tool it wasn't told of beforehand (`dynamic-tool`), with exactly its
 * members (ADR 0068). */
export function fromStored(messages: StoredMessage[]): ChatMessage[] {
  return messages.map((message) => ({
    id: message.id,
    role: message.role,
    metadata: message.metadata,
    parts: message.parts.map((part) =>
      part.type === "dynamic-tool"
        ? part
        : { type: part.type, text: part.text },
    ),
  }));
}

/** The messages `read` says, each that the page already holds, among `shown`, and says the
 * same of, as the page's own object: the same id, and the same in everything else,
 * compared as JSON. What the page draws of a message it draws again only for another
 * object (`Message` in `components/chat/message.tsx`), so a read, or a press that shows
 * another version, doesn't draw again what it says as the page holds it. A message that
 * arrived on this page is the read's the first time all the same: an answer read from its
 * stream holds more than its stored form says, and a question made here less. */
export function keepUnchanged(
  shown: readonly ChatMessage[],
  read: readonly ChatMessage[],
): ChatMessage[] {
  const held = new Map(shown.map((message) => [message.id, message]));
  return read.map((message) => {
    const own = held.get(message.id);
    return own !== undefined && JSON.stringify(own) === JSON.stringify(message)
      ? own
      : message;
  });
}

/** The first place at which `shown` and `read` hold messages of different ids, or at which
 * either of them ends: from there on, `read` is another branch of the conversation than
 * the page has, or more of it, or less. Told by the ids alone: a message that `read` says
 * otherwise than the page has it is the same message, as every one that arrived on this
 * page is at the first read after it (`keepUnchanged`). */
export function forkOf(
  shown: readonly { id: string }[],
  read: readonly { id: string }[],
): number {
  const both = Math.min(shown.length, read.length);
  let at = 0;
  while (at < both && shown[at]?.id === read[at]?.id) {
    at++;
  }
  return at;
}

/** The text a message says, without its reasoning. */
export function textOf(message: ChatMessage): string {
  return message.parts
    .map((part) => (part.type === "text" ? part.text : ""))
    .join("");
}

/** Whether a message says anything: some text that isn't blank. What a model thought
 * before it answered is no answer. */
export function hasWords(message: ChatMessage): boolean {
  return textOf(message).trim() !== "";
}

/** Whether a message has nothing in it to read: no text and no reasoning but blank
 * space. A model can write that, a line break and no more, or call a tool and write
 * nothing after it, and the server stores either. Of such an answer, once it is over, the
 * page draws nothing but which of its versions it is (`Answer` in
 * components/chat/message.tsx), and to a question that is sent it is as no answer
 * (`placeOf` and `otherAnswers` in `./sending`). */
export function isBlank(message: ChatMessage): boolean {
  return !message.parts.some(
    (part) =>
      (part.type === "text" || part.type === "reasoning") &&
      part.text.trim() !== "",
  );
}

/** The turn that wrote an answer, as far as the page knows. */
export function turnOf(message: ChatMessage): Turn | null {
  return message.metadata?.turn ?? null;
}

/** The documents a question brought, in the order it named them, as far as the page
 * knows: as the conversation's read says them, or, for a question just sent from the
 * page, those it was sent naming. None for an answer, and for a question that brought
 * none. */
export function documentsOf(message: ChatMessage): readonly UploadedDocument[] {
  return message.metadata?.documents ?? [];
}

/** The versions of a message, the messages that follow the same one, itself included, by
 * their ids, oldest first, as far as the page knows: as the conversation's read says
 * them, or an answer's stream, or, for a question just sent in another's place, as `send`
 * worked them out (ADR 0091). The message alone where the page knows none, as of a
 * question just sent that follows an answer, and where the list doesn't hold the message
 * itself, as of an answer of which nothing was kept. */
export function versionsOf(message: ChatMessage): readonly string[] {
  const versions = message.metadata?.versions;
  return versions?.includes(message.id) === true ? versions : [message.id];
}

/** What was said of an answer, good or bad, as the server last said it: in a read of the
 * conversation, in the answer's own stream, or in answer to a press (`withFeedback`, ADR
 * 0100). Nothing for an answer that nothing was said of, and for a question. */
export function feedbackOf(message: ChatMessage): Rating | null {
  return message.metadata?.feedback ?? null;
}

/** `shown`, with `rating` as what was said of the answer `id`: what the server answered
 * that it keeps. Every other message is the page's own object still, and isn't drawn
 * again; and so is every one of them where that answer is no longer on the page. */
export function withFeedback(
  shown: readonly ChatMessage[],
  id: string,
  rating: Rating | null,
): ChatMessage[] {
  return shown.map((message) =>
    message.id === id
      ? { ...message, metadata: { ...message.metadata, feedback: rating } }
      : message,
  );
}
