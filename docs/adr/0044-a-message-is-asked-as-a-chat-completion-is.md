# 0044. A message is asked as a chat completion is, by one body, and counted with the key's chat completions

- **Status:** accepted
- **Date:** 2026-12-04

## Context

The developer gateway answers on `/v1/messages` and every path below it in the form Anthropic's Messages API has, and counts a request's tokens there ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)), but `POST /v1/messages` itself was the framework's 404: a program written for Anthropic's API, Anthropic's own SDKs and the coding agents built on them among them, could count and could not ask. This decision is the second of the four steps that give the gateway that form: a whole message, text alone. A message streamed, and tools, are the next two, each with its record.

What the choice had to fit:

- **A chat completion is asked already** ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)), in `start_turn`'s order: the model by its name, the key's pace ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)), the request's id and its place among what its key has under way ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)), the line that names the key ([ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md)), the chain by what is known of it, the room, the budgets, a provider's own wait, the breakers and the one rule, the credits held, the runner, and the wait for the outcome or the hang-up: 150 lines of the route's body, comments among them, from the model's name to that wait. A message asks the same models for the same thing.
- **The relay knows no form:** `actio.chat.relay` follows a model's answer and records what it cost, and the route makes the answer of it. The answer's parts are a thought's and the words', in the order written (`Ending.parts`); its row of the ledger says the tokens (`Relayed.counted`).
- **Anthropic's message on the wire,** read in the types of the SDKs this repository has, the Python SDK `anthropic` 2.17.0 and the JavaScript SDK `@anthropic-ai/sdk` 1.16.0: `id`, `type` (`message`), `role` (`assistant`), `model`, `content`, a list of blocks, of which `{"type": "text", "text"}` and `{"type": "thinking", "thinking", "signature"}`, the signature required by both SDKs' types; `stop_reason`, one of `end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal` and `model_context_window_exceeded`; `stop_sequence`, the one that ended the answer or `null`; and `usage`, whose `input_tokens` leaves out what was read from the cache: "Total input tokens in a request is the summation of `input_tokens`, `cache_creation_input_tokens`, and `cache_read_input_tokens`" (`anthropic/types/message.py`).
- **Anthropic's request:** `max_tokens` required by its API, `stop_sequences`, `temperature` from 0 to 1, `top_p`, `thinking` of type `enabled`, `adaptive`, `between_tools` or `disabled`, `stream`, `tools`, `output_config` with its `format` and `effort`, and many members an installation has no use for.
- **Both SDKs wait out any `Retry-After` by themselves,** with no bound of their own: the Python SDK up to 4,294,967 s (`_base_client.py`, `_calculate_retry_timeout`), the JavaScript SDK up to 2^31−1 ms (`client.js`, `retryRequest`). Both obey `x-should-retry: false`. Each refuses, before it sends anything, a whole answer it reckons would take over ten minutes: from 21,334 tokens of `max_tokens` up.
- **No model's server says which stop sequence ended its answer:** the model clients read a finish reason, `stop` for either.
- **One person maintains it:** no new dependency, setting or migration.

## Options considered

**How the route is asked** (decision 1):

1. **A route of its own, the chat completion's order copied.**
    - Con: two copies of those lines, which every later change to how a request is asked has to make twice, and which would drift: a third caller of the eight lines that choose the models, beside `start_turn` and `titles._ask`, was named as a cost already (ADR 0035, "Harder").
2. **The chat completion's route called with a request translated into OpenAI's form.**
    - Con: the members of one form would stand for the other's, `reasoning_effort` for `thinking`, and each refusal on the way would name the wrong member, in the wrong words.
3. **One body, from the model's name to the outcome, which each route calls with what its form read, in neutral terms.** Chosen.
    - Pro: the order is written once, and each route says only what its form has: what it reads of a request, the few words of its refusals that name a member of its form, and how it answers what came of it.
    - Con: the body takes the route's dependencies, a dozen of them, as arguments.

**What a message counts against** (decision 2):

1. **A bucket and a set of its own.**
    - Con: a key would have its plan's numbers twice, once for each form: a program that speaks both could ask twice as often and have twice as many under way as its plan says.
2. **The chat completion's bucket and set.** Chosen.
    - Pro: a key has its plan's numbers once, whichever form it speaks.
    - Con: the bucket's and the set's name, `completions-key`, now counts messages too.

**`stop_sequence`** (decision 4):

1. **Find which sequence ended the answer,** by looking for each at the answer's end.
    - Con: a sequence is never in the answer, so the words before it tell nothing; and an answer that ended by itself would be taken for one that stopped at a sequence.
2. **Always `null`, and `end_turn` for an answer that stopped at one.** Chosen.
    - Pro: says nothing that isn't known.
    - Con: a program that tells the two apart by `stop_reason` reads `end_turn` for both.

**What a thought's block carries** (decision 4):

1. **The thought as a text block,** or left out.
    - Con: a program reading the answer would take the thought for the words, or lose it, where a chat completion gives it as `reasoning`.
2. **A block of type `thinking`, with `signature` empty.** Chosen.
    - Pro: both SDKs read it as their `ThinkingBlock`, whose `signature` their types require; Actio has none to give, and a thought sent back is passed over, whatever it holds.
    - Con: the SDKs' own documentation of the member says it verifies a thought sent back to Anthropic's API; an empty one verifies nothing, and a program that hands this answer on to another server than this one may be refused there.

**An answer cut at its server's time** (decision 4):

1. **`end_turn`.**
    - Con: the answer was cut, and reads as if it had finished.
2. **`max_tokens`.** Chosen.
    - Pro: Anthropic's word for an answer that reached the most it could be; the time was the limit it reached, as a chat completion says `length` for it.

## Decision

**`POST /v1/messages` answers a program's messages with one whole message, in the form Anthropic's Messages API has, asked by the very body a chat completion is asked by, in its order, with its limits, its relay and its ledger, and counted with the key's chat completions.**

**1. One body for both routes.** `_ask` in `actio.api.gateway` does everything from the model's name to the outcome: the 404; the key's pace; the request's id and its place; the line that names the key; `chain_as_known` and none ready; reasoning asked of a model that can't; tools a model can't call; the guesses; the look, `with_own_waits`, `failing` and `asked_with`, and the refusal for now; the hold and the commit; what the log says of how the models were asked; the models' requests; `runner.start`; the `try` that gives the place back before the runner has the work; and the wait for the outcome, the first piece of a stream, or the hang-up. Each route gives it what its form read of the request, in neutral terms (`_Wanted`: the model's name, the neutral messages, the tools, whether to reason, the most tokens, temperature, top_p, seed, stop, the call required, one call at most, whether it streams), and the words of its form (`_Said`: what a request is called, and the refusal of reasoning). It returns what came of it (`_Asked`): the request's id, its outcome, its pieces, and whether its program hung up. Each route answers that in its form: a chat completion whole or as its stream, by `_stream`, which a second form's stream can stand beside without the order changing; a message whole. A chat completion answers byte for byte as before.

**2. A message counts with its key's chat completions:** one bucket of the key's pace and one set of its places under way, both `completions-key` by the key's id, so that a key gets its plan's numbers once, whichever form it speaks. The usage limits, the budgets, the ledger's row naming the key, and the key's sums are a chat completion's. Only the words differ, by the form's noun (`rate_limits.Noun`):

- the pace: `This key asks faster than the plan of its account, "Developer", allows: 60 messages a minute. Try again in 1 second.` (`1 message` for one);
- at once: `This key asks for more messages at once than the plan of its account, "Developer", allows: 4. Wait for one to finish.` (`Wait for it to finish.` for one).

**3. The request,** `anthropic_format.AnthropicCreateMessageRequest`, a `Body`, which shares its reading of `model`, `messages` and `system` with the count's request (`AnthropicRequest`), read by the same `refused` and `messages_of`:

| Member | What it is here |
|---|---|
| `model`, `messages`, `system` | as the count's (ADR 0043, decision 6): text alone, the roles `user` and `assistant` |
| `max_tokens` | optional, from 1: the most tokens of the answer, its thought included, never more than the model's longest, nor than was held. Anthropic's API requires it; here a request without it is taken |
| `stop_sequences` | at most 4 strings; empty or left out, none |
| `temperature`, `top_p` | each from 0 to 1, passed on |
| `thinking` | `{"type": …}`, one of `enabled`, `adaptive`, `between_tools` and `disabled`: `disabled`, or left out, asks no reasoning, any other asks it, each model by its own status. `budget_tokens`, `display` and any other member are passed over |
| `stream` | `true` refused by name: "`stream`: An answer isn't streamed here: leave `stream` out, or send false." |
| `tools` | refused unless empty: "`tools`: A model isn't offered tools at `/v1/messages`: leave `tools` out, or send it empty. `POST /v1/chat/completions` takes them." |
| `output_config` | an object, whose `format` that isn't `null` is refused by name: "`output_config.format`: An answer is written as text here, never in JSON's form: leave `output_config.format` out." Its `effort`, and anything else, passed over |
| every other member | passed over, whatever it says: `tool_choice`, `top_k`, `metadata`, `service_tier`, `container`, `cache_control`, `diagnostics`, `inference_geo`, `speed`, `mcp_servers`, `context_management`; and the headers `anthropic-version` and `anthropic-beta`, and a query such as `?beta=true` |

The request's own members are refused first, `stream`, `tools`, then `output_config.format`, then a block of `system`, then the messages', as the count's. Reasoning asked of a model that can't, the first ready one's to say, is the 400 "`thinking`: This model can't reason before it answers: leave `thinking` out, or send its type as "disabled"."

**4. The answer,** `anthropic_format.AnthropicMessageResponse`:

```json
{"id": "msg_<the request's id>", "type": "message", "role": "assistant",
 "model": "standard",
 "content": [{"type": "thinking", "thinking": "…", "signature": ""},
             {"type": "text", "text": "…"}],
 "stop_reason": "end_turn", "stop_sequence": null,
 "usage": {"input_tokens": 12, "output_tokens": 34,
           "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}
```

- **`content`:** a block for each part of the answer, in the order written, a thought's `thinking` and the words' `text`; `[]` for no words and no thought. A thought's `signature` is always `""`.
- **`model`:** the model that wrote it, or else the one asked.
- **`stop_reason`,** from the word the ending is recorded with, in one table (`anthropic_format.STOP_REASONS`): `stop` `end_turn`, `length` `max_tokens`, `context_window` `model_context_window_exceeded`, `time_limit` `max_tokens`, `content_filter` `refusal`, and anything else `end_turn`. `tool_calls` is among the rest: an answer here holds no call of a tool, and a server that says its model stopped to call one, having handed no call on, is answered `end_turn`, never `tool_use`, which a program would answer by looking for a call that isn't there.
- **`stop_sequence`:** always `null`.
- **`usage`,** from the request's row of the ledger: `cache_read_input_tokens` what was read from the cache, no more than was read; `input_tokens` what was read less that; `cache_creation_input_tokens` 0; `output_tokens` as counted. Zeros when nothing was counted.
- **`id`:** the request's own id after `msg_`, under which its row of the ledger is kept.

**5. Refusals and failures are a chat completion's,** with their statuses, words and headers, in Anthropic's form because of the path ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md), decision 1): only the words of decisions 2 and 3 differ. A refusal for now longer than `gateway.SDKS_WAIT_AT_MOST_S`, 120 s, carries `x-should-retry: false`, which matters more here: Anthropic's SDKs would wait any longer one out by themselves, the program's call not returning until then. The constant's value stays, and its docstring says what both SDKs of each provider do.

**6. The relay gives a key's place back whatever leaves it.** `relay.relay` gives it back in a `finally` of its own, under the record's shield, once the renewing task is over, after the record where there is one: a mistake raised while an ending was being made, which leaves no ending to record, no longer leaves the place held until its lease runs out. Nor the hold on the request's credits, which only the record gave back: with no ending, it is given back in the record's place, before the place.

**7. The description.** The route is under `gateway`, with both ways to send a key, its body, its 200, and each error it answers, in Anthropic's form: 400, 401, 403, 404, 429, 502, 503 and 504, in words that name no `code` and no `param`. The new models are `Described`.

**Tests:**

- **the route** (`apps/api/tests/test_messages_api.py`), with scripted models and a plain client: the answer's form, member by member, for words alone, a thought and words back and forth, no words, and a stand-in, with the ledger's one row under the request's id naming the key, at the asked model's price, the key's sums and the account's usage; each `stop_reason` a scripted model can bring about, `stop_sequence` `null`; `usage` with what was read from the cache, the three members adding up to the row's; the neutral request each model is sent, held as itself: the messages with their roles in their order, `max_tokens` left out, smaller and larger than the model's longest, what a usage limit leaves, `stop_sequences`, `temperature`, `top_p`, each type of `thinking` and none, and a stand-in that can't reason told nothing; each member refused by name with its words and place, reaching no model and leaving nothing held or counted, and their order; each wrong form a 400 with its place; members, headers and a query passed over changing nothing; the key before the body; the 404; a message and a chat completion taking from one pace and one number under way, in either order, each refused in its own words and form; none ready; reasoning refused in the words of `thinking`; a refusal for now, with `Retry-After`, and past 120 s `x-should-retry: false`; the usage limit; a refusal leaving nothing behind but its token of the pace; each row of `gateway.FAILED` a model can bring about without tools; a call by the model, offered none, counted with `x-should-retry: false`; a shutdown; a row that couldn't be written; a mistake of Actio's own, raised once and answered 500; and the log, the key first, nothing of the messages or the answer. And the count's request passing over the message's own members;
- **a mistake of Actio's own raised while the relay makes an ending** (`apps/api/tests/test_gateway_at_once_api.py`): the place back, nothing of the account's credits held, and the key's next request answered;
- **a program that hangs up** on a message: over a real connection, its model stopped and what it wrote counted (`apps/api/tests/test_turns_live.py`), and in process, where what the route answers can be read, the empty 499 (`apps/api/tests/test_gateway_api.py`);
- **what Anthropic's Python SDK makes of it** (`apps/api/tests/test_messages_sdk.py`): a `Message` of a `ThinkingBlock` and a `TextBlock`, its `stop_reason` and `usage`; each refusal as its class, with its type and words; and with the SDK's retries as shipped, a refusal for now of five minutes asked once;
- **recorded answers** (`apps/api/tests/fixtures/gateway/message.json`, `message_thought.json`, by `test_gateway_fixtures.py`), read by the Python SDK in `test_messages_sdk.py` and the JavaScript SDK in `apps/web/tests/contract/messages.test.ts`;
- **the description** (`apps/api/tests/test_api_description.py`): the route's errors as Anthropic's, its models described, no 422;
- **end to end** (`apps/web/e2e/messages.spec.ts`): a key made in the page is given a message of the fake model's, with its words, `stop_reason`, `usage` and an id after `msg_`, which the account's usage and the key's `spent` say; and `stream: true` is the SDK's `BadRequestError`.

## Measured

On 2026-12-04, on the development machine, with Anthropic's Python SDK 2.17.0 and its JavaScript SDK 1.16.0.

- **What both SDKs do with a refusal that names a wait,** read in their sources: the Python SDK takes any `Retry-After` above 0 as its wait, up to 4,294,967 s (`_calculate_retry_timeout`), closes the refused response and then sleeps; the JavaScript SDK takes any up to 2^31−1 ms (`retryRequest`). Neither has a bound of its own, where OpenAI's Python SDK stops at 120 s. Both read `x-should-retry` before anything else. And each refuses, before it sends, a whole answer whose `max_tokens` is 21,334 or more: 3,600 s for 128,000 tokens, held to 600 s.
- **Instructions in the middle of a conversation,** which decided that the role `system` in `messages` stays refused: 33 short requests through the product's own model clients, to the shipped local model, `qwen3.5:4b-q4_K_M`, to Groq's `openai/gpt-oss-20b` and `openai/gpt-oss-120b`, and to the Gemini API's `gemini-3.5-flash-lite` and `gemini-3.6-flash`. A question was asked after an earlier one and its answer, with instructions to answer one made-up word whatever is asked, or with two instructions, the first to end every reply with one word and the second to begin it with another:
    - **instructions in the middle, or after the last question, alone:** each of the five models followed them, in 14 answers of 14;
    - **two instructions, on Groq's two models:** both followed, in 4 answers of 4, and both counted as read: 133 tokens where one alone was 117;
    - **two instructions, on the Gemini API's two models: the later one alone.** `gemini-3.5-flash-lite` counted 37 tokens read with the first instructions alone, and 37 with the second after them in the conversation; 47 with instructions in the middle, and 47 with others before the conversation as well; and 22 for two at the start of a short request. Its answers followed the later instructions and not the first, in 2 of 2, and `gemini-3.6-flash`'s in 1 of 1, with the same 37 tokens read. So its layer keeps a request's last `system` message and drops those before it, without a word: on those models a `system` message among `messages` would replace the request's own `system`;
    - **two instructions, on the shipped local model:** both were sent to it, 74 tokens read where one alone was 60. It followed both when both stood at the start, in 1 of 1, and the first in none of 4 answers once the second stood in the middle.
- **On the running stack, through the proxy** (`make up`, the shipped config and its one local model, an account on the plan `dev` with a key it made), 20 messages and chat completions answered:
    - **a short question:** one block of text, `end_turn`, `stop_sequence` `null`, and `usage` of 21 tokens read; asked again, 4 and 17 read from the model's cache, the three members adding up to the same 21; by `Authorization` and by `x-api-key` alike, with `anthropic-version`, `anthropic-beta` and `?beta=true` sent, and without `max_tokens`;
    - **asked to reason,** by `thinking` of type `adaptive` and of type `enabled` with a budget: a block of type `thinking`, its `signature` empty, before the block of text, in 13.5 s and 20.9 s; of type `disabled`, no thought;
    - **cut and stopped:** with `max_tokens` 3, "A bicycle derail" and `max_tokens`, 3 tokens written; with the stop sequence `three`, asked to write "one two three four", "one two" and `end_turn`;
    - **each refusal in Anthropic's form,** with its words and its place: `stream`, `tools`, `output_config.format`, the role `system`, an image, `max_tokens` 0, five stop sequences, a temperature of 1.5, a type of `thinking` nobody has, no messages, a body that is no JSON, 400; a model nobody offers, 404; no key and a key no row has, 401 with `WWW-Authenticate: Bearer`; a GET, 405 with `Allow: POST`;
    - **five at once on a plan of four,** three messages and two chat completions: four answered, one after another at the model's gate, after waits of 1.8 s, 4.0 s and 6.2 s there, and the fifth, a chat completion, refused in 7 ms, 429, in OpenAI's form and in its own words, "more chat completions at once";
    - **Anthropic's Python SDK** read a `Message` of a `TextBlock`, and asked to reason one of a `ThinkingBlock` and a `TextBlock`; its own answer, sent back as the SDK's `to_param()` writes it, was taken, and another asked; and each refusal was its class, `AuthenticationError`, `NotFoundError` and `BadRequestError`, with the words above and no request id;
    - **the log** said one line for each request past its key's own limits, naming the key by its id, and the three waits at the gate, and nothing else; the account's usage said 2,284 credits more, nothing held, and the key's sums 2,284 credits in 20 requests.
- **End to end,** on the tree as handed over, at a load of 6 to 19: `make e2e` passed 128 of 128 in 2.2 minutes, the five tests of `messages.spec.ts` among them, once; and `make smoke` against the running stack passed its nine checks.
- **Mistakes planted,** one at a time, in a scratch copy of the tree, each run against the tests that should notice: 44.
    - Of the 42 planted in the first build, 41 failed a test, and one failed nothing: an ending whose word the table of stop reasons doesn't hold, said as `max_tokens`. No test's ending had such a word. The review's note took `tool_calls` out of the table, and its case, there already, now holds what any other word is said as: planted again, the mistake fails it.
    - Two more after the review. With no ending to record, the hold on the credits left to run out: it fails the test that was written with its fix. And a message whose program hung up, answered as if there were an answer: it failed nothing, neither the route's tests nor the one over a real connection, where nobody reads what the server does after a hang-up. The test that reads the 499 in process was written for it, in `apps/api/tests/test_gateway_api.py` beside the chat completion's, and the mistake fails it.

## Consequences

- **Easier:**
    - a program written for Anthropic's Messages API, with one of Anthropic's SDKs or a tool built on them, asks this installation's models with a key its owner made, and reads the answer, its usage and each refusal as it reads Anthropic's own;
    - a change to how a request of the gateway's is asked is made once, for both forms;
    - a key's plan holds for it once, whichever form it speaks.
- **Harder:**
    - **the shared body takes a dozen arguments,** the route's dependencies, and a third form would add its own `_Wanted` and `_Said`;
    - **the bucket's and the set's name says completions,** `completions-key`, and counts messages too: renaming it would empty every key's pace and places at the change.
- **What it leaves:**
    - **no stream:** `stream: true` is refused, until the next step;
    - **no tools:** `tools` is refused unless empty, and a model that calls one all the same fails, counted, as a chat completion's offered none, until the step after;
    - **the role `system` in `messages` is still refused,** as the count refuses it: a provider's layer was measured to keep only the last instructions of a request, so that one in the middle would silently replace the request's own `system`, until the model client sends them otherwise;
    - **`stop_sequence` is never said:** an answer that stopped at one says `end_turn`;
    - **a thought's signature is empty:** nothing here gives one, or checks one sent back;
    - **`max_tokens` isn't required,** where Anthropic's API requires it: a request without it is taken, and its answer is as long as the model and the usage limits allow;
    - **`top_k` is passed over,** with every member the models aren't told of;
    - **no request id,** in the body or as `request-id`, as ADR 0043 left it.
- **How to reverse it:** take out `create_message` in `actio.api.gateway`, with `AS_A_MESSAGE` and `CANT_THINK`; `AnthropicCreateMessageRequest`, `AnthropicThinking`, `AnthropicOutputConfig`, the answer's models, `STOP_REASONS`, `thinks`, `stops`, `usage` and `message` in `actio.api.anthropic_format`, and `AnthropicRequest` folded back into the count's request; `rate_limits.Noun` and `MESSAGES`. The shared body can stay for the one route, or be folded back into it. Take out the tests named above, the two recorded files and their readers; then `make openapi`. Rows of the ledger written for messages stay, as any row does.

## Revisions

### 2026-12-04: a message is streamed

"No stream", under "What it leaves", no longer holds: with `stream: true` a message is streamed as Anthropic's API streams one, by the one stream a chat completion has, in events of its own ([ADR 0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md)). What changes of this decision:

- **Decision 1:** a route no longer answers what came of `_ask` by lines of its own: both go through one order, `_Asked.answered_as`, which gives a stream, the 499 of a hang-up, or the whole answer for the route to make in its form, and a stream's events are each form's own writer's (`_Form`).
- **Decision 3:** `stream` is taken, `true` for a stream, and `false` or left out for a whole message, byte for byte as before. Its refusal by name, "`stream`: An answer isn't streamed here: leave `stream` out, or send false.", is gone; `tools` and `output_config.format` are refused as before, in that order.
- **Decision 7:** the route's 200 names its stream's schema under `text/event-stream`, beside the whole message's, and its 400 no longer names `stream`.

**Tests:** those named in ADR 0045, and the one in `apps/api/tests/test_messages_sdk.py` that held `stream` refused, which now holds each refusal the same streamed and whole; `apps/web/e2e/messages.spec.ts`'s test of the refusal is a message streamed through the proxy.

### 2026-12-06: a message's model may call its program's tools

"No tools", under "What it leaves", no longer holds: a message's request takes a program's tools, and its model may call them, by a chat completion's rules, in Anthropic's form ([ADR 0046](0046-a-messages-model-may-call-its-programs-tools.md)). What changes of this decision:

- **Decision 1:** the route gives the shared body the tools shown to the models, the call required and one call at most (`_Wanted`), as a chat completion's does, and `_Said` holds two more of a form's words: the refusal of tools offered to models that can't call them, "`tools`: This model can't call tools: …", and the 502 of a call required and not made, which says `tool_choice` as `{"type": "auto"}`, as a message's request writes it.
- **Decision 3:** `tools` is taken, and `tool_choice`, which was passed over; "`tools` | refused unless empty: …" no longer holds, nor its words, "A model isn't offered tools at `/v1/messages` …". An earlier answer's calls and their results are taken; what is refused by name is ADR 0046's, before `output_config.format`.
- **Decision 4:** the answer has a block of type `tool_use` for each call, after the blocks of what the model thought and wrote; and "`tool_calls` is among the rest: an answer here holds no call of a tool, and a server that says its model stopped to call one, having handed no call on, is answered `end_turn`, never `tool_use`" holds only for an answer that holds no call: one that holds a call and ended by itself says `tool_use`, whatever its server's word, and one that was cut says so.
- **Decision 7:** the route's 400 lists what of the tools is refused, and tools offered to a model that can't call them; its 502, a call required and not made.

**Tests:** those named in ADR 0046; and in `apps/api/tests/test_messages_api.py`, the refusal of `tools`, now one of Anthropic's own tools, and the order of the refusals, which now has `tool_choice` after `tools`; a member passed over, where `tool_choice` of type `any` with no tools is now refused, and is of type `auto`; and in `apps/api/tests/test_messages_sdk.py`, the refusal of `tools` that is the SDK's `BadRequestError`, now one of Anthropic's own tools.

### 2026-12-06: the role `system` is taken among `messages`

"The role `system` in `messages` is still refused", under "What it leaves", no longer holds: the model clients send every instruction of a request as one message of the role `system`, before the conversation, and a message's request takes the role `system` among its `messages`, each a `System` at its place, as the count does ([ADR 0047](0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)). What changes of this decision:

- **Decision 3:** of `model`, `messages` and `system`, "the roles `user` and `assistant`" no longer holds: the roles are `user`, `assistant` and `system`, a `system` message of text alone.
- **"Measured":** the conclusion of "Instructions in the middle of a conversation", that it "decided that the role `system` in `messages` stays refused", since "on those models a `system` message among `messages` would replace the request's own `system`", no longer holds. Sent as one message, every instruction was read and followed on the Gemini API's two models, and far more often by the shipped local model, in 116 requests to the same five models (ADR 0047, "Measured").

**Tests:** those named in ADR 0047; and in `apps/api/tests/test_messages_api.py`, the case of the instructions as a message in the message's table of refusals, now a message of the role `developer`, refused in the new words.

### 2026-12-06: a message names its request

"No request id, in the body or as `request-id`, as ADR 0043 left it", under "What it leaves", no longer holds: every answer of a message says its request's id in `request-id`, and an error answered with a status in its body too, as `request_id` ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). In decision 1's order of `_ask`, "the request's id and its place" is now its place by the request's id: the id is made as the request comes in, before any route, and the routes give it to `_ask`, which makes none. It is the id a message's `id` says after `msg_`, as before. **Tests:** those named in ADR 0050.

### 2026-12-07: Claude Code was run through the gateway

**Why now:** the gateway's messages were built against Anthropic's SDKs and recorded answers of Anthropic's API ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md), [ADR 0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md), [ADR 0046](0046-a-messages-model-may-call-its-programs-tools.md)). No coding agent had been run on it, though coding agents are among the programs this decision was for (see "Context").

**What was seen,** on 2026-12-06 between 21:30 and 22:45 UTC, with Claude Code 2.1.337 on macOS, against the stack of the tree as it stood: through a server that stood between Claude Code and the gateway and wrote down each request and its answer, and against a stand-in server in the gateway's place, which answered in a word, or with the call of a tool that a case needed. Claude Code's experimental betas are on unless `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`, and much of what it sends goes by that, so each line says which.

- **What its requests hold beyond a plain message, either way:** the query `?beta=true`; `metadata`; `output_config.effort`; `cache_control` on blocks of the instructions, of messages and of results; a message of the role `system` among the messages; an earlier answer's `thinking` block sent back with its signature empty; and in the requests of a prompt, `max_tokens` of 32,000 for a model it doesn't know, and `thinking` of type `adaptive` unless `MAX_THINKING_TOKENS=0`, which leaves the member out.
- **With the betas on, beside those:** seven betas in the `anthropic-beta` of its whole first request, where there are three with them off; `context_management`; `defer_loading` on a tool; a tool `ToolSearch`, with other tools held back; `thinking.display`; in its auto mode, `safeguards`, with the session's folders, the home folder and an identity of the machine's user, for a check Anthropic's servers make; and each earlier call sent back with its `extra_content`. With them off it sent each earlier call back without it, though each of the gateway's answers carried it.
- **The request's reading took all of it as it stands:** what it doesn't read, it passes over (the table of decision 3, above), and nothing of it was refused but what is named below.
- **The shipped local model, the betas off:** Claude Code's whole first request, 78 kB with 21 tools, was the 400 of a request too long for the model's window of 8,192 tokens. In its bare mode, three tools and a first request of 4.2 kB, which the gateway guessed at 1,374 tokens, it fixed a file and ran it, three times of three, in 14.7 to 16.1 s, and a fourth time through the server between, in four requests of 4.3 to 6.1 kB. A typed session's title was asked as text, and answered. Told the model's real sizes, `CLAUDE_CODE_MAX_CONTEXT_TOKENS=8192` and `CLAUDE_CODE_MAX_OUTPUT_TOKENS=4096`, the same task ended after 149 s with nothing fixed, "Autocompact is thrashing"; and in a typed session with the betas on, Claude Code asked the model for a summary of the conversation before each later prompt, 37 s and 46 s each. The recipe leaves both variables out, and a session ends when its conversation outgrows the window, with the same 400.
- **The cloud example's `gemini-lite`, the betas off:** Claude Code whole, with 21 tools, did the same task twice, in 7.5 s and 9.8 s, in four requests each, in the first of 78 to 81 kB, each answered within 2.5 s, its calls sent back unsigned, and so the first of each earlier answer with the stand-in Google documents ([ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md)). Actio's guess at the first was about 23,100 tokens, the Gemini API's own count 18,479.
- **Refused, whatever the betas, by the code, each seen one way or both:** the request after the model read an image, which holds the image in the tool's result (both); the request of its own `WebSearch` tool, which offers Anthropic's `web_search_20250305` (the betas off); and a request without `ANTHROPIC_MODEL`, which names `claude-opus-5-5`, the 404 (the betas on).
- **Refused with the betas on:** the request for a typed session's title, which then asks for an answer in JSON's form, 400 in 0.02 to 0.04 s, with no header of the key's pace on it and nothing on Claude Code's screen; and the request after the model called `ToolSearch`, whose result is references to tools, twice, before Claude Code went on by itself without them, its later requests answered and their calls signed.
- **Refused with the betas off:** the requests its auto mode makes for its own check of an action, of 145 kB, which name `claude-sonnet-5` whatever `ANTHROPIC_MODEL` says, the 404. Against a stand-in that answered so, a command that piped a download into a shell was not run, after four such requests: "auto mode's check had no usable answer". With the betas on, against the stand-in too, Claude Code said at the same command that auto mode can't check actions in this session, and waited for the person.
- **Answered as asked:** with `ANTHROPIC_MODEL` set, every other request named that model, the main one, a subagent's (seen against the stand-in alone), the title's, and the three counts `/context` asks `POST /v1/messages/count_tokens` for, each answered 200.

**Decided:**

1. **Nothing of the gateway changes.** What a task needs was answered: text, the program's tools, its calls and their results, instructions among the messages, and a thought sent back passed over. What was refused is refused by decisions taken before, each for its reason below.
2. **No second name for a model:** a request that names one of Claude's models stays the 404. `ANTHROPIC_MODEL` names Actio's model in every request a task makes, the main one, a subagent's, the title's and the counts', and a model answering under Claude's name would say something untrue of who wrote the answer, in the answer's `model`, the ledger and the page. The one request that names a model of Claude's all the same is auto mode's check, and there the name matters most: an installation's model answering it as Claude would be taken for Claude's word on what is safe to run. Refused, the action isn't run, and Claude Code says why.
3. **JSON's form stays refused,** though Claude Code asks it for a session's title while its betas are on: the refusal is silent there and free, and with the betas off, as the recipe has them, the title is asked as text. Handing the request on without the form would give a title Claude Code can't read, and say a form was held that wasn't.
4. **An image in a tool's result, a reference to a tool, and Anthropic's own tools stay refused by name:** the neutral request holds text and the program's own tools alone ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md), [ADR 0046](0046-a-messages-model-may-call-its-programs-tools.md)).
5. **`thinking` of type `adaptive` stays refused for a model that can't reason,** as `enabled` is: a program never takes an answer for a reasoned one that wasn't. Claude Code has a variable for it, `MAX_THINKING_TOKENS=0`.
6. **The recipe turns Claude Code's experimental betas off** (`CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`). With them on, the result of a `ToolSearch` call is refused whenever the model makes one, two refused requests in the look before Claude Code went on by itself, and a typed session's title is refused for its form. With them off, neither is asked for: no `ToolSearch` is offered, and the title is asked as text. Its price: a model whose server signs its calls is sent the stand-in in the place of its signature ([ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md)), with which the look's task was done.

**Recorded:** the recipe, with what doesn't work, in [Coding agents](../guides/coding-agents.md#claude-code); and fourteen of the requests, tidied, in `apps/api/tests/fixtures/gateway/claude_code/`: every `description`, every block of the instructions and every other string over 60 characters replaced by `<N characters>`, but the stand-ins and the one pixel of the look's own image, so that no text of Anthropic's prompts is in the repository; the machine's paths `/work` and `/home/someone`, and who its user is (`user_identity`) `0someone`; the ids stand-ins, and each thought's signature one too, numbered in its request's order; and of the headers, the four that say what the request is, and no credential. Each file's `anthropic-beta` header shows whether the betas were on.

**What it leaves:**

- **auto mode's check can't be had through the gateway:** what it takes for lower-risk runs without a question, what needs the check isn't run, and the recipe names the mode that asks the person instead;
- **a session with the betas on has no title of the model's,** and lost two requests at the one call of `ToolSearch` that was seen;
- **an image ends its conversation at the gateway:** the conversation holds it from then on, and a new session is the way out;
- **a program that drops what an answer gave beside a call loses the signature,** as Claude Code does with its experimental betas off: nothing here keeps it for the program, and its model is sent the stand-in;
- **the recorded requests are one version's,** made by hand with tools kept outside the repository: a new version of Claude Code is looked at again, and its requests replace these;
- **the shipped model's window is too small for Claude Code to look after:** told its size, Claude Code summarizes before every prompt and gives a task up; not told, a session ends at the window, with the 400 of a request too long;
- **not tried:** Claude Code's own subagents through a real model, a typed session on the cloud example, a pasted image, a session past the provider's limits, and another operating system; and of the other providers' models, only that Groq's are passed over for their room, 8,000 tokens a minute, less than one of Claude Code's whole requests.

**Not measured:** how the local model does on tasks beyond the one above, which is the coding-agent eval's, a later step.

**Tests:** `apps/api/tests/test_messages_claude_code.py` sends each recorded request to the app as it was sent: the seven answered, streamed, each model held to what it was asked with, no longer an answer than its own longest though Claude Code asks for 32,000 tokens, the last request of the task with its betas off sending a model that is sent signatures its three calls with none, and with them on its four calls each with the signature the file gives it, each its own, the typed session's first, which holds `safeguards`, and the title asked as text; the count, answered with its number alone, the tools counted in it; the four refused by name, in the words of the code's own constants, asking no model and taking nothing of the key's pace; the two that name a model of Claude's, the 404; and the first request in bare mode, refused for a model that can't reason and answered without its `thinking`. And it holds the folder to the fourteen files it reads, none with a string over 160 characters in its body or a path of the machine it was recorded on, and each `user_identity` and `home_dir` its stand-in.

### 2026-12-09: a session past the provider's limits was met, in the coding-agent eval

The revision "Claude Code was run through the gateway" lists under "What it leaves", "not tried: Claude Code's own subagents through a real model, a typed session on the cloud example, a pasted image, a session past the provider's limits, and another operating system". The fourth was met since. The coding-agent eval ran Claude Code by the recipe on the cloud example's `gemini-lite`, the eval's eight tasks, a minute between two tasks, twice: 2.1.339 on 2026-12-08 and 2.1.340 on 2026-12-09, and all eight passed each time ([Coding agents](../guides/coding-agents.md#claude-code), "In the coding-agent eval"; [ADR 0053](0053-coding-agents-are-scored-by-the-files-they-leave.md), revisions "the eval on the cloud example, the shipped model's run again, and two lines for Codex" and "Claude Code's and Codex's blocks on `gemini-lite`, run again"). On a free account the provider refused some of its requests itself:

- **On 2026-12-08, three times, at its limit of a minute.** The Gemini API refused three requests itself, and said to wait 22, 20 and 24 s. By the gateway's log, 8, 10 and 13 requests had been asked of the model in that minute by the clock, fewer than its 15, and 14, 17 and 13 in the sixty seconds before, each of some 80 kB: so most likely the minute's 250,000 tokens. The refusals' own words were not kept. The gateway answered each such request 503, and the one after it 429, with the wait as `Retry-After`. Claude Code waited and asked again, and the task went on.
- **On 2026-12-09, three times again,** in two of the eight tasks, each refused within 0.4 s: the 11th and the 13th request asked in one minute by the clock, and the 13th in another. By the provider's own count, the requests it had answered in that minute had read 194,099, 214,164 and 238,292 tokens by then, some three quarters of them from its cache, and each of Claude Code's 83 counted requests read 18,643 to 22,217: under the minute's 15 requests, and near its 250,000 tokens, if the provider counts those it reads from its cache, which was not measured. The first refusal named no wait that the gateway noted, and the request after it, 0.9 s later, was answered. The other two said to wait 9 s and 17 s, to the next minute by the clock, and the gateway answered the request after each 429, with that wait. Claude Code printed nothing at any of them, waited and asked again, and both tasks passed.

**Still not tried:** Claude Code's own subagents through a real model, a typed session on the cloud example, a pasted image, and another operating system; and of the provider's limits, a day's, which neither of the two runs met.
