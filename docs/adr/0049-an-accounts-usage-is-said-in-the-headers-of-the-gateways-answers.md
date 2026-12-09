# 0049. An account's usage, and what an answer cost, are said in the headers of the gateway's answers

- **Status:** accepted
- **Date:** 2026-12-06

## Context

A chat completion and a message of the developer gateway cost credits of the usage limits of the key's account, held before the model is asked and counted once it has ended ([ADR 0020](0020-usage-limits-on-turns.md), [ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md), [ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md)). What a program was told of them:

- **its answer's tokens,** in the body's `usage`, and nothing of the credits they cost, nor of the windows;
- **at a usage limit, a 429** whose words name the window and when it starts over, with `Retry-After` and `x-should-retry: false`: "a `Problem`'s extra members are not said under `/v1/`, such as a usage limit's `window` or a model's `model_status`" ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), "What it leaves");
- **no warning:** "a usage warning, 75 % or 90 % of a window, isn't said: the answer has no place for it, and the page says it when it next reads the usage" ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md), "What it leaves");
- **`GET /api/usage` says the windows,** and takes a session: a program that has a key and no session has nowhere to read them. The routes' descriptions said "`GET /api/usage` says how much is left".

So a program learns that its account is near a limit from its first refusal. The key's pace is said on every answer since [ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md), which said "no headers of tokens".

What the choice had to fit, read on 2026-12-06:

- **The hold says no window's state.** `UsageLimits.reserve` returns a `Reserved`, from the engine's grant, which holds the credits, the units and each window's start alone (`actio_quota.model.Granted`).
- **The windows are read two ways.** `UsageLimits.status`, which `GET /api/usage` reads by, gives back the holds that ran out first (`collect_expired`, a write that also pushes back when the account's keys expire), and rebuilds missing counters through the database. The engine's `snapshot` is one MULTI of `HGET` and `HGETALL`, writes nothing, takes the plan's windows and the moment, and gives `None` for an account without counters. A view's `remaining` is `max(0, limit - used - reserved)`; a rolling window that is over shows zeros and no times, a calendar window always has its times (`actio_quota.state.current`).
- **What a request cost is in by the time its outcome is.** `relay._record` writes the row, then settles, before `relay.relay` returns; `Relayed.credits` is `None` when nothing was written to the ledger, and the cost otherwise, 0 for a model that answers for nothing.
- **The gateway's order is written once for both forms** (`actio.api.gateway`): `_ask` returns once its outcome is in, its first piece was handed on, or its program hung up, and `_Asked.answered_as` is the three ways out, where the pace's headers are put on.
- **A `snapshot` costs little:** measured on 2026-12-06 in the API's container against the stack's Valkey, 3,000 reads twice of each kind. For an account with both windows open, which is the read an answer past the hold makes: 0.206 and 0.207 ms at the median, 0.290 and 0.283 ms at p95, 0.364 and 0.328 ms at p99. For an account without counters, a read of an empty hash: 0.126 and 0.128 ms at the median. A `PING` beside them took 0.09 to 0.10 ms. The Valkey client's time limits are `VALKEY_TIMEOUT_S`, 2 s to connect and 2 s for an answer (`actio.core.resources`).
- **Both forms' APIs have headers of tokens** beside those of requests (ADR 0048, "Context"), which the tools that read them take for a pace of tokens a minute. Actio's windows are credits by a window of hours or a week.
- **One person maintains it:** no new dependency, no setting, no migration, nothing of the engine in `packages/quota`, and nothing of who is refused, held, counted or stored changes.

## Options considered

**What the windows' numbers are of:**

1. **The hold's reply, everywhere.**
    - Con: it holds no window's state; and a whole answer would say less left than there is, by the unused part of its hold.
2. **The engine's scripts' replies,** the reserve's and the settle's.
    - Con: the settle's script knows only the windows that admitted the request and are still open. A session that ran out while the model wrote, and a settle that wasn't applied, its counters lost and rebuilt, are said right by the windows as they stand alone. A refusal and a stream have no settle before their headers leave.
3. **The windows as `GET /api/usage` reads them** (`status`).
    - Con: it writes, and it rebuilds through the database, which the route holds no connection to by then, and must not take one for.
4. **The windows as they stand when the answer's headers are written,** by one read of the counters that writes nothing. Chosen.
    - Pro: a whole answer says them with its own cost counted and its hold given back; a failure with the hold given back; a stream at its start; a refusal as it stands, nothing held for it.
    - Con: one more question to Valkey for each answer past the hold.

**Which answers say them:**

1. **A whole answer and a stream alone.**
    - Con: the usage limit's refusal, when a program most needs to know where it stands, would say nothing of it.
2. **Every answer from the hold on,** the usage limit's refusal and every failure after it. Chosen.
3. **Every answer of the two routes.**
    - Con: a question to Valkey for a request that holds nothing, and a 401 knows no account.

**In what:**

1. **Each form's headers of tokens.**
    - Con: they say a pace of tokens a minute to the tools that read them, and these are credits by a session or a week.
2. **A member in the body.**
    - Con: neither form's body has a place for it, a stream's events would need one in each form, and a body that changes is a change for every recorded answer and every SDK's types.
3. **Headers of Actio's own, the same names in either form.** Chosen.

**The moment a window starts over:**

1. **A duration,** as OpenAI's reset of a pace is said (ADR 0048).
    - Con: a window is a moment to wait for, hours or days away, and the names are one for both forms.
2. **The moment, RFC 3339, in UTC, at whole seconds rounded up,** as Anthropic's reset of a pace is said, by its one writer. Chosen.
    - Pro: a program that waits until then finds the window started over, never a moment short.

**What else might be said, and isn't:**

1. **A header for a warning,** at 50, 75 or 90 percent.
    - Con: it would say what the numbers on every answer say; and the engine marks a share said once a window, at the settle, which the read can't know of.
2. **A header that names the window refused.**
    - Con: the refusal's words name it, and `Retry-After` says when it starts over. The windows' headers say how much each has left, which can be more than nothing in a window that can't take the request all the same.

**Where it is written:**

1. **In the order both forms share, beside the pace's:** the read once in `_ask`, the headers held on `_Asked` and put on by `answered_as`, the refusal's in `_reserve`. Chosen.
2. **A middleware.**
    - Con: it knows neither the account, nor whether the request was held for, nor its outcome.

## Decision

**Every answer of `POST /v1/chat/completions` and `POST /v1/messages`, from the hold on the account's credits on, says each window of the account's plan as it stands when the answer's headers are written, by one read of the counters that writes nothing; and every such answer whose request had ended with its record by then says what it was counted for. In headers of Actio's own, the same in both forms. Nothing of what is limited, held, counted or stored changes, and neither form's body gains a member.**

**1. One read of the windows, which writes nothing** (`UsageLimits.windows(account, now=…)`, in `actio.usage.limits`, beside `status`, which stays as it is for `GET /api/usage`): the plan's windows, through `Plans.plan_for`, as `Window`s, by the engine's `snapshot` alone. Nothing is collected, rebuilt or written, and no database is asked. A plan that states no window asks nothing of Valkey, and has none. It never raises: Valkey not answering gives `None` and one warning that names the error's kind and no id, `usage: the windows an answer says couldn't be read in Valkey (ConnectionError)`; an account without counters gives `None`. `Window` says `remaining`, the limit less what is used and what is held, never under 0. The moment of the read is the moment it is made: `clock()` once the outcome or the first piece is in, the request's `now` at its refusal.

**2. The headers** (`actio.api.usage.usage_headers`, a module that is neither form's):

| Header | What it says |
|---|---|
| `x-usage-session-limit`, `x-usage-week-limit` | the credits the window allows |
| `x-usage-session-remaining`, `x-usage-week-remaining` | what a new request could still hold: the limit less what is used and what is held, never under 0 |
| `x-usage-session-reset`, `x-usage-week-reset` | the moment the window starts over, RFC 3339, in UTC, at whole seconds rounded up, ending in `Z` (`anthropic_format.reset_at`, the one writer of that form): left out for a session that isn't open |
| `x-usage-cost` | the credits the request was counted for, a whole number, `0` for one that ended and cost nothing |

- A plan that states one window says that one's three; a plan that states none says no window, and the cost all the same. A read that can't be made says no window.
- **No header of tokens, in either form,** as before, and **no header for a warning.**

**3. Which answers say the windows:** every answer of the two routes from the hold on:

- the usage limit's 429, both of its kinds, a window full and a request that alone needs more than the plan allows, beside its `x-should-retry` and `Retry-After`, which stay;
- a whole answer's 200, and a stream's 200, at its start;
- a model that failed, by `FAILED`'s statuses, the three counted failures among them; a shutdown's 503; and the 503 of a row that couldn't be written.

Beside the pace's headers where the plan states a pace, and a problem's own, each kept as it was made. **None:** anything before the hold, the 401s, the 403, the body's form, a member refused by name, a model nobody offers, the pace's 429, the number under way, none ready, reasoning or tools asked of models that can't, the refusal for now; the 503 of the usage counters away; the empty 499 of a program that hung up, for which no read is made; the 500 of a mistake nobody caught; and `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /api/key`. A stream's error event comes after its headers have left.

**4. Which answers say the cost:** every answer whose request had ended, with its record, when its headers were written: `Relayed.credits`, or `0` when it is `None`.

- a whole answer, and a stream that completed without a piece: its cost;
- a failure that came back as a `Relayed`, a shutdown's among them: `0`, or what it was counted for when it is one of the three counted failures;
- **not** a stream that has begun: its headers leave before its cost is known, and its last events say its tokens, as before, a chat completion's when it is asked with `stream_options.include_usage`. Nor one whose model had finished by the time its windows were read: no stream that began says a cost, whenever its answer happened to end;
- **not** the usage limit's refusal, a row that couldn't be written, a shutdown that left no `Relayed`, nor a mistake of Actio's own: nothing is known to have been counted.

**5. Where it is written,** in the order both forms share, beside the pace's (`actio.api.gateway`):

- `_ask` reads once, after `_answered_or_gone`, unless the program hung up (`_usage_now`, `_cost`), and holds what it read on `_Asked.used`, which `answered_as` puts on the problem the outcome is (`_saying`), on a stream's response (`_Streaming`, beside `STREAM_HEADERS` and the pace's), and on a whole answer, through the route's own `Response`;
- `_reserve` gives the usage limit's refusal the windows read at the request's `now`, beside its own headers;
- `_said_beside` puts both families beside a problem's own in a new dict, never into its own;
- the pace's mapping and the usage's stay two things: one is made at the take, the other at the end.

**6. The routes' descriptions:** the 200 of both names the seven headers, one text for both; the 429 of both names the windows' six at a usage limit; and each route's text says that the answer says how much is left, where it said "`GET /api/usage` says how much is left". `make openapi` recorded it, and the web app's types; no page reads them.

**Tests:**

- **the read** (`apps/api/tests/test_usage_limits.py`), against a real Valkey, from a moment 100 ms past noon: the windows used and held, as `status` says them; a window used past its limit, nothing remaining; a session that never opened, and one read at the very moment it ran out, its whole limit and no moment; an account without counters, `None`, and nothing rebuilt though the ledger has rows; the counters, and when each of their keys expires, the same after the read, a hold that ran out still held; Valkey away, `None` and the one line; a plan without windows, none, and nothing asked;
- **the gateway** (`apps/api/tests/test_gateway_usage_api.py`, new, its helpers imported from `test_gateway_pace_api.py` and `test_gateway_api.py`), a session opened 100 ms past a whole second, limits of 1,234 and 5,678, a cost of 17 and a hold larger than it: a whole answer in each form, each window less its cost, and the same numbers as `GET /api/usage` then says; a second answer, less both; a stream in each form, held after its first piece, less its hold and no cost; a stream of no piece, its cost; a stream in each form whose request had ended before its windows were read, the windows less its cost and no cost said all the same; a model that failed, the windows whole and `0`; a call required and not made in each form, its cost; the usage limit's two refusals in each form, the windows as they stand, no cost, their own headers kept; a message and a chat completion of one key, the very names; a session that ran out while the model wrote, its whole limit and no moment; a plan with the week alone, and one with neither; the read failing at the end, the answer as it would have been, with its cost and without the windows, and the line in the log; beside a pace of three a minute, both families whole, on an answer and on the refusal; every way a request past the hold ends, eight of them, each against what `GET /api/usage` says right after, but a stream that has begun, held by its headers' names alone there, since its answer may end while they are written; fourteen refusals before the hold, none of the headers, and no read made for thirteen of them, the fourteenth having an answer under way beside it, which makes its own; none on a count, the list of models, a model and `GET /api/key`; no database connection out of either app's pool while a read is made, for a stream, a whole answer and the refusal; and the 499, with no read made for it;
- **a shutdown** (`apps/api/tests/test_turns_live.py`), the app under uvicorn told to stop by a signal while a chat completion is written: its 503 says both windows, its hold back, and `x-usage-cost: 0`. An app shut down in process closes its counters' connection while its last answers are being made, and says no window then;
- **the SDKs** (`apps/api/tests/test_gateway_sdk.py`, `apps/api/tests/test_messages_sdk.py`): each Python SDK's raw response gives the seven headers, by the real clock;
- **the description** (`apps/api/tests/test_api_description.py`): each route's 200 names the seven, and its 429 the windows' six and not the cost;
- **end to end, through the proxy:** in `apps/web/e2e/gateway.spec.ts`, the whole answer's test reads the seven of a chat completion, the session's 500 less the answer's own `usage`, and its reset a moment five hours on; in `apps/web/e2e/messages.spec.ts`, the whole message's test, the same.

## Consequences

- **Easier:**
    - a program learns where its account stands, and what each answer cost, from every answer, in either form, without a session and without being refused first;
    - a usage limit's refusal says how far off each window is, and when each starts over.
- **Harder:**
    - **every answer past the hold asks Valkey once more,** and a new way out of the gateway's order past the hold has to say the windows: through `_Asked`, or beside the usage limit's refusal;
    - **two readers of the windows,** `status`, which writes, and `windows`, which doesn't: a change to what a window is changes both, through `_window`.
- **What it leaves:**
    - **a stream says no cost,** and its windows with its hold still in: less left than there will be once it has ended;
    - **one more question to Valkey for each answer past the hold,** 0.21 ms at the median as measured for an account with both windows open; a Valkey that hangs at that moment delays an answer by the client's time limits, 2 s for an answer, and 2 s more where it has to connect anew, which was not tried, and the answer then goes without the windows;
    - **the windows are those of the plan the request was asked under:** an account put on another plan while its model writes is said by the new plan's limits from its next request, as every limit holds from then ([ADR 0020](0020-usage-limits-on-turns.md), revision "an account has a plan of its own");
    - **the usage limit's refusal is read for while its request's database session is open,** and a connection is held through that read where the hold itself had to rebuild the account's counters from the ledger first: after Valkey lost them, an account's first request, when it is refused;
    - **holds that ran out and weren't collected yet count as held** until the account's next request, as `GET /api/usage` showed them before its revision of 2026-11-20 in [ADR 0020](0020-usage-limits-on-turns.md);
    - **no warning header;**
    - **a usage limit's refusal names its window in its words alone;**
    - **`alternatives` and `model_status` are not said under `/v1/`;**
    - **the page reads none of it:** it reads `GET /api/usage`, as before.
- **How to reverse it:** in `actio.api.gateway`, take out `_usage_now`, `_cost`, `_Asked.used` and its uses in `answered_as` and `_Streaming`, the windows given to the usage limit's refusal in `_reserve`, `USAGE_SAID` and `USAGE_SAID_AT_ITS_LIMIT` with their places in the routes' descriptions, and put the routes' text back; `usage_headers` in `actio.api.usage`; `UsageLimits.windows` and `Window.remaining` in `actio.usage.limits`; the tests above; then `make openapi`.

## Measured

On 2026-12-06, on the running stack, through the proxy (`make up`; the shipped config and its one local model; an account on the plan `dev`, 1,500,000 credits a session and 8,000,000 a week, with a key it made): once as the stack ran before the step, at 16:37 UTC, and once rebuilt with it, at 17:27 UTC, by one script. Each answer was asked with 12 tokens at the most, and `GET /api/usage` was read with the account's session before and after each, and for a stream while it was being read too.

- **Before:** no `x-usage-` header on any answer.
- **A chat completion, whole,** of 23 tokens read and 5 written: `x-usage-cost: 11`, by which what `GET /api/usage` said was used had grown; `x-usage-session-limit: 1500000`, `x-usage-session-remaining: 1499924` and `x-usage-session-reset: 2026-12-06T21:37:46Z`, where the usage read right after said 76 used, none held, and a session ending at 21:37:45.543; `x-usage-week-limit: 8000000`, `x-usage-week-remaining: 7980145` and `x-usage-week-reset: 2026-12-06T21:00:00Z`, the week's end there.
- **A message, whole:** `x-usage-cost: 8`, the session's remaining 1499916 and the week's 7980137, each 8 fewer, by the same names, and the same as the usage read right after.
- **A chat completion, streamed:** no `x-usage-cost`, and the session's remaining 1499895, the limit less the 84 used and the 21 held for its answer, which the usage read while the stream was being read said too. Once it had ended, 91 were used and none held: it cost 7.
- **A message, streamed:** the same, 1499888, with 91 used and 21 held; it cost 7.
- **Beside the pace's:** each of the four carried its form's three headers of the key's pace too.
- **None:** on a model nobody offers (404), a body of the wrong form (400), the count of a message's tokens, the list of models, and `GET /api/key`.
- **Each Python SDK's raw response** gave the seven.
- **The API's log** of the look held no whole key, and beside the requests' own lines only the line that names a request's key.

**The usage limit's refusals,** which the shipped plan's 1,500,000 credits put out of a look's reach, on the end-to-end tests' stack, kept after its run (`ACTIO_E2E_KEEP=1 make e2e`; the fake model; a new account on its plan `free`, 500 credits a session and 5,000 a week), through its proxy, at 17:31 UTC:

- **a request that alone needs more than a session allows,** asked before any session, as a chat completion and as a message: 429, `x-should-retry: false`, no `Retry-After`, `x-usage-session-limit: 500`, `x-usage-session-remaining: 500` and no `x-usage-session-reset`, no session being open, and the week's 5000, 5000 and `2026-12-07T00:00:00Z`;
- **three chat completions,** each `x-usage-cost: 136`, the session's remaining 364, 228 and 92;
- **the fourth, refused for the session:** `Retry-After: 18000`, `x-should-retry: false`, the session's remaining still 92, more than nothing and less than the request needs, `x-usage-session-reset: 2026-12-06T22:31:43Z`, where the usage said the session ends at 22:31:42.640, and the week's remaining 4592; and a message right after, refused with the same headers;
- **each of them** the same as `GET /api/usage` said to the account's session right after.

**The read itself** is under "Context": 0.21 ms at the median for an account with both windows open, one read at a time.

**Mistakes planted,** one at a time, in scratch copies of the tree, 29: in the read (what is left without what is held, or under nothing; a read that gives back the holds that ran out, raises, names the account in its line, says no line, or asks Valkey for a plan without windows); in what the headers say (the moment cut and not rounded up, the limit and what is left under each other's names, what is used for what is left, a cost of nothing left out, a reset for a session that isn't open); in when the read is made and for whom (at the request's own moment, for a program that hung up, by the plan for accounts); in the cost (said on a stream that has begun, on no stream of no piece, on no request that cost nothing, asked of a row that couldn't be written); in which answers say it (none on a whole answer, a stream, a failure, the usage limit's refusal; a cost on that refusal; a problem's own headers lost; the pace's lost on a whole answer and on a stream); and two in the description. A first pass, before the review's fixes, had one that failed nothing: a stream that has begun saying its cost once its outcome is in. No test had a stream whose request ended before its windows were read. The test of it was written after that pass, and on the final source and tests each of the 29 failed a test.

**Not measured:** an answer delayed by a Valkey that hangs when the windows are read; the read while many answers are written at once; and a plan changed while a model writes.

## Revisions

### 2026-12-09: the read beside many answers, and a Valkey that says nothing, measured

The first two things under "Not measured" were measured at the performance run of 2026-12-09, on `0c52cc4`: a stack of the production build with the fake model, the models' limits out of reach, in Docker's VM with 10 CPUs and 8 GB, on the same machine, asked without a browser by scripts that are not in the repository.

- **What the read asks of Valkey,** counted with ten answers at once of each of the gateway's three forms: one transaction an answer, beside the three scripts an answer ran before. For ten answers, 30 `EVALSHA`, as before, and beside them 10 `MULTI`, 10 `HGETALL`, 10 `HGET` more, 40 where there had been 30, and 10 `EXEC`; the same in each form.
- **The gateway's rate with the read and without,** in turns. The read was taken away by a scratch copy of `actio/usage/limits.py` mounted over the installed one, in which an account's windows were read once and every later answer was told the same ones, so that the headers were written as ever and only the read was gone. The tree, the copy, the tree, the copy, each started anew and asked six bursts of 200 whole answers at once and three of 200 streamed, a key each. The CPU time of the thread the API's event loop runs in, for each request, and the times of the bursts, least / middle / most:

    | | With the read, the tree | Without |
    |---|---|---|
    | 200 whole at once, twelve bursts | 6.14 / 6.42 / 6.70 ms | 6.11 / 6.26 / 6.58 ms |
    | 200 streamed at once, six bursts | 6.65 / 6.81 / 7.16 ms | 6.64 / 6.91 / 6.95 ms |
    | A burst of 200 whole, until the last was answered | 1,280 / 1,336 / 1,395 ms | 1,275 / 1,310 / 1,372 ms |
    | The status of 200 streamed, the bursts' middles | 645 to 682 ms | 618 to 684 ms |

    **Nothing beyond the spread:** the middles are 0.16 ms apart one way for whole answers and 0.10 ms the other way for streamed ones, where one start's bursts differ by half a millisecond among themselves. All 7,200 answers of the four starts were whole, and the API's log held no warning.

- **The read's own time,** by a second scratch copy of the module, which noted each read from its call to the moment its caller went on, least / middle / 95 of 100 / most:

    | | The read took |
    |---|---|
    | Alone, whole answers 100 ms apart | 0.24 / 0.36 / 0.49 / 0.95 ms |
    | Alone, streamed | 0.36 / 0.58 / 0.87 / 1.01 ms |
    | 50 whole at once | 0.23 / 1.96 / 2.72 / 3.16 ms |
    | 200 whole at once, by fifties | the middles 2.34 to 3.41 ms, 95 of 100 3.29 to 8.56 ms, the most 14.48 ms |
    | 50 streamed at once | 3.04 / 7.02 / 11.16 / 12.72 ms |
    | 200 streamed at once, by fifties | the middles 4.62 to 11.60 ms, 95 of 100 7.54 to 15.43 ms, the most 15.80 ms |
    | 50 paced streams begun at once | 0.24 / 1.84 / 7.72 / 8.16 ms |

    **Alone it is the figure under "Context" and a little more,** which was 3,000 reads one after the other by a script in the API's container. **Inside a burst a read waits its turn in the one event loop,** 2 to 12 ms at the middle and 16 at the most, between a streamed answer's first piece and its headers. It is time the burst spends either way: the status of 200 streamed answers comes at 645 to 682 ms with the read and 618 to 684 without.

- **A Valkey that says nothing:** its container paused (`docker pause`) 1.0 s after a request was sent, so after its credits were held and before the model's first piece, which the fake model was told to hold back 3 s, and let go after 20 s. A streamed answer with Valkey as ever first, then one streamed and one whole, on a plan of 2,000,000,000 credits a session:

    | | The status | The answer's end | Its headers |
    |---|---|---|---|
    | Streamed, Valkey as ever | 3,220 ms | 5,677 ms | the windows' six `x-usage-` headers |
    | Streamed, Valkey paused | 5,214 ms | 7,687 ms | no `x-usage-` header |
    | Whole, Valkey paused | 9,717 ms | 9,719 ms | `x-usage-cost: 25` alone |

    - **Streamed: the status and the first words came 2.0 s late,** at the read's time limit, with its line, `usage: the windows an answer says couldn't be read in Valkey (TimeoutError)`, **and the stream's last events 2.0 s late too,** so that it ended 2.0 s late, held until the settle gave up, with its line, `usage: reservation … is in the ledger with 25 credits, and couldn't be settled in Valkey (TimeoutError)`, written the millisecond the body ended. The answer was whole, 14 events, and 200.
    - **Whole: 4.0 s late,** the settle's two seconds, then the read's, the two lines in that order, 2.01 s apart; and it said what it cost.
    - **No second 2 s to connect anew was met,** which "What it leaves" expects: a paused container keeps its connections, so each call ran into the one time limit.
    - **Afterwards** the next answer said the windows again, 3 s after Valkey went on. What it said was left was 200,053 credits lower for a while: the paused request's hold, which no settle had given back.
    - **The counters against the ledger,** after the worker's `count-missed-usage`, which tells the counters what a settle couldn't: `GET /api/usage` of the account said 1,675,929 credits used in each window and none held; its 8,169 rows of the ledger, the two paused requests' among them with 25 credits each, sum to 1,675,929; and no note of a row not yet counted was left. The same, to the credit.

    So a Valkey that hangs while an answer is written delays a streamed one by 2 s at its start, the read's, and by 2 s at its end, the settle's, which was there before this record; and a whole one by both.

**Still not measured:** a plan changed while a model writes; and a Valkey that has to be connected to anew, the second 2 s of "What it leaves", since a paused container keeps its connections.
