// A stand-in for Actio's API in component tests: it replaces `fetch`, answers each
// request with what a test set up, and keeps what was asked.
//
// Bodies are typed with the API's generated types, and streamed answers are the
// recorded ones (./recorded.ts), so a test can't run on an answer the API wouldn't give.
import { expect, onTestFinished, vi } from "vitest";

import type {
  ApiKey,
  Conversation,
  ConversationList,
  ConversationSummary,
  DocumentList,
  FoundConversation,
  FoundConversations,
  FoundMessage,
  HandedBack,
  Inbox,
  InboxChat,
  InboxChatLines,
  InboxLine,
  Instructions,
  KeyList,
  Me,
  Model,
  ModelList,
  ModelTitle,
  NewKey,
  Problem,
  Rating,
  RevokedKey,
  StoredMessage,
  Style,
  TakenOver,
  TextPiece,
  Turn,
  UploadedDocument,
  Usage,
  UsageWindow,
} from "@/lib/api/client";

import { recorded } from "./recorded";

/** A request the page made. */
export interface Call {
  method: string;
  path: string;
  /** What followed the path's question mark, such as a list's `cursor`. */
  query: Record<string, string>;
  /** Its headers, as it sent them. */
  headers: Headers;
  /** The JSON it sent, if any. A body of another kind is left unread: a file's. */
  body: unknown;
  /** Aborted when the page gave up on the request. */
  signal: AbortSignal | undefined;
  /** Whether it was to go on after the page is gone (`keepalive`). */
  keepalive: boolean;
}

/** What the fake API answers a request with. */
export type Answer = (call: Call) => Response | Promise<Response>;

const STREAM_HEADERS = {
  "content-type": "text/event-stream; charset=utf-8",
  "x-vercel-ai-ui-message-stream": "v1",
};

export class FakeApi {
  /** Every request, in the order it was made. */
  readonly calls: Call[] = [];
  private readonly answers = new Map<string, Answer[]>();

  /** Answer requests to `route`, such as `"POST /api/session/guest"`, with `answers`:
   * the first request gets the first, and so on; the last one repeats. In a path,
   * `*` stands for one segment. */
  on(route: string, ...answers: Answer[]): this {
    this.answers.set(route, answers);
    return this;
  }

  /** The requests made to `route`. */
  to(route: string): Call[] {
    return this.calls.filter((call) => matches(route, call));
  }

  readonly fetch = async (
    input: RequestInfo | URL,
    init?: RequestInit,
  ): Promise<Response> => {
    // The API client hands over a whole Request; the chat library an address and
    // what to send there.
    const request = input instanceof Request ? input : null;
    const url = new URL(
      input instanceof Request ? input.url : input,
      window.location.origin,
    );
    const headers = request?.headers ?? new Headers(init?.headers);
    // A file's bytes can't be read here: a `File` of the simulated page reaches Node's
    // `Request` as the 13 bytes "[object File]", its headers as they were written. The
    // end-to-end tests hold that a file's bytes arrive (e2e/attach.spec.ts).
    const json = headers.get("content-type")?.includes("json") ?? true;
    const text = !json
      ? ""
      : request !== null
        ? await request.text()
        : typeof init?.body === "string"
          ? init.body
          : "";
    const call: Call = {
      method: (request?.method ?? init?.method ?? "GET").toUpperCase(),
      path: url.pathname,
      query: Object.fromEntries(url.searchParams),
      headers,
      body: text === "" ? undefined : (JSON.parse(text) as unknown),
      signal: request?.signal ?? init?.signal ?? undefined,
      keepalive: request?.keepalive ?? init?.keepalive ?? false,
    };
    const route = [...this.answers.keys()].find((key) => matches(key, call));
    const answers = route === undefined ? [] : (this.answers.get(route) ?? []);
    const earlier = route === undefined ? 0 : this.to(route).length;
    const answer = answers[Math.min(earlier, answers.length - 1)];
    if (answer === undefined) {
      this.unexpected.push(`${call.method} ${call.path}`);
      throw new TypeError("fetch failed");
    }
    this.calls.push(call);
    return answer(call);
  };

  /** Requests no answer was set up for: a test that makes one fails. */
  readonly unexpected: string[] = [];
}

function matches(route: string, call: Call): boolean {
  const [method, path] = route.split(" ");
  if (method !== call.method || path === undefined) {
    return false;
  }
  const pattern = path
    .split("/")
    .map((segment) =>
      segment === "*"
        ? "[^/]+"
        : segment.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"),
    );
  return new RegExp(`^${pattern.join("/")}$`).test(call.path);
}

/** Replace `fetch` with a fake API for the running test. It starts with a guest
 * session, one model that is ready, can reason and can be asked for the chat's tools,
 * no conversations, and nothing used
 * of the usage limits: what a working installation answers a first visit. A model the
 * page asks to have loaded ahead has nothing to load. An account has no API keys, and
 * its plan allows none, as the shipped plans give accounts. The guest keeps no
 * documents, and may keep 3, as the shipped plans give guests. Nobody has instructions,
 * nor a style, and ones that are saved are answered as the API keeps them, the text without
 * the white space at its ends, the style as it was sent; what is read afterwards, a test
 * says. So is what is said of an answer, that it was good or bad: answered as kept, as it
 * was sent. A request the test didn't set up fails the test. */
export function fakeApi(): FakeApi {
  const api = new FakeApi()
    .on("POST /api/session/guest", () => json(201, GUEST))
    .on("GET /api/models", () => json(200, models()))
    .on("GET /api/conversations", () => json(200, listed([])))
    .on("GET /api/usage", () => json(200, usage()))
    .on("POST /api/models/*/warm-up", () => nothing())
    .on("GET /api/keys", () => json(200, keyList()))
    .on("GET /api/documents", () => json(200, documentList()))
    .on("GET /api/instructions", () => json(200, instructions()))
    .on("PUT /api/instructions", (call) => {
      const { text, style } = call.body as { text: string; style?: Style };
      return json(200, instructions(text.trim(), style));
    })
    .on("PUT /api/conversations/*/messages/*/feedback", asKept);
  vi.stubGlobal("fetch", api.fetch);
  onTestFinished(() => {
    expect(api.unexpected, "requests the test set up no answer for").toEqual(
      [],
    );
  });
  return api;
}

// --- Answers ----------------------------------------------------------------------

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** A refusal, as the API words it. */
export function problem(
  status: number,
  detail: string,
  extra: Record<string, unknown> = {},
): Response {
  const body: Problem = {
    type: "about:blank",
    title: "",
    status,
    detail,
    ...extra,
  };
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/problem+json" },
  });
}

/** A refusal the API was recorded giving, such as `limit_reached.json`: the 429 for a
 * question at a usage limit. Its members beyond the usual ones are in no generated
 * type, so a test starts from the real thing. `changes` replaces some of them. */
export function refused(
  name: string,
  changes: Record<string, unknown> = {},
): Response {
  const body = { ...(JSON.parse(recorded(name)) as Problem), ...changes };
  return new Response(JSON.stringify(body), {
    status: body.status,
    headers: { "content-type": "application/problem+json" },
  });
}

/** What the API answers whoever says that an answer was good or bad, or takes that back:
 * what it keeps of it now, which is what it was sent. */
export function asKept(call: Call): Response {
  const { rating } = call.body as { rating: Rating | null };
  return json(200, { rating });
}

/** An answer with nothing in it: 204. For a turn that has ended, there is nothing to
 * read along with. */
export function nothing(): Response {
  return new Response(null, { status: 204 });
}

/** A recorded turn's events, as the API streams them. `answerId` gives the answer
 * another id than the recorded one, for a conversation's second answer. */
export function streamed(name: string, answerId?: string): Response {
  return new Response(events(name, answerId), { headers: STREAM_HEADERS });
}

/** A recorded turn that sends its first `count` events, and then loses its
 * connection: what the browser's `fetch` makes of a network that went away. */
export function brokenAfter(name: string, count: number): Response {
  const first = events(name).split("\n\n").slice(0, count);
  let sent = false;
  const body = new ReadableStream<Uint8Array>({
    // The connection breaks once the events have been read: a stream that errs
    // drops whatever is still waiting to be read.
    pull(controller) {
      if (sent) {
        controller.error(new TypeError("network error"));
        return;
      }
      sent = true;
      controller.enqueue(new TextEncoder().encode(first.join("\n\n") + "\n\n"));
    },
  });
  return new Response(body, { headers: STREAM_HEADERS });
}

/** `answer`, given only once the test calls `release`: a request that takes its
 * time, to see what the page shows meanwhile. */
export function later(answer: Answer): {
  answer: Answer;
  release: () => void;
} {
  let release: () => void = () => undefined;
  const released = new Promise<void>((resolve) => {
    release = resolve;
  });
  return {
    answer: async (call) => {
      await released;
      return answer(call);
    },
    release,
  };
}

/** No answer at all, until the page gives up on the request: then it fails, as a
 * browser's `fetch` does when its request is aborted. */
export function unanswered(): Answer {
  return ({ signal }) =>
    new Promise<Response>((_, fail) => {
      signal?.addEventListener("abort", () => {
        fail(new DOMException("Aborted", "AbortError"));
      });
    });
}

/** A recorded turn that sends its first `count` events, and then nothing more until
 * the page gives up: an answer caught half-way. */
export function heldAfter(name: string, count: number): Answer {
  return ({ signal }) => {
    const first = events(name).split("\n\n").slice(0, count);
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          new TextEncoder().encode(first.join("\n\n") + "\n\n"),
        );
        signal?.addEventListener("abort", () => {
          controller.error(new DOMException("Aborted", "AbortError"));
        });
      },
    });
    return new Response(body, { headers: STREAM_HEADERS });
  };
}

/** A recorded turn that the test sends by hand: `send(count)` sends its next `count`
 * events, and `end` the rest of them, after which the stream ends. Nothing arrives
 * meanwhile, and the page reads on: a test ends the turns it began, or stops them. When
 * the page gives up, the stream ends as `heldAfter`'s does. For one request.
 *
 * `wrote`, a piece of the recorded answer's words and what the test's model wrote in its
 * place, changes that piece alone, and each further one its own: the recorded stream,
 * event for event, of a model that wrote otherwise, as one that names a passage by its
 * number, which no recorded answer does, or, with every piece changed, one that wrote
 * blank space alone. A piece the recording doesn't have fails the test. */
export function sentByHand(
  name: string,
  ...wrote: [string, string][]
): {
  answer: Answer;
  send: (count?: number) => void;
  end: () => void;
} {
  const recordedEvents = events(name)
    .split("\n\n")
    .filter((event) => event.trim() !== "");
  const all = wrote.reduce(
    (written, [piece, instead]) => writtenOtherwise(written, piece, instead),
    recordedEvents,
  );
  let controller: ReadableStreamDefaultController<Uint8Array> | undefined;
  const body = new ReadableStream<Uint8Array>({
    start(given) {
      controller = given;
    },
  });
  let sent = 0;
  // Ended, by its last event or by the page giving up: nothing more can be sent.
  let over = false;
  function send(count = 1) {
    if (over) {
      return;
    }
    for (const event of all.slice(sent, sent + count)) {
      controller?.enqueue(new TextEncoder().encode(`${event}\n\n`));
    }
    sent += count;
    if (sent >= all.length) {
      over = true;
      controller?.close();
    }
  }
  return {
    answer: ({ signal }) => {
      signal?.addEventListener("abort", () => {
        if (!over) {
          over = true;
          controller?.error(new DOMException("Aborted", "AbortError"));
        }
      });
      return new Response(body, { headers: STREAM_HEADERS });
    },
    send,
    end: () => {
      send(all.length - sent);
    },
  };
}

function events(name: string, answerId?: string): string {
  const text = recorded(name);
  return answerId === undefined
    ? text
    : text.replaceAll("01900000-0000-7000-8000-000000000002", answerId);
}

/** A recorded turn's events, each piece of its words that says `piece` saying `instead`,
 * every other event as it was recorded. */
function writtenOtherwise(
  recordedEvents: string[],
  piece: string,
  instead: string,
): string[] {
  let changed = 0;
  const all = recordedEvents.map((event) => {
    if (!event.startsWith("data: {")) {
      return event;
    }
    const chunk = JSON.parse(event.slice("data: ".length)) as {
      type: string;
      delta?: string;
    };
    if (chunk.type !== "text-delta" || chunk.delta !== piece) {
      return event;
    }
    changed += 1;
    return `data: ${JSON.stringify({ ...chunk, delta: instead })}`;
  });
  if (changed === 0) {
    throw new Error(`the recorded answer has no piece "${piece}"`);
  }
  return all;
}

// --- What the API holds -----------------------------------------------------------

const MOMENT = "2026-11-10T12:00:00Z";

export const GUEST: Me = {
  id: "01900000-0000-7000-8000-0000000000e1",
  is_guest: true,
  email: null,
  session_expires_at: "2026-11-17T12:00:00Z",
};

/** Someone with a lasting account. `changes` says how they differ: a guest who signs
 * up keeps the guest's id. */
export function account(changes: Partial<Me> = {}): Me {
  return {
    id: "01900000-0000-7000-8000-0000000000e2",
    is_guest: false,
    email: "ada@example.com",
    session_expires_at: "2026-12-10T12:00:00Z",
    ...changes,
  };
}

export function model(changes: Partial<Model> = {}): Model {
  const made: Model = {
    id: "standard",
    title: "Qwen 3.5 4B",
    provider: "ollama",
    model: "qwen3.5:4b-q4_K_M",
    // On a server of the installation's own, as the shipped file's Ollama: a test of one
    // that runs elsewhere says `outside: true`.
    outside: false,
    context_window: 8192,
    max_output_tokens: 2048,
    then: [],
    status: "ready",
    thinking: true,
    // A question to it can ask for the chat's tools: a test of one that can't says
    // `tools: false`.
    tools: true,
    asked_first: null,
    // Nothing in the way of the shortest question to it: it doesn't keep failing, and
    // it isn't at its provider's limit.
    failing: false,
    retry_after: null,
    passed_over: null,
    passed_over_for: null,
    // The shipped price (config/plans.toml): a credit a token written, a quarter of
    // that read, and a tenth of reading from the cache.
    price: { input: 250_000, output: 1_000_000, cached_input: 25_000 },
    ...changes,
  };
  // As the API lists it: the shortest question to a model that can answer is its own,
  // and nobody is given one to a model that can't, which its status says why, nor one
  // that would be refused for now. A test of another model given it first says so, and
  // why.
  if (!("asked_first" in changes)) {
    made.asked_first =
      made.status === "ready" && made.retry_after === null ? made.id : null;
  }
  if (!("passed_over" in changes) && made.status !== "ready") {
    made.passed_over = made.status;
  }
  // And a model that can answer, whose question would be refused for now, is at its
  // provider's limit itself, for as long as the refusal, unless the test says for longer:
  // the API says no such wait of a model without saying why it isn't asked.
  if (
    !("passed_over" in changes) &&
    made.status === "ready" &&
    made.retry_after !== null
  ) {
    made.passed_over = "limit";
    made.passed_over_for = changes.passed_over_for ?? made.retry_after;
  }
  return made;
}

export function models(changes: Partial<Model> = {}): ModelList {
  return { default: "standard", models: [model(changes)] };
}

/** A second model on offer, which costs nothing: the one the recorded refusal at a
 * usage limit names (`limit_reached.json`). */
export function freeModel(changes: Partial<Model> = {}): Model {
  return model({
    id: "local",
    title: "Local",
    model: "granite4:micro",
    thinking: false,
    price: { input: 0, output: 0, cached_input: 0 },
    ...changes,
  });
}

/** A second model on offer, which the default one names to stand in for it when it
 * can't answer (`then`, ADR 0028): the one the recorded `stood_in.sse` names, with a
 * window of its own, a quarter of the default one's. */
export function secondModel(changes: Partial<Model> = {}): Model {
  return model({
    id: "second",
    title: "Second model",
    model: "second-model:1b",
    context_window: 2048,
    thinking: false,
    ...changes,
  });
}

/** What `GET /api/models` answers where the default model names `secondModel` to stand
 * in for it. `changes` says how the default one differs. */
export function chained(changes: Partial<Model> = {}): ModelList {
  return {
    default: "standard",
    models: [model({ then: ["second"], ...changes }), secondModel()],
  };
}

/** What `GET /api/usage` answers: a guest's plan, of which nothing is used, and no inbox
 * to open. `windows` replaces its two windows, and `changes` says how else it differs, as
 * for an account that may open the inbox. */
export function usage(
  windows: UsageWindow[] = [usageWindow("session"), usageWindow("week")],
  changes: Partial<Usage> = {},
): Usage {
  return {
    plan: { id: "guest", title: "Guest" },
    windows,
    inbox: false,
    ...changes,
  };
}

/** One window of a plan, with a guest's limit at the repository's settings. `changes`
 * says how it differs: what is used, when it starts over. */
export function usageWindow(
  name: UsageWindow["name"],
  changes: Partial<UsageWindow> = {},
): UsageWindow {
  return {
    name,
    limit: name === "session" ? 25_000 : 100_000,
    used: 0,
    reserved: 0,
    // A session opens with the first question that costs something. The week is the
    // calendar's: this one ends with the Sunday after MOMENT.
    resets_at: name === "session" ? null : "2026-11-16T00:00:00Z",
    ...changes,
  };
}

export function turn(changes: Partial<Turn> = {}): Turn {
  const made: Turn = {
    id: "01900000-0000-7000-8000-000000000001",
    model: "standard",
    answered_by: "standard",
    // The API says why whenever another model than the one asked wrote the answer: a test
    // of such an answer says both, or that the record was made before it said why.
    passed_over: null,
    thinking: false,
    status: "completed",
    finish_reason: "stop",
    error: null,
    input_tokens: 12,
    cached_input_tokens: 0,
    output_tokens: 6,
    // It thought nothing: the server counts all of it.
    context_tokens: 18,
    load_ms: null,
    prompt_ms: null,
    generation_ms: null,
    // At the repository's prices: a quarter of a credit for a token read, one for a
    // token written.
    credits: 9,
    capped_by_usage: false,
    started_at: MOMENT,
    first_word_at: MOMENT,
    // Its model's server counted at the end alone, as the fake model does.
    first_word_tokens: null,
    finished_at: MOMENT,
    // Its model was shown no passage of a document: its branch brought none.
    passages: [],
    ...changes,
  };
  // The API says how much of the window a conversation takes only after a turn its
  // model's server counted: one that completed. A test that wants another turn to
  // have a figure says so.
  if (!("context_tokens" in changes) && made.status !== "completed") {
    made.context_tokens = null;
  }
  // A failed turn costs nothing, but one whose model called a tool, which the API counts
  // for what it wrote: a test of that says its credits.
  if (!("credits" in changes) && made.status === "failed") {
    made.credits = null;
  }
  // The model asked wrote its answer, but for a turn that is still running and one that
  // was interrupted. Of an interrupted turn there are two: one the API gave up on, whose
  // process said nothing of it, names no model, and one that a shutdown interrupted
  // names the model that had written, which a test of it says. So does a test of a
  // model that stood in for the one asked, or of a turn whose record names none.
  if (!("answered_by" in changes)) {
    made.answered_by =
      made.status === "running" || made.status === "interrupted"
        ? null
        : made.model;
  }
  return made;
}

export function question(
  id: string,
  text: string,
  parentId: string | null = null,
): StoredMessage {
  return {
    id,
    role: "user",
    parts: [{ type: "text", text }],
    metadata: { parent_id: parentId, created_at: MOMENT, versions: [id] },
  };
}

export function answer(
  id: string,
  text: string,
  parentId: string,
  by: Turn = turn(),
): StoredMessage {
  return {
    id,
    role: "assistant",
    parts: [{ type: "text", text }],
    metadata: {
      parent_id: parentId,
      created_at: MOMENT,
      versions: [id],
      turn: by,
    },
  };
}

/** `message` as one of several versions, the messages that follow the same one: `versions`,
 * by their ids, oldest first, its own among them, as the API says them with each message
 * that is shown. */
export function amongVersions(
  message: StoredMessage,
  versions: string[],
): StoredMessage {
  return { ...message, metadata: { ...message.metadata, versions } };
}

/** `message`, an answer, with what was said of it: `rating`, as the API says it with each
 * answer that is shown. */
export function saidToBe(
  message: StoredMessage,
  rating: Rating | null,
): StoredMessage {
  return {
    ...message,
    metadata: { ...message.metadata, feedback: rating },
  };
}

/** A conversation as the list has it. Its title is on its way only when `changes`
 * says so (`title_pending`). */
export function summary(
  id: string,
  title: string | null,
  changes: Partial<ConversationSummary> = {},
): ConversationSummary {
  return {
    id,
    title,
    title_pending: false,
    created_at: MOMENT,
    last_active_at: MOMENT,
    ...changes,
  };
}

/** One page of the list. `nextCursor` says that there is a page after it. */
export function listed(
  items: ConversationSummary[],
  nextCursor: string | null = null,
): ConversationList {
  return { items, next_cursor: nextCursor };
}

/** A text as a search says it, in pieces: what stands between two asterisks is what was
 * searched for, and the rest what stands around it. `pieces("How is a *flat* fixed?")` is
 * three. */
export function pieces(text: string): TextPiece[] {
  return text
    .split("*")
    .map((piece, at) => ({ text: piece, found: at % 2 === 1 }))
    .filter((piece) => piece.text !== "");
}

/** The message of a conversation that a search found: a question, unless `changes` says
 * an answer, with this excerpt, written as `pieces` reads one. */
export function foundMessage(
  excerpt: string,
  changes: Partial<FoundMessage> = {},
): FoundMessage {
  return {
    id: "01900000-0000-7000-8000-0000000000b1",
    role: "user",
    created_at: MOMENT,
    excerpt: pieces(excerpt),
    ...changes,
  };
}

/** A conversation as a search finds it: `by` says what of it holds the words, its title
 * in pieces, a message, or both. The API finds none by neither. */
export function foundConversation(
  id: string,
  title: string | null,
  by: Partial<Pick<FoundConversation, "title_found" | "message">>,
): FoundConversation {
  return { ...summary(id, title), title_found: [], message: null, ...by };
}

/** One page of what a search found. `nextCursor` says that there is a page after it. */
export function foundPage(
  items: FoundConversation[],
  nextCursor: string | null = null,
): FoundConversations {
  return { items, next_cursor: nextCursor };
}

/** The models of a list as a conversation's read names them: each by its id and title,
 * in the list's order. */
export function titlesOf(list: ModelList): ModelTitle[] {
  return list.models.map(({ id, title }) => ({ id, title }));
}

/** A stored conversation. `unanswered` is for one that ends with a question. `onOffer`
 * are the models on offer that its read names, by default those of the fake API's own
 * list (`models()`): a test that lists others says so, as `titlesOf(chained())`. */
export function conversation(
  id: string,
  messages: StoredMessage[],
  unanswered: Turn | null = null,
  onOffer: ModelTitle[] = titlesOf(models()),
): Conversation {
  return {
    id,
    title: null,
    title_pending: false,
    created_at: MOMENT,
    last_active_at: MOMENT,
    current_leaf_id: messages.at(-1)?.id ?? null,
    messages,
    unanswered,
    // The question it may end with has no answer yet: a test of one that has says so
    // (`answeredBefore`).
    earlier_answers: [],
    models: onOffer,
  };
}

/** `stored`, a conversation that ends with a question, whose question has the answers
 * `earlier` already, by their ids, oldest first: as one asked again leaves it, until its
 * new answer is stored, and for good where none comes. */
export function answeredBefore(
  stored: Conversation,
  earlier: string[],
): Conversation {
  return { ...stored, earlier_answers: earlier };
}

/** What an API key is made of: digits and ASCII letters (ADR 0033). */
const KEY_CHARACTERS =
  "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";

/** `count` characters of a key, drawn as the test runs. No whole key is written in any
 * file of the repository, made up or real: a document writes `act_…`. */
function drawn(count: number): string {
  const picks = crypto.getRandomValues(new Uint8Array(count));
  return Array.from(
    picks,
    (pick) => KEY_CHARACTERS[pick % KEY_CHARACTERS.length] ?? "0",
  ).join("");
}

/** An API key as the account's list has it, made at the fake API's moment, never used,
 * and so having spent nothing. `changes` says how it differs: its id, its name, when it
 * was last used, what it has spent. */
export function listedKey(changes: Partial<ApiKey> = {}): ApiKey {
  return {
    id: "01900000-0000-7000-8000-0000000000a1",
    name: "Deploy script",
    prefix: `act_${drawn(8)}`,
    created_at: MOMENT,
    last_used_at: null,
    spent: { credits: 0, requests: 0 },
    ...changes,
  };
}

/** A key its account revoked, as the list says it apart: a key as listed, revoked at the
 * fake API's moment. `changes` says how it differs, as when it was revoked. */
export function revokedKey(changes: Partial<RevokedKey> = {}): RevokedKey {
  return { ...listedKey(), revoked_at: MOMENT, ...changes };
}

/** What `GET /api/keys` answers: these keys, in this order, and how many the plan
 * allows at once; then the keys revoked, in this order, and whether more were revoked
 * than those. An account with none, on a plan that allows none, without any. */
export function keyList(
  keys: ApiKey[] = [],
  atMost = 0,
  revoked: RevokedKey[] = [],
  moreRevoked = false,
): KeyList {
  return { keys, at_most: atMost, revoked, more_revoked: moreRevoked };
}

/** What `POST /api/keys` answers: a key just made, with the whole of it, of a key's
 * form (`act_`, 8, `_`, 43) and drawn as the test runs, its prefix its first twelve
 * characters. `changes` says how it differs, as its id and name. */
export function madeKey(changes: Partial<ApiKey> = {}): NewKey {
  const key = `act_${drawn(8)}_${drawn(43)}`;
  return {
    ...listedKey(changes),
    ...("prefix" in changes ? {} : { prefix: key.slice(0, 12) }),
    key,
  };
}

/** What `GET` and `PUT /api/instructions` answer: the account's instructions as they are
 * kept, and its style, neither unless a test says one. */
export function instructions(text = "", style: Style = null): Instructions {
  return { text, style };
}

/** A document as the API says it, uploaded at the fake API's moment: a short text,
 * `waiting` to be read, as the upload's answer says it. `changes` says how it differs:
 * its state, why it failed. */
export function uploaded(
  id: string,
  name: string,
  changes: Partial<UploadedDocument> = {},
): UploadedDocument {
  return {
    id,
    name,
    kind: "text",
    byte_count: 120,
    uploaded_at: MOMENT,
    state: "waiting",
    failed_for: null,
    ...changes,
  };
}

/** What `GET /api/documents` answers: these documents, newest first, and a guest's
 * plan on the shipped plans, which keeps 3, on an installation that reads documents,
 * which takes a file of 10,000,000 bytes at the most. `changes` says how it differs. */
export function documentList(
  documents: UploadedDocument[] = [],
  changes: Partial<DocumentList> = {},
): DocumentList {
  return { documents, at_most: 3, bytes_at_most: 10_000_000, ...changes };
}

/** A chat as the inbox lists it: on Telegram, which asked for a person at the fake API's
 * moment, and which nobody has. `changes` says how it differs: its id, its channel, what
 * it wrote to ask, who has it. */
export function askedChat(changes: Partial<InboxChat> = {}): InboxChat {
  return {
    id: "01900000-0000-7000-8000-0000000000f1",
    channel: "telegram",
    asked_at: MOMENT,
    request: "Can I talk to a person?",
    taken_at: null,
    taken_by_you: false,
    ...changes,
  };
}

/** What `GET /api/inbox` answers: these chats, in this order, and whether more asked than
 * those. An inbox where no chat asked, without any. */
export function inbox(chats: InboxChat[] = [], more = false): Inbox {
  return { chats, more };
}

/** A line of a chat: what one side wrote, at the fake API's moment unless `at` says
 * another. */
export function inboxLine(
  by: InboxLine["by"],
  text: string,
  at = MOMENT,
): InboxLine {
  return { by, text, at };
}

/** What `GET /api/inbox/{chat_id}` answers: the chat of `askedChat`, with these lines,
 * oldest first, and none before them. `changes` says how it differs, as who has it. */
export function chatLines(
  lines: InboxLine[] = [inboxLine("person", "Can I talk to a person?")],
  changes: Partial<InboxChatLines> = {},
): InboxChatLines {
  return {
    id: askedChat().id,
    channel: "telegram",
    asked_at: MOMENT,
    lines,
    earlier: false,
    taken_at: null,
    taken_by_you: false,
    ...changes,
  };
}

/** What `POST /api/inbox/{chat_id}/take-over` answers: the chat is yours since the fake
 * API's moment, and whether it could be told. */
export function takenOver(told = true): TakenOver {
  return { taken_at: MOMENT, told };
}

/** What `POST /api/inbox/{chat_id}/hand-back` answers: whether the chat could be told. */
export function handedBack(told = true): HandedBack {
  return { told };
}

/** A key that was just made, as the list has it afterwards: without the key itself. */
export function asListed(made: NewKey): ApiKey {
  return {
    id: made.id,
    name: made.name,
    prefix: made.prefix,
    created_at: made.created_at,
    last_used_at: made.last_used_at,
    spent: made.spent,
  };
}
