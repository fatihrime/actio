# 0027. Groq and the Gemini API, through their OpenAI-compatible layers, by the one client

- **Status:** accepted
- **Date:** 2026-11-25

## Context

Actio is to send answers to the free tiers of two cloud providers, Groq and Google's Gemini API, beside the local Ollama. Both offer their models on a layer that speaks OpenAI's Chat Completions API. Actio has a client for that API (`actio_llm.openai_compatible`, [ADR 0007](0007-local-models-through-ollamas-native-api.md)), and a models file in which a server that speaks it is a provider of the kind `openai-compatible`, with its address and the name of the variable that holds its key ([ADR 0013](0013-the-models-on-offer-are-a-file.md)). Until now that client had been tested against fakellm, a fake written here to the format's description, and against no real server.

So before a model of either provider was offered, each was asked with a free key, through that layer, with made-up questions, and what it answered was kept. What was seen is under [Seen on 2026-11-25, with free keys](#seen-on-2026-11-25-with-free-keys). The client would have got five things wrong:

1. **Tokens.** The Gemini API's `completion_tokens` leaves out the model's reasoning, which only `total_tokens` holds. An answer that cost 127 tokens was counted as 7, and the usage limits charge what is counted ([ADR 0020](0020-usage-limits-on-turns.md)).
2. **No reasoning.** A turn that asks for none is sent `reasoning_effort: "none"`. Groq's models refuse it with 400, so every such turn on them would fail. They always reason.
3. **Thoughts inside the text.** The Gemini API sends a model's thoughts in `content`, between tags, when it sends them at all. They would have been shown as the answer, tags and all. And `gemini-3.5-flash-lite` refuses `"none"` too, while it reasons only when it is told to.
4. **Tool calls without an index.** The Gemini API sends two calls at once as two whole calls, neither with an `index`. The client joined them into one call that couldn't be read.
5. **Refusals.** The Gemini API's are a list of one object, so the client's message was the whole body. A key it doesn't know is refused with 400, not 401, which the client took for a request at fault. A spent quota says how long to wait in its body, not in a header. Its list of models names `models/gemini-3.6-flash`, where its chat takes `gemini-3.6-flash`, so the catalog would have called every Gemini model `missing`. And Groq refuses a request larger than the account's tokens a minute with 413, which the client called a refused request.

What else the choice had to fit:

- **Only `actio.catalog` names a provider's own model,** or builds a client for one: the rest of Actio asks for a model by its name in the models file (ADR 0013).
- **A model error's text never reaches a log or a reader.** A log line names the error's kind, and the page says what went wrong in Actio's own words ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md), revision of 2026-11-20).
- **The client's tests replay real exchanges** where a real server can be had, as Ollama's do (ADR 0007).
- **The API and the worker build the providers' clients,** each in its own container: the worker asks a model for a conversation's title ([ADR 0025](0025-titles-written-by-a-model.md)).

## Seen on 2026-11-25, with free keys

Each through the provider's OpenAI-compatible layer. Both took `Authorization: Bearer <key>`, the output limit as `max_completion_tokens` and as the older `max_tokens`, and `stream_options.include_usage`.

**Groq,** at `https://api.groq.com/openai/v1`, with `openai/gpt-oss-120b` and `openai/gpt-oss-20b`:

| What | What it did |
|---|---|
| Reasoning | Sent as `delta.reasoning`, with a member `channel` beside it, before the answer |
| `reasoning_effort` | `low`, `medium` or `high`. `"none"` is refused: 400, "\`reasoning_effort\` must be one of \`low\`, \`medium\`, or \`high\`". The two models always reason |
| Token counts | The last chunk with a choice carries `usage`, and the same under `x_groq.usage`; one more chunk, with `"choices": []`, carries it again. `completion_tokens` holds the reasoning (`completion_tokens_details.reasoning_tokens`). `prompt_tokens_details.cached_tokens` appears when part of the prompt was cached |
| Where the time went | In the usage, in seconds: `queue_time`, `prompt_time`, `completion_time`, `total_time`. 0.2817, 0.0039, 0.0829 and 0.0868 for an answer of 40 tokens |
| A tool call | Whole in one chunk, with `index: 0`, an id `fc_…`, and `finish_reason: "tool_calls"` |
| A model it hasn't got | 404, `code: "model_not_found"` |
| A made-up key | 401, `code: "invalid_api_key"` |
| A request larger than the account's tokens a minute, 8,000 on the free plan | 413, with `retry-after: 14`: "Request too large for model … in organization `org_…` … on tokens per minute (TPM): Limit 8000, Requested 9851, please reduce your message size and try again.", `code: "rate_limit_exceeded"`. No wait makes it fit. The message names the account's organization |
| At the rate limit | 429, with `retry-after: 2`, the same shape: "Rate limit reached for model … Limit 8000, Used 3171, Requested 5055. Please try again in 1.695s." |
| Limits in the headers | Requests a day and tokens a minute, and nothing else: 1,000 requests a day and 8,000 tokens a minute for each of the two models, on the free plan |
| `GET /models` | `{"object": "list", "data": [{"id": "openai/gpt-oss-20b", …}]}`, each entry with its window and its longest answer |

**The Gemini API,** at `https://generativelanguage.googleapis.com/v1beta/openai`, with `gemini-3.6-flash` and `gemini-3.5-flash-lite`:

| What | What it did |
|---|---|
| Token counts | `usage` in every chunk, and no chunk with `"choices": []`. `completion_tokens` leaves the reasoning out, and `total_tokens` has it: prompt 24, completion 7, total 151, for 120 tokens of reasoning that no member names |
| Thoughts | Not sent unless asked for, with `"extra_body": {"google": {"thinking_config": {"include_thoughts": true}}}` in the body. Then inside `content`: each thought piece is a delta with `"extra_content": {"google": {"thought": true}}`, the first one's text starts with `<thought>`, later ones have no tag, and the answer's first piece starts with `</thought>`. The last chunk has `extra_content.google.thought_signature` and the `finish_reason`. `reasoning_effort` together with `thinking_config` is refused: 400, "Expected one of either \`reasoning_effort\` or custom \`thinking_config\`; found both." |
| `reasoning_effort: "none"` | Turns reasoning off on `gemini-3.6-flash`: total = prompt + completion. So does `"minimal"`. Refused by `gemini-3.5-flash-lite`, 400 "Request contains an invalid argument.": that model doesn't reason unless it is told to |
| `gemini-3.5-flash-lite`'s thoughts | With `include_thoughts` alone, none: it didn't reason. With `"thinking_level": "high"` beside it, and a question that takes thinking, such as a seating puzzle, it reasoned and sent its thoughts as above, in several pieces |
| Two tool calls at once | Two chunks, each a whole call with its own `id`, neither with an `index`; `finish_reason: "stop"` |
| Refusals of the chat | A JSON list of one object: `[{"error": {"code": 404, "message": "models/gemini-9.9-nothing is not found …", "status": "NOT_FOUND"}}]`. `code` is a number, and `status` its name |
| A made-up key | 400, not 401: "Please pass a valid API key", `INVALID_ARGUMENT`. A list from the chat, a plain object from `GET /models` |
| A spent quota | 429 with no `retry-after`, `RESOURCE_EXHAUSTED`, and in `error.details` an entry `{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "83280s"}`. Seen for `gemini-3.1-pro-preview`, which its list offers and its free tier doesn't include: its limits are 0 |
| Overloaded | 503, `UNAVAILABLE`: "This model is currently experiencing high demand…", before a stream, or in the middle of one. In the middle, not as a server-sent event: after the pieces sent so far, the same list of one error, pretty-printed over eight plain lines that are no `data:` line, and then the end, with no `finish_reason` and no `[DONE]`. `gemini-3.8-flash` answered 503 twice, and once nothing within 30 s, in three tries. `gemini-3.6-flash` and `gemini-3.5-flash-lite` answered every time in the first probes, 0.5 to 6.4 s to the first piece; later the same day `gemini-3.5-flash-lite` broke off twice in three requests, in the middle of its thoughts |
| Limits in the headers | None, in any answer |
| Limits of one free account, read on AI Studio's page (<https://aistudio.google.com/rate-limit>), which no answer's headers state | `gemini-3.6-flash` and `gemini-3.8-flash`: 5 requests a minute, 250,000 tokens a minute, 20 requests a day. `gemini-3.5-flash-lite`: 15 requests a minute, 250,000 tokens a minute, 500 requests a day |
| `GET /models` | 65 models in 0.34 s, each named as `models/gemini-3.6-flash` is, where the chat takes `gemini-3.6-flash` |

## Options considered

1. **The Gemini API's own format,** `generateContent`, with an adapter of its own.
    - Pro: thoughts are parts of their own, the reasoning has a count of its own, and the signature of a thought has a place to go back to.
    - Con: a third wire format to write and keep, for models that its OpenAI-compatible layer serves too.
    - Con: Groq would still need the OpenAI-compatible client, with the problems of 2 above.
2. **Each provider's own SDK.**
    - Con: two dependencies, each with its own way to stream, to time out and to fail, which would still have to be turned into Actio's typed errors, as ADR 0007 found of Ollama's client.
    - Con: it hides the wire, where the differences above are, and a recorded exchange can't be replayed through it as simply.
3. **The one client, with a flag for each provider in its code,** such as `if provider == "gemini"`.
    - Con: the client would know providers by name, and a third one that sends one of these shapes would need code.
4. **The one client, reading leniently what differs, and the models file saying what each model is told about reasoning.**
    - Pro: no new dependency, and one place where a provider's shape is read. A shape is read wherever it comes from: a server that sends `total_tokens` with the reasoning in it, or a whole call without an index, is read the same.
    - Pro: whether a model takes `"none"` is a fact of the model, not of its provider. Groq's two models and the Gemini API's two each needed something else, and an installation can say it for a model of its own.
    - Con: a lenient reading may take a shape for something another server means otherwise. Each rule is narrow for that: a tag is taken off only where the thoughts open and close, and the output is made larger, never smaller.
    - Con: the models file has two more settings that an installation must get right. An example of the two providers is there to copy.

## Decision

**Option 4. Groq and the Gemini API are servers of the kind `openai-compatible`, spoken to by the one client, which reads what differs leniently; what a model is told about reasoning is kept in the models file.**

**The client** (`actio_llm.openai_compatible`), which names no provider in its code:

- **Output is counted whole.** When `total_tokens - prompt_tokens` is more than `completion_tokens`, that is the output.
- **Where the time went,** when the usage says it in seconds: `Finish.timings`, with `prompt_ms` and `generation_ms` from `prompt_time` and `completion_time`, `total_ms` from `queue_time + total_time`, and `load_ms` 0. A time that isn't a number, is negative, or is longer than a million seconds gives no timings rather than wrong ones. A million seconds is some eleven days, longer than any answer, and two of them in milliseconds still fit the 32-bit count a turn's record holds. Comparisons alone decide it, which raise nothing for an infinity or an integer of 400 digits.
- **A thought sent inside the text is reasoning:** a delta marked `extra_content.google.thought` is a `ReasoningDelta`. `<thought>` is taken off the start of a thought piece, and `</thought>` off the start of the first piece of text after thoughts, and nowhere else: never by a pattern over the text, since an answer may write either word itself.
- **A tool call without an `index`** starts a new call when it carries an id other than that of the call collected last, or when there is none yet, and belongs to that call otherwise.
- **A stream that breaks off** without a finish is a `StreamInterruptedError`, as before. When lines that are no event of the stream came before its end, they are read as an error, and its message, when they have one, is said in the error's: so the Gemini API's 503 in the middle of an answer reads as what it is. At most 256 such lines are kept: the one refusal of a spent quota that was seen is 64 lines by itself, pretty-printed.
- **A body nested too deep** for the JSON reader, which raises a `RecursionError` then and no `ValueError`, is read as one that isn't JSON, wherever the package reads what a server sent, Ollama's adapter included.
- **Refusals:** a list whose first item is the error object is read as the object, and `status` is the code when `code` isn't a string. A 429 without `Retry-After` takes its wait from a `google.rpc.RetryInfo` in the body, the header winning when both are there. A 413 is a `ContextOverflowError`: what was sent is larger than the provider takes from this account in one request, which no wait changes. The page says what helps, as for a conversation too long for the model's window, and a router can later send it where there is more room. A 400 whose message speaks of the API key is a `ProviderError`, as a 401 is: Actio's credentials were refused.
- **The list of models** gives an id written `models/<name>` both ways: as written, and as `<name>`, which the Gemini API's chat takes. Another server may name a model so and take exactly that, as vLLM started with a path does. No id is there twice.
- **What a model is told about reasoning** is its caller's: `thinking_off` and `thinking_on`, the members put into a request's body when a turn asks for no reasoning and when it asks for some. Left out, they are what they were: `{"reasoning_effort": "none"}`, and nothing. An empty mapping is nothing, also for no reasoning: `gemini-3.5-flash-lite` needs that. They may hold no member the client writes itself (`OWN_MEMBERS`), and each request gets a copy of its own.

**The catalog** (`actio.catalog`): a model of an `openai-compatible` server may have `thinking_off` and `thinking_on` in the models file, as TOML tables of what JSON can hold, when its `thinking` is true. Either of them on an Ollama model, on a model whose `thinking` isn't true, holding a member the client writes itself, or holding what JSON can't, such as a TOML date, stops the API and the worker from starting, with a line that names the model and the member. Each such model gets a client of its own, over its provider's one HTTP client, and shares its provider's gate as before.

**The keys:** `compose.yaml` passes `GROQ_API_KEY` and `GEMINI_API_KEY` from `.env` to the API and the worker, in one block that both take, and leaves out one that isn't set. A models file that names a key that isn't set stops the start, as before.

**An example to copy,** `config/examples/free-cloud/`: the shipped model as the default and for titles, with Groq's `openai/gpt-oss-120b` and `openai/gpt-oss-20b` and the Gemini API's `gemini-3.6-flash` and `gemini-3.5-flash-lite` beside it. Groq's two are told `"low"` for no reasoning and `"medium"` for some, and have 8,000 tokens of window: the free plan's tokens a minute, which a request may not exceed. Not `"high"`: told that, the larger one used up an answer's 2,048 tokens on its thoughts (see Measured). `gemini-3.6-flash` is told to send its thoughts when a turn asks for reasoning, and takes the client's own `"none"`. `gemini-3.5-flash-lite` is told nothing when a turn asks for no reasoning (`thinking_off = {}`), and to think hard and send its thoughts when it asks for some. Both have 250,000 tokens of window, the free tier's tokens a minute for each of them that day, less than their own window of 1,048,576. A comment gives the Gemini models' limits as one free account had them, so that a reader sees why flash-lite is the one for more than a few questions a day. Tests read it and its plans file as they read the repository's own pair.

How it is used, which its files' heads say too: under `make dev`, copied to `config/local/`, which git ignores, with `ACTIO_MODELS_FILE` and `ACTIO_PLANS_FILE` in `.env` pointing at the copies, so that nothing tracked changes. Under `make up`, copied over `config/models.toml` and `config/plans.toml`, which the containers read: the image names those, and the stack passes on neither setting. That changes two tracked files, and the repository's own tests read `config/` as it is shipped, so they are run with the shipped pair back. The page asks the default model and has no way yet to choose another, so a cloud model is chatted with in the page by making it the default in the copy; `GET /api/models` lists them all, and a turn's request may name one.

**Tests:** the client's tests replay cassettes of the two providers, as Ollama's do, from `packages/llm/tests/fixtures/groq/` and `gemini/`: an answer with reasoning and its times, the refusal of `"none"`, a tool call, a model it hasn't got, a made-up key and the list of models of Groq; an answer, reasoning unseen and counted whole, reasoning off, thoughts in several pieces, two tool calls at once, a model it hasn't got, a made-up key to the chat and to the list, and the list of models of the Gemini API. Of those, reasoning unseen and reasoning off are `gemini-3.6-flash`'s, of which the account had 20 requests a day, and the rest `gemini-3.5-flash-lite`'s. A test compares what the client yields with the cassette's lines, read apart from the client. `make test-cloud` sends the same requests to the real servers with the keys of `.env`, about fifteen, and `ACTIO_RECORD_CLOUD=1` records them again, all or one alone (`args="-k …"`). Five exchanges depend on the state of the account or the provider, and were written from the answers above, with a short request in place of a long one where it was long: Groq's 413 and 429, and the Gemini API's spent quota, its 503 before a stream and its 503 in the middle of one. They are never asked live. What is saved is tidied where it is written: no header of the request, and the organization's id, Groq's ids of a request and of a chat completion, and a thought's signature each replaced by a fixed stand-in. The Gemini API's ids of a chat and the tool calls' ids stay: they name no account. A test fails when a cassette holds an organization's id other than the stand-in, a thought's signature longer than it, or a header named `authorization`.

## Consequences

- **Easier:**
    - a model of either provider is a few lines in the models file, with its key in `.env`: the example has four;
    - an answer of the Gemini API's is charged for what it cost, and Groq's say how fast they were written, as Ollama's do;
    - the cassettes hold what the servers really sent, so a change to the client that would misread them fails a test, without a key or a network.
- **Harder:**
    - the client reads shapes it learned from two providers, in a format they each extend; a change on their side shows only when the cassettes are recorded again;
    - the models file has two more settings, and a model on Groq that is left without `thinking_off` fails every turn that asks for no reasoning;
    - a recording run counts against the free tiers, `gemini-3.6-flash`'s 20 requests a day above all, and the five exchanges that depend on the account or the provider can't be recorded on demand. An answer that broke off because its model was too busy is no recording, and is asked again alone.
- **Known, and left:**
    - **a thought's signature isn't sent back with a tool call,** which Gemini 3 asks for once tools are offered. No tool is offered to a model yet;
    - **a prompt larger than a Gemini model's window wasn't provoked,** so its refusal isn't known, and isn't recognised as an overflow;
    - **the Gemini API's refusal at a limit a minute was seen only for a model beyond the free tier,** whose limits are 0;
    - **Groq's message names the account's organization.** That is one more reason why a model error's text never reaches a log or a reader, and the cassettes hold a stand-in for it;
    - **a model that always reasons can't write a title.** A title gets room for 24 tokens ([ADR 0025](0025-titles-written-by-a-model.md)), and the thoughts of Groq's `openai/gpt-oss-20b` took all of it, told `"low"`: none of five titles came with 24 tokens, four with 64 and five with 128, of 46 to 89 tokens each. The conversation keeps its first line, with a warning in the worker's log. The example leaves titles with the shipped model, and says so; more room for a title from such a model is a change to the title job;
    - **the page's tokens a second is too high for an answer of the Gemini API's that reasoned.** The API says nothing of where the time went, so the page divides the answer's tokens by the time from its first piece to its end ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "an answer says what it took"), and the Gemini API reasons before it sends a first piece: an answer of 1,071 tokens that took 3.9 s from the question, 2.0 s of them before the first thought arrived, read 544 tokens a second, where 270 is nearer. Groq's rate is its server's own. Saying it right takes the count of the tokens that came before the first piece, from the client to the page;
    - **`gemini-3.5-flash-lite` was too busy for most of its answers with reasoning that day:** 11 of 17 were refused or broke off, 8 of them in the middle of the thoughts, at each level of thinking that was tried, and none of 12 answers without reasoning. The page says that the answer broke off, or that the model's server is too busy, and offers another try; an answer that broke off after its first piece is past the point where a second provider could take over;
    - a chain of providers, falling back from one to another, trying again, and the cloud's own timeouts come in the next steps.
- **How to reverse it:** the differences are each a few lines in one module, behind the same `ChatProvider` interface. An adapter of the Gemini API's own format would replace the Gemini models' provider kind in the catalog, and leave Groq's as it is.

## Measured

On 2026-11-25, with the maintainer's two free keys. The rows of the tables above are from some forty single requests to the two servers, most of them made before anything was built. A first recording run (`ACTIO_RECORD_CLOUD=1 make test-cloud`), at 09:15 UTC by the answers' own times, then made the fifteen exchanges that are asked live in 15.9 s, every test passing on its first answer; its cassette of thoughts was `gemini-3.6-flash`'s, and was replaced. Once that model's 20 requests a day were known, the thoughts were asked of `gemini-3.5-flash-lite` alone (`args="-k sends_its_thoughts"`), three times, the last at 09:38 UTC: the first two broke off in the middle of the thoughts, after one piece and after two, each with the 503 of plain lines above, and the third is the cassette. The recordings took 3 requests to `gemini-3.6-flash` in all.

What the cassettes hold, and three of the single requests beside them:

| Exchange | What came back |
|---|---|
| Groq, `openai/gpt-oss-120b`, told `"low"`, the capital of France | Four pieces of reasoning, then the answer in seven pieces. Prompt 96 tokens, completion 21, of which 5 reasoning, total 117. In seconds: queue 0.053, prompt 0.014, completion 0.044, total 0.059; to the client, 14 ms to read, 44 to write and 111 in all, so 477 tokens a second |
| Groq, the same model, asked to call the weather tool for Paris and for Rome at once | Reasoning, then one call, for Paris alone, with `index: 0`, and `finish_reason: "tool_calls"`. Prompt 151, completion 39, of which 12 reasoning |
| Groq, `"none"` | 400, as above |
| Groq's list of models | 11 models, the two above among them |
| The Gemini API, `gemini-3.5-flash-lite`, the capital of France | The answer in two pieces. Prompt 24, completion 7, total 31: no reasoning |
| `gemini-3.6-flash`, asked when a train that leaves at 9:40 and takes 95 minutes arrives, with reasoning and nothing more | The answer in one piece, no thought sent. Prompt 38, completion 11, total 204: 166 tokens counted, where `completion_tokens` said 11 |
| The same, with `"none"` | Prompt 38, completion 11, total 49: no reasoning |
| `gemini-3.6-flash`, a seating puzzle, told to send its thoughts: a single request, no cassette | Three thought pieces, the first opened with `<thought>`, then the answer in eight pieces, the first opened with `</thought>`. Prompt 69, completion 173, total 1,584: 1,515 tokens counted |
| `gemini-3.5-flash-lite`, the same, told to think hard and send its thoughts, the third time | Four thought pieces, the first opened with `<thought>`, then the answer in twelve pieces, the first opened with `</thought>`. Prompt 69, completion 276, total 1,956: 1,887 tokens counted, where `completion_tokens` said 276. A right seating, every rule checked |
| `gemini-3.5-flash-lite`, the same puzzle and the same telling, with room for 64 tokens: a single request, no cassette | `finish_reason: "length"` after 3 tokens of answer, and no thought sent. Prompt 69, completion 3, total 129: 60 tokens counted, 57 of them reasoning. So the output limit holds the reasoning too, and an answer can't cost more than its limit |
| `gemini-3.5-flash-lite`, the two cities | Two chunks, a whole call in each, with ids of their own and no `index`, then `finish_reason: "stop"` |
| Groq, `openai/gpt-oss-20b`, a prompt of 1,817 tokens with room for 7,000 more, 8,817 in all against 8,000 a minute: a single request, no cassette | Answered. The same model refused a prompt of 5,035 tokens while 3,171 of the minute's were used. So Groq admits a request by its prompt alone, by a count of its own (it said 5,055 and 5,085 of that prompt), and takes what the answer used afterwards. The request before that one had used 5,050 tokens, 1,792 of them served from Groq's cache, and under a second later 3,171 counted as used: what the cache serves seems not to count |
| The Gemini API's list of models | 65, each named `models/…` |

**Mistakes planted on purpose.** After the first build, 64 mistakes were planted one at a time in a scratch copy of the tree, and the tests that should notice each were run: 52 failed a test. Of the other twelve, one was no mistake (a line that no 5xx reaches), one was never planted, one changes only the provider's name in an error's text, which nothing reads, and nine were rules that no test held:

- a piece marked otherwise than as a thought stays text;
- a call without an `index` that comes after the calls were given out;
- a wait in a refusal's body that isn't plain seconds;
- the bound on the lines kept from a stream, and the comments that aren't among them;
- the short patience with which a cloud model's status is asked;
- what is taken out of a recording as it is written, the organization's id and a thought's signature;
- the replay's check that the client still sends the recorded request.

Each got a test, in one round of fixes with the review's findings. The review's own must-fix was a time in a usage too large to hold, which raised an error that is no `LLMError`: the range check above is its fix. On the final tree, 71 mistakes were planted and 70 failed a test: the provider's name in an error's text is the one left.

**On the real page,** the whole stack built from this tree, with the example's files and a cloud model as the default, one guest in a real browser:

| What was asked | What the page showed |
|---|---|
| Groq's `openai/gpt-oss-120b`, the capital of France, no reasoning asked for | A short thought, folded, and the answer, 0.9 s after the question. Under it "first word after 330 ms" and 52 credits; under the box "134 of 8,000 tokens". 121 tokens read and 21 written |
| The same model, 150 words on a derailleur, reasoning asked for, told `"high"` | The answer cut short after about 100 words, with "The answer reached the longest a single answer may be": 2,048 tokens written in 4.3 s, 7,799 characters of them thoughts that counted the answer's words one by one. "475 tokens a second" |
| The same, told `"medium"`, twice | Whole answers, of 222 and 267 tokens, in 0.9 s each: "473 tokens a second" and "467 tokens a second" |
| `gemini-3.5-flash-lite`, the capital of France, no reasoning | The answer and no thought, "first word after 2.4 s", 22 credits, "64 of 250,000 tokens". The conversation's title, written by the same model in a title's 24 tokens: "Capital of France" |
| The same model, the seating puzzle, reasoning asked for, six times | Four times "The answer broke off", with the thoughts so far kept; once "The model's server can't be reached, or is too busy", before anything came; once the thoughts, folded, and the answer, "Eli, Dua, Ada, Ben, Cem", with no tag in either: 108 tokens read, 1,071 written |
| Groq's `openai/gpt-oss-20b` as the model for titles | No title: "its model wrote nothing to make a title of" in the worker's log, and the conversation kept its first line |

No request of the page's was refused, and no script on it failed, in any of them.

## Revisions

### 2026-11-25: the example's models have their own windows, and say their tokens a minute

The decision gave Groq's two models "8,000 tokens of window: the free plan's tokens a minute, which a request may not exceed", and the Gemini API's two 250,000 for the same reason: the models file had one number for how much a model takes. It was written so because the file had no other place for the figure, the line under the chat's box then said how much room a conversation has there, and these servers are sent nothing of a model's window.

The window is read for one thing that is recorded, though: which limit an answer reached is told by the window of its request, and with 8,000 an answer cut at its longest size could be recorded as one that filled the window. Since [ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md) a model says its tokens a minute in a key of its own, `tokens_a_minute`, and the example's `context_window` is each model's own: 131,072 for Groq's two, 1,048,576 for the Gemini API's two, with 8,000 and 250,000 as their tokens a minute. The line under the chat's box reads as before, "of 8,000 tokens" and "of 250,000 tokens": `GET /api/models` gives the smaller of the two figures.

### 2026-11-27: a cloud model is chosen in the page

The decision said of the example that "the page asks the default model and has no way yet to choose another, so a cloud model is chatted with in the page by making it the default in the copy". The page has a way now: the first button under the box opens a list of the models on offer, and the reader's choice is the browser's, for every conversation ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)). `default` in the copy decides which model a new browser starts with, and nothing else of the example changed. Its two files' heads say so.

### 2026-11-28: a program's tools are offered to a model, and a thought's signature still isn't sent back

"No tool is offered to a model yet", under "Known, and left", no longer holds: a chat completion of the developer gateway's offers its program's tools to the model, and hands the model's calls on ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md)). The client writes a call required as `tool_choice`, which Groq's layer and the Gemini API's take. A thought's signature still isn't read or sent back: asked on 2026-11-28, `gemini-3.5-flash-lite` refused a call sent back with its result, with the tools and without, HTTP 400, "Function call is missing a thought_signature in functionCall parts". So a program's loop through the Gemini API ends at its second request, as a request its model's server refused, until the client sends the signature back.

### 2026-11-29: a thought's signature is read with its call, and sent back to a model that wants it

"A thought's signature isn't sent back with a tool call", under "Known, and left", no longer holds ([ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md)). What changed of this decision:

- **The client reads it, always,** leniently, as it reads every shape: from a call's fragment, `extra_content.google.thought_signature`, a string that isn't empty, kept with the call (`ToolCall.signature`), the first one seen of a call in several fragments. Anything else there is none, and no error. One on a delta that is no call's, as an answer in words has on its last chunk, is passed over, as before.
- **It writes it only when its caller says so:** `thought_signatures`, false unless told. Then each earlier call is written with its own signature in the same place, and the first call of an answer that has none, as another server's model made it, with Google's stand-in, `skip_thought_signature_validator`; a later one without a signature as it was. Not told, nothing of it is written, and every request recorded before is written as it was.
- **The models file says which models want it,** as it says what a model is told about reasoning: `thought_signatures = true` on a model of an `openai-compatible` server, a boolean, refused on an Ollama model. The example sets it on both of the Gemini API's models, and on no other.
- **The cassettes:** the request is tidied as it is written too, each thought's signature in it replaced by the cassettes' stand-in, but for Google's own, which stays as the client wrote it; and live, the client reads the server's answer as it came, only what is written down being tidied, so that a loop's next request sends back what the answer before it gave, which the server would refuse a stand-in for. The check of the cassettes fails at a request's signature longer than the stand-in that isn't Google's. Three exchanges of `gemini-3.5-flash-lite`'s were added, the loop's second request, a call it didn't make sent back with the stand-in, and the same without it, refused, and the two calls at once were recorded again with the loop's first: `make test-cloud` asks about nineteen requests where it asked about fifteen.

### 2026-11-29: Groq's refusal of an answer for its use of tools is read by its code

Asked with a stream, Groq's layer refuses an answer that didn't use the request's tools as the request said after it is written: HTTP 200, the model's thought, and its words where it wrote any, then a line `event: error` whose data is an error with `code` `tool_use_failed`, and the end of the stream, with no finish, no usage and no `[DONE]`. Seen on 2026-11-29 for a call required and not made, for a call where no tool was offered, and for a call its tool's schema doesn't take, each with a message of its own under that one code, and as `failed_generation` the call the model made, or nothing where it made none ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a provider's refusal of an answer for its use of tools is read where it comes"). The client used to read every error event as an answer that broke off. Now an error event whose `code` is the string `tool_use_failed` is `ToolUseFailedError`, by the code alone, its text the provider's name and the server's message, never `failed_generation`; any other error event is an answer that broke off, as before, and a refusal at the door, a 400 with that code, a request refused, as before.

**The cassettes:** a sixth exchange that is never asked live, since it depends on what the model chose to write, an answer in words where a call was required: Groq's `openai/gpt-oss-20b`, asked to call a tool of "Say hello in one word.", its thought and words, then the refusal (`groq/tool_not_called.json`). It was written from that day's answer, by the tests' own recorder, which tidied it as it tidies a recording. `make test-cloud` asks as many requests as before.

### 2026-12-01: a time to a first word measured here held a handshake

Until this date the client opened a new connection to a provider for every question, and for every model asked in another's place: it left an answer at its `[DONE]` line, before its body's end, and the HTTP client closes the connection of a response that wasn't read to its end ([ADR 0007](0007-local-models-through-ollamas-native-api.md), revision "a connection to a model's server is kept"). So a time to a first word measured in this record, the page's "first word after 330 ms" from Groq and "after 2.4 s" from the Gemini API among them, held a TCP and a TLS handshake with the provider, unless a small call, such as the ask about a model's status, had left a connection in the 5 seconds before: nothing recorded then says which. A handshake took 61 to 119 ms at Groq and 123 to 177 ms at the Gemini API on 2026-12-01. Now the body is read to its end, and a connection is kept for the next request, 60 s at the most.

### 2026-12-03: an answer that broke off says that nothing more came

"The page says that the answer broke off", under "Known, and left", of `gemini-3.5-flash-lite`'s answers cut in the middle of their thoughts: its words were "The answer broke off: the connection to the model was lost.", where the Gemini API had said that its model was too busy. They are now "The answer broke off: nothing more of it came from the model's server. Try again in a moment.", for every cause of an answer that broke off ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md), revision of this day).

### 2026-12-03: the page's tokens a second is counted from the first piece on

"The page's tokens a second is too high for an answer of the Gemini API's that reasoned", under "Known, and left", no longer holds. The Gemini API's layer states a running count on every chunk of a stream, its thoughts included; the client hands on the one it stated with the answer's first piece (`Finish.first_piece_tokens`), the turn keeps it, and the page divides the tokens written after the first piece by the time from it to the end ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "how fast a model wrote is counted from its first piece on", which has the measurements). That sentence's "544 tokens a second, where 270 is nearer" took the time from the question, so its 270 was too low: measured on 2026-12-03, chunk by chunk, the rule before read 14 to 18 % too high where the thoughts were shown, and 7 to 8 times too high where they were unseen. Groq's rate is its server's own, as before.

### 2026-12-03: `gemini-3.6-flash` is given two minutes to begin, and what a whole answer took

The example gives `gemini-3.6-flash` a table of the Gemini API's of its own, at the same address with the same key, and 120 seconds to begin an answer, where its other cloud models keep 30 ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision of this day). And `make preflight` takes a question its provider says nothing to for 30 seconds for no failure ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision of this day).

What a whole answer took, which "Measured" above doesn't have: on 2026-12-01, each answer at the example's `max_output_tokens` for its model, Groq's `openai/gpt-oss-20b` 2.35 to 2.61 s in six answers and its `openai/gpt-oss-120b` 4.38 to 4.65 s in seven (2,048 tokens each); `gemini-3.5-flash-lite` 40.83 to 47.73 s in four answers (8,192 tokens); `gemini-3.6-flash` 87.7 s, once, of which 32.2 s before it began (8,188 tokens, without reasoning; with reasoning none of four tries was answered that day). Each keeps the client's 300 seconds for a whole answer, and the example's comment says these times.

### 2026-12-06: a request's instructions are sent as one, before the conversation

The client wrote each instruction of a request, every neutral `System`, as a message of the role `system` at its place among the others, which this record didn't say: nothing asked a model with more than one until the developer gateway. That no longer holds ([ADR 0047](0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)). Asked on 2026-12-06, which the tables above don't have, the Gemini API's layer keeps one place for instructions, and the last `system` or `developer` message of a request takes it, the others dropped without a word: two instructions as they stood were read as the later one alone, and joined into one message, both were, by its count of the tokens read and by the answers. Groq's layer read and followed each either way. The client now sends every `System` of a request as one message of the role `system`, first, their contents in their order with a blank line between, for every model. A request with one, first, is written as before, and no cassette was recorded again.

### 2026-12-09: a prompt larger than the window, the refusal at a minute's limit, and flash-lite's reasoning, each seen since

Four sentences of this record were looked at since, with one account's free key, on a MacBook Pro (M1 Pro, 16 GB): on 2026-12-01, on `0273673`, and on 2026-12-09, on `0c52cc4`. Each request was sent straight at the Gemini API, with the body the repository's own client writes for the example's model, and read by its own parser, a refusal by its own rule, by scripts outside the repository. Times are UTC.

**A prompt larger than the window is refused as the minute's tokens, on a free account.** "Known, and left" says: "**a prompt larger than a Gemini model's window wasn't provoked,** so its refusal isn't known, and isn't recognised as an overflow;". Provoked twice on 2026-12-01, at `gemini-3.5-flash-lite`, whose window is 1,048,576 tokens, each prompt counted by the Gemini API's own `countTokens` before it was sent: one of 1,100,062 tokens at 19:46:07, the minute clear, refused after 6.6 s with a 429 for the minute's input tokens, "retry in 46.3s"; and one of 1,133,397 tokens at 19:50:29, the same after 24.6 s, "retry in 6.8s". The free tier's 250,000 tokens a minute are a quarter of the window, and the limit is what the refusal names, so the window's own refusal can't be reached on the free tier. By the client's rule the refusal is a `RateLimitedError` with a wait, not a `ContextOverflowError`: the sentence's second half holds. `countTokens` counted both without a word. Through Actio these two wouldn't have reached the Gemini API: the proxy refuses a body over 2 MB on the API's routes (`deploy/caddy/Caddyfile`), and these were 3.1 MB. The model's room doesn't keep such a request away by itself: a request larger than every ready model's room is asked all the same, unless every one's provider said to wait ([ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md), revision "a provider's word refuses for now a request no model has room for; a guess still doesn't"), and nothing stands in for either of the example's Gemini models.

**The refusal at a minute's limit.** "Known, and left" says: "**the Gemini API's refusal at a limit a minute was seen only for a model beyond the free tier,** whose limits are 0;". That was overtaken the day it was written. [ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)'s revision "a model is asked once more, and a server says how long it may take to begin", written later that day, has under "Measured" `gemini-3.5-flash-lite` refused at its fifteen requests a minute: "Please retry in 49.846993202s", a `retryDelay` of `49s`, and no `Retry-After` header. Since then:

- **2026-12-01, the same model, twenty short questions half a second apart at 19:41:55:** sixteen were answered, and the 17th to the 20th refused, 429, `RESOURCE_EXHAUSTED`, "limit: 15, model: gemini-3.5-flash-lite, description: Generate content requests per minute limit exceeded on Free Tier. … Please retry in 56.219024894s.", with a `QuotaFailure` whose `quotaId` is `GenerateRequestsPerMinutePerProjectPerModel-FreeTier` and `quotaValue` "15", and a `RetryInfo` of "56s". No `Retry-After`, and no header states a limit. The four waits, 56.2, 56.0, 55.4 and 54.9 s, all end at 19:43:00: the Gemini API names the time to the next minute by the clock;
- **2026-12-09, `gemini-3.6-flash` at its five requests a minute:** seven short questions half a second apart from 14:34:45. Four were answered, in 0.9 to 2.8 s, and three refused within 0.13 to 0.34 s: 429, `RESOURCE_EXHAUSTED`, the body naming `GenerateRequestsPerMinutePerProjectPerModel-FreeTier`, `quotaValue` 5 and "limit: 5, model: gemini-3.6-flash", and waits of 13.1, 12.7 and 11.5 s, each to 14:35:00, the next minute by the clock; no `Retry-After`. The count is not exact to the request: in the clock minute 14:34 six requests were sent and answered, a tool loop's two and four of the seven, the fourth of those four sent after two had been refused. The client read each refusal as one for now, with its wait (`RateLimitedError`, 13, 12 and 11 s).

That Actio believes the wait named, and keeps the model out for it, is in [ADR 0030](0030-the-providers-budgets-are-counted.md)'s revision of this day.

**flash-lite wasn't too busy to reason on 2026-12-01, and what reasoning at the example's level costs.** "Known, and left" says: "**`gemini-3.5-flash-lite` was too busy for most of its answers with reasoning that day:** 11 of 17 were refused or broke off, 8 of them in the middle of the thoughts, at each level of thinking that was tried, and none of 12 answers without reasoning." Asked again on 2026-12-01, from 19:37:42 to 19:41:17, with reasoning and without in turns, one sum of one line, a prompt of 69 tokens: 17 of 17 answers with reasoning came, and 12 of 12 without. That is one day beside another, not a trend.

| | First piece | First words | Whole | Tokens written |
|---|---|---|---|---|
| with reasoning, 17 | 1.1 to 2.3 s | 5.2 to 21.2 s | 5.8 to 21.8 s | 2,097 to 7,953 |
| without, 12 | 0.5 to 4.6 s | the same | 1.3 to 5.6 s | 173 to 353 |

Told to reason as the example's `thinking_on` tells it, `thinking_level` "high", it spent 2,097 to 7,953 tokens on that one-line sum, and wrote 179 to 597 characters of answer. An answer's `max_output_tokens`, 8,192 in the example, holds the reasoning too: none of the 17 was cut, and the longest came within 239 tokens of it. The figures are that question's. The example keeps "high".

**`gemini-3.6-flash` answered with reasoning, once.** The revision "`gemini-3.6-flash` is given two minutes to begin, and what a whole answer took" says of an answer at the example's longest: "with reasoning none of four tries was answered that day". On 2026-12-09 at 14:27:27 the model answered one request with reasoning, as the example's `thinking_on` asks for it: not an answer at its longest, but a sum to work out and a tool to call. Its status and first piece came after 52.4 s, and it was over after 57.3 s: 127 tokens read and 950 written, a thought of 517 characters shown, and the call.

**Still not measured:** which level of thinking is right for flash-lite: no level but "high" was asked on 2026-12-01, and on 2026-11-25 the model was too busy for most of its answers at each level tried; and a whole answer of `gemini-3.6-flash` at the example's longest with reasoning. **Still not seen:** what a paid account is told for a prompt larger than the window.
