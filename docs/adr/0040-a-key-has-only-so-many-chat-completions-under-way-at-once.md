# 0040. A key has only so many chat completions under way at once, as its account's plan says

- **Status:** accepted
- **Date:** 2026-11-29

## Context

A plan says how often one API key may ask the developer gateway for a chat completion, `key_requests_a_minute`: a token bucket of N, N at once and then one every 60/N seconds ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)). That record left "**N at once is allowed**: a burst of the whole pace reaches the models together", and named answers at once for a key as the next step. So 60 requests of a `dev` key, sent together, all go on to the models, and nothing bounds how many chat completions one key has under way.

What each request under way holds, for as long as its model writes:

- **a task of the runner's,** and two beside it, the one that listens for its program's hang-up and the one that renews its hold ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md));
- **a connection** to its model's server, and a request of the model's budget ([ADR 0030](0030-the-providers-budgets-are-counted.md));
- **a hold on its account's credits,** renewed every 15 s ([ADR 0020](0020-usage-limits-on-turns.md));
- **behind a local model, a place in the line at its gate** ([ADR 0023](0023-answers-that-wait-their-turn.md)), which is fair between accounts: one key's sixty wait in front of nobody else's, and all of its own;
- **streamed, its pieces,** waiting in the process for its program to read them ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md)).

A turn has a number of this kind already: a plan's `answers_at_once`, how many answers one account may have being written in the chat, counted from the turns' rows in Postgres, under an advisory lock for the account, before anything is kept ([ADR 0023](0023-answers-that-wait-their-turn.md)). It doesn't serve a chat completion: nothing of one is stored but its row of the usage ledger, written once it is over (ADR 0035). While it runs, there is no row to count.

What the choice had to fit:

- **More than one API process.** The pace and the credits are counted in Valkey, across processes; a number kept in one process would let each process have it.
- **A process that dies** leaves nothing to give back: its places have to come back by themselves, as its credits do.
- **Valkey can lose everything,** as the usage counters' design takes for granted ([ADR 0020](0020-usage-limits-on-turns.md)).
- **One person maintains it:** no new dependency, no setting, no migration.

## Options considered

**Whose number** (decision 1):

1. **A key's own,** by the key's id. Chosen.
    - Pro: as the pace: a key is a program, and one program's burst doesn't refuse another's.
    - Con: an account's bound is its keys times the number.
2. **The account's, over all its keys.**
    - Con: one program that has its number under way refuses every other program of the account.
3. **Both.**
    - Con: two numbers to state and to explain, for a bound the plan's number of keys already gives.

**Who says the number** (decision 2):

1. **A setting.**
    - Con: one number for every account, where an installation with two plans that allow keys wants two.
2. **The plan,** a member of the plans file beside the pace. Chosen.
    - Pro: the plan says the rest of what an account may use, and a change of plan holds from the next request.
3. **The key itself,** set when it is made.
    - Con: its owner would set it, where the installation is what it protects; and a column, with a migration.

**Where it is counted** (decision 3):

1. **As leases in Valkey that run out:** a sorted set for each key, a member for each request under way, by the request's id, scored by the moment its lease runs out; one Lua script, told the time. Chosen.
    - Pro: atomic across processes; a place a dead process leaves runs out by itself; a Valkey that lost the set hears of each request again at its next renewal; an empty set is no key.
    - Con: a place has to be renewed while its request runs, and given back on every way a request ends, after the renewing is over ("Measured").
2. **The rate limiter's script.**
    - Con: a token bucket counts attempts in time, and knows nothing of what has ended.
3. **A counter in the process.**
    - Con: wrong with a second API process, where the plan's other limits, the pace and the credits, hold.
4. **A table of requests under way.**
    - Con: nothing of a chat completion is stored but its row of the ledger (ADR 0035): a table to write at the start and to clean after every way a request ends, a dead process's too, for a count.
5. **The usage engine's holds.**
    - Con: they are the account's, turns and requests alike, and are lost and rebuilt with the counters.

**Where it is taken** (decision 5):

1. **Before the key's pace.**
    - Con: a request refused for its pace would ask the count first, and take a place only to give it back.
2. **Right after the key's pace, before the model's chain.** Chosen.
    - Pro: what is refused before it costs nothing, and a request refused for its pace asks nothing of it; everything after it costs more than the refusal.
    - Con: a request refused later, for a model that isn't ready, a refusal for now or a usage limit, has taken a place, which it gives back before its refusal leaves.
3. **Last, right before the model is asked.**
    - Con: the statuses, the budgets' look and the hold would be asked of every request refused for its number.

**What the refusal says of when to try again** (decision 7):

1. **A `Retry-After` made up,** such as a second.
    - Con: nobody knows when an answer ends; a number would be a guess, and an SDK would wait it out as if it were true.
2. **None.** Chosen.
    - Pro: as a turn's refusal at its plan's answers at once says none (ADR 0023); an SDK tries again by its own pause ("Measured").
    - Con: an SDK tries the refusal twice more as it ships, each a token of the key's pace.
3. **`x-should-retry: false`.**
    - Con: an SDK would give up at once, where one more may be asked the moment an answer is in.

## Decision

**A plan of the plans file may say how many chat completions one API key of an account on it may have under way at once, `key_answers_at_once`. `POST /v1/chat/completions` takes a place among them right after its key's pace, a lease in Valkey by the request's id, renews it with the hold on its credits, and gives it back once the request is recorded, before its answer leaves, however it ends. One more is refused before anything is asked of a model, with a 429 in OpenAI's form that says no wait.**

**1. The number is a key's own,** by the key's id (`KeyHolder.key_id`), as its pace is: never its account's, its name's or its prefix's. Two keys of one account each have the whole number. It counts chat completions alone: a turn's `answers_at_once` is as it was, and nothing of the chat's turns is counted here.

**2. The plan says it:** `key_answers_at_once` under `[plans.<name>]`, a whole number of 1 or more, with no upper bound, as `answers_at_once` has none (`actio.usage.plans`). Left out, a key has no such limit. It is on `Plan` as `key_answers_at_once: int | None`. A plan that states it and allows no keys, or states more than its pace could ever let in at once, is taken as it is. The shipped file and the example's give `dev` 4, the number its account may have being written in the chat; `guest` and `free` have none. The end-to-end stack's `free`, its accounts' plan, gets 10.

**3. It is counted in Valkey, as leases that run out,** by a module of `actio.core`, `at_once.py`, and its script, `at_once.lua`: `AtOnce`, built once in `open_resources` under `{valkey_prefix}:ao`, with a `Place(name, subject, holder)`: the limit's name, `completions-key`, the key's id, and the request's id. The key's set is named as the limiter names a bucket, by the limit's name and the first 32 hex of the SHA-256 of the key's id: Valkey holds no key's id, prefix or name. Its member is the request's id, scored by the moment its lease runs out, in milliseconds. The script is told the time, and is atomic:

- **`take`** first drops every lease whose end is at or before `now`. A holder that has a place already is told so again, its lease renewed, and takes no second one. Otherwise, with the number held or more, it is refused and nothing is kept; with fewer, its lease is added, ending at `now` plus the lease's length;
- **`keep`** writes the holder's lease, ending at `now` plus its length, and **adds it when it is missing:** a Valkey that lost the set hears of what is under way again at each request's next renewal;
- **`give_back`** removes the holder's lease. Again, it changes nothing;
- **the set's own key** expires a lease's length after the last lease written to it, in real time, so nothing is left of a key that asks no more. An empty set is no key.

Valkey that doesn't answer is `AtOnceUnavailableError`, from each of the three. The script changes only together with its plain twin in `apps/api/tests/test_at_once.py` (`PlainPlaces`).

**4. A lease lasts `relay.HELD_FOR`, a minute, and is renewed every `relay.RENEWED_EVERY`, 15 s,** with the hold on the request's credits, by the same task, `hold-<id>`, at the same `clock()`. A process that dies stops renewing, and its requests' places come back a minute after their last renewal at the latest, as their credits do.

**5. Where it is taken:** in `create_chat_completion`, right after the key's pace (`limits.chat_completion(key)`), before `chain_as_known`. The pace first: a request refused for its pace asks nothing of the count, and a request refused for the count has taken its token of the pace, as every request past the model's name has. The request's id is made right before the take (`new_id()` moved up), since the lease is by it: a request refused for the count has used an id, and nothing else. **When the plan states no number, nothing is asked of Valkey,** nothing is renewed and nothing given back (`relay.UnderWay` is `None`).

**6. Where it is given back:**

- **once the request is recorded, and before its answer's end leaves:** in `relay.relay`'s `finally`, after `_record`, also when that raises, under the record's shield; and so before `_asked` hands the outcome to the route, before a whole answer's response is made, and before a stream's last chunk, its usage and `[DONE]` are sent. A program that asks its next the moment it has its answer is never refused for the one it has just been given;
- **after the renewing is over:** the relay waits for its task `hold-<id>` to end before it records, and gives the place back after;
- **however the request ends:** completed, its model failed, a call required and not made, its program hung up, a shutdown, a row that couldn't be written, a mistake of Actio's own, a cancellation from outside;
- **and when the route refuses the request after the take,** or anything else leaves the route before the runner has the work: a model that isn't ready (503), reasoning or tools asked of a model that can't (400), a refusal for now (429), a usage limit reached (429), usage that can't be counted (503), the commit that fails, a mistake. The route's part from the take to `runner.start` is a `try` whose `except BaseException` gives the place back, shielded, and raises: the place is back before the response leaves.

**7. The refusal:** 429, in OpenAI's form, `code` `rate_limit_exceeded`, the status's own, `param` `null`, **no `Retry-After` and no `x-should-retry`**. Its words, with the plan's title and its number:

```text
This key asks for more chat completions at once than the plan of its account, "Developer", allows: 4. Wait for one to finish.
```

With a number of 1 it ends `allows: 1. Wait for it to finish.` For a streamed request too, as a status: nothing was asked.

**8. Valkey away:**

- **at the take:** the 503 in the rate limiter's words, "This can't be done right now. Try again in a moment.", with a warning that names the error's kind and no key, `answers at once: Valkey is unreachable (ConnectionError)`. Nothing is asked of a model: an outage is not the moment a limit is off (ADR 0039, decision 7);
- **at a renewal:** a warning by the request's id with the error's kind, `request <id>: its place among its key's chat completions under way couldn't be renewed (…)`, and the request goes on. A lease that ran out meanwhile is added again by the next renewal that gets through;
- **at the give-back:** a warning by the request's id with the error's kind, `… couldn't be given back (…), and runs out by itself`; the answer is given all the same, and the lease runs out a minute after its last renewal. Neither ever raises into the request, and a renewal of the place that fails never keeps the credits' hold from being renewed, nor the other way round.

**9. Nothing in the log for a refusal:** a program can cause one at will.

**10. Nothing else is counted:** `GET /v1/models`, `GET /v1/models/{model}`, `GET /api/key`, and every request refused before the model's name is found (401, 403, the two 400s of the body, 404) take no place and ask nothing of the count.

**11. The plan is asked at each request,** as `CurrentKey` does already. A key put on a plan with a smaller number keeps what it has under way, and gets nothing new in until it is below the number; on a plan with none, nothing is asked for its new requests, and what it had under way is renewed and given back as before.

**Tests:**

- **the count** (`apps/api/tests/test_at_once.py`), against the pinned Valkey: each line of the rule by a test of its own, a lease at its last millisecond and at its end, a renewal at 45 s held until 105 s, a holder told again, a refusal that keeps nothing, a renewal that adds a lease that is missing after the set was lost, a number made smaller, two subjects and two limits' names apart; fifty takes gathered at seven allowed, seven given; the set's name, its expiry after the lease's length and no key once it is empty; the script sent again after Valkey forgot it; two processes' resources counting in one set; Valkey away, the module's error from each of the three calls; and the script against `PlainPlaces`, in random runs of takes, renewals and give-backs of five holders and two subjects, at a clock that only moves forward, every answer and every set the same;
- **the route** (`apps/api/tests/test_gateway_at_once_api.py`), with scripted models (`lineup`), held at an event of their script or each on its own (`OneByOne`): N under way and the next refused, with the status, the headers and the whole body, for 1 and 3; one that ends lets one more in; twenty one after the other at one at once, whole and streamed to `[DONE]`; a give-back held, while neither a whole answer's response nor a stream's last chunk leaves; every way a request ends giving its place back, each having taken one, a hang-up in process, before a stream's first piece and after it, a shutdown and a cancellation from outside among them, each with the key's next request answered; every refusal after the take giving it back, with the take asked once, and the route's own task cancelled between the take and the runner, by its task and by a scope around it; the renewing over before the give-back, with a give-back that takes a few renewals' time after it removed the place; a request under way longer than a lease keeping its place; a lease nobody renews free once it ran out, and not a millisecond before; the lease as the route takes it, and as a renewal writes it, each lasting a minute to the millisecond for a request whose renewing stops; a Valkey that lost the set hearing of the request again at its next renewal; a refusal that asks no model, holds nothing, writes no row, takes nothing of a model's budget, leaves no task and says nothing in the log, and took one token of the pace; the pace asked first, and nothing of the count for a request it refused; each key its own number, a second key of the account of the same name, and another account's; seven at once at four, four under way; a plan without a number, 25 under way and nothing taken, beside its twin with 20; a change of plan to a smaller number and to none; nothing taken for what is refused before the model's name, nor by the gateway's other routes and `GET /api/key`; a streamed request refused as a status; Valkey away at the take, at a renewal, the place's or the credits', and at the give-back; and the set's name and its member as Valkey holds them;
- **a program that hangs up over a real connection** (`apps/api/tests/test_turns_live.py`), whole and streamed: the place held, then back, and the key's next request answered;
- **OpenAI's Python SDK** (`apps/api/tests/test_gateway_sdk.py`): the refusal as its `RateLimitError`, with its code, its words, and neither `retry-after` nor `x-should-retry` among the response's headers;
- **the plans file** (`apps/api/tests/test_plans.py`): 1, 4 and 10,000 taken, on a plan that allows no keys and has a pace of one; 0, a negative number, a fraction and a word refused, each in the file's one line that names `plans.<name>.key_answers_at_once`; left out, `None`; the shipped files and the example's, `dev` at 4 and the others none; the end-to-end stack's, `free` at 10;
- **the description** (`apps/api/tests/test_api_description.py`): the route's 429 says this refusal after the pace and before the other two, with no `Retry-After`, and its 503 the count that can't be had;
- **end to end** (`apps/web/e2e/gateway.spec.ts`): the test of the pace still asks a new key for 22 at once, and holds what stays exact with a number of 10 beside the pace: two refused for the pace, with its words and its wait, and of the twenty past it ten or more answered and the rest refused for the number, with its words and no wait; and a new key asks for 12 slow chat completions of `local` at once, 10 answered and 2 its `RateLimitError` with no `retry-after`, and one more, asked once they are over, is answered.

## Measured

On 2026-11-29, before the build, a throwaway of the script against the pinned Valkey image (`valkey/valkey:9.1.3-alpine`), told the time as the limiter is:

- **the rule at one clock:** with 3 allowed, 3 of 5 got a place and a refusal kept nothing; the holder of a place asked again was told it has one, and took no second; one given back let one in; given back twice changed nothing; with the number made smaller, those under way stayed and nothing new got in until the count was below it; an empty set is no key in Valkey;
- **a lease's end:** held 1 ms before its end, free at its end; renewed at 45 s, held until 105 s;
- **many at once, from several processes:** 2 processes × 200 at 7 allowed: 7 had a place; 4 × 250 at 60: 60; 4 × 250 at 1: 1;
- **a process killed while it held 3 places** (leases of 4 s, renewed every second): a place came back 3.5 s after it died, the lease's length after its last renewal at the latest;
- **a Valkey that lost everything** (`FLUSHALL` and `SCRIPT FLUSH`): the next request got in, knowing nothing of the three under way; after their next renewal the set held all four, and a fifth was refused;
- **a renewal that lands after its place was given back** holds a place nobody has, for the lease's length: so a request's renewing has to be over before its place is given back (decision 6);
- **what a call costs,** one after the other on one connection, through Docker Desktop's forwarded port: a take that gets a place 0.63 ms at the median (p95 1.21), a take refused 0.54 (1.03), a renewal 0.52 (0.81), beside the rate limiter's own spend at 0.56 (1.01).

Read in the installed SDKs: **a 429 with no `Retry-After` is tried again by both, twice as they ship, after their own pause:** 0.5 s then 1 s, each shortened by up to a quarter at random (`openai/_base_client.py`, `_calculate_retry_timeout`; `openai/client.js`, `calculateDefaultRetryTimeoutMillis`). `x-should-retry: false` would stop them.

- **On the end-to-end stack,** the same day, about 14:50 UTC: the containers of `make e2e`, kept running, the fake model, an account's keys at 20 a minute and 10 under way at once:
    - 12 chat completions at once with one key, each about 9 s long: 10 answered and 2 refused, after 73 and 74 ms, with neither `Retry-After` nor `x-should-retry`. Meanwhile the account's other key was answered, the gateway's list and `GET /api/key` answered the key that was at its number, and a thirteenth request with it was refused;
    - one more with that key, sent 2 ms after the last of the ten answers came: answered. Six in a row with one key, each sent as the one before was answered: all answered;
    - five more refused one after the other, while ten were under way: 14.5 ms at the median, 39.3 ms at the slowest;
    - **OpenAI's Python SDK 3.46.0, its retries as it ships them (2),** beside ten under way: refused at once, it asked again 0.43 s and 1.28 s after its program's one call, and gave up there, with its `RateLimitError`. Beside ten that ended within 1.04 s, it was refused at 0.07 s and 0.54 s and answered at 1.55 s: its program saw no refusal;
    - **OpenAI's JavaScript SDK 7.65.0, as it ships (2):** refused at 0.01 s, 0.50 s and 1.27 s, and gave up there, with its `RateLimitError`;
    - **Valkey restarted** 20 s into ten requests of about 90 s: the set held all ten again 9.9 s later, at their next renewal; an eleventh was refused 66 s in, past the length of a first lease; all ten were answered, and no set was left once they were over;
    - **the API's process killed** 20 s into ten such requests (`docker kill --signal KILL`), and started again: the ten ended as the proxy's 502, and the set still held them. The key's next request was refused until 56 s after the kill, when the leases last renewed 15 s in ran out, and answered then;
    - **the API stopped by hand** 5 s into ten such requests: it gave them their 15 s and halted them, each answered 503, and the set was empty by the time it had stopped. Started again, it answered the key's next request at once;
    - the API's log of all of it has the server's own line of each request, and of Actio's none for a request refused for its number, and no key.
- **On the stack as people get it,** the same day, about 15:05 UTC: `make up`, the shipped files, the local model, an account on `dev`, 4 under way at once:
    - 6 at once with one key, of 40 tokens each: 4 answered, after 1.3, 2.4, 3.5 and 4.6 s, one after the other at the model's gate, and 2 refused after 110 and 111 ms, in decision 7's words. Meanwhile the gateway's list answered that key, and the account's other key was answered after 4.2 s, having waited at the gate behind them;
    - one more with that key, sent 57 ms after the last answer came: answered;
    - the Python SDK with no retries, beside four under way: its `RateLimitError`, with no `retry-after`; as it ships: refused at 0.01 s, 0.49 s and 1.32 s, and it gave up there;
    - while three were under way, Valkey held one set of the count, `completions-key:` and 32 hex, with three members, due to expire in 59.7 s, and none once they were over; no key's id is in a name there;
    - the ledger has 14 rows for the 14 requests answered, and none for the 6 refused. The API's log has the server's line of each request and nine of Actio's, each of an answered request that waited for the model's server: none of a refused one, and no key.
- **Planted mistakes,** in a scratch copy, each run against the tests that should notice it:
    - 93 in the script, the module, the route, the relay, the plans file and its three shipped files. On the tree as it was built, 86 failed a test and one ran without an end: with a route that never takes a place, the SDK's test waited for its held model. Of the six that failed nothing, one was a slip of the list's own, which planted no change, four were holes, and the sixth is the one that still fails nothing, below. The holes: the length of the lease as the route takes it and as a renewal writes it, and the route's own give-back after a cancellation, with and without its shield. Two tests were added for those, and the SDK's test given a time limit; the builder's tests were written before any mistake was planted. On the final tree 92 fail a test. The one that fails nothing takes out the relay's wait for its renewing task before the record, a line older than this record: the task is cancelled on the line before it, and the place is given back only after the record's own questions to Valkey;
    - 6 on a stack built from the copy, against the gateway's end-to-end tests: a plan there with no number, a route that never takes a place, a number of 11, a relay that never gives a place back, a pace of 21, and the place taken before the pace: each failed one of the two tests, or both.
- **The review** found no fault in the code, and six things beside it. Three were taken as it said: the two lists of `docs/architecture.md` that left the new sets out; three tests that would have passed with no place taken, which now say that one was; and a hang-up after a stream's first piece, which had no test. One changed a test: the end-to-end test of the pace, built to ask its 22 ten at a time, rested on two tens being answered within the 3 s a token takes to come back, and asks them at once again, holding what stays exact. One is named under "What it leaves": a take that Valkey made and never answered. One was left: the relay gives the place back beside the record, which no path skips today, and a path that did would skip the record and the credits' release with it.

## Consequences

- **Easier:**
    - a program that sends its whole pace at once has only its number of them under way, and its SDK tries the rest again by its own pause;
    - one program of an account can't fill the models for another: each key has its number;
    - an installation says the number for each plan that allows keys, in the file it says the rest of the plan in, and changes it with a restart, or an account's with `make plan`.
- **Harder:**
    - **a plan says three things of a key:** `api_keys`, `key_requests_a_minute` and `key_answers_at_once`;
    - **a third count in Valkey with a script of its own,** beside the limiter's and the budgets', and its plain twin to keep with it;
    - **a place is renewed and given back on every way a request ends,** in the relay and in the route: a way out of the route added between the take and the runner has to stay inside the `try`.
- **What it leaves:**
    - **an account's bound is its keys times the number,** both in its plan;
    - **a key at its number in an API process that dies** is refused until that process's leases run out, a minute at the most, with nothing of it under way: 56 s, as measured. A process that is stopped gives its places back first;
    - **a place not given back, Valkey away at that moment,** is short for up to a minute, until its lease runs out; so is one whose take Valkey made and whose answer never reached the request: cancelled meanwhile, or given up on after the two seconds Valkey has to answer, which the request is told as the 503 of a Valkey that is away. A key with as many such in a minute as its number is refused until the first runs out;
    - **a lease is by the API's clock,** as the limiter's buckets are: two API processes whose clocks are apart by seconds see a lease end that far apart;
    - **the number isn't said** by `GET /api/key` or the page: a program learns it from its first refusal;
    - **a refused request is in no log of Actio's,** so an owner can't read there which key was refused, or how often;
    - **an SDK tries a refusal twice more,** after half a second and a second, and each try takes a token of the key's pace;
    - **the gate and the readers are still a process's own** (ADR 0023): with a second API process, each has its own.
- **How to reverse it:** take out `_take_a_place`, `_too_many_at_once`, the `try` around the route's middle and `under_way` in `actio.api.gateway`; `UnderWay`, `under_way`, `_kept` and `give_back` in `actio.chat.relay`, with `_hold`'s place; `actio.core.at_once` with its script, and `at_once` in `Resources`; `key_answers_at_once` in `actio.usage.plans` and in the three plans files; `test_at_once.py`, `test_gateway_at_once_api.py`, the live test of the hang-up, the SDK's test and its plan, the plans file's tests of the member, the description's test and the end-to-end test, and the pace's end-to-end test back to 20 answered of its 22; then `make openapi`. Sets left in Valkey expire within a minute. A file that still states the member is then refused, by the plan's `extra="forbid"`, until the member is taken out of it.

## Revisions

### 2026-12-01: the end-to-end stack's number is the pace's burst

Of the end-to-end stack, these no longer hold: decision 2's "The end-to-end stack's `free`, its accounts' plan, gets 10"; under "Tests", the plans file's "the end-to-end stack's, `free` at 10" and the end-to-end tests, "ten or more answered and the rest refused for the number" of the test of the pace, and "a new key asks for 12 slow chat completions of `local` at once, 10 answered and 2 its `RateLimitError`"; and in "How to reverse it", "the pace's end-to-end test back to 20 answered of its 22", which it is already. The stack's file gives `free` 20 now, as many as its pace of 20 a minute lets through at once, so that the test of the pace holds the pace alone, all 20 past it answered; why 20 is in [ADR 0017](0017-end-to-end-tests-on-the-real-stack.md), revision of this day. "Measured" stays as it was measured then, with 10.

**The test of the number now reaches it by the pace's own refill:** a new key asks for 20 slow chat completions of `local`, streamed, of twelve seconds each, 19 at once and, once their streams have begun, one more by itself, and then for a 21st. The pace has let the 20 through; where it refuses the 21st, with its wait, that one is asked again once the wait is over. Past the pace, it is refused for the number, with neither `Retry-After` nor `x-should-retry`, while the 20 are under way. The 20 are written to their ends, and one more is answered after them. The last of the twenty is asked by itself because of what the limiter does with a burst's last token ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of this day). The plans file's test holds `free` at 20, its pace's number. Nothing of the decision changes.

### 2026-12-02: the test of the number asks its twenty at once

The revision above has the end-to-end test of the number ask "19 at once and, once their streams have begun, one more by itself": the limiter judged each request at the moment it arrived, and of a burst's requests, which reach it in another order than they arrived in, the one that would take the bucket's last token could be refused with that token still free. A bucket now judges a request that arrived up to a minute before the moment it was last written at, at that moment ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of this day), so the test asks its twenty slow ones at once, and all twenty pass the pace. The rest of the test, and the decision, are as they were.

### 2026-12-04: a key's messages count among what it has under way, and a place is given back whatever leaves the relay

`POST /v1/messages` answers a message in Anthropic's form, asked as a chat completion is ([ADR 0044](0044-a-message-is-asked-as-a-chat-completion-is.md)), and takes its place in the same set, the key's own, `completions-key` by the key's id: `key_answers_at_once` counts a key's chat completions and messages together, and decision 1's "It counts chat completions alone" no longer holds. Decisions 5 and 6 hold for a message by the same lines of code. Only the refusal's words differ, by what the form calls a request: on the messages' paths, in Anthropic's form, "This key asks for more messages at once than the plan of its account, "Developer", allows: 4. Wait for one to finish.".

And decision 6's give-back, "in `relay.relay`'s `finally`, after `_record`", missed one way out: it sat inside the branch that records an ending, so a mistake of Actio's own raised while an ending was being made, which leaves none, kept the place until its lease ran out. It is given back in a `finally` of its own now, outside that branch, under the record's shield, once the renewing task is over, and after the record where there is one. Where there is none, the hold on the request's credits is given back in its place, before the place: only the record gave it back, so on that way out it stayed held until it ran out, a minute, which the review named. **Tests:** in `apps/api/tests/test_messages_api.py`, one at once, a message under way and a chat completion refused, and the other way round, each in its own form and words; in `apps/api/tests/test_gateway_at_once_api.py`, a request whose relay raises from inside the branch that makes its failure's ending has its place back, nothing of its account's credits held, and the key's next request is answered.

### 2026-12-06: the number is said by `GET /api/key`

"The number isn't said by `GET /api/key` or the page: a program learns it from its first refusal", under "What it leaves", no longer holds for `GET /api/key`, which says it as `limits.answers_at_once`, `null` for a plan that states none, beside the pace ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The page still says nothing of it, and no header of an answer says it. Decision 7's refusal is as it was, with neither `Retry-After` nor `x-should-retry`, and no `retry-after-ms`; where the plan states a pace too, it says what the request's take left of the pace, in the headers of its form, as every refusal after the take does. **Tests:** in `apps/api/tests/test_keys_api.py`, both numbers; in `apps/api/tests/test_gateway_pace_api.py` and `apps/api/tests/test_messages_api.py`, the refusal for the number with the pace's headers, and none without a pace.

### 2026-12-06: the request's id is made as it comes in

Decision 5's "The request's id is made right before the take (`new_id()` moved up), since the lease is by it: a request refused for the count has used an id, and nothing else" no longer holds: every request under `/v1/` is named by its id as it comes in, before any route, and `_ask` is given it, by which the place is taken as before ([ADR 0050](0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). So a request refused before the take has an id too, which its answer says. The lease, its member, and everything else of this decision are as they were; the refusal for the number names its request in its header, as every answer does. **Tests:** those named in ADR 0050, a request under way holding its key's place by the id its answer says among them.

### 2026-12-06: how often the number refuses is counted

"A refused request is in no log of Actio's, so an owner can't read there which key was refused, or how often", under "What it leaves", no longer holds for how often: every refusal for a key's number under way is counted in the API's process, by its route, as `actio_refusals_total{limit="key_at_once"}`, which `GET /metrics`, at the API's own port, says to whoever runs the installation ([ADR 0051](0051-the-api-counts-what-it-answers-and-says-it-at-metrics.md)). Decision 9 holds: nothing in the log. Which key was refused is still said nowhere, and an account's owner reads none of it. Decision 7's refusal, its status, words and headers, is as it was.

### 2026-12-07: a key's responses count among what it has under way

`POST /v1/responses` answers a response in the form of OpenAI's Responses API, asked as a chat completion is ([ADR 0052](0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md)), and takes its place in the same set, the key's own, `completions-key` by the key's id: `key_answers_at_once` counts a key's chat completions, messages and responses together. Decisions 5 and 6 hold for a response by the same lines of code, its place given back before its stream's last event is sent. Only the refusal's words differ: "This key asks for more responses at once than the plan of its account, "Developer", allows: 1. Wait for it to finish.". **Tests:** in `apps/api/tests/test_responses_api.py`, one at once, a streamed response under way and a chat completion refused, and the other way round, each in its own words; in `apps/api/tests/test_gateway_at_once_api.py`, a streamed response's end isn't sent before its place is back.
