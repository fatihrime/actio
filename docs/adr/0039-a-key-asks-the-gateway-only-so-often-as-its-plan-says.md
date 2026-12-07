# 0039. A key asks the developer gateway only so often, as its account's plan says

- **Status:** accepted
- **Date:** 2026-11-29

## Context

`POST /v1/chat/completions` answers a program that carries an API key ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)), and nothing said how often one key may ask. What the earlier decisions left:

- **ADR 0011** counted the open routes in token buckets in Valkey, and named "limits per API key, which come with the gateway" as not done yet;
- **ADR 0033** left "no limit of its own for a key": nothing counts how often keys are made or tried, a key of 256 bits not being guessed;
- **ADR 0035** left "no limit of the gateway's own, neither a pace for a key nor answers at once": a key's account is bounded by its usage limits and the providers' budgets, and the chat's rate limit on turns and the plan's answers at once aren't asked.

What there is already, and what it doesn't do:

- **an account's usage limits** ([ADR 0020](0020-usage-limits-on-turns.md)) bound what its answers cost, in credits, a session and a week: not how often it asks. A model that costs nothing is never refused by them, and a request that fails costs nothing;
- **the providers' budgets** ([ADR 0030](0030-the-providers-budgets-are-counted.md)) are the installation's, shared by every account: one program that loops by mistake spends them for everybody, and a local model has none;
- **the gate in front of a model's server** ([ADR 0023](0023-answers-that-wait-their-turn.md)) orders the answers that wait there, fairly between accounts, and refuses none.

So a program that loops by mistake asks as fast as it can, and each of its requests gets as far as the models' statuses, the budgets and the credits, and most of them on to a model. What the choice had to fit:

- **The rate limiter is there,** `actio.core.rate_limit`: a token bucket per limit and subject, in Valkey, all or nothing, atomic across processes, told the time, tested against a plain token bucket, and keyed by the limit's name and a hash of the subject. A refused attempt takes nothing.
- **OpenAI's SDKs wait out a `Retry-After` by themselves** ("Measured").
- **One person maintains it:** no new dependency, no setting, no migration.

## Options considered

**Whose pace** (decision 1):

1. **A key's own,** a bucket for each key. Chosen.
    - Pro: a key is a program. One program's burst doesn't refuse another's, and a key is what its owner revokes when a program misbehaves.
    - Con: an account's bound is its keys times the pace, and a key made anew starts with a whole bucket.
2. **The account's, over all its keys.**
    - Pro: one number bounds the account, however many keys it makes.
    - Con: one program that loops refuses every other program of the account, and the owner can't tell which key did it from the refusal.
3. **Both.**
    - Con: two numbers to state and to explain, and two buckets to take from in one call, for a bound the plan's number of keys already gives.

**Who says the number** (decision 2):

1. **A setting,** `ACTIO_LIMIT_…`, as the chat's pace on turns.
    - Con: one number for every account. An installation with two plans that allow keys wants two paces.
2. **The plan,** a member of the plans file. Chosen.
    - Pro: the plan already says what an account may use, and how many keys among it. A change of plan holds from the next request, as every member's does.
    - Con: one more member of the file, and the one rate limit that isn't a setting.
3. **The key itself,** set when it is made.
    - Con: its owner would set it, where the installation is what it protects; and a key's row would need a column, with a migration.

**Where it is counted** (decision 5):

1. **First thing after the key.**
    - Con: a body of the wrong form, a member refused by name and a model nobody offers, which cost nothing to refuse, would take a token too, and a program that sends one by mistake would see its next good request refused.
2. **Where a turn's pace is: after what costs nothing to refuse, right after the model's name is found.** Chosen.
    - Pro: a refusal has to cost less than the work it refuses, and what is refused before it cost nothing. From there on every request costs something: a look at the model's status, the budgets, the credits.
    - Con: a request refused later, for a model that isn't ready, a usage limit or a refusal for now, has taken its token.
3. **Last, so that only a request that reaches a model counts.**
    - Con: every request refused for its pace would have cost the status, the budgets' look and the hold first, and the refusals for now and for usage would be asked as often as a program likes.

**What is counted** (decision 3):

1. **Requests.** Chosen.
    - Pro: what an answer costs is the usage limits', counted in credits; how often is this one's.
2. **Tokens too,** a minute's.
    - Con: tokens are known only once an answer is written, by guess before: a second bucket counted the way a model's budget is, for what the credits bound already.

**How it is counted** (decision 3):

1. **The limiter's token bucket.** Chosen.
    - Pro: written, tested against the plain definition, atomic, one number per key in Valkey, and it says how long to wait. N at once, then a steady pace.
    - Con: the time a token takes to come back is counted in whole milliseconds, rounded down ("Measured").
2. **A count per clock minute.**
    - Con: twice the pace fits around a minute's edge.
3. **A log of moments,** each request's, counted over the last minute.
    - Con: one entry per request, and a script of its own.

## Decision

**A plan of the plans file may say how many chat completions one API key of an account on it may ask for in a minute, `key_requests_a_minute`. `POST /v1/chat/completions` takes a token of the key's own bucket in the rate limiter right after the model's name is found, and a key that asks faster is refused before anything is asked of a model, with a 429 in OpenAI's form that says how long to wait.**

**1. The pace is a key's own.** Each key has a bucket of its own, by the key's id (`KeyHolder.key_id`): never by its account, its name or its prefix, which two keys can share. Two keys of one account each have the whole pace.

**2. The plan says it:** `key_requests_a_minute` under `[plans.<name>]`, a whole number from 1 to `MAX_KEY_REQUESTS_A_MINUTE`, 600 (`actio.usage.plans`). Left out, a key has no pace, as the other limits of a plan. It is on `Plan` as `key_requests_a_minute: int | None`. A plan that states it and allows no keys is taken as it is.

- **Why 600:** up to there a pace runs at most 1 % faster than stated, by the limiter's rounding ("Measured").
- The shipped file and the example's give `dev` 60, a chat completion a second; `guest` and `free` have none. The end-to-end stack's `free`, its accounts' plan, gets 20.

**3. It is a token bucket of N, the limiter's own:** N at once, and then one more every 60/N seconds, `Rate(N, 60_000)`. No second script, and `actio.core.rate_limit` and its Lua are as they were.

**4. A new method of `RateLimits` asks it,** as every limit is asked: `chat_completion(key)` in `actio.api.rate_limits`, with the limit's name `completions-key`, and `create_chat_completion` takes `Limits`. Its bucket is named, as every limit's, by that name and a hash of its subject, the key's id: Valkey holds no key's id, prefix or name. **When the plan states no pace, the limiter isn't asked at all:** nothing is sent to Valkey.

**5. Where:** in `create_chat_completion`, right after the model's name is found (the 404), before `chain_as_known`: where a turn's pace is asked in `start_turn`. So:

- **not counted:** a request without a key that works (401, 403), a body of the wrong form or with a member refused by name (400), a model nobody offers (404);
- **counted, each one token:** every request that gets past those, answered or not: a model that isn't ready (503), reasoning or tools asked of a model that can't (400), a refusal for now (429), a usage limit reached (429), a model that fails;
- **a request refused for its pace takes nothing:** the limiter is all or nothing, and the wait doesn't grow by asking again.

**6. The refusal:** 429, in OpenAI's form, `code` `rate_limit_exceeded`, the status's own (`openai_format.CODES`), `param` `null`, `Retry-After` in whole seconds, rounded up, and no `x-should-retry`. Its words, with the plan's title and its number, through `_spend`'s form:

```text
This key asks faster than the plan of its account, "Developer", allows: 60 chat completions a minute. Try again in 1 second.
```

One a minute is "1 chat completion a minute". The problem's `retry_after` member is left out under `/v1/`, as every extra member is. For a streamed request too, as a status: nothing was asked. The wait is never more than a minute: one token comes back every 60/N seconds.

**7. Valkey away:** the 503 `_spend` raises, "This can't be done right now. Try again in a moment.", with its warning, `rate limits: Valkey is unreachable (…)`, which names the error's kind and no key, as for every limit. Nothing is asked of a model: an outage is not the moment a pace is off.

**8. Nothing in the log for a refusal:** a program can cause one at will, as fast as it asks.

**9. Nothing else is paced:** `GET /v1/models`, `GET /v1/models/{model}` and `GET /api/key` take no token.

**10. The plan is asked at each request,** as `CurrentKey` does already: a key whose account is put on another plan has that plan's pace from its next request. Its bucket stays where it was. What the limiter keeps of a bucket is how long it is from being full, and at the new pace the key has what that time makes there ("Measured"): one that has asked at a larger pace waits, at a smaller one, until its old bucket would have been full, and one that has spent its whole bucket at a smaller pace starts a larger one empty, with a token back at the new pace's interval.

**Tests:**

- **the pace** (`apps/api/tests/test_gateway_pace_api.py`), with scripted models (`lineup`) and the test's clock: N answered at one moment and the next refused, with the status, the header and the whole body in OpenAI's form, for one a minute and for three; a wait of 100 ms said as 1 second, in decision 6's words at 60 a minute; `Retry-After` rounded up at seven a minute, after part of the interval, and one request, and only one, once the wait is over; refusals that take nothing; a refusal that asks no model, makes no id, holds nothing, writes no row, takes nothing of a model's budget, leaves no task and says nothing in the log; a second key of the account, of the same name, and another account's key, each with its own; seven at once at four a minute, four answered; one token a request, as Valkey holds it; the bucket named by the limit and a hash of the key's id, with no id, prefix or name in Valkey; a plan without a pace, 25 answered and no bucket kept, beside its twin with a pace of 20; a change of plan to a smaller pace and to none; the gateway's other routes and `GET /api/key` taking nothing; a streamed request refused as a status; Valkey away, the 503 and the warning; and each refusal before the model's name taking nothing, and each answer after it taking a token, as it was answered before;
- **OpenAI's Python SDK** (`apps/api/tests/test_gateway_sdk.py`): the refusal as its `RateLimitError`, with its code, its words and `retry-after` among the response's headers;
- **the plans file** (`apps/api/tests/test_plans.py`): 1, 60 and 600 taken, on a plan that allows no keys; 0, 601, a negative number, a fraction and a word refused, each in the file's one line that names `plans.<name>.key_requests_a_minute`; left out, `None`; the shipped files and the example's, `dev` at 60 and the others none; the end-to-end stack's, `free` at 20;
- **the description** (`apps/api/tests/test_api_description.py`): the route's 429 says the pace beside the other two;
- **end to end** (`apps/web/e2e/gateway.spec.ts`): a key's first 22 chat completions of `local` asked at once with OpenAI's JavaScript SDK, 20 answered and 2 its `RateLimitError`, with the code, the words and a `retry-after` of 1 to 3.

## Measured

- **The limiter rounds a token's interval down to the millisecond,** so a pace of N a minute runs a little faster than N for an N that doesn't divide 60,000: at most 0.09 % up to 60, 0.96 % up to 600 (at 577), 1.63 % up to 1,000, 9.99 % up to 6,000. `Rate(60, 60_000)` is one token a second, and `str()` of it is `60/minute`.
- **Both SDKs wait out a `Retry-After` of up to a minute by themselves,** and try twice more: read in the installed sources, the Python SDK 3.46.0 (`openai/_base_client.py`, `_calculate_retry_timeout`, which waits one of up to two minutes) and the JavaScript SDK 7.65.0 (`client.js`, `retryRequest`, up to 60 s).

- **A bucket at a change of pace,** asked of the limiter itself at one clock, 2026-11-29 (decision 10):

    | The key had asked | Then, at another pace | The limiter said |
    |---|---|---|
    | once, at 3 a minute | 1 a minute, the same moment | refused for 20 s; answered once 20 s later, and then refused for 60 s |
    | its one request of 1 a minute | 60 a minute, the same moment | refused for 1 s; one answered a second from then on |
    | all 60 of 60 a minute | 3 a minute, the same moment | refused for 20 s |
    | twice, of 3 a minute | 60 a minute, the same moment | 20 answered, then refused for 1 s |

- **On the end-to-end stack,** 2026-11-29, 10:07 UTC: the containers of `make e2e`, the fake model, an account's keys at 20 a minute:
    - 25 chat completions at once with one key: 20 answered, 5 refused, each with `Retry-After: 3`;
    - the account's other key, right after: answered. The gateway's list, 30 times with the refused key, and `GET /api/key`: answered;
    - 40 more requests with the refused key, one after the other: each refused, in 8.0 ms at the median and 11.8 ms at the slowest, where the 20 answered took 157 to 178 ms each;
    - **OpenAI's Python SDK 3.46.0, its retries as it ships them (2):** refused once, with `Retry-After: 3`, it asked again 3.0 s later and was answered, 3.1 s after the program's one call;
    - **OpenAI's JavaScript SDK 7.65.0, as it ships (2):** the same, answered after 3.0 s.
- **On the stack as people get it,** the same day, 10:08 UTC: `make up`, the shipped files, the local model, an account on `dev`, 60 a minute, each answer cut at one token:
    - 65 at once with one key: 60 answered and 5 refused, in 3.6 s. The refusal said `Retry-After: 1` and decision 6's words. The five refused, the last of the 65 to reach the limiter, were answered about half a second after all were sent; one sent alone, above, was refused in 8 ms;
    - the account's other key and the list, right after: answered;
    - the Python SDK with no retries: answered three times more, a token a second having come back, then its `RateLimitError`; as it ships: refused once, and answered 1.1 s after its call;
    - the ledger has 66 rows for the 66 requests answered, and none for the 7 refused. The API's log has the server's own line of each request, and 59 of Actio's, each of an answered request that waited for the model's server, from 0.1 to 3.1 s: none of a refused one, and no key.
- **Planted mistakes,** in a scratch copy, each run against the tests that should notice it. The tests were written before any was planted, and one was changed after the review, below.
    - 51 in the limit, the route, the plans file and its three shipped files: each failed a test. Whose bucket it is was planted six ways (the account's, the key's name, its prefix, one for all, the chat's own limit's name, a bucket for each plan a key was on): the test of two keys of one name fails for the account's, the name's and the one for all, and the tests that name the bucket in Valkey for all six. The place of the route's ask was planted seven ways, before each refusal that takes nothing and after each that takes a token: each failed one of the two tests of what takes a token, or the test of what a refusal leaves behind.
    - 3 on a stack built from the copy, against the end-to-end test: a plan there with no pace and a route that never asks, 22 answered where 20 were expected, and a pace of 21, 21 answered.
- **The review** found no fault in the code, and six things in the tests and the documents. One was a test: "a wait under a second is said as 1" asked at exactly one second, where a wait rounded to the nearest second would say 1 as well. It now asks 100 ms before the key's next token, and a wait rounded so, planted, fails it.

## Consequences

- **Easier:**
    - a program that loops by mistake is refused before it reaches a model, at the cost of one question to Valkey, and its SDK waits the refusal out by itself;
    - one program of an account can't refuse another's: each key has its pace;
    - an installation says a pace for each plan that allows keys, in the file it says the rest of the plan in, and changes it with a restart, or an account's with `make plan`.
- **Harder:**
    - **a plan says two things of a key,** `api_keys`, asked at every use of one, and `key_requests_a_minute`, asked at every chat completion; and the second is the one rate limit that no setting states;
    - **a refusal for its pace and a refusal for now share a code,** `rate_limit_exceeded`, and are told apart by their words: both are waits an SDK waits out.
- **What it leaves:**
    - **an account's bound is its keys times the pace,** both in its plan; and a new key starts with a whole bucket, so revoking a key and making another gives a new pace, to whoever has the account's session;
    - **N at once is allowed:** a burst of the whole pace reaches the models together. Answers at once for a key is the next step;
    - **no tokens a minute:** what answers cost is the usage limits';
    - **no `x-ratelimit-*` headers and no `retry-after-ms`,** so a wait under a second is said as 1;
    - **the pace isn't said** by `GET /api/key` or the page: a program learns it from its first refusal;
    - **a refused request is in no log of Actio's,** so an owner can't read there which key was refused, or how often;
    - **the gateway's other routes aren't paced,** nor `GET /api/key`: they ask no model's server, and cost one indexed read;
    - **a request refused later has taken its token,** so an SDK that tries a refusal for now again spends its pace on it, and so does one that tries a model that failed.
- **How to reverse it:** take out `chat_completion` and `_completions` in `actio.api.rate_limits` and its call and `Limits` in `create_chat_completion`, with the route's words about the pace and its 429's first sentence; `key_requests_a_minute` and `MAX_KEY_REQUESTS_A_MINUTE` in `actio.usage.plans`, and the member in the three plans files; `test_gateway_pace_api.py`, the SDK's test of the refusal and its plan `paced`, the plans file's tests of the member, the description's test of the 429 and the end-to-end test; then `make openapi`. Buckets left in Valkey expire within a minute. A file that still states the member is then refused, by the plan's `extra="forbid"`, until the member is taken out of it.

## Revisions

### 2026-11-29: a key has only so many under way at once

"N at once is allowed … Answers at once for a key is the next step", under "What it leaves", no longer holds where a plan says how many chat completions one key may have under way at once, `key_answers_at_once` ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). A burst of the whole pace still passes the pace, and then each request takes a place among its key's under way, right after the pace: past the number it is refused, 429, `code` `rate_limit_exceeded`, with no `Retry-After`, and asks nothing of a model. A request refused for its pace asks nothing of the count. The pace, its bucket and its words are as they were. The end-to-end test of the pace still asks a new key for 22 at once, where the stack's plan now lets a key have 10 under way: two are refused for the pace, as before, and of the twenty past it ten or more are answered and the rest refused for the number, where all twenty were answered before.

### 2026-12-01: the end-to-end test of the pace holds the pace alone again

The revision above, "of the twenty past it ten or more are answered and the rest refused for the number", no longer holds. The end-to-end stack's plan lets a key have 20 under way at once now, as many as the pace lets through at once, so no more than the 20 past the pace are ever under way: of the 22 the test asks at once, 20 are answered and 2 refused for the pace, each with its wait of 1 to 3 s, exactly, as this decision's "Tests" say. Why 20 is in [ADR 0017](0017-end-to-end-tests-on-the-real-stack.md), revision of this day. The pace, its bucket and its words are as they were.

### 2026-12-04: a key's messages take from the same pace

`POST /v1/messages` answers a message in Anthropic's form, asked as a chat completion is ([ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md)), and takes its token from the same bucket, the key's own, `completions-key` by the key's id: `key_requests_a_minute` counts a key's chat completions and messages together, so that a key has its plan's pace once, whichever form it speaks. Decision 5's place holds for a message too, right after its model's name is found, by the same line of code. Only the refusal's words differ, by what the form calls a request, `limits.chat_completion(key, called=…)`: on the messages' paths, in Anthropic's form, "This key asks faster than the plan of its account, "Developer", allows: 60 messages a minute. Try again in 1 second.", and `1 message` for one. A chat completion's words are as decision 6 has them. **Tests:** in `apps/api/tests/test_messages_api.py`, a pace of one a minute, a message then a chat completion with one key and the other way round with another, the second refused each time, in its own form and words.

### 2026-12-06: the pace is said in the answers' headers, its wait in milliseconds, and by `GET /api/key`

Two bullets of "What it leaves" no longer hold ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)):

- **"no `x-ratelimit-*` headers and no `retry-after-ms`, so a wait under a second is said as 1":** every answer of a chat completion from its token on says what the take left of the key's bucket in OpenAI's three headers, `x-ratelimit-limit-requests`, `-remaining-requests` and `-reset-requests`, and a message's in Anthropic's three, `anthropic-ratelimit-requests-limit`, `-remaining` and `-reset`. Decision 6's refusal says `retry-after-ms` beside `Retry-After`, the wait in whole milliseconds, which the SDKs wait out first: a wait of 100 ms is still `Retry-After: 1` and its words' "1 second", and `retry-after-ms: 100`. Its words, its status and its `code` are as they were; decision 6's "no `x-should-retry`" holds;
- **"the pace isn't said by `GET /api/key` or the page: a program learns it from its first refusal":** `GET /api/key` says the plan's number, `limits.requests_a_minute`, and the answers say what is left of it. The page still says nothing of it.

Nothing of who is refused, or when, changed: decision 3's "`actio.core.rate_limit` and its Lua are as they were" holds for what they take and refuse, and the script now also says what a call left of each bucket ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of this day). **Tests:** those named in ADR 0048.

### 2026-12-06: a request refused for its pace has an id, which its answer says

"A refusal that … makes no id", under "Tests", no longer holds: every request under `/v1/` is named by one id as it comes in, before its key's pace is asked, and the refusal says it in its header, `x-request-id`, or `request-id` for a message ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). The test of what a refusal leaves behind holds that exactly one id is made for it, the one its answer says. Everything else of that sentence is as it was: no model asked, nothing held, no row, nothing of a model's budget, no task, and no line of Actio's own in the log, where the web server's line of the refusal now ends with the id.

### 2026-12-06: how often a key's pace refuses is counted

"A refused request is in no log of Actio's, so an owner can't read there which key was refused, or how often", under "What it leaves", no longer holds for how often: every refusal for a key's pace is counted in the API's process, by its route, as `actio_refusals_total{limit="key_pace"}`, which `GET /metrics`, at the API's own port, says to whoever runs the installation ([ADR 0051](0051-the-api-counts-what-it-answers-and-says-it-at-metrics.md)). Decision 8 holds: nothing in the log. Which key was refused is still said nowhere, and an account's owner reads none of it. Decision 6's refusal, its status, words and headers, is as it was.

### 2026-12-07: a key's responses take from the same pace

`POST /v1/responses` answers a response in the form of OpenAI's Responses API, asked as a chat completion is ([ADR 0052](0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md)), and takes its token from the same bucket, the key's own, `completions-key` by the key's id: `key_requests_a_minute` counts a key's chat completions, messages and responses together. Only the refusal's words differ, by what the form calls a request: "… allows: 60 responses a minute.", in OpenAI's form, with OpenAI's three headers of the pace. **Tests:** in `apps/api/tests/test_responses_api.py`, a pace of one a minute, a response then a chat completion with one key and the other way round with another, the second refused each time in its own words.
