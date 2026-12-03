# 0009. Sessions in the database, in a cookie bound to the host

- **Status:** accepted
- **Date:** 2026-11-10

## Context

Actio has to know who is asking. Usage limits are per person, conversations belong to someone, and later the chat bots and the developer API keys act for the same accounts.

- **The first visit should just work.** Someone who opens the page gets a guest account, with no form to fill in.
- **Access must end at once** when a session is ended: by logging out, by an administrator, or when limits are abused.
- **It must work on plain `http://localhost`** and on a home network, as well as behind HTTPS.
- One person maintains it, and the Python application owns the business logic ([ADR 0003](0003-web-app-on-nextjs.md)).

## Options considered

1. **Sessions kept on the server:** a random token in a cookie, and a row per session in Postgres.
    - Pro: ending a session is deleting a row. It takes effect on the next request.
    - Pro: nothing to sign or verify, and no keys to manage.
    - Con: every authenticated request reads one row.
2. **Signed tokens (JWT)** that carry the identity, with nothing stored.
    - Pro: no database read per request.
    - Con: a token can't be withdrawn before it expires, unless the server keeps a list of withdrawn tokens. That list is a session table again.
    - Con: signing keys to protect and rotate.
3. **An authentication library or service:** Auth.js or Better Auth in the web app, or a separate server such as Keycloak.
    - Pro: social login and email flows come ready-made.
    - Con: identity would live in the web app or in another service, while the API, the bots and the API keys all need it.
    - Con: one more moving part on a 16 GB laptop.

## Decision

We chose option 1.

- **The token is 32 random bytes,** shown once: it goes into the browser's cookie. The database keeps only its SHA-256, so a copy of the `sessions` table can't be used to log in.
    - A fast hash is enough here, unlike for passwords: a random token leaves nothing to guess.
- **The cookie** is `HttpOnly`, so page scripts can't read it; `SameSite=Lax`; and has no `Domain`, so only this host receives it.
    - Over HTTPS it is also `Secure`, and named `__Host-actio_session`. With that prefix a browser accepts it only from this exact host, over HTTPS, for the whole site.
    - Over plain HTTP it is `actio_session`, without either: browsers refuse `Secure` cookies from plain HTTP sites other than localhost, and the prefix needs HTTPS.
    - `ACTIO_PUBLIC_URL`, the address people open, decides which of the two applies.
- **Requests from other sites' pages are refused,** when they would change something. A browser attaches cookies whichever page triggers a request, so another website could otherwise act as its visitor (cross-site request forgery).
    - The browser says where a request comes from, in headers a page can't forge. `Sec-Fetch-Site` must be `same-origin` or `none`. Where it is missing, `Origin` must be Actio's own address. A request with neither doesn't come from a browser, so no cookie rides along unasked, and it passes.
    - A sibling subdomain (`same-site`) is refused too: it is not this application.
    - This replaces the classic hidden form token. The client needs no extra plumbing, and the rule sits in one place in front of every route.
    - `SameSite=Lax` is a second barrier, should the first ever be misconfigured.
- **A guest is a real account** that lasts 24 hours, with one session. Ending that session deletes the guest and what it owns: nothing could ever log in to it again.
- **Row ids are UUID version 7,** made by the application. They start with the time, so new rows land together in an index.
- **Errors use one format,** RFC 9457 problem details, whichever part of the application raises them.
- **Two modules, one boundary.** `actio.identity` holds the tables and the rules and knows nothing about HTTP. `actio.api` holds the routes, the cookie and the cross-site check. The import rules keep the web framework out of the first.
- **Time is passed in.** Nothing in `actio.identity` reads the clock, so tests move time by hand: a session is alive one microsecond before 24 hours and gone at 24 hours.

## Consequences

- **Easier:**
    - logging out, and later "log out everywhere" or banning an account, is deleting rows;
    - bots and API keys can point at the same `users` table;
    - a new route asks for "who is asking" in one line, and gets a 401 in the shared format without one.
- **Harder:**
    - each authenticated request costs one indexed read. The session's "last seen" time is written at most once a minute, so reading doesn't become writing;
    - on plain HTTP the cookie travels unencrypted, like everything else there. Serving Actio to others needs HTTPS.
- **Not done yet:**
    - **limits on creating guests.** Anyone who can reach the API can create them, and expired ones are not cleaned up yet. Rate limits and the cleanup job come in later steps; until then this is for a machine you control;
    - **email and password,** which come next and turn a guest into a lasting account;
    - **workspaces.** Every row belongs to the one deployment. Adding a workspace column later is one migration per table.
- **How to reverse it:** routes depend on a `Principal`, not on how it was established. Replacing the session lookup with another scheme changes one dependency in `actio.api`.

## Revisions

### 2026-11-10: sessions of lasting accounts

Email and password arrived with [ADR 0010](0010-accounts-with-a-password.md). For sessions, that adds two rules to the ones above:

- **An account's session ends after 30 days without a request,** and each use renews it. A guest's session still ends with the guest, used or not.
- **A new session starts whenever what its holder may do changes:** on signing up, logging in and changing the password. The old token stops working.

### 2026-11-11: guests are limited and cleaned up

"Not done yet" above listed limits on creating guests, and the cleanup of expired ones. Both arrived with [ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md):

- **New guests are limited per client address,** 30 an hour by default. A browser that already has a session doesn't use the allowance up.
- **Expired guests are deleted** with what they own, in batches, each time a new guest is created. A scheduled sweep, for installations where no new guest arrives, comes with the worker process.

### 2026-11-18: a scheduled sweep

The worker process arrived ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)), and with it the scheduled sweep: every ten minutes it deletes a batch of expired guests and sessions, and a worker that starts sweeps at once, unless another has since the last ten-minute mark. The API still sweeps after each new guest.

### 2026-11-28: an API key is a second way to say who is asking

An account can now make API keys, and a request that carries one is recognized as that account ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)):

- **A key is kept as its SHA-256, and found by it,** as a session's token is, and for the same reason: it is random, and leaves nothing to guess faster. Its "last used" time is written at most once a minute, as a session's "last seen".
- **A route takes one or the other, never both:** `GET /api/key` takes a key, in `Authorization: Bearer` or `x-api-key`, and doesn't look at the cookie; a route that takes a session doesn't look at a key. The routes that make, list and revoke keys take a session.
- **Nothing above changed.** A browser never sends a key by itself, as it sends a cookie, so the check against requests from other sites has nothing to add for one.

### 2026-11-28: under `/v1/`, an error is OpenAI's

"Errors use one format, RFC 9457 problem details, whichever part of the application raises them" holds beside the developer gateway alone. Under `/v1/` the same error, raised as ever, leaves in the form OpenAI's API answers one, which its SDKs read: `{"error": {"message", "type", "param", "code"}}`, with the same status and headers. The form is chosen where the response is made, from the request's path ([ADR 0034](0034-the-gateway-answers-in-openais-form.md)).

### 2026-12-03: no answer of the API's is kept

The API's answers said nothing of being kept, but for its two streams' `Cache-Control: no-cache`. So a browser, or a cache between, could keep a conversation, what an account used of its limits, or its list of keys; and two browsers did ("Measured"). The backlog's row `p1-14`.

#### Context

- **A browser kept the API's answers,** and answered the page's next request for one from its HTTP cache alone: Chromium and Firefox, `GET /api/models`, `GET /api/conversations` and `GET /api/usage`. WebKit kept none of the three.
- **A cache between may keep them too.** RFC 9111, section 3: "A cache MUST NOT store a response to a request unless: … the no-store cache directive is not present in the response …; if the cache is shared: the Authorization header field is not present in the request … or a response directive is present that explicitly allows shared caching …; and the response contains at least one of the following: … a status code that is defined as heuristically cacheable". RFC 9110, section 15.1, names those: 200, 203, 204, 206, 300, 301, 308, 404, 405, 410, 414 and 501. The page's requests carry the session's cookie and no `Authorization`: so a shared cache may store a 200 answered to one.
- **`no-cache` doesn't keep anything from being stored.** RFC 9111, section 5.2.2.4: it "indicates that the response MUST NOT be used to satisfy any other request without forwarding it for validation", so it may be stored. Section 5.2.2.5: with `no-store`, "a cache MUST NOT store any part of either the immediate request or the response". A turn's stream that a reader joins is read by GET (`GET /api/conversations/{conversation_id}/turns/{turn_id}/stream`), and an event stream read by GET that said `no-cache`, or nothing, was kept by Chromium and Firefox.

#### Decision

**Every response the API's app sends says `Cache-Control: no-store`,** in one line, whatever its status.

- **One constant, one rule.** `actio.api.no_store` holds the value, `NO_STORE`, and a pure ASGI middleware, `NoStore`, written as `SameOriginOnly` is. When a response starts, it gives the header to every HTTP response that says no `Cache-Control` of its own, by the name in any case of its letters. It hands every message on at once, a body's as it came and a start with all of its own header lines, which it reads once, since ASGI lets them be an iterable that can be read only once, and gathers nothing of a body: the streams end, are stopped and hear their reader leave as the framework's own response has them do. Never `BaseHTTPMiddleware`, which runs the app in a task of its own and reads the response through a stream of its own. A scope that is no HTTP request passes untouched.
- **It is added after `SameOriginOnly` in `create_app`,** so it is outside it: the refusal of a request from another site's page, which that middleware sends itself, says it too.
- **The 500 of an exception nobody caught says it itself,** in the handler for `Exception` that `problems.install` registers, on both surfaces ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), revision "an error nobody gave a form leaves in its surface's"). The framework's outermost middleware, `ServerErrorMiddleware`, sends that answer, outside every middleware the app adds (Starlette 1.10.0, `Starlette.build_middleware_stack`, read in the installed source).
- **The two streams say `no-store` in place of `no-cache`,** from the same constant: a turn's and a reader's (`ui_stream.HEADERS`) and a streamed chat completion (`openai_format.STREAM_HEADERS`). A stream is right by itself, whoever sends it.
- **A response that says a `Cache-Control` of its own keeps it,** and gets no second line. No route says another today.
- **Nothing changes at the proxy.** Its own answers, the 413 of a body too large and the 502 of an API that doesn't answer, hold nothing of anyone's, and neither status is heuristically cacheable: a cache may not store one that says nothing of it.

**Why:** what the API answers is someone's, and `no-store` is the one directive that keeps a browser and a cache between from storing any of it, where `no-cache` only asks them to check before they use it again. Every response, and not only those that hold an account's data: a rule by route is one that a route added later can miss.

#### Tests

- **`apps/api/tests/test_no_store.py`, new.** Through the app, with its real routes: a 200 of JSON, a guest's list of conversations; a 201; a 204; a problem document, a 401; the 422 of a body that isn't of the expected form; the framework's own 404 and 405; OpenAI's error under `/v1/`, a 401, and a 404 there; `/api/openapi.json` and `/api/docs`: each says exactly `no-store`, in one line. Every operation of the API's description, asked with no cookie and no key, its path's parameters made up, says it, and none is answered 5xx. The refusal of a request from another site's page says it. The 500 of an exception nobody caught says it, on each surface, through a client that lets the mistake out as a server's response (`raise_app_exceptions=False`). The two streams' own headers say it, and so do a turn's stream and the stream of a reader who joins it while it is written. And the middleware alone, around an app of the test's own: a response that says none is given it as its last line, one with no `headers` at all too; one that says its own, the name in any case, keeps it and gets no second; headers that can be read only once are all handed on, with the header and with the response's own; a body sent in several messages is handed on each before the next is sent; a lifespan's and a websocket's scope pass untouched, the very scope, `receive` and `send`.
- **`apps/api/tests/test_turns_api.py` and `test_gateway_api.py`:** a turn's stream and a streamed chat completion say `no-store`, where they said `no-cache`.
- **`apps/web/e2e/not-kept.spec.ts`, new,** through the real stack in Chromium: a guest opens the page and asks one short question; once it is answered, every response the page got from a path under `/api/` said `no-store` in one line, the list of conversations and the turn's stream among them; then, from the page, `fetch("/api/conversations", { cache: "only-if-cached", mode: "same-origin" })` rejects. And a request of the test's own to `/v1/models` with no key, a 401, says it too.

#### Measured

Before the build, on 2026-12-03:

- **On the stack of `make up` at `7db66dd`, through Caddy, in Playwright's Chromium, Firefox and WebKit,** each as a new guest who opened the page: Chromium and Firefox each answered `GET /api/models`, `GET /api/conversations` and `GET /api/usage` from their HTTP caches alone afterwards. A `fetch` with `cache: "only-if-cached"` answered 200, and with `cache: "force-cache"` no new request reached the stack. WebKit kept none of the three.
- **With `Cache-Control: no-store` given to those answers,** by a proxy put in front of the stack, none of the three browsers kept any of them: `only-if-cached` rejected, and `force-cache` made a new request.
- **An event stream read by GET,** from a server of the probe's own: one that said `no-cache`, as a turn's stream did, and one that said nothing, were kept by Chromium and by Firefox; one that said `no-store`, by none of the three.
- **The page's place in the back/forward cache:** in a Chromium that keeps pages there (Playwright's, without the switch by which it turns that cache off), the page left for another and come back to by history came back with `pageshow`'s `persisted` true, before and with `no-store` on the API's answers, twice each, in turns.

After the build, the same day, by the supervisor:

- **On the stack of `make up` built from this tree, through Caddy, in the same three browsers,** each as a new guest who opened the page: none of them answered `GET /api/models`, `GET /api/conversations` or `GET /api/usage` from its cache (`only-if-cached` rejected, and `force-cache` made a new request). In the Chromium that keeps pages, the page left and come back to by history came back with `persisted` true, twice of two.
- **Every answer the page got from a path under `/api/` said `no-store`,** on the end-to-end stack built from this tree, while an account signed up, made a key with a wrong password and then the right one, and pressed "Done": 14 answers in Chromium, 15 in Firefox and 15 in WebKit, a 403 among them. And 15 of 15 on the stack of `make up`, in Chromium, where a request with a key to `GET /api/key` said it too.
- **Mistakes planted** in a scratch copy, one at a time, each run until a first test failed: 15 in this revision's source, each of which failed a test of `test_no_store.py`. The middleware not added; added inside the check of a request's site; the 500 without the header; either stream saying `no-cache`, and a turn's stream leaving the header to the middleware; a second line beside a response's own; the name compared in one case of its letters; the constant saying `no-cache`; errors, or the gateway's paths, left out; a scope that is no HTTP request given the wrapped `send`; the response's own headers replaced; a body's messages held back until the last; and the header lines read twice. The tests were written before any planting, but for the last one's: the review found by reading that a response whose headers can be read only once would lose them, the middleware was changed to read them once, and the test and the mistake were written then.
- **On a stack built from that copy without the middleware,** `e2e/not-kept.spec.ts` failed at the first answer it looked at, that of `POST /api/session/guest`, which said nothing of being kept.

#### Consequences

- **Easier:** nothing the API answered stays behind in a browser's cache, or in a cache between, once it was read: not a conversation, the usage or the list of keys, on a machine that several people use or behind a proxy that keeps.
- **What it costs:** nothing measured. The one cost looked for, the page's place in the back/forward cache, was the same with `no-store` on the API's answers as without ("Measured").
- **What it leaves:**
    - **the web app's own pages and files,** which hold nothing of a session: what may keep them is Next's to say;
    - **the fake model's stream** (`packages/fakellm`), which says `no-cache`: it is a model server's, not the API's, and serves the tests alone;
    - **the proxy's own 413 and 502,** which say nothing of being kept (above).
- **No longer hold:** in [ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md), decision 1's `Cache-Control: no-cache` for a first piece; in [ADR 0034](0034-the-gateway-answers-in-openais-form.md)'s revision "an error nobody gave a form leaves in its surface's", that the 500 is answered "with no header". Each has a dated line that points here.
- **How to reverse it:** take `actio.api.no_store` out, with its line in `create_app`, take the header out of `problems.install`'s handler for `Exception`, and give the two streams `no-cache` again; with the tests above.
