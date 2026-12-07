# 0035. A chat completion is asked as a turn is, counted for the key's account, and stored nowhere but in the ledger

- **Status:** accepted
- **Date:** 2026-11-28

## Context

The developer gateway opened under `/v1` with the list of the models on offer, in the form OpenAI's API has, for any API key that works ([ADR 0034](0034-the-gateway-answers-in-openais-form.md)). Nothing there answered a question. This decision is the first route that does: `POST /v1/chat/completions`, a program's messages answered with one whole chat completion. Not streamed, which is the next step; no tools, the one after; and no limits of the gateway's own per key, which come later still.

What the choice had to fit:

- **A turn already asks a model, and every rule of it holds for a request of the gateway's too:** the model's chain by what is known of it ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)), the room ([ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md)), the providers' budgets and a provider's own wait ([ADR 0030](0030-the-providers-budgets-are-counted.md)), the breakers ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)), the one rule that orders them (`Chain.asked_with`), the gates ([ADR 0023](0023-answers-that-wait-their-turn.md)), and the client through which each try is counted and recorded (`asked_through`). A turn's credits are held before the work and counted when it ends, the ledger before the counters ([ADR 0020](0020-usage-limits-on-turns.md)).
- **But a turn is a row of a conversation,** and its answer a message there, which the page reads. `answering.answer` records that row, and can't be called for a request that has none. A program that asks the gateway has no conversation here: it sends the whole of it each time.
- **A turn runs apart from its request,** in the app's `TurnRunner`, so that a reader who leaves ends nothing and a shutdown ends it while its readers are still there ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)). A program's answer has one reader, the program, and nobody can join it later.
- **OpenAI's published specification** (`openai/openai-openapi`, `main` as pushed 2026-11-27, `info.version` 2.3.0): a chat completion requires `id`, `object` (`chat.completion`), `created`, `model` and `choices`; a choice `index`, `message`, `finish_reason` and `logprobs`; the message `role` and `content`; `usage`, when there, its three counts. `finish_reason` is one of `stop`, `length`, `tool_calls`, `content_filter` and `function_call`. The route's own responses there are 200, 400 ("Invalid chat completion request or incompatible request parameters"), 401, 403, 404, 429, 500 and 503. The request requires `model` and `messages`; `stop` is a string or 1 to 4 strings; `temperature` 0 to 2; `top_p` 0 to 1; `reasoning_effort` one of `none`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`.
- **OpenAI's SDKs,** read in the source of the versions in this repository, the Python SDK 3.46.0 and the JavaScript SDK 7.65.0: both leave `refusal` optional on the message, in their types too. Both obey `x-should-retry: false`; otherwise both try a 408, 409, 429 and any 5xx twice more. The Python SDK waits a `Retry-After` of up to 120 s, and doesn't try again at all when it is longer; the JavaScript SDK waits one of up to 60 s, and after a longer one tries again by its own short waits. Each gives a request 10 minutes.
- **A program's hang-up reaches the route** ("Measured"), and the framework answers a missing key before a body of the wrong form.
- **One person maintains it:** no new dependency, no setting, no migration.

## Options considered

**What keeps the record of a request** (decision 1):

1. **A table of the gateway's own,** a row for each request, as a turn's.
    - Con: a migration, and a second record of what the ledger already holds: who, which model, when, what it cost.
    - Con: a place that could keep the messages and the answer, which nothing needs.
2. **The usage ledger's row, and nothing else.** Chosen.
    - Pro: the ledger is keyed by any reservation's id. A request's own id, made for it, is that id, and the answer says it, after `chatcmpl-`. The worker's jobs that catch the counters up and compare them with the ledger read the ledger alone, and take such a row as any other.
    - Con: nothing says which key asked, nor that a request failed, which costs nothing and leaves no row.

**A body that isn't of the expected form, under `/v1/`** (decision 6):

1. **The problem document, 422, as everywhere** (ADR 0034).
    - Con: an SDK raises its error for a 422, which OpenAI's API never answers, and reads neither the words nor the place: a problem document's `errors` has no place in OpenAI's error.
2. **OpenAI's error, 400, with the place of the first thing wrong as `param`.** Chosen.
    - Pro: OpenAI's own status for it, and each SDK's `BadRequestError`, with the member to blame, as the request wrote it.
    - Con: one thing wrong is named, and the others counted: a problem document lists them all.

**What the request may hold** (decision 7):

1. **Only what is taken, and the rest refused:** a strict body, as the API's own are.
    - Con: a newer SDK sends members this installation has never heard of, and the programs written for OpenAI's API send many it has no use for, such as `user` or `metadata`: each would be a 400 to a program that did nothing wrong.
2. **Everything known taken, and the rest passed over.**
    - Con: a program that asks for a stream, several answers, a tool, an answer in JSON's form or the chance of each token would get a whole answer without what it then reads, and fail somewhere else, or not at all, reading what isn't there.
3. **Three kinds of member: taken, refused by name, passed over.** Chosen.
    - Pro: a member is refused when the answer wouldn't hold what the program then reads, with words that say what to send instead; every other one, known to OpenAI's API or not, is passed over, as the servers that speak OpenAI's API do.

**Reasoning** (decision 8):

1. **The level passed on,** `low` to `max`, to the model's server.
    - Con: the models file says, for each provider, what a model is told for on and for off ([ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md)), and Ollama knows no levels. A level that one provider takes is an error at another, and the walk would move on for it.
2. **On or off, by whether a level other than `none` is asked for.** Chosen.
    - Pro: every model is told what it is told in the chat, by its own status, as `start_turn` tells it.
    - Con: `minimal` and `max` are the same here.

**Where the request runs** (decision 11):

1. **In the route's own task,** the walk awaited there.
    - Con: a shutdown doesn't see it. The web server waits for its requests for 25 s before the application's shutdown, and then cuts off those still running: the program's connection is closed without a word, and what the request cost is recorded while the application shuts down around it, the database perhaps closed by then.
2. **In the app's `TurnRunner`, as a `request`,** with the route waiting for it, or for the program's hang-up. Chosen.
    - Pro: a shutdown gives it the turns' grace and then halts it, as `interrupted`, recorded while the database is open, and the route answers 503. A hang-up stops it through the runner, as a stop stops a turn: its model's stream is closed, and what was written is counted.
    - Con: a mistake of Actio's own inside the work has to reach the route without the runner's line of the log beside it: the work hands it to the route, which raises it, once.

**Whether a 429 says not to try again:**

1. **Neither says it:** both 429s carry what they carry, and the SDKs try them again by their own rules.
    - Con: a usage limit is the account's, and its window starts over in hours or days. The JavaScript SDK would try it twice more, by its own short waits, after a `Retry-After` longer than it waits, and be refused twice more; and both SDKs would, for a request that alone needs more than the plan allows, which names no wait at all.
2. **Both say it.**
    - Con: a refusal for now is most often a minute or less of a provider's budget, and an SDK that waits it out by itself is what `Retry-After` is for.
3. **`x-should-retry: false` with the usage limit's 429 alone.** Chosen.
    - Pro: a program's owner minds its account's allowance, and the SDK raises at once. A refusal for now carries `Retry-After`, and nothing else.
    - Con: a refusal for now can be long too, up to a day, when a provider's budget of a day is spent or its provider said to wait that long. The Python SDK doesn't try such a one again; the JavaScript SDK tries it twice more, by its own short waits, and is refused twice more, each time at the cost of one look at the budgets, with no model asked.

## Decision

**`POST /v1/chat/completions` answers a program's messages with one whole chat completion, in OpenAI's form: asked through the chain of models in the order a turn's start asks them, its credits held and counted for the key's account at the asked model's price, run in the app's `TurnRunner` and stopped when its program hangs up, and recorded in the usage ledger alone.**

**1. The record of a request is the usage ledger's row, and nothing else.** No table, and no migration. The reservation's id is an id made for the request (`NewId`), and the answer says it: `id` is `chatcmpl-` and that id. Neither the messages nor the answer is stored, or logged.

**2. The request is the asked model's, as a turn is.** `model` is required, and looked up as it is among the catalog's names, as `GET /v1/models/{model}` does: never `catalog.get`, which gives the default for no name. Credits are held and counted at the asked model's price, whoever answers. The answer's `model` names the model that wrote it, by its name in the models file: the asked one, or the one that stood in.

**3. The order, before a model is asked,** each refusal leaving nothing behind:

1. the key (`CurrentKey`), then the body's form, then the members refused by name;
2. the model: 404, `model_not_found`;
3. `catalog.chain_as_known`; none ready: the 503 a turn gets, without its extra members;
4. reasoning asked of a model that can't, the first ready one's to say, as for a turn: 400, `param` `reasoning_effort`, "This model can't reason before it answers: leave `reasoning_effort` out, or send "none".";
5. the messages translated, and `prompt_tokens` of them: the guess, made once;
6. `chain.look`, `with_own_waits`, `failing` and `asked_with`, as `start_turn` calls them, a look that can't be had included. Refused for now: 429 with `Retry-After`, "No model can take this request right now: this installation has reached the limits of its models' providers. Try again in …", and one warning by the request's id in a turn's words;
7. `usage.reserve` for the key's account, never a guest's, with no longer an answer than the model's own longest nor than the request asks for (`max_completion_tokens`, or else `max_tokens`). A limit reached: 429, `code` `insufficient_quota`, `x-should-retry: false`, and `Retry-After` when the window starts over: "The usage limit of this key's account is reached for this {window}. It resets in …", or "This request alone needs more than the plan of this key's account allows in a {window}." Valkey away: 503, "Usage can't be counted right now. Try again in a moment.";
8. the request's database session committed: no connection is held while the model writes. A commit that fails gives the hold back at once, as a turn's start does: the request never started. Then the log says what a turn's says of the models passed over, asked last, or failing, by the request's id.

**Not passed, on purpose:** the chat's rate limit on turns, a person's pace, and the plan's `answers_at_once`, counted from turns' rows. A key's account is bounded by its usage limits and the providers' budgets.

**4. `x-should-retry: false` goes with the usage limit's 429 alone.** A refusal for now carries `Retry-After` and nothing else.

**5. `openai_format.CODES` gains `429: "rate_limit_exceeded"`,** the code of a 429 whose raiser gave none. The usage limit gives its own.

**6. A body that isn't of the expected form is answered 400 under `/v1/`,** in OpenAI's form, by the handler of `actio.api.problems` that answers it everywhere, chosen by the path as the other handlers choose. Everywhere else the 422 problem document, byte for byte as before.

- **`message`:** "The request doesn't have the expected form: `<place>`: <what is wrong>." for the first thing wrong, in the framework's words, and when there are more, how many: "One more thing is wrong in it too.", "2 more things are wrong in it too." The place of the body itself is "its body".
- **`param`:** the place of the first thing wrong, as the request wrote it, such as `messages[0].content`, found by following the framework's place through the body as it was read: a name that isn't the request's own, such as that of a branch of a union, and an offset in a text that is no JSON, are left out. `null` when the place is the body itself: none at all, no JSON, or no object.
- **`code`:** `null`. It never repeats what was sent, as the 422 doesn't.
- **`Problem` gains `param`,** a keyword that only OpenAI's error says, as `code` is: `openai_format.error_response` takes it.
- **`describe`:** a route under `/v1` that takes a body lists its 400 itself; the framework's 422 stays taken out there.

**7. What the request may hold** (`openai_format.ChatCompletionRequest`, a `Body`, each member described for a reader of the API):

- **Taken:** `model`; `messages`, at least one; `max_completion_tokens`, and `max_tokens` as its older name, 1 or more, the first counting when both are sent; `temperature` 0 to 2; `top_p` 0 to 1; `seed`; `stop`, a string or 1 to 4 strings; `reasoning_effort`; `stream`, `false` or `null`; `n`, 1 or `null`; and, for what they say when they ask for nothing that isn't done, `tools` and `functions` empty, `response_format` of type `text`, `logprobs` `false`, `modalities` `["text"]` and `audio` `null`.
- **Refused by name, 400 with its `param`,** because the answer would not hold what the program then reads, each in words that say what isn't done and what to send instead: `stream: true`; `n` other than 1; `tools` or `functions` that aren't empty; `response_format` of a type other than `text`; `logprobs: true`; `modalities` with anything but `text`; and `audio`.
- **Passed over, whatever it says:** every other member, known to OpenAI's API or not, such as `user`, `metadata`, `store`, `service_tier`, the penalties, `logit_bias` and `tool_choice`.
- **A message** has a `role` and a `content`. `system` and `developer` are instructions, `user` a question, `assistant` an earlier answer: passed on in the order sent, and nothing added, no instructions of Actio's own and no date. `content` is a string, or a list of parts of type `text`, whose texts are joined by a line break. Refused, with the place as `param`: any other part, an image, audio, a file or a refusal (`messages[i].content`); a role `tool`, `function` or any other (`messages[i].role`); an earlier answer's `tool_calls` that aren't empty, or its `function_call` (`messages[i].tool_calls`, `messages[i].function_call`); and a message without `content` (`messages[i].content`). A message's `name`, and any other member of it, is passed over.

**8. Reasoning.** `reasoning_effort` left out, `null` or `none` asks for none; any other level asks for some. The level is not passed on: a model is told what the models file has for on and for off, `thinking=True` or `False` where its status says it can reason, and nothing where it can't, each model of the chain by its own status, as `start_turn` does. What the model thought is the message's `reasoning`, a string beside `content`, left out of the JSON when it thought nothing: the member Groq's layer and the fake model answer with, and this repository's own client reads.

**9. The answer,** `openai_format.ChatCompletion`:

```json
{"id": "chatcmpl-<the request's id>", "object": "chat.completion", "created": 1795867200,
 "model": "standard",
 "choices": [{"index": 0,
              "message": {"role": "assistant", "content": "…"},
              "logprobs": null, "finish_reason": "stop"}],
 "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17,
           "prompt_tokens_details": {"cached_tokens": 0}}}
```

- **`created`** is the moment the request arrived (`Now`), in whole seconds.
- **`content`** is always a string: the model's words, and `""` when it wrote none.
- **`finish_reason`:** the model's `stop`, `length` and `content_filter` as they are; an answer that reached the end of the window (`context_window`) or its server's time (`time_limit`) is `length`, the one word of OpenAI's for an answer that was cut. Any other is `stop`. Written once, `openai_format.FINISH_REASONS`.
- **`usage`** says what was counted for the request, the numbers of its ledger's row: the provider's count where it gave one that can be right, otherwise Actio's guess, and zeros when nothing was counted. `total_tokens` is the two together.
- **No `refusal`, `system_fingerprint` or `service_tier`.**

**10. How it is asked: `actio.chat.relay`,** a module beside `answering` that knows nothing of HTTP or of OpenAI's form. `relay.relay` takes the `Asking`s, the asked model's name, the account, the request's id, `open_session`, `clock`, `usage`, `reserved`, `budgets`, `tokens` and a `Halt`, and returns `Relayed`: how the request ended, as a `turns.Ending`, when, what it cost, and the tokens counted.

- **A `Walk` of `Link`s as `answering.answer` builds them:** `asked_through(offered, budgets, tokens, clock)`, the model's own request, and its gate passed as the key's account, `gate.passing(account)`, without being told how many answers it waits behind. A wait at a gate says one line in the log, as a turn's does.
- **While it runs, the hold on its credits is renewed** (`usage.extend`), every `RENEWED_EVERY`, 15 s, for `HELD_FOR`, 60 s, as a turn's is with each beat.
- **It ends as a turn does, by the same rules, each written once and called from both:** `Answer`, `code_for`, `reason_for`, and `believed`, `used` and `Used`, made public in `answering` and told whose line the log's is, `turn <id>` word for word as before, or `request <id>`. Completed; cut at its server's time with something written, `completed` and `time_limit`, counted by guess; failed, which costs nothing; halted as `stopped`, its program having hung up, with what was written counted by guess; halted as `interrupted`, a shutdown, which costs nothing; and a cancellation from outside, `interrupted`.
- **It records under a shield, in that order:** `usage.record` in a transaction of its own, and its commit; then `settle`; then `counted` in a transaction of its own, which fails nothing. `release` when nothing was used. A ledger's row that can't be written: an error line, `release`, and `relay.NotRecordedError`, which the route answers 503 with the words of usage that can't be counted: an answer never leaves uncounted.
- **Its log lines are a turn's, by `request <id>`:** a model asked once more, failed and passed over, answered in another's place, still writing at its server's time, "the model failed (<kind>), and it is answered as <code>", and that its program hung up and its model was stopped. Never an error's text, never a word of the messages or the answer.
- **`answering.answer`, `answering._record`, `start_turn` and `titles._ask` are as they were.**

**11. It runs in the app's `TurnRunner`,** `runner.start(request_id, work, kind="request")`: `kind`, which defaults to `turn`, names the task (`request-<id>`) and the runner's line of the log when the work raises; a turn's names and lines are as they were. The route waits for the first of two: the outcome, or the program's hang-up, which a task of the route's own hears as `http.disconnect` from the request's `receive`.

- **A hang-up:** `await runner.stop(request_id)`, which halts it as `stopped` and waits until it is recorded. Nobody reads what the route then returns: an empty response, 499. uvicorn writes nothing to a connection that is gone, its access line included ("Measured").
- **A shutdown:** the runner halts it as `interrupted` after its grace, and the route answers 503, "This server is stopping, and the answer wasn't finished. Try again in a moment."
- **A mistake of Actio's own inside the work** is handed to the route, which raises it, once: one trace in the log, and no line of the runner's beside it.
- **The task that hears the hang-up is cancelled once the outcome is in,** and the route leaves no task behind, however it ends.

**12. A model that failed, as the route answers it,** by the code a turn's failure is stored under (`answering.code_for`), in one table in `actio.api.gateway` (`FAILED`), with a failed turn's words (`answering.EXPLANATIONS`) unless said:

| Code | Status | Beside the words |
|---|---|---|
| `model_unavailable` | 503 | |
| `model_missing` | 503 | |
| `model_too_slow` | 504 | |
| `answer_interrupted` | 502 | |
| `model_error` | 502 | |
| `model_refused` | 400 | |
| `context_overflow` | 400 | `code` `context_length_exceeded`, `param` `messages`, "These messages are too long for the model. Send fewer, or shorter ones." |

**13. The description.** The route is under `gateway`, with both ways to send a key as its security, its body, its 200, and each error it answers, described, as OpenAI's error: 400, 401, 403, 404, 429, 502, 503 and 504. `OpenAIError.param`'s description no longer says that it is always `null`.

**Tests:**

- **the route** (`apps/api/tests/test_gateway_api.py`), with scripted models (`lineup`) and a plain client: a whole answer, exactly, with the provider's count, its ledger's row under the request's id and noted as counted, and the account's usage in `GET /api/usage`; the messages passed on as sent, the list's parts joined, and `temperature`, `top_p`, `seed`, `stop` and both names of the longest answer; members passed over that change nothing, those taken for what they say among them; each member refused by name, and each refusal in a message, with its `param` and words, asking no model and leaving nothing held or counted; a body of the wrong form at each kind of place, the body itself, a member missing, an item of a list, a part of a content, a union's branch, a bound, a literal, and two and three mistakes at once, never with what was sent; the key before the body's form; `""`, a name on a provider's server, another case and a name nobody offers, 404, with nothing left behind; a model not ready, 503 without its status; reasoning on, off and left out, a model that can't reason told nothing and refusing a level, and the thought as `reasoning`; a stand-in named as the answer's `model`, the ledger's row the asked model's at its price, and each told about reasoning by its own status; the answer held to the model's own longest, to the request's and, near a usage limit, to what was held, a stand-in's too; a count that can't be right and no count, both by guess; an answer of nothing; each row of the failures' table, before the first word, costing nothing, and a failure after some words; an answer cut at its server's time; the three finish reasons; a refusal for now before a usage limit, with `Retry-After`, its code, no `x-should-retry` and nothing held, counted or taken from the budget; a request larger than the plan, `insufficient_quota` with `x-should-retry`, asking no model and taking nothing from its budget; a usage limit reached after a first request admitted with less room, with `Retry-After` and `x-should-retry`; Valkey away at the reserve; the ledger's row and its note committed before the settle, and the note taken away after it; a settle Valkey missed, the answer given and its note left; a row that can't be written, a 503 and the hold given back; no database connection checked out while the model writes; a commit that fails after the hold, which gives the hold back and asks no model; a hold renewed through three minutes at a gate, by the test's clock; a shutdown, a 503 that costs nothing, with no task left, and one whose request the runner had to cut off, answered all the same; a request cancelled from outside, by its task and by a scope around it, which gives its hold back and counts nothing; a request's tasks by their names while its model writes, and none after; what a request takes of its model's budget, a provider's wait that refuses the next request for now, and a breaker told of each try; a stand-in asked for no longer an answer than its own longest; what was read from the cache, and never more than was read; a mistake of Actio's own raised once, with no line of the runner's; and no line of the log, at any level, with a word of the messages or the answer. And with a small app: a body's refusal, 400 under `/v1/` and the 422 problem document beside it, and `param` said under `/v1/` alone;
- **what OpenAI's Python SDK makes of it** (`apps/api/tests/test_gateway_sdk.py`), in process, trying nothing twice: a `ChatCompletion` with the words, the reason, the usage and the model, and the thought as the message's `reasoning`; `BadRequestError` with its `param`; `NotFoundError`; `RateLimitError` for both 429s, each with its code; `InternalServerError`s, `APIStatusError`s, for the 5xx. And with the SDK's retries as it ships them, a usage limit's refusal sent once;
- **a program that hangs up** (`apps/api/tests/test_turns_live.py`), over a real connection to uvicorn, closed while the model is held, after some words and before any: the model's stream closed, the place at its gate given back, what was written counted by guess or nothing, and the hold given back;
- **the runner** (`apps/api/tests/test_turn_runner.py`): a request's task and its line of the log say `request`;
- **the description** (`apps/api/tests/test_api_description.py`): the route's errors described as OpenAI's, and no 422 claimed under `/v1/`;
- **end to end** (`apps/web/e2e/gateway.spec.ts`), with OpenAI's JavaScript SDK and an account of its own for each test: a whole answer of the fake's, with its usage, which the page's `GET /api/usage` for the same account shows used; a long answer that leaves the proxy compressed, read whole; `away` asked, and `model` saying `standard`; a model nobody offers; and `stream: true` refused with its `param`.

## Measured

On 2026-11-28, on the development machine, with FastAPI 0.162.0, uvicorn 0.54.0 and the pinned Caddy 2.11.9.

- **A hang-up reaches a route:** with the body read, `await request.receive()` returned `{"type": "http.disconnect"}` 1.00 s after a client that gave up at 1 s, directly at uvicorn and through the proxy alike. `SameOriginOnly` is a plain ASGI class, and doesn't wrap `receive`.
- **What uvicorn does with the response to a client that is gone,** read in its source (`httptools_impl`, `send`): it returns before the status line and before its access line. The 499 is written for nobody.
- **The framework's order:** without a key, a body of the wrong form is answered 401, the dependency first. A body that is no JSON is refused before the key is looked at, with the place `("body", 9)`, an offset; no body, a body that is no object, and a right body sent as `text/plain` have the place `("body",)`.
- **The least an answer is held for:** `Estimate.tokens` takes the smaller of the plans file's `min_answer_tokens` and the request's longest answer for the least, so a request that asks for fewer tokens than that is held as it asks.
- **What the Python SDK sends,** read at a transport that answers nothing real: `chat.completions.create` with a model and messages sends those two members and no other; its helper `chat.completions.parse` sends `stream: false` with them.
- **On the stack as `make up` runs it,** with the shipped config and its one model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, through the proxy, as an account put on `dev`, with a key made for the look and revoked after it:
    - the first answer took 4.1 s, the model being loaded, and the short ones after it 0.16 to 0.74 s, each a `chat.completion` with the four counts of its `usage`: 25 tokens read and 4 written for a question of eleven words, 21 of the 25 from the server's cache when it was asked again;
    - with `reasoning_effort` `low`, the answer was "yes" with the model's thought as its `reasoning`, 318 tokens written in all, in 8.4 s, and it left the proxy compressed; with `none`, "Yes", 2 tokens, and no `reasoning`;
    - `max_completion_tokens` 5, and `max_tokens` 5, each cut the answer at 5 tokens, with `finish_reason` `length`;
    - each refusal was as decided: a stream, tools, an answer in JSON's form, a role `tool`, and a part that is an image, each a 400 with its `param`; a body with a number for a message's content and a temperature of 9, "`messages[0].content`: Input should be a string, or a list of parts. One more thing is wrong in it too.", without the number that was sent; no `messages`; a body that is no JSON, and none at all, with `param` `null`; a model nobody offers and no name, 404; no key, and a key no row has, 401;
    - **a program that hung up** 2 s into a long answer: the log said so in one line, by the request's id, and nothing else; its row of the ledger counted 29 tokens read and 83 written, by guess; nothing was left held; a short question asked right after was answered in 0.22 s; and the server wrote no access line for it;
    - the Python SDK, with its retries as it ships them, read an answer as a `ChatCompletion` and the thought as the message's `reasoning`, and each refusal as its `BadRequestError` or `NotFoundError`, with its `param` or its `code`;
    - eleven rows of the ledger, for the ten answers and the request that was hung up on, none of them left noted as not counted.
- **On the end-to-end stack,** with the fake model:
    - a chat completion took 8.3 to 8.8 ms at the median and 10.1 to 11.5 ms at the 95th percentile, over 200 requests on one connection, twice; `GET /v1/models` beside it, 2.9 ms and 4.2 to 4.5 ms. What the route adds to recognizing its key, the status, the hold, the fake's answer, the ledger's row, the settle and its note, is between 5 and 6 ms;
    - **the SDKs' retries as they ship,** at the model with a budget of one request a minute, right after that request was taken: the Python SDK was answered 429 with `Retry-After: 60`, waited 60.0 s and was answered 200, in one call; the JavaScript SDK, 429 with `Retry-After: 52`, 52.1 s, and 200.
- **Mistakes were planted,** one at a time, in a scratch copy of the tree: 101 in the relay, the route, the format, the handlers and the runner, against the API's tests.
    - Of the first 97, 90 failed a test at once. One of the other seven was caught by a test of another file than the ones run for it. Six were gaps, each closed by a test: nothing held that a request counts in its model's budget, tells its breaker and notes its provider's wait; that a stand-in is asked for no longer an answer than its own longest; that a request cancelled from outside, and not by its `Halt`, gives its hold back; that no more is said to be read from the cache than was read, nor that anything is; that the task which listens for a hang-up ends with the wait for an answer; and that a request's tasks run under its own names, where every test had only looked for none left.
    - Four more were planted for those tests, and two of them failed nothing at first: a request that the runner cuts off at a shutdown must still have its route answered. The test written for it passed for another reason, a model's stream that closes at once under a halt, and was rewritten with a hold that can't be given back.
    - A commit that fails after the credits are held left them held until they ran out: found by reading and by the review, before any planting, and fixed with a test.

## Consequences

- **Easier:**
    - a program written for OpenAI's API, with an SDK of OpenAI's or one like them, asks this installation's models with a key its owner made, and reads the answer, its usage and each refusal as it reads OpenAI's own;
    - the chain's rules hold for a program as for a person, and its credits come out of the same allowance, read in `GET /api/usage`;
    - a shutdown, and a program that hangs up, end a request as they end a turn, and nothing is left held or uncounted.
- **Harder:**
    - **two places follow a model's answer to its end,** `answering.answer` for a turn, with its row, its stream and its beat, and `relay.relay` for a request, with neither: a change to how an answer ends is made in both, and the rules they share are written once in `answering`;
    - **a request's models are chosen by a third caller of the same eight lines,** the look, the provider's own wait, the breakers, the one rule and what the log says of them, beside `start_turn` and `titles._ask`: a change to that order is made in three places;
    - **two forms of a body's refusal,** chosen by the path.
- **What it leaves:**
    - **no stream:** `stream: true` is refused until the next step;
    - **no tools:** `tools`, `functions`, an earlier answer's calls and a tool's result are refused;
    - **no JSON mode:** `response_format` of any type but `text` is refused;
    - **no limit of the gateway's own,** neither a pace for a key nor answers at once: a key's account is bounded by its usage limits and the providers' budgets, and the chat's rate limit on turns and the plan's answers at once aren't asked;
    - **no record of which key asked:** the ledger's row names the account, and a request that failed leaves nothing;
    - **the level of reasoning isn't passed on:** a model is told to reason or not;
    - **a long refusal for now is tried again by the JavaScript SDK:** twice more, within seconds, when its `Retry-After` is over a minute, and refused each time;
    - **one thing wrong in a body is named:** the others are counted;
    - **a usage warning, 75 % or 90 % of a window, isn't said:** the answer has no place for it, and the page says it when it next reads the usage.
- **How to reverse it:** take out the route in `actio.api.gateway`, with its table, `actio.chat.relay`, the chat completion's half of `actio.api.openai_format`, the gateway's branch of `invalid_request` in `actio.api.problems` and `Problem`'s `param`, `CODES`' 429, and `TurnRunner.start`'s `kind`; put `believed`, `used` and `Used` back as private names of `answering`; take out the tests named above, and the changes to `test_api_description.py`; then `make openapi`. The ledger's rows of requests stay, as any row does.

## Revisions

### 2026-11-28: a chat completion can be streamed, and "never uncounted" is a whole answer's

`POST /v1/chat/completions` with `stream: true` answers as OpenAI's API streams a chat completion, from its model's first piece on ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md)). What this decision left as "no stream" is that one's, and three things of it change with it:

- **`stream: true` is no longer refused by name:** it is taken, with `stream_options`: what that says is passed over when `stream` isn't `true`, and its form is checked either way, so that one of the wrong form is now a 400 for a whole answer too. The 400's description no longer names a stream as its example, and `refused` no longer looks at `stream`. Everything else of decision 7 stands, and so does everything before a model is asked: its order, its refusals and what they leave.
- **"An answer never leaves uncounted" holds for a whole answer alone** (decision 10). A streamed answer's pieces leave as they are written, and its row of the ledger is written once its model has ended: a row that can't be written then is the stream's last event, an error with the words of usage that can't be counted, and its pieces had left already. The hold is given back, as ever.
- **The relay hands each piece on,** to a function it is given and calls without waiting, which a whole answer doesn't give it: for one, `relay.relay` does what it did, line for line. Its record, its log and the hang-up of a program that waits for a whole answer are as they were.

"No stream", under "What it leaves", no longer holds. **Tests:** those named in ADR 0036.

### 2026-11-28: a program's tools are taken, and `tool_choice` with them

A chat completion's model may call the tools its program offers, and the program sends each result back in its next request ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md)). What this decision left as "no tools" is that one's, and four things of it change with it:

- **Decision 7, what the request may hold:** `tools`, a message of role `tool` with its `tool_call_id`, and an earlier answer's `tool_calls` are taken, each of its form, and an earlier answer with calls needs no `content`. `tool_choice` and `parallel_tool_calls` are no longer among the members passed over: they are taken, and their form is checked. Still refused by name, in words that say what to send instead: `functions`, an earlier answer's `function_call` and the role `function`; and a tool of another type than `function`, two tools of one name, a call required that no tool of the request can be, and a tool's result that answers no call before it are new refusals, each leaving nothing behind.
- **Decision 3, the order:** one more refusal, right after reasoning asked of a model that can't: tools offered to a model none of whose ready chain can call any, 400 with `param` `tools`. The guess at the prompt counts the tools shown to the model.
- **Decision 9, the answer:** its message holds the model's calls, as `tool_calls`, left out when it holds none, and `finish_reason` may be `tool_calls`. A whole answer without a call is byte for byte as before.
- **Decision 12, a model that failed:** `FAILED` gains `tool_not_called`, 502 with `param` `tool_choice`, for an answer that doesn't hold the call its request requires.

Everything else is as it was: the record, the credits, the runner, the hang-up and the shutdown, and a turn, which offers no tools. "No tools", under "What it leaves", no longer holds. **Tests:** those named in ADR 0037.

### 2026-11-29: a key's pace, before the model's chain

"No limit of the gateway's own", under "What it leaves", no longer holds for a key's pace ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)); answers at once for a key are still to come. Decision 3's order has one step more, between the model by its name (2) and `catalog.chain_as_known` (3): the key's pace, `limits.chat_completion(key)`, which takes a token of the key's own bucket when the plan of its account states `key_requests_a_minute`, and refuses a request past it, 429, `code` `rate_limit_exceeded`, with `Retry-After`. So "each refusal leaving nothing behind" holds but for that token, which every request past the model's name takes, however it ends. The chat's rate limit on turns and the plan's `answers_at_once` are still not passed. **Tests:** those named in ADR 0039.

### 2026-11-29: what a key has under way at once, after its pace

"No limit of the gateway's own … nor answers at once", under "What it leaves", and "answers at once for a key are still to come", in the revision above, no longer hold where the plan of the key's account says how many chat completions one key may have under way at once, `key_answers_at_once` ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). Decision 3's order has one step more, right after the key's pace and before `catalog.chain_as_known`: the request's id is made there, and it takes a place among its key's under way, a lease in Valkey by that id, and past the number is refused, 429, `code` `rate_limit_exceeded`, with no `Retry-After`. A request refused later gives its place back before its refusal leaves, and one that runs gives it back once it is recorded, before its answer leaves: so "each refusal leaving nothing behind" still holds but for the pace's token. The plan's `answers_at_once`, for turns, is still not asked. **Tests:** those named in ADR 0040.

### 2026-11-29: the ledger's row names the key that asked, and the log says it

"No record of which key asked", under "What it leaves", is done ([ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md)): a request's row of the ledger names the API key that asked, by its id, which the reservation carries (`UsageLimits.reserve`'s `key_id`), and what it cost is added to that key's own sums, in the transaction that writes the row (decision 10's record), so that a sum that can't be written is a row that can't be written. The log says which key a request was asked with, in one line at `info`, once the request is past its key's own limits: a request that fails, and leaves no row, is named there too. The API's process writes that line in the containers since its role was given the log that takes Actio's own records ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md), revision "the API's own records are written in either role"). Decision 1 stands otherwise: no table of requests, and nothing of the messages or the answer is kept. **Tests:** those named in ADR 0041.

### 2026-11-30: an answer its sender can make fail is counted

Decision 10's "failed, which costs nothing", and the options' "a request failed, which costs nothing and leaves no row", no longer hold for two failures, the ones whoever sends the request can bring about: a call of a tool required and not made, and an answer its model's server refused for its use of tools ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "an answer its sender can make fail is counted"). What the model wrote for such a request is counted as the same answer would have been had it been given, by its server's count or by guess, through the one rule, `used`, told so by the relay; its row is written to the ledger, and one that wrote nothing still leaves none. The route's 502 is as it was, with one more sentence that says the request was counted, and `x-should-retry: false`. Every other failure, and a shutdown, costs nothing and leaves no row, as decided here. **Tests:** those named in ADR 0037's revision.

### 2026-11-30: a long refusal for now says not to try it again

Decision 4, "`x-should-retry: false` goes with the usage limit's 429 alone", no longer holds for a refusal for now whose wait is longer than two minutes: it carries `x-should-retry: false` beside its `Retry-After`, which both SDKs obey. One of 120 s or less is as it was. The number is the larger of the two SDKs' own (`gateway.SDKS_WAIT_AT_MOST_S`), read in their sources on 2026-11-30: the Python SDK 3.46.0 waits out a `Retry-After` of up to its `MAX_RETRY_AFTER_DELAY`, 120 s, and doesn't try a longer one again; the JavaScript SDK 7.65.0 waits out one of up to 60 s, and tries a longer one twice more after its own short pauses. At 60, a program of the Python SDK's would no longer wait out a refusal of 61 to 120 s, and have it answered.

"A long refusal for now is tried again by the JavaScript SDK", under "What it leaves", now holds between 61 and 120 s alone: there it still tries twice more, within seconds, and is refused each time. It was left as the con of the option chosen, which weighed it: each such try costs one look at the budgets, and no model is asked. It is done in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed. **Tests:** in `test_gateway_api.py`, a refusal of exactly 120 s without the header and one of 121 s with it, beside the one of a short refusal, which has none; and in `test_gateway_sdk.py`, the number held to the installed Python SDK's own, so that an upgrade that moves it fails there.

### 2026-12-03: a turn has one code that the gateway doesn't answer by

Decision 12's "by the code a turn's failure is stored under (`answering.code_for`)" no longer says all of it: a turn whose model called a tool is stored as `tool_not_offered`, a code the turn decides itself, and `code_for` never gives it ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a turn whose model called a tool says so, and is counted"). The gateway answers by `code_for`, as decided here, and nothing it answers changed: a provider's refusal of an answer for its use of tools, and a call by a model that was offered no tools, are `model_error` there as before.

### 2026-12-03: a call by a model that was offered no tools is counted

The revision of 2026-11-30's "no longer hold for two failures", of decision 10's "failed, which costs nothing", is three failures now: a call of a tool by a model that was offered none is counted for what its model wrote too, by guess, the call by its guess, and is still `model_error`, the 502 "The model's server failed.", with the sentence that it was counted and `x-should-retry: false` ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "at the gateway too, a call by a model that was offered no tools is counted"). Every other failure, and a shutdown, costs nothing and leaves no row, as decided here.

### 2026-12-03: a refusal for now says "this model"

Step 6's words of a refusal for now, "No model can take this request right now: this installation has reached the limits of its models' providers. Try again in …", are now "This model can't take this request right now: this installation has reached a limit of its models' providers. Try again in …": the refusal is of the model the request names and those that stand in for it, and another model on offer may answer at once ([ADR 0021](0021-usage-limits-in-the-page.md), revision "a refusal for now names the model asked"). Its status, headers and `code` are as they were.

### 2026-12-04: the route's body is shared with a message's

`POST /v1/messages` answers in Anthropic's form, asked as a chat completion is ([ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md)). Decision 3's order, from the model's name to the outcome or the hang-up, is no longer the chat completion's route's own: it is one body, `_ask` in `actio.api.gateway`, which both routes call, each with what its form read of the request in neutral terms (`_Wanted`) and the few words of its form that a refusal on the way says (`_Said`), and each answers what came of it in its own form. "A request's models are chosen by a third caller of the same eight lines", under "Harder", stays three callers: the two routes are one. A chat completion answers byte for byte as before, its recorded files unchanged. **Tests:** those named in ADR 0044; every test of a chat completion passes unchanged.

### 2026-12-06: a model is sent a request's instructions as one, before the conversation

Decision 7's "passed on in the order sent, and nothing added", of a message, holds of the neutral messages the request is read into, and no longer of what a model's server is sent: the model clients send a request's instructions, its `system` and `developer` messages wherever they stand, as one message of the role `system`, first, in their order with a blank line between, and every other message after it in its order ([ADR 0047](0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)). Measured on 2026-12-06, the Gemini API's layer read the last of several such messages alone, whichever of the two roles each had, and all of them joined. Nothing is added still, and nothing of the route changed: a request with one such message, first, is sent as before. The description of the request's `messages` says it. **Tests:** those named in ADR 0047.

### 2026-12-06: every answer says its account's windows, and what it cost

"A usage warning, 75 % or 90 % of a window, isn't said: the answer has no place for it", under "What it leaves", is answered otherwise than by a warning: every answer from the hold on its account's credits on says each window of the account's plan as it stands when its headers are written, its limit, what is left of it and when it starts over, in headers of Actio's own, and what its request was counted for where it had ended with its record, `x-usage-cost` ([ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)). A program reads how full a window is from any answer. No header says that a share was passed, and the page says it when it next reads the usage, as before. The route's text said "`GET /api/usage` says how much is left", which takes a session: it says now that the answer says it. **Tests:** those named in ADR 0049.

### 2026-12-06: the request's id is made as it comes in, and every answer says it

"The request's id is made there", right after the key's pace, in the revision of 2026-11-29 on what a key has under way at once, no longer holds: every request under `/v1/` is named by its id as it comes in, before any route, and the route's shared body is given it, by which the place is taken as before ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). It is the id this record's lines of the log, the ledger's row and the answer's `id` were by already, and every answer now says it in `x-request-id`, a refusal before the key's pace too. The order of decision 3 is otherwise as it was. **Tests:** those named in ADR 0050.

### 2026-12-07: Aider, Continue and Cline were run through the gateway, and Codex speaks another API

**Why now:** the gateway's chat completions were built against OpenAI's SDKs ("Context", and [ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md) to [ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md) after it). No coding agent that speaks OpenAI's API had been run on them, where Claude Code had been run through the gateway's messages' paths ([ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md), revision "Claude Code was run through the gateway").

**What was seen,** on 2026-12-07 between 06:42 and 07:15 UTC, on macOS, on an M1 Pro with 16 GB, the local model on Ollama 0.40, against the stack of the tree as it stood: through a server that stood between the agent and the gateway and wrote down each request and its answer, and then each recipe's lines as written, straight at the stack. The task: a folder whose `calc.py` has an `add` that subtracts, to be fixed, and for Continue and Cline the fix run and its output told. The cloud example is `config/examples/free-cloud`, on a free account of each provider.

- **Aider 0.86.2** asks `POST /v1/chat/completions` alone, and offers the model no tools: the model writes the file's new text in its answer, the whole file again ("whole edit format", by Aider's own word), and Aider edits the file and commits. A task is two requests: the edit, streamed, with `temperature` 0 and ten messages, its instructions and its own examples among them; and the commit's message, whole, with `temperature` 0. The task was done three times of three on the shipped model, in 6.1 to 10.0 s, twice on `gemini-lite` and twice on `groq-small`, in 5.4 to 9.0 s. Aider doesn't know a model of the models file by its name, and warns at each start; with `--yes-always`, which answers its own questions with yes, it then opened its documentation's page on such warnings, and the address of its release notes. Told the model's sizes in `.aider.model.metadata.json`, it gave no warning.
- **Continue's CLI 1.5.47** (`cn`) asks `POST /v1/chat/completions` alone, with the model's tools as functions, streamed and with `stream_options.include_usage`, and needed no account of Continue's. Its file named the key as `${{ secrets.ACTIO_API_KEY }}`, which it read from the environment. In print mode it offered eleven tools with `--allow Edit --allow Write`, and nine without, when the model edited the file with `sed` through `Bash`. An earlier answer came back with its call, `content` `""` when it had no words, and a result as a message of the role `tool`; on `gemini-lite` each earlier call came back with the thought's signature the gateway's answer had carried beside it. A typed session's title is one more request, whole, with `max_tokens` 16. The task was done three times of three on the shipped model, in 12.8 to 13.6 s, twice on `gemini-lite`, in 4.4 and 4.5 s, and once on `groq-small`, in 19.9 s.
- **Cline's CLI 3.0.76** (`cline`) asks `POST /v1/chat/completions` alone, with four tools as functions, `tool_choice` `"auto"`, streamed and with `stream_options.include_usage`, its instructions, the prompt and a second `user` message of its own. It is set up by its own `cline auth`, and ran a task given on the command line without a question, as its help says it does. An earlier answer came back with `content` `null` and its call, without the signature each of the gateway's answers on `gemini-lite` had carried beside the call. With `--thinking medium` every request carried `reasoning_effort: "medium"`, and each earlier answer its thought as `reasoning_content`: each was answered. The task was done three times of three on the shipped model, in 16.7 to 20.3 s, twice on `gemini-lite`, in 4.6 and 5.6 s, and once on `groq-small`, in 86.6 s.
- **Codex 0.144.5** ended at once when its provider said `wire_api = "chat"`, which its configuration no longer takes; with `"responses"`, `codex exec` sent `POST /v1/responses` alone, 47 kB, streamed, with `instructions` of 20,751 characters, an `input` of three messages, and ten tools, eight of them functions named at their top level, one of type `namespace` and one `web_search`. The gateway answered the 404 of any path it doesn't have, `{"error":{"message":"Not Found","type":"invalid_request_error","param":null,"code":null}}`; Codex sent it six times in 6.2 s, and ended.
- **A file of 1,200 lines,** with the shipped model, whose window is 8,192 tokens: Aider's answer ended at the window, `finish_reason` `length`, after about 366 tokens, and Aider applied nothing; asked to read it, Continue's fourth request, 27.5 kB, and Cline's second, 42.5 kB, were each the 400 of a request too long for the model, which each showed and ended with, Cline after trying once more.
- **A name nobody offers** was the 404, whose words each of the three showed: "No model is called that. GET /v1/models lists them."
- **The providers' limits:** on `groq-small`, whose budget in the example is 8,000 tokens a minute, two of Continue's requests and each of Cline's four were refused for now, 429 with `Retry-After` from 2 to 24 s, and each agent waited and sent the request again. A run of Aider's on `gemini-lite`, right after two other agents' tasks, reached the account's 15 requests a minute at the Gemini API: the Gemini API refused the request for the commit's message, which the gateway answered 503, and the same request sent again 429, with a wait of about 26 s by the gateway's log, which Aider waited out. In one more of Cline's runs the Gemini API was too busy for the first request, which the gateway answered 503, and Cline sent it again by itself.
- **Every answer was counted** against the usage limits of the key's account: one key's 140 counted requests, to three models, came to 51,268 credits. No request of the three agents was refused for its form.

**Decided:**

1. **Nothing of the gateway changes for the three.** What each sends was taken as it stood: text, the program's tools as functions, its calls and their results, `tool_choice` `"auto"`, `stream_options`, `temperature`, `max_tokens`, `reasoning_effort`, an earlier answer with an empty `content` or none beside its calls. What it doesn't read, it passes over: an earlier answer's `reasoning_content` among it. Each agent's task was done on every model it was run on.
2. **A thought sent back is passed over, as before.** Cline sends each earlier answer's thought back as `reasoning_content`, a member the request's reading doesn't know, which it passes over as it passes over an earlier answer's `reasoning`, the member OpenAI's Python SDK sends one back in ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), decision 5). A model is sent what an earlier answer wrote and called, never what it thought: `openai_format.messages_of` gives an earlier answer its words and its calls alone, as a message's reading passes over an earlier answer's `thinking` blocks ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)). The neutral message has a member for a thought, `Assistant.reasoning`, which nothing of the gateway's fills: the Ollama client would send it back as `thinking`, and the OpenAI-compatible client sends none, OpenAI's form having no agreed member for it. Cline's requests with `--thinking medium` were each answered so.
3. **The Responses API is not answered here, and Codex has no recipe.** Codex 0.144.5 refuses `wire_api = "chat"` when it reads its configuration, and sends `POST /v1/responses` alone, which is the 404 of any path the gateway doesn't have. The Responses API is a third form: its own request (`instructions`, `input`, tools named at their top level, kinds of tool that aren't functions), its own stream of events. It is a feature of its own, a later step; nothing here pretends to it, and a request to it is refused as any unknown path is.
4. **The recipes' own choices:** Aider is given `--no-show-model-warnings`, because it doesn't know a model of the models file by its name, warns at each start, and with `--yes-always` then opens its documentation's page; telling it the model's sizes in `.aider.model.metadata.json` is offered beside, since with the file it didn't warn, and named the sizes when a file was too large. Continue's key is named in its file as `${{ secrets.ACTIO_API_KEY }}` and given in the environment, so that the file holds no key. Cline is set up by its own `cline auth`, which keeps the key in its own folder.

**Recorded:** the recipes, each with what doesn't work, and what was seen of Codex, in [Coding agents](../guides/coding-agents.md#aider): the sections "Aider", "Continue", "Cline" and "Codex". And ten of the requests, tidied, in `apps/api/tests/fixtures/gateway/coding_agents/`: two of Aider's, four of Continue's, three of Cline's and Codex's first, each with a sentence that says what it is, the agent and its version, its method, its path and its query, those of the headers `accept`, `user-agent` and `originator` it sent, and no credential. In its body every message of the role `system`, and of the role `developer` among Codex's `input`, every message of Aider's, every `instructions`, every `description` and every thought sent back (`reasoning_content`) is replaced by `<N characters>`, whatever its length, and so is every other string over 60 characters, so that no text of an agent's prompts is in the repository; the machine's paths are `/work` and `/home/someone`; the ids of an installation and of a session a stand-in UUID; each thought's signature a stand-in of its own, numbered in its request's order; and a call's `arguments` were tidied inside and written as compact JSON again.

**What it leaves:**

- **Codex doesn't run through the gateway** until it answers the Responses API;
- **a program that asks in a loop meets a free provider's limits within one task:** with the cloud example's Groq model, 8,000 tokens a minute, each of Cline's requests waited 9 to 24 s, and three tasks back to back reached the Gemini API's 15 requests a minute;
- **at a provider's own refusal for its limit, the request under way is answered 503 once,** before the gateway's refusal for now says the wait: seen once, with Aider, which sent it again by itself;
- **Cline sends each earlier call back without what the answer gave beside it,** so a model whose server signs its calls is sent the stand-in, as with Claude Code's betas off;
- **Aider had the model write the whole file again,** its "whole edit format", so with the shipped model a file has to fit the model's window beside the question, and to be written again within the model's longest answer: a file of 1,200 lines was not edited;
- **the recorded requests are one version's of each agent,** made by hand with tools kept outside the repository;
- **not tried:** Cline's interactive interface (`cline -i`), a typed session of any of the three on the cloud example, a long session in which an agent summarizes its own conversation, images, and another operating system.

**Not measured:** how the models do on tasks beyond the one above, which is the coding-agent eval's, a later step.

**Tests:** `apps/api/tests/test_gateway_coding_agents.py` sends each recorded request to the app in process as it was sent: the nine chat completions answered by the model each names, streamed or whole as each asks, a stream that asked for its usage ending with it and Aider's with none, and each model held to what it was asked with: Aider's ten messages in their roles and order, with `temperature` 0; Continue's eleven tools in their order, the three calls of its last request on the shipped model and their results, its four calls on a model that is sent signatures each with the signature the file gives it, each its own, and its title asked for 16 tokens at the most; Cline's four tools with no call required, its four calls on a model that is sent signatures with none, and its thoughts sent back passed over, on a model asked to reason; and Cline's request with `reasoning_effort` refused for a model that can't reason, in the code's own words, and answered without it. Codex's request to `/v1/responses` is the 404, asking no model, holding nothing and taking nothing of the key's pace. And it holds the folder to the ten files it reads, each to the agent and the version a table names, none with a string over 160 characters in its body, a path of the machine it was recorded on, or a header that carries a credential, and every text of an agent's own a stand-in whatever its length: a message of the role `system` or `developer`, a message of Aider's, a `description`, `instructions`, and a thought sent back.
