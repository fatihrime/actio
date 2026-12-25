# 0038. A thought's signature travels with its call, and a call without one is sent back with a stand-in

- **Status:** accepted
- **Date:** 2026-11-29

## Context

A program runs a tool loop through `POST /v1/chat/completions` ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md)): the model calls a tool, the program runs it, and sends the call back with its result in its next request. Through the Gemini API that second request failed. Its models give a **thought signature** with a call, and refuse the call sent back without it: HTTP 400, "Function call is missing a thought_signature in functionCall parts", which the gateway answered as a request its model's server refused (`model_refused`). The model client neither read the signature nor sent it, the neutral `ToolCall` had no place for it, and the gateway passed over any member of an earlier call beside `id`, `type` and `function`. ADR 0037 left it, under "What it leaves", and [ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md) before it, under "Known, and left".

What the choice had to fit:

- **A program written for OpenAI's API,** with an SDK of OpenAI's or one like them: it reads an answer's call, hands the answer's message back with the results, and knows nothing of the Gemini API.
- **A chain whose models answer in each other's place** ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)): a call sent back to a Gemini model was often made by another, by Groq's model or the local one, which gives no signature, in an earlier step of the loop.
- **Every other server's requests unchanged,** byte for byte: Ollama's, Groq's, fakellm's, and every request and transcript recorded before.
- **One person maintains it:** no new dependency, no setting beside the models file's key, no migration, and no state kept between two requests.

## Options considered

**Where the signature is kept between two requests** (decisions 1, 5, 6 and 7):

1. **Nowhere: the stand-in for every call.**
    - Pro: no change to the gateway, nor to the neutral format.
    - Con: Google "strongly discourages" it, and its own refusal says a missing signature "may lead to degraded model performance". With reasoning, the signature holds the thought the next step goes on from: 85 tokens of it, measured.
2. **With the call, in the member Google's own layer uses, and the stand-in where a call has none.** Chosen.
    - Pro: both of OpenAI's SDKs hand it back untouched, by the message object of a whole answer and by the final message of their `stream()` helpers ("Measured"); a program written for Google's layer finds it where it expects it; and a program that drops it still gets its loop, with the stand-in.
    - Con: a call has a sixth member in OpenAI's form, which OpenAI's own API never writes.
3. **Inside the call's id,** as some proxies do.
    - Pro: every program hands an id back.
    - Con: an id of hundreds or thousands of characters is no id; it is sent twice, as the call's and as its result's `tool_call_id`; and a program that logs ids logs it.
4. **Remembered by the gateway,** by the call's id.
    - Pro: it works for every program, also one that sends back only what it knows of.
    - Con: it is state between requests, in a gateway that keeps none, with an expiry of its own and a failure of its own.

**Who is sent it** (decisions 3 and 4):

1. **Every server.**
    - Con: the member means nothing to another server, and the stand-in would be written into every request that sends a call back.
2. **A flag by the provider's name, in the client's code.**
    - Con: ADR 0027 decided against a client that knows providers by name.
3. **A key on the provider, in the models file.**
    - Pro: one line.
    - Con: Google's documentation says the requirement is its models' own, by their series: its 3 and 4 series require it, and for its 2.5 models it is optional ("Measured").
4. **A key on the model.** Chosen.
    - Pro: as `thinking_off` is, and for ADR 0027's reason: what a model needs is a fact of the model.

**Which call gets the stand-in** (decision 3):

1. **Every call without a signature.**
    - Con: a shape the Gemini API never sends: of its two calls at once, the second has none.
2. **The first of each earlier answer.** Chosen.
    - Pro: its documented rule, that only the first call of a step carries a signature, and measured: two calls sent back with the stand-in on the first alone were taken.

## Decision

**What the model's server gives with a call goes back with that call, as it came: the client reads it into the call, the gateway hands it on with the call and takes it back with it, and the client sends it back to a model that is said to want it. A call that has none goes to such a model with the stand-in Google documents, on the first call of each answer. No request to any other server changes by a byte.**

**1. The neutral format.** `actio_llm.chat.ToolCall` gains a last field, `signature: str = ""`: what the model's server gave with the call, to be sent back with it as it came, which nothing here reads or changes; empty when it gave none. It takes part in equality as the other fields do, and every `ToolCall(id, name, arguments)` written before is as it was.

**2. The OpenAI-compatible client reads it, always,** leniently, as ADR 0027 reads every shape, wherever it comes from: from a call's fragment, `extra_content.google.thought_signature`, a string that isn't empty. Of a call in several fragments, the first signature seen is kept. Anything else in that place, no object, a number, an empty string, `null`, is no signature and never an error. A signature on a delta that is no call's, as the Gemini API gives an answer in words one on its last chunk, is passed over, as before.

**3. The client writes it only when it is told to:** `OpenAICompatible(..., thought_signatures=True)`. Then, for each earlier answer with calls:

- a call that has a signature is written with `"extra_content": {"google": {"thought_signature": …}}`;
- **the answer's first call, when it has none,** is written with the stand-in there: `skip_thought_signature_validator` (`openai_compatible.SIGNATURE_STAND_IN`), one of the two strings Google documents for it, the other being `context_engineering_is_the_way_to_go`;
- any later call without a signature gets nothing beside it.

Not told, the default, no call is written with the member, whatever its `signature` holds: every request recorded so far is written as it was, Groq's, fakellm's and the catalog's tests'. The Ollama client writes nothing for it, its API having no place for one. `extra_content` is no member of a request's body, so `OWN_MEMBERS` is as it was.

**4. The models file says which models want it:** `thought_signatures = true`, on a model (`ModelEntry` in `actio.catalog`), `true` or `false` alone, a string or a number a mistake, false when left out. Per model, as `thinking_off` is, and not tied to `thinking`: flash-lite signs a call without reasoning. On a model of an Ollama server it stops the API and the worker from starting, with a line that names the model and the key, as `thinking_off` does there. `catalog.build` passes it to the model's own client. `config/models.toml`'s head documents it beside `thinking_on`, and `config/examples/free-cloud/models.toml` sets it on both of the Gemini API's models, with a comment that says why and what a call that has none is sent with. The end-to-end stack's files are as they were.

**5. The relay** (`actio.chat.relay._taken`): a call's signature is made storable where the call comes in, as its id and its name are, and kept on the call it hands on and returns, `relay.Called` and `Relayed.calls`.

**6. The answer's form** (`actio.api.openai_format`): a call gains `extra_content`, `{"google": {"thought_signature": "…"}}`, after `function`, in a whole answer's `message.tool_calls[i]` and in a stream's call chunk. **It is left out when the call has no signature** (`exclude_if`, as `reasoning` and `tool_calls` are), so every file recorded before is as it was, byte for byte. Its models, `ChatCompletionToolCallExtraContent` and `ChatCompletionToolCallGoogle`, are `Described`, each member described for a reader of the API.

**7. The request's form:** an earlier answer's call (`ChatCompletionRequestToolCall`) takes `extra_content`, an object or `null`, whose `google` is an object or `null`, whose `thought_signature` is a string or `null`; any other member of either is passed over. Left out or `null` at any of the three is no signature, and so is `{}` for either object and `""` for the signature itself. Another form, a string for `extra_content`, a number for `google`, an object for `thought_signature` and the like, is the form's 400 with its `param`, such as `messages[1].tool_calls[0].extra_content.google.thought_signature`, in any message, as every member's that the API knows; in a message that isn't an earlier answer, what it says is passed over with the calls. `messages_of` gives the neutral call its signature. Nothing looks into it, or asks which model made it: a made-up one is its model's server's refusal. `Body` has made it storable already, seven objects and lists down, well within its sixteen levels, and it isn't made so twice.

**8. Nothing counts it.** `call_tokens`, `prompt_tokens`, `used`, `believed` and `_Counted._more` are as they were: a signature adds nothing to a guess. Measured, the provider counts nothing for one without reasoning, and the thought's tokens with it ("What it leaves").

**9. Nothing logs it,** and no error raised by this decision's code says it in its text. The model client's errors keep what they kept before: what a model's server said in a refusal, which for the Gemini API's refusal of a call without a signature names the tool, and the first 200 characters of an event that isn't JSON, which could hold the start of a signature. That is why a model's error is logged and answered by its kind, never by its text ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md), revisions of 2026-11-20 and 2026-11-23), which this decision doesn't change.

**10. Not in this decision** (each under "What it leaves"): Groq's `tool_use_failed` at a stream's end; the signature of an answer in words; the thought a signature holds in the guess at a prompt; `make preflight` checking the key; and an end-to-end test, the fake model making no signature.

**Tests:**

- **the model clients** (`packages/llm/tests`): the field's default, and two calls that differ in it alone told apart; the OpenAI-compatible client's reading, of a whole call with a signature, of two calls the first signed, of a call in fragments with it on the first fragment, a later one or two of them, of each form that is none, and of a delta that is no call's; its writing, told, of a signed call, an unsigned first call, two unsigned calls, a signed first and an unsigned second, an unsigned first and a signed second, three earlier answers and an answer without calls, and not told, or by default, of signed calls written as unsigned ones are; the stand-in's own string, never read into a call; the Ollama client's body the same with a signature as without; and the guess the same;
- **the real servers' recordings** (`test_cloud.py`): the two calls at once, the first with the cassette's signature and the second without, by the test's own reading of the tape; the loop, those two calls and their results sent back by a client that is told, answered in words, its two exchanges recorded together; a call with an id as Groq writes one and no signature, sent with its result by a client that is told, which holds Google's stand-in and is answered in words; the same from a client that isn't, refused, a `RequestRejectedError`; what is saved of a request, each signature in it the cassettes' stand-in but Google's, the request sent as it was written and the answer read as it came, live; and the check of the cassettes, which fails at a request's signature longer than the stand-in that isn't Google's;
- **the catalog** (`test_catalog.py`): the key read, and left out false; refused on an Ollama model, said true or false, by its line; a value that is no boolean, a word or a number, refused; the client `build` makes for a model with the key sending the stand-in for an unsigned call and a call's own signature, and for a model without it nothing; and the example's two Gemini models with it, and its others without;
- **the route** (`test_gateway_api.py`): a model's signed call and an unsigned one, whole and streamed, exactly, the member after `function`; the round trip in process, the answer's message sent back as it came and the model's next request with the signature unchanged; each wrong form at each of the three levels, in an earlier answer and in a user's message, the form's 400 with its `param`, leaving nothing behind, each empty form no signature, and members beside passed over; a model's signature with U+0000 and half a pair, whole and streamed, and a program's, made storable; with `parallel_tool_calls: false` and with a tool named, the call kept with its own signature and never a dropped call's; a signature in a user's message changing nothing; the guess at a prompt, the credits held and the ledger's count, the same with a signature as without; no line of the log, and no error's text, with a signature; and `relay._taken` by itself;
- **the recorded transcripts and OpenAI's SDKs** (`test_gateway_fixtures.py`, `test_gateway_sdk.py`, `apps/web/tests/contract/gateway-stream.test.ts`): a stream of one signed call without its usage (`called_signed.sse`) and the same asked whole (`called_signed.json`), read chunk by chunk, by the `stream()` helpers, whose final message's call has the member, and whole; and in process, the Python SDK's own message of a signed call handed back with its result, the model's next request holding the signature;
- **the description** (`test_api_description.py`): every new model and member described, the member last and never required where it is given.

## Measured

On 2026-11-28, from 22:36 UTC, once it was built:

- **On the stack as `make up` runs it, with the cloud example's pair of files,** through the proxy, as an account put on `dev` for the look, with one tool offered (`get_weather`, a city): 21 requests of the Gemini API's `gemini-3.5-flash-lite`, 2 of Groq's `openai/gpt-oss-20b` and 2 of the local model.
    - **flash-lite, the loop whole:** the call after 0.69 s, with its `extra_content`, a signature of 204 characters; the call and its result sent back as they came, answered in words after 0.59 s, 104 tokens read. The same call sent back without its `extra_content`, as a program that drops it sends it: answered in words after 0.75 s, 104 tokens read;
    - **a made-up signature in its place:** 400 after 0.29 s, "The model's server refused the request." (`model_refused`), the Gemini API's own refusal, and no row in the ledger. The example gives that model no stand-in;
    - **a wrong form,** a number, an object and a list for the signature, and a string for `extra_content`: each a 400 within 0.04 s, with its `param`;
    - **streamed:** five events, the call's chunk after 0.68 s, with its six members; sent back as the chunk gave it, the answer streamed in five events, the first piece after 0.73 s;
    - **two calls at once:** the first with a signature and the second without, and both sent back as they came, answered in words after 0.65 s. With `parallel_tool_calls: false`, the one call kept had its signature, and sent back it was answered, with a call for the other city;
    - **with reasoning** (`reasoning_effort: "high"`): a signature of 380 characters, and 42 tokens written where the same call without reasoning was 17. Sent back, 129 tokens were read where the request without reasoning read 104: the thought's 25, counted again;
    - **a call Groq's model made,** with Groq's id and no `extra_content`, sent on to flash-lite with its result: answered in words after 0.64 s. Groq's own loop and the local model's were answered as before, their calls without the member;
    - **OpenAI's Python SDK and its JavaScript SDK, with their retries as they ship them:** each ran the loop through flash-lite twice, by `create()` with the answer's message handed back, and by the `stream()` helper with its final message handed back. The call had its `extra_content` each time, and each second request was answered in words, after 0.6 to 1.0 s;
    - **the ledger:** 24 rows for the 24 answers, and none for the five 400s;
    - **the log:** two warnings in those minutes, the refusal by its kind (`RequestRejectedError`, answered as `model_refused`) and the one call dropped for `parallel_tool_calls: false`. No line of the API's or the worker's held any of the six signatures seen, the tool's name, the city or the result.
- **The recordings:** one run recorded the three new exchanges and the two calls at once again, four requests of flash-lite, and its three tests passed on their first answers. The loop's second request counted 157 tokens read, and the request with the stand-in 110.
- **The client's tests asked live,** all of them, once, without recording (`make test-cloud`): 23 passed, and 6 were skipped as never asked live. One failed: `gemini-3.6-flash` didn't answer the question that asks it to reason within the test's 60 s, in an hour in which its first piece took 30 to 40 s. Asked again alone, it passed in 1.8 s.
- **Mistakes were planted,** one at a time, in a scratch copy of the tree: 55 in the model client's reading and writing, the neutral format, the Ollama client, the guess, the cassettes' harness and their check, the catalog's key, the example file, the relay, the answer's and the request's form, the description, and the two new transcripts against Python's readings of them; and 3 in those transcripts against the JavaScript SDK's reading. All 58 failed a test, on the tree as it was first built and again on the final tree.
- **On the final tree:** `make lint`, 25 checks; `make test`, 3,147 Python tests, 8 skipped, and 941 of the web app's; `make build`; `make e2e`, 105.
- **Not measured:** a model of the Gemini API's 2.5 series, or one there that isn't a Gemini model; the stand-in on a call that isn't the first of its answer; `gemini-3.6-flash` through the stack, which was asked directly alone; a loop in which a model answered in another's place by the walk, the look having asked each model by its own name; and a signature of more than 704 characters.

On 2026-11-28, from 21:30 to 22:30 UTC, before the step was built. Every request streamed, with the body the client wrote then (`OpenAICompatible._body`) and the signature put into it by hand, to `gemini-3.5-flash-lite` unless said: 19 requests of it, 4 of `gemini-3.6-flash` and one of Groq's model.

- **Where it sits:** on the call's own fragment, `choices[0].delta.tool_calls[i].extra_content.google.thought_signature`, a string: 204 characters with no reasoning, 704 with flash-lite told to think hard, 216 from `gemini-3.6-flash`. The call comes whole in one fragment, without an `index` (as `packages/llm/tests/fixtures/gemini/tool_calls.json` has it, with a stand-in for the signature).
- **Two calls at once:** only the first carries one.
- **An answer in words** carries one too, on its last chunk, `delta.extra_content.google.thought_signature` (no call). Nothing requires it back. It was passed over, and stays so.
- **The call and its result sent back,** as the client wrote them, without the member: HTTP 400, `INVALID_ARGUMENT`, "Function call is missing a thought_signature in functionCall parts. …", after 0.2 s. `gemini-3.6-flash` refused the same in the same words, after 0.3 s.
- **With its own signature** at `messages[i].tool_calls[0].extra_content.google.thought_signature`: 200, words. Also 200 with the call's arguments changed, and with only the first of two calls sent back.
- **With either stand-in Google documents** in that place, `skip_thought_signature_validator` or `context_engineering_is_the_way_to_go`: 200. Also for two steps of one loop, each answer's call with the stand-in; for an earlier turn's call; for a history that mixes a stand-in and a real signature; for call ids as Groq writes them (`fc_…`); and on `gemini-3.6-flash`.
- **Two calls sent back, the stand-in on the first alone:** 200. (With the first call's own signature alone: 200.)
- **A made-up signature** (random bytes, base64, same length): 400, "Corrupted thought signature." Text that is no base64: 400, the "missing" message.
- **One model's signature sent to the other** (flash-lite's to `gemini-3.6-flash`, and back): 200.
- **Tokens:** the second request counted 102 prompt tokens with the 204-character signature and with the 32-character stand-in alike. With the 704-character one (reasoning), 187: the 85 tokens of the thought it holds.
- **Groq** (`openai/gpt-oss-20b`), sent an earlier call with that member, the stand-in in it: HTTP 200, an answer in words.
- **How long the answers took:** flash-lite's first piece came after 0.4 to 1.5 s; `gemini-3.6-flash`'s after 30.7, 40.0 and 40.2 s, in its three requests that were answered.
- **OpenAI's SDKs** (Python 3.46.0, JavaScript 7.65.0, at a transport that replays an answer): a call's `extra_content` is kept and sent back when the program hands back the message object of `create()`, its `model_dump()` or `to_dict()`, or the final message of the `stream()` helper; a chunk's call holds it too. A call's chunk with a sixth member is read by both.
- **Google's documentation,** as read that day (`aistudio.google.com/docs/thought-signatures`), names the two stand-in strings for "function call blocks" a client injects, which it "strongly discourages"; says only the first call of a step carries a signature; says its Gemini 3 and 4 series must be sent a call's signature back, and that for its 2.5 series it is optional; and gives no example for the OpenAI-compatible layer: the placement above is from the measurements. No model of the 2.5 series was asked.

## Consequences

- **Easier:**
    - a program's tool loop runs through the Gemini API's models, with nothing more of the program than handing the answer's message back, as OpenAI's SDKs do;
    - a step of a loop answered by another model of the chain, Groq's or the local one, goes on through a Gemini model all the same, its call sent with the stand-in;
    - a program written for Google's own OpenAI-compatible layer finds the signature where that layer puts it.
- **Harder:**
    - **a call has a sixth member,** which OpenAI's own API never writes: a program that checks an answer's form against OpenAI's published one finds a member it doesn't know, where there is a signature;
    - **the cassettes' requests are tidied too,** as their answers were, and the check of the cassettes reads a request's members apart from its answer's text; and a recording reads the server's own answer live, so that a loop's next request sends back what the answer before it gave;
    - **the models file has one more key** that an installation must get right for a Gemini model.
- **What it leaves:**
    - **Groq's `tool_use_failed` at a stream's end** still reads as an answer that broke off (ADR 0037);
    - **the signature of an answer in words,** which nothing requires back, is passed over;
    - **the thought a signature holds isn't in the guess at a prompt:** with reasoning, the provider counted 85 tokens of it that the guess doesn't, and the credits are held by the guess, then counted by the provider's count;
    - **`make preflight` doesn't check the key;**
    - **no end-to-end test:** the fake model makes no signature;
    - **a model on the Gemini API without the key** still fails a loop's second request, a request its model's server refused, as before this decision;
    - **a program that sends a made-up signature** gets its model's server's refusal, and the walk moves on to the next model of the chain, as after any refusal;
    - **with a call required of a named tool,** a first call of another tool that is dropped takes its signature with it, and the call kept goes back with the stand-in;
    - **a signature is the model's server's own:** nothing here can tell a real one from a made-up one, or one model's from another's.
- **How to reverse it:** take out `ToolCall.signature`, the client's reading of it and `thought_signatures` with `SIGNATURE_STAND_IN`, the models file's key in `ModelEntry` and `chat_of`, the signature in `relay._taken`, the answer's and the request's models of `extra_content` in `actio.api.openai_format` with `_extra_of` and `_signature_of`, the key in the two models files, the request's tidying in `packages/llm/tests/conftest.py` with the check's part for it, the three cassettes of the Gemini API's that it added, the two recorded transcripts and the tests named above; then `make openapi`.

## Revisions

### 2026-11-29: Groq's refusal at a stream's end is no longer an answer that broke off

"Groq's `tool_use_failed` at a stream's end still reads as an answer that broke off", under "What it leaves", no longer holds, and decision 10 no longer leaves it: the model client reads that event by its code, as a kind of its own (`ToolUseFailedError`), and a request that required a call, of which none was kept, is answered `tool_not_called`, as this installation's own check answers one ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a provider's refusal of an answer for its use of tools is read where it comes"). Nothing else of this decision changes.

### 2026-11-30: an event that isn't JSON is said by its length

Decision 9's "the first 200 characters of an event that isn't JSON, which could hold the start of a signature" no longer holds: the OpenAI-compatible client's error says "… sent an event that isn't JSON (N characters)", and the Ollama client's, for a line of its stream, "Ollama sent a line that isn't JSON (N characters)", with nothing of the event or the line in either; the reader's own error stays its cause. The Ollama client's error for a line that is JSON and no object says its length the same way, where it quoted the line's start. What stays as it was: the two clients' errors for a call of a tool they couldn't read still quote the call as it came, or its name and the start of its arguments. What a model's server said in a refusal is kept as before, so a model's error is still logged and answered by its kind, never its text. It was left because that text reaches neither the log nor an answer; it is done in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed. **What it costs:** less to debug from in a trace, which no longer shows the start of what the server sent, only how long it was. **Tests:** in `packages/llm/tests/test_openai_compatible.py` and `test_ollama.py`, an event and a line with a marker in them.

### 2026-12-01: an end-to-end test of a signature

"No end-to-end test: the fake model makes no signature", under "What it leaves", and the same in decision 10, no longer hold: the fake model gives a call a thought's signature when its question says so, `[[signature: …]]`, and after a tool's result its echo names the signatures it was sent back. The end-to-end stack offers it once more as `signed`, with `thought_signatures = true`, so decision 4's "The end-to-end stack's files are as they were" no longer holds either: its models file has the key, on that model alone. `apps/web/e2e/gateway.spec.ts` holds the loop through the whole stack with OpenAI's JavaScript SDK: a signed call to the program, whole and streamed, and back to `signed`'s server; the same call through `standard`, whose server is sent none; and a call without one, sent back with the stand-in ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md), revision of this day). Nothing else of this decision changes.

### 2026-12-03: a signature sent back is counted in the guess, for a model that is sent it

Three passages no longer hold, for a prompt. Decision 8: "**Nothing counts it.** `call_tokens`, `prompt_tokens`, `used`, `believed` and `_Counted._more` are as they were: a signature adds nothing to a guess." Decision 10's "the thought a signature holds in the guess at a prompt", among what this decision left. And under "What it leaves": "**the thought a signature holds isn't in the guess at a prompt:** with reasoning, the provider counted 85 tokens of it that the guess doesn't, and the credits are held by the guess, then counted by the provider's count".

**What was seen** of `gemini-3.5-flash-lite`, each a request whose earlier call was sent back with its signature: the first three rows in the looks of 2026-11-28, in this record's "Measured", and the last three in the look of 2026-12-01, of signatures of 5,268 to 11,260 characters. The last column is the guess this revision makes.

| The signature | What the provider counted | Four bytes a token |
|---|---|---|
| 204 characters, the model didn't reason | Nothing for it: 102 tokens read with it and with Google's 32-character stand-in alike | 51 |
| 380 characters | 25 more than the same request without reasoning (129 for 104) | 95 |
| 704 characters | 85 more (187 for 102) | 176 |
| 5,268 characters, through the gateway | 1,201 read, where the loop's first request read 115; the answer that made it wrote 1,066 tokens | 1,317 |
| 5,476 characters, through the gateway | 1,207 read, where the first read 115; its answer wrote 1,072 | 1,369 |
| 11,260 characters | 2,874 read, where the question was 127; its answer wrote 2,727 | 2,815 |

The look of 2026-12-01 put it at 4.1 to 5 characters of a signature for each token its answer wrote, for three long ones asked straight: 11,260, 8,624 and 7,508 characters for 2,727, 1,713 and 1,536 tokens written. A finished answer is charged by its server's count, which was right all along: what was wrong is what goes by the guess, a model's room, its budget's look and take, the credits held, and a request counted by guess, which held and counted none of those thousands of tokens.

**What was decided, and why:**

1. **A signature counts as its text at the guess's own four bytes a token,** rounded up, each call's by itself, by the guess's rule for text that is neither digits nor marks: a model's server reads the thought a signature holds, never its base64 digit by digit. Counted as any text is, by `tokens_in`, every digit and mark of it is a token, twelve of base64's sixty-four characters: about 4,400 for base64 text of 11,260 characters (4,382 for one drawn at random), where the answer that made a signature of that length wrote 2,727 tokens. An empty signature is nothing, and half of a surrogate pair counts as `tokens_in` counts it: it never raises.
2. **One function, `actio_llm.signature_tokens(messages)`,** exported from `actio_llm`: the signatures of every earlier answer's calls in a prompt, added up. **`prompt_tokens` and `call_tokens` don't change:** a prompt's guess stays what every model reads of it, and the signatures are a number apart, since only some models read them. Google's stand-in, which the client writes itself for a call that has none, is in no message, and counts nothing: it holds no thought, and the provider counted nothing for it.
3. **A model on offer says whether it is sent signatures,** `OfferedModel.thought_signatures`, set by `catalog.build` from the models file's key, and one method says how large a request is to it, written once: `OfferedModel.reads(tokens, signatures)`, the prompt and, for a model that is sent them, the signatures.
4. **The catalog's rule judges each model by the request as that model is sent it:** `Chain.look`, `Chain.asked_with` and `_looked` take `signatures`, by keyword, nothing unless told. A model's room is held against what it reads, and its budget is looked at with that for its buckets of tokens. Nothing else of the rule changes: the order, the groups, the refusal for now, and "when no ready model has room, every ready one is asked". `look_at_chains`, the list's, takes none: its shortest question has no calls.
5. **The gateway's route** makes the number once, beside the prompt's guess, and passes it to the look and the rule; **holds the credits by the largest that any model it asks reads,** at the asked model's price as before, since a hold must not come out short whoever answers; says, in the line of a model passed over for its room, that model's own number; and passes it to the relay.
6. **The relay** asks each model through the client that counts its budget with the request as that model is sent it (`asked_through(…, offered.reads(tokens, signatures), …)`). And a request counted by guess is counted with the prompt as **the model that answered** was sent it: `answering.used` takes one more keyword, `prompt_tokens`, the guess at the prompt to count by guess, and the reservation's when left out, which the relay gives from the model `walk.answered` names. Nothing is counted by guess when no model answered: nothing was written.
7. **A turn, a title and the list of models don't change,** and pass no signatures: what they send holds no calls.

**Why for some models, and not for every one:** counted for every model, the room of Groq's models, 8,000 tokens a minute, would be held against signatures Groq is never sent, and a loop's request that fits it would be passed over for nothing; its budget would be taken for them; and a program that hangs up on Groq's answer, or one that ends without a count, would pay for them. Each model reads its own request, so each is judged by its own, and a request is counted by the one its answer was written for.

**What the guess comes to,** against the provider's count in the table above: for the signature of a thought of a thousand tokens and more, 1.03 to 1.28 times the tokens its answer wrote (2,815 for 2,727, 2,156 for 1,713, 1,877 for 1,536, 1,317 for 1,066, 1,369 for 1,072); for one of a short thought, or of none, 51 to 91 tokens more than the provider counted for it (51 for nothing, 95 for 25, 176 for 85). Over rather than under, which a hold and a room want, and the credits come back once its server's count is in.

**What doesn't change:** no request to any server changes by a byte; no recorded transcript, no cassette and the API's description are as they were; `prompt_tokens`, `call_tokens`, and what puts a budget's take right when its stream is over (`_Counted._more`, from the number it took); `believed`, which asks nothing of a signature; the walk and the breaker; and an answer that finished with its server's count, which is counted by that count.

**What it costs:** a request whose chain holds a model that is sent signatures holds credits for them whoever answers, until the request is recorded; a hold that comes out short would let an account run past its limit.

**What it leaves:**

- **what a model *wrote* is still guessed without the thought a signature holds,** where an answer is counted by guess, stopped or without a count: the reading is this revision's, the writing isn't, and a model that reasoned before its call wrote the thought whether or not it was handed on;
- **a turn passes no signatures,** having no calls to send;
- **Google's stand-in counts nothing,** though a server may read something for it: none was counted for it on 2026-11-28.

**Tests:**

- **the guess** (`packages/llm/tests/test_estimate.py`): no call, a call without a signature and an empty signature, 0; a signature of 1, 4, 5 and 400 bytes, rounded up; eight digits 2, where `tokens_in` says 8; two calls of one answer and a call of another, each rounded up by itself and added; a signature in a person's words, a system message's or an answer's text, none; half a surrogate pair, without raising. The test that `call_tokens` and `prompt_tokens` are the same with a signature as without stays, renamed;
- **the catalog** (`apps/api/tests/test_catalog.py`): `reads`, for a model that is sent signatures and one that isn't; `build` giving each model the file's value, both ways, and the cloud example's two Gemini models sent them and no other model of it, nor the shipped file's; `asked_with`, of two ready models with the same room, the one sent signatures passed over when the prompt fits and the prompt with the signatures doesn't, both asked with none or none told and at the room's edge, and it asked all the same when it is the only ready one; and `look`, a model sent signatures named as spent where the prompt alone fits, and one that isn't, with the same budget on another server, not, and neither when none are told;
- **the rule** (`apps/api/tests/test_answering.py`): `used` by guess with `prompt_tokens` given, counting it, and left out, the reservation's, stopped, completed and failed and told; with a server's count, the count;
- **the relay and the route** (`apps/api/tests/test_gateway_api.py`), each with the loop's second request, an earlier call sent back with a signature of 400 characters: to a model that isn't sent signatures, the same credits held and the same prompt by guess, the test that held this before; to one that is, the credits held for 100 tokens more while its answer is held, and its row the prompt and the 100 without a count, and the count with one; what a request takes of its model's bucket of tokens a day while its answer is held, the prompt and the 100 for a model sent signatures and the prompt for one that isn't; a model that isn't sent them with a stand-in that is, the credits held by the larger, its row the prompt when it answered without a count, and the prompt and the 100 when the stand-in answered, the first having failed before its first word; a program that hangs up on such a first model's answer, its row the prompt; the asked model sent signatures without room for them, passed over for its stand-in, which isn't, the log's line with its room and its own number, and no line with the signature; and the same model without budget for them, asked after its stand-in.

**Measured,** on 2026-12-03:

- **On the stack as `make up` runs it, built from the tree as it is committed,** with the cloud example's pair of files as the look of 2026-11-29 had them (flash-lite standing in for Groq's `openai/gpt-oss-20b`, `groq-small`, and no pace stated for a key), from 14:49:38 UTC: six requests of one key, of an account put on `dev` for the look, through the proxy, four of `gemini-3.5-flash-lite` and two of Groq's model. One tool offered, and a question with a sum to work out before the call.

    | The request | What came | Its row of the ledger |
    |---|---|---|
    | 1. `gemini-lite`, `reasoning_effort` `"high"`, whole | The call after 19.0 s, with a signature of 5,836 characters | 145 tokens read and 1,160 written, by its server's count |
    | 2. The call sent back with its signature, and its result, to `gemini-lite`, whole | Words, after 8.0 s | **1,325 read,** by its server's count |
    | 3. The same, streamed, the program hanging up at its first words | 78 characters of words in 1.7 s | **1,683 read, by guess:** the prompt's 224 and the signature's 1,459 |
    | 4. The same messages to `groq-small`, which is sent no signature, whole | Words, after 1.3 s | 240 read, by Groq's count |
    | 5. The same, streamed, the program hanging up at its first words | A thought and 21 characters of words in 1.8 s | 224 read, by guess |
    | 6. To `gemini-lite` with the call's signature left out, as a program that drops it sends it, streamed and hung up on | 42 characters of words in 1.1 s | 224 read, by guess |

    So the guess came to 1.27 times the provider's count of the request with its signature, 1,683 for 1,325, where the prompt alone is 224 by guess (rows 5 and 6), which is what the request was guessed at before this revision whoever was asked: a sixth of that count. And it came to 0.93 of Groq's count of the request Groq was sent, 224 for 240. The signature's 1,459 is 1.26 times the 1,160 tokens the answer that made it wrote. The key's `spent` said each row right after its request, 4,412 credits in 6 at the end; no row was left noted as not counted; the log held one line for each hang-up, by the request's id, and no line of it held the tool's name, a city or the result.

- **Mistakes planted,** one at a time in a scratch copy of the tree, with the tests that should notice run after each: 30 for this revision, in the guess at a signature, in `reads` and what `build` gives a model, in the catalog's room and look, in the route's look, rule, hold, log line and what it passes on, in the relay's links and the prompt it counts by guess with, and in `used`. 29 failed a test at once, in a run of 47 with ADR 0037's on the tree as it is committed. One failed nothing: a signature counted by its characters where the rule says its bytes, since no test had a signature with a letter of more than one byte. It has a case now, six letters of two bytes, and the mistake fails it.
- **The checks, on the tree as it is committed:** `make lint`; `make test`, 3,850 Python tests, 8 skipped, in 451 s, and the web app's 1,024; `make build`; and `make e2e`, 121.
- **The review** found no fault on any path of the code, and six things, all of wording, in the records and in `apps/api/AGENTS.md`, each put right ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revisions of this day, has the others). Of this revision's: it listed `believed` among what doesn't change, where the same step gave it the calls dropped; it gave 4,382 tokens for base64 text without saying that the text was drawn at random; and `apps/api/AGENTS.md` still said that the room's rule is called with the guess at the prompt "alone", beside the new number.

### 2026-12-06: a message's call carries its signature in the same member

A message's model may call its program's tools now ([ADR 0046](0046-a-messages-model-may-call-its-programs-tools.md)), and its call carries the signature its model's server gave with it in the member a chat completion's call has, `"extra_content": {"google": {"thought_signature": …}}`, after `input` in its block of type `tool_use`, whole and in a stream's `content_block_start`, left out when there is none: one shape for one thing across both forms, which both of Anthropic's SDKs keep beside the block and send back with it. An earlier answer's `tool_use` block takes it back at the same place, by this record's decision 7, its form checked at each of its three levels as a chat completion's call's is, and empty or `null` at any of them none. What decision 6 and 7 did by functions of `actio.api.openai_format` they do by the same functions, shared now (`extra_of`, `signature_of`): nothing of the client, the models file, the guess or the log changes, and a `thinking` block sent back on the messages' paths stays passed over, whatever its `signature` says.

### 2026-12-09: the five things "Measured" left, each looked at

"Measured" says, at the end of its first list: "**Not measured:** a model of the Gemini API's 2.5 series, or one there that isn't a Gemini model; the stand-in on a call that isn't the first of its answer; `gemini-3.6-flash` through the stack, which was asked directly alone; a loop in which a model answered in another's place by the walk, the look having asked each model by its own name; and a signature of more than 704 characters." Each was looked at since, with one account's free keys, on a MacBook Pro (M1 Pro, 16 GB), on 2026-12-01, on `0273673`, and on 2026-12-09, on `0c52cc4`, by scripts outside the repository: straight at the Gemini API, with the body the repository's own client writes, a call sent back as the product writes it; or through the gateway of a scratch stack built from the tree with the cloud example's models. Times are UTC.

1. **The 2.5 series can't be asked with this account; a Gemma model signs its call, and needs nothing back.** On 2026-12-01, a tool loop, the call sent back with `thought_signatures` set and with nothing written:

    | Model | The call | Sent back with its signature | Sent back with nothing |
    |---|---|---|---|
    | `gemini-2.5-flash-lite`, `gemini-2.5-flash`, `gemini-2.5-pro` | 404, `NOT_FOUND`: "This model … is no longer available to new users. Please update your code to use …" | | |
    | `gemini-3.1-flash-lite` | a signature of 248 characters | answered | 400, "Function call is missing a thought_signature in functionCall parts." |
    | `gemma-4-26b-a4b-it` | a signature of 56 characters, and a thought, unasked (three calls of five tries) | answered once, 503 twice | answered twice, 503 once |
    | `gemma-4-31b-it` | none: 503 once, and twice the answer broke off after a first thought | | |

    The Gemini API's list of models offers the three of the 2.5 series to this key, and its chat refuses them: by the client's rule a `ModelNotFoundError`, so `make preflight`, which asks each model of the file a question, fails a file that names one. A Gemma model there needs no `thought_signatures`, and takes its own signature back; an older Gemini model needs it, as the example's two do. So "**a model on the Gemini API without the key** still fails a loop's second request", under "What it leaves", holds of the Gemini models that were asked, and not of that Gemma model.

2. **Google's stand-in on a call that isn't the first does no harm.** On 2026-12-01 flash-lite was sent back two calls of one answer with no signature, as Groq's model makes them, four ways:

    | Beside the two calls | Answered |
    |---|---|
    | the stand-in, nothing: as the product writes it | 200 |
    | the stand-in on both, by hand | 200 |
    | nothing, the stand-in: on the second alone, by hand | 200 |
    | the first's own signature (224 characters, two real calls of flash-lite's), and the stand-in on the second by hand | 200 |

    The third is new: a first call with nothing beside it was answered where a later call of the answer had the stand-in. One request; the product never writes it so.

3. **`gemini-3.6-flash` through the stack.** On 2026-12-09, through the gateway, its call with a signature of 236 characters, sent back as it came, was answered (item 4). Asked straight that day with reasoning, as the example's `thinking_on` asks for it, a sum to work out and a tool to call, at 14:27:27: its first piece came after 52.4 s and the answer was over after 57.3 s, the call with a signature of 3,872 characters for 950 tokens written, 4.1 characters a token, as flash-lite's were 4.1 to 5. That call sent back with its signature, at 14:28:29, was a 503 after 5.5 s: the one try.

4. **A loop in which a model answered in another's place.** Seen through the gateway on 2026-12-01 and on 2026-12-09 ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision of this day, has the loops): each had a step, or both, that named a model at an address nothing listens at, whose status was `unreachable`, and which was passed over before it was asked. Its stand-in, flash-lite or `gemini-3.6-flash`, answered each step that named it; in two loops of 2026-12-01 the other step named Groq's model, which answered it itself, so that a call of one model's was answered by another's, Groq's by flash-lite and flash-lite's by Groq. Flash-lite's and `gemini-3.6-flash`'s own calls, sent back as they came, with their signatures, were answered; so were flash-lite's call sent back without its `extra_content` on purpose, in one loop, and Groq's call, which has none. A loop that the walk handed on after a model was asked and failed was not seen.

5. **A signature of more than 704 characters.** The lengths seen, up to 11,260 characters, and what they do to the guess, are in the revision "a signature sent back is counted in the guess, for a model that is sent it". New here: on 2026-12-01 the longest, 11,260 characters, was sent back straight with its call and answered, 2,874 tokens read where the question was 127; and through the gateway, whole and streamed, signatures of 5,268 and 5,476 characters went out and came back, and were answered. Nothing in the product bounds a signature's length but the proxy's 2 MB for a whole request (`deploy/caddy/Caddyfile`): the gateway's model of an earlier call's signature, `ChatCompletionRequestToolCallGoogle.thought_signature` in `actio.api.openai_format`, which a message's request and a response's read too, is a string of any length.

**Still not seen:** a model of the 2.5 series; a signature of `gemini-3.6-flash`'s made with reasoning taken back; and a tool loop handed on after a model's failure.

### 2026-12-25: a request its program hung up on is counted by guess though no model answered

In the revision of 2026-12-03, at 6, "Nothing is counted by guess when no model answered: nothing was written" no longer holds for a request that its program hung up on once a model was asked: its prompt is counted by guess, as the model that was asked is sent it, with the signatures for a model that is sent them and without them otherwise. A request that failed, or was stopped before any model was asked, is counted as that sentence says. Why: [ADR 0020](0020-usage-limits-on-turns.md), revision of 2026-12-24.
