# 0007. Local models through Ollama's native API, with silent truncation turned off

- **Status:** accepted
- **Date:** 2026-11-10
- **Revised:** 2026-11-10. The guarantees below hold as written on one of Ollama's two engines. See [Revisions](#revisions) for the other.

## Context

Actio's default models run locally, in [Ollama](https://ollama.com). The chat, the bots and the developer gateway will all send their prompts through one client, so its behaviour becomes the platform's.

Before writing that client we measured what Ollama does, on version 0.40.16 with a small model, on a 16 GB Mac:

- **The default context window is 4,096 tokens.** Ollama picks it from the machine's video memory: 4k below 24 GiB.
- **A prompt that doesn't fit is cut, silently.** A 5,653-token prompt sent into a 2,048-token window came back as HTTP 200 with a normal-looking answer. Ollama had kept about the last 1,000 tokens. The start was gone, including the system prompt.
- **An answer that fills the window keeps going.** Ollama drops the oldest tokens to make room, again without saying so.
- **The OpenAI-compatible endpoint behaves the same,** and can't change the window: its documentation says "The OpenAI API does not have a way of setting the context size for a model."

For Actio that isn't cosmetic. The system prompt will carry the safety rules and a support bot's instructions. The usage limits charge for the tokens a request used. The interface shows how full the context is. All three are wrong if the prompt the model saw isn't the prompt Actio sent.

## Options considered

1. **Ollama's OpenAI-compatible endpoint,** through the same adapter as every other provider.
    - Pro: one adapter for Ollama, the test fake and the hosted providers.
    - Con: no way to set the context window per request, and the silent cut above.
    - Con: no report of model load time or of prompt tokens served from cache.
2. **The official `ollama` Python client.**
    - Pro: maintained by Ollama, with typed responses.
    - Con: checked on 2026-11-10 (version 0.6.3), its `chat()` has no parameter for the two strict flags described below, and passes no extra fields through.
    - Con: timeouts, cancellation and error handling would still be ours to write around it.
3. **A universal client library,** such as LiteLLM.
    - Pro: many providers behind one call.
    - Con: a large dependency to speak two wire formats, and it hides exactly the provider behaviour that has to be controlled here.
4. **Our own thin adapter for Ollama's native API** (`/api/chat`).
    - Pro: the native API sets the context window per request, and accepts two flags that turn both silent behaviours into explicit ones.
    - Con: a second adapter to maintain next to the OpenAI-compatible one.

## Decision

We chose option 4: `actio_llm.ollama`, one module of about 450 lines on top of an HTTP client.

- **Strict by default.** Every chat request carries two flags:
    - `"truncate": false`: a prompt that doesn't fit is refused with HTTP 400. The adapter raises `ContextOverflowError`, with the token counts Ollama reports;
    - `"shift": false`: an answer that fills the window stops there, and finishes with the reason `length`.
- **The window is explicit.** A request names its `context_window`, sent as `num_ctx`. Changing it reloads the model, so callers keep one size per model.
- **Old servers are refused.** A server that ignored the flags would bring the silent cut back, so the adapter checks the version once and refuses anything older than 0.40.0, the release line the flags were measured on.
- **A neutral chat format.** The adapter takes a `ChatRequest` and yields text, reasoning, tool calls and one final event with token counts and timings. The rest of Actio never sees Ollama's JSON. An OpenAI-compatible adapter for the test fake and hosted providers will speak the same format.
- **Typed errors** that answer what the caller must decide:
    - the provider is unavailable, so another one can be tried;
    - the answer broke off half-way;
    - the request itself was refused, so sending it again won't help.
- **Deadlines per stage:** connecting, the first chunk (which also covers loading a cold model and waiting in Ollama's queue), and the gap between chunks. They time each read from Ollama, never the caller's own work between two chunks.
- **Stopping is hanging up.** Closing the stream closes the connection, and Ollama stops generating. No separate cancel call exists or is needed.
- **`httpx2` as the HTTP client.** Checked on 2026-11-10: httpx's last stable release is from December 2024, and `httpx2` is its continuation, maintained by Pydantic. The OpenAI SDK, which the tests already use, depends on it.

**How it is tested:**

- **Recorded exchanges.** The tests replay real responses, recorded from an Ollama server, and fail if the adapter stops sending exactly the recorded request. CI needs no model.
- **A live mode.** `make test-live` sends the same requests to a real server, which also covers what a recording can't show: that hanging up really frees the server.
- **A planted bug.** With the two flags removed, the live tests fail: the server accepts the over-long prompt, and writes 2,560 tokens into a 256-token window.

## Consequences

- **Easier:**
    - a prompt is either answered in full or refused with a clear error, so the context meter, the usage limits and the system prompt can be trusted;
    - model capabilities, load time and cached prompt tokens are available to the interface and to the usage limits.
- **Harder:**
    - two adapters instead of one;
    - the strict flags aren't in Ollama's documented list of request fields (checked 2026-11-10), so they could change without notice. Three things guard against that: the recorded requests, the live tests, and the version check;
    - recordings go stale when Ollama changes, and have to be recorded again.
- **Not yet measured:** everything above was measured with one model in the GGUF format. Ollama also ships models for Apple's MLX engine, which may behave differently. The same tests will be run against one before it becomes a default.
- **How to reverse it:** the adapter is one module behind the `ChatProvider` interface. Removing it and pointing the OpenAI-compatible adapter at Ollama's `/v1` endpoint would work, at the price of the guarantees above.

## Revisions

### 2026-11-10: the MLX engine ignores the context window

The record above was written from measurements on one model, in the GGUF format, and said so under "Not yet measured". Later the same day a second model was available: `qwen3.5:4b`, which Ollama runs on its MLX engine on Apple Silicon. The same measurements, and the adapter's live tests, showed a different engine, not a variant of the first:

- **It ignores the context window.** Whatever size a request names, nothing is enforced, so the two strict flags have nothing to act on.
- **It never cuts the prompt.** A 6,728-token prompt, sent with a 2,048-token window, was read in full: the model answered from its first line, and from its system prompt.
- **Nothing stops an answer but its token limit.** Left to Ollama's defaults, the model thought for 7,297 tokens, about three minutes, before saying hello.
- **Memory grows with the conversation:** 4 GB when loaded, 8 GB after about 14,000 tokens.

**What stays true.** The reason for this decision was that a model must never answer from a prompt shorter than the one Actio sent. That holds on both engines: on the first because the adapter makes Ollama refuse such a prompt, on MLX because that engine doesn't cut prompts at all.

**What was wrong.** This record and the README said that a prompt which doesn't fit "is refused". On an MLX model it is answered. And an answer that "stops when the window is full" stops only where a window exists.

**What changed:**

- **Every request carries a token limit for the answer:** the request's own, never more than its window, and 4,096 tokens when it names neither. On MLX it is the only bound there is.
- **`describe()` reports the engine,** as `ModelInfo.enforces_window`. Where that is false, the window is the caller's own budget: the caller keeps its prompts inside it, and the reported prompt size says how large they really were.
- **A live test pins the MLX behaviour:** a prompt three times the window is read in full, and an endless answer stops at the limit. If a later Ollama enforces the window on that engine, the test fails, and both engines can then get the same guarantee.

**Why it surfaced only now:** the model that runs on MLX was still downloading when the adapter was finished. The gap was written down as "not yet measured" instead of being assumed away, but the README's claim didn't carry that caveat. It should have, and it does now.

**Which build Actio recommends.** The same model, `qwen3.5:4b`, was measured in both builds on a 16 GB M1 Pro:

| | GGUF build (`qwen3.5:4b-q4_K_M`) | MLX build (`qwen3.5:4b` on a Mac) |
|---|---|---|
| Speed | about 40 tokens per second | about 40 tokens per second |
| Memory | 3.2 GB with a 4k window, 4.2 GB with a 32k window, fixed | 4.0 GB when loaded, 8.0 GB after about 14,000 tokens |
| A prompt longer than the window | Refused | Read in full |
| Download | 3.3 GB | 4.0 GB |

Reasoning, tool calls and Turkish were as good in both. So Actio's default will name the GGUF build: the speed is the same, and its memory is known in advance, which matters on a machine that also runs a browser and Docker. The MLX build is what a plain `ollama pull` gives a Mac, so it stays supported and tested.

### 2026-11-23: an answer that can't be unpacked is the provider's failure

The decision promised typed errors: whatever goes wrong with a model call reaches the caller as one of the adapter's own. One of the HTTP client's errors got past that.

- **What was wrong.** A body that says it is compressed (`Content-Encoding: gzip`) and can't be unpacked raises `httpx2.DecodingError`. That is none of the client's errors of the connection (`TransportError`), which were the ones the adapters caught where a body is read (`actio_llm.wire`).
- **What it did.** Reproduced by tests written first, which failed with the client's own error: a chat let it out as it was, before an answer's first line and after it, and so did a small call, and the reading of a refusal's body; and so did the catalog's question about a model. The route that lists the models has nothing to catch it, so the whole list failed, where a server that answers nonsense should count as `unreachable`. A turn records an error that isn't the model client's as `internal_error`, a mistake of Actio's, with a trace in the log.
- **What changed:** it is caught by its own name wherever a body is read. Before the first line of an answer, and in the small calls, it is a `ProviderError`, the provider sending something that isn't its protocol. After the first line it is a `StreamInterruptedError`: what had arrived is real, and the answer broke off.
- **Why only now:** nothing had sent a body that couldn't be unpacked. The build of the load ahead ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)) read the client's errors closely enough to see that this one descends from another branch.

### 2026-12-01: a connection to a model's server is kept

The decision took `httpx2` as the HTTP client, which keeps a connection in a pool for the next request, and said that stopping is hanging up: closing an answer's stream closes its connection. It didn't say what the client needs to keep a connection, and the adapters didn't give it that.

- **What was wrong.** The client keeps an HTTP/1.1 connection only when its response was read to the end, and closes it otherwise. Both adapters left an answer's stream at its last event, the `[DONE]` line of a server that speaks OpenAI's API and Ollama's final chunk, and a load ahead left its one line so too: before the body's end, which follows a moment later. So an answer's own connection was never kept: the next answer made a new one, and so did every model asked in another's place. Against a server on the same machine that costs next to nothing. At a cloud provider it is a TCP and a TLS handshake each time, before the question is sent. The small calls, such as the list of models and Ollama's version, read their bodies whole, and their connections were kept, for the library's 5 seconds: only a question that followed such a call that closely went out on a kept connection.
- **Why only now.** It was found on 2026-11-30, when the performance run after the developer gateway counted what a chat completion asks of the other servers: eleven chat completions came to the model's server from eleven ports. The tests talk to their servers in process, through transports that have no connections and say nothing of them. And a time to a first word measured at a cloud provider held the handshake, with nothing to tell it apart ([ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md), revision of 2026-12-01).

**Measured** on 2026-12-01, with `httpx2` 2.16.0 and `httpcore2` 2.16.0:

1. **The cause.** `httpcore2` keeps a connection when its response is closed with both sides of the exchange done (`_response_closed`, in `_async/http11.py`), and closes it otherwise. Against the repository's fake model run natively, three questions in a row through `OpenAICompatible` came over three connections; the same three, read on by hand to the body's end, over one.
2. **After the last event, the body ends at once:** 0.4 to 0.7 ms after the `[DONE]` line at Groq, in four answers, and 0.8 to 7.3 ms at the Gemini API, in four.
3. **The pool as it was.** The catalog made each provider's client with the library's own limits: 100 connections, 20 of them kept, and a kept one dropped after 5 s with nothing asked on it. `httpx2.Limits()` with a number left out means no limit for it, so both numbers have to be stated to stay as they are.
4. **How long a server keeps a connection nothing is asked on,** two connections each, by the moment the server closed it: the Gemini API 240.0 s and Groq 400.0 s, from this machine and from inside the API's container alike; Ollama not within fifteen minutes, as long as it was watched; and the repository's fake, at uvicorn's default, 5 s.
5. **What a kept connection can do to the next request.** When its server closes it while the next request is on its way, the client raises `RemoteProtocolError` ("Server disconnected without sending a response.") or `ReadError`, which `wire` turned into a `ProviderUnavailableError`, and the walk doesn't ask a model once more after that one ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a model is asked once more, and a server says how long it may take to begin"). When the close came before the request was made, the client noticed by itself and made a new connection, with no error: a server that closed its kept connection 0.3 s after an answer had the question a second later come over a new one, and answered it. At the fake run natively, of 401 second requests sent 4.97 to 5.01 s after a first one, 0.1 ms apart, 8 and 9 failed in two runs with a pool that keeps a connection 60 s, and 3 and 2 with the library's 5 s. So the small calls, whose connections were kept, had this fault already.
6. **The client says which connection a request went out on,** through its `trace` extension, an async function it gives the name of each step, for a stream and a small call alike:
    - on a connection made for the request, the first event is `connection.connect_tcp.started`, then `http11.send_request_headers.started` and the rest, to `http11.receive_response_headers.complete`;
    - on a kept connection, the first is `http11.send_request_headers.started`, and no event's name starts with `connection.`;
    - on a kept connection its server closed as the request came, the same, then `http11.receive_response_headers.failed`, and never `http11.receive_response_headers.complete`;
    - `httpx2.MockTransport` and `httpx2.ASGITransport`, which the tests use, say nothing;
    - a connection made through a proxy, and an exchange in HTTP/2, are named by other parts of the client (`socks.`, `proxy.`, `http2.`). That was read in the library's source and not seen: no proxy and no HTTP/2 is in use.
7. **What a new connection costs.** At Groq it was ready, TCP and TLS, after 61 to 119 ms, and at the Gemini API after 123 to 177 ms, four connections each, by the client's own trace. The day before, without a key and with `curl`'s own timers: 57 to 77 ms and 111 to 126 ms, three each.

**What changed:**

- **An answer read to its last event is read on to its body's end** (`wire.read_to_end`): by `OpenAICompatible.stream` after `[DONE]`, by `Ollama.stream` after the final chunk's other events, and by `Ollama.load` after its one line. It is done before the `Finish` is handed on, or the load returns, so that the connection is back with the client whatever the caller does next: a caller that leaves the stream at the `Finish` keeps it too.
    - **For a short time at the most,** `Timeouts.after_last_s`, 0.25 s: the bodies of 2 above ended well within it. No key of the models file sets it, and the catalog's clients have the default.
    - **Nothing that happens on the connection then changes the answer.** What comes after the last event is neither parsed nor handed on. A silence or a body longer than the limit, a connection that breaks, a body that can't be unpacked, and the answer's own time (`answer_s`) running out each end the reading on with no error, and close the connection, which then isn't kept; the answer ends as it would have, with its `Finish`. A cancellation, and anything that is no `LLMError`, a mistake of Actio's own, are let out as they came.
    - **A stream left before its last event,** by a stop, an error or a close, closes its connection at once, without reading on: that is how a stop reaches the model's server, as before.
- **A request that a kept connection lost before any of its answer came is sent once more,** at once, by `wire` itself, in `stream_lines` and `request_json` (`wire._sent`), on whatever connection the client then gives it.
    - **Only when the client's trace named steps of the HTTP/1.1 exchange and nothing else,** which is how a request on a kept connection is told: a connection made for the request is named, by whichever part of the client made it, and so is another protocol's exchange. And only when nothing of the response's head came, and the failure is a connection lost, `httpx2.NetworkError` or `httpx2.RemoteProtocolError`: never a time limit, the client's or `wire`'s own.
    - **A request that lost a connection made for it is still never sent again:** its server may have read it, which is why the walk doesn't ask a model once more after a server hung up (ADR 0028). On a kept connection the likeliest reason by far is that its server had closed it, and hadn't read the request.
    - **Once for a call:** the second send's failure is raised as it was before, on a kept connection or a new one. A stream's times go on counting from the first send; a small call's second send has the small call's time again.
    - **It is no try of the walk's:** the second send is inside the one try the walk sees. Nothing of the walk changed, its rule for what is asked once more least of all, nor the errors' kinds: `ConnectionFailedError` is still `httpx2.ConnectError` alone. A transport that says nothing of connections, as the tests' in-process ones, behaves as before.
- **The catalog's clients keep a connection 60 s** (`catalog.IDLE_CONNECTION_KEPT_S`), and hold 100 connections, 20 of them kept, as before (`catalog.CONNECTIONS`, which states both). 60 s is below the shortest time a provider was seen to keep one, the Gemini API's 240 s, so that the client lets a connection go before such a server closes it. A server that keeps one for less, as the repository's fake and any other at uvicorn's 5 s, closes it first: the client finds it closed and makes a new one, and where the close and a request cross, the request is sent once more. With the library's 5 s, only requests in a burst would meet a kept connection. A test holds the number between the two: above 5 s, and at most half of the 240 s. The one-shot client of the `actio-llm` command keeps the library's own.

**Measured after the change,** the same day:

- **On the stack of the end-to-end tests,** by the fake model's own log, where a new port is a new connection: the 626 chat requests of a whole run of the tests came over 32 connections. Eleven chat completions asked 300 ms apart came over one, where eleven had come over eleven, and four streamed ones after them over the same. A question after 6 s with nothing asked, longer than that server keeps a connection, was answered over a new one.
- **At the two providers,** through the catalog's own client: a first question opened a connection, the four after pauses of 3, 3, 20 and 20 s went out on it, and the one after 65 s opened a new one, at Groq and at the Gemini API alike. What that saves is the handshake of 7. In these six answers each, the time to a first piece varied by more than a handshake takes, 125 to 305 ms at Groq and 863 to 2,009 ms at the Gemini API, so the saving doesn't show in them.
- **At a real Ollama:** a load ahead, with the server's version asked first, and three questions two seconds apart went over one connection, five requests.
- **From an answer's last event to its body's end at the local servers:** 0.12 to 0.21 ms at the fake, in five answers, and 0.16 to 0.33 ms at Ollama, in three.
- **The closing moment of 5 again, through the repository's client:** of 401 second requests none failed, in four runs, two of small calls and two of answers. 7 and 9 of the small calls and 7 and 6 of the answers were sent once more, and answered.
- **From the API's container to Ollama on the same machine,** the way `make up` reaches it: a connection nothing was asked on for 30, 61, 90, 150 and 240 s answered the next request each time, within 9 ms.

**Not taken:**

- **HTTP/2,** which keeps one connection for many requests at once: a new dependency, the local servers don't speak it, and with an answer's body read to its end HTTP/1.1 keeps the connection.
- **A key in the models file for either number,** the time to read on or the 60 s: no installation has asked to change them.

**Tests:** `packages/llm/tests/test_connections.py`, on real sockets, against a small HTTP/1.1 server of the tests' own, which counts its connections and its requests:

- two answers in a row over one connection, for each adapter, and a load ahead and the question after it;
- a caller that leaves the stream at the `Finish`, which keeps the connection all the same;
- a body held open after the last event, silent or writing on, whose answer ends after the limit, its connection closed, and the next answer over a new one;
- lines after the last event, neither handed on nor raised; a connection dropped after it; the answer's own time running out while the body is read on; a cancellation then, let out as it came;
- a stream closed in the middle, whose connection the server sees closed at once;
- a kept connection closed, or reset, as a request comes, for an answer and for a small call: the request sent once more and answered;
- sent once more and no more, when the new connection fails the same way and when a second kept one does; and not sent again when its connection was made for it, when something of the answer had come, or when a time limit was over;
- and one test without a server, on a transport of its own that says to a request's trace what the client's would and loses the request: sent once more when it named the HTTP/1.1 exchange alone, and not when it said nothing, as the in-process transports do, named a connection made, one made through a proxy, another protocol, or the response's head.

And `apps/api/tests/test_catalog.py` holds the limits each provider's client is made with, and the 60 s between the library's 5 s and half of the 240 s.

**Known, and left:**

- **a server that holds an answer's body open after its last event** delays the end of each of its answers by the limit, and its connection isn't kept;
- **a stop, or a caller's own time limit, that lands while the rest of an answer's body is read** is let out as it came, so an answer that was whole by then is recorded as stopped, and counted by guess. That reading took 0.1 to 7.3 ms where it was measured, and 0.25 s at the most;
- **a server that took a request on a kept connection and died before any byte of an answer** is asked it twice, and a provider may count both. So is one that answered with a head that can't be read: the client raises the same error for it as for a connection closed;
- **something between Actio and a server that drops a connection nothing is asked on without a word,** within 60 s, makes the next question wait out the time to begin an answer, and a small call its own time, 3 s in the catalog, after which its model counts as away for the 15 s a status is reused: a time limit is no reason to send a request again. None was seen: the two providers' closes arrived from inside the API's container as from the machine itself, and the container's way to Ollama kept a connection for the 240 s it was tried;
- **no more than 100 answers at once at one provider,** as before.

### 2026-12-04: the shipped model reads its last answer again at each next question, and the pages say so

The decision chose Ollama for local models, and [ADR 0013](0013-the-models-on-offer-are-a-file.md) ships `qwen3.5:4b-q4_K_M` as the model behind `standard`. Neither said what a second question of a conversation costs with it.

- **What was seen.** On 2026-12-01, with the real model through the page: a short question right after an answer of 1,253 tokens had its first word after 3.34 s, and one right after an answer of 359 tokens after 1.08 s, where a conversation's first question has it after 0.3 to 0.45 s ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)). By Ollama's own count the first of the two prompts, 1,344 tokens at a conversation's second question, was read whole, nothing of it from what the server had kept; of the second, 1,750 tokens at a later question, 1,369 were kept and the rest read. In a conversation of six short questions the same day, the first word of the first came after 0.42 to 0.55 s in the three browsers, and of the five after it after 0.63 to 1.12 s.
- **Why only now.** Every earlier time to a first word was a first question's, or the fake model's, which reads nothing.

**Measured** on 2026-12-04, at Ollama 0.40.16 alone, no Actio and so no request for a title in between, asked with the members the adapter sends (`"think": false`, `"truncate": false`, `"shift": false`, a window of 8,192), on a MacBook Pro (M1 Pro, 16 GB) whose load was 5 to 10:

1. **How much is read again.** After its own answer of 915 tokens, the next prompt held 973 tokens, and 937 of them were read anew, in 2.27 s. In four conversations of three questions each, the second question's prompt had 446 to 497 tokens read anew, in 1.22 to 1.58 s, after answers of 416 to 467 tokens; and in the three of them asked nothing else, the third's had 363 to 446, in 1.21 to 1.23 s, after second answers of 339 to 422: the last answer and the new question, and never the answer before that one. So 287 to 414 tokens a second: 0.24 to 0.35 s for each hundred tokens read anew, which the pages say as about a quarter to a third of a second for each hundred tokens of the last answer.
2. **Where the server's memory and the next prompt part.** Ollama's log of the model's load says "the context does not support partial sequence removal": what this model has read can't be cut back to an earlier point, only put back from a checkpoint, and the server makes one four tokens before the end of each prompt it reads. At the second question the log says `lcp = 36` of the 954 tokens the server held: the next prompt goes on as the server's memory does for 36 tokens, four fewer than the first prompt's 40, and then differently. So the checkpoint of 36 tokens is put back, and everything after it is read.
3. **Why they part: how Ollama writes the prompt for this model** (`model/renderers/qwen35.go`, read at the tag `v0.40.16`). A prompt that asks for no reasoning ends with an empty thought after the assistant's opening, `<think>`, an empty line, `</think>` and an empty line, four tokens, and the model writes its answer after them. An earlier answer is written into the next prompt without them: the block is written only for an answer that comes after the last question, as inside a loop of tools, and only when reasoning is asked for. So the server holds the question, the empty thought and the answer, and the next prompt holds the question and the answer. A model whose memory could be cut back would read the same tokens again: the answer now follows other tokens than it was written after.
4. **With reasoning asked for, the same.** There the prompt ends with `<think>` and the model writes its thought, which is in the server's memory and in no later prompt: neither Ollama nor Actio sends a thought back ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)). Measured: after an answer of 1,210 tokens, thought and words, the next prompt of 458 tokens had 435 read anew, in 1.31 s, and the third question's 469 of 923, in 1.29 s.
5. **Nothing in a request changes it.** The same file takes a thought's block out of an earlier answer's text when one is written there, and gives an earlier answer's own `thinking` member no block before the last question either.
6. **A model without such a block is read on from where it stopped.** On 2026-12-01 `granite4:micro`, asked the same way, read a next prompt of 935 tokens in 0.09 s, 916 of them from the server's memory.
7. **The newest release, 0.40.19 of 2026-11-26, has the same file,** byte for byte, and the notes of 0.40.17 to 0.40.19 name neither this model nor its prompt. Read, not run: a second Ollama server beside the installed one wasn't started.
8. **What a read ahead would do.** In the fourth conversation of 1, after the second answer, the conversation so far was sent once more with that answer as its last message and room for one token: 382 tokens read in 1.13 s. The third question, asked right after, had 25 tokens read anew, in 0.18 s, where the three conversations without it took 1.21 to 1.23 s.

**Considered:**

- **Another default model.**
    - `granite4:micro` (2.1 GB) is read on, and can't reason or read images: "Think before answering" would be gone from the page a first visit sees.
    - Qwen 3.8, whose prompt Ollama writes with the block both times, comes no smaller than 27b, 18 GB.
    - Con, of any other: what was measured with the shipped model, the chat's instructions, the titles, its speed and what it does when it thinks, would be measured again.
- **A newer Ollama.** The same prompt, by 7.
- **A read ahead after each answer,** by 8: the server reads the conversation once more while its reader reads the answer.
    - Pro: a next question's first word comes when a first question's does.
    - Con: a new request after every answer on a server that writes one answer at a time, so a place at its gate, or a rule for when it has none; a request for a title comes right after a conversation's first answer and takes the server's memory; and it is thrown away when the next question is another conversation's. A step of its own.
- **Saying it,** where the model is named.

**Decision:** the default stays, and the cost is said: under "Models" on the getting-started page, beside the model in `config/models.toml`, and on the performance page, whose sentence that a local model's first word comes "a fraction of a second after" its load was true of a first question only.

**Known, and left:**

- **every question after a conversation's first waits for the last answer to be read again,** a second or two after an ordinary answer, and ten to fourteen after 4,096 tokens of words, the shipped model's longest answer since the same day ([ADR 0013](0013-the-models-on-offer-are-a-file.md), revision of 2026-12-04), at the 287 to 414 tokens a second of 1; a slower machine reads more slowly;
- **a read ahead isn't built:** measured in 8, and left as a feature of its own;
- **a conversation's second question reads its first again too:** the request for the conversation's title comes in between and takes the server's memory. So the page's figure of 3.34 s is a whole prompt's, and so was the one look through the page on this day, on the tree as built, with reasoning asked for at the first question and not at the second: the second prompt, 917 tokens of which about 800 were the first answer's words, was read whole in 2.24 s by the server's count, and its first word came after 2.32 s. The 1.08 s is a later question's, with everything before the last answer kept;
- **Ollama 0.40.19 wasn't run,** by 7.

### 2026-12-06: a request's instructions are sent as one, before the conversation

The adapter wrote each instruction of a request, every neutral `System`, as a message of the role `system` at its place among the others, which this record didn't say ("A neutral chat format", under "Decision"). That no longer holds ([ADR 0047](0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)): it sends every `System` of a request as one message of the role `system`, first, their contents in their order with a blank line between, as the OpenAI-compatible adapter does, by the one function of the neutral format. Measured on 2026-12-06, the shipped model, `qwen3.5:4b-q4_K_M`, given one instruction before the conversation and one before its last question, followed both in 1 answer of 11 with each at its place, and in 11 of 11 joined. A request with one `System`, first, is written as before, and the recorded exchanges are as they were. A conversation that gains an instruction on its way is read anew once by the server, whose kept prompt no longer begins as the next one does: 8.1 s for 3,077 tokens, where with the instruction at its place 1.4 to 1.6 s for 3,081.

### 2026-12-09: what a kept connection saves a first word: the handshake, about a fifth of its time, and nothing else

The revision "a connection to a model's server is kept" says under "Measured after the change": "What that saves is the handshake of 7. In these six answers each, the time to a first piece varied by more than a handshake takes, 125 to 305 ms at Groq and 863 to 2,009 ms at the Gemini API, so the saving doesn't show in them." Measured on 2026-12-01, on `0273673`, with one account's free keys, on a MacBook Pro (M1 Pro, 16 GB), through the catalog's own client from the machine itself, not through a stack, by a script outside the repository: thirty pairs of short questions at each provider, to Groq's `openai/gpt-oss-20b` and to the Gemini API's `gemini-3.5-flash-lite`. In each pair the same question went on a client that had asked a moment before, whose connection was kept, and on a client built for it, which makes a connection as the product's does after a minute of nothing; which went first changed with every pair. The HTTP client's own trace said, inside each request, whether a connection was made and when it was ready: every "kept" question went out on the kept connection and every "new" one made its own, 0 of 122 otherwise, and all were answered.

| Milliseconds, the middle (the quarters) | Groq, `gpt-oss-20b` | the Gemini API, flash-lite |
|---|---|---|
| the first piece, kept connection | 307 (149 to 358) | 554 (495 to 606) |
| the first piece, new connection | 393 (238 to 513) | 715 (657 to 783) |
| the connection made, TCP and TLS, inside the new ones | 85 (72 to 128) | 154 (130 to 188) |
| a new one's first piece less its own connection | 301 (141 to 356) | 550 (499 to 603) |
| new less kept, pair by pair | +97; new the later in 23 of 30 | +153; new the later in 29 of 30 |

- **Take the connection's own time off a new one's first piece, and it is the kept one's,** to within 6 ms at the middle, at both providers. So what the kept connection saves is the handshake: 85 ms of 393 at Groq and 154 ms of 715 at flash-lite, about a fifth of a first piece's time each.
- **A provider's own time to its first piece still varies by more than that between two questions,** 97 to 632 ms at Groq on the kept connection: which is why six answers each couldn't show it.

The machine's load was 3.1 before Groq's half, 4.0 after it, and 8.1 after the Gemini API's, which ran beside another measurement, of the list of models, each of the two asking a provider and waiting, while Spotlight was indexing, at 116 % and 68 % of a core.

**Still not measured:** other models, and other questions than short ones.

### 2026-12-17: what the server keeps between a conversation's questions

What no longer holds, as a rule: in the revision of 2026-12-04, under "Known, and left", "a conversation's second question reads its first again too: the request for the conversation's title comes in between and takes the server's memory", and under "Considered", of a read ahead, that such a request "takes the server's memory". What was measured there stands: it was after long first answers, of some 800 and 1,253 tokens, which the rule below has read again.

Looked into on 2026-12-17, with the shipped model on Ollama 0.40.16, which runs it with llama.cpp `b12177`: that version's source, Ollama's log, and the stack with the shipped models file, through a recorder between Actio and Ollama that passed every request on unchanged, on a MacBook Pro (M1 Pro, 16 GB) in use.

**Read in llama.cpp's source:**

- What this model has read can't be cut back to any point, as Ollama's log says (the revision of 2026-12-04, 2), so the server goes on only from a checkpoint it kept. It keeps one 512 tokens before a prompt's end, and one 4 tokens before it. It keeps one where the person's last message starts too, but only when told where messages start, which Ollama's request doesn't say.
- It holds one conversation at a time. A request that shares less than half of what it holds has that saved in memory first, and a saved one is taken back when at least a quarter of it is what the new request begins with.
- What it saves is bounded at 8,192 MiB, a figure of its own. It reads another bound from its environment, which Ollama hands on to it.

**Seen:**

- **After its own title,** a conversation's second question took the first from the server's memory in 19 of 20 conversations: 10 of 10 with the chat's tools offered, 9 of 10 without. The tenth had a first answer of 307 tokens: too little of the conversation was the same, the last answer being read again anyway.
- **After another conversation's question,** both conversations titled: without the tools 10 of 10 took the first from the server's memory; with them 0 of 10, which took 340 to 536 tokens of 873 to 1,048 from it, the part every conversation shares. With the tools, the other conversation shares more than half of a short one, so the first is written over and not saved.
- **A new conversation's first request, the chat's tools offered,** by those checkpoints: of some 848 tokens, some 826 are the same in every new conversation, and 340 came from the server's memory; the share grew to 431 and 536 as longer prompts went by. No order of the request changes it, and a request ahead doesn't help: one or two with a message of 500 words left a checkpoint at 311 tokens, and a first question then began after 1.6 s in the middle of 24, where the stack's own conversations, without any, began after 1.2 to 1.4 s.
- **The memory it takes:** each conversation saved is some 100 to 200 MiB, and all of it goes when the model is unloaded, five minutes after its last request. In Ollama's log since 2026-12-09 the model was loaded 80 times, and 14 times what it saved came to 7,700 MiB or more, 7 minutes after the load at the soonest, mostly under measurements, which ask more than a person does; on 2026-12-17, 2,862 MiB in 20 minutes.

Nothing in Actio is changed for it: Actio sets neither the bound nor what is kept, and another bound wasn't tried, the machine's Ollama not being started again. The pages say what a person meets: [getting started](../getting-started.md#models) and [known limitations](../known-limitations.md#the-shipped-local-model).

### 2026-12-27: the bound on what the server keeps, lowered and turned off

What no longer holds: in the revision before this one, that another bound wasn't tried. It was, on 2026-12-26, on the same MacBook Pro (M1 Pro, 16 GB), with Ollama 0.40.16 and the shipped model, `qwen3.5:4b-q4_K_M`, at its window of 8,192 tokens.

- **The bound is a setting of the model server's own,** `--cache-ram`, in MiB, which Ollama doesn't pass. The server reads it from `LLAMA_ARG_CACHE_RAM` in its environment too, as its own help says, and Ollama hands its environment on: started so with 1,024, the server's log says `prompt cache is enabled, size limit: 1024 MiB`. `0` turns the keeping off. `ollama serve --help`, which lists the variables Ollama reads, names neither.
- **How full it gets under measurements:** in the server's log of 2026-12-25, a day of measurements, 821 requests to the model, 812 prompts were saved, 98.7 MiB each at the median. What was kept reached 40 prompts and 8,190.6 MiB, at its bound, and stayed there, the oldest thrown out for each new one. It saved little that day: of the 1,245,612 tokens of those prompts, 1,212,877 were read anew.
- **At 1,024 MiB nothing that was measured changed.** 58 requests asked as Actio's client asks them, in four orders (one conversation of three questions with its title asked after the first; two conversations taking turns; twelve, each first question and then each second; eight with their titles): each took from the server's memory exactly the tokens it took at 8,192.
- **With `0`, a conversation's second question is read anew.** After the request for its title, it read 1,162 tokens in 2.8 s, where it read 43 in 0.2 s with the keeping on; its third question, which follows the second with nothing between, took 1,158 of 1,202 from memory either way.
- **Conversations that take turns are read anew at any bound:** 99 to 178 of some 1,120 to 1,200 tokens came from memory. These began with instructions of some 1,000 tokens that all of them shared, as the chat's do with its tools offered, where the revision before this one found the same.

So a machine short of memory lowers the bound to about 1,024 MiB, and doesn't turn the keeping off. Nothing in Actio is changed for it: it is a setting of the process Ollama runs, which no request can say. The models file's comment, [getting started](../getting-started.md#models) and [known limitations](../known-limitations.md#the-shipped-local-model) say it.
