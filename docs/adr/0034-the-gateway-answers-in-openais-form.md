# 0034. The developer gateway answers in OpenAI's form, to any API key that works

- **Status:** accepted
- **Date:** 2026-11-28

## Context

The proxy has sent `/v1/*` to the API from the start, for a gateway that a program which speaks OpenAI's API could use as it uses OpenAI's ([ADR 0004](0004-local-development-stack.md)). Nothing answered there. An account can make API keys now, and one route takes them, `GET /api/key`, which says what a key is ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)). This decision is the gateway's door: the key it takes, the form of what it answers and of its errors, and its first two routes, the list of the models on offer and one model.

What the choice had to fit:

- **The programs at the door are OpenAI's SDKs, and programs written as they are.** Read in the source of the versions in this repository, OpenAI's Python SDK 3.46.0 and its JavaScript SDK 7.65.0:
    - each chooses the class of the exception it raises by the status alone: 400, 401, 403, 404, 409, 422, 429, and 500 and over;
    - each takes the body's `error` member for the error, and reads `message`, `type`, `param` and `code` from it. Its message is the status and `message`: "Error code: 404 - …" in Python, "404 …" in JavaScript;
    - each tries a 408, a 409, a 429 and any status from 500 up twice more, unless it is told otherwise.
- **OpenAI's published specification** (`openai/openai-openapi`, MIT) defines `Error` with four members, all of them required: `message` and `type`, strings, and `param` and `code`, each a string or null. `ErrorResponse` is `{"error": Error}`. A `Model` requires `id`, `object`, `created` and `owned_by`, and the list of them `object`, which is `list`, and `data`.
- **OpenAI's guide to its error codes** names four `type`s: `invalid_request_error`, for a 400; `rate_limit_error`, for a 429; `service_unavailable_error`, for a 503; and `insufficient_quota`. It names no `type` or `code` for a key it doesn't know, or a model that isn't there. Groq's layer, whose answers are recorded in this repository, answers the first with 401 and `invalid_api_key`, and the second with 404 and `model_not_found`, both of `type` `invalid_request_error`.
- **Every error the API answers is a problem document** (RFC 9457, [ADR 0009](0009-sessions-in-the-database.md)), raised as a `Problem` wherever it happens. The refusals of a key are raised by the dependency that recognizes it, `CurrentKey`, which `GET /api/key` uses. Given a problem document, each SDK raises the class for its status, with no `code` and `about:blank` as its `type`: the Python SDK's message is "Error code: 401", without the words, and the JavaScript SDK's the status and the whole document as JSON ("Measured").
- **A model has a name of Actio's own,** such as `standard`, by which everything asks for it, and a name on its provider's server, which can change behind it ([ADR 0013](0013-the-models-on-offer-are-a-file.md)).
- **What a model's server says of it is asked, and waited for,** by `GET /api/models`, which says whether each model can answer now, and what a question to it would meet ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), [ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)).
- **One person maintains it:** no new dependency of the product, and no new setting.

## Options considered

**Where an error's form is decided:**

1. **Where it is raised:** each route under `/v1` raises OpenAI's error itself.
    - Con: the refusals of a key are raised by a dependency that `GET /api/key` shares, which would need a second form of each, or a second dependency.
    - Con: an error nobody thought of would leave as a problem document, which an SDK can't read: the framework's 404 for a path no route has, its 405 for a method a route doesn't take.
2. **Where the response is made, from the request's path.** Chosen.
    - Pro: code raises a `Problem` whatever the route, as before, and the handlers that make every error's response choose its form. One rule, which no route can leave out.
    - Con: what a `Problem` carries beyond its words, its extra members, has no place in OpenAI's form.

**What a model is called:**

1. **By its name in the models file,** such as `standard`. Chosen.
    - Pro: it is the name a request asks for it by, and stays the same when what runs behind it changes.
2. **By its name on its provider's server,** such as `fake-chat` or `openai/gpt-oss-20b`.
    - Con: two names of the file can be one model on one server, as `standard` and `local` are on the end-to-end stack, and a program could ask for neither by it.
    - Con: the name changes whenever the file gives the model another server.

**Whether the list asks the models' servers:**

1. **Yes,** and lists only the models that can answer now.
    - Con: a program that lists the models before it asks would wait for every server that wasn't asked lately, and find a model gone from the list while its server is away for a moment.
2. **No: the catalog alone.** Chosen.
    - Pro: answered at once, and the same each time, from what the installation offers. Whether a model can answer now is `GET /api/models`'s to say.

**What `created` says:**

1. **A moment of Actio's choosing,** such as when the process started, or the models file's date.
    - Con: it would read as when the model was made, which nothing here knows.
2. **0.** Chosen.
    - Pro: the member is there, as the specification and the SDKs require, and says nothing that isn't so. Its description says that it is always 0.

## Decision

**Under `/v1/`, any API key that works opens the gateway, and everything is answered in OpenAI's form: the list of the models on offer and one model, by their names in the models file, from the catalog alone, and every error, whoever raised it, as OpenAI's error. The form of an error is chosen where its response is made, from the request's path.**

**1. Any key that works opens the gateway.** A route under `/v1` takes `CurrentKey` as it is, and passes `NO_KEY` as its `responses`. No scope, and no flag in the plans file: the plan's `api_keys` says who has keys, and a key has nothing else to be kept from. A session's cookie is not looked at.

**2. Every error under `/v1/` is OpenAI's, whoever raised it.** `actio.api.problems` chooses the form where it makes the response, from the request's path (`on_the_gateway`), in the handlers of a `Problem` and of the framework's own errors. Code keeps raising `Problem`, and `get_key_use` is as it was.

- **The gateway is a path that starts with `/v1/`** (`problems.GATEWAY`): `/v1/models` is on it, and `/v10/models` isn't.
- **The error** is `{"error": {"message": …, "type": …, "param": …, "code": …}}`, always with the four members, as `application/json`, with the status and the headers the error had: `WWW-Authenticate` on a 401, `Allow` on a 405, and any other.
- **`message`** is the error's `detail`, word for word.
- **`type`** goes by the status, in one small table (`openai_format.error_type`): 429 `rate_limit_error`; 503 `service_unavailable_error`; any other status from 500 up `server_error`; every other status `invalid_request_error`. The first two and the last are the words of OpenAI's guide. `server_error` is this installation's own word for the rest, which the guide doesn't name.
- **`code`** is what the raiser gave, a keyword of `Problem` (`code=`), which a problem document never shows; and where it gave none, `invalid_api_key` for a 401, since under `/v1/` a 401 is always the key's. Otherwise `null`.
- **`param`** is `null`: no route under `/v1` takes a body.
- **A `Problem`'s extra members** have no place in OpenAI's error, and are left out under `/v1/`.
- **Left as it is, on purpose:** the handler of a request that isn't of the expected form, which answers a problem document on every path. No route under `/v1` can be refused so: none takes a body or a query, and a path's text is never refused.
- **Also as it is:** an exception nobody caught is answered 500 in plain text, on every route.

**3. The routes,** in `actio.api.gateway`, under the tag `gateway`:

| Route | Answers |
|---|---|
| `GET /v1/models` (`list_gateway_models`) | `{"object": "list", "data": […]}`: every model on offer, in the models file's order, as `GET /api/models` names them, the one that names conversations included |
| `GET /v1/models/{model}` (`get_gateway_model`) | one model, by all that follows in the path; 404 for a model nobody offers |

- **A model** is `{"id", "object": "model", "created", "owned_by"}`, exactly those four. `id` is its name in the models file, never its name on its provider's server; `created` is 0; `owned_by` is `actio`.
- **Every model is listed, whatever the key's plan:** the plans file has no way to keep a model from a plan.
- **No model's server is asked, and nothing is waited for:** the catalog alone, never `chains`, `chain_status`, `status` or `chain_as_known`.
- **A model nobody offers** is `Problem(404, "No model is called that. GET /v1/models lists them.", code="model_not_found")`. The id that was sent is not repeated: a path's text has no bound.
- **A model's id is all that follows `/v1/models/` in the path,** slashes included (`{model:path}`), looked up as it is. An SDK sends an id with a slash in it, such as `openai/gpt-oss-20b`, as one id, with the slash encoded, which the server decodes before it routes: a parameter that ended at a slash left such an id to the framework's own 404, "Not Found" with no `code` ("Measured"). No model of the file can be called so, a name there being lower-case letters, digits, `-` and `_`: it is a model nobody offers, as any other. A path that ends at `/v1/models/` names no model, and is answered the same: never with the default model, which the catalog gives for no name.
- **Nothing is counted against a rate limit:** a route that refuses whoever has no key that works is not one that anyone can call (ADR 0033).

**4. Where the code is.**

- `actio.api.openai_format`: OpenAI's form, written in one place, as `actio.api.ui_stream` is the one place for what a browser reads of a turn. The error and its table, the model and the list, as `Described` models for the API's description and as what the routes answer. It imports nothing from `actio.api.problems`.
- `actio.api.gateway`: the routes under `/v1`.
- `actio.api.problems`: its handlers answer in the form the request's surface has, and `Problem` takes `code`.

**5. The API's description** (`/api/docs`, `apps/api/openapi.json`, the web app's generated types):

- both routes are there, under `gateway`, with both ways to send a key as their security, as `GET /api/key` has;
- each error they answer is described with OpenAI's error as its body, `OpenAIErrorResponse` as `application/json`, never `Problem`, each with a description: 401 and 403 for both, 404 for the second. `describe` chooses by the path, as the handlers do;
- the 422 that the framework describes for a route with a path parameter is taken out on the gateway's paths: no route there answers one;
- the introduction says which routes take a key, and that under `/v1/` an error is OpenAI's.

**6. The proxy.** Its refusal of a body over 2 MB was a problem document on every route of the API. On the gateway it is OpenAI's error: `application/json`, `type` `invalid_request_error`, `param` and `code` `null`, with the same sentence but for its last: "Shorten the message, and send it again." is the chat's advice. In `deploy/caddy/Caddyfile`, inside `handle_errors 413`, a matcher on the request's path (`@gateway path /v1/*`) and a `handle` for it, before a `handle` that answers the problem document as before, byte for byte. Caddy 2.11.9 matches a request's path there. The matcher is the one by which the proxy sends `/v1/*` to the API, and its text is written from the API's own rule, which a test holds. It is not the API's rule to the letter: Caddy's also takes other letters' case and a doubled slash before it, `/V1/x` and `//v1/x`, where the API, which goes by the path's text as it routes it, has no route and answers a problem document ("Measured"). No SDK sends either.

**7. `make smoke`** checks the gateway too: `GET /v1/models` without a key, through the proxy, is answered 401 with `"code":"invalid_api_key"`.

**8. OpenAI's JavaScript SDK** is a dev dependency of the web app, `openai` from 7.65.0 on (`^7.65.0`, the lock file at 7.65.0), Apache-2.0 by its own `package.json`, with no dependencies of its own and Node 22 or newer, used by the end-to-end tests alone. Not pinned to the one version, as `ai` is, which the page ships: this one is a program at the door, and a newer one that reads an answer otherwise is to show as a failing test. OpenAI's Python SDK, `openai` 3.46.0, Apache-2.0, was a dev dependency of the workspace already, for fakellm's tests.

**Tests:**

- **the routes and the errors** (`apps/api/tests/test_gateway_api.py`), with a plain client and exact bodies: no key, a key no row has and two different keys, at each route, answered 401 as `application/json`, with the four members, `code` `invalid_api_key`, `type` `invalid_request_error`, `WWW-Authenticate: Bearer`, the words `GET /api/key` says for the same headers, and neither key in the answer; a key whose account's plan allows none, 403, with `code` `null`; a session's cookie and no key, 401; a key in `x-api-key` answered as one sent as a bearer; the list, from a catalog of four models, one of them the one that names conversations and one whose server isn't there, in the file's order, as `GET /api/models` names them; no model's server asked, by the list nor by a model that isn't ready; one model, and a model nobody offers, by a name of its own and by its name on its server, 404 with `model_not_found` and without the id sent; an id with a slash in it, encoded or not, and a path that ends at `/v1/models/`, the same 404; a path under `/v1/` that no route has, 404, and a method a route doesn't take, 405 with `Allow`, both OpenAI's; `/v10/models` and a path under `/api/` that no route has, problem documents as before; the table, through a small app that raises each of 400, 401, 403, 404, 405, 409, 413, 422, 429, 500, 502 and 503 under `/v1/`; and a `Problem` with extra members, a code and headers, whose headers go out on both surfaces, its code under `/v1/` alone and its extra members under `/api/` alone;
- **what OpenAI's Python SDK makes of them** (`apps/api/tests/test_gateway_sdk.py`), on the test's app in process, trying nothing twice: `models.list()` gives the models with the four members, in order, and `models.retrieve` one; a key no row has raises `AuthenticationError`, a key whose plan allows none `PermissionDeniedError`, and a model nobody offers `NotFoundError`, also by an id with a slash in it, each with its `type`, `code`, `param` and message;
- **the description** (`apps/api/tests/test_api_description.py`): every error on the gateway described with OpenAI's error, and every other as a problem document, as before; and no operation of the gateway claiming a 422;
- **the proxy** (`deploy/tests/test_compose_policy.py`): the refusal of a body too large in both forms, the gateway's matched by the API's own `GATEWAY`, with `type` by the API's own table, and the same sentence but for the chat's advice;
- **end to end** (`apps/web/e2e/gateway.spec.ts`), with OpenAI's JavaScript SDK pointed at the stack's own address with `/v1`, trying nothing twice: an account signs up and makes a key in its place on the page, and the spec reads the key the page shows; `models.list()` names the models `GET /api/models` names for the page's session, in its order, and `models.retrieve` reads one; a model nobody offers is the SDK's `NotFoundError`, with `model_not_found`, also by an id with a slash in it, which the proxy passes on as it came; a key no row has, drawn in the spec, its `AuthenticationError`, with `invalid_api_key`; and a body over 2 MB sent to `/v1/models` is answered by the proxy 413, as `application/json`, in OpenAI's form.

## Measured

On 2026-11-28, on the development machine, with OpenAI's Python SDK 3.46.0 and its JavaScript SDK 7.65.0.

- **What each SDK makes of the two forms,** given the same refusal, a 401 with the words of a key that isn't known, once as a problem document and once as OpenAI's error:
    - **a problem document:** both raise `AuthenticationError`, with no `code` and `about:blank` as its `type`. The Python SDK's message is "Error code: 401", and the words are in the error's `body` alone; the JavaScript SDK's is "401" and the whole document as JSON;
    - **OpenAI's error:** both raise `AuthenticationError` with `code` `invalid_api_key` and `type` `invalid_request_error`, and say the words: "Error code: 401 - This API key isn't known: it may be mistyped, or revoked." in Python, "401 This API key isn't known: it may be mistyped, or revoked." in JavaScript.
- **An id with a slash in it.** The Python SDK's `models.retrieve("openai/gpt-oss-20b")` asks for `/v1/models/openai%2Fgpt-oss-20b`, and the server routes the path decoded.
    - At a route whose parameter ends at a slash, as this one was first built, the framework answered it: 404, "Not Found", no `code`.
    - With the rest of the path as the id, it is `model_not_found`. A path that ends at `/v1/models/` then reaches the route with no id, for which the catalog's own lookup gives the default model: so the id is looked up as it is.
    - Through the proxy, the JavaScript SDK's same call is answered `model_not_found` too: the proxy passes the encoded slash on as it came.
- **The proxy's matcher,** in a container of the pinned image, Caddy 2.11.9, with a limit of 1 kB and a body of 3 kB, each path sent as written:
    - inside `handle_errors 413`, `@gateway path /v1/*` took `/v1/models` and `/v1/x/y`, and also `/V1/models`, `//v1/models`, `/v1//models`, `/v1/../v1/models` and `/%761/models`. `/api/keys` got the problem document, and `/v1` and `/v10/models` went to the web app, and weren't refused;
    - `path_regexp ^/v1/` in its place took the same, but for `/V1/models`: no closer to the API's rule, which takes neither `/V1/…` nor `//v1/…` for the gateway.
- **On the stack as `make up` runs it,** with the shipped config and its one model, as an account put on `dev`, with a key made for the look and revoked after it:
    - the list is 92 bytes, and goes out as it is: the proxy compresses from 512;
    - every answer was as decided, through the proxy: the list and the model by `Authorization` and by `x-api-key`; the three 401s with `WWW-Authenticate: Bearer`, a session's cookie alone among them, and none with the key that was sent; `model_not_found`; a path no route has, 404, with a key or without; a method a route doesn't take, 405 with `Allow: GET`; and a body of 3 MB, 413 in OpenAI's form at `/v1/models` and as the problem document at `/api/keys`. The same refusals under `/api/` were problem documents;
    - the Python SDK read the list as a page of `Model`s, and each refusal as its own error. With its retries as it ships them, it sent a key no row has once: a 401 isn't tried again;
    - `GET /v1/models` took 2.6 to 2.7 ms at the median and 3.5 to 4.1 ms at the 95th percentile, over 200 requests on one connection, twice; `GET /api/key` beside it, 2.5 to 2.6 ms and 4.3 to 4.6 ms. The list costs what recognizing its key costs;
    - the API's log said nothing of any of it but its access lines.
- **The end-to-end spec** passed 20 of 20: its two tests ten times over on one stack, the body of 2.5 MB answered 413 each time.
- **Mistakes were planted,** one at a time, in a scratch copy of the tree: 50 in the format, the routes, the handlers, the description and the Caddyfile, against the API's tests and the proxy's policy test, and 4 on a stack built from the copy, against the end-to-end spec. The tests of an id with a slash were written with the route's change, before any planting.
    - Of the 50, two failed nothing: a 401's own code said in the place of a code its raiser gave, which no route raises, and a path with `/v1/` further in taken for the gateway's. Each got a case, and fails it.
    - Seven mistakes in the description were caught first by the recorded description. With every test run, five also fail the test written for them. An empty description, which the framework fills with the status's own words, and a schema left out of the description fail the recorded description alone.
    - The 4 each fail the spec: the proxy's refusal as a problem document under `/v1/`; an id that ends at a slash; a 401 without its code; and a list in another order than the page's.

## Consequences

- **Easier:**
    - a program written for OpenAI's API, with an SDK of OpenAI's or one like them, lists the models of an installation with a key its owner made, and reads each refusal as one of its own kind, with its words and its code;
    - a route added under `/v1` answers its errors in OpenAI's form by raising a `Problem`, as any route does, and its description says so;
    - a program that lists the models is answered at once, whatever the models' servers are doing.
- **Harder:**
    - **two forms of error,** chosen by the path: a test of an error under `/v1/` reads OpenAI's, and one beside it a problem document;
    - **the proxy's refusal of a body too large is written twice,** once in each form, and a test holds the two together.
- **What it leaves:**
    - **nothing under `/v1` answers a question:** no route takes a conversation's messages;
    - **a `Problem`'s extra members are not said under `/v1/`,** such as a usage limit's `window` or a model's `model_status`: only its words, its status, its headers and its code;
    - **a request that isn't of the expected form has no form of its own there,** since none can be made: its refusal is a problem document on every path;
    - **an exception nobody caught is answered in plain text,** as on every route: an SDK raises its error for a 500, with no `code`;
    - **no answer names its request by an id:** the SDKs read `x-request-id`, which the API doesn't send, and find nothing;
    - **another site's page can't call `/v1` from a browser:** the API sends no CORS headers;
    - **every model is listed for every plan,** as every plan may ask every model.
- **How to reverse it:** take out `actio.api.gateway` and its router in `actio.app`, `actio.api.openai_format`, the gateway's branch of the handlers and of `describe` in `actio.api.problems`, with `GATEWAY`, `on_the_gateway` and `Problem`'s `code`; the `handle @gateway` of the Caddyfile's `handle_errors 413`; the smoke check; `apps/api/tests/test_gateway_api.py`, `apps/api/tests/test_gateway_sdk.py`, `apps/web/e2e/gateway.spec.ts` and `openai` among the web app's dev dependencies; and the changes to `test_api_description.py` and `test_compose_policy.py`. Then `make openapi`. Keys stay as they are.

## Revisions

### 2026-11-28: a route under `/v1` answers a question, and a body's refusal has a form there

`POST /v1/chat/completions` answers a program's messages with one whole chat completion ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)). It is the first route under `/v1` that takes a body, and three things of this decision change with it:

- **A body that isn't of the expected form is a 400 under `/v1/`,** OpenAI's own status for it, in OpenAI's form: the handler of `actio.api.problems` that answers it chooses by the path, as the other handlers do. Its `message` names the first thing wrong, where it is and what is wrong in the framework's words, and how many more there are; its `param` is that place, as the request wrote it, such as `messages[0].content`, and `null` for the body itself; its `code` is `null`; and it never repeats what was sent. Beside the gateway, the 422 problem document is as it was, byte for byte. In the description, a route under `/v1` that takes a body lists its 400 itself, and the framework's 422 stays taken out there.
- **`param` is no longer always `null`.** `Problem` takes it, as a keyword that only OpenAI's error says, as `code` is, and `openai_format.error_response` puts it there: the member of the request an error is about, such as `stream` for a stream asked for, or `reasoning_effort` for reasoning asked of a model that can't. A problem document never shows it. The description of `OpenAIError.param` says so.
- **A 429 whose raiser gave no code says `rate_limit_exceeded`** (`openai_format.CODES`), as a 401's says `invalid_api_key`: a refusal for now, which a provider's budget makes. A usage limit's 429 gives its own, `insufficient_quota`.

"Nothing under `/v1` answers a question" and "a request that isn't of the expected form has no form of its own there", under "What it leaves", no longer hold. **Tests:** `test_gateway_api.py`, a body's refusal through a small app on the gateway and beside it, a `Problem`'s `param` said under `/v1/` alone, and a 429's code by its status; `test_api_description.py`, the new route's errors as OpenAI's and no 422 claimed under `/v1/`.

### 2026-12-03: an error nobody gave a form leaves in its surface's

Two things this decision left are done, in the backlog's group for the developer gateway, which comes before the phase's tag: an exception nobody caught, answered 500 in plain text on every route ("Also as it is", under "Decision", and "What it leaves"), and the proxy's refusal of a body too large, which took the gateway's form by Caddy's own path matcher and not by the API's rule (6, "The proxy", and "The proxy's matcher" under "Measured"). A third was found while the first was looked at: the proxy's own 502, when the API doesn't answer, had no body at all. Each leaves in the form of the surface it was asked on now.

#### Context

- **An exception nobody caught** was answered by the framework's outermost middleware itself, Starlette's `ServerErrorMiddleware`: 500, `text/plain`, `Internal Server Error`, on every route. `problems.install` registered handlers for `Problem`, the framework's `HTTPException` and `RequestValidationError`, and none for `Exception`. An SDK of OpenAI's raised its error for the status, with no words and no `type`, and the page said "The server didn't answer as expected (500)." Read in the source of Starlette 1.10.0 and FastAPI 0.162.0, and then run:
    - a handler registered for `Exception` becomes that middleware's handler, and the middleware is the outermost, around `SameOriginOnly` too;
    - it is called for an `Exception`, never for a `BaseException` such as a cancellation;
    - its response is sent only when no response has begun, and the exception is raised again in every case ("We always continue to raise the exception", `starlette/middleware/errors.py`): so the server logs it as before, and a test's client that raises the app's exceptions still raises it.
- **The proxy chose the form of its 413 by its path matcher,** `@gateway path /v1/*`, inside `handle_errors 413`. Caddy's `path` matcher ignores the letters' case, merges doubled slashes and resolves dots before it matches. The API's rule is the path's text (`problems.on_the_gateway`), on the path as its server hands it to the app, which is percent-decoded (uvicorn: `urllib.parse.unquote` of the raw path) and nothing else tidied. The two disagreed on six odd paths of seventeen (under "Options considered").
- **When the API doesn't answer, the proxy answers 502 itself,** and that 502 had no body and no `Content-Type`, on every path tried. Each of four kinds of "doesn't answer" is a 502 of the proxy's own ("Measured"): nothing listening at the port, a name nobody has, as of a container that is gone, a connection that is never made, and a connection taken and closed without a word, as in the race of [ADR 0004](0004-local-development-stack.md)'s revision of 2026-12-02. It is what a program meets while the API restarts: an SDK raised its error for the status, with no words, and the page said "The server didn't answer as expected (502)."

#### Options considered

**Which matcher tells the gateway's paths, for the proxy's own errors.** Each was run inside `handle_errors 413`, in the pinned image, with a body over the limit sent to each path as it is written, beside the form of the API's own 404 for the same path, under uvicorn ("Measured"):

| Path | The API's 404 | A: `path /v1/*` | B: `path_regexp ^/v1/` | C: the expression |
|---|---|---|---|---|
| `/v1/x` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |
| `/api/x` | problem | problem | problem | problem |
| `/v10/x` | problem | not refused (the web app's) | the same | the same |
| `/V1/x` | problem | **OpenAI's** | problem | problem |
| `//v1/x` | problem | **OpenAI's** | **OpenAI's** | problem |
| `/v1//x` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |
| `/%761/x` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |
| `/v1%2Fx` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |
| `/x/../v1/x` | problem | **OpenAI's** | **OpenAI's** | problem |
| `/v1/../api/x` | OpenAI's | **problem** | **problem** | OpenAI's |
| `/./v1/x` | problem | **OpenAI's** | **OpenAI's** | problem |
| `/api/../v1/x` | problem | **OpenAI's** | **OpenAI's** | problem |
| `/v1/` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |
| `/v1` | problem | not refused (the web app's) | the same | the same |
| `/v1/x?a=/v1/` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |
| `/API/x` | problem | problem | problem | problem |
| `/v1/%00` | OpenAI's | OpenAI's | OpenAI's | OpenAI's |

1. **A: Caddy's path matcher, as it was.**
    - Con: it disagrees with the API on 6 of the 17. It takes `/V1/x`, `//v1/x`, `/x/../v1/x`, `/./v1/x` and `/api/../v1/x` for the gateway's, and `/v1/../api/x` for none of it.
2. **B: a regular expression on the path,** as tried at the decision.
    - Con: it disagrees on 5: it reads the path as Caddy tidied it, but for the letters' case.
3. **C: an expression on the request's path,** `{http.request.uri.path}.startsWith("/v1/")`. Chosen.
    - Pro: it agrees with the API on all 17. Caddy hands it the path percent-decoded, as uvicorn hands it to the app, and nothing else tidied.
    - Pro: its text is the API's rule, `problems.GATEWAY`, which a test holds.
4. **D: the same on the path as the client first sent it,** `{http.request.orig_uri.path}`.
    - It answered as C on all 17. C is the one written: it is the path as the proxy would pass it on.

#### Decision

**1. A mistake of the API's own is answered in the form of the request's surface.** `problems.install` registers one more handler, for `Exception`, which answers `error_response(request, 500, NOT_CAUGHT)`: under `/v1/` OpenAI's error, `type` `server_error` by `openai_format.error_type(500)`, `param` and `code` `null`, and elsewhere a problem document; with no header.

- **The words** are a constant of `actio.api.problems`, `NOT_CAUGHT`: "Something went wrong on the server. Its log says what happened." The page shows a problem's `detail` to people as it is.
- **Nothing of the exception is in the response,** neither its text nor its kind: its text may quote what people wrote.
- **The handler logs nothing:** the server logs the trace once, as before, and a line of the handler's own would say it twice.
- **Nothing else changes.** A `Problem`, the framework's 404 and 405 and a body's refusal are answered as they were. A response that has begun is left as it is: the gateway's stream still ends with a failed answer's words as its last event after its first piece. The gateway's route still raises a mistake of Actio's own, once, and what answers it is now this handler. The API's description doesn't change: no route lists a 500.

**Why:** an SDK reads OpenAI's error, and the page a problem's `detail`, and plain text gave neither anything to say. The framework's own place for it answers only while nothing has been sent, and raises the exception again, so the log is as it was: a middleware of Actio's own that caught `Exception` would have had to do both again.

**2. The proxy tells the gateway's paths by the API's own rule.** In `deploy/caddy/Caddyfile`, in the site's block beside `@api`: `@gateway expression` with C's text, written from `problems.GATEWAY`, which both of the proxy's error routes use. A site's named matchers are seen inside its `handle_errors`, and Caddy refuses one that is defined there again ("Measured"): so one definition serves both routes. `@api path /api/* /v1/*`, which sends requests to the API, stays as it is: what it sends there that isn't the gateway's by the API's rule, such as `/V1/x`, the API answers with a problem document, and so does the proxy now.

**Why:** C alone agrees with the API on every path tried, and its text is the API's own.

**3. The proxy's own 502 has the surface's form on the API's routes.** A second error route, `handle_errors 502`, beside the one for 413, which handles what `@api` takes and nothing else, and inside that:

- **on the gateway's paths,** by `@gateway`, first: `application/json`, exactly `{"error":{"message":"The server isn't answering right now. Try again in a moment.","type":"server_error","param":null,"code":null}}`, its `type` by `openai_format.error_type(502)`;
- **on the other paths that go to the API:** `application/problem+json`, exactly `{"type":"about:blank","title":"Bad Gateway","status":502,"detail":"The server isn't answering right now. Try again in a moment."}`;
- **on every other path,** the web app's, the 502 as it was, with no body: a page's path gets no JSON, whatever its text. That is why both forms are chosen inside `@api`, which says where the request went. As this was first built, the gateway's form was chosen by `@gateway` alone, and a path the web app is sent whose text starts with `/v1/`, as `/v1/../chat` does, got OpenAI's error: the review found it, and a test holds it now ("Measured"). The 413's route needs no such care: only a request that `@api` took is refused for its size;
- **no header beside `Content-Type`:** an SDK tries a 502 twice more by itself, which is right while a server restarts;
- **an error route is for the proxy's own errors:** what the API answers, a 502 of its own among them, as for a call required and not made, with its words and its `x-should-retry: false`, is passed on as it is, headers and all ("Measured");
- **502 alone:** it is the one status the proxy was seen to answer for a server that is away. Its `reverse_proxy` has no time limit of its own and no health check, from which a 504 or a 503 of the proxy's own would come. Whoever adds one gives its status its two forms there, as the comment at the block says.

**Why:** what a program meets while the API restarts, and the page while it can't reach it, is said in words each reads, in the form the other errors of the same path have.

#### Tests

- **`apps/api/tests/test_gateway_api.py`:** routes of the small app that raise a mistake that is no `Problem`, under `/v1/` and under `/api/`, asked through a client that lets a mistake of the app's out as the response a program would get (`raise_app_exceptions=False`): on each surface 500, its media type and its body, whole and exact; neither the exception's text nor its kind's name in the body or a header; neither `Retry-After` nor `x-should-retry`; and through a client that raises the app's exceptions, the same request raises it. A chat completion asked whole whose model's script raises such a mistake, read through a client that lets it out: 500, OpenAI's error, these words. The two tests of a chat completion's mistake that hold "raised by the route, once" pass unchanged, and one of them holds a stream that has begun as it was, its last event a failed answer's words after a piece.
- **`apps/api/tests/test_gateway_sdk.py`:** the same chat completion, the SDK's transport told not to raise the app's exceptions, is the SDK's `InternalServerError`, with its status, its message, its `type` and its `code`.
- **`apps/api/tests/test_turns_live.py`,** the app under uvicorn on a port: the mistake is answered 500 in OpenAI's form, and exactly one record of the log carries its trace, the server's "Exception in ASGI application", and nothing else is said at a warning or above.
- **`deploy/tests/test_compose_policy.py`,** read from the Caddyfile: the one `@gateway` tests the request's path, `http.request.uri.path`, against `problems.GATEWAY`; the 502's error route handles what `@api` takes and nothing else, and inside that the gateway's paths first, then every other; each of the two has its `Content-Type` and no other header; its two bodies parse, the gateway's exactly the four members with `type` by `openai_format.error_type(502)`, and the problem's `title` `HTTPStatus(502).phrase`, both with the same sentence; and `@api` is defined once, as `path /api/* /v1/*`.
- **`deploy/tests/test_proxy.py`, new:** the proxy run alone, in the image its Dockerfile's `FROM` line names, with the tree's Caddyfile mounted, and as its upstreams its own health listener, a server that is there, or a port where nothing listens, one that is away; each request sent with its path as it is written, by `http.client`. A request whose head says a body over 2 MB, with none of the body sent, at each of the 15 paths of the table that go to the API, is refused 413 in OpenAI's form exactly when `problems.on_the_gateway` says so of the path as the API's server hands it to the app, its query left off and percent-decoded, and in a problem document otherwise, both bodies whole: the proxy refuses by the length said, so nothing rests on how much of a body the sockets on the way hold while nobody reads it. Such a body sent whole to `/v10/x` and `/v1`, the web app's, is passed on. With the server away, `GET /v1/models` and `POST /v1/chat/completions` are OpenAI's error, `GET /api/models` and `GET /V1/models` the problem document, each whole and exact, with its type, and `/`, `/chat` and `/v1/../chat`, a page's path whose text starts as the gateway's do, a 502 with no body; none says `Retry-After` or `x-should-retry`. With the server there, the same requests are passed on. Without Docker it is skipped, and under `ACTIO_REQUIRE_DOCKER=1` it fails, as the tests on Postgres and Valkey are: it runs the proxy through the root `conftest.py`'s `throwaway_container`.
- **`apps/web/e2e/gateway.spec.ts`,** through the real stack: for `/V1/models` and `//v1/models`, the API's own 404 and the proxy's 413 are each a problem document, and for a path under `/v1/` that no route has, both are OpenAI's error. Its test of a call required of a model that answers in words reads the API's own 502 through the proxy, its words and its `x-should-retry: false`, as before.

#### Measured

On 2026-12-03, on the development machine, at a load of 3.7 to 9.9, with Starlette 1.10.0, FastAPI 0.162.0 and uvicorn 0.54.0, and Caddy 2.11.9 in its pinned image.

- **An exception nobody caught, under uvicorn:** five mistakes, a route's under `/v1/` and under `/api/`, a dependency's, and two after a streamed response had begun, left five "Exception in ASGI application" with five traces in the log, as before and with the handler alike. With the handler, the three that had sent nothing were answered in their surface's form; the two that had begun were as before, their connection closed in the middle.
- **The matchers,** in the table above: a limit of 1 kB in each, a body over it, each path sent as it is written (`curl --path-as-is`); the API's side, `problems.install` on an app with no route, under uvicorn.
- **A server that is away.** As it was, with nothing listening at the upstream's port, the proxy answered 502 with no body and no `Content-Type` on every path tried, the gateway's, the API's other routes' and a page's. With an error route for the API's routes, each of four ways was a 502 in the surface's form there, `/V1/models` with the problem document, and one with no body on a page's path: a port where nothing listens; a name nobody has; an address that never answers a connection, after the probe's dial of 2 s; and an upstream that takes the connection and closes it without a word.
- **What the API answers is passed on,** with error routes for 502 and for 413 in the site's block: an upstream's own 502, with its body and its `x-should-retry: false`, and its own 413, each as the upstream wrote it, headers included.
- **A named matcher of the site's block can't be defined again inside its `handle_errors`:** `caddy validate` refused a Caddyfile with `@api` defined in `handle_errors 502` too, "matcher is defined more than once: @api", and took the repository's, with `@gateway` defined beside `@api` alone, which both error routes use.
- **The repository's Caddyfile, run alone in the pinned image** as `test_proxy.py` runs it, answered within about a second. With its upstream its own health listener, every request it passed on was answered 200; with its upstream a port where nothing listens, 502. A body over 2 MB that says its length was refused 413 before anything was passed on, with either; one sent in chunks only once its upstream read it, which the health listener never does.
- **The proxy refuses by the length a request says.** A request whose head said a body of 2.2 MB, with none of it sent, was answered 413 at once on five paths of the API's. On `/v10/x` and `/v1`, which it passes on, the same head with none of the body, and with the body's first 1 byte to 64 kB, was not answered within 5 s, in 52 requests of 52. With the 2.2 MB sent whole, as a program sends them, each of the two was answered 200 at once, and a path of the gateway's and one of the API's other routes 413, 300 times of 300 each.
- **A page's path whose text starts with `/v1/`,** `/v1/../chat`, which the proxy sends the web app, with the server away: OpenAI's error while the 502's forms were chosen by `@gateway` alone, where the test of that path failed, and a 502 with no body once they were chosen inside `@api`.
- **On the stack as `make up` runs it,** the proxy's server refuses some requests before any route: a header of 200 kB, and a path of 100 kB under `/v1/`, 431; a request line that isn't HTTP, and a bad escape in the path, `/v1/%zz`, 400; each as `text/plain`, which no line of the config changes.

#### Consequences

- **Easier:** a program meets an error it can read, with words, on every path of the gateway, for a mistake of Actio's own and for the API away for a moment, which an SDK tries again by itself; and the page has a sentence to show for both.
- **Harder:** the proxy's own 502 is written twice, once in each form, as its 413 is, and the tests hold the two together.
- **What it leaves:**
    - **a page's path still gets an empty 502** from the proxy, when the web app doesn't answer;
    - **a request the proxy refuses before any route** is answered in its server's own plain text, 431 or 400: a header of 200 kB, a request line that isn't HTTP, a bad escape in the path. No line of the config changes that, and no SDK sends such a request;
    - **a 504 or a 503 of the proxy's own** has no form, since none can come today: whoever gives its `reverse_proxy` a time limit or a health check gives its status its two forms.
- **No longer hold:** "Also as it is: an exception nobody caught is answered 500 in plain text, on every route", under "Decision"; in its 6, the matcher `@gateway path /v1/*` inside `handle_errors 413`, which is "the one by which the proxy sends `/v1/*` to the API", and that it "is not the API's rule to the letter"; and "an exception nobody caught is answered in plain text", under "What it leaves".
- **How to reverse it:** take the handler for `Exception` and `NOT_CAUGHT` out of `actio.api.problems`; put `@gateway path /v1/*` back inside `handle_errors 413`, in the place of the site's `@gateway`, and take `handle_errors 502` out of the Caddyfile; with the tests above, `deploy/tests/test_proxy.py` and the root `conftest.py`'s `throwaway_container` among them.

### 2026-12-03: the 500 of a mistake nobody caught says `no-store`

The 500 of the revision before has one header now, `Cache-Control: no-store`, where it had none: its handler says it itself, since no middleware the app adds sees that answer. The reasons, the measurements and the tests are in [ADR 0009](0009-sessions-in-the-database.md)'s revision "no answer of the API's is kept".

### 2026-12-04: the gateway's messages' paths answer in Anthropic's form

On `/v1/messages` and every path below it, every error is Anthropic's, `{"type": "error", "error": {"type", "message"}}`, and no longer OpenAI's ([ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)). The form is still chosen where the response is made, from the request's path, by the same handlers, now among three: Anthropic's on those paths (`problems.on_the_messages`, asked first), OpenAI's on the rest of `/v1/` (`on_the_gateway`), and a problem document everywhere else. The proxy's 413 and 502 choose among the three the same way, by a second expression on the request's path, `@messages`, nested inside `@gateway`. "Every error under `/v1/` is OpenAI's", in decision 2, holds for the rest of `/v1/`.

### 2026-12-06: a chat completion says its key's pace in OpenAI's headers

Where the plan of a key's account states a pace, every answer of `POST /v1/chat/completions` from the request's token of it on, its errors among them, carries three headers more of OpenAI's form, the ones its API says a pace of requests in: `x-ratelimit-limit-requests`, the plan's number; `x-ratelimit-remaining-requests`, the whole tokens the take left; and `x-ratelimit-reset-requests`, how long from the take until the bucket is full again, in Go's notation, as OpenAI's documentation and Groq write such a time, `20s` or `1m0s` (`openai_format.rate_limit_headers`, [ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The refusal for the pace says `retry-after-ms` too. None of OpenAI's headers of tokens is said, and no route of the gateway's but the two that take a token says any of them. An error's body, its `type`, `code` and `param`, are as decision 2 has them. **Tests:** those named in ADR 0048.

### 2026-12-06: a usage limit's refusal says the account's windows in headers

"A `Problem`'s extra members are not said under `/v1/`, such as a usage limit's `window` or a model's `model_status`", under "What it leaves", still holds of the members: none is said, in the body or as a header. Beside its words, its `Retry-After` and its `x-should-retry`, the usage limit's refusal now says each window of the account's plan as it stands, nothing held for it, in headers of Actio's own, the same on both of the gateway's routes: `x-usage-session-limit`, `x-usage-session-remaining` and `x-usage-session-reset`, and the week's three, as every answer past the hold on the account's credits says them ([ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)). Which window refused it, its `window`, is said in its words alone; `alternatives` and `model_status` are not said under `/v1/`. An error's body is as decision 2 has it. **Tests:** those named in ADR 0049.

### 2026-12-06: every answer under `/v1/` names its request

"No answer names its request by an id: the SDKs read `x-request-id`, which the API doesn't send, and find nothing", under "What it leaves", no longer holds. Every answer under `/v1/`, an error or not, says its request's id in one line of `x-request-id`, which OpenAI's SDKs read, and on the messages' paths of `request-id`: the gateway's one id of the request, made as it comes in, before any route, which the log's lines say ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). The 500 of a mistake nobody caught, with "one header" in the revision "the 500 of a mistake nobody caught says `no-store`", has two on the gateway: its handler says the request's id too. OpenAI's error is as decision 2 has it, with no member for the id. **Tests:** those named in ADR 0050.
