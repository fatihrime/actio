# fakellm

A deterministic, OpenAI-compatible fake LLM server. Tests and the local stack use it in place of a real model, so they run offline and fast, with exact expected outputs.

## Run it

```sh
uv run fakellm                                   # http://127.0.0.1:8100, "fake-chat" and "fake-quiet"
uv run fakellm --port 9000 --model a --model b
```

Point any OpenAI-compatible client at `http://127.0.0.1:8100/v1`. To try it in a browser, open `http://127.0.0.1:8100/docs`. Like other API servers, it has no page at `/`.

## What it does

- `POST /v1/chat/completions` replies `Echo: <last user message>`:
    - as one JSON response;
    - or, with `"stream": true`, as server-sent events ending with `data: [DONE]`.
- **A second model, `fake-quiet`, says nothing by itself.** Its reply has no text, and ends as a finished reply does, with the finish reason `stop`. It says only what `[[say: ...]]` tells it to (below). Served under any other name, the fake echoes.
    - It stands in for a model asked for a conversation's title. That request quotes the question after the same instructions each time, so an echo would be the same words for every conversation.
- Each word, with the whitespace after it, counts as one token. `usage` reports those counts. With `stream_options.include_usage`, a stream ends with OpenAI's extra usage chunk.
- `max_completion_tokens` (or the older `max_tokens`) cuts the reply short and sets `finish_reason` to `length`.
- Unknown models get a 404 and invalid requests a 400, both in OpenAI's error format.
- `GET /v1/models` lists the served models, and `GET /healthz` reports `ok`.
- **`POST /v1/embeddings` turns texts into vectors,** under every name the fake serves, in OpenAI's form: `input`, one text or a list of them, none empty; `encoding_format`, `float` unless it says `base64`, the numbers as little-endian 32-bit floats; and `dimensions`, how many numbers a vector has, from 1 to 4,096, 1,024 unless asked, as `bge-m3` gives. `usage` counts the texts' tokens as a chat's are counted.
    - **A vector is made of the text's words alone,** the same in every process and on every machine. The words are the text's runs of word characters, Unicode's, so Turkish words count, each lower-cased, with Turkish's dotted and dotless i as one letter, which Python's `lower` alone keeps apart, and a letter and its accent as one character, however they were typed: `İZMİR`, `IZMIR` and `ızmır` are the word `izmir`. Each word adds 1 or -1 at eight places of the vector, the places and the signs taken from the SHA-256 digest of the word, never from Python's own `hash`, which differs from process to process; the sum is scaled to length 1. A text without a word, or whose words cancel out, gets one fixed vector of length 1, its first number 1.
    - **So a test of a search can say beforehand which text is nearest:** the same text always gives the same vector; the order of its words and their case change nothing; and two texts that share words are nearer by cosine than two that share none, but where the places of two words meet, which at 1,024 numbers is rare.
    - **No directive applies to a text:** `[[fail: 503]] hello` is embedded as the words `fail 503 hello`.

The official `openai` SDK is tested against it, including its tool calls, a call's thought signature handed back, its rate-limit error, the error a stream ends with, and its embeddings, which it asks for as `base64` unless told otherwise.

## Scripting a reply

Put directives in the last user message to change what the fake does. They are left out of the echoed text, and work alike under every name the fake serves, but where `[[only: ...]]` keeps them to one.

| Directive | Effect |
|---|---|
| `[[think: some text]]` | Reason first: the text streams as `reasoning`, before the answer |
| `[[call: get_weather {"city": "Izmir"}]]` | Call a tool instead of answering. Repeat it for several calls. The arguments stream in fragments, as OpenAI's format allows |
| `[[signature: c2lnbmF0dXJl]]` | Give the call scripted before it this thought's signature, any text that isn't empty, as the Gemini API's OpenAI-compatible layer gives one: `extra_content: {"google": {"thought_signature": "…"}}` on the call, in a stream on its opening fragment alone. Once a call: a call after it has none of its own. It counts for nothing in `usage` |
| `[[fail: 503]]` | Answer with this HTTP status, in OpenAI's error format. A 429 adds `Retry-After: 1` |
| `[[fail: 400 context_length_exceeded]]` | The same, with this error code |
| `[[error: tool_use_failed]]` | Streamed, the reply streams as ever, and then, in the place of its finish, a line `event: error` and the error, with this code, as Groq's layer refuses an answer it has written: no finish reason, no usage, no `[DONE]`. Not streamed, a 400 in OpenAI's error format with this code, as Groq answers a whole request it refuses. The code is one word |
| `[[retry-after: 30]]` | With `[[fail: 429]]`, the seconds its `Retry-After` says, in the place of 1: a whole number, 0 or more. With another status, or without `[[fail: ...]]`, it changes nothing. For a test of a provider that names a wait longer than Actio waits out itself |
| `[[drop: 2]]` | Stream 2 tokens, then end the stream without a finish reason or `[DONE]` |
| `[[delay: 0.5]]` | Wait this many seconds before answering (30 at most) |
| `[[pace: 0.05]]` | Wait this many seconds between the pieces of a streamed reply (5 at most), as a real model takes its time. For tests that stop an answer half-way, or watch a page follow it |
| `[[say: Flat tyres]]` | For `fake-quiet`: reply with this text. Several are joined by a space, in order. `fake-chat` echoes as ever. A request that quotes the question, such as one for a conversation's title, carries the question's directives with it, so a test names its conversation by typing |
| `[[only: fake-frail]]` | Keep the message's other directives, before it and after it, to the model served under this name: asked under any other, the reply is as if the message had none, the echo, or nothing from `fake-quiet`, whose `[[say: ...]]` doesn't apply either. The name is one the fake serves, given once: another, an empty one, or a second `[[only: ...]]`, is a 400 |

```sh
curl -s -w '\n' http://127.0.0.1:8100/v1/chat/completions -H 'content-type: application/json' -d '{
  "model": "fake-chat",
  "messages": [{"role": "user", "content": "[[think: two plus two]] What is 2+2?"}]
}'
```

- **Why in the message, and not a control API:** the fake keeps no state between requests, so tests can run in any order and in parallel. A test that drives the whole stack through a browser can script it by typing into the chat box.
- **Only the user scripts it.** Directives in earlier messages, or inside a tool's result, are plain text.
- **After a tool's result,** the reply echoes that result, and `fake-quiet` says nothing. An agent loop that was scripted to call a tool therefore gets a plain answer on its next step, not the same call again.
    - When the request's earlier answers send calls back with their thoughts' signatures, at `extra_content.google.thought_signature`, the echo names them after the result, in the request's order: `Echo: 18 degrees Signed: c2lnbmF0dXJl`, and with two `… Signed: first second`. So a test sees from the reply what a client sent back. Without any, the reply is the echo alone.
- **What `[[error: ...]]` is for:** a provider that refuses an answer after writing it, as Groq's layer does one for its use of tools, `[[error: tool_use_failed]]`. Its error quotes what the reply's chunks wrote, as `failed_generation`, with `type` `invalid_request_error` and `status_code` 400. Actio reads that code as a refusal for the answer's use of tools; any other code reads to it as an answer that broke off, which counts against its model's circuit breaker.
    - With `[[drop: 2]]` too, the two tokens come, and then the error.
    - With `[[fail: 503]]` too, the request fails with that status, and no error follows: a status comes before anything is streamed.
- **What `[[only: ...]]` is for:** a model that fails where the one that stands in for it answers. Actio asks a model's stand-in the same question when the model fails before its first word, and without it the fake does what the question says under whatever name it is asked: the stand-in would fail the same way. Served under several names (`--model`), the fake fails, refuses with a wait, or holds back its answer under one of them alone: `[[only: fake-frail]] [[fail: 503]] Name a bike part.` fails under `fake-frail`, and is answered `Echo: Name a bike part.` under `fake-chat`.
    - Every directive is read under every name all the same: one that can't be read is a 400 whoever is asked.
    - It keeps no state: each request is judged by its own message and the name it is asked under. What a reply counts is as for any reply: every word of the message read, the reply's words written.
    - After a tool's result it changes nothing, as no directive does there.
- **A directive that can't be read is a 400,** so a typo in a test's script fails that test instead of being echoed back. So is a signature with no call before it, or a second one for the same call.
- **Tokens stay countable:** reasoning words count as output tokens, and a tool call costs its name plus the words of its arguments. The output limit cuts the reasoning first, then the answer; it never cuts a tool call.
