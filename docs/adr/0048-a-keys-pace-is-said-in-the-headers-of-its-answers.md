# 0048. A key's pace is said in the headers of the gateway's answers, and by `GET /api/key`

- **Status:** accepted
- **Date:** 2026-12-06

## Context

A plan may say how many chat completions and messages, counted together, one API key may ask for in a minute, `key_requests_a_minute`: a token bucket of the rate limiter's, the key's own, N at once and then one more every 60/N seconds ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md), revision of 2026-12-04); and how many it may have under way at once, `key_answers_at_once` ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). What those records left of what a program is told:

- **ADR 0039,** under "What it leaves": "no `x-ratelimit-*` headers and no `retry-after-ms`, so a wait under a second is said as 1", and "the pace isn't said by `GET /api/key` or the page: a program learns it from its first refusal";
- **ADR 0040,** under "What it leaves": "the number isn't said by `GET /api/key` or the page: a program learns it from its first refusal".

So a program that wants to keep under its pace has nothing to go by but its refusals, and a refusal whose wait is 100 ms tells it a whole second.

What the choice had to fit, read on 2026-12-06:

- **The limiter** (`actio.core.rate_limit`, [ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md)): one Lua script charges every bucket of a call, all or nothing, and replied one number, the wait in milliseconds. For each bucket it had in hand already the moment it judged the request at and the moment the bucket is full again after the take (`judged_at` and `full_at` in `rate_limit.lua`). `RateLimiter.spend` returns a `timedelta`, and its one caller is `RateLimits._spend`, which every limit goes through. The script changes only together with its plain twin in `apps/api/tests/test_rate_limit.py` (`TokenBuckets`), which a property test holds it to.
- **Valkey answers a script's table of numbers as whole numbers:** the pinned 9.1.3 gave back 1,796,572,800,123 exactly, and cut a fraction off, 59999.7 coming back 59999.
- **OpenAI's documentation** (its guide to rate limits) names three headers of a pace of requests: `x-ratelimit-limit-requests`, sample `60`; `x-ratelimit-remaining-requests`, `59`; and `x-ratelimit-reset-requests`, `1s`, "the time until the rate limit (based on requests) resets to its initial state", its sibling of tokens `6m0s`. It doesn't say which responses carry them. Groq writes such a duration in Go's notation, as `scripts/preflight.py` reads it: `7.66s`, `2m59.56s`, `120ms`.
- **Anthropic's documentation** (its page on rate limits) names `anthropic-ratelimit-requests-limit`, `-remaining` and `-reset`, the last "the time when the request rate limit is fully replenished, provided in RFC 3339 format". It shows no example value, and says that its limits are token buckets, refilled steadily.
- **The SDKs:** all four read `retry-after-ms` before `retry-after`, and wait it out when it is over 0 and at most 60 s: the Python SDKs `openai` 3.46.0 (`_base_client.py`, line 859) and `anthropic` 2.17.0 (`_base_client.py`, line 957), and the JavaScript ones `openai` 7.65.0 (`client.js`, line 1146) and `@anthropic-ai/sdk` 1.16.0 (`client.js`, line 887). None of them reads a header of a pace: a program reads those from the raw response.
- **The gateway's order is written once for both forms,** in `actio.api.gateway`: `_ask` from the model's name to the outcome or the hang-up, `_Asked.answered_as` for the way out, and the words that differ by form in `_Said` ([ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md), [ADR 0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md)). A `Problem`'s headers go out on every surface, in its form (`problems.raised_here`); a stream's response sends `openai_format.STREAM_HEADERS` for both forms; a whole answer is the route's returned model, which the framework makes the response of.
- **One person maintains it:** no new dependency, no setting, no migration, and nothing of who is refused, or when, changes.

## Options considered

**What the numbers are of:**

1. **The bucket as the request's own take left it.** Chosen.
    - Pro: the script has both moments in hand: no second question to Valkey, and the numbers agree exactly with what the take did.
    - Con: an answer that took long says the bucket as it was when its request came in.
2. **The bucket as it stands when the answer leaves,** asked again then.
    - Con: a second question to Valkey for every request, and a stream's headers leave at its start all the same.

**How long until full, in OpenAI's form:**

1. **A duration from the take, in Go's notation,** at whole milliseconds. Chosen.
    - Pro: OpenAI's own sample, `1s`, and its tokens' `6m0s`, are such durations, and Groq, which speaks OpenAI's API, writes them so.
2. **Whole seconds,** `20`.
    - Con: not the form the documentation shows, and a wait under a second is said as none or one.

**When full, in Anthropic's form:**

1. **The moment, RFC 3339, in UTC, at whole seconds rounded up.** Chosen.
    - Pro: the form the documentation names; rounded up, a program that waits until then finds the bucket full, never a moment short.
    - Con: up to a second later than the truth.
2. **With the milliseconds,** as RFC 3339 allows.
    - Con: the documentation shows no example to say that Anthropic writes them, and the later of two moments is the one a program can wait for.

**Which answers say it:**

1. **A whole answer and a stream alone.**
    - Con: a request refused after the take, for its number under way or a usage limit, has taken its token, and its program would not learn so.
2. **Every answer from the take on,** refusals and failures too. Chosen.
    - Pro: whatever comes back to a request that took a token says what is left after it; nothing that took none says anything.
3. **Every answer of the two routes,** those refused before the take too.
    - Con: a question to Valkey for a request that takes nothing, or numbers that are a guess.

**Where it is written:**

1. **In the shared order:** `_ask` on every refusal past the take, `_Asked` on the answer, whole or streamed, and on the problem its outcome is. Chosen.
    - Pro: once for both forms, in the place that knows the take; each form's names in its own module.
2. **A middleware.**
    - Con: it would have to know the take, and the form, which only the order knows; and the app's two middlewares, `SameOriginOnly` and `NoStore`, are each about every route.

**`retry-after-ms`:**

1. **On the pace's own refusal alone.** Chosen.
    - Pro: its wait is exact to the millisecond, from the limiter. A refusal for now says whole seconds by its own count ([ADR 0030](0030-the-providers-budgets-are-counted.md)), a usage limit when its window starts over, and the number under way no wait at all.
2. **On every 429 with a wait.**
    - Con: the same number in two forms, for waits that are seconds or hours.

**What `GET /api/key` says:**

1. **The plan's two numbers, as a member of its answer.** Chosen.
2. **The headers of a pace on it.**
    - Con: it takes nothing of the pace, so it would say a state it didn't make, by a second question to Valkey.

## Decision

**Every answer of `POST /v1/chat/completions` and `POST /v1/messages`, from the request's token of its key's pace on, says what that take left of the key's bucket, in the three headers its form's own API says a pace of requests in, where the plan of the key's account states a pace. The pace's refusal says its wait in milliseconds too, `retry-after-ms`. `GET /api/key` says the plan's two numbers for a key. Nothing of what is limited changes.**

**1. The script says what a call left of each bucket.** Its reply is a list: the wait, then for each bucket of the call, in the order of its keys, the moment it judged the request at and the moment the bucket is full again as the call left it: after the take when every token was taken; when the call took nothing, as the bucket stands, the value before the interval is added, after both of the script's corrections, a moment that was past and one further away than an empty bucket's. It takes, refuses and writes exactly as before. From the two moments and the rate, Python works out how long until the bucket is full, `full - judged`, and how many whole tokens are left, `(count × interval − (full − judged)) // interval` (`actio.core.rate_limit`):

- `RateLimiter.charge(*takes, now=…)` returns a `Charged`: the wait, and a `Left` for each bucket, its `size`, the rate's count, its whole `tokens` left, `full_at` and `until_full`;
- `RateLimiter.spend` returns the wait alone, as before, from `charge`: every other limit's caller is answered as it was;
- **worked through for three a minute,** a token every 20 s: a new bucket's first take leaves 2 tokens and 20 s; the third leaves 0 and 60 s; the fourth is refused, and says 0 and 60 s; and a take 30 s after three at once leaves 0 and 50 s;
- **the plain twin says the same** (`TokenBuckets` in `apps/api/tests/test_rate_limit.py`): of each bucket after each request, its whole tokens, the refill it lacks and the moment it has it back, by its own count of refill held, and the property test compares all of it at every step, of a refusal and of a call of several buckets too.

**2. The key's pace hands on what its take left.** `RateLimits.chat_completion(key, called=…)` returns the `Left` of the key's bucket, or `None` for a plan without a pace, which still asks nothing of Valkey. Its refusal is `rate_limits.TooFast`, a `Problem` with the 429's words, `Retry-After` as before, whole seconds rounded up, and `retry-after-ms`, the wait in whole milliseconds as the limiter said it, and the bucket as it stands, its `left`, none of it. **Only this refusal says `retry-after-ms`:** no other limit's 429, and no other 429 of the gateway's. The limiter's own 503, when Valkey doesn't answer, knows nothing of the bucket, and says none of it.

**3. Each form writes its own three headers,** in its own module, chosen by the form (`_Said.paced`):

| | OpenAI's, on a chat completion | Anthropic's, on a message |
|---|---|---|
| the plan's number | `x-ratelimit-limit-requests` | `anthropic-ratelimit-requests-limit` |
| whole tokens left after the take, 0 at a refusal | `x-ratelimit-remaining-requests` | `anthropic-ratelimit-requests-remaining` |
| when the bucket is full again | `x-ratelimit-reset-requests` | `anthropic-ratelimit-requests-reset` |

- **OpenAI's reset** (`openai_format.reset_after`) is how long from the take until the bucket is full, in Go's notation at whole milliseconds: `250ms` under a second; from a second on, seconds with up to three decimals and no trailing zero or bare point, `1s`, `1.5s`, `59.999s`; minutes before them from a minute on, `1m0s`, `1m0.5s`, and hours likewise, `1h0m0s`; and `0s` for none. A pace's bucket is full within a minute, and the writer is right for any length all the same.
- **Anthropic's reset** (`anthropic_format.reset_at`) is the moment itself, RFC 3339, in UTC, at whole seconds rounded up, so that it is never earlier than the truth, ending in `Z`: `2026-12-06T15:04:05Z`.
- **No headers of tokens,** in either form: nothing here is limited in tokens a minute.
- **A chat completion's answers never carry Anthropic's names, nor a message's OpenAI's.**

**4. Which answers say it,** where the plan states a pace: **every answer of the two routes from the take on.**

- the pace's own 429, none left;
- every refusal after it: the 429 of the number under way, which still says neither `Retry-After` nor `retry-after-ms`; none ready, 503; reasoning or tools asked of models that can't, 400; the refusal for now, 429; the usage limit, 429; and the 503s of Valkey, at the place among what the key has under way, or of the usage counters, away past the take;
- a whole answer's 200, and a stream's 200, which sends them at its start;
- a model that failed, by `FAILED`'s statuses, a shutdown's 503, and the 503 of a row that couldn't be written.

A problem's own headers stay beside them, `Retry-After` and `x-should-retry`. **None:** before the take, the 401s, the 403, the body's form, a member refused by name and a model nobody offers; the limiter's own 503; a plan without a pace, on any answer; and `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /api/key`, which take nothing. The empty 499 of a program that hung up is read by nobody and says none. A mistake of Actio's own, the 500 of an exception nobody caught, is sent outside the app's own handling, and says none. A stream's error event comes after its headers have left.

**5. Written once, in the order both forms share** (`actio.api.gateway`), no middleware:

- `_take_a_token` takes the token in `_ask`'s place for the pace, and turns the `Left` into the form's headers; a `TooFast` is given them before it leaves;
- every problem `_ask` raises after it is given them beside its own: around the place among what the key has under way (`_saying`), and in the `except` of the `try` that gives that place back;
- `_Asked.paced` holds them, and `_Asked.answered_as` gives them to the problem a request's outcome is, to a stream's response (`_Streaming`, beside `STREAM_HEADERS`), and to a whole answer, through the route's own `Response`, which each route takes and passes on, one argument, and the framework merges into the response of its returned model.

**6. `GET /api/key` says the key's limits:** `KeyInUse.limits`, a `KeyLimits` beside `plan`, with `requests_a_minute` and `answers_at_once`, the plan's `key_requests_a_minute` and `key_answers_at_once`, each `null` where the plan states none, read with the plan at every use, as `CurrentKey` reads it. Its description says what each means for a reader of the API. `make openapi` recorded it, and the web app's types; no page reads it.

**Tests:**

- **the limiter** (`apps/api/tests/test_rate_limit.py`), against a real Valkey, from a moment 100 ms past noon, so that a count rounded the wrong way, and a moment counted from the wrong one, come out otherwise: a new bucket's first take; the last token; a refusal, none left and the bucket as it stands, twice the same, and a token back when it said; a take after part of a token came back, 1.6 tokens said as 1; a bucket that judges at its own later moment, counting from it; a bucket taken for empty after a clock that ran ahead, saying what it was corrected to; a value of one number; and a call of two buckets refused by one, each said in order. The tests of `spend` are as they were. The property test compares the script's wait and every bucket's tokens, time until full and full moment with `TokenBuckets`'s, at every step;
- **a chat completion** (`apps/api/tests/test_gateway_pace_api.py`): the first answer at one and at three a minute, all but one left and an interval; the last, none and `1m0s`; the refusal, with `retry-after-ms`; a wait of 100 ms said as `Retry-After: 1` and `retry-after-ms: 100`, `59.1s` from full; a stream's 200; twenty answers counting down from 19, and none on a plan without a pace, whose bucket isn't kept; at three a minute and on a plan without a pace, every way a request past the take ends, fourteen of them, each with its own headers kept; a shutdown's 503; none on each refusal before the take, on the limiter's own 503, and on the gateway's other routes and `GET /api/key`; Go's notation, as a table; and a problem's own headers left as they were made, the pace's put beside them in a new dict, since the 401s share one;
- **a message** (`apps/api/tests/test_messages_api.py`): the same in Anthropic's names, the first from 100 ms past noon said as the next second, a sub-second wait, a stream's 200, thirteen ways past the take and none without a pace, a shutdown, none before the take or from a limiter that can't count, none on a count; a chat completion and then a message from one key, the message one fewer than the chat completion; and RFC 3339 rounded up, as a table;
- **a login's 429** says no `retry-after-ms` (`apps/api/tests/test_rate_limits_api.py`);
- **`GET /api/key`** (`apps/api/tests/test_keys_api.py`): both numbers, each by its own name, and after a change of plan the new plan's; both `null` on a plan that states neither; and the description;
- **the SDKs** (`apps/api/tests/test_gateway_sdk.py`, `apps/api/tests/test_messages_sdk.py`): each Python SDK's raw response of an answer gives the three headers of its form, and its refusal's response the same, with `retry-after-ms`;
- **the description** (`apps/api/tests/test_api_description.py`): each route's 200 names its form's three headers and none of the other's, and its 429 `retry-after-ms`;
- **end to end, through the proxy:** in the pace's test of `apps/web/e2e/gateway.spec.ts`, each answered request's three headers, the key's first take 19 and `3s` among them, and each refusal's `retry-after-ms` and three headers; in `apps/web/e2e/messages.spec.ts`, one message's three, the reset a moment within seconds of the request's.

## Consequences

- **Easier:**
    - a program can keep under its key's pace by reading its answers, without being refused first, in the headers its form's SDKs and tools know;
    - a refusal of a few milliseconds is waited out as it is, by all four SDKs, and no longer as a second;
    - a program can read its key's two numbers once, from `GET /api/key`.
- **Harder:**
    - **the limiter's script says more,** and its plain twin with it: three numbers more for a call of one bucket;
    - **every way out of the gateway's order past the take** has to keep the headers: a new refusal raised there is given them by the `try` it is raised in, and a new way to answer goes through `_Asked`.
- **What it leaves:**
    - **the numbers are as the request's own take left the bucket:** an answer that took long says an older state, and OpenAI's reset counts from the take, not from when the answer leaves: from the moment the bucket judged the request at, which is the request's own, or the one the bucket was last written at when that is later ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of 2026-12-02). Either is before the answer leaves, so a program that waits the reset out from its answer finds the bucket full, by one clock; Anthropic's reset is the moment itself;
    - **no headers of tokens,** in either form;
    - **the number under way is in no header,** only in `GET /api/key`;
    - **the page says neither number;**
    - **nothing on an answer before the take,** nor on one of a plan without a pace;
    - **Anthropic's reset is written by RFC 3339,** and was not compared with a real answer of Anthropic's API, whose documentation shows no example value: the recorded answers in `apps/api/tests/fixtures/gateway/anthropic/` are bodies alone.
- **How to reverse it:** in `actio.api.gateway`, take out `_Said.paced`, `_take_a_token`, `_saying`, `_said_beside`, `_Asked.paced` and its uses in `answered_as` and `_Streaming`, and the routes' `response`, and call `limits.chat_completion` as before; in `actio.api.rate_limits`, `TooFast` back into `_spend`'s 429; `rate_limit_headers` and the two resets in the form modules; `charge`, `Charged` and `Left` in `actio.core.rate_limit`, and the script's reply back to the wait, with `TokenBuckets`; `KeyLimits` in `actio.api.keys`; the tests above; then `make openapi`.

## Measured

On 2026-12-06, on the running stack, through the proxy (`make up`; the shipped config and its one local model; an account on the plan `dev`, 60 a minute and 4 at once, with a key it made): once as the stack ran before the step, at 15:51 UTC, and once rebuilt with it, at 15:52 UTC, by one script, each request asking for one token.

- **`GET /api/key`:** before, no `limits`; after, `{"requests_a_minute": 60, "answers_at_once": 4}`, and none of the headers on its answer.
- **Four answers one after the other, about a tenth of a second apart.** Before: none of the six headers on any. After, each one fewer, from the one bucket, each form in its own names alone:
    - a chat completion, whole: `60`, `59`, `1s`;
    - a message, whole: `60`, `58`, `2026-12-06T15:52:12Z`, received at 15:52:10.177;
    - a chat completion, streamed: `60`, `57`, `2.773s`;
    - a message, streamed: `60`, `56`, `2026-12-06T15:52:14Z`.
- **None, before and after:** on a model nobody offers (404), a body of the wrong form (400), the count of a message's tokens and the list of models.
- **65 chat completions at once,** in 0.7 s before and 0.6 s after: 6 answered, 50 refused for the number under way and 9 for the pace, before and after alike.
    - After, each of the 56 past the pace said the three: the answered ones from 55 left down to 16; a refusal for the number such as `60`, `49`, `10.539s`, with no `Retry-After` and no `retry-after-ms`.
    - After, each of the 9 refused for the pace said `Retry-After: 1`, a `retry-after-ms` such as `226`, none left, and a reset such as `59.226s`. Before, `Retry-After: 1` and nothing more.
- **A message right after, from the same bucket,** was answered, a token having come back: none left, and `2026-12-06T15:53:11Z`, received at 15:52:11.033.
- **Each Python SDK as it ships, asked next, with its own retries.** Before: each was refused once, with `Retry-After: 1`, and had its answer 1.13 s (OpenAI's) and 1.12 s (Anthropic's) after the refusal. After: each was refused once, with `retry-after-ms` 849 and 854, and had its answer 0.96 s after it. Each raw response gave its form's three headers.
- **The API's log** of either look held no whole key, and no line beside the requests' but the line that names a request's key and four waits for the model's server, as before.
- **The containers' clock against the machine's:** 0.014 to 0.054 s ahead in three readings; the end-to-end check of a message's reset allows 5 s behind to 10 s ahead.
- **Mistakes planted,** one at a time, in scratch copies of the tree, on the final source and tests, 45: in the script (a refused bucket said as if taken, a taken one as it stood, the request's own moment for the bucket's, the two moments swapped, a bucket said before its correction); in what Python makes of them (the tokens rounded to the nearest and up, the full moment, seconds for milliseconds, every bucket by the first one's moments, the size); in the refusal (`retry-after-ms` from whole seconds, on every limit, or missing, `Retry-After` to the nearest); in which answers say it (none on the pace's refusal, the number's, a later refusal, a failed model, a whole answer, a stream, each route's own response; OpenAI's names on a message; a problem's own headers lost, or changed in place); in each form's three and its reset (six of Go's notation, three of RFC 3339, and in each form the plan's number and the tokens left taken for each other); and two in `GET /api/key`. Each failed a test of those named above. A first pass of 42, before the review's fixes, had one that failed nothing, a problem's own headers changed in place: the test of it was written after that pass, with three more mistakes.

**Not measured:** what a real answer of OpenAI's or Anthropic's API carries, each known here by its documentation alone; and an installation of several API processes, whose clocks may differ: one process, one clock, here.

## Revisions

### 2026-12-06: the account's usage is said beside the pace

"No headers of tokens", under "What it leaves", still holds: neither form's headers of tokens is said. The account's usage is said on the same two routes, from the hold on the account's credits on, which comes after the take, in headers of Actio's own, the same in either form, beside the pace's: each window of the plan as it stands when the answer's headers are written, and what the request was counted for where it had ended ([ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)). Of the answers decision 4 lists, those before the hold, and the 503s of Valkey at the place among what the key has under way and of the usage counters away, say the pace alone. `_saying` and `_said_beside` put the usage's headers on too, and `_Asked` holds them beside `paced`, as `used`: "How to reverse it" leaves those for the usage. **Tests:** those named in ADR 0049.
