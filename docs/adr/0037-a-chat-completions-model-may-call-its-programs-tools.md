# 0037. A chat completion's model may call its program's tools, which Actio passes on and never runs

- **Status:** accepted
- **Date:** 2026-11-28

## Context

`POST /v1/chat/completions` answers a program's messages whole ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)) or streamed ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md)), and refused tools by name: `tools`, a message of role `tool` and an earlier answer's `tool_calls`. `tool_choice` was passed over, whatever it said, and a model's call of a tool was its failure. Every agent is built on one loop: the program offers its own tools to the model, reads the model's calls of them, whole or as they are written, runs them itself, and sends each result back in its next request, after the answer that called it. This decision is that loop. Actio runs no tool.

What the choice had to fit:

- **Everything else of a chat completion holds,** byte for byte where no tool is involved: the order before a model is asked and each refusal on the way, the credits held for the key's account and counted when the request ends, the relay's record in the usage ledger alone, the runner, the hang-up, the shutdown, the log, and every recorded transcript.
- **The model clients speak tools already,** in the neutral format: a tool offered (`ToolSpec`), a call (`ToolCall`, its arguments read), an earlier answer's calls (`Assistant.tool_calls`) and a tool's result (`ToolResult`). The OpenAI-compatible client joins a call's fragments and yields each call whole, at the chunk that ends the answer; Ollama and the Gemini API send a call whole. Ollama links a result to its call by the tool's name, not by an id.
- **A call is something handed on** for the walk down a chain of models (`actio_llm.hands_on`, [ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)): after one, no model is asked in another's place.
- **What each server does with a call that is required, or not wanted** ("Measured"): Ollama's own API reads no `tool_choice`; Groq's layer refuses an answer that didn't call as asked, once it is written, a 400 for an answer asked whole and an error event at the end of a stream, after the model's words; the Gemini API's honours `"required"`, a named tool and `"none"`. Told `parallel_tool_calls: false`, Groq's layer gave one call where two were asked for, and the Gemini API's gave two. And the Gemini API refuses a call sent back with its result, without the thought's signature its call carried, which the client neither reads nor sends.
- **What OpenAI's SDKs need of a call** ("Measured"): in a stream, a call's chunk needs `index`, `id` and `type`; a whole answer with `content` `""` and `tool_calls` is read by both; and what a program hands back of it, the SDK's own message object, has `content` `""`, and the model's `reasoning` beside its calls.
- **JSON that Python reads and can't write back** ("Measured"): `NaN`, `Infinity` and `1e999`, which it makes infinite; half a surrogate pair, which no UTF-8 holds; and JSON nested 5,000 deep, which its `json` reads and writes and a walk of Actio's own by recursion doesn't. A tool's schema and an earlier call's arguments are such JSON, passed on as they came, below the sixteen levels `Body` looks through, or inside a string.
- **One person maintains it:** no new dependency, no setting, no migration.

## Options considered

**How a call is handed on** (decision 6):

1. **In fragments, as they come,** as OpenAI's API streams a call.
    - Con: the model clients parse a call before they yield it, Ollama and the Gemini API send one whole anyway, and a program whose answer broke off would be left with half a call.
2. **Whole, one call a chunk.** Chosen.
    - Pro: both SDKs read a call that arrives whole in one chunk, with `index`, `id` and `type`, by `create(stream=True)` and by their `stream()` helpers ("Measured"), and a program never has half a call.
    - Con: a stream says nothing while a long call is written.

**What `tool_choice` does** (decision 3):

1. **Passed on alone,** for each server to make of what it does.
    - Con: Ollama reads none, and Groq's refusal is its own, an error at the end of the model's stream: a call required would hold for some models of a chain and not for others, and a program couldn't tell.
2. **Refused where a server can't do it.**
    - Con: which can't is known of Ollama alone, by a measure of one version; a model on it could never be asked for a call that is required, and a stand-in on another server would be passed over for nothing.
3. **Passed on, and the answer checked here once it has ended,** everything of it handed on as it came. Built first, and dropped.
    - Pro: a stream is as without a requirement until its end.
    - Con: **it gave a stream's words away.** A model that answered in words had streamed every one of them before the request failed, which costs nothing: a program could have the words of a model that reads no `tool_choice`, as Ollama's, for nothing, by asking for a call it never got.
4. **Passed on, and nothing of the answer handed on before the call required.** Chosen.
    - Pro: whoever answered, a program gets what it asked for, or an error that says so and gave it nothing; what it was given is always counted. A server that honours it is told.
    - Con: with a call required, what the model thought and wrote before its call reaches the program only with the call, all at once.

**What `"none"` does** (decision 2):

1. **Passed on** with the tools.
    - Con: Ollama reads no `tool_choice`, and a model shown tools may call one.
2. **The tools left out of the model's request.** Chosen.
    - Pro: every server holds it, the guess at the prompt doesn't count tools the model isn't shown, and nothing is asked of whether the model can call any.

**What `parallel_tool_calls: false` does** (decision 4):

1. **Passed over.**
    - Con: a program that asked for one call reads three, and runs them.
2. **Passed on** to the model's server.
    - Con: the Gemini API made two calls where it was told one, and Ollama's API has no member for it ("Measured").
3. **Cut here:** the first call kept, the others dropped. Chosen.
    - Pro: it holds whoever answered, and costs nothing to say.

## Decision

**A chat completion's model may call the tools its program offers: they are passed on to the model, in its request, and its calls are handed on to the program, each whole, in the whole answer's message or in a chunk of its own. A call required by `tool_choice` is passed on, and nothing of the answer is handed on before it: an answer without it fails, having given nothing. `"none"` shows the model no tools; `parallel_tool_calls: false` keeps the model's first call. Actio runs no tool, and the log says nothing of one.**

**1. `tools`** (`ChatCompletionRequest`, each model a `Described`, each member described for a reader of the API): a list of at most 128, each `{"type": "function", "function": {"name", "description", "parameters", "strict"}}`. Empty, `null` or left out: no tools, as before.

- **A `type` other than `function`,** such as OpenAI's `custom`, is refused by name: 400, `param` `tools[i].type`.
- **`name`:** 1 to 64 letters, digits, `_` and `-`, OpenAI's own rule, as the form's rule: the body's 400, with its `param`. No two tools of one name: 400, `param` `tools[i].function.name`, of the second.
- **`description`:** a string, optional; none is `""` in the neutral format.
- **`parameters`:** an object, optional, passed on as it was sent. Left out or `null`, the tool takes no arguments, `{"type": "object", "properties": {}}`. What a model's server makes of a schema it doesn't like is that server's refusal.
- **`strict`, and any other member,** is passed over: nothing here holds a model's arguments to the schema, and the description says so.

**2. `tool_choice`,** typed, so its form is checked:

- `"auto"`, `null` or left out: the model decides;
- `"none"`: **the tools aren't offered to the model at all.** Its request has no tools, the guess at the prompt doesn't count them, and decision 8 isn't asked. A model that calls one all the same has called a tool nobody offered it, its failure as before;
- `"required"`: the model has to call a tool; `{"type": "function", "function": {"name": …}}`: it has to call that one. A name no tool of the request has, or either with no tools: 400, `param` `tool_choice`;
- any other object, `allowed_tools` or `custom` among them, is refused by name, 400, `param` `tool_choice`; any other string is the form's 400.

**3. A call that is required is passed on, and the answer is held to it here.**

- **The neutral `ChatRequest` gains `must_call`,** a `MustCall` whose `tool` names the tool, or with `None` any of those offered: a tool may be called `required` itself. `__post_init__` refuses it without tools, and a tool named that isn't among them, as it refuses two tools of one name.
- **The OpenAI-compatible client writes it as `tool_choice`,** `"required"` or the named object, and nothing when a request has none: every request recorded before is written as it was. `tool_choice` is among its `OWN_MEMBERS`.
- **The Ollama client writes nothing for it:** its API has no such member. Where its body is made says so.
- **Whoever answered, the relay holds the answer to it, and hands nothing on before the call:**
    - with a tool named, a call of any other tool is dropped, before the named one's and after it: never handed on, never in `Relayed.calls`, not looked at, as a call dropped for `parallel_tool_calls: false` isn't, with one warning by the request's id that says how many, no name. `one_call` counts the calls kept, so with both the answer holds the named tool's first call;
    - until the first call that is kept, nothing is handed on: the pieces before it, a thought's and the words', wait in the relay, in their order, and go on with it, before it, as they came. From then on everything is handed on as it comes, as without a requirement;
    - an answer that ends without such a call fails the request. It ends `failed`, which costs nothing, as `relay.TOOL_NOT_CALLED`, `tool_not_called`, with one warning by the request's id, and the route answers 502, `param` `tool_choice`: "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or send `tool_choice` as "auto"." (a row of `gateway.FAILED` with its own words and `param`). **Nothing of it was handed on, so for a stream too it is the status, never an event after words:** what a program was given is always counted, and an answer that failed for want of its call gave it nothing. An answer cut at its server's time with something written is held to it as a completed one is;
    - a hang-up or a shutdown while pieces wait ends the request as it ends a whole answer's: `stopped`, with what was written counted by guess, and `interrupted`, which costs nothing. A model that fails after its call was handed on is the stream's error event, as any failure after something was handed on;
    - the walk is untouched: what it takes for handed on goes by what the model's client yielded (`hands_on`, `Walk.answered`), so no model is asked in another's place once the model wrote a word, waiting here or not, and the pieces handed on later name that model.

    Without `must_call` nothing waits, and every stream is as it was, byte for byte.

**4. `parallel_tool_calls`** (`bool | None`): `false`, **the first call the model makes is handed on, and any after it dropped,** with one warning by the request's id that says how many, and nothing else of them. `true`, `null` or left out: as many as the model makes. Nothing of it is sent to a model's server.

**5. The messages.**

- **An `assistant` message may hold `tool_calls`,** each `{"id", "type": "function", "function": {"name", "arguments"}}`, `id` and `name` strings that aren't empty, `arguments` a string. A `type` other than `function` is refused by name, `param` `messages[i].tool_calls[j].type`. `arguments` is JSON's text of an object, and empty text is no arguments, `{}`, as the model client reads a call; any other text, text that is no JSON or JSON that is no object, is the form's 400, `param` `messages[i].tool_calls[j].function.arguments`. Such a message needs no `content`: left out, `null`, `""` or parts are all taken. Without calls it needs it, as before. An earlier answer's `reasoning`, which the Python SDK sends back, is passed over, as any member beside these.
- **A message of role `tool` is a tool's result:** `tool_call_id`, a string that isn't empty, missing or empty a 400 with `param` `messages[i].tool_call_id`, and `content`, needed as any message's. **Its id is that of a call in an `assistant` message before it in the request,** matched exactly: otherwise the same 400. The neutral `ToolResult` takes its `name` from that call, the latest before it of that id. Nothing else of the order is checked: a call with no result, or two results for one call, are the model's server's to make of.
- **They are taken whether or not the request offers tools.** And the form of `tool_calls` and of `tool_call_id` is checked in every message, whatever its role, as every member's that the API knows: in a message they don't belong to, what they say is passed over, and a list of something else, or an id that is no string, is the body's 400, where before this decision it was passed over whole.
- **Still refused by name,** in words that say what to send instead: the role `function`, an earlier answer's `function_call`, and the request's `functions`.

**6. The answer.**

- **A call is handed on whole,** never in fragments.
- **Whole:** `message.tool_calls`, a list of `{"id", "type": "function", "function": {"name", "arguments"}}` in the order the model made them, **left out when the answer holds none,** as `reasoning` is, so that `whole.json` is as it was recorded. `content` stays a string, `""` when the model wrote no words.
- **`arguments`** is JSON's text, compact, its characters as they are, written here from what the model client read: not in the model's own spacing.
- **`finish_reason`:** `tool_calls` joins `FINISH_REASONS` and the two models' literals, from the ending's recorded reason, as the others are.
- **Streamed:** one chunk a call, `delta: {"tool_calls": [{"index", "id", "type": "function", "function": {"name", "arguments"}}]}`, all five each time, `index` counting the calls handed on from 0, in the order they came among the pieces. The first chunk is as before. A call begins the response as a piece does, its chunk names the model that writes, and the walk never moves on after one. With a call required, the response begins with the call, the pieces that waited for it before it (decision 3).
- **The relay knows nothing of HTTP or of OpenAI's form:** it hands each call on, as a `relay.Called` beside a `relay.Piece`, through `emit`, which it still never awaits, and returns them, made storable, in `Relayed.calls`.
- **A call's id, name and arguments are made storable where they come in,** the arguments at every level, the names of their members too (`actio.core.text.storable_json`). Arguments that JSON's text can't write again, a number that isn't one, or of more than `NESTED_AT_MOST` levels (decision 11), are the model's failure, `model_error`, 502.

**7. A call is handed on only when the model was offered tools,** by its own request. With none, `tools` empty or `tool_choice` `"none"`, a model's call is what it was, a `ProviderError`, `model_error`, 502. A turn is untouched: it offers no tools, and `answering.answer` and what `Answer.take` does for it are as they were.

**8. A model that can't call tools.** `ModelStatus` gains `tools: bool = True`: for a model on Ollama what its server says (`describe(...).can("tools")`), for any other `True`, and `False` for one that isn't ready, as `thinking` is. A request that offers tools to its model when **no ready model of its chain can call any** is refused 400, `param` `tools`, "This model can't call tools: leave `tools` out, or ask another model.", right after the refusal of reasoning asked of a model that can't, before anything is held. A model that can't, among others that can, is asked as any: its server refuses, and the walk moves on. `GET /api/models` doesn't say it, and no models file states it.

**9. What it costs.**

- **The guess at the prompt, made once, counts the tools offered to the model:** `prompt_tokens(messages, tools)`. The credits are held by it, and the room and the budgets looked at with it.
- **By the provider's count where it gave one that can be right.** A count that says nothing was written, beside an answer that holds a call, can't be right either (`believed`).
- **Without a count, by guess:** a call counts as its name and its arguments' text do, as `prompt_tokens` counts an earlier answer's (`actio_llm.call_tokens`), and a tool's and a call's JSON is counted with its characters as they are, never by its escapes ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision "the guess at what was handed on never fails an answer, and counts a call"). **An answer that is a call alone is never free** (`used`). For a turn both functions answer as before.
- **The model's budget likewise:** without a provider's count, what was handed on counts its calls too (`_Counted._more`).

**10. The log says nothing of a tool:** no name, no description, no argument, no result. Counts and kinds alone, by the request's id.

**11. JSON passed on is taken where it comes in** (`actio.api.openai_format`): a tool's `parameters`, and an earlier call's `arguments`, read from their text, are made storable at every level as the request's models take them, half a pair and U+0000 become U+FFFD, members' names too; and `NaN`, `Infinity` and `1e999`, at any level, are the form's 400 with its `param`: never an error of the model client's while it writes the body, nor a 500.

- **A fixed bound on depth:** `actio.core.text.NESTED_AT_MOST`, 100 objects and lists inside each other, the outermost one included, for a tool's `parameters` and an earlier call's `arguments` on the way in, one level more the form's 400 with its `param`, in words that say the bound, and for a model's call's arguments on the way out, its failure. `storable_json` counts the levels itself, and says "too deep" by that count (`TooDeepError`): never by Python's `RecursionError`, whose limit goes by where the walk was called from. Python reads 5,000 levels; no schema or arguments come near 100.

**12. Recorded transcripts,** beside the others in `apps/api/tests/fixtures/gateway/`, from a `lineup`, with known ids and the fixed clock: a thought, words, then one call, without its usage (`called.sse`); two calls and no words, with its usage (`called_twice.sse`); and `called.sse`'s answer asked whole (`called.json`). No file recorded before changed. Both SDKs read them.

**Tests:**

- **the route** (`apps/api/tests/test_gateway_api.py`), with scripted models (`lineup`): a call in a whole answer, exactly, its arguments compact and as they are, and the tools in the model's request in the neutral format; a stream that begins with a call, with its usage and without; calls among the pieces, in order, `index` 0 and 1; a call of a model offered no tools, `tools` empty or `tool_choice` `"none"`, the 502 of before, whole and streamed; the guess at the prompt with tools, without, and with `"none"`, in the ledger and in the credits held; what a request with tools, and a call, takes of its model's budget; a call alone, without a count, with a count of nothing written, and with one; no ready model that can call tools, 400 with `param` `tools`, nothing held, and the same request with `"none"` answered; a model that can't beside a stand-in that can, asked; a stand-in's call naming it, whole and streamed; a call's id, name and arguments made storable, whole and streamed, and arguments JSON can't write, the model's failure; a model that fails after a call, the stream's error event, and no stand-in asked; `parallel_tool_calls: false` with three calls, whole and streamed, and the log's count, and without it all three; a call required and words, whole and streamed, the 502 status with `param` `tool_choice` and no event, nothing held or counted, and the same script with `"auto"` streamed as ever; a thought and words before a call required, nothing sent while the model waits before its call, then all of it in order with the call, and what follows the call sent as it comes (`bare`); a named tool, another tool's calls dropped before it and after it, whole and streamed, with the log's count, and with `parallel_tool_calls: false` the named tool's first call alone; a program that hangs up while the words wait (`bare`); an answer cut at its time, whole and streamed; a model asked in another's place held to the call as the asked one is, in words and with the call; a shutdown, and a model that fails, while the words wait, each the status a whole answer gets and no stream; a model that fails after a call, whole as streamed; ids as Groq, the Gemini API and Ollama write them, and others, matched exactly; an earlier answer's calls with `content` left out, `null`, `""` and parts, two results for one call and a call with none; each new refusal by name, leaving nothing behind (the parametrized test); a tool or a choice of the wrong form; `NaN`, `Infinity` and `1e999` in a schema and in arguments, the bound and one level past it in each and in a model's call, and 5,000 levels, and arguments that are no object; half a pair and U+0000 below `Body`'s sixteen levels, and inside arguments; a program that hangs up after a call's chunk (`bare`); the relay by itself; and no line of the log with a tool's name, description, argument or result;
- **the model clients** (`packages/llm/tests`): `must_call` refused without tools and for a tool not offered; the OpenAI-compatible client's `tool_choice` in both forms, and none without; the Ollama client's body the same with a call required as without; a call counted as one sent back is;
- **the catalog** (`apps/api/tests/test_catalog.py`): what Ollama says of a model's tools, and `False` for a model that isn't ready;
- **the rule** (`apps/api/tests/test_unstorable.py`): `storable_json` at every level, to the bound and at it, a number JSON can't write, and one level past the bound, and 5,000, by its own count;
- **the recorded transcripts and OpenAI's SDKs** (`test_gateway_fixtures.py`, `test_gateway_sdk.py`, `apps/web/tests/contract/gateway-stream.test.ts`): each new file read chunk by chunk, the calls with their five members, by the `stream()` helpers, whose final message has the call as `called.json` read whole has it; and in process, the Python SDK's own message of a call sent back with its result, a whole second request, and a call required that wasn't made, its 502;
- **the description** (`apps/api/tests/test_api_description.py`): every new model and member described, an earlier call's arguments as a string, and the route's 400 and 502 saying the new cases;
- **end to end** (`apps/web/e2e/gateway.spec.ts`), with OpenAI's JavaScript SDK and the fake's `[[call: …]]`: a call in a whole answer, and the loop's second request, the call and its result sent back, answered with the fake's echo of the result; a call streamed, read by the `stream()` helper; and a call required of a model that answers in words, the 502 status, whole and streamed.

## Measured

On 2026-11-28, once it was built:

- **On the stack as `make up` runs it,** with the shipped config and its one model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, through the proxy, as an account put on `dev` for the look, with one tool offered (`get_weather`, a city):
    - **a question that needs the tool, whole:** 200 after 1.6 s, `content` `""`, one call with the id Ollama gave it and `{"city":"Izmir"}`, `finish_reason` `tool_calls`. The server counted 291 tokens read and 28 written, where the guess at that prompt was 116, and 25 without the tool: this model's template writes about 170 tokens of its own around a tool;
    - **the same, streamed, with its usage:** five events, the first after 0.86 s and the last after 0.89 s: the role, the call, the last chunk, the usage, `[DONE]`. The response began with the call;
    - **the call and its result sent back:** an answer in words, whole after 0.64 s ("The weather in Izmir right now is 18°C with light rain."), and streamed in 19 events, the first after 0.13 s;
    - **`tool_choice` `"none"`,** of the same question: words, and 22 tokens read, the tools not shown;
    - **a call required of "Say hello in one word.",** by `"required"` and by the tool's name, whole and streamed: each the 502 with `param` `tool_choice`, as JSON, the streamed one too, the two asked whole after 1.3 s and 0.3 s; no row in the ledger, the hold given back, and the log's line once for each. Required of the question that needs the tool: the call;
    - **two cities:** two calls; with `parallel_tool_calls: false`, the first alone, and the log's line that one was dropped;
    - **seven refusals before a model is asked,** two tools of one name, `NaN` in a schema, arguments that are no JSON, a result nobody called for, `functions`, a custom tool, a `tool_choice` nobody offered: each a 400 within 7 ms, with its `param`;
    - **OpenAI's Python SDK, with its retries as it ships them:** the loop whole, its own message object handed back with a result for the call (1.7 s, then 0.7 s), and by the `stream()` helper, which said `tool_calls.function.arguments.done` once and whose final message has the call; a call required and not made was its `InternalServerError`, 502, `param` `tool_choice`, and a result nobody called for its `BadRequestError`, `param` `messages[1].tool_call_id`. **Its JavaScript SDK:** the `stream()` helper's final message with the call, the same event once, and the second request answered;
    - **the ledger:** fifteen rows for the fifteen answers, and none for the four 502s and the eight 400s. A request with the tool and a call cost 101 credits, and 37 with 287 of its 291 tokens read from the server's cache;
    - **the log:** in the fifteen minutes of the look, no line of the API's or the worker's held the tool's name, a city or the result.
- **With the cloud example's pair of files,** four requests to Groq's `openai/gpt-oss-20b` and three to the Gemini API's `gemini-3.5-flash-lite`, through the stack:
    - **Groq:** the loop whole, the call after 0.86 s with the model's thought beside it, and the answer to the result after 0.41 s; streamed, twelve events, the first after 0.46 s and the call after 0.64 s. It counted 138 tokens read for the prompt guessed at 116. A call required of "Say hello in one word." was the 502 of an answer that broke off (`answer_interrupted`), as a status, nothing of it handed on: Groq's own refusal, at the end of its stream;
    - **the Gemini API:** the call after 1.0 s, 67 tokens read; the call and its result sent back, 400, "The model's server refused the request." (`model_refused`), its server's refusal for the signature; and a call required of "Say hello in one word." was honoured, a call.
- **Mistakes were planted,** one at a time, in a scratch copy of the tree: 99 in the relay, the route, the format, the rule for JSON passed on, the catalog, the counting and the model clients, against the tests that should notice, and 8 in the three recorded transcripts, against the fixtures' comparison, the Python SDK's reading alone, and the JavaScript SDK's. 106 failed a test at once. One failed nothing: a result of two calls of one id, named by the first call and not the latest, which got its test (a server that gives its calls no ids has them numbered from 1 in each answer). Three of the 99 are the cases the review found without a test, a model asked in another's place not held to the call, and the words that waited handed on at a shutdown and at a model's failure: each was planted once its test was written, and failed it. The guess as it was, raising on half a surrogate pair, failed the two new tests of it.
- **On the final tree:** `make lint`, 25 checks; `make test`, 3,052 Python tests, 8 skipped, and 939 of the web app's; `make build`; `make e2e`, 105.
- **Not measured:** a loop of several steps with a cloud model's stand-in answering one of them; a call of more than a few tokens, such as a file's whole text, whose chunk comes only when it is whole; and Groq's layer with `parallel_tool_calls: false` more than once.

On 2026-11-28, before the step was built:

- **Ollama 0.40.16, its own API (`/api/chat`), `qwen3.5:4b-q4_K_M`:** `tool_choice` is not read at all. With the tools offered, "Say hello in one word." was answered in words with `"required"` and with a named tool as without either, and "What is the weather in Izmir right now?" was answered with a call with `"none"` as without it. Without the tools the same question was answered in words. A call and its result sent back were answered in words, with the tools and without them.
- **Groq, `openai/gpt-oss-20b`:** the loop works as the client writes it. An answer that doesn't do what `tool_choice` says is refused once it is written. Asked whole: `"required"` and a named tool, when the model answered in words, were HTTP 400, `code` `tool_use_failed`, "Tool choice is required, but model did not call a tool", the error carrying the model's own words as `failed_generation` ("Hello", "Hi."); `"none"`, when the model called, HTTP 400, "Tool choice is none, but model called a tool", with the call it made as `failed_generation`. **Asked with a stream, as the model client asks,** `"required"` was HTTP 200: the role, ten pieces of a thought, two of words, and then a line `event: error` with the same error as its data (`tool_use_failed`, and `"status_code": 400`). So through the client it is an answer that broke off (`StreamInterruptedError`), after a thought and words. `parallel_tool_calls: false` gave one call where two were asked for, in the one request sent.
- **The Gemini API, `gemini-3.5-flash-lite`:** `"required"`, a named tool and `"none"` were each honoured. `parallel_tool_calls: false` was not: two calls. A call sent back with its result was refused, with the tools and without: HTTP 400, "Function call is missing a thought_signature in functionCall parts". Its call carries `extra_content.google.thought_signature`, which the client neither reads nor sends.
- **OpenAI's SDKs, the versions in the repository (Python 3.46.0, JavaScript 7.65.0),** each at a transport that replays a candidate answer:
    - a call that arrives whole in one chunk, `{"index": 0, "id": "call_1", "type": "function", "function": {"name": "get_weather", "arguments": "{\"city\":\"Paris\"}"}}`, after the first chunk as it was (`role`, `content: ""`) and before a last chunk with `finish_reason: "tool_calls"`, is read by `create(stream=True)` and by both `stream()` helpers: the final message has the call, and each helper says `tool_calls.function.arguments.done` once a call. Two calls, each in a chunk of its own, `index` 0 and 1, likewise; so are a thought and words before a call, and the usage chunk after;
    - a call's chunk needs all of `index`, `id` and `type`: without `index` both helpers fail (Python `TypeError`, JavaScript "invalid tool call index"); without `type` the JavaScript helper throws "tool call snapshot missing `type`" and the Python one says no event of the call; without `id` the JavaScript helper makes one up and the Python one has `None`;
    - a call followed by the stream's error event is an `APIError` in both, as for words;
    - a whole answer with `content: ""` and `tool_calls` is read by both; handed back by the program as the SDK's own message object, it is sent as `{"role": "assistant", "content": "", "tool_calls": [{"id", "type": "function", "function": {"name", "arguments"}}]}`, with `content: null` when the answer said `null`, and with `reasoning` when the answer had one.
- **JSON that Python reads and can't write back:** `json.loads` takes `NaN`, `Infinity` and `1e999`, which becomes `inf`, and `json.dumps(..., allow_nan=False)`, which is how `httpx2` writes a request's body, raises `ValueError` for each. `json.loads('"\\ud800"')` is half a surrogate pair, and `.encode()` raises `UnicodeEncodeError` for it. JSON nested 5,000 deep is read and written by the `json` module, and a function of Actio's own that walks it by recursion raises `RecursionError` at about 1,000.
- **What the framework does with a deep body,** in a probe with FastAPI 0.162.0, pydantic 2.14.3 and Starlette 1.10.0: a tool's `parameters` 1,000 and 5,000 levels deep reached the route, through `Body`, which looks sixteen down, and pydantic, which reads an `Any` without walking it; 50,000 levels was the framework's own 400, "There was an error parsing the body", its `json.loads` having given up. `NaN`, `Infinity` and `1e999` there reached the route too.

## Consequences

- **Easier:**
    - a program written for OpenAI's API runs its agent loop through this installation's models, with an SDK of OpenAI's or one like them: it offers its tools, reads the calls whole or streamed, and sends the results back;
    - a call required holds whoever answers, and a program is told when it didn't, having been given nothing of that answer;
    - the tools shown to the model count in the guess at the prompt, the credits held and the budgets, and a call counts in what was written.
- **Harder:**
    - **a stream with a call required holds back what comes before the call,** in the relay, an answer's longest at the most: the relay has a state of its own, the pieces that wait;
    - **`openai_format.refused` holds more refusals,** each with words of its own, and the form of two members, a tool's schema and an earlier call's arguments, is checked to their bottom, a hundred levels at the most;
    - **a call is counted in three places by one rule,** `call_tokens`: the guess at a prompt, the guess at an answer (`used`), and the budget's (`_Counted._more`).
- **What it leaves:**
    - **the Gemini API's thought signature:** a loop through it ends at its second request, which the model's server refuses, `model_refused`, until the client reads the signature and sends it back;
    - **a call arrives whole,** so a stream is silent while a long call is written;
    - **the local model can't be made to call:** Ollama reads no `tool_choice`, and a call required of a model on it fails when the model answers in words;
    - **an answer that fails for want of its call was written all the same, and costs nothing:** a key's account can have a model write a whole answer for nothing, by requiring a call the model doesn't make, and an SDK tries a 502 twice more by itself. Nothing of the answer reaches the program, the model's own budget counts it, and only an account its maintainer put on a plan with keys can ask; but no usage limit bounds it. The gateway's own limits, a pace and answers at once for a key, come next. Counting such an answer as a stopped one is counted would close it, at the price of a program paying for an answer it isn't given: decided against here, to be looked at again with those limits;
    - **Groq's own refusal of a call not made reads as an answer that broke off:** it comes at the end of the model's stream, so the request ends `answer_interrupted`, a 502 in the words of a lost connection, where this installation's own check says `tool_choice`. Nothing of the answer was handed on, the words having waited for the call. And no model is asked in its place, the model having written by then. Reading that error's `code` in the client would let both say the same;
    - **with a call required, a thought and words before the call reach the program only with the call,** all at once: a stream says nothing until then, and a program that shows the words as they come shows them late;
    - **with a tool named, a model's calls of other tools are dropped:** the program never learns of them, and the log has their count alone;
    - **the guess doesn't know what a model's template writes around a tool:** for one tool it was 116 tokens where the local model's server counted 291, Groq's 138 and the Gemini API's 67. The credits are held by the guess and counted by the server's count, and a model's room is looked at with the guess;
    - **nothing holds a model's arguments to the tool's schema,** `strict` included;
    - **`functions` stays refused,** and OpenAI's other kinds of tool, `custom` among them, and `allowed_tools`;
    - **no JSON's form:** `response_format` of any type but `text` is still refused;
    - **no tools in the chat:** a turn offers none.
- **How to reverse it:** refuse `tools`, the role `tool` and an earlier answer's `tool_calls` by name again in `openai_format.refused`, with `tool_choice` and `parallel_tool_calls` passed over, and take out the request's and the answer's tool models, `tools_of`, `must_call`, `one_call`, `Stream.called` and `completion`'s calls; in `actio.chat.relay`, `Called`, `Relayed.calls`, `one_call`, `TOOL_NOT_CALLED`, the pieces that wait for a call required and the calls of other tools it drops, with its row of `gateway.FAILED` and `CANT_CALL` in `actio.api.gateway`; `ModelStatus.tools`; the calls in `believed`, `used` and `_Counted._more`; `ChatRequest.must_call`, `MustCall` and the client's `tool_choice`; `storable_json`, `NESTED_AT_MOST` and `TooDeepError`; the three recorded files and the tests named above; then `make openapi`.

## Revisions

### 2026-11-29: a call's thought signature goes back with it, and a call may have a sixth member

"The Gemini API's thought signature", under "What it leaves", no longer holds: a loop through it no longer ends at its second request ([ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md)). The model client reads the signature a model's server gives with a call, the relay keeps it on the call, made storable as its id is, and the client sends it back to a model the models file says wants it (`thought_signatures`), a call that has none, on the first call of each answer, with the stand-in Google documents. What changes of this decision:

- **Decision 5:** an earlier answer's call may hold `extra_content`, `{"google": {"thought_signature": …}}`, which goes back to the model with the call as it came. Its form is checked, as every member's that the API knows; left out, `null` or empty, it is none.
- **Decision 6:** a call in a whole answer's `message.tool_calls`, and a call's chunk in a stream, may have a sixth member, `extra_content`, after `function`, with the signature its model's server gave with it. It is left out when the call has none, so a call's chunk otherwise has its five members as before, and every transcript recorded before is as it was, byte for byte.

**Tests:** those named in ADR 0038, and two more recorded transcripts, `called_signed.sse` and `called_signed.json`.

### 2026-11-29: a provider's refusal of an answer for its use of tools is read where it comes

"Groq's own refusal of a call not made reads as an answer that broke off", under "What it leaves", no longer holds. The model client asks with a stream, and there Groq's layer answers 200, streams the model's thought and its words, and then sends an error event: until this revision the client read that event as an answer that broke off (`StreamInterruptedError`). So a call required and not made was the 502 "The answer broke off: the connection to the model was lost", where this installation's own check says `tool_not_called` with `param` `tool_choice`; and the try counted as a failed one for the model's breaker ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)), which every account shares, and which a program with a key could bring about at will.

**Measured,** on 2026-11-29 from 07:56 to 07:58 UTC, and the two of the table's sixth row at 08:39, after the review asked for them: eleven streamed requests to Groq's `openai/gpt-oss-20b`, each body the client's own, and each answer fed to the client's own parser. Every one was HTTP 200, `text/event-stream`. A refusal is two lines, `event: error` and its data, and then the stream ends: no chunk with a `finish_reason`, no usage, no `[DONE]`.

```
event: error
data: {"error":{"message":"Tool choice is required, but model did not call a tool","type":"invalid_request_error","code":"tool_use_failed","failed_generation":"","status_code":400}}
```

| The request | What came | How often |
|---|---|---|
| `tool_choice` `"required"`, "Say hello in one word." | The role's chunk, 7 to 12 pieces of `reasoning`, 2 of `content`, then the refusal above | 2 of 2 |
| `tool_choice` naming `get_weather`, the same question | The same, and the same message, "Tool choice is required…" | 1 of 1 |
| No tool offered, after an earlier call and its result, "Call get_weather again, for Rome." | 8 pieces of `reasoning`, then the refusal with "Tool choice is none, but model called a tool", and the model's call as `failed_generation` | 2 of 2 |
| A tool whose schema takes `"red"` alone, no `tool_choice`, "call it with 'purple'" | 22 pieces of `reasoning`, then the refusal with "Tool call validation failed: … parameters for tool set_colour did not match schema: …", and the call as `failed_generation` | 1 of 2: the other time the model answered in words |
| `get_weather` offered, no `tool_choice`, "call the tool get_time" | An answer in words, `finish_reason` `stop`: no refusal | 1 of 1 |
| The tool whose schema takes `"red"` alone, `tool_choice` `"required"`, "call it with 'purple'" | 27 and 21 pieces of `reasoning`, 28 and 31 of `content`, then the refusal of the first row, "Tool choice is required…": the model answered in words both times, so a call required that its schema doesn't take wasn't seen | 2 of 2 |
| `tool_choice` `"required"`, "What is the weather in Paris right now?" | The thought, the call, `finish_reason` `tool_calls`, the usage, `[DONE]` | 1 of 1, the control |

So one `code`, `tool_use_failed`, says three different things; in every refusal seen a thought was handed on first; a program can cause one without requiring a call, and a request that offers no tools can meet one. Its message can name a program's tool and quote its schema, and `failed_generation` holds what the model wrote: its call, in the two refusals of a call made, and nothing in those of a call not made, where, asked whole the day before, it held the model's words. Asked whole, Groq answers the same refusals as HTTP 400 with that `code` ("Measured", 2026-11-28); the client never asks whole.

**What was decided, and why:**

1. **A kind of its own, `actio_llm.ToolUseFailedError`,** directly an `LLMError`: the provider took the request and its model wrote, and the provider then refused the answer for what it did with the request's tools. Events already received are real, and no `Finish` follows. It says nothing against the provider, another try may end otherwise, and whoever sends the request can bring it about. Not a `RequestRejectedError`, which says that sending the request again unchanged won't help, and here it may; and not in `FOR_NOW`, which is what a breaker counts as a failed call.
2. **The client raises it for a stream's error event whose `error.code` is the string `tool_use_failed`, and for nothing else:** by the code alone, never by the message, the `type`, a `status` or `status_code`. Its text names the provider and holds the server's `message`, never `failed_generation`. Every other error event is an answer that broke off, in the same words as before, and the events before it are yielded first, as before. Left as they were, on purpose: a status other than 200 with that code is what any refusal at the door is, a `RequestRejectedError` for a 400, since no server was seen to answer a streamed request so; and an error sent as plain lines that are no event, the Gemini API's way, stays an answer that broke off.
3. **The walk, the breaker, the budget's count, `code_for` and `gateway.FAILED` don't change in code;** what follows is their rules as they stand. Before anything was handed on, the walk moves on to the next model, as after any failure; after, the error is raised as it came, and no model is asked in its place. A try that ends so is answered for the model's breaker when something was handed on, which also ends a provider's own wait that was running, unless that wait was noted after the try began, and has nothing to say when nothing was: never failed. What the request took of the model's budget is the guess and what was handed on, as after any error that isn't a failed connection. A turn that meets it is `failed`, `model_error`; a title that meets it gets none, and isn't asked for again.
4. **The relay answers it as `relay.TOOL_NOT_CALLED` when the request required a call and no call was kept:** the model's server held the answer to the call itself, and refused it, which is what the relay's own check does at an answer's end (this record's decision 3), and nothing was handed on, the pieces having waited for the call. It ends `failed`, which costs nothing, and the route answers the 502 status with `param` `tool_choice`, for a stream too, with no change to the route. The request is the one the refused answer was written for: the request of the model that answered, or, when nothing was handed on, the chain's last model's, whose failure the walk raises when no other one is in `FOR_NOW`. The log says it in one warning, by the request's id, the error's kind and the code, in place of the line of a model that failed: `request <id>: the model's server refused an answer with no call of the tool its request requires (ToolUseFailedError), and it is answered as tool_not_called`.
5. **Otherwise it is the model's failure, as any other:** `model_error`, with the line of a model that failed. That is when no call was required, tools offered and the model's own choice, `"none"` or no tools at all, and when the call required was kept and handed on before the refusal. After something was handed on, a stream's last event is that error, as after any failure there. `model_error` is what a call by a model offered no tools is answered with already (this record's decision 7).

**What changes of this record:** decision 3's answer that ends without the call required now includes an answer the model's server refused for want of it before a call was kept; and the account of the streamed refusal in "Measured" of 2026-11-28, "So through the client it is an answer that broke off", is what the client did then. **What doesn't:** nothing is handed on before the call required, the 502's words and `param`, `gateway.FAILED`, the route, and every recorded transcript.

**What it leaves:**

- an answer its provider refused without a call being required is given to a streaming program as far as it came, the thought at least, and costs nothing, as any answer that fails after its first piece does, and a program can bring it about, with a tool whose schema the model's call can't satisfy, or with no tools after an earlier call: to be looked at with the gateway's own limits, where "an answer that fails for want of its call was written all the same, and costs nothing", of this record's "What it leaves", already waits;
- a call required that its tool's schema doesn't take would be answered as a call not made, in the words "The model didn't call a tool", though the model tried one: no such refusal was seen, the model having answered in words both times it was asked for one;
- no model is asked in its place once the model wrote a thought, though the program was given nothing;
- a status 400 with that code, and an error sent as plain lines, are read as before;
- the fake model can't send the event, so no end-to-end test holds it;
- an SDK tries the 502 twice more by itself.

**Tests:**

- **the model client** (`packages/llm/tests`): each of the three messages seen, raised as the kind after every event before it, in order, and no finish; the code alone deciding, another code, none, a code that is a number, `null` or a list, a number with `tool_use_failed` as its `status`, an error that is a string, and the code in the message or as the `type` under another code, each an answer that broke off in the words of before; the server's message in the error's text, and nothing of `failed_generation`, also when the event has no message; a 400 with that code at the door, a request refused; the same error as plain lines that are no event, an answer that ended before it finished; an error event that holds a piece too, the refusal, and its piece passed over; the kind outside `FOR_NOW`, and none of the other kinds; the walk moving on before anything, raising it as it came after a thought or a call, never asking it again, and choosing among the failures by `FOR_NOW` when every link failed; and a sixth exchange recorded from Groq that is never asked live (`groq/tool_not_called.json`), ADR 0027's revision of today;
- **the route** (`apps/api/tests/test_gateway_api.py`): a call required, of any tool and of one named, refused after a thought and words and before anything, whole and streamed, the 502 with `param` `tool_choice`, nothing of the answer, nothing in the ledger, and the log's one line; refused before anything with a stand-in, the stand-in asked and its call the answer, and after a thought not asked; the call required handed on and then refused, `model_error`, the stream's last event or the whole answer's 502; a call of another tool than the one named, dropped, then refused, `tool_not_called`; no call required, the four ways, refused after a thought and before anything, `model_error`, never the 502 of a call not made; no line holding the error's text; and ten requests refused so, after which a plain question still goes to the model first, beside ten that broke off, which have it asked after its stand-in;
- **the catalog** (`apps/api/tests/test_catalog.py`): a try refused so after a thought ends answered, and before anything with nothing to say, by the breaker's state; ten such tries in a row leave the model not failing, beside the same script with an answer that broke off, which opens its breaker; an open breaker whose wait is over closed by one after a thought, and left open by one before anything; a provider's own wait ended by one after a thought and not by one before; and the budget's guess and what was handed on;
- **a turn and a title** (`test_answering.py`, `test_turns_breaker_api.py`, `test_titles.py`): `code_for` giving `model_error`; ten turns refused so after a thought, each failed with that code, and the model's breaker closed, beside ten that broke off; and a title job whose model is refused so, with no title, ending well.

**On the real stack,** with the cloud example's pair of files and, for the look alone, flash-lite standing in for Groq's 20b: one key, the same nine requests before this revision and after it, on 2026-11-29 at 08:04 and at 08:52 UTC.

- **Before:** the first five requests, a call required three times and no tool offered after an earlier call twice, were each refused by Groq, and answered 502 "The answer broke off: the connection to the model was lost.", four as a status and the streamed one without tools as the stream's last event, after 38 characters of a thought. The fifth opened the model's breaker, `model groq-small: 5 of its last 5 requests failed, and for 30 s it is asked after models that aren't failing`, and the four requests after it, a plain question among them, were answered by `gemini-lite` in its place.
- **After:** eight requests were refused by Groq. The six that required a call were each the 502 "The model didn't call a tool, as the request's `tool_choice` requires…", with `param` `tool_choice`, as a status for the streamed one too; the two without tools "The model's server failed.", whole as its status, and streamed as the last event after 22 characters of a thought. None is in the ledger. Nothing was said of the breaker, and the plain question right after them was answered by `groq-small` itself, for 37 credits. The log has the line of decision 4 six times and the line of a model that failed, with the kind `ToolUseFailedError` and the code `model_error`, twice; no line of it holds the tool's name, a city, the question or Groq's words.
