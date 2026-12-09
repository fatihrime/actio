# 0043. The gateway answers in Anthropic's form on its messages' paths, and counts a request's tokens by its own guess

- **Status:** accepted
- **Date:** 2026-12-04

## Context

The developer gateway answers under `/v1/` in the form OpenAI's API has: the models on offer, a chat completion, and every error, whose form is chosen where the response is made, from the request's path ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), [ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)). A program written for Anthropic's Messages API, Anthropic's own SDKs and the coding agents built on them among them, can't use it: it asks `POST /v1/messages`, and reads its answers and errors in Anthropic's form. This decision is the first of four steps that give the gateway that second form. It builds no answer of a model: the form of errors on the messages' paths, the form of a message's request, text alone, and one route that asks no model, `POST /v1/messages/count_tokens`, which says how many tokens a request is. A whole message at `POST /v1/messages`, the same streamed, and tools, are later steps, each with its record.

What the choice had to fit:

- **Anthropic's error on the wire** is `{"type": "error", "error": {"type": …, "message": …}}`, with `request_id` beside them on Anthropic's own servers. Its documentation names the kinds by status: 400 `invalid_request_error`, 401 `authentication_error`, 403 `permission_error`, 404 `not_found_error`, 413 `request_too_large`, 429 `rate_limit_error`, 500 `api_error`, 504 `timeout_error`, 529 `overloaded_error`. It has no member for the place of a mistake, or for a code.
- **Anthropic's SDKs,** read in the source of the versions this step adds, the Python SDK `anthropic` 2.17.0 and the JavaScript SDK `@anthropic-ai/sdk` 1.16.0:
    - each chooses the class of the exception it raises by the status alone: 400 `BadRequestError`, 401 `AuthenticationError`, 403 `PermissionDeniedError`, 404 `NotFoundError`, 413 `ContentTooLargeError`, 429 `RateLimitError`, 503 `ServiceUnavailableError`, 504 `GatewayTimeoutError`, 529 `OverloadedError`, any other from 500 up `InternalServerError`;
    - each reads the error's `message` and `type` from the body's `error` member, and a request's id from the `request-id` header, `None` or `null` when there is none;
    - each is given a base address, and adds `/v1/messages` and `/v1/messages/count_tokens` to it itself;
    - each sends its key as `Authorization: Bearer <key>`, which `CurrentKey` takes already, and `anthropic-version: 2026-10-21`;
    - each tries a 408, a 409, a 429 and any status from 500 up twice more, unless told otherwise, and obeys `x-should-retry`;
    - `count_tokens`, `countTokens` in JavaScript, posts a request's `model`, `messages` and `system`, and reads `{"input_tokens": <n>}`.
- **Actio guesses a request's tokens,** with no model's tokenizer: `actio_llm.prompt_tokens` of the neutral messages, and the thoughts' signatures apart, `signature_tokens`, which a model that is sent them reads (`OfferedModel.reads`). A model's room, its provider's budget and the credits held for a request all go by that guess ([ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md), [ADR 0030](0030-the-providers-budgets-are-counted.md), [ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md)). How close it comes to a model's own count is recorded in `packages/llm/README.md` and `actio_llm.estimate`.
- **The proxy chooses the form of its own 413 and 502** by an expression on the request's path, never by Caddy's path matcher, which ignores the letters' case, merges doubled slashes and resolves dots ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), revision of 2026-12-03).
- **One person maintains it:** no new dependency that the product's own code uses, and no new setting or migration. The SDKs come in for the tests alone, and one package of theirs reaches an image all the same (decision 9).

## Options considered

**How a response's form is chosen** (decision 1):

1. **By the header `anthropic-version`,** which Anthropic's SDKs send with every request.
    - Con: a refusal made before anything is read, the framework's 404 for a path no route has or a 401 for a missing key, would need the header to choose its form, and a program that left it out would be answered in OpenAI's on a path that is Anthropic's.
    - Con: the proxy answers its own 413 and 502 without the API, and can't tell such a program apart either.
    - Con: one path, two forms.
2. **A path prefix of its own,** such as `/anthropic/v1`.
    - Con: Anthropic's SDKs and the tools built on them are given a base address and add `/v1/messages` themselves: the path is theirs to choose, and a program pointed at the installation as it is pointed at OpenAI's would not find it.
3. **The path: `/v1/messages`, and every path below it.** Chosen.
    - Pro: the path Anthropic's SDKs ask, and one no route of OpenAI's API has, so the two forms never meet on one path.
    - Pro: one rule beside ADR 0034's, asked where the response is made, by the API's handlers, by the description and by the proxy alike.

**What the count says** (decision 7):

1. **A count by the model's own tokenizer.**
    - Con: Actio has none: each model's server counts in its own way, and asking it would make the count wait for the server, take a request of its provider's budget, and fail when the server is away.
2. **Actio's own guess,** made by the functions a chat completion's guess is made by. Chosen.
    - Pro: it is the number Actio holds the request to: the model's room, its budget and the credits held.
    - Pro: answered at once, from the catalog alone, whatever the models' servers are doing.
    - Con: a guess, which can be a third out either way against a model's own count.

**Whether a count is paced or counted** (decision 7):

1. **As a chat completion:** the key's pace, a place among what it has under way, a row of the ledger.
    - Con: it asks no model and holds nothing, and a program that counts before each request would be held to half the pace it was given.
2. **Not at all.** Chosen.
    - Pro: a route that refuses whoever has no key that works is not one that anyone can call ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)), and a count asks nothing outside the process: one look at the catalog, and the guess over the request's text.
    - Con: the guess is the process's own work, and nothing paces it: a count of a body near the proxy's 2 MB takes the API's one thread for about 86 ms ("Measured"), so a key that sends such counts one after another slows every other answer, which no limit of its plan stops.

**What a request may hold** (decision 6): three kinds of member, taken, refused by name, and passed over, as ADR 0035 chose for a chat completion, for its reasons: a member is refused when the answer wouldn't count what the program means it to, with words that say what to send instead, and any other member, known to Anthropic's API or not, is passed over.

## Decision

**On `/v1/messages` and every path below it, every error is Anthropic's, whoever raised it, chosen where the response is made, from the request's path, by the API and by the proxy. `POST /v1/messages/count_tokens` answers `{"input_tokens": n}`, Actio's own guess at a request's text for the model named, from the catalog alone, to any key that works, and costs nothing.**

**1. Which paths answer in Anthropic's form.** A path that is exactly `/v1/messages`, or that starts with `/v1/messages/` (`problems.MESSAGES`, `problems.on_the_messages`), as the API's server hands it to the app. Every other path under `/v1/` stays OpenAI's, `/v1/messagesx`, `/v1/Messages/…`, `/v1//messages` and `/v1/models` among them, and everything else a problem document. The rule is written once, beside `GATEWAY` and `on_the_gateway`, and asked first, since `on_the_gateway` is true of these paths too: by `error_response`, which every handler answers through, by the handler of a body that isn't of the expected form, and by `describe`. Never where an error is raised, and never by the route.

**2. The error** (`actio.api.anthropic_format`, the one place for what a program that speaks Anthropic's API sends and reads, as `openai_format` is for OpenAI's):

    {"type": "error", "error": {"type": "<by the status>", "message": "<the error's detail>"}}

as `application/json`, with the error's status and headers: `WWW-Authenticate`, `Allow`, `Retry-After`, `x-should-retry` and any other. `type` goes by the status alone (`anthropic_format.error_type`):

| Status | `type` |
|---|---|
| 401 | `authentication_error` |
| 403 | `permission_error` |
| 404 | `not_found_error` |
| 413 | `request_too_large` |
| 429 | `rate_limit_error` |
| 503, 529 | `overloaded_error` |
| 504 | `timeout_error` |
| any other from 500 up | `api_error` |
| every other status | `invalid_request_error` |

- **A 503 is `overloaded_error`,** this installation's own choice: Anthropic's documentation names no kind for it, and what a 503 of Actio's means, that it can't right now and may in a moment, is what that kind says.
- **A `Problem`'s `code`, `param` and extra members are left out:** Anthropic's error has no place for them.
- **No `request_id`, and no `request-id` header:** nothing here names a refused request by an id, and a made-up one would read as a fact.

**3. A body that isn't of the expected form** is a 400 there, `invalid_request_error`, never the 422 of the API's own routes. Its `message` is the one `openai_format.what_is_wrong` makes, which names the first thing wrong and where, as the request wrote it, and how many more there are: one reading of the framework's errors, called by both forms. The place it returns as OpenAI's `param` has no member here, and is in the words. It never repeats what was sent.

**4. A mistake of the API's own,** an exception nobody caught, is a 500 there in the same form, `api_error`, in `problems.NOT_CAUGHT`'s words, with `Cache-Control: no-store`; and the framework's own 404 and 405 on those paths are in the form too, the 405 with `Allow`. All three follow from decision 1, since `error_response` is the one place.

**5. The proxy.** Its own 413 and 502 are in Anthropic's form on those paths, each with the sentence the rest of the gateway's says:

- 413: `{"type":"error","error":{"type":"request_too_large","message":"This is too much to send at once: Actio takes at most 2 MB in one request."}}`;
- 502: `{"type":"error","error":{"type":"api_error","message":"The server isn't answering right now. Try again in a moment."}}`.

A named matcher beside `@gateway`, by an expression on the request's path as that one is, which Caddy hands percent-decoded, as the API's server does, and nothing else tidied:

    @messages expression `{http.request.uri.path} == "/v1/messages" || {http.request.uri.path}.startsWith("/v1/messages/")`

In both error routes the new form is nested inside `handle @gateway`, first, and OpenAI's after it, as the 502's forms are nested inside `handle @api`: which form a path gets doesn't rest on the order Caddy sorts `handle` blocks in, and a page's path, which `@api` doesn't take, still gets the 502 with no body.

**6. The request** (`anthropic_format.AnthropicCountTokensRequest`, a `Body`):

- **`model`,** required: the model's name in the models file, looked up as it is among the catalog's names, never `catalog.get`'s default for no name. A model nobody offers is a 404 in `gateway.NO_SUCH_MODEL`'s words, which don't repeat the name;
- **`messages`,** required, at least one, each with a `role` and a `content`, a string or a list of blocks;
- **`system`,** the instructions, a string or a list of blocks;
- **`tools`,** refused unless it is empty.

**Taken:** a block of type `text`, with its `text`. **Passed over,** whatever they say: a block of type `thinking` or `redacted_thinking` in an earlier answer, since what a model thought isn't sent back to it, whatever it holds; any other member of a block, such as `cache_control` or `citations`; any other member of the request, known to Anthropic's API or not, such as `thinking`, `tool_choice`, `metadata` or `output_config`; and the headers `anthropic-version` and `anthropic-beta`, which nothing reads. **Refused by name** (`anthropic_format.refused`), each a 400 whose words say where, as the request wrote it, and what is taken instead, the request's own members before its messages':

| Refused | Its words |
|---|---|
| `tools` that isn't empty | "`tools`: The tokens of tools aren't counted here: leave `tools` out, or send it empty." |
| a block of the instructions that isn't text | "`system[1].type`: Only text is taken in the instructions here: send `system` as a string, or as a list of blocks of type `text`." |
| a role other than `user` and `assistant` | "`messages[1].role`: A message's role here is `user` or `assistant`: send the instructions as `system`, beside `messages`." |
| a block of a message that isn't text, but a thought in an earlier answer | "`messages[0].content[1].type`: Only text is taken in a message here: send its `content` as a string, or as a list of blocks of type `text`." |

A thought's block in a question, or in the instructions, which no model wrote, is a block that isn't text there. A wrong form of the content, neither a string nor a list, is one mistake in this API's own words, "Input should be a string, or a list of blocks", by the helper OpenAI's form uses for its own (`openai_format.string_or_list`).

**The neutral messages** (`anthropic_format.messages_of`): a `System` first, the instructions as they were sent, and none when they are left out or hold nothing but blank space, as `""`, `[]` and two empty blocks do, whose texts are joined to a line break; then each message as a `User` or an `Assistant`, by its role, in the order sent, nothing added; a list's text blocks joined by a line break, as OpenAI's form joins parts. Request and functions are the ones the later steps' message reads.

**7. The count.** `POST /v1/messages/count_tokens` (`count_message_tokens` in `actio.api.gateway`) answers `{"input_tokens": n}` and nothing else (`AnthropicTokensCount`), where `n` is `offered.reads(prompt_tokens(messages), signature_tokens(messages))` for the model named: the guess a chat completion's is, by the same two functions. It takes `CurrentKey` and passes `NO_KEY`, and lists its 400 and 404. It reads the catalog alone: no model's server is asked and nothing is waited for, never `chains`, `chain_status`, `status` or `chain_as_known`, so a model whose server is away is counted all the same. It takes no token of the key's pace, no place among what the key has under way, holds no credits, writes no row and says nothing in the log. Its answer says `Cache-Control: no-store`, as every answer of the API's does.

**8. The API's description.** On those paths every 4xx and 5xx response is described with Anthropic's error, `AnthropicErrorResponse`, as `application/json`, and the framework's 422 is taken out, as on the gateway's other paths. The new models are `Described`, `input_tokens` described as a guess and never a tokenizer's count, and the introduction says which paths answer in which form.

**9. Anthropic's SDKs are dev dependencies, for the tests alone:** `anthropic` 2.17.0 in the workspace's `dev` group, Apache-2.0 by its own metadata, with `docstring-parser` 0.18.0, MIT, the one package it brought that the lock didn't have; and `@anthropic-ai/sdk` from 1.16.0 on in the web app's dev dependencies (`^1.16.0`), Apache-2.0 by its own `package.json`, whose own dependencies are MIT, Apache-2.0 and the Unlicense. 1.17.0 was under a day old, which pnpm refuses. Neither reaches the API's image, which installs no dev dependency. Of the JavaScript SDK's own dependencies, one reaches the web app's image, `@opentelemetry/api`, Apache-2.0, as an optional peer of Next's ("Measured").

**10. `make smoke`** checks the door too: `POST /v1/messages/count_tokens` without a key, through the proxy, is answered 401 with `"type":"authentication_error"`.

**Tests:**

- **the route and the errors** (`apps/api/tests/test_messages_api.py`), with a plain client: the count of a string's content, a list of text blocks, the instructions as a string and as blocks, an earlier answer and several messages, each held to `prompt_tokens` of the neutral messages, worked out in the test; the neutral messages themselves, each with its role, in their order, since the guess counts a message the same whatever its role and wherever it stands; instructions left out, `""`, `[]`, `null`, blank space and two empty blocks adding no message; a thought in an earlier answer, as its own member and as text, each member and each header passed over, the count unchanged; each thing refused by name, in a message and in `system`, with its words and its place, never what was sent; each wrong form, the body's own included, a 400 with its place and never what was sent; the key before the body's form; `""`, a name nobody offers, a model's name on its server and one with a slash, the 404, and another model of the catalog found; `no-store`; no model's server asked, a model whose server is away counted, and a chat completion after them that asks leaving its trace; two counts at a pace of one a minute, both answered, and the two chat completions after them, one answered and one refused; a count answered while a key of one at once has a chat completion under way, and one more chat completion refused; no credits held, no row and no line of the log, where a chat completion after it does all three; a count answered on a plan of one credit a session, where a chat completion is refused for the usage limit, so that credits held for a moment and given back would show; no key, a key no row has and two keys, 401, a plan that allows none, 403, the framework's 404 and 405, each in Anthropic's form with its headers and no `request-id`; through a small app, a `Problem` of each status of the table and of 400, 409, 422, 500 and 502 with its `type` and nothing of its code, param or extra members, its headers, and a mistake nobody caught, with `no-store` and nothing of it said; the same `Problem` at `/v1/messages`, `/v1/x` and `/api/x` in three forms; and the paths' rule, as a table;
- **what Anthropic's Python SDK makes of it** (`apps/api/tests/test_messages_sdk.py`), in process, trying nothing twice: a count read as its `MessageTokensCount`; no key and a key no row has its `AuthenticationError`, a plan that allows none its `PermissionDeniedError`, a model nobody offers its `NotFoundError`, a body of the wrong form and a block that isn't text its `BadRequestError`, each with its `type` and words, and `request_id` `None`;
- **the description** (`apps/api/tests/test_api_description.py`): the route's errors as Anthropic's, every other error on the gateway as OpenAI's, no 422, the new models described;
- **the proxy** (`deploy/tests/test_compose_policy.py`, `deploy/tests/test_proxy.py`): the matcher's text held to `problems.MESSAGES`, the two bodies by their text with `type` by `anthropic_format.error_type`, their nesting inside `@gateway`, and, run alone in its pinned image, its 413 and its 502 at each of 30 paths, odd ones among them, held to the API's own rules for the path as its server hands it to the app;
- **end to end** (`apps/web/e2e/messages.spec.ts`), with Anthropic's JavaScript SDK pointed at the stack's address, trying nothing twice: a key made in the page counts a request's tokens through the proxy, the same each time, more with instructions, and the account's usage says nothing used or held; a key no row has is the SDK's `AuthenticationError`; a body over 2 MB is the proxy's 413 in Anthropic's form; and at `/v1/Messages/count_tokens` and `/v1//messages/count_tokens` the API's own 404 and the proxy's 413 are both OpenAI's error, and below `/v1/messages/` both Anthropic's.

## Measured

On 2026-12-04, on the development machine, with Anthropic's Python SDK 2.17.0 and its JavaScript SDK 1.16.0, and Caddy 2.11.9 in its pinned image.

- **Both SDKs against the form,** each at a small server of the probe's own that answered every status in it, the Python SDK before the build and the JavaScript SDK after it: for 400, 401, 403, 404, 413, 429, 500, 502, 503, 504 and 529 each raised the class named under "Context", with the `type` and the words read from the body, and no request id; each sent its key as `Authorization: Bearer` and `anthropic-version: 2026-10-21`; with its retries as shipped each asked a 429 three times, and a 503 that said `x-should-retry: false` once; and each read `{"input_tokens": 12}` as its count.
- **The Caddyfile,** validated in the pinned image (`caddy validate`): valid, with `@messages` defined in the site's block beside `@gateway` and used inside both error routes.
- **The proxy's forms, path by path:** run alone in its image as `test_proxy.py` runs it, its 413 and its 502 agreed with the API's own rules at every one of 30 paths, among them `/v1/messages`, `/v1/messages/`, `/v1/messages/count_tokens`, one with a query, `/v1/messagesx`, `/v1/Messages/count_tokens`, `/V1/messages`, `/v1//messages`, `//v1/messages`, a letter and a slash percent-encoded, `/x/../v1/messages`, `/v1/messages/../models` and `/v1/models/../messages`. A page's path whose text starts with `/v1/messages/`, `/v1/messages/../../chat`, which the proxy sends the web app, got the 502 with no body.
- **What the Python SDK sends with no key:** told to omit `Authorization`, it sends no key at all, and the gateway answers the 401 of a missing key, which the SDK raises as its `AuthenticationError`.
- **Both SDKs' types take a third role in `messages`,** `system`, its content a string or a list of text blocks (`SystemMessageParam`). This decision refuses it, as any role but the two (under "What it leaves").
- **On the running stack, through the proxy** (`make up`, the shipped config, an account on the plan `dev` with a key it made):
    - a short question counted 21 tokens, by `Authorization` and by `x-api-key` alike, and with `anthropic-version`, `anthropic-beta` and `?beta=true` sent; 32 with instructions; 20,849 for 100,000 characters;
    - each refusal left in Anthropic's form with its status: `WWW-Authenticate: Bearer` on each 401, `Allow: POST` on the 405, and a key no row has not repeated in its refusal;
    - a body over 2 MB was the proxy's 413 in three forms at three paths, Anthropic's at the count, OpenAI's at `/v1/chat/completions` and a problem document under `/api/`;
    - at seven odd paths the proxy's 413 and the API's own answer to a small request were in one form each: OpenAI's at `/v1/Messages/count_tokens`, `/v1//messages/count_tokens` and `/v1/messagesx`, a problem document at `/V1/messages/count_tokens` and `//v1/messages/count_tokens`, and Anthropic's at `/v1/%6Dessages/count_tokens` and `/v1/messages%2Fcount_tokens`, where the small request was counted;
    - the API's log said nothing of any of it, and the account's usage and the key's sums were as before, nothing held.
- **What a count takes.** On that stack, 200 each on one connection, twice: a short question in 2.7 and 3.0 ms at the median, 3.7 and 3.9 ms at the 95th of a hundred; 100,000 characters in 8.2 and 9.7 ms, 9.7 and 12.6; and `GET /v1/models` beside them in 2.7 and 2.8 ms. In process, the parts of a count of a body of 1.9 MB, the best of three: reading its JSON 1.6 ms, the body's form 11 to 12 ms, and the guess 72 to 73 ms, as one string and as 1,000 blocks alike: about 86 ms in which the API's one thread does nothing else. Of 100,000 characters, 4.6 ms.
- **End to end,** on the tree as handed over, at a load of 4 to 10: `make e2e` passed 126 of 126 in 1.3 minutes, the three tests of `messages.spec.ts` among them, once; and `make smoke` against the running stack passed its nine checks, the count's 401 in Anthropic's form among them.
- **What reaches the web app's image.** The lock gained, for the JavaScript SDK, `@opentelemetry/api` 1.10.0, `standardwebhooks`, `json-schema-to-ts`, `ts-algebra`, `fast-sha256` and eight packages of `@stablelib`. pnpm now resolves Next's optional peer `@opentelemetry/api` to the one installed, which it didn't have before, and the image built from this tree holds it beside Next, 276 kB, and none of the others: 15 packages where the image before it held 14. Next's server loads that package where it is there, and its own compiled copy otherwise (`next/dist/server/lib/trace/tracer.js`).
- **Mistakes planted,** one at a time, in a scratch copy of the tree, each run against the tests that should notice: 31.
    - Of the 28 planted in the first build, 24 failed a test, and 4 failed nothing: the instructions sent to the model as a question, the two roles taken for each other, the messages newest first, and a list's blocks joined by a space. The guess counts a message the same whatever its role and wherever it stands, and a line break as nothing, so no count could tell; the review named the same gap. The test of the neutral messages themselves was written for it, and each of the four fails it.
    - Three more for what the review changed, each of which failed its test: instructions of blank space alone taken for a message, credits held for a moment by a count and given back, and a role that isn't taken becoming a question.
    - The description's mistake, OpenAI's error described on the messages' paths, fails its own test as well as the recorded description.

## Consequences

- **Easier:**
    - a program written for Anthropic's Messages API, with one of Anthropic's SDKs or a tool built on them, reaches the installation at its own address with a key its owner made, and reads each refusal as one of its own kind, with its words;
    - a route added under `/v1/messages` answers its errors in Anthropic's form by raising a `Problem`, as any route does, and its description says so;
    - a program learns, at no cost, how large Actio takes a request to be before it asks.
- **Harder:**
    - **three forms of error,** chosen by the path, and two of them on the gateway: a test of an error on the messages' paths reads Anthropic's, one beside it OpenAI's, and one beside that a problem document;
    - **the proxy's 413 and 502 are each written three times,** and the tests hold the three together.
- **What it leaves:**
    - **no request id:** neither a body's `request_id` nor a `request-id` header, which Anthropic's SDKs read as `None` or `null`;
    - **`GET /v1/models` answers Anthropic's SDK in OpenAI's form:** its `models.list()` asks that path, which is the rest of the gateway's, and reads a list it doesn't expect;
    - **text alone:** no tools, no images, documents or tool blocks are counted, and all are refused, until the later steps take them;
    - **a message with the role `system`,** which both SDKs' current types allow in `messages`, is refused like any role but the two, with words that say to send the instructions as `system`;
    - **the count is a guess,** made as recorded in `actio_llm.estimate` and `packages/llm/README.md`: it can be a third out either way against a model's own tokenizer;
    - **nothing reads `anthropic-version`** or `anthropic-beta`: a newer version's request is read as this one's, and the sampling members that Anthropic's API refuses from its version of 2026-10-21 on are passed over here, as any member is;
    - **nothing paces a count:** a key may ask for as many as it sends, and each is the process's own work, about 86 ms for a body near 2 MB, on the thread that serves every other request;
    - **the web app's image holds one package more,** `@opentelemetry/api`, which came in with a test's SDK and which Next's server loads in place of its own copy of it: nothing registers a tracer, so it does there what the copy did, and an SDK that is taken out again takes it out of the image too.
- **How to reverse it:** take out `actio.api.anthropic_format`, `count_message_tokens` in `actio.api.gateway`, `MESSAGES` and `on_the_messages` in `actio.api.problems` with their branches in `error_response`, the handler of a body's form and `describe`, and `AnthropicErrorResponse` from the schemas there; put `openai_format.string_or_list` back as a private name; take `@messages` and the two nested `handle @messages` out of the Caddyfile; take the smoke check, `test_messages_api.py`, `test_messages_sdk.py`, `apps/web/e2e/messages.spec.ts`, the changes to `test_api_description.py`, `test_compose_policy.py` and `test_proxy.py`, and both SDKs out of the dev dependencies; then `make openapi`.

## Revisions

### 2026-12-06: the count reads a program's tools, and an earlier answer's calls and their results

A message's model may call its program's tools now ([ADR 0046](0046-a-messages-model-may-call-its-programs-tools.md)), and the count reads a request exactly as a message does, `tools`, `tool_choice` and the blocks of calls and their results among it, so that what it answers stays the number a message's stream says at its start. What changes of this decision:

- **Decision 6:** `tools` is taken, a list of 128 tools the program runs at the most, and so is `tool_choice`; both are read by the request the count shares with a message (`AnthropicRequest`), and no longer by the count's own. "`tools`, refused unless it is empty", and its row of the table, "The tokens of tools aren't counted here", no longer hold, and `tool_choice` is no longer among the members passed over. An earlier answer's block of type `tool_use` and a `user` message's of type `tool_result` are taken, and what is refused by name is ADR 0046's: a tool of another type than `custom`, Anthropic's own among them, two tools of one name, a `tool_choice` that isn't taken or names no tool of the request, a result of no call before it or after text, and a block a message of its role doesn't hold, whose words now say what each role holds where they said "Only text is taken in a message here". The neutral messages hold the calls and the results as a chat completion's do.
- **Decision 7:** the count is `offered.reads(prompt_tokens(messages, tools), signature_tokens(messages))`, the tools those shown to the model, none with a `tool_choice` of type `none`.
- **"What it leaves":** "text alone: no tools, no images, documents or tool blocks are counted, and all are refused, until the later steps take them" no longer holds for tools and their blocks: images and documents are still refused.

**Tests:** those named in ADR 0046; and in `apps/api/tests/test_messages_api.py`, the count's table of refusals by name, whose rows of tools, a call and a result are now ADR 0046's table at both routes, and whose words for a block a `user` message doesn't hold changed.

### 2026-12-06: the role `system` is taken among `messages`

A message of the role `system` among a request's `messages` is taken now, at the count and at a message alike, each a neutral `System` at its place, and the model clients send every instruction of a request as one, before the conversation ([ADR 0047](0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)). What changes of this decision:

- **Decision 6:** the table's row "a role other than `user` and `assistant`", with its words "`messages[1].role`: A message's role here is `user` or `assistant`: send the instructions as `system`, beside `messages`.", no longer holds. A role other than `user`, `assistant` and `system` is refused, `developer` among them, in the words "`messages[1].role`: A message's role here is `user`, `assistant`, or `system` for instructions."; and a `system` message holds text alone, any other block refused by name in words of its own. Under "The neutral messages", "then each message as a `User` or an `Assistant`, by its role" holds of those two roles: a `system` message is a `System` of its text at its place, and none when it holds nothing but blank space.
- **"Measured":** "This decision refuses it, as any role but the two", of the role `system` that both SDKs' types take, no longer holds.
- **"What it leaves":** "a message with the role `system`, which both SDKs' current types allow in `messages`, is refused like any role but the two, with words that say to send the instructions as `system`" no longer holds.

**Tests:** those named in ADR 0047; and in `apps/api/tests/test_messages_api.py`, the count's case of the instructions as a message, now a message of the role `developer`, refused in the new words.

### 2026-12-06: a message says its key's pace in Anthropic's headers

Decision 2's "with the error's status and headers: `WWW-Authenticate`, `Allow`, `Retry-After`, `x-should-retry` and any other" holds, and on a message's answers, where the plan of the key's account states a pace, there are three more, from the request's token of it on, its errors among them, the ones Anthropic's API says a pace of requests in: `anthropic-ratelimit-requests-limit`, the plan's number; `anthropic-ratelimit-requests-remaining`, the whole tokens the take left; and `anthropic-ratelimit-requests-reset`, the moment the bucket is full again, in RFC 3339, in UTC and at whole seconds, rounded up, `2026-12-06T15:04:05Z` (`anthropic_format.rate_limit_headers`, [ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The refusal for the pace says `retry-after-ms` beside `Retry-After`, which both of Anthropic's SDKs read first. No header of tokens is said, and the count says none: it takes no token of the pace (decision 7). The reset was not compared with a real answer of Anthropic's API, whose documentation shows no example value. **Tests:** those named in ADR 0048.

### 2026-12-06: every answer names its request, and an error says it in its body

Decision 2's "No `request_id`, and no `request-id` header: nothing here names a refused request by an id, and a made-up one would read as a fact", and "no request id: neither a body's `request_id` nor a `request-id` header", under "What it leaves", no longer hold. Every answer on these paths says its request's id in one line of `request-id`, which both of Anthropic's SDKs read; and every error answered with a status says it in its body too, as `request_id`, beside `type` and `error`, as Anthropic's own API does. It is no id made up for the answer: it is the gateway's one id of the request, made as the request comes in, before any route, the one the log's lines name it by ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). Decision 4's 500 says the header beside `Cache-Control: no-store`, and its body the id. A stream's `error` event says none, as Anthropic's API streams one. The proxy's own 413 and 502, decision 5, name no request. **Tests:** those named in ADR 0050; in `apps/api/tests/test_messages_api.py`, every error's body whole, now with its `request_id`, and a key's 401 with the id made for it where it held no `request-id` header; in `apps/api/tests/test_messages_sdk.py`, each refusal's `request_id`, the id the test knew beforehand, where it was `None`.

### 2026-12-09: the guess is as much as a third under or a half over

"Con: a guess, which can be a third out either way against a model's own count.", under "Options considered", and "it can be a third out either way against a model's own tokenizer", under "What it leaves", say less than the table they rest on. The table of "A guess at token counts" in `packages/llm/README.md` has the guess, as guess ÷ count, for whole prompts of five kinds of text, at 0.90 to 1.26 of `qwen3.5:4b`'s own count, and at 0.66 to 1.47 of `granite4:micro`'s: as much as a third under, and nearly a half over, which [ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md) says as "as much as a third under or a half over". So a program that sizes a request by the count near a model's limit can come out short: the count it went by can be as much as a third under the model's own ([known limitations](../known-limitations.md#what-is-counted-and-charged), "The count of a message's tokens is Actio's guess."). That README, `actio_llm.estimate`'s docstring and the getting-started page said what those two sentences say, and say it in ADR 0029's words since this revision.
