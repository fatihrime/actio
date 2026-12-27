// How the page asks the API for an answer: what it posts, and how it reads the reply.
// And how it reads along with an answer that is being written without it.
//
// The chat library (`ai`) would post the whole conversation to a route of its own
// shape. Actio's API keeps the conversation itself, so the page sends only what is
// new: the question, and the message it follows. See ADR 0014.

// First, before the chat library is evaluated.
import "./validator";

import { DefaultChatTransport } from "ai";

import {
  ApiProblem,
  fetchStream,
  turnStreamUrl,
  turnsUrl,
} from "@/lib/api/client";
import type { TurnRequest } from "@/lib/api/client";

import type { ChatMessage } from "./messages";

/** What the library tells a transport about the request it wants made. */
interface Asked {
  /** The messages on the page, ending with the question to answer. */
  messages: ChatMessage[];
  /** `submit-message`: the last message is new. `regenerate-message`: it is already
   * stored, and wants another answer. */
  trigger: "submit-message" | "regenerate-message";
  /** Whether the model should reason before it answers. */
  thinking: boolean;
  /** The model to ask, by its id. Left out: the installation's default one. */
  model?: string;
  /** The documents a new question brings, by their ids, in the order of its rows. Left
   * out, or none: the question brings none, and says nothing of them. */
  documents?: readonly string[];
  /** Whether the model may use the chat's tools (ADR 0068). Left out, or false: the
   * request says nothing of them. */
  tools?: boolean;
}

/** The body to post to `/api/conversations/{id}/turns`: the API's `TurnRequest`, whose
 * `tools` the generated type requires, since it has a default, and which a request names
 * only where it asks for them. */
export type TurnBody = Omit<TurnRequest, "tools"> &
  Partial<Pick<TurnRequest, "tools">>;

/** The body to post to `/api/conversations/{id}/turns`. It names `tools` only when they
 * are asked for: a request without them is the one the page sent before it had a switch
 * for them, to the byte (ADR 0072). */
export function turnRequest({
  messages,
  trigger,
  thinking,
  model,
  documents = [],
  tools = false,
}: Asked): TurnBody {
  const question = messages.at(-1);
  if (question?.role !== "user") {
    throw new Error(
      "Only a question can be answered: the last message isn't one.",
    );
  }
  // The default model is asked for by naming none: which one that is, is the API's
  // to say. The tools, by naming them alone where they are asked for.
  const how = {
    thinking,
    ...(model === undefined ? {} : { model }),
    ...(tools ? { tools: true } : {}),
  };
  if (trigger === "regenerate-message") {
    return { answer_to: question.id, ...how };
  }
  return {
    message: {
      id: question.id,
      // Only the text is the sender's to send. The API refuses anything else.
      parts: question.parts.flatMap((part) =>
        part.type === "text" ? [{ type: "text", text: part.text }] : [],
      ),
      // A question that brings none is sent as it was before there were documents.
      ...(documents.length > 0 ? { documents: [...documents] } : {}),
    },
    // The message before it on the page: the answer it follows, or nothing for a
    // conversation's first question.
    parent_id: messages.at(-2)?.id ?? null,
    ...how,
  };
}

/** What a caller passes along with a message, for `turnRequest` to pick up. */
export interface TurnOptions {
  thinking: boolean;
  model?: string;
  /** The documents a new question brings: another answer asked for brings none. */
  documents?: readonly string[];
  /** Whether the model may use the chat's tools: another answer asked for asks as a new
   * question would. */
  tools?: boolean;
}

/** What a caller passes to the library's `resumeStream`, as its `metadata`: the turn
 * to read along with, by its id. */
export interface JoinOptions {
  turn: string;
}

/** How long a request that asks for an answer, asked to be given up before the server
 * answered it, is still waited for, counted from that moment: then it is given up as it
 * is, and the server may still store its question. Above the 15 s the API gives a
 * question to be embedded before it refuses it (`SEARCHED_WITHIN` in
 * `apps/api/src/actio/chat/starting.py`). Without a bound, a Stop on a connection that died
 * would wait for as long as the browser does. */
export const GIVEN_UP_AFTER_MS = 20_000;

/** `fetch` for a conversation's turns. The request that asks for an answer, the
 * library's `POST`, is given up only once the server has answered it, whoever asks for
 * it to be given up: Stop, or the conversation leaving the page, at which the library
 * gives it up too (ADR 0022, revision "a question's request is given up only once the
 * server has answered it"). Given up at once, as it was before, the server stored and
 * answered a question whose request had gone before its answer began, unseen: the read
 * of the conversation that a Stop makes didn't find it yet.
 *
 * So the library's signal never reaches the browser's request, which has one of its
 * own. Asked to be given up before the server answered, the request goes on, and:
 *
 * - answered with the stream, its turn is committed, by the API's own order: the
 *   request is given up then, nothing of the stream read, and it fails as an aborted
 *   `fetch` does. Whoever pressed Stop then finds the turn running, and stops it;
 * - refused, nothing of it was kept: the refusal is handed to `unheard`, and thrown on.
 *   The library, which asked for the request to be given up, takes whatever comes for
 *   that end, and reports no error of it;
 * - with no answer within `GIVEN_UP_AFTER_MS`, it is given up as it is.
 *
 * Once the server has answered, a request asked to be given up is given up at once,
 * as the stream being read breaks off. The request that joins a turn's stream, the
 * library's `GET`, is given up at once whenever it is asked to: its turn exists
 * already. */
async function fetchTurn(
  input: RequestInfo | URL,
  init: RequestInit | undefined,
  unheard: (refusal: ApiProblem) => void,
): Promise<Response> {
  const asked = init?.signal;
  if (init?.method !== "POST" || asked === undefined || asked === null) {
    return fetchStream(input, init);
  }
  // Given up before it was sent: it is never sent.
  asked.throwIfAborted();
  const own = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const bounded = () => {
    timer = setTimeout(() => {
      own.abort(asked.reason);
    }, GIVEN_UP_AFTER_MS);
  };
  asked.addEventListener("abort", bounded, { once: true });
  let response: Response;
  try {
    response = await fetchStream(input, { ...init, signal: own.signal });
  } catch (error) {
    if (asked.aborted && error instanceof ApiProblem) {
      unheard(error);
    }
    throw error;
  } finally {
    clearTimeout(timer);
    asked.removeEventListener("abort", bounded);
  }
  if (asked.aborted) {
    // The turn is the server's now. The connection closes, and the API's reader
    // leaves: nothing of the stream is read.
    own.abort(asked.reason);
    asked.throwIfAborted();
  }
  asked.addEventListener(
    "abort",
    () => {
      own.abort(asked.reason);
    },
    { once: true },
  );
  return response;
}

/** One conversation's turns, as the chat library reaches them. */
export interface Turns {
  /** The library's connection to them. */
  transport: DefaultChatTransport<ChatMessage>;
  /** The refusal of a request for an answer that came once the request had been asked
   * to be given up, which the library reports to nobody (`fetchTurn`), if one came
   * since this was last asked: handed back once. The library says that the reading
   * ended right after it came (`onFinish`), which is where it is asked for. */
  unheard: () => ApiProblem | null;
}

/** One conversation's turns: the library's connection to them, and the refusal it
 * reports to nobody. */
export function turnTransport(conversationId: string): Turns {
  let unheard: ApiProblem | null = null;
  const transport = new DefaultChatTransport<ChatMessage>({
    api: turnsUrl(conversationId),
    fetch: (input, init) =>
      fetchTurn(input, init, (refusal) => {
        unheard = refusal;
      }),
    prepareSendMessagesRequest: ({ messages, trigger, body }) => {
      const options = body as Partial<TurnOptions> | undefined;
      return {
        body: turnRequest({
          messages,
          trigger,
          thinking: options?.thinking === true,
          model: options?.model,
          documents: options?.documents,
          tools: options?.tools === true,
        }),
      };
    },
    // Joining a stream: the library would ask for one by the conversation alone. The
    // API streams a turn, so the turn is named, and its stream is read from the
    // answer's first event (ADR 0022).
    prepareReconnectToStreamRequest: ({ requestMetadata }) => {
      const turn = (requestMetadata as Partial<JoinOptions> | undefined)?.turn;
      if (typeof turn !== "string") {
        throw new Error(
          "Only a turn can be read along with: no turn was named.",
        );
      }
      return { api: turnStreamUrl(conversationId, turn) };
    },
  });
  return {
    transport,
    unheard: () => {
      const taken = unheard;
      unheard = null;
      return taken;
    },
  };
}
