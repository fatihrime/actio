# 0051. The API counts what it answers, and says it at `/metrics`

- **Status:** accepted
- **Date:** 2026-12-06

## Context

Whoever runs an installation had nothing to read how many requests the API answered, or how many it refused, and by which limit. These records had left it so:

- [ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md), "What it leaves": "a refusal is counted nowhere, and says nothing in the log: the metrics that come later", and its option against a count of refusals beside a key's sums: "What is refused, and how often, is for the metrics that come later";
- [ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md) and [ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md), "What it leaves": "a refused request is in no log of Actio's, so an owner can't read there which key was refused, or how often", beside their decisions 8 and 9, "Nothing in the log for a refusal: a program can cause one at will";
- [ADR 0020](0020-usage-limits-on-turns.md), revision of 2026-11-22, "Still open": "no `/metrics` route exists yet. When it does, this job's result is its figure";
- [ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md), "What it leaves": "at `ACTIO_LOG_LEVEL=warning` uvicorn writes no access line, so a refused request leaves no line that names it".

What the choice had to fit, read on 2026-12-06:

- **Nothing counted:** no route, no dependency, and of the words "metrics" and "Prometheus" only sentences in ADR 0020, 0032 and 0041.
- **Prometheus's client library,** `prometheus-client` 0.26.0, released on 2026-07-24, is licensed `Apache-2.0 AND BSD-2-Clause` by its own metadata, and depends on nothing (three optional extras). A counter of its own, `Counter`, with labels, is written `actio_http_requests_total{method="POST",route="/v1/chat/completions",status="200"} 1.0`: the `_total` is the library's, values are floats, and a family's labels are written in alphabetical order. A registry with nothing counted writes each family's `# HELP` and `# TYPE` lines, and no series. A label's value with a quote, a backslash or a line break is escaped by the library.
- **Its counters write a `_created` series too, by default,** in the text format and in OpenMetrics: for each series counted, one more, a moment, `actio_http_requests_created{…} 1.79e+09`. `prometheus_client.disable_created_metrics()` turns it off for the whole process, by a global of one of its modules (the environment's `PROMETHEUS_DISABLE_CREATED_SERIES` does the same, at import). A family a program builds itself, `CounterMetricFamily`, writes it only when it is given a moment.
- **Its default registry is the process's one,** `prometheus_client.REGISTRY`, and holds collectors of the library's own (`python_gc_…`). A `CollectorRegistry()` of one's own holds nothing but what is registered in it; two such count apart; and the same name registered twice in one raises.
- **The content type:** `exposition.choose_encoder("")` gives the text format and `text/plain; version=0.0.4; charset=utf-8`. `exposition.CONTENT_TYPE_LATEST` is another value in 0.26.0, `text/plain; version=1.0.0; charset=utf-8`. Given a scraper's `Accept`, `choose_encoder` answers OpenMetrics, and writes the version the request named back into the content type: `…;version=9.9.9` came back as `version=9.9.9`. 20,000 random `Accept` values raised nothing.
- **What a middleware can read of the route** a request matched, on the real `create_app`, by a watcher inside `NamedRequests` and one outside it, which saw the same: when the response starts, `scope["route"]` is the `fastapi.routing.APIRoute` that matched, for a 405 too, and for a request whose route raised. Its `path` keeps a converter, `/v1/models/{model:path}`; its `path_format` is the path as `apps/api/openapi.json` writes it, `/v1/models/{model}`. There is none for a path no route has (404), the redirect to a path without its last slash (307), the refusal of another site's page, made before any route (403), and the framework's own `/api/docs` and `/api/openapi.json`, which are plain routes of Starlette's.
- **An exception nobody caught** passes every middleware the app adds as an `Exception`, with no response begun, and the framework's outermost middleware then sends the 500 (`starlette/applications.py`; `actio.api.problems`): no middleware of the app's sees that 500 begin ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), revision of 2026-12-03).
- **The app's middlewares,** added in this order: `SameOriginOnly`, `NoStore`, `NamedRequests`, the last the outermost of the app's own ([ADR 0009](0009-sessions-in-the-database.md), revision "no answer of the API's is kept"; ADR 0050).
- **Methods:** behind the real server, uvicorn with httptools, a method its parser doesn't know never reaches the app, `FOO` and `get` were a 400 of the server's own; one it knows does, `PURGE` and `QUERY` were the app's 405. In process, a test's client, any method reaches the app.
- **Every 429 the API answers is a `Problem` raised at one of these,** and nothing else answers one (the gateway's `FAILED` holds no 429): the key's pace, `TooFast`, raised in `RateLimits.chat_completion`; `RateLimits._spend`, called by `new_guest`, `sign_up`, `log_in`, `change_password`, `make_key`, `turn` and `warm_up`; in `actio.api.gateway`, `_too_many_at_once`, `_no_budget` and both returns of `_limit_reached`; in `actio.api.turns`, the refusal of a reader past an account's, `_too_many_answers`, `_no_budget` and both returns of `_limit_reached`.
- **The proxy** sends a request to the API by one matcher, `@api path /api/* /v1/*` (`deploy/caddy/Caddyfile`), and everything else to the web app: on the running stack, `GET http://127.0.0.1:8080/metrics` was Next's 404, `text/html`. The proxy's port is the only one published, on `127.0.0.1`; the API's container publishes none, and is on the networks `edge`, `backend` and `models`. Under `make dev` the API listens on `127.0.0.1:8000`.
- **One process:** `cli` runs uvicorn without `workers`.
- **One person maintains it:** one new dependency, no setting, no migration, and nothing of what is limited, held, counted for usage, stored or asked of a model.

## Options considered

**How the counts are written:**

1. **By hand,** the text format written here.
    - Con: the format's escaping is this code's to get right, and so would a histogram be, of the times a later step counts.
2. **By Prometheus's client library.** Chosen.
    - Pro: the text format, its escaping, and a histogram when one comes, are the library's.
    - Con: a dependency; and its counters' `_created` series, on by default (below).

**The `_created` series:**

1. **The library's switch,** `disable_created_metrics()`, thrown when the module is imported or the app made.
    - Con: a global of the library's, for the whole process: thrown by importing a module, and for every other user of the library in the process.
2. **Families of the module's own,** `CounterMetricFamily`, written from counts the module keeps itself, by a collector of its own. Chosen.
    - Pro: no switch and nothing global: a family given no moment writes no `_created`, whatever the process and however the app is started.
    - Con: the counting is the module's own, a dict for each family; and a later family made by the library's own classes, such as a `Histogram`, writes its `_created` again unless it is written the same way.

**Which registry:**

1. **The library's default one.**
    - Con: one for the process, which holds the library's own collectors: two apps in one process, as the tests run them, would count together, and a test would know no number.
2. **A registry of the app's own,** made in `create_app` and kept on the app's state. Chosen.

**Where the counts are kept:**

1. **In Valkey.**
    - Con: a write for every request, and the counts away exactly when Valkey is.
2. **In the process,** from its start, gone with it. Chosen.
    - Pro: a second API process is a second target for whoever scrapes, which is how Prometheus is meant to be used.

**Who reads them, and where:**

1. **Through the proxy, with a token,** a setting such as `ACTIO_METRICS_TOKEN`.
    - Con: a secret to make, keep and pass on, and a route on the stack's one public entry point that the token alone keeps shut.
2. **At a port of their own.**
    - Con: a second listener in the process, and a port to publish or to reach.
3. **At the API's own port, with no credential, never through the proxy.** Chosen.
    - Pro: the proxy sends the API `/api/*` and `/v1/*` alone, so nothing of the proxy's config changes; whoever reaches the API's port is inside the stack's network or on the machine that runs it, and what the counts say holds no key, account, address, model's name or anything a person wrote.

**Which format:**

1. **The scraper's choice,** by its `Accept`, as the library offers it.
    - Con: the library writes back into the content type the version a request named, and OpenMetrics adds nothing two counters need.
2. **The text format, whatever the request's `Accept`.** Chosen.
    - Pro: every scraper reads it, and nothing of the request comes back in a header.

**How a refusal is told:**

1. **A line in the log.**
    - Con: a program can bring a refusal about at will, as fast as it asks ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md), decision 8; [ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md), decision 9): its refusals would write the log.
2. **A count with a label for each key.**
    - Con: a series for every key that was ever refused, which grows with the accounts, and which key was refused said to whoever reads the port.
3. **A count by route and by limit.** Chosen.

**How many families:**

1. **One,** the requests, with a label `limit` that is empty for every answer but a refusal.
    - Con: an empty label on nearly every series, and the refusals one family read two ways.
2. **Two:** the requests, and the refusals. Chosen.

**How a 429 is held to its limit:**

1. **A class of its own for a refusal,** of which `TooFast` would be one.
    - Con: a 429 made as a plain `Problem` would still be possible, uncounted, unless the constructor refused it anyway.
2. **The type check,** by two overloads of the constructor: a status of `Literal[429]` with a limit required, and any other with none.
    - Con: tried with mypy in strict mode on a throwaway, it refused another status with a limit, and accepted `Problem(429, "…")` without one, by the variant for any `int`; and a status in a variable is no literal at all.
3. **`Problem`'s constructor:** a 429 without a limit, or another status with one, raises. Chosen.
    - Con: found when the refusal is raised, by the test of that refusal, and not when the code is checked: until then the request is answered with the 500 of a mistake nobody caught.

**Where the refusal is counted:**

1. **Where it is raised,** at each of the places above.
    - Con: the routes and the rate limits would know the counts, and a 429 could be counted and not answered, or answered and not counted.
2. **When its response starts,** by the one middleware that counts every answer, the limit kept in the request's scope by the handler that makes the 429. Chosen.
    - Pro: `actio.api.problems` knows nothing of the library, and everything is counted in one place.

## Decision

**`GET /metrics`, on the API's own port, answers in Prometheus's text format what its process has counted since it started: every request the app answers, once, by its method, the route it matched and its status; and every refusal, a 429, once more, by the limit that refused it. Nothing of any answer changes, and the proxy never hands it out.**

**1. The route,** `GET /metrics` in `actio.api.metrics`, at the root, Prometheus's own default path, and not under `/api/`, which the proxy sends the API.

- **The text format and its media type, as the library pairs them,** `exposition.choose_encoder("")`: `text/plain; version=0.0.4; charset=utf-8`, whatever the request's `Accept` says. Nothing of the request is read.
- **No part of the API's description:** `include_in_schema=False`. `apps/api/openapi.json` and the web app's types are as they were.
- **No session, no key and no limit of its own.** It is a route like any other for the rest: `Cache-Control: no-store` by `NoStore`, a `POST` to it the framework's 405 as a problem document, and counted as every request is.

**2. The counts, and the one module that knows the library.**

- **An app's own:** `Counts`, made in `create_app` and kept on `app.state.counts`, owns a `CollectorRegistry` of its own, with itself in it, and a dict for each family. Two apps in one process count apart. The library's default registry is never used.
- **Written as families of the module's own,** `CounterMetricFamily`, given no moment: no `_created` series, in any process, and no switch of the library's is thrown.
- **Counted in the app's event loop,** by the middleware, and read there, by the route: nothing else touches them.
- **Only `actio.api.metrics` imports `prometheus_client`:** an import-linter contract, `prometheus-only-in-metrics`, written as `procrastinate-only-in-jobs` is, so that the library can be replaced, by OpenTelemetry's for one, by rewriting one module. The tests may import it.

**3. `actio_http_requests_total{method, route, status}`,** "Requests the API answered, by method, route and status.":

- **Counted once for each HTTP request, when its response starts,** by one pure ASGI middleware, `CountedRequests`, never `BaseHTTPMiddleware`. A stream is counted once, at its start, with the status it started with, however it ends.
- **A mistake nobody caught** is counted as the 500 it is answered with, once: when the exception passes the middleware and no response had begun. One that came after a response began was counted then, and isn't again. A cancellation is no `Exception`, gets no answer, and isn't counted.
- **`method`:** one of `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE` and `OPTIONS`, as HTTP writes it; any other is `other`.
- **`route`:** the `path_format` of the `APIRoute` the request matched, its path as the description writes it, such as `/v1/models/{model}` or `/api/conversations/{conversation_id}`, never the request's own path; `none` for a request that matched no route of the API's: a path no route has, the redirect to a path without its last slash, the refusal of another site's page, and the framework's docs pages.
- **`status`:** the status as it was sent, as digits.
- **Where the middleware stands:** added after `NoStore` and before `NamedRequests`, so inside `NamedRequests`, which stays the outermost of the app's own and the one added last, and outside `NoStore` and `SameOriginOnly`, whose 403 it counts. It makes no answer of its own and changes no message: every message is handed on at once, as it came. A lifespan or a websocket is passed on untouched.

**4. `actio_refusals_total{route, limit}`,** "Requests refused with a 429, by route and by the limit that refused them.", by `route` as above, and `limit` one of twelve words, `problems.Limit`, written once:

| `limit` | The refusal | Raised at |
|---|---|---|
| `key_pace` | an API key asks faster than its plan's pace | `rate_limits.TooFast` |
| `key_at_once` | an API key has as many answers under way as its plan allows | `gateway._too_many_at_once` |
| `usage` | the account's usage limit, either window, and a request that alone needs more than a window | `_limit_reached`, in `gateway.py` and in `turns.py`, both returns of each |
| `providers_budget` | no model that could answer has budget left: refused for now | `_no_budget`, in `gateway.py` and in `turns.py` |
| `turn_pace` | too many messages in a short time | `RateLimits.turn` |
| `answers_at_once` | as many answers being written as the plan allows at once | `turns._too_many_answers` |
| `readers` | as many windows reading along as an account may have | `follow_turn`, in `turns.py` |
| `warm_ups` | too many requests to load a model | `RateLimits.warm_up` |
| `guests` | too many new guests from one network | `RateLimits.new_guest` |
| `sign_ups` | too many sign-up attempts from one network | `RateLimits.sign_up` |
| `logins` | too many login attempts, by the address or by the email | `RateLimits.log_in` |
| `password_attempts` | too many attempts at an account's password | `RateLimits.change_password`, `RateLimits.make_key` |

- **A 429 can't be made without its limit, and no other status carries one:** `Problem(429, …)` without `limit=`, and `Problem(503, …, limit=…)`, raise `ValueError`. `RateLimits._spend` takes the limit of each of its seven callers.
- **The handler that turns a `Problem` into its response** (`problems.install`, `raised_here`) keeps the limit in the request's scope (`problems.keep_limit`), as the request's id is kept there, and the middleware reads it when the response starts (`problems.limit_of`), and counts the refusal beside the request.
- **The limit is said nowhere else:** in no problem document, in neither of the gateway's errors, in no header and in no line of the log. Every refusal's status, words and headers are as they were.

**5. No label is taken from what a request sent** but through these rules: not its path, not its method as it wrote it, not a header.

**6. No line in the log:** ADR 0039's decision 8 and ADR 0040's decision 9 stay. A refusal writes no line, since a program can bring one about at will; the count is what whoever runs the installation reads. Which key or account was refused is said nowhere: the counts are by limit and route.

**7. Kept in the process,** from its start, and gone with it. The worker's process has no port, and counts nothing.

**8. The proxy never hands it out:** it sends the API `/api/*` and `/v1/*` alone, so through the stack's one entry point `/metrics` is the web app's 404. Nothing of the Caddyfile changes; tests hold it. It is read at the API's own port: under `make up` from inside the stack's network, as a Prometheus of one's own on the network `edge` does, or in the API's container; under `make dev` at `127.0.0.1:8000` (`docs/getting-started.md`, "What the API counts").

**Tests:**

- **the counts** (`apps/api/tests/test_metrics_api.py`, new), read through the app at `GET /metrics` and parsed by the library's own reader into exact numbers: a fresh app's text, whole, its two families' `# HELP` and `# TYPE` lines and no series, status 200, the text format's content type, `Cache-Control: no-store`; a second read counting the first, 1, then 2; the same text and content type for a scraper's `Accept` that asks for OpenMetrics and for odd ones, each on a fresh app; no path of the description the route's; a `POST` to it, the framework's 405, counted; by method, route and status exactly, two conversations' ids one series under the route's template, `/v1/models/{model}` without its converter, a path no route has, the docs pages, the redirect and the refusal of another site's page as `none`, a method a route doesn't take as that route's 405, a body's refusal, 422 under `/api/` and 400 under `/v1/`, and a key's 401; the seven methods by their names and three others as `other`, one series; a hundred paths no route has, one series, and none of them in the text; a mistake nobody caught, once, as a 500, under its route, on either surface, and one after a response began as the 200 it began with; a stream of each of the gateway's forms and a turn's, to its end and with a model that fails after its first piece, each one 200; the 499 of a program that hung up, read in process, counted as it is answered; the constructor's refusal of a 429 without a limit and of another status with one; the docs' list of the words against `problems.Limit`, in its order; each of the twelve limits brought about as its own tests bring it about, the gateway's four in both forms and the usage limit's two refusals in both places, each one 429 more and one refusal more under its route and its word, and nothing else but the read; a run of the page's ten kinds of refusal in one app, among other answers, and a run of the gateway's four in one program's app, in both forms, each 429 a refusal and nothing else one; no `_created` series after counts exist, in either format asked; two apps in one process counting apart; and the middleware alone, every message handed on as the very object it came as, counted once; a lifespan and a websocket handed on with the very scope, `receive` and `send` the server gave, what one raises leaving as it came, counted nowhere; and a cancellation, which leaves as it came, counted nowhere;
- **the refusals' answers** (`apps/api/tests/test_gateway_pace_api.py`, `test_gateway_at_once_api.py`, `test_gateway_usage_api.py`, `test_messages_api.py`, `test_rate_limits_api.py`, `test_keys_api.py`, `test_warm_up_api.py`, `test_turns_api.py`, `test_turns_running_api.py`, `test_turns_own_wait_api.py`, `test_turns_budgets_api.py`): each refusal's status, body and headers as they were, untouched; the tests that make a `Problem` of 429 themselves, in a tiny app of their own or by hand, now name its limit (`test_problems.py`, `test_gateway_api.py`, `test_messages_api.py`, `test_gateway_pace_api.py`), and the tiny apps' tests find it in no problem document and in neither of the gateway's errors, whole;
- **the description** (`apps/api/tests/test_api_description.py`): `apps/api/openapi.json` as it was;
- **the import rule:** `make lint`;
- **the proxy** (`deploy/tests/test_proxy.py`): `/metrics`, `/Metrics`, `//metrics`, `/metrics/`, `/%6Detrics`, `/api/../metrics` and `/v1/../metrics` among the paths the proxy passes a body over 2 MB on to the web app, which it would refuse on the API's routes;
- **end to end** (`apps/web/e2e/metrics.spec.ts`, new): through the stack's entry point, `/metrics`, `/Metrics` and `/%6Detrics` are each the web app's 404, and so is `/metrics/` once the test's client has followed the web app's redirect, and no body names a family.

## Measured

On 2026-12-06, before the build, on the maintainer's machine, by throwaway scripts that are not in the repository:

- **What a count costs with the library's own `Counter`,** which the code doesn't use (`prometheus-client` 0.26.0): `counter.labels(a, b, c).inc()` took 0.8 µs, and a kept child's `inc()` 0.26 µs; eight threads counting at once lost nothing.
- **What a read costs with the same,** the library's own counters: writing the text took 88 µs for 10 series, 0.84 ms for 100 and 8.5 ms for 1,000. What the code's own families cost is below.
- **The running stack** (`make up`, the shipped config), before the step: through the proxy, `GET /metrics`, `/Metrics`, `/%6Detrics`, `/api/../metrics` and `/v1/../metrics` were the web app's 404, `text/html`, and `//metrics` and `/metrics/` its 308; `/api/metrics` the API's 404 and `/v1/metrics` the gateway's. At the API itself, in its container, and from the web app's container on the network `edge`, `GET /metrics` was the API's 404, a problem document.

**Measured after the build,** on 2026-12-06 and the night after it, on the same machine, at a load of 3 to 17:

- **What the count costs a request:** the middleware alone, in the process, around an app that answers at once, against that app bare, at the median of 7 rounds of 20,000, measured twice: 0.72 to 0.75 µs for an answer at a route, with a parameter in its path or without, 0.75 µs for a path no route has, and 0.83 µs for a refusal, with its second count.
- **What a read costs,** by the code's own families, built and sorted at each read: 0.54 ms for 160 series, 13.7 kB.
- **The end-to-end stack, after its 134 tests** (built from the tree, a fake model), and this look's own requests, some twenty: its API had counted 2,530 requests in 50 series, at 23 routes, none of them a path with an id in it, 10 of them answered 429; and 10 refusals in 5 series, every 429 one of them: `key_pace` 3, `providers_budget` 3, `usage` 2, `answers_at_once` 1 and `key_at_once` 1. No `_created` series; 4.3 kB. Prometheus's own `promtool check metrics` said nothing against the text.
- **A real Prometheus,** 3.16.0, on that stack's network `edge`, with the `prometheus.yml` of `docs/getting-started.md`: its target, `http://api:8000/metrics`, was up at its first scrape, with no error; it had all 50 series, typed `counter`, with their help; and its sum of the refusals was 10. On the stack as it ran before the build, the same Prometheus had the target down: "server returned HTTP status 404 Not Found".
- **The running stack** (`make up`, the shipped config, rebuilt from the tree):
    - at the API itself, in its container, `GET /metrics` was a 200, `text/plain; version=0.0.4; charset=utf-8`, `Cache-Control: no-store`, sent an `Accept` that asks for OpenMetrics; a `POST` and a `HEAD` the framework's 405;
    - twelve requests sent through the proxy added exactly their series: two conversations' ids one series at `/api/conversations/{conversation_id}`, a model's name with a slash in it at `/v1/models/{model}`, `PURGE` and `QUERY` as `other`, and the docs page, two paths no route has and another site's `POST` as `none`;
    - through the proxy, `/metrics`, `/Metrics`, `/%6Detrics`, `/api/../metrics` and `/v1/../metrics` were the web app's 404, and `//metrics` and `/metrics/` its 308 to `/metrics`, none with a family's name in it; and under `make dev`, where the web app is `next dev`, `/metrics`, `/Metrics`, `/%6Detrics` and `/api/../metrics` were its 404;
    - the three commands of `docs/getting-started.md` were run as written: the read in the API's container, the Prometheus on the network `actio_edge`, whose target was up, and `curl http://127.0.0.1:8000/metrics` under `make dev`;
    - the API's image holds 47 packages besides Actio's three, `prometheus-client` 0.26.0 among them, `Apache-2.0 AND BSD-2-Clause` by its own metadata there; and `make smoke` passed.
- **Mistakes planted,** one at a time, in scratch copies of the tree, 53: in when a request is counted (twice at its start; a mistake nobody caught not counted, counted for a response that had begun, swallowed; a cancellation counted as a 500); in the labels (every status a 200, a method as the request wrote it, a method missing from the seven, a route's path with its converter, a request's own path for a route and for none, another word for no route and for another method, two labels changed places); in the refusals (none counted, one counted twice, under no route, its labels changed places, no limit kept by the handler, the limit said in every problem document, a 429 made without a limit, another status with one, two words changed places in the code's list); each of the seventeen places a 429 names its word, with another's, and `_spend` with one word for all; in the route and the registry (a `_created` series, a bare media type, the scraper's `Accept` followed, the route in the description, one set of counts for every app, another name, another help, the route left out); in where the middleware stands (inside the refusal of another site's page), and a websocket sent down the counting path; and in the Caddyfile, `/metrics` sent to the API. 51 failed a test at once. Two failed none: the cancellation, and the websocket, which the review found too; a test of each was written after the first pass, and on the final tree all 53 failed one.
- **The end-to-end tests,** 134, passed whole twice on the final tree, the second time on the stack the first had left.
- **Not explained:** in the one whole run of the end-to-end tests before those, on the tree as it was built, one test of the page failed, `scrolling.spec.ts`, "what stands on the page from the first…": its answer was on the page, and its end hadn't come after 5 s. Its trace shows the API's answers to that test's requests taking 0.2 to 2.1 s, five of the seven over a second. Nothing of this step runs between a stream's pieces and its reader, and that test then passed 40 times of 40 on the final tree; what made the stack slow in those seconds wasn't found.
- **Not measured:** what the count costs on a real server under many requests at once; a request cancelled on a real server; a second process of the API.

## Consequences

- **Easier:**
    - whoever runs an installation reads how many requests the API answered, by route, method and status, and how many it refused, by which limit, with a plain request or a Prometheus of their own;
    - a refusal no line of the log names is counted all the same, at any level of the log;
    - a 429 can't be added without the limit it is counted by.
- **Harder:**
    - **a fourth middleware,** and one more thing a new middleware has to stand right beside: it counts what starts inside it;
    - **a new dependency,** kept behind one module;
    - **a 429 names its limit,** and a new limit is a new word of `problems.Limit`, and a new row of the docs' table, which a test reads.
- **What it leaves:**
    - **which key or account was refused is said nowhere,** neither in the counts nor in the log;
    - **a 429 without its limit is found when it is raised,** by the test of that refusal, not by the type check; and a 429 a route answered with a response of its own, and not by raising a `Problem`, would be counted as a request and as no refusal: none does;
    - **the plan's other figures aren't there:** the time to a first token, tokens a second, the answers a model that stood in gave, a breaker's state, the queue's depth, and the hourly comparison of the usage counters with the ledger, which the worker makes in a process that has no port;
    - **no time or size of a request** is counted;
    - **the counts are a process's own,** and start at zero with it: a restart, or `make dev`'s reload, begins them again, and a second API process has counts of its own;
    - **whoever reaches the API's port reads them,** with no credential: inside the stack's network, or on the machine that runs `make dev`;
    - **`none` holds the framework's docs pages** and what is refused before any route, the refusal of another site's page among them, beside a path no route has and the redirect to a path without its last slash;
    - **a request that gets no answer isn't counted:** a cancellation, and a method the server's parser doesn't know, which never reaches the app;
    - **the usage limit's window isn't told apart:** the session's and the week's refusals, and a request that alone needs more than a window, are all `usage`;
    - **no Prometheus and no dashboard is shipped:** a Prometheus of one's own reads it, as `docs/getting-started.md` shows.
- **How to reverse it:** take out `actio.api.metrics`, with its middleware and its router in `create_app` and `app.state.counts`; `Limit`, `LIMITS`, `keep_limit` and `limit_of` in `actio.api.problems`, `Problem`'s `limit` and its check, and the limit kept by `raised_here`; every `limit=` at the places in decision 4, and `_spend`'s; the contract `prometheus-only-in-metrics` in `pyproject.toml`, and `prometheus-client` with `uv remove`; the tests above, and the paths added to `deploy/tests/test_proxy.py`; and the section "What the API counts" in `docs/getting-started.md`.

## Revisions

### 2026-12-09: the count under many requests at once, and a scrape beside streams, measured

The first thing under "Not measured" was measured at the performance run of 2026-12-09, and a scrape beside many streams with it, on `0c52cc4`: a stack of the production build with the fake model, the models' limits out of reach and plans that differ in a key's two limits, in Docker's VM with 10 CPUs and 8 GB, on the same machine, asked without a browser by scripts that are not in the repository.

- **The gateway's rate with the count and without,** in turns. The count was taken away by a scratch copy of `actio/app.py` without the line that adds `CountedRequests`, mounted over the installed one: the tree and the copy in turn, twice, each started anew and asked six bursts of 200 whole answers at once and three of 200 streamed. The tree's starts are those of [ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)'s revision of this day, in the same run, and so are its figures. The CPU time of the thread the API's event loop runs in, for each request, and the times of the bursts, least / middle / most:

    | | With the count, the tree | Without |
    |---|---|---|
    | 200 whole at once, twelve bursts | 6.14 / 6.42 / 6.70 ms | 6.21 / 6.52 / 6.79 ms |
    | 200 streamed at once, six bursts | 6.65 / 6.81 / 7.16 ms | 6.79 / 6.89 / 7.25 ms |
    | A burst of 200 whole, until the last was answered | 1,280 / 1,336 / 1,395 ms | 1,303 / 1,368 / 1,414 ms |

    **Nothing to see:** without the count the figures are a little higher, which is the spread. A count of under a microsecond in a request of six milliseconds is one part in several thousand.

- **A scrape every second beside fifty streams.** One process of the probe's own, in a container of the API's image on the stack's network `backend`, kept one connection and read `/metrics` every second, the API's counts holding 42 series, 3.7 kB. Six rounds, each with two bursts of fifty paced streams of 3.7 s beside the scrape and two without, either first:

    | | With a scrape every second | Without |
    |---|---|---|
    | A read of `/metrics`, by the scraper's clock, 132 reads | 0.79 to 11.71 ms; the rounds' middles 1.32 to 3.87 ms, their 95 of 100 6.00 to 8.25 ms | |
    | The CPU time of the event loop's thread for a stream, twelve bursts each | 21.8 to 25.5 ms | 22.2 to 24.3 ms |
    | Bursts with a wait over 40 ms between two pieces | 1 of 12: every stream once, 71 to 76 ms | 3 of 12: 6, 2 and 25 waits, 44 to 45 ms at the most |

    **A scrape costs the streams nothing that shows,** and all 1,200 streams were whole. A read takes one to twelve milliseconds beside fifty streams, where the 0.54 ms above was the read alone, in the process, of 160 series: it waits its turn in the event loop as everything does. **The one long wait beside a scrape, 71 to 76 ms in every stream of one burst, is not placed at the scrape:** bursts without a scrape had waits over 40 ms three times in twelve here, the same run's bursts of paced streams of the gateway's three forms had them with no scrape anywhere, in two of nine bursts of fifty and in six of nine of a hundred, and no read of the scrape took 12 ms. What those waits are was not looked into.

- **The counts against what was asked.** The probe of the gateway's three forms kept its own tally of every request that was answered, by method, path and status, and the API's `/metrics` was read in its container before each of the probe's two runs and after it:

    | | The API counted | The probe asked |
    |---|---|---|
    | First run: `GET /v1/models`, 200 | 470 | 470 |
    | `POST /v1/chat/completions`, 200 | 1,590 | 1,590 |
    | `POST /v1/messages`, 200 | 1,590 | 1,590 |
    | `POST /v1/responses`, 200 | 1,590 | 1,590 |
    | Second run: `GET /v1/models`, 200 | 300 | 300 |
    | Each of the three forms, 200 | 977 | 977 |

    **The same, to the request: 8,471 requests in eight series, none apart.** Beside them the API counted what the probe never asks: `GET /api/healthz`, its container's check every five seconds, and the reads of `/metrics` themselves. No refusal was made, and none was counted. **And where the outcomes differ,** 106 requests at the API's routes, with a tally of their own: without a key, without a session, with a body the route refuses, for a model nobody offers, a guest's own, and seventy at once on a plan of sixty a minute. **38 series, each the same:** 401, 400, 404, 200, 201 and 204, a path no route has as `none`, and the seventy as 60 and 10; and `actio_refusals_total{limit="key_pace",route="/v1/chat/completions"}` 10, for the ten refused. The sixty let through were 503 that minute, the measuring stack's own network having lost the fake model's name, and were counted as 503.

**Still not measured:** a request cancelled on a real server, and a second process of the API.

### 2026-12-09: a request to the gateway refused after its key's own limits has a line that names its key

Decision 6 says "Which key or account was refused is said nowhere: the counts are by limit and route", and "What it leaves" says "which key or account was refused is said nowhere, neither in the counts nor in the log". Of the log, that was too wide when it was written. Since `236a87c`, of 2026-11-29 ([ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md)), a request to the gateway that is past its key's own two limits, its pace and its number under way, writes a line at `info` that names the request by its id, the key, the account and the model, `request <id>: asked with the API key <the key's id>, of account <the account's id>, for model <the name asked>` (`_ask` in `actio.api.gateway`), before anything that can refuse it later. And the web server's line of each request under `/v1/`, at `info` too, ends with the request's id, after its status ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). What holds, of the refusals this record counts:

- **Refused before that line, and so named nowhere:** a request refused for its key's pace (`key_pace`) or its key's number under way (`key_at_once`). Neither refusal writes a line of Actio's own: such a request is in the web server's line alone, by its id and its status. And every refusal of the chat's own routes, which have no such line: no line of the log names the account a limit of the chat refused. The chat's refusal for now writes a warning by the conversation's id alone, `conversation …: no model has budget left for the request, which is refused for about … s: …`.
- **Refused after it, so that a line before the refusal names its key and its account:** a refusal for now (`providers_budget`), which writes a warning of its own too, by the request's id, `request …: no model has budget left for the request, which is refused for about … s: …`; and a usage limit's (`usage`), which writes no line of its own: the log holds that the key asked, and the web server's line of the request, by the same id, says its 429.
- **"A refusal writes no line",** decision 6's sentence before that one, was too wide as well. It holds of what this record added, and at the gateway of the refusals for a key's pace, for its number under way and for a usage limit, as read in the code. The refusal for now writes its warning, and did before this record: in the chat since `43e02e7`, of 2026-11-26, and at the gateway since `5fc6a4f`, of 2026-11-28.
- **The counts** are as decision 6 has them, by route and by limit, with no key and no account; and at `ACTIO_LOG_LEVEL=warning` neither the line that names the key nor the web server's line is written, so that no line names whom any limit refused.

The [known limitations](../known-limitations.md#metrics) say the same, in the item "The counts say how often a limit refused, never whom."
