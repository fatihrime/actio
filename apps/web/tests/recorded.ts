// What the API really sends, as files the API's own tests keep true.
//
// - `apps/api/tests/fixtures/turns/`: streamed answers and a stored conversation. A
//   Python test fails when the API stops producing exactly these files.
// - `apps/api/tests/fixtures/gateway/`: chat completions of the developer gateway's,
//   streamed and whole, as OpenAI's SDKs read them, its messages, whole and streamed, as
//   Anthropic's read them, and its responses, whole and streamed, as OpenAI's read them,
//   each form's by its name's start, kept true the same way.
// - `apps/api/openapi.json`: the API's description of itself.
//
// The web app's tests read them, so they never run on a guess of what the API says.
import { readFileSync } from "node:fs";
import path from "node:path";

const api = path.join(import.meta.dirname, "../../api");

/** A recorded turn, such as `answer.sse`, or the recorded `conversation.json`. */
export function recorded(name: string): string {
  return readFileSync(path.join(api, "tests/fixtures/turns", name), "utf8");
}

/** Where the API's recorded description is. */
export const API_DESCRIPTION = path.join(api, "openapi.json");

/** A streamed answer, as `fetch` would give it: the events of a recorded turn. */
export function streamed(name: string): Response {
  return new Response(recorded(name), {
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "x-vercel-ai-ui-message-stream": "v1",
    },
  });
}

/** A recorded chat completion of the developer gateway's, as `fetch` would give it: a
 * stream's events, such as `words.sse`, or the body of a whole answer, `whole.json`; or
 * a recorded message, whole, such as `message.json`, or streamed, such as
 * `message.sse`; or a recorded response, whole, such as `response.json`, or streamed,
 * such as `response.sse`. */
export function answeredAtTheGateway(name: string): Response {
  const kind = name.endsWith(".sse")
    ? "text/event-stream; charset=utf-8"
    : "application/json";
  return new Response(
    readFileSync(path.join(api, "tests/fixtures/gateway", name), "utf8"),
    { headers: { "content-type": kind } },
  );
}

/** The ids in the recorded files. */
export const RECORDED = {
  conversation: "01900000-0000-7000-8000-0000000000c1",
  question: "01900000-0000-7000-8000-0000000000a1",
  turn: "01900000-0000-7000-8000-000000000001",
  answer: "01900000-0000-7000-8000-000000000002",
  // The question's second answer, that of `again.sse`, beside the one above.
  secondAnswer: "01900000-0000-7000-8000-000000000004",
  // The documents the question of `passages.sse` and `with_documents.json` brought.
  manual: "01900000-0000-7000-8000-0000000000d1",
  notes: "01900000-0000-7000-8000-0000000000d2",
} as const;
