// A conversation's messages, in the shape the chat library keeps them.
import type { UIMessage } from "ai";

import type {
  MessageMetadata,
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

/** What the page reads of a message's metadata: for an answer the turn that wrote it,
 * for a question the documents it brought (ADR 0062). A stored message's metadata, as
 * the API says it, is one: it says more, the message it follows, its versions and when
 * it was written, which the page doesn't read. And so is a question made on the page,
 * with the documents it brings alone: the page makes up nothing that the server alone
 * knows of a message, until the next read of the conversation replaces it with the
 * server's. */
export type ChatMetadata = Pick<MessageMetadata, "turn" | "documents">;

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
 * space. A model can write that, a line break and no more, and the server stores it. */
export function isBlank(message: ChatMessage): boolean {
  return !message.parts.some(
    (part) =>
      (part.type === "text" || part.type === "reasoning") &&
      part.text.trim() !== "",
  );
}

/** Whether a message has anything to show yet: some text, or some reasoning. */
export function hasContent(message: ChatMessage): boolean {
  return message.parts.some(
    (part) =>
      (part.type === "text" || part.type === "reasoning") && part.text !== "",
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
