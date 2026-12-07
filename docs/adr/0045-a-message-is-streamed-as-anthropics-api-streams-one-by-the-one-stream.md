# 0045. A message is streamed as Anthropic's API streams one, by the one stream a chat completion has, in events of its own

- **Status:** accepted
- **Date:** 2026-12-04

## Context

`POST /v1/messages` answers a program's messages with one whole message in the form Anthropic's Messages API has, asked by the very body a chat completion is asked by ([ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md)), and refused `stream: true` by name. Both of Anthropic's SDKs send `stream: true` for their `stream()` helpers, and a long answer can be asked of them no other way: each refuses, before it sends, a whole answer it reckons would take over ten minutes, `max_tokens` from 21,334 up ("Measured"). This decision is that stream, text alone. Tools are the next step, with a record of their own.

What the choice had to fit:

- **A chat completion is streamed already** ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md)): the response begins with the model's first piece, and until then everything is a whole answer's, statuses as JSON and the 499 at a hang-up; the relay hands each piece on as it comes and never waits for the program (`_Pieces`); how the answer ended is said only once the request is recorded; what goes wrong after the first piece is the stream's last event; an answer that completed without a piece is a stream all the same; and the response's own class stops the model however the response is over (`_Streaming`). A message is asked by the same body, of the same models, through the same relay.
- **Anthropic's stream on the wire,** as both SDKs this repository has read it, the Python SDK `anthropic` 2.17.0 and the JavaScript SDK `@anthropic-ai/sdk` 1.16.0: server-sent events, each with an `event:` line that names its type and a `data:` line whose JSON says the same `type`; `message_start` with the message, its `content` empty; for each block, `content_block_start`, `content_block_delta`s and `content_block_stop`; then `message_delta`, with `stop_reason`, `stop_sequence` and a `usage`, and `message_stop`; `ping` between them, and `error`.
- **What Actio knows, and when:** a model's provider counts the tokens read and written only at the answer's end, with its `Finish`; at the first piece there is Actio's own guess at the prompt, made once by the body (`prompt_tokens`, `signature_tokens`), which `POST /v1/messages/count_tokens` answers ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)).
- **A whole message's blocks** are the answer's parts, a run of pieces of one kind each, a thought's or the words' (`Answer._write` in `actio.chat.answering`), a thought's `signature` always `""` (ADR 0044).
- **No call of a tool reaches a message:** a request here offers no tools, and `relay.relay` raises `ToolNotOfferedError` for a call by a model offered none, before it hands one on.
- **One person maintains it:** no new dependency, setting or migration.

## Options considered

**How the stream is written** (decision 1):

1. **A second stream beside the first,** the chat completion's `_streamed` copied for Anthropic's events.
    - Con: every line of the order would be there twice, the first piece, the error after it, the answer of no piece, the 500's words, the log of a mistake, and each change to how a stream ends would have to be made twice, and would drift.
2. **One stream, two forms.** Chosen.
    - Pro: the order is written once, in `actio.api.gateway`, and each form says only how its events are written, in its own module.
    - Con: the order asks each form for the same few things, through a writer of each form's own, so OpenAI's `Stream` took two methods it didn't have.

**What `message_start` says of the tokens** (decision 3):

1. **Zeros,** since nothing is counted yet.
    - Con: Anthropic's own stream says what was read at its start, counted already ("Measured"), so a program may read it there, and would show 0 tokens read for every answer.
2. **Actio's guess at what the model reads, and zeros beside it.** Chosen.
    - Pro: a program of either kind shows about the right number, and one on a current SDK, which takes `message_delta`'s four counters over the start's ("Measured"), the counted one.
    - Con: a guess, which was seen about a tenth out against Groq's count, and as much as a third under or a half over against the two local models' ([ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md)).

**A line that keeps a silent connection open** (decision 2):

1. **A `ping`** every so often, as Anthropic's own servers send one.
    - Con: a timer, and an event, that no other stream of the gateway has: a chat completion's sends nothing while its model is silent ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md)), and after the first piece the model's client ends an answer that is silent for 20 s.
2. **None.** Chosen.
    - Pro: both SDKs skip a `ping`, so one can be added later without a change to any program ("Measured").

**What comes before an error after the first piece** (decision 4):

1. **The open block's `content_block_stop` first,** so that every block begun is stopped.
    - Con: nothing to gain: both SDKs raise at the error whether or not the block was stopped ("Measured"), and the stop would say a block was whole that wasn't.
2. **The error alone, and nothing after it.** Chosen.
    - Pro: as a chat completion's stream ends: the error is the last thing said.

## Decision

**With `stream: true`, `POST /v1/messages` streams its answer as Anthropic's Messages API streams a message, from the model's first piece on, by the one stream a chat completion has: the order is written once for both forms, and only how each event is written is the form's own.**

**1. One stream, two forms.** What a streamed answer does is written once, in `actio.api.gateway`: which way out a request takes, its stream once a piece was handed on and its program is still there, the empty 499 when its program hung up, its stream all the same when it completed without a piece, and otherwise the whole answer for its route to make (`_Asked.answered_as`); and what the stream sends, its first event with the first piece, the events of each piece as it comes, then, once the request is recorded and never before, how it ended, or the problem of a request that didn't complete as its last event, a mistake of Actio's own in `answering.EXPLANATIONS["internal_error"]`'s words with 500's kind (`_streamed`); and the response's class that stops the model and says a mistake in the log once the response is over (`_Streaming`, as before). Each route gives it its form (`_Form`): the writer of its events once the model that writes is known, by that model's name, and its error event. OpenAI's writer is `openai_format.Stream`, as it was, with two methods more, `handed` and `ended`, which hold what `_streamed` did for it, the place of each call among the calls and the last chunk, the usage when asked for and `[DONE]`; Anthropic's is `anthropic_format.MessageStream`. A chat completion's stream is byte for byte as it was, and no file recorded before it changed.

A call of a tool reaches the order as a `relay.Called`, beside the pieces, and goes to the form's writer like any piece (`handed`). Anthropic's writer has no event for one yet: it writes the pieces it is handed, and a call is none of them, and the relay fails a model that calls a tool where none was offered before it hands the call on, so none comes. The step that offers tools here adds a call's block to that writer, and nothing of the order.

**2. The events,** each two lines and an empty one, `event: <type>` and `data: <compact JSON, its text as it is>`, the `type` in the JSON the same word (`anthropic_format.event`). Both SDKs skip an event without its `event:` line ("Measured"). For an answer that completes:

```
event: message_start
data: {"type":"message_start","message":{"id":"msg_…","type":"message","role":"assistant","model":"standard","content":[],"stop_reason":null,"stop_sequence":null,"usage":{"input_tokens":22,"output_tokens":0,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}

event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"…"}}

event: content_block_stop
data: {"type":"content_block_stop","index":0}

event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"…"}}

event: content_block_stop
data: {"type":"content_block_stop","index":1}

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},"usage":{"input_tokens":12,"output_tokens":5,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}

event: message_stop
data: {"type":"message_stop"}
```

- **`message_start` goes with the first piece,** as a chat completion's first chunk does: its `model` the model that writes, and for an answer that completed without a piece the ending's `answered_by`, or else the model asked; its `id` the whole answer's, `msg_` and the request's id.
- **A block is a run of pieces of one kind,** which is what a part of the whole answer is: it begins with the first piece of its kind, `index` from 0 in the order begun, has one `content_block_delta` a piece, as it comes, and stops when a piece of the other kind comes, before that one's block begins, or when the answer has ended. So a stream's blocks are the whole answer's, one for one, for any order of thoughts and words, back and forth too. A piece is never empty, so no block begins for nothing, and an answer of a thought alone has one block.
- **A thought's block begins `{"type":"thinking","thinking":"","signature":""}`,** and no `signature_delta` follows: its signature is the whole answer's, always empty. Neither SDK needs one ("Measured").
- **`message_delta` and `message_stop` are said only once the request is recorded:** the open block's `content_block_stop` first, then `message_delta`, with `stop_reason` by the whole answer's one table (`anthropic_format.STOP_REASONS`, through `_stop_reason`), `stop_sequence` always `null`, and in `usage` the whole answer's four numbers from the ledger's row, then `message_stop`. The request's place among what its key has under way is back by then ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)).
- **An answer that completed without a piece:** `message_start`, `message_delta` and `message_stop`, and no block.
- **No `ping`, and no comment line.**
- **The response:** 200, `text/event-stream; charset=utf-8`, `Cache-Control: no-store` and `X-Accel-Buffering: no`, the chat completion's stream's values, from the same constants (`openai_format.STREAM_MEDIA_TYPE`, `STREAM_HEADERS`), since the response's class is the same. Both SDKs send `accept: application/json` with `stream: true`: the header isn't looked at.

**3. `message_start` says Actio's guess at what the model reads, and `message_delta` what was counted.** `message_start`'s `usage.input_tokens` is the guess the request was asked by, as the model that writes reads it, `OfferedModel.reads(tokens, signatures)` of the two guesses `_ask` made once: the very number `POST /v1/messages/count_tokens` answers for the same `model`, `messages` and `system` when the model asked writes. The other three are 0. Each member's description in the API's description says which is which.

**4. What goes wrong after the first piece is the stream's last event:** `event: error`, `data: {"type":"error","error":{"type":…,"message":…}}`, the body the same failure has as a status (`anthropic_format.error_body`, written once for a body and an event, through `error_event`), its `type` by the status the whole answer would have carried, and its words the problem's, `gateway.COUNTED` after them where the failure was counted. Nothing follows it: no `content_block_stop` for the open block, no `message_delta`, no `message_stop`. Before the first piece everything is a status, as for a whole message: a refusal, a model that failed, a shutdown, a row that couldn't be written, a mistake of Actio's own, and the 499 after a hang-up.

**5. The request:** `stream: true` is taken (`anthropic_format.streams`); `false`, or left out, is the whole message as before, byte for byte. Its refusal by name, and its words, are gone; `tools` and `output_config.format` stay refused, in that order.

**6. Where a stream's schema enters the description.** `POST /v1/messages`'s 200 names its stream's schema under `text/event-stream`, as the chat completion's 200 names its chunk: `AnthropicStreamEvent`, one schema that is any of the stream's seven events by its `type` (`anthropic_format.EVENT_SCHEMA`), each a `Described` model of `anthropic_format`, the six of an answer and the error, whose body is `AnthropicErrorResponse`. Both streams' schemas enter the description in one place, about what the gateway streams, `gateway.describe_streams`, which `create_app` gives `problems.install` to run once the description is built: `problems.describe` keeps the two errors' schemas and the 4xx and 5xx responses, and says nothing of a chunk or an event. `actio.api.problems` imports nothing of `actio.api.gateway`, which imports it. `ChatCompletionChunk` is in the recorded description as it was, its place among the schemas moved to after the errors'.

**7. Recorded,** in `apps/api/tests/fixtures/gateway/`, beside the chat completion's, each compared byte for byte with what the route answers in `apps/api/tests/test_gateway_fixtures.py`, and recorded again by the same switch: `message.json`'s answer (`message.sse`), `message_thought.json`'s (`message_thought.sse`), a model that stood in (`message_stood_in.sse`), an answer cut at its longest (`message_cut_off.sse`), an answer of no piece (`message_nothing.sse`), and two that end in an error after some words, a model's stream that broke off and a shutdown (`message_broke_off.sse`, `message_stopping.sse`). A file whose name starts with `message` and ends with `.sse` is in Anthropic's form; every other `.sse` file of the folder, in OpenAI's.

**8. Held against answers of Anthropic's own API,** kept in a folder of their own below it, `apps/api/tests/fixtures/gateway/anthropic/`: six answers recorded once ("Measured"), each as the bytes its server sent, a short answer streamed (`words.sse`), the same asked whole (`whole.json`), one with its thought shown (`thought.sse`), one cut at `max_tokens` (`cut_off.sse`), one ended at a stop sequence (`stop_sequence.sse`), and the refusal of a model that doesn't exist, asked for as a stream (`not_found.json`). Nothing of them was changed but what names the account that asked: a message's id and a request's are stand-ins, and so is the thought's signature; and the two bodies end with a line break, which the commit hooks give a file. `apps/api/tests/test_messages_recorded.py` holds the gateway's recorded messages to them, reading files alone: a streamed message has the real stream's events in the real stream's order, a run of a block's deltas taken as one, but for the two kinds the gateway never sends, `ping` and `signature_delta`; every member the gateway writes, in an event, a whole message or an error, is one the real answer of its kind has, with a value of the same JSON type; and what the real ones have beside is one list there, member by member ("Measured"). No test asks Anthropic's servers, and no command records these again.

**Tests:**

- **the route** (`apps/api/tests/test_messages_api.py`), with scripted models and a plain client: an answer in several pieces, byte for byte, a piece with a line break and one that isn't ASCII each on one `data:` line, with the media type and the headers, its row of the ledger naming the key, the key's sums and the account's usage; a thought and words, words, a thought and words, and a thought alone, two, three and one block, and the blocks, `stop_reason`, `stop_sequence`, `model` and `usage` a program makes of the stream those of the same script asked whole; `message_start`'s usage the count's answer for the same request and zeros beside it, and `message_delta`'s the ledger's row, by the provider's count, with some read from the cache, more read from it than read, and by guess; a stand-in named at `message_start`, also one that wrote nothing; an answer cut at its longest and at its server's time, `max_tokens`; an answer of no piece, three events; after the first piece, a model's stream that broke off, a model that called a tool, counted, a shutdown, a row that couldn't be written and a mistake of Actio's own, each the stream's last event and nothing after it, the last with one line of the log and its trace; before it, each of these as its status and Anthropic's error as JSON: a model that failed, a model nobody offers, reasoning of a model that can't, the usage limit, a refusal for now past two minutes with `x-should-retry: false`, the key's pace, its number under way, a shutdown, a row that couldn't be written, and a mistake of Actio's own, raised once; a streamed message and a chat completion taking from one pace and one number; `stream: false` and none, a whole message; and nothing of what was written in the log;
- **the key's place** (`apps/api/tests/test_gateway_at_once_api.py`), with the app called as ASGI by hand: nothing of how the answer ended is sent before the request is recorded and its place is back; and a program that hangs up before the first piece, the 499, and in the middle of the stream, each giving its place back;
- **a program that hangs up,** in process, where the 499 is read, and one gone before anything could be sent, whose model is stopped all the same (`apps/api/tests/test_gateway_api.py`); and over a real connection, before the first piece, in the middle of the stream, its model stopped, what it wrote counted by guess and its place given back, and a stream that arrives while its model still writes (`apps/api/tests/test_turns_live.py`);
- **the recorded streams** (`apps/api/tests/test_gateway_fixtures.py`), and each `.sse` file of the folder held to its form's lines alone;
- **Anthropic's Python SDK** (`apps/api/tests/test_messages_sdk.py`): every recorded stream by `create(stream=True)`, the error's two as `APIStatusError` with status 200; the helper's final message of `message.sse` and `message_thought.sse`, member for member, the recorded whole message's; and from the app in process, a stream event by event, its helper's final message the same script's asked whole, a stream that broke off, and each refusal as its status's class, streamed too;
- **Anthropic's JavaScript SDK** (`apps/web/tests/contract/messages.test.ts`, in Node): the same files, by `create({ stream: true })`, by `stream().finalMessage()`, and an error's stream as its `APIError` with no status;
- **Anthropic's own answers** (`apps/api/tests/test_messages_recorded.py`): the gateway's recorded streams, whole messages and error against the six recorded from Anthropic's API, by their events' order, their members and the list of what the real ones have beside; that the real `message_delta` says all four counters, and of those read the number its `message_start` said; and that the recorded answers name nobody;
- **the description** (`apps/api/tests/test_api_description.py`): the 200's two media types, the events' schema and each event's members described, and `ChatCompletionChunk` there;
- **end to end** (`apps/web/e2e/messages.spec.ts`), with Anthropic's JavaScript SDK and an account of its own for each test: a streamed message of the fake's, paced, through the proxy, its pieces arriving at different moments, as `text/event-stream` and not compressed, `message_start`'s usage the count's, `message_delta`'s the fake's count, which the account's usage and the key's sums say; and a stream that breaks off after its first words, the SDK's `APIError` with no status.

## Measured

On 2026-12-04, on the development machine, with Anthropic's Python SDK 2.17.0 and its JavaScript SDK 1.16.0, each run against eighteen candidate streams replayed at its transport, cut in two in the middle of a line, by `create` with `stream: true` and by the `stream()` helper, before this was built:

- **the events of decision 2 are read by both, both ways:** words, a thought and words, words and a thought and words, a model that stood in, an answer cut (`max_tokens`), the window's end, a refusal, and an answer of no block;
- **an event with no `event:` line is skipped by both:** the same stream as `data:` lines alone gave no event; the Python helper then raised a bare `AssertionError`, the JavaScript helper "request ended without sending any chunks";
- **both skip `ping`;**
- **the helper's final message takes `stop_reason`, `stop_sequence` and all four counters of `message_delta`'s `usage`;** a `message_delta` that says `output_tokens` alone leaves `message_start`'s other three standing;
- **a thought's block with `signature` `""` and no `signature_delta`** ends as `{"type": "thinking", "thinking": …, "signature": ""}` in both;
- **an `error` event raises,** and what was read before it was handed on first: the Python SDK `APIStatusError` with `status_code` 200, the `type` and the words from the body; the JavaScript SDK an `APIError` with no `status`, `type` and `apiMessage` from the body. Closing the open block first changed nothing for either;
- **a stream that ends without saying how:** with no `message_stop`, the JavaScript helper raises "stream ended without producing a Message with role=assistant", and the Python helper returns a message whose `stop_reason` is `None`, with no error; `create` with `stream: true` just ends in both. So every stream here ends with `message_stop` or with `error`;
- **what both send:** `stream: true` in the body, `accept: application/json` and `anthropic-version: 2026-10-21`; the helpers add `x-stainless-helper-method: stream`, and the Python one `x-stainless-stream-helper: messages`.

And, the same day, once it was built, with the same two SDKs:

- **a whole answer is refused before it is sent from 21,334 `max_tokens` up,** by both, "Streaming is required for operations that may take longer than 10 minutes": one of 21,333 was sent, and a streamed one of 128,000 was sent;
- **the Python helper's final message has one member set that a whole message's doesn't,** `stop_details`, `None`: every other member set is the same;
- **the JavaScript SDK's requests ask for gzip,** a streamed one too: `accept-encoding: gzip, deflate`, as Node 26.13.0's `fetch` sends them, heard at a small server.

**Real answers of Anthropic's own API,** recorded once on 2026-12-04, at 11:34 UTC, with the maintainer's key: seven requests to `claude-haiku-5-5` at API version `2026-10-21`, six of them billed, 535 tokens read and 535 written in all, each kept as the bytes its server sent. A short answer streamed, the same asked whole, one with its thought shown (`thinking` `adaptive`, `display` `summarized`), one cut at `max_tokens`, one ended at a stop sequence, one that calls a tool, kept outside the repository for the step that offers tools, and a model that doesn't exist, asked for as a stream. What they show:

- **each event is `event: <type>`, `data: <JSON>` and an empty line,** the JSON compact, with spaces of padding before its last brace, and a `ping`'s written `{"type": "ping"}`;
- **the order** is `message_start`, `content_block_start`, one `ping`, the block's `content_block_delta`s, `content_block_stop`, `message_delta`, `message_stop`; a thought's block comes first, its deltas `thinking_delta`, and one `signature_delta` last before its `content_block_stop`;
- **`message_start` says the tokens read, counted already:** 22, 59, 19 and 20, each the number its `message_delta` says too, and an early count of those written, 5 to 8, where the answers ended at 5 to 432;
- **`message_delta` says all four counters,** `input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` and `output_tokens`, with `output_tokens_details` beside them;
- **the gateway's events are in the real ones, member for member:** every member of every event of the seven recorded streams is in the real event of its kind, with a value of the same JSON type. The real ones have beside them `container`, `stop_details` and `diagnostics` in the message, `cache_creation`, `service_tier`, `inference_geo` and `speed` in `message_start`'s `usage`, `container` and `stop_details` in `message_delta`'s `delta`, and `output_tokens_details` in its `usage`; and two kinds of event, `ping` and `signature_delta`. A whole message has the same members beside, and the error `request_id`;
- **an answer ended at a stop sequence says so:** `"stop_reason":"stop_sequence","stop_sequence":"three"`, where the gateway says `end_turn` and `null` (ADR 0044);
- **the response** is `text/event-stream; charset=utf-8` with `Cache-Control: no-cache`, where the gateway's says `no-store`, its own rule;
- **a streamed request refused is a status and JSON,** never a stream: the model that doesn't exist was a 404, `not_found_error`, with `x-should-retry: false`.

**On the running stack,** `make up` with the shipped configuration, its one local model, through the proxy, on 2026-12-04 at a load of 4 to 6, with a key made in the page:

- **a short answer streamed:** `message_start` 0.26 s after the request, then five pieces 0.26, 0.29, 0.31, 0.33 and 0.36 s after it, and the block's stop, `message_delta` and `message_stop` at 0.41 s, as `text/event-stream; charset=utf-8`, `no-store`, not compressed. `message_start` said 29 tokens read, the number the count had just answered for the same request; `message_delta` 4 read and 21 more from the cache, the 25 its server counted, and 6 written. The same question asked whole said the same usage;
- **asked to reason:** a `thinking` block from 0.17 s, stopped at 18.1 s, where a `text` block began, 20 tokens read and 677 written; and once, read with the SDK's helper, a thought that took all of its 1,024 tokens: one block, `max_tokens`;
- **cut at 3 tokens,** `max_tokens`; **ended at a stop sequence,** `end_turn` and `null`; **`"stream": false`,** the whole message;
- **a program that hung up after 1.5 s,** 54 events in: the log said that its program hung up and its model was stopped, and the key's sums one request more, 63 credits;
- **refused, asked for as a stream,** each a status and JSON: no key and a key no row has 401, a model nobody offers 404, tools 400, the role `system` 400;
- **five at once on a plan of four,** three streamed messages, a whole one and a streamed chat completion: the fifth, the chat completion, refused in 12 ms, 429, in OpenAI's form and its own words; the three streams ended with `message_stop` after 2.3, 4.5 and 6.3 s, one after another at the model's gate;
- **Anthropic's Python SDK:** its helper handed on six pieces of text between 0.19 and 0.31 s, and ended with a message of one `TextBlock` and the counted usage; `create(stream=True)` read the six kinds of event, 29 at `message_start` and 4 with 21 from the cache at `message_delta`; a streamed answer with its thought, sent back as the SDK's `to_param()` writes it, was taken, and another asked; and a streamed request refused was its class, `AuthenticationError`, `NotFoundError` and `BadRequestError`. Its `create` and `stream` take no `temperature` and no `top_p` any more: a program of that SDK sends either only through `extra_body`;
- **`"stream": "yes"` was taken for true,** as every true or false of a body is from such a string: left, with the rest of what a body's members are read from.

**End to end,** on the tree as handed over, at a load of 5 to 22: `make e2e` passed 129 of 129 in 2.0 minutes, the six tests of `messages.spec.ts` among them, once. The stack's log, kept for it, has the default model's breaker opened by none of the run's three streams that break off on purpose: it says so of `frail` and `lone` alone, each opened by its own test.

**Mistakes planted,** one at a time, in scratch copies of the tree, each run against the tests that should notice: 39.

- Of the 37 planted in the first build, 36 failed a test. One failed nothing: the model asked, named for an answer of no piece whose ending names none. No ending of a completed request names none, since a model's last event is something handed on: the fallback serves the type alone, as the whole answers' two do, and stays. The three of the description failed the recorded description first, and, run with every test, each its own test too.
- Four of them were then recorded into the streams, in a copy, and the readers of the recorded files run alone: without the `event:` line, 9 of the Python SDK's tests failed and 10 of the JavaScript SDK's, and the comparison with the real streams couldn't read the files; with a thought's pieces and the words' swapped, 8, 8, and 4 of the comparison's; with every delta at block 0, 1 and 1; with the guess said at the end, 7 and 7. The comparison holds no number, and passed the last two.
- Two more after the review, an event said twice, `message_stop` and the last block's stop: each failed the route's test. Recorded into the streams, neither SDK's tests failed, 32 and 12 passed, both SDKs reading such a stream as they read a sound one; the comparison with the real streams failed four, by its order, which since the review's note takes only a run of a block's deltas as one.

## Consequences

- **Easier:**
    - a program written for Anthropic's Messages API, with one of Anthropic's SDKs or a tool built on them, reads an answer as it is written, and a failure as it reads Anthropic's: a status before the first piece, an error after it;
    - a change to how a stream of the gateway's is sent is made once, for both forms, and a form adds only its events;
    - the gateway's message streams are recorded, and both SDKs read the recordings in the tests.
- **Harder:**
    - **two forms through one order:** a writer of each form's own answers the same three questions, its first event, a piece's events and its last ones, and a third form would write a third;
    - **two sets of recorded streams in one folder,** told apart by their names, each held to its form's lines.
- **What it leaves:**
    - **no tools:** `tools` is refused unless empty, and a model that calls one all the same fails, counted, as for a whole message, until the step that offers them, which adds a call's block to Anthropic's writer;
    - **no `ping`:** a program waits in silence until the model writes, as for a chat completion, and a proxy of its own that closes a silent connection sooner may close it;
    - **a thought's signature never:** its block's `signature` stays `""`, and no `signature_delta` comes;
    - **`stop_sequence` never:** an answer that stopped at one says `end_turn`;
    - **a stream that ends without a last event when the process dies:** neither `message_stop` nor `error` comes, and the Python SDK's helper reads a message whose `stop_reason` is `None`, with no error, where the JavaScript SDK's raises;
    - **`message_start`'s tokens are a guess,** which a program that reads what was read there, and not from `message_delta`, takes for the count;
    - **the real streams are recorded once:** no command records them again, and what Anthropic's API sends later than 2026-12-04 no test hears of.
- **How to reverse it:** refuse `stream: true` by name again in `anthropic_format.AnthropicCreateMessageRequest.refused_of_its_own`, with its words; take out `streams=` from `create_message`, `_as_events`, the stream's half of `actio.api.anthropic_format` (`MessageStream`, its event models, `AnthropicStreamEvent`, `EVENT_SCHEMA`, `event`, `error_event`), the event union from `gateway.describe_streams`, and the message route's 200 entry; the shared order (`_Form`, `_Writing`, `_Asked.answered_as`, `_streamed`) can stay for one form, or be folded back into the chat completion's route; take out the seven `message*.sse` files and their readers, and the tests named above; then `make openapi`.

## Revisions

### 2026-12-06: a call of a tool is a block of its own

A message's model may call its program's tools now ([ADR 0046](0046-a-messages-model-may-call-its-programs-tools.md)), and a call reaches the stream. Three passages no longer hold: under "Context", "**No call of a tool reaches a message:** a request here offers no tools, and `relay.relay` raises `ToolNotOfferedError` for a call by a model offered none, before it hands one on"; in decision 1, "Anthropic's writer has no event for one yet: it writes the pieces it is handed, and a call is none of them, and the relay fails a model that calls one where none was offered before it hands the call on, so none comes"; and under "What it leaves", "no tools". What changes of this decision:

- **Decision 1:** `anthropic_format.MessageStream.handed` has the `case` of a `relay.Called`, as that passage said the step that offers tools would add, and nothing of the order changed (`_streamed`, `_Asked.answered_as`) but that a failure is said in the words of the form it was asked in, which `_streamed` is given (`_Said`): a call required and not made is a status before any piece, never a stream's last event.
- **Decision 2:** a call handed on is one block of three events, at the next index, once the block before it, if one is open, has stopped: `content_block_start` with `{"type": "tool_use", "id", "name", "input": {}}`, one `content_block_delta` of type `input_json_delta` with all of its input as JSON's compact text, `{}` for none, and `content_block_stop`. Words or a thought after it begin a block of their own. A call that comes first begins the stream with `message_start`, as a piece does. `message_delta` says `tool_use` when the answer holds a call and ended by itself, and the stream's event union, and the description's, has the call's block and its delta among the kinds.
- **Decision 8:** a seventh answer of Anthropic's own API, recorded the same day and kept outside the repository until then, a call of a tool after some words (`tool_call.sse`), joins the six; the gateway's stream of words and a call is held to its order, and every member of a call's events to the real one's but `extra_content`, a member of the gateway's own on a call its model's server signed, which is listed exactly. What the real ones have beside gains `caller`.

**Tests:** those named in ADR 0046.

### 2026-12-06: a streamed message's response says its key's pace, in Anthropic's names

Decision 2's "The response" says its headers are "the chat completion's stream's values, from the same constants", which holds for the media type and the two it names. Where the plan of the key's account states a pace, the response carries three more, at its start, and these are the form's own: what the request's take left of the key's bucket, in Anthropic's `anthropic-ratelimit-requests-limit`, `anthropic-ratelimit-requests-remaining` and `anthropic-ratelimit-requests-reset`, where a chat completion's stream says OpenAI's ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The response's class is still the one for both, and is given the headers of its request's form. **Tests:** those named in ADR 0048.

### 2026-12-06: a streamed message's response says its account's usage, by a chat completion's names

Decision 2's "The response" lists its headers. Beside them, and the pace's three, the response says at its start each window of the key's account's plan as it stands then, with what is held for its answer still in, by the very names a chat completion's stream says them in, `x-usage-session-limit`, `-remaining` and `-reset` and the week's, and no `x-usage-cost`: the cost is known by `message_delta` alone, which says its tokens ([ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)). **Tests:** those named in ADR 0049.

### 2026-12-06: a streamed message's response names its request, and its error event doesn't

Decision 2's "The response" lists its headers: it says `request-id` too, the request's id, which `message_start`'s `id` says after `msg_` ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). Decision 4's "the body the same failure has as a status (`anthropic_format.error_body`, written once for a body and an event, through `error_event`)", and decision 6's error "whose body is `AnthropicErrorResponse`", no longer hold whole: an error as a status answers it on these paths says the request's id beside its `type` and `error`, `request_id`, and the stream's last event doesn't, as Anthropic's documentation shows a stream's `error`. The event has a model of its own, `AnthropicErrorEvent`, `type` and `error` alone, which `error_event` writes; its bytes, and every recorded stream, are as they were. Both SDKs give the error they raise for it the id of the stream's header. **Tests:** those named in ADR 0050.

### 2026-12-07: a stream may be silent for as long as a call takes to write

"After the first piece the model's client ends an answer that is silent for 20 s", in the Con of a `ping` under "A line that keeps a silent connection open", no longer holds for a request that offers tools to a model on an Ollama server: the client gives such a request its answer's time alone, since Ollama says nothing while its model writes a call, which it hands over whole ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a request that offers tools to an Ollama server has its answer's time alone"; [ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md), revision of this day). Still no `ping` is sent: a program waits in silence for as long as the call takes to write, and one whose own time limit for a silent stream is shorter hangs up first. **Tests:** those named in ADR 0028's revision.
