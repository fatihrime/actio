// The web app's calls to Actio's API.
//
// The browser calls the API itself, at the address the page came from: the reverse
// proxy sends /api/* to the API and everything else to this app. The session cookie
// rides along by itself, and no secret ever reaches this code.
//
// The types come from the API's recorded description (./schema.d.ts, generated: see
// `make openapi`), so a call that no longer fits the API fails to compile.
import createClient from "openapi-fetch";
import type { Client } from "openapi-fetch";

import type { components, paths } from "./schema";

type Schemas = components["schemas"];

export type Me = Schemas["Me"];
export type Model = Schemas["ModelOut"];
/** A model on offer by its id and title alone, as a conversation's read names it. A
 * `Model` of the list is one too. */
export type ModelTitle = Schemas["ModelTitle"];
export type Price = Schemas["PriceOut"];
export type ModelList = Schemas["ModelList"];
export type Conversation = Schemas["ConversationOut"];
export type ConversationSummary = Schemas["ConversationSummary"];
export type ConversationList = Schemas["ConversationList"];
/** A page of what a search of the caller's conversations found. */
export type FoundConversations = Schemas["FoundConversations"];
/** One of them: a conversation as the list has it, its title in pieces where that holds
 * what was searched for, and the newest message that does, if any. */
export type FoundConversation = Schemas["FoundConversation"];
/** That message: who wrote it, and an excerpt of it in pieces. */
export type FoundMessage = Schemas["FoundMessage"];
/** A piece of a text that a search found: what was searched for, or what stands between. */
export type TextPiece = Schemas["TextPiece"];
export type StoredMessage = Schemas["MessageOut"];
export type MessageMetadata = Schemas["MessageMetadata"];
/** What can be said of an answer: that it was good, or bad. */
export type Rating = NonNullable<MessageMetadata["feedback"]>;
export type Turn = Schemas["TurnOut"];
/** A passage of a document a turn's model was shown, as the turn's record says where
 * it is from: never its text. */
export type ShownPassage = Schemas["ShownPassage"];
export type TurnRequest = Schemas["TurnRequest"];
export type Usage = Schemas["UsageOut"];
export type UsageWindow = Schemas["WindowOut"];
/** An API key as its account's list has it: by its prefix, never whole. */
export type ApiKey = Schemas["KeyOut"];
/** An API key that was just made, with the whole key, which no other answer holds. */
export type NewKey = Schemas["NewKey"];
/** What a key's requests have cost so far, and how many were counted. */
export type KeySpent = Schemas["KeySpent"];
/** A key its account revoked, as the list says it apart: with when it was revoked. */
export type RevokedKey = Schemas["RevokedKey"];
export type KeyList = Schemas["KeyList"];
/** A document the session's account uploaded: what it is, and where its reading is,
 * never what it holds. */
export type UploadedDocument = Schemas["DocumentOut"];
/** The account's documents, newest first, how many its plan lets it keep at once, and
 * the largest file taken, in bytes. */
export type DocumentList = Schemas["DocumentList"];
/** A passage of a document the session's account has, with its text: as its reading
 * cut it, which a turn's model is shown quoted. */
export type DocumentPassage = Schemas["PassageOut"];
/** The chats of the installation's channels that asked for a person, for an account whose
 * plan includes the inbox, and whether more asked than are listed. */
export type Inbox = Schemas["Inbox"];
/** One of those chats, as the list says it. */
export type InboxChat = Schemas["InboxChat"];
/** One of them read: what was said in it, its newest lines. */
export type InboxChatLines = Schemas["InboxChatLines"];
/** What one side wrote in a chat, when, and which side it was. */
export type InboxLine = Schemas["InboxLine"];
/** A chat taken over, and whether it could be told so. */
export type TakenOver = Schemas["TakenOver"];
/** A chat handed back, and whether it could be told so. */
export type HandedBack = Schemas["HandedBack"];
/** What an account, a guest's too, wrote for every answer to go by: as it is kept, empty
 * for none. And the style it chose beside it. */
export type Instructions = Schemas["Instructions"];
/** A ready-made way of answering, by the API's name for it, or `null` for none. */
export type Style = Instructions["style"];
export type Problem = Schemas["Problem"];

/** The API refused a request. Carries the problem document it answered with. */
export class ApiProblem extends Error {
  override readonly name = "ApiProblem";
  readonly status: number;
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail);
    this.status = problem.status;
    this.problem = problem;
  }

  /** For a 429: how many seconds to wait. */
  get retryAfter(): number | undefined {
    const seconds = this.problem.retry_after;
    return typeof seconds === "number" ? seconds : undefined;
  }

  /** The fields of the request the API found wrong, such as `email`: a 422's, and a
   * 403's that names the one it is about, as the wrong password of a key's making. */
  get invalid(): string[] {
    const errors: unknown = this.problem.errors;
    if (!Array.isArray(errors)) {
      return [];
    }
    return errors.flatMap((error: unknown) =>
      typeof error === "object" &&
      error !== null &&
      "where" in error &&
      typeof error.where === "string"
        ? [error.where.replace(/^body\./, "")]
        : [],
    );
  }

  /** What a refused response says. Every error of the API is a problem document, and
   * so are its own proxy's on the API's routes; a request the proxy refuses before any
   * route, and another proxy in front of both, may answer with something else, such as
   * plain text or nothing. */
  static async from(response: Response): Promise<ApiProblem> {
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      body = undefined;
    }
    return new ApiProblem(asProblem(body, response.status));
  }
}

function asProblem(body: unknown, status: number): Problem {
  if (
    typeof body === "object" &&
    body !== null &&
    "detail" in body &&
    typeof body.detail === "string"
  ) {
    return {
      type: "about:blank",
      title: "",
      ...body,
      detail: body.detail,
      status,
    };
  }
  return {
    type: "about:blank",
    title: "",
    status,
    detail: `The server didn't answer as expected (${String(status)}).`,
  };
}

let client: Client<paths> | undefined;

function api(): Client<paths> {
  // Made on first use, which is always in the browser: only there is the page's own
  // address known. `fetch` is looked up at each call, so a test can replace it.
  client ??= createClient<paths>({
    baseUrl: window.location.origin,
    fetch: (request) => fetch(request),
  });
  return client;
}

/** What a call answered, or the problem it was refused with, thrown. */
function answered<Data>(result: {
  data?: Data;
  error?: unknown;
  response: Response;
}): Data {
  if (!result.response.ok || result.data === undefined) {
    throw new ApiProblem(asProblem(result.error, result.response.status));
  }
  return result.data;
}

/** For a call that answers with nothing: the problem it was refused with, thrown. */
function done(result: { error?: unknown; response: Response }): void {
  if (!result.response.ok) {
    throw new ApiProblem(asProblem(result.error, result.response.status));
  }
}

/** Whose session this browser has, starting one as a new guest when it has none.
 * Opening the page twice doesn't make two guests: a live session is kept. */
export async function startSession(): Promise<Me> {
  return answered(await api().POST("/api/session/guest"));
}

/** Create a lasting account and log in to it. A guest becomes the account, and keeps
 * everything: it is the same account, with an email address and a password now. */
export async function signUp(email: string, password: string): Promise<Me> {
  return answered(
    await api().POST("/api/account", { body: { email, password } }),
  );
}

/** Log in to an account. The session this browser had ends; what a guest had started
 * goes to the account. */
export async function logIn(email: string, password: string): Promise<Me> {
  return answered(
    await api().POST("/api/session", { body: { email, password } }),
  );
}

/** Replace the account's password. Every other browser is logged out by it. */
export async function changePassword(
  current: string,
  next: string,
): Promise<void> {
  done(
    await api().PUT("/api/account/password", {
      body: { current_password: current, new_password: next },
    }),
  );
}

/** End this browser's session. */
export async function logOut(): Promise<void> {
  done(await api().DELETE("/api/session"));
}

/** End the account's sessions in every browser, this one included. */
export async function logOutEverywhere(): Promise<void> {
  done(await api().DELETE("/api/sessions"));
}

/** The models on offer, and whether each can answer right now. */
export async function listModels(): Promise<ModelList> {
  return answered(await api().GET("/api/models"));
}

/** Have a model loaded into its server's memory ahead of a question to it. The API
 * answers at once, before the load is over, and with nothing: whether a load was
 * started or there was nothing to load, the page doesn't need to know. */
export async function warmUpModel(modelId: string): Promise<void> {
  done(
    await api().POST("/api/models/{model_id}/warm-up", {
      params: { path: { model_id: modelId } },
    }),
  );
}

/** The caller's plan, and how much of each of its usage limits is used. */
export async function getUsage(): Promise<Usage> {
  return answered(await api().GET("/api/usage"));
}

/** The account's instructions, a guest's too: what it wrote for every answer in its
 * conversations to go by, and the style it chose. */
export async function getInstructions(): Promise<Instructions> {
  return answered(await api().GET("/api/instructions"));
}

/** Replace the account's instructions with `text` and `style`, both: an empty text, or one
 * of white space alone, takes the text away, and `null` the style. Answers them as they
 * were kept, the text without the white space at its ends. Refused 422 for a text longer
 * than the API takes, counted as it was sent. */
export async function replaceInstructions(
  text: string,
  style: Style,
): Promise<Instructions> {
  return answered(
    await api().PUT("/api/instructions", { body: { text, style } }),
  );
}

/** The account's API keys, oldest first, and how many its plan lets it have at once;
 * and apart, the keys it revoked, the one revoked last first, and whether there are more
 * of them than are listed. */
export async function listKeys(): Promise<KeyList> {
  return answered(await api().GET("/api/keys"));
}

/** Make an API key called `name`, with the account's `password`, which goes into the
 * request's body and nowhere else. The answer holds the whole key, and is the only one
 * that ever will: the API keeps only what recognizes it. */
export async function makeKey(name: string, password: string): Promise<NewKey> {
  return answered(await api().POST("/api/keys", { body: { name, password } }));
}

/** Revoke an API key: from then on it is refused, as a key that never was. There is no
 * way back. */
export async function revokeKey(id: string): Promise<void> {
  done(
    await api().DELETE("/api/keys/{key_id}", {
      params: { path: { key_id: id } },
    }),
  );
}

/** A conversation, with the messages of the branch that is shown. `stop` gives the read
 * up. */
export async function getConversation(
  id: string,
  stop?: AbortSignal,
): Promise<Conversation> {
  return answered(
    await api().GET("/api/conversations/{conversation_id}", {
      params: { path: { conversation_id: id } },
      signal: stop,
    }),
  );
}

/** Show another branch of a conversation: the one that passes through `messageId`,
 * another version of a question or of an answer, and what followed it. Where that branch
 * forks again further down, the newest version is followed. The server keeps which branch
 * is shown. Answers the conversation as `getConversation` does, with that branch's
 * messages. Refused 404 for a message the conversation hasn't got. */
export async function showBranch(
  conversationId: string,
  messageId: string,
): Promise<Conversation> {
  return answered(
    await api().PUT("/api/conversations/{conversation_id}/branch", {
      params: { path: { conversation_id: conversationId } },
      body: { message_id: messageId },
    }),
  );
}

/** Say of an answer that it was good or bad, in the place of whatever was said of it
 * before, or take that back with `null`. Answers what the server keeps of it now, which the
 * conversation says with the answer from then on. Refused 404 for an answer the
 * conversation hasn't got. */
export async function rateAnswer(
  conversationId: string,
  answerId: string,
  rating: Rating | null,
): Promise<Rating | null> {
  const kept = answered(
    await api().PUT(
      "/api/conversations/{conversation_id}/messages/{message_id}/feedback",
      {
        params: {
          path: { conversation_id: conversationId, message_id: answerId },
        },
        body: { rating },
      },
    ),
  );
  return kept.rating;
}

/** One page of the caller's conversations, most recently active first. Without a
 * `cursor` it is the first page; each page's `next_cursor` asks for the one after. */
export async function listConversations(
  cursor: string | null = null,
): Promise<ConversationList> {
  return answered(
    await api().GET("/api/conversations", {
      params: { query: cursor === null ? {} : { cursor } },
    }),
  );
}

/** One page of the caller's conversations that hold every word of `query`, in one of
 * their messages or in their title, in the list's order. Without a `cursor` it is the
 * first page; each page's `next_cursor` asks, with the same words, for the one after. The
 * words go in the request's body, and never in its address, which servers write into
 * their logs (ADR 0097). */
export async function searchConversations(
  query: string,
  cursor: string | null = null,
): Promise<FoundConversations> {
  // The generated type asks for a `limit`, since the API has one of its own for a request
  // that names none. Left out here: a page is as long as the list's.
  const asked: Omit<Schemas["ConversationSearch"], "limit"> =
    cursor === null ? { query } : { query, cursor };
  return answered(
    await api().POST("/api/conversations/search", {
      body: asked as Schemas["ConversationSearch"],
    }),
  );
}

/** Give a conversation a title. Answers the conversation as it is listed now. */
export async function renameConversation(
  id: string,
  title: string,
): Promise<ConversationSummary> {
  return answered(
    await api().PATCH("/api/conversations/{conversation_id}", {
      params: { path: { conversation_id: id } },
      body: { title },
    }),
  );
}

/** Delete a conversation, with every message in it. There is no way back. */
export async function deleteConversation(id: string): Promise<void> {
  done(
    await api().DELETE("/api/conversations/{conversation_id}", {
      params: { path: { conversation_id: id } },
    }),
  );
}

/** The account's documents, newest first, how many its plan lets it keep at once, 0 for
 * none, and the largest file taken. */
export async function listDocuments(): Promise<DocumentList> {
  return answered(await api().GET("/api/documents"));
}

/** Upload a file as a document, the `File` itself as the request's body, which the
 * browser reads from disk as it sends it, and its name in the header `Document-Name`,
 * as `encodeURIComponent` writes it: a header's value is ASCII (ADR 0055). Answers the
 * document, `waiting` to be read. `stop` gives the upload up. */
export async function uploadDocument(
  file: File,
  stop: AbortSignal,
): Promise<UploadedDocument> {
  return answered(
    await api().POST("/api/documents", {
      params: { header: { "document-name": encodeURIComponent(file.name) } },
      // The generated type says a string for a body of bytes. The file goes as it is:
      // neither read into the page's memory first, nor written as JSON.
      body: file as unknown as string,
      bodySerializer: (body) => body,
      // Named over the client's own, which would say JSON.
      headers: { "Content-Type": "application/octet-stream" },
      signal: stop,
    }),
  );
}

/** Delete a document, and its file with it. There is no way back. `outlives` sends a
 * request that goes on after the page is gone (`keepalive`), for a page that is being
 * left. */
export async function deleteDocument(
  id: string,
  { outlives = false }: { outlives?: boolean } = {},
): Promise<void> {
  done(
    await api().DELETE("/api/documents/{document_id}", {
      params: { path: { document_id: id } },
      keepalive: outlives,
    }),
  );
}

/** One passage of a document, with its text: the one at `position`, from 0, as a turn's
 * record names it. Refused 404 for a document the account no longer has, as one deleted
 * since its turn, and for a passage it hasn't got. `stop` gives the read up. */
export async function readPassage(
  documentId: string,
  position: number,
  stop: AbortSignal,
): Promise<DocumentPassage> {
  return answered(
    await api().GET("/api/documents/{document_id}/passages/{position}", {
      params: { path: { document_id: documentId, position } },
      signal: stop,
    }),
  );
}

/** The chats of the installation's channels that asked for a person, the one that asked
 * first before the others. Refused 403 for whoever may not open the inbox. */
export async function getInbox(): Promise<Inbox> {
  return answered(await api().GET("/api/inbox"));
}

/** What was said in one of those chats, its newest lines, and who has it. Refused 404 for
 * a chat that never asked for a person, or was handed back since. */
export async function getInboxChat(id: string): Promise<InboxChatLines> {
  return answered(
    await api().GET("/api/inbox/{chat_id}", {
      params: { path: { chat_id: id } },
    }),
  );
}

/** Take over a chat that nobody has: from then on the AI assistant answers nothing in
 * it, and the chat is told so. Refused 409 where somebody has it. */
export async function takeChatOver(id: string): Promise<TakenOver> {
  return answered(
    await api().POST("/api/inbox/{chat_id}/take-over", {
      params: { path: { chat_id: id } },
    }),
  );
}

/** Answer in a chat this account has taken over: `text` is sent to the person as one
 * message, once for each request. Asked twice, it is sent twice. */
export async function answerInChat(
  id: string,
  text: string,
): Promise<InboxLine> {
  return answered(
    await api().POST("/api/inbox/{chat_id}/lines", {
      params: { path: { chat_id: id } },
      body: { text },
    }),
  );
}

/** Hand a chat that was taken over back to the AI assistant, whoever has it. It leaves
 * the inbox until it asks for a person again. */
export async function handChatBack(id: string): Promise<HandedBack> {
  return answered(
    await api().POST("/api/inbox/{chat_id}/hand-back", {
      params: { path: { chat_id: id } },
    }),
  );
}

/** Stop the answer that a turn is writing. The API answers once the stop is recorded,
 * with the turn as it is then: what it had written is kept. A turn that had ended
 * already is answered the same way, as it ended. */
export async function cancelTurn(
  conversationId: string,
  turnId: string,
): Promise<Turn> {
  return answered(
    await api().POST(
      "/api/conversations/{conversation_id}/turns/{turn_id}/cancel",
      {
        params: {
          path: { conversation_id: conversationId, turn_id: turnId },
        },
      },
    ),
  );
}

/** `fetch` for a streamed answer: a refusal is thrown as the problem it is, instead
 * of being handed on as a response nobody can read. */
export async function fetchStream(
  input: RequestInfo | URL,
  init?: RequestInit,
): Promise<Response> {
  const response = await fetch(input, init);
  if (!response.ok) {
    throw await ApiProblem.from(response);
  }
  return response;
}

/** The address a conversation's turns are posted to. */
export function turnsUrl(conversationId: string): string {
  return `/api/conversations/${encodeURIComponent(conversationId)}/turns`;
}

/** The address of a turn's stream, to read along with an answer that is being written:
 * from its first event, or nothing (204) when the turn has ended. */
export function turnStreamUrl(conversationId: string, turnId: string): string {
  return `${turnsUrl(conversationId)}/${encodeURIComponent(turnId)}/stream`;
}
