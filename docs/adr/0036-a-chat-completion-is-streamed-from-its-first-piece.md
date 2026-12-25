# 0036. A chat completion is streamed from its first piece, as OpenAI's API streams one, and what goes wrong after it is its last event

- **Status:** accepted
- **Date:** 2026-11-28

## Context

`POST /v1/chat/completions` answers a program's messages with one whole chat completion ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)), and refused `stream: true` by name. Most programs written for OpenAI's API ask for a stream: a coding agent, a chat in a terminal, any program that shows an answer as it is written. This decision is that stream. Not tools, which are the next step, nor limits of the gateway's own per key, which come later.

What the choice had to fit:

- **Everything of a whole answer holds** (ADR 0035): the order before a model is asked and each refusal on the way, the credits held for the key's account and counted when the request ends, the relay's record in the usage ledger alone, the runner, the hang-up that stops the model, the shutdown, and a log that says nothing of the messages or the answer.
- **The walk moves on to a model in another's place only before anything was handed on** ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)). Until the first piece, every model of the chain can still answer; after it, the answer is that model's, whatever becomes of it.
- **A stream never says an ending that wasn't recorded,** the turn's own rule ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "a turn that ends after it was given up on says so"). The route learns how a request ended from what the relay returns once the request is recorded (`Relayed`).
- **A turn's stream is the browser's format** ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)), read by the AI SDK. A program reads OpenAI's: server-sent events, each a `chat.completion.chunk`, ended by `data: [DONE]`.
- **How OpenAI's SDKs read a stream,** the Python SDK 3.46.0 and the JavaScript SDK 7.65.0, each given candidate streams at a transport that replayed their bytes ("Measured"): both stop at `[DONE]`, skip a comment line, read a chunk whose `choices` is empty and take its `usage`, and raise their `APIError`, with no status, at an event that is an `error` in OpenAI's form; and both read a stream that just ends, with neither, as an answer that ended.
- **What the web server and the framework do with a stream** ("Measured"): uvicorn says ASGI 2.3, so the framework's streaming response listens for the program's hang-up itself, and cancels the stream; an `await` inside the stream after that is cut again, and one in the response's own `finally` runs to its end. Through the proxy each piece arrives when it is written, as `text/event-stream`, and is never compressed.
- **The model's client ends an answer that is silent for 20 s** after its first line (`Timeouts.idle_s`).
- **One person maintains it:** no new dependency, no setting, no migration.

## Options considered

**When the response begins** (decision 1):

1. **At once,** as soon as the request is taken.
    - Con: a status is said only once. A model that fails before its first piece, a shutdown, or a row of the ledger that can't be written would each be an event after a 200, where a whole answer gives each its status: an SDK chooses its exception's class, and whether to try again, by the status alone.
    - Con: the walk may still move on to a model in another's place then, and nothing is lost by waiting for it.
2. **With the model's first piece.** Chosen.
    - Pro: until then everything is a whole answer's, statuses and JSON, retries and all; after it nothing can be done again anyway.
    - Con: a wait at a gate, and for the first piece, sends nothing, as a whole answer's doesn't.

**What says that an answer broke off** (decision 3):

1. **The stream just ends,** with no `[DONE]`.
    - Con: both SDKs read that as an answer that ended ("Measured"): a program would take half an answer for a whole one.
2. **An error event, in OpenAI's form, and nothing after it.** Chosen.
    - Pro: each SDK raises its `APIError` for it, with the words, the `type` and the `code`, after the words it read before.
3. **An error event, and `[DONE]` after it.**
    - Con: nothing to gain: both SDKs raise at the error, whether or not `[DONE]` follows, and `[DONE]` reads as the end of an answer that is whole.

**The usage** (decision 2):

1. **Always,** in one more chunk after the last.
    - Con: a chunk with no choice is OpenAI's only when `stream_options.include_usage` asks for it, and a program that reads `choices[0]` of every chunk, as many do, fails at one it didn't ask for.
2. **Only when asked for.** Chosen.
    - Pro: as OpenAI's API does it: every chunk says `usage`, `null`, and one more after the last says the tokens counted.

**Where the pieces wait between the relay and the response** (decision 6):

1. **A queue with a bound,** which holds the relay back when it is full.
    - Con: a program that reads slowly, or stops reading without hanging up, would hold the model's stream, its place at a gate, the hold on its credits and its record, for as long as it pleased.
2. **A queue without a bound.** Chosen.
    - Pro: the relay never waits for whoever reads: the request is recorded when its model has ended, whoever has read what.
    - Con: an answer waits in the process for a slow reader, its longest at the most.

**Where a hang-up after the response began is acted on** (decision 7):

1. **In the stream,** when it is cancelled.
    - Con: every `await` there is cut again once its program has hung up ("Measured"), and `runner.stop` awaits the record; and a stream that was never read at all, its program gone before anything could be sent, never runs.
2. **In the response's own `finally`.** Chosen.
    - Pro: it runs however the response is over, and an `await` there runs to its end.

## Decision

**With `stream: true`, `POST /v1/chat/completions` streams its answer as OpenAI's API streams a chat completion, from the model's first piece on: until then everything is as for a whole answer, and what goes wrong after it is the stream's last event. The relay hands each piece on without waiting for whoever reads, and the response stops the model when it is over, however that came about.**

**1. The response begins with the model's first piece.** The route does everything as for a whole answer up to `runner.start`, and then waits for the first of three: a first piece handed on, the request's outcome, or the program's hang-up.

- **Until a piece is handed on, everything is as for a whole answer:** a model that failed, by its row of `FAILED`; a shutdown, 503; a row that couldn't be written, 503; a mistake of Actio's own, raised once; and a hang-up stops the model and returns the empty 499. Nothing of a stream is sent.
- **An answer that completed with no piece,** its model having written nothing, is a stream all the same: the first chunk, the last, the usage if asked for, and `[DONE]`.
- **A first piece:** 200, `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`.

**2. The stream,** each event one line `data: <JSON>` and an empty line, the JSON compact and its text as it is, every chunk with the same `id` (`chatcmpl-<the request's id>`), `object` `chat.completion.chunk`, `created` (the moment the request came, as the whole answer says it) and `model` (the model that writes the answer: the asked one, or the one that stood in), and one choice, `index` 0, `logprobs` `null`:

```
data: {"id":"chatcmpl-…","object":"chat.completion.chunk","created":1795867200,"model":"standard","choices":[{"index":0,"delta":{"role":"assistant","content":""},"logprobs":null,"finish_reason":null}]}

data: {…,"choices":[{"index":0,"delta":{"reasoning":"…"},"logprobs":null,"finish_reason":null}]}

data: {…,"choices":[{"index":0,"delta":{"content":"…"},"logprobs":null,"finish_reason":null}]}

data: {…,"choices":[{"index":0,"delta":{},"logprobs":null,"finish_reason":"stop"}]}

data: [DONE]
```

- **The first chunk** says the role, with `content` `""`. Then **one chunk for each piece the model's client hands on,** in order, a thought as `delta.reasoning` and words as `delta.content`, with the text as `Answer` made it storable: what is streamed is what the ending's parts hold. Nothing for a part that opens or closes, nor for an empty piece.
- **The last chunk** has an empty `delta` and the `finish_reason`, by `openai_format.FINISH_REASONS`, as the whole answer.
- **`usage` only when asked for,** by `stream_options.include_usage`: then every chunk has `usage`, `null` in each but one more chunk after the last, whose `choices` is `[]` and whose `usage` is the whole answer's, the ledger's numbers. Otherwise no chunk has the member, and no chunk is without a choice. What `stream_options` says is passed over when `stream` isn't `true`, and so is any other member of it. Its form is checked either way, as every member's that the API knows: one that is no object, or whose `include_usage` is no boolean, is a body of the wrong form, a 400 with its `param`, for a whole answer too, which until now passed the member over whatever it was.
- **No line that keeps a silent connection open.** After the first piece the model's client ends an answer that is silent for 20 s, and before it nothing was sent that a comment could follow.

**3. What goes wrong after the first piece is the stream's last event,** and nothing follows it, no last chunk, no usage, no `[DONE]`:

```
data: {"error":{"message":"The answer broke off: the connection to the model was lost.","type":"server_error","param":null,"code":null}}
```

It is the error the whole answer's status would have carried: its words, its `type` by that status (`error_type`), its `code` and its `param`. A model that failed, by its row of `FAILED`; a shutdown, "This server is stopping, and the answer wasn't finished. Try again in a moment.", and a row of the ledger that couldn't be written, "Usage can't be counted right now. Try again in a moment.", each with 503's type; a mistake of Actio's own, "Something went wrong while the answer was being written.", with 500's type, and its trace in the log, once, by the request's id. An error's members are written in one place, `openai_format.error_body`, for a status's body and for a stream's event alike.

**4. The last chunk is said only once the request is recorded.** The route learns how a request ended from `Relayed`, which comes after the record, and a stream says nothing of an ending before then. So **a streamed answer whose row couldn't be written has left already:** it ends with the error, and "an answer never leaves uncounted" holds for a whole answer alone (ADR 0035, revision of 2026-11-28).

**5. The relay hands each piece on, and never waits for whoever reads.** `relay.relay` takes one more argument, `emit`, left out for a whole answer, which it calls for each piece as it comes: a `relay.Piece`, with its kind, `reasoning` or `text`, its text, and the name of the model that writes (`walk.answered`). It is not awaited: handing a piece on can't hold the model's stream, the hold, or the record. Without it, `relay` does what it did, line for line.

**6. Between the relay and the response, the pieces wait in the process,** in a queue without a bound, an answer's longest at the most (`_Pieces` in `actio.api.gateway`). A program that reads slowly, or stops reading without hanging up, holds no model, no place at a gate and no record: the request is recorded when its model has ended, whoever has read what. Once the request is over, and its outcome is in, the queue says that no piece comes after.

**7. A hang-up after the response began is acted on in the response's own `finally`:** a response class of the gateway's, `_Streaming`, as `_Reading` is the turn's, whose `__call__` awaits `runner.stop(request_id)` once it is over, however that came about: the stream ended, and there is nothing to stop; the program hung up in the middle, and the model is stopped, what it had written counted by guess, as for a whole answer; or the program was gone before anything could be sent, and the stream was never read at all. Never from the stream: there every `await` is cut again. The relay's line "its program hung up, and its model was stopped" says it, once. The same `finally` says a mistake of Actio's own in the log, with its trace.

**8. A shutdown:** the runner halts the request as `interrupted` after its grace, as for a whole answer: a stream that has begun says the error of point 3 and ends, which costs nothing, as a whole answer's 503 does.

**9. The form in one place:** the chunk's models, each a `Described` with its members described for a reader of the API (`ChatCompletionChunk`, `ChatCompletionChunkChoice`, `ChatCompletionChunkDelta`, `ChatCompletionStreamOptions`), what makes a chunk and writes an event (`Stream`, `event`, `error_event`), the media type, the headers and `[DONE]` are in `actio.api.openai_format`; the response class, the queue and the waiting are the route's, in `actio.api.gateway`. `actio.chat.relay` knows nothing of either.

**10. The description.** The route's 200 lists both media types: `application/json` with `ChatCompletion`, and `text/event-stream` with the chunk's schema, which `actio.api.problems.describe` puts among the schemas beside OpenAI's error, since no route answers with either as its model, without touching a schema the framework wrote. `stream` and `stream_options` say what they do; the 400's description no longer names `stream: true` as its example.

**11. Recorded transcripts,** in `apps/api/tests/fixtures/gateway/`, each stream compared byte for byte with what the route answers a scripted model, and the whole answer as the JSON it is, member for member, with known ids and a fixed clock (`apps/api/tests/test_gateway_fixtures.py`), and recorded again with `ACTIO_RECORD_GATEWAY=1 uv run pytest apps/api/tests/test_gateway_fixtures.py`: an answer in several pieces, without its usage and with it (`words.sse`, `usage.sse`); the same answer asked whole, the body of the response (`whole.json`); a thought in two pieces, then words (`thought.sse`); an answer by a model that stood in (`stood_in.sse`); one cut at its longest (`cut_off.sse`); one of no words (`nothing.sse`); and the model's stream broken off after some words, and a shutdown after some words, each ending with the error and no `[DONE]` (`broke_off.sse`, `stopping.sse`). Each SDK reads the files themselves, at a transport that replays a file's bytes. The commit hooks that tidy a file's end leave the gateway's `.sse` files alone, as the turns'.

**Tests:**

- **the route** (`apps/api/tests/test_gateway_api.py`), with scripted models and a plain client, the response's bytes looked at once it is whole: an answer of several pieces, exactly, with the media type and the headers, its row of the ledger under the request's id and noted as counted, and the account's usage; the usage asked for, by the provider's count, more read from the cache than read, and a guess, in every chunk and after the last; no usage, left out, `false`, `{}` and `null`, and a choice in every chunk; `stream_options` changing nothing of a whole answer, byte for byte, with `stream` left out, `false` and `null`; a thought and words back and forth, each piece its own chunk, a character that can't be stored made storable, nothing for an empty piece, and the pieces joined what the whole answer says; a stand-in named in every chunk, at the asked model's price, also one that wrote nothing; a stream's text sent as it is, never escaped to ASCII; no piece at all, with and without the usage; each finish reason, the end of the window and the server's time among them, the last counted by guess; each refusal before a model is asked, with `stream: true` and without, the same status, JSON and headers, and nothing held, counted or taken from a budget; each row of the failures' table before the first piece, as JSON, streamed or whole; each failure after a piece, the error alone as the last event, nothing counted and no task left, and the same for a request that was over before the route looked, since a stream or a status goes by whether a piece was handed on; a shutdown after a piece and before one; a row that can't be written after a piece, and for an answer of no piece, the 503 of a whole one; a `stream_options` of the wrong form, for a stream and for a whole answer; a mistake of Actio's own after a piece, the error and one line of the log with its trace, and before one, raised once; a stream's tasks by their names, no listener of the route's left once it has begun, and no database connection checked out while its model writes; the models asked the same for a stream as for a whole answer; what a streamed request takes of its model's budget, and its breaker told of streams that broke off; and no line of the log with a word of the messages or the answer, for streams too. And with the app called as ASGI by hand: a program that took the first piece and then nothing, while the request is recorded and its place at the gate given back; one gone as the response begins, before anything is taken, whose model is stopped all the same; and one that hangs up once its model has ended, which stops nothing. And `relay.relay` by itself: each piece handed on once, in order, with the model that writes, nothing for an empty piece, and the same answer without the argument;
- **a real connection** (`apps/api/tests/test_turns_live.py`), over uvicorn: the first chunk and the first piece read while the model is held before its second; a program that hangs up before a stream's first piece, heard by the route's own listener, whose model is stopped at once, nothing counted; and a program that hangs up once the stream has begun, whose model's stream is closed, its place at its gate given back, what it wrote counted by guess, the hold given back, and the log's line said once;
- **the recorded transcripts** (`apps/api/tests/test_gateway_fixtures.py`), and **what OpenAI's Python SDK makes of them and of the route** (`apps/api/tests/test_gateway_sdk.py`): every file read by `create(stream=True)`, its words, thought, reason, model, usage, chunks without a choice, and for the two that break off the words before the `APIError` with no status; `usage.sse` by the `stream()` helper, whose final completion is what `whole.json` read as a `ChatCompletion` says; and from the app in process, a stream with and without its usage, a model that failed before its first piece raised as the status's class, and a refusal of a streamed request as `BadRequestError`;
- **what OpenAI's JavaScript SDK makes of the transcripts** (`apps/web/tests/contract/gateway-stream.test.ts`, in Node): the same, by `create({ stream: true })` and by `stream().finalChatCompletion()`, the thought read from the chunks;
- **the description** (`apps/api/tests/test_api_description.py`): both media types on the 200, the chunk's schema there, every member of it and of its parts described;
- **end to end** (`apps/web/e2e/gateway.spec.ts`), with OpenAI's JavaScript SDK and an account of its own for each test: a streamed answer of the fake's, paced, whose pieces arrive at different moments, as `text/event-stream` and not compressed, with its usage, which the page's `GET /api/usage` then shows used; an answer that breaks off in the middle, raised as the SDK's `APIError` after its first words; a model that fails before its first word, raised with its status; and a stream the program gives up in the middle, after which the account's usage shows what was counted, and nothing held.

## Measured

On 2026-11-28, on the development machine, with Starlette 1.10.0, uvicorn 0.54.0, FastAPI 0.162.0, the pinned Caddy 2.11.9, OpenAI's Python SDK 3.46.0 and its JavaScript SDK 7.65.0.

- **How each SDK reads a stream,** each candidate stream replayed at a transport:
    - both stop at `data: [DONE]`, and both skip a comment line;
    - both read a chunk whose `choices` is `[]`, and take its `usage`;
    - both raise `APIError` at an event `data: {"error": {...}}`, with its `message`, `type`, `code` and `param`, and no status, whether or not `[DONE]` follows;
    - **both read a stream that just ends, with neither, as an answer that ended:** `create` says nothing, and the JavaScript SDK's helper alone raises "missing finish_reason";
    - neither sends `stream_options` by itself, in `create` or in its `stream()` helper, and both send `Accept: application/json` with a stream.
- **A member the SDKs don't know, `delta.reasoning`:** both hand it on in each chunk. The Python helper's final message has all of it; the JavaScript helper's `finalChatCompletion()` has its last piece alone, since it assigns a member it doesn't know. The Python helper raises `LengthFinishReasonError` at a `finish_reason` of `length`: its own doing, with any server.
- **uvicorn says ASGI 2.3, so Starlette's `StreamingResponse` listens for the hang-up itself,** and cancels the stream: in a probe, the stream was cut with `CancelledError` within about 50 ms of the hang-up, directly and through the proxy; an `await` inside the stream after that was cut again; the response's `__call__` returned normally, and an `await` in its `finally` ran to its end. A hang-up before the first piece was heard by the route's own listener, and a later one by Starlette's, after the route's listener had been cancelled.
- **Through the proxy each piece arrived when it was written,** 0.25 s apart, as `text/event-stream`, and not compressed, also when gzip was asked for.
- **On the stack as `make up` runs it,** with the shipped config and its one model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, through the proxy, as an account put on `dev`, with a key made for the look and revoked after it, the model loaded by a whole answer first:
    - **a streamed answer** of twelve short lines came as `text/event-stream; charset=utf-8`, not compressed though gzip was asked for, with `Cache-Control: no-cache` and `X-Accel-Buffering: no`: its first event 0.31 s after the request and its last after 1.02 s, 17 events, 44 ms apart on average, the same `id` and `model` in every chunk, and `[DONE]`. Asked again with its usage: 0.18 s and 0.85 s, `usage` in every chunk, and one chunk more without a choice: 25 tokens read, 21 of them from the server's cache, and 26 written;
    - **with `reasoning_effort` `low`** and 400 tokens at the most: 342 events over 11.2 s, the thought piece by piece as `delta.reasoning`, 1,336 characters of it, no words, and the `finish_reason` `length`, 400 tokens written. Cut at 5 tokens, an answer ended with `length` too, after five pieces;
    - **asked with `stream: true` and refused before a model is asked,** for tools, a model nobody offers and a body of the wrong form: each its status, as JSON, in 6 to 9 ms;
    - **a program that hung up 2 s into a long stream** had read 67 events. The log said so in one line, by the request's id, and nothing else; its row of the ledger counted 29 tokens read and 86 written, by guess; nothing was left held; and a short question asked right after was answered in 0.16 s;
    - **the Python SDK,** with its retries as it ships them, read a stream by `create`, its first words after 0.25 s and all of it after 2.11 s, and by its `stream()` helper, whose final completion had the words, the `finish_reason`, the model and the usage; a stream asked with tools and one of a model nobody offers were its `BadRequestError`, with its `param`, and its `NotFoundError`, with its `code`;
    - **the JavaScript SDK** read one as `text/event-stream`, not compressed, its first words after 0.16 s and all of it after 0.79 s, and by its helper the final completion with its usage; a stream it gave up after 2 s, with 417 characters read, was counted as 93 tokens written, by guess, and the log said so in its one line;
    - twelve rows of the ledger, for the ten answers and the two streams that were given up, none of them left noted as not counted.
- **On the end-to-end stack,** with the fake model, a streamed chat completion beside the same one asked whole, by turns, 200 of each on a connection of its own, twice: the whole answer took 8.7 ms at the median and 10.8 to 11.6 ms at the 95th percentile; the stream's first event came after 6.1 to 6.2 ms and 8.1 to 8.6 ms, and its last, of eight, after 8.6 to 8.7 ms and 11.5 to 11.7 ms. A stream costs what a whole answer costs, and says its first word about 2.5 ms sooner.
- **Mistakes were planted,** one at a time, in a scratch copy of the tree: 47 at first, 39 in the relay, the route, the form and the description, against the API's tests, and four in the recorded transcripts themselves, each against the Python tests that read them and against the JavaScript one.
    - 43 failed a test at once, the eight in the transcripts among them: a token more in the recorded usage, `[DONE]` in the error's place, the thought under another name and a word in a first chunk each failed the comparison with what the route streams and the JavaScript SDK's reading of the file, and, planted once more against it alone, the Python SDK's reading.
    - Four failed nothing. Three were gaps, each closed by a test: a stream or a status chosen by whether the request was over when the route looked, where it goes by whether a piece was handed on, which only a route that looks late can tell apart; an answer of no piece by a model that stood in, naming the model asked; and a chunk's text escaped to ASCII. The fourth was no mistake: a guard that asked whether the request was streamed where only a stream asks, which came out.
    - **After the review,** which found no test of a hang-up before a stream's first piece, that test was written, and the mistake it is for was planted: a route that doesn't listen for the hang-up of a request that is streamed. The test failed, and then the run never ended: the tests' own server waits for its requests before it stops, and that request, whose model nobody stopped, never ended. The tests' server now gives its requests 10 s once a test is over (`apps/api/tests/conftest.py`), and with it the planted mistake failed that test alone, in time. Two more were planted with it, and failed tests: a streamed answer of no piece whose row couldn't be written sent as a stream of its error, and `include_usage: false` taken for a yes.

## Consequences

- **Easier:**
    - a program written for OpenAI's API that reads an answer as it is written, with an SDK of OpenAI's or one like them, does so here, and reads a failure as it reads OpenAI's: a status before the first piece, an `APIError` after it;
    - every rule of a whole answer holds for a stream, the order before a model is asked, the credits, the record, the hang-up and the shutdown, and a program that reads slowly holds nothing of the installation's;
    - the gateway's streams are recorded, and both SDKs read the recordings in the tests.
- **Harder:**
    - **two ways out of one route,** a body and a stream, chosen by the request, and a change to how a request ends is made for both: the route's `_answered` says it for each;
    - **three readers of a request's end:** the route for a whole answer, the stream's last event, and the response's `finally`, which stops the model and says a mistake in the log;
    - **a second set of recordings,** recorded again on purpose, and read by two SDKs.
- **What it leaves:**
    - **a wait at a gate, and for the first piece, sends nothing,** as a whole answer's doesn't: a program waits in silence until the model writes, and a proxy of its own that closes a silent connection sooner may close it;
    - **a streamed answer whose row can't be written has left:** its pieces were read, and its stream ends in an error that says usage can't be counted;
    - **the JavaScript helper's final message has the thought's last piece alone:** `finalChatCompletion()` assigns `reasoning` from each chunk in turn. A program that wants the whole thought reads it from the chunks;
    - **no usage on a stream that broke off,** even asked for: its last event is the error;
    - **still no tools, no limit of the gateway's own,** neither a pace for a key nor answers at once, **and no request id** in a header, which the SDKs would read.
- **How to reverse it:** refuse `stream: true` by name again in `openai_format.refused`, with `stream_options` taken out; take out `_Pieces`, `_Streaming`, `_stream`, `_streamed` and the stream's branches of the route in `actio.api.gateway`, the stream's half of `actio.api.openai_format` with `error_body` folded back into `error_response`, `relay.relay`'s `emit` with `Piece`, the chunk's schema in `actio.api.problems.describe`, and the gateway's folder in the two hooks of `.pre-commit-config.yaml`; take out `apps/api/tests/fixtures/gateway/`, `test_gateway_fixtures.py`, `apps/web/tests/contract/gateway-stream.test.ts` with its helper in `tests/recorded.ts`, and the tests named above; then `make openapi`.

## Revisions

### 2026-11-28: a chunk may carry a call of a tool

A chat completion's model may call the tools its program offers ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md)), and a stream says each call in a chunk of its own, whole: `delta.tool_calls`, one call with all five of its members, `index`, `id`, `type`, and `function`'s `name` and `arguments`, its `index` counting the calls from 0, in the order they came among the pieces. What changes of this decision:

- **Decision 1:** a call begins the response as a piece does: the first chunk, as ever, comes before it. With a call required (`tool_choice`), nothing is handed on before the call, so the response begins with it, the pieces that waited for it in the relay before it, in their order; and an answer that never makes it has handed nothing on, so its 502, with `param` `tool_choice`, is the status, as for a whole answer, never a stream's last event.
- **Decision 2:** beside a thought's chunk and the words', one for each call; the last chunk's `finish_reason` may be `tool_calls`.
- **Decisions 5 and 6:** the relay hands each call on through the same `emit`, as a `relay.Called` beside a `relay.Piece`, and still never awaits it; the calls wait in `_Pieces` with the pieces, in the order they came.

A stream without a call, and without a call required, is byte for byte as before. "Still no tools", under "What it leaves", no longer holds. **Tests:** those named in ADR 0037.

### 2026-11-29: a key's pace, for a streamed request too

"No limit of the gateway's own, neither a pace for a key", under "What it leaves", no longer holds for a key's pace ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)); answers at once for a key are still to come. A streamed request past its key's pace is refused as a whole answer's is, with the 429 as its status and JSON: it is refused before a model is asked, so no stream begins. **Tests:** those named in ADR 0039.

### 2026-11-29: what a key has under way, for a streamed request too

"No limit of the gateway's own, neither a pace for a key nor answers at once", under "What it leaves", no longer holds for what one key has under way at once, where its account's plan says how many, `key_answers_at_once` ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). A streamed request past the number is refused as a whole answer's is, the 429 as its status and JSON, before a model is asked: no stream begins. One that runs holds its place until it is recorded, which is before its last chunk, its usage and `[DONE]` are sent: a program that asks again the moment it has read `[DONE]` has its place back. **Tests:** those named in ADR 0040.

### 2026-12-03: a stream says `no-store`

Decision 1's first piece says `Cache-Control: no-store` now, where it said `no-cache`, as every response of the API's does: the reasons, the measurements and the tests are in [ADR 0009](0009-sessions-in-the-database.md)'s revision "no answer of the API's is kept".

### 2026-12-03: an answer that broke off says what is known of it

Decision 3's example of a stream's last event says "The answer broke off: the connection to the model was lost.": the words of `answer_interrupted`, the code of a model that failed after its first piece that a turn is stored under too, in the API (`answering.EXPLANATIONS`) and in the page (`lib/chat/outcomes.ts`). The code is what `code_for` gives every `StreamInterruptedError` that is no `TookTooLongError`, and those words were said of four causes: a connection that dropped; a server silent for too long; a stream that ended without its finish; and a server that reported an error in the middle of its answer, as the Gemini API does when its model is too busy, a 503, "This model is currently experiencing high demand", as plain lines after three thoughts (recorded from the real server, `packages/llm/tests/fixtures/gemini/thoughts_broken_off.json`). Of the last three, no connection was lost.

**What was decided:** one sentence that is true of each, the same in the API and in the page, to the character: "The answer broke off: nothing more of it came from the model's server. Try again in a moment." The code, its status, 502, and everything else of the stream are as they were.

**Why no kind of its own:** a kind for a server too busy in the middle of an answer would put right one of the three causes the old words were wrong for, by one provider's shapes, and the reader does the same after each: tries again. The model's client and its recordings are untouched. The sentence of a turn that is `interrupted`, "This answer broke off: the server that was writing it was restarted, or stopped answering.", is another, and stays.

**What changed with it:** the two recordings that hold the words, by their recorders, the one sentence alone (`apps/api/tests/fixtures/turns/broke_off.sse`, `apps/api/tests/fixtures/gateway/broke_off.sse`), which the web app's contract tests and OpenAI's two SDKs read; and the tests that hold the sentence, in `test_gateway_api.py`, `test_gateway_sdk.py`, `test_turns_api.py`, `apps/web/tests/contract/turn-stream.test.ts` and `gateway-stream.test.ts`, `apps/web/e2e/turns.spec.ts` and `apps/web/e2e/gateway.spec.ts`.

**Checked,** on 2026-12-03, in a scratch copy of the tree: with the old words put back in the API, a test of the turn's stream fails; and with them put back in the page, a test of the page's own words does (`lib/chat/outcomes.test.ts`), which was added for it: until then the page's copy of the sentence was held to the character by the end-to-end test alone. Nothing was asked of a real provider.

### 2026-12-04: the stream's order is written once, for two forms

A message of the gateway's is streamed too, in Anthropic's form ([ADR 0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md)), by this decision's stream: its order is written once, in `actio.api.gateway`, and only how each event is written is a form's own. What changes of this decision:

- **Decisions 1 to 4, and 7,** hold for both forms, written once: which way out a request takes, a stream, the 499 or a whole answer (`_Asked.answered_as`), and what a stream sends, its first event with the first piece, a piece's events as it comes, and once the request is recorded how it ended, or the problem as its last event (`_streamed`), each form giving the writer of its own events and of its error (`_Form`). `_stream` takes the request's `_Asked` and its form, where it took the chat completion's body.
- **Decision 9:** OpenAI's writer is `openai_format.Stream`, as before, with two methods more, `handed`, which writes a piece's chunk or a call's, counting the calls from 0, and `ended`, which writes the last chunk, the usage when it was asked for and `[DONE]`: the lines `_streamed` held for it until now. Every chunk is byte for byte as before, and no file recorded before changed.
- **Decision 10:** the chunk's schema enters the description in one place that is about what the gateway streams, `gateway.describe_streams`, beside a message's events, and no longer in `problems.describe`, which keeps the errors' schemas alone; `create_app` gives it to `problems.install`, which runs it once the description is built. `ChatCompletionChunk` is recorded as it was, its place among the schemas moved to after the errors'.

- **"How to reverse it"** is overtaken where it names the chunk's schema in `actio.api.problems.describe`, and `_stream` and `_streamed` as a chat completion's own: the schema is `gateway.describe_streams`'s to put there, and the order is both forms'. To take out a chat completion's stream alone now: `_as_chunks` and the route's use of it, `openai_format.Stream` and the chunk's models, and the chunk in `describe_streams`; the order stays for a message's stream.

**Tests:** every test of a chat completion's stream passes unchanged; `apps/api/tests/test_gateway_fixtures.py` holds each `.sse` file of the folder to its form's lines, a chat completion's to `data:` lines as before (`test_every_recorded_stream_is_its_forms_lines_alone`, where it was `…_is_data_lines_alone`).

### 2026-12-06: a stream's response says its key's pace

Decision 1's "A first piece" lists the response's headers. Where the plan of the key's account states a pace, the response carries three more, at its start: what the request's take left of the key's bucket, in OpenAI's `x-ratelimit-limit-requests`, `x-ratelimit-remaining-requests` and `x-ratelimit-reset-requests` ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The statuses a request is answered with until a piece is handed on carry them too, from the take on. An error that ends a stream comes after its headers have left, and says nothing of the pace. **Tests:** those named in ADR 0048.

### 2026-12-06: a stream's response says its account's usage

Decision 1's "A first piece" lists the response's headers. The response also carries, at its start, each window of the key's account's plan as it stands then, in headers of Actio's own, `x-usage-session-limit`, `-remaining` and `-reset` and the week's, with what is held for its answer still in, and no `x-usage-cost`: its cost isn't known before its last chunks, which say its tokens when it is asked with `stream_options.include_usage` ([ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)). An answer of no piece, answered as a stream once its outcome is in, says its cost too; and the statuses a request is answered with until a piece is handed on say the windows from the hold on, with a cost where the request had ended with its record. **Tests:** those named in ADR 0049.

### 2026-12-06: a stream's response names its request

Decision 1's "A first piece" lists the response's headers: it says `x-request-id` too, the request's id, the one every chunk's `id` says after `chatcmpl-`, as every answer under `/v1/` does ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). "And no request id in a header, which the SDKs would read", under "What it leaves", no longer holds. Nothing of a chunk changes. **Tests:** those named in ADR 0050.

### 2026-12-07: a stream may be silent for as long as a call takes to write

"The model's client ends an answer that is silent for 20 s", in the Context, and "after the first piece the model's client ends an answer that is silent for 20 s", in decision 2's "No line that keeps a silent connection open", no longer hold for a request that offers tools to a model on an Ollama server. Ollama hands a call of a tool over whole, once the model has written all of it, and says nothing meanwhile, so the client gives such a request its answer's time alone, for its first piece and between two pieces too: 300 s, or the models file's `answers_within_seconds` ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a request that offers tools to an Ollama server has its answer's time alone"). No line is sent in that time, as before: a program waits in silence for as long as the call takes to write, and one whose own time limit for a silent stream is shorter hangs up first. Nothing of the stream, and no file recorded before, changes. **Tests:** those named in ADR 0028's revision.

### 2026-12-25: a program that hangs up before the first piece pays for its prompt

Under "Decision", of the tests over a real connection, "a program that hangs up before a stream's first piece … nothing counted" no longer holds once a model was asked: the request's prompt is counted by guess, as that model is sent it. A program that hangs up while its request still waits at a model's gate pays nothing, as before. Why: [ADR 0020](0020-usage-limits-on-turns.md), revision of 2026-12-24.
