# 0050. A request under `/v1` is named by one id, in its answers and in the log

- **Status:** accepted
- **Date:** 2026-12-06

## Context

Whoever has an answer of the developer gateway, a program or the person who runs it, had nothing in it to find its request by in the API's log. Three records had left it so:

- [ADR 0034](0034-the-gateway-answers-in-openais-form.md), "What it leaves": "no answer names its request by an id: the SDKs read `x-request-id`, which the API doesn't send, and find nothing";
- [ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md), decision 2: "No `request_id`, and no `request-id` header: nothing here names a refused request by an id, and a made-up one would read as a fact", which its "What it leaves" and [ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md)'s repeat;
- [ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)'s revision of 2026-11-29, "What it leaves": "no line of the log is tied to uvicorn's own line for its request: uvicorn's access line carries no id".

What the choice had to fit, read on 2026-12-06:

- **The gateway had an id for a request already.** `_ask` made it, after the model's 404 and the key's pace, by the maker both routes are given by `NewId`: the log's lines of the request say it (`request <id>: …`), its row of the ledger is under it, its key's place under way is held by it ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)), and its answer's `id` ends with it, `chatcmpl-<id>` and `msg_<id>`. A request refused before that line had none.
- **What reads an id,** in the installed sources: OpenAI's Python SDK 3.46.0 reads `x-request-id` for an error's `request_id` (`openai/_exceptions.py`) and a result's `_request_id` (`_response.py`, `_models.py`), and its JavaScript SDK 7.65.0 the same header for an error's `requestID` (`core/error.js`) and a result's `_request_id` (`internal/parse.js`). Anthropic's Python SDK 2.17.0 reads `request-id` for both (`anthropic/_exceptions.py`, `_response.py`), and its JavaScript SDK 1.16.0 too (`core/error.js`, `internal/parse.js`). None of the four reads an id from a body. Anthropic's Python SDK types an error's body with `request_id: Optional[str]`, and builds a stream's `error` event into an error with the response's headers.
- **Anthropic's own API** says the id twice. The refusal recorded in `apps/api/tests/fixtures/gateway/anthropic/not_found.json` is `{"type": "error", "error": {…}, "request_id": "req_…"}`, and its documentation of errors says: "Every API response includes a unique `request-id` header … The same identifier appears as the `request_id` field in error response bodies." Its page on streaming shows a stream's `error` event as `{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}`, with no `request_id`.
- **uvicorn 0.54.0 writes its access line inside its own `send`,** when the response starts, with five fixed arguments, the client, the method, the path, the HTTP version and the status, and no room for another (`uvicorn/protocols/http/httptools_impl.py`, `h11_impl.py`); its `AccessFormatter` unpacks exactly those five. Each request runs in a task of its own. The API's containers write those lines on stdout, at the settings' level `info`; at `ACTIO_LOG_LEVEL=warning` uvicorn writes none.
- **The framework's own answers reach no route:** a path no route has, a method a route doesn't take, and a body's refusal are answered by its handlers, and a key's 401 is raised by a dependency, before the route's body runs. The framework sets `scope["app"]` before it calls the middlewares the app adds, and the outermost middleware of its own, which answers an exception nobody caught, builds its `Request` of the very scope those were given, outside all of them (Starlette 1.10.0, `applications.py`).
- **The tests' ids:** `ServerIds` counts up from 1, and the fixtures that make an app whose ids a test knows set it as the override of `get_new_id` after `create_app` has returned. The recorded answers hold the second id, the key's row having taken the first.
- **One person maintains it:** no new dependency, no new setting, no migration, and nothing of what is limited, held, counted, stored or asked of a model changes.

## Options considered

**Where the id is made:**

1. **In `_ask`, as it was,** and said by the routes.
    - Con: a request refused before that line has none: a model nobody offers, the key's pace, and everything the routes never see, the framework's own 404 and 405, a body's 400 and a key's 401.
2. **By a dependency of the gateway's routes.**
    - Con: the framework's 404 and 405 reach no dependency.
3. **By a middleware, as the request comes in, before anything of the app runs.** Chosen.
    - Pro: every answer made inside the app has the id; the 500 of a mistake nobody caught, sent outside every middleware, reads it from the request's scope.

**Which id:**

1. **A second id, the middleware's,** beside the one `_ask` made.
    - Con: two ids for one request: the header's would be in none of the log's lines, nor in the ledger.
2. **The gateway's own, made earlier,** and handed to `_ask`. Chosen.
3. **An id taken from the request,** a program's or a proxy's own `x-request-id`.
    - Con: a program could name its request by another request's id, and seem to own that request's lines and row. The proxy's config names no such header (`deploy/caddy/Caddyfile`).

**Its form:**

1. **With a prefix, `req_`,** as Anthropic's ids are written.
    - Con: the log's lines don't have one: whoever searches the log by the header's value would find nothing.
2. **The UUID as the log writes it,** in lower case, with its hyphens. Chosen.

**Which header:**

1. **`x-request-id` everywhere.**
    - Con: Anthropic's SDKs read `request-id`, and would find nothing on the paths that are theirs.
2. **Both names on every answer.**
    - Con: two names for one thing; a program of either family reads one.
3. **Each form's own, by the path, as the error's form is chosen** ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), [ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)). Chosen.

**In the log:**

1. **A line of Actio's own for each request,** in the place of uvicorn's access line.
    - Con: uvicorn's own line goes on being written unless the access log is switched off, which every other request would then lose; and a middleware of the app's never sees the 500 of a mistake nobody caught, which is sent outside it, so its line couldn't say that status.
2. **uvicorn's own line, with the id at its end,** by a filter on its access handler that reads what the middleware set. Chosen.
    - Pro: one line for each request, as before, written where it was; a request without an id keeps uvicorn's line byte for byte.

**Which requests:**

1. **Every request of the API's.**
    - Con: a turn's lines are by the turn's id, and the page reads none of it: an id for the chat's routes is a decision of its own, later.
2. **The gateway's alone,** by `problems.on_the_gateway`. Chosen.

## Decision

**Every request under `/v1/` is named by one id, made as it comes in, before anything of the app runs, by the maker a route is given by `NewId`. It is the gateway's one id of the request: every answer says it in one line of its form's own header, `request-id` on the messages' paths and `x-request-id` on the rest of `/v1/`; an error on the messages' paths says it in its body too, as `request_id`; and uvicorn's access line of the request ends with it.**

**1. One middleware makes it,** `NamedRequests` in `actio.api.request_ids`, pure ASGI, as `NoStore` is, never `BaseHTTPMiddleware`, added in `create_app` after `NoStore`, so that it is the outermost of the app's own.

- **For an HTTP request on the gateway, and no other,** by `problems.on_the_gateway`: a request under `/api/`, `GET /api/key` among them though it takes a key, `/v1` without its slash and `/v10/models` get no id, and the maker isn't called for them.
- **By the maker a route is given by `NewId`:** the app's override of `get_new_id` when one is set, looked up at each request, since a test sets it once the app is made; else `get_new_id`'s own. So a test knows the id beforehand, and the recorded answers stay as they were.
- **Kept in the request's scope,** under one name (`problems.keep_request_id`), and read by one function, `problems.request_id_of`: by the handlers that make the errors, by the handler of a mistake nobody caught, and by the routes, which take it as `RequestId` (`actio.api.dependencies`). `_ask` is given it, and makes none: the parameter `new_id` left it and both routes.
- **Never from the request:** a request's own `x-request-id` or `request-id` is neither read, nor believed, nor said back.

**2. The header,** put on when the response starts, whatever its status, in one line:

- **`request-id` where `problems.on_the_messages`,** asked first, **else `x-request-id`,** where `problems.on_the_gateway`: `problems.request_id_header`, beside the rule that chooses an error's form, which calls the two functions. The names are the forms' own constants, `anthropic_format.REQUEST_ID` and `openai_format.REQUEST_ID`.
- **The path is read once for both,** by `problems.path_of`: the path of the request's URL, as the framework's `Request.url` reads it, which the handlers of the errors read it by. It is the path the server hands the app, but for a tab or a line break, which it leaves out, and `?`, `#` and `\`, which it escapes. So the header's name and the error's form can never disagree.
- **Its value is the id as the log writes it:** `str(id)`, the UUID in lower case, with its hyphens, no prefix.
- **Every message is handed on at once,** the header lines of the start read once, into a list, since ASGI lets them be an iterable that can be read only once, and nothing of a body gathered: a stream goes on as it is written.
- **The 500 of a mistake nobody caught says it itself,** as it says `Cache-Control: no-store`: its handler reads the id from the request's scope (`problems.request_id_said`). One line there too, and none for a request that had no id.

**3. The body of an error on the messages' paths says it too,** as `request_id`, a string, the header's value, after `type` and `error`, as Anthropic's API says it: every error answered with a status there, a `Problem` a route raised, the framework's 404 and 405, a body's 400, a key's 401 and 403, and the 500 (`anthropic_format.AnthropicErrorResponse`, by `error_body` and `error_response`, given the request's id by `problems.error_response` and by the handler of a body's refusal).

- **A stream's `error` event says none,** as Anthropic's documentation shows it: it has a model of its own, `AnthropicErrorEvent`, `type` and `error` alone, among the stream's events (`AnthropicEvent`), which `error_event` writes. The stream's response says the id in its header.
- **OpenAI's error has no member for an id,** and gains none.

**4. In the log, uvicorn's access line of such a request ends with ` request <id>`:** `… "POST /v1/chat/completions HTTP/1.1" 200 OK request <id>`.

- **The middleware sets a context variable** for every HTTP request, to its id or to none, and never sets it back: under the server a request's task ends with its request, and the 500's line is written after the middleware's call has ended.
- **To none for a request that has no id, never left as it was found.** A request's task doesn't always start with nothing set: on asyncio's own loop, once a request's body was over the 64 kB at which uvicorn pauses reading, every later request on that kept connection started with what that request's task had set ("Measured"). Left as it was found, the variable would put the earlier request's id at the end of a later request's access line. And in a test's process requests share a task.
- **A `logging.Filter` on uvicorn's access handler,** `request_ids.InAccessLine`, gives each record the field `request`, ` request <id>` or nothing, and filters nothing out. It is named in `cli._log_config` by its dotted path (`cli.ACCESS_LINE_NAMED_BY`): with `--reload`, the server runs in a process of its own, which sets its log up from the config alone; and the roles that serve no HTTP don't load the web framework for it. The access formatter's `fmt` is uvicorn's own with that field at its end. The access line of a request without an id is uvicorn's own line, byte for byte.
- **Actio's own lines stay as they are,** and no line is added: they say `request <id>` already, and now that id is the answer's header.

**5. The description:** `DESCRIPTION` says, where it says the errors' forms, that every answer under `/v1/` names its request, in which header on which paths, that an error on the messages' paths says it as `request_id` too, and that the server's log names the request by it. `AnthropicErrorResponse` has `request_id`, required and described; the stream's error event is `AnthropicErrorEvent`. `make openapi` recorded it, and the web app's types.

**Tests:**

- **every answer** (`apps/api/tests/test_request_ids_api.py`, new): in both forms, a whole answer, a stream that began, a stream of no piece, no key, a key no row has, a plan that allows none, a body of the wrong form, a model nobody offers, the key's pace, its number under way, none ready, a usage limit, a model that failed and a row that couldn't be written, each one line of its form's header, none of the other's, the id `server_ids` made next, and on the messages' paths an error's `request_id` the same, where OpenAI's error has its four members alone; the list of models, a model and the count; the framework's 404 and 405 on both surfaces, and `/v1/messagesx`, `/v1/Messages/count_tokens` and `/v1//messages` in OpenAI's header and form, and two paths with a tab in them, `/v1/messages%09` and `/v1%09/messages`, in Anthropic's, the header's name and the error's form both by the URL's reading; `/v1`, `/v10/models`, `/api/nowhere` and `/messages` named by nothing, no id made; nothing under `/api/` named, `GET /api/key` with a key among it, no id made; for a whole answer and a stream of each form, the header the answer's `id` after its prefix, the ledger's row and the log's line that names the key; a request under way holding its key's place by it; two requests two ids, and ids a request sent of its own in no header, body or line of the log; the 499 read in process, in each form; the 500 of a mistake nobody caught on each surface, through a client that lets it out as a server would; and the middleware alone, header lines that can be read only once all handed on, with the id;
- **the ways a chat completion ends** (`test_gateway_pace_api.py`, `test_gateway_usage_api.py`): every case of `PAST_THE_PACE`, `PAST_THE_HOLD` and `BEFORE_THE_HOLD` says one line of `x-request-id`, the id made next, and no `request-id`;
- **Anthropic's error** (`test_messages_api.py`): every error with a status on the messages' paths is held to its body whole, `request_id` the `request-id` header's value, a key's 401 to the id made next; the tiny app of the errors names its requests as the app does; and every stream's `error` event to `type` and `error` alone;
- **against Anthropic's own API** (`test_messages_recorded.py`): the gateway's error as a status answers it has every member the real one has, each of the same JSON type, and none beside; a streamed message's recorded `error` events have no `request_id`;
- **the SDKs** (`test_gateway_sdk.py`, `test_messages_sdk.py`): each Python SDK reads an error's `request_id` and a result's `_request_id`, each the id the test knew beforehand, and a message's or chat completion's `id` ends with it;
- **the log** (`test_turns_live.py`, `test_cli.py`): under uvicorn, with the API's own log config, a request under `/v1/` writes uvicorn's access line ending with its id, the one its header says; a request under `/api/` right after, on the same kept connection, uvicorn's own line, exactly; and the 500 of a mistake nobody caught its id too; and a request under `/api/` right after one under `/v1/` whose body was over twice uvicorn's 64 kB, on the same kept connection, uvicorn's own line, exactly, on asyncio's own loop, where the earlier request's context is what the later one starts with. The config given to uvicorn is uvicorn's own but for the access handler's filter and the access formatter's field, and a record of `uvicorn.access` made outside any request is written as uvicorn writes it;
- **the description** (`test_api_description.py`): `AnthropicErrorResponse` requires `request_id`, a string; a stream's `error` is `AnthropicErrorEvent`, with `type` and `error` alone;
- **end to end** (`apps/web/e2e/gateway.spec.ts`, `messages.spec.ts`), through the proxy: OpenAI's JavaScript SDK reads an answer's `_request_id` and an error's `requestID`, Anthropic's the same two, each a UUID, and for an answer the one its `id` ends with; a stream of Anthropic's that broke off has the id as its error's `requestID`, from the stream's header; the API's own 404 below `/v1/messages/` says it in its header and its body; and the proxy's own 413 names no request.

## Measured

On 2026-12-06, on the maintainer's machine, with uvicorn 0.54.0, Starlette 1.10.0 and uvloop 0.23.0.

- **Before the build, on a throwaway server,** a small FastAPI app with one pure ASGI middleware, under both of uvicorn's HTTP readers, `httptools` and `h11`, seven requests each: a context variable the middleware set, and never set back, was read by a `logging.Filter` on the access handler, named in the log's config by its dotted path, for a whole answer, a stream, the framework's 404, and the 500 of an exception nobody caught, whose handler read the id from `request.scope`; and a request outside `/v1/` right after, on the same kept connection, had none. 10 of the 14 access lines ended with an id, the four of the requests outside `/v1/` didn't. A line read `INFO:     127.0.0.1:55836 - "GET /v1/ok HTTP/1.1" 200 OK request 87aee6e8-…`, by the access formatter's `fmt` with one more field at its end. The same under uvicorn's reloader, whose server is a process of its own; and, once built, this record's own middleware and `cli._log_config` under the reloader, on a tiny app: a 200, the 500 and Anthropic's 404 each wrote a line ending with the id its header said.
- **A request's task can start with another's context.** A second throwaway, whose middleware set the variable for a request under `/v1/` alone, five requests on one kept connection, under asyncio's own loop and uvloop, each with both HTTP readers. On asyncio's own loop, after a request with a body of 300 kB, the two requests outside `/v1/` that followed each started with that request's id in the variable, and their access lines ended with it; after a small request, the one that followed didn't. uvicorn pauses reading once a body is over 64 kB and resumes it from inside the request's task, and asyncio registers the reader again with the context it is called in. On uvloop none did, after either. With the variable set for every request, as built, every line was right on both loops, though a later request still started with the earlier one's id set. The API's containers leave uvicorn's loop to it, with uvloop in the image; the tests' servers run on asyncio's own.
- **What the middleware adds to a request,** in the process alone, no server: called around an app that answers at once, against that app bare, at the median of 7 rounds of 20,000 calls: 5.7 µs for a request at `/v1/chat/completions`, 5.5 µs at `/v1/messages`, the id's making among it, and 2.5 µs for a request outside `/v1/`.
- **On the running stack** (`make up`, the shipped config, the local model, through the proxy), with a plain client and both Python SDKs:
    - **before:** no answer under `/v1/` said `x-request-id` or `request-id`; an Anthropic error's body had `type` and `error` alone; both SDKs read `None`; and of 23 access lines none ended with an id;
    - **after:** 25 answers, 25 different ids, each a UUID in lower case. Each answer said one line of one of the two headers, `request-id` on the messages' paths and `x-request-id` on the rest: no key and a key no row has, the list and a model nobody offers, the count, a body of another form, a path no route has, a method a route doesn't take, `/v1/messagesx`, and a whole answer and a stream of each form. Each of the six errors on the messages' paths said the same id in its body. Each whole answer's `id`, and each stream's, ended with its header's id, and no event of a stream held `request_id`. A count that sent both headers of its own was answered with the server's, and what it sent was in no header, body or line of the log. `GET /api/key` and `GET /api/healthz` said neither header;
    - **the SDKs:** OpenAI's read an error's `request_id` and a chat completion's `_request_id`, Anthropic's a count's and a message's `_request_id` and an error's `request_id`, the one its body said;
    - **the log:** of 31 access lines, the 26 under `/v1/` each ended with ` request <id>` and the five others didn't; each of the 25 ids ended exactly one access line, its own request's; the six requests that asked the model each had one line of Actio's own that named them, the line that names the key, and the nineteen that asked none had their access line alone;
    - **many at once:** 320 requests, 20 at a time on kept connections, 200 of them under `/v1/`, 40 of those with a body of 180 kB, and 120 beside it: 200 different ids, each at the end of exactly one access line, of its own path and status; none of the lines beside `/v1/` ended with an id, and no line ended with an id that no answer had said;
    - **under `make dev`,** the API native, under uvicorn's reloader: four requests under `/v1/` without a key each wrote a line that ended with the id its header said, and `GET /api/healthz` uvicorn's own line.
- **Mistakes planted,** one at a time, in scratch copies of the tree, never the working tree: 31, each a way to build this wrong, of which requests are named and by what, the header and its name, the body of Anthropic's error, which id the gateway asks, holds and records by, and the log. Of the 30 of the first pass, 28 failed a test. One, the relay given another id than its request's, had been run against too few of the tests, and fails the gateway's own. The other, the variable not set for a request without an id, failed nothing: it led to the second throwaway above, and to the test of a request after a large one on its connection, which it now fails. A 31st, the header's name by the path as the server hands it, came with the two paths the review asked for. On the final tree all 31 failed a test.
- **Not measured:** a request that is cancelled; what a real stream's `error` event of Anthropic's API holds, which its documentation shows without an id; and any answer of OpenAI's own API.

## Consequences

- **Easier:**
    - a program, and whoever runs it, finds a request in the API's log by the id its answer says, whatever the answer was, with either family's SDK, which reads it by itself;
    - a refusal that names no key, a body's 400 or a key's 401, is tied to uvicorn's line of it;
    - a test knows a request's id before it asks, also of a request refused before any route.
- **Harder:**
    - **a third middleware,** and a third thing the 500 of a mistake nobody caught has to say itself, since it is sent outside them all;
    - **the access line of the gateway's requests is longer,** and whatever reads uvicorn's lines by their form has to take ` request <id>` at the end of some.
- **What it leaves:**
    - **the proxy's own 413 and 502 name no request,** in a header or a body: the API never saw them;
    - **no request under `/api/` has an id,** and a turn's lines of the log are tied to no access line;
    - **a program can't name its request itself:** an id it sends is passed over;
    - **at `ACTIO_LOG_LEVEL=warning` uvicorn writes no access line,** so a refused request leaves no line that names it;
    - **the id is said in two names,** since no one header is read by both families of SDKs;
    - **a stream's `error` event doesn't repeat it:** a program that reads only the events has it from the response's header;
    - **a request's task can start with the context of the request before it** on its connection, on asyncio's own loop, after a large body ("Measured"): the middleware's own variable is set for every request, and whatever else a request sets in its context is inherited the same way. uvicorn has an option against it, `reset_contextvars`, which is left as it is, off;
    - **an app built with `problems.install` and without the middleware** has no id for the body of an error on the messages' paths: the handlers assert that there is one, so such an app answers the web server's bare 500 there. `create_app` always adds it.
- **How to reverse it:** take out `actio.api.request_ids` and its line in `create_app`; in `actio.api.problems`, `path_of`, `request_id_header`, `keep_request_id`, `request_id_of`, `request_id_said` and `_named`, and the id from `error_response`, the handler of a body's refusal and the 500's headers; `RequestId` and `get_request_id` in `actio.api.dependencies`, and give `_ask` and both routes `NewId` again, the id made after the key's pace; `REQUEST_ID` in both forms' modules, `request_id` in `AnthropicErrorResponse` and `error_body`, and `AnthropicErrorEvent`, the stream's error written by `error_body` again; in `cli._log_config`, the filter, the field and `ACCESS_LINE_NAMED_BY`; the tests above, `test_request_ids_api.py` among them; then `make openapi`.

## Revisions

### 2026-12-06: a refused request is counted, at any level of the log

"At `ACTIO_LOG_LEVEL=warning` uvicorn writes no access line, so a refused request leaves no line that names it", under "What it leaves", still holds for the line: but such a request is counted all the same, at any level of the log, by its method, route and status, and a 429 by the limit that refused it too, which `GET /metrics`, at the API's own port, says ([ADR 0051](0051-the-api-counts-what-it-answers-and-says-it-at-metrics.md)). Its id is in no count. A fourth middleware counts every answer, `CountedRequests`, added before `NamedRequests`, which stays the outermost of the app's own and the one added last, as decision 1 has it: a request on the gateway is counted inside it.
