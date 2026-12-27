# 0011. Rate limits on the open routes, as token buckets in Valkey

- **Status:** accepted
- **Date:** 2026-11-11

## Context

Three routes can be called by anyone, without a session. Each costs something:

- **Creating a guest** writes rows, and later gives each guest a usage allowance of its own.
- **Signing up** hashes a password, which takes 60 ms and 64 MiB ([ADR 0010](0010-accounts-with-a-password.md)). It also says whether an email address is already registered.
- **Logging in** hashes a password too, and is where passwords get guessed.

A fourth route, changing the password, needs a session but asks for the current password. Whoever holds a stolen session could use it to guess that password.

- Limits must hold across several API processes.
- Actio is self-hosted: there may be no CDN or firewall in front of it that does this.
- Valkey is already part of the stack, for the usage limits ([ADR 0006](0006-usage-limits-engine.md)).
- The developer gateway will need the same kind of limit later, per API key.

Separately, a guest expires after a day ([ADR 0009](0009-sessions-in-the-database.md)), but nothing deleted its rows.

## Options considered

**Where to count:**

1. **In the reverse proxy.**
    - Pro: a refused request never reaches the API.
    - Con: Caddy ships without rate limiting. The pinned image, 2.11.9, has 136 modules and none for it (checked 2026-11-11). Adding one means building and maintaining a custom Caddy image.
    - Con: the proxy can't count by the email address typed into a login.
2. **In each API process's memory.**
    - Pro: nothing else to run.
    - Con: each process counts alone, and a restart forgets everything.
3. **In Postgres.**
    - Pro: already there, and durable.
    - Con: a write to the main database for every attempt, heaviest exactly when someone is hammering a route. Old rows need deleting.
4. **In Valkey, with a Lua script.**
    - Pro: atomic across every process, and keys expire by themselves.
    - Pro: the same pattern as the usage limits, so one thing to understand.
    - Con: these routes now need Valkey to be up.
5. **A rate-limiting library for the web framework.**
    - Pro: ready-made.
    - Con: such libraries count per request: by address and path. A login must also be counted by a value from its body, together with the address, as one decision.

**How to count:**

1. **A counter per fixed window,** such as per clock hour.
    - Pro: two commands.
    - Con: twice the limit fits around a window's edge: the end of one window and the start of the next.
2. **A log of every attempt's time,** counted over the last hour.
    - Pro: exact.
    - Con: stores one entry per attempt.
3. **A token bucket.** It holds up to N tokens and gets one back at a steady pace. Each attempt takes one.
    - Pro: one number per bucket, whatever the limit.
    - Pro: allows a burst, then a steady pace, and knows exactly how long until the next token.

**What to count for logins:**

1. **Per client address only.** Guessing one account's password from many addresses is never limited.
2. **Per email address only.** Trying one leaked password on many accounts is never limited.
3. **Both.**

**When Valkey doesn't answer:**

1. **Let the request through.** Then an outage is the moment every limit is off.
2. **Refuse it.** Then an outage stops new logins.

## Decision

**Token buckets in Valkey, charged by one Lua script.** Logins are counted per address and per email address. Without Valkey, the limited routes answer 503.

**The limiter** (`actio.core.rate_limit`):

- **A limit is written as `30/hour`:** a bucket of 30 tokens that gets one back every two minutes. So 30 at once are fine, and so are 30 an hour for as long as you like.
- **A bucket is stored as one number:** the moment it will be full again. Taking a token moves that moment one interval later. The key expires at that moment, so a full bucket takes no memory at all. This way of storing a token bucket is known as the generic cell rate algorithm (GCRA).
- **Several limits are charged in one call, all or nothing.** A login takes a token from its address's bucket and from its email's bucket, or from neither. A refused attempt costs nothing.
- **Time is an argument,** as in the usage limits: nothing here reads a clock, and tests move time by hand.
    - A stored moment further away than an empty bucket's can't come from this limit and this clock. The script treats that bucket as empty and corrects it. So a limit that is loosened takes effect at once, and one process with a wrong clock can't close a bucket for long.
- **It is tested against the plain definition.** A second implementation, written the way token buckets are usually described, plays the same random sequences of attempts. The script must give the same answer at every step.
- **Keys don't hold what people typed.** A key names the limit and a hash of the subject: `actio:rl:logins-email:487a9d7b…`. Valkey never holds email addresses or network addresses.

**The limits** (`actio.api.rate_limits`), each a setting:

| Setting | Default | Counts |
|---|---|---|
| `ACTIO_LIMIT_GUESTS_PER_ADDRESS` | `30/hour` | New guests from one address |
| `ACTIO_LIMIT_SIGNUPS_PER_ADDRESS` | `10/hour` | Sign-up attempts from one address |
| `ACTIO_LIMIT_LOGINS_PER_ADDRESS` | `30/hour` | Login attempts from one address, for any account |
| `ACTIO_LIMIT_LOGINS_PER_EMAIL` | `10/hour` | Password attempts for one email address, from anywhere: logins, and changes of the password |

- **Every attempt counts, right or wrong, and is counted before the work.** Counting only failures would need a second step after the password check, and attempts arriving together could all pass before any was counted.
    - Measured through the proxy on 2026-11-11: a checked login takes 61 ms; a refused one takes 3 ms and hashes nothing.
    - A request that is refused for its form, such as a password that is too short, isn't counted: it cost nothing.
- **An email address counts whether or not an account has it.** So a 429 doesn't tell who has an account.
- **An address is an IPv4 address, or an IPv6 /64 network.** One home or one machine is usually given a whole /64, and could otherwise use a new address for every attempt.
- **A refusal is a 429** in the usual error format, with a `Retry-After` header and the same number of seconds as `retry_after` in the body.

**The client's address** comes from `X-Forwarded-For`, which the reverse proxy sets.

- Caddy writes that header itself and discards what the client sent. Checked through the stack on 2026-11-11: requests with a forged `X-Forwarded-For`, `Forwarded` and `X-Real-IP` were still counted under the address Caddy saw.
- This depends on three things together: the API is reachable only through Caddy, Caddy has no `trusted_proxies`, and the API trusts the header from anyone who can reach it. A test in `deploy/tests/` fails if one of them changes alone.

**Expired guests** are deleted by the next guest that is created:

- after the response, in batches of 100, oldest first. Rows that another transaction holds are skipped, so sweeps never wait for each other;
- expired sessions go the same way;
- migration `0004` adds the two indexes this needs.

## Consequences

- **Easier:**
    - a new limit is one line in a route, and one setting;
    - the gateway's limits per API key can use the same limiter;
    - a public demo can lower the guest limit to `3/day` without a code change.
- **Harder:**
    - **logging in needs Valkey.** Existing sessions don't: they live in Postgres, so people who are logged in stay logged in through an outage;
    - **people behind one router share an allowance.** On Docker Desktop it is wider still: every browser on the machine reaches Caddy from one address, so the per-address limits are limits for the whole machine. `make smoke` creates one guest per run;
    - **an account's owner can be kept out by someone else.** Whoever keeps spending the attempts for an email address keeps its owner from logging in, for as long as they keep at it. The owner's existing sessions keep working, and the block ends minutes after the attempts stop. Counting per address only would avoid this, and would leave guessing from many addresses unlimited;
    - **behind another proxy or a CDN,** the address Caddy sees is that proxy's. Then Caddy needs `trusted_proxies`, and `ACTIO_FORWARDED_ALLOW_IPS` must name the proxies instead of `*`, in one change. Otherwise every client is one address, or the address is the client's to choose;
    - a Valkey that loses its data refills every bucket. That is acceptable for limits measured in minutes.
- **Not done yet:**
    - **a scheduled sweep.** On an installation where no new guest arrives, expired guests stay until one does. A periodic job comes with the worker process;
    - a challenge for guests on a public demo, and a limit on requests in general: the routes that cost little are not limited;
    - limits per API key, which come with the gateway.
- **How to reverse it:** routes ask for a limit by name, such as `await limits.log_in(email)`. Counting somewhere else changes `actio.core.rate_limit`, and nothing above it.

## Revisions

### 2026-11-18: the scheduled sweep

"Not done yet" above listed a scheduled sweep. It came with the worker process ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)):

- **Every ten minutes,** the worker deletes a batch of expired guests and sessions, the same batch a new guest's sweep deletes. A worker that starts sweeps at once, unless another has since the last ten-minute mark.
- **The sweep after each new guest stays.** A busy installation is kept clear by its newcomers, a quiet one by the schedule. Both skip rows the other holds, so neither waits.

### 2026-11-19: a sweep takes its batch in a statement of its own

**What was wrong:** "in batches of 100", above, held only as long as Postgres planned the sweep one way. The sweep deleted its batch in one statement, with the batch as a subquery of the delete. A plan that reads that subquery again for each row it looks at deletes more than the batch: each time, the subquery skips the rows the delete has removed already, and the next ones come. With the planner kept from reading the subquery once, a sweep that was asked for two of five expired guests deleted all five.

**No harm came of it.** Left to itself, Postgres 17 read the subquery once: measured on five expired guests, and on 50,000, where the old statement deleted 100 for the 100 it was asked for. Both plans put the batch in a hash first. And a sweep deletes only what has expired, which nobody could use any more. But nothing held Postgres to those plans, and one sweep's transaction could have grown past its batch after an upgrade.

**Why it shows only now:** the test of the batch passed, with the plan of the day. The worker's second job, which gives up on turns a dead process left ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "the worker gives up on turns nobody looks at"), was first written the same way, and went past its batch in its own test, with the plan Postgres picked there. That named the cause, and this sweep had the same form.

**What changed:** a sweep takes each batch, of guests and then of sessions, by a statement of its own, which holds those rows, and deletes exactly them in the next. That holds a batch to its size whatever the plan. Rows that another transaction holds are skipped as before. A sweep that finds nothing sends two statements, as it did. One that finds guests and sessions sends four.

**Two sweeps at once can still wait a moment, one for the other,** as they could before: when the second takes, as expired sessions, the sessions of guests the first one holds, the first one's delete waits until the second has committed, and then finds those sessions gone. Neither waits for a row it was going to take itself, and there is no circle in it.

**A test holds it.** For its own transaction it turns off the planner's ways of reading a subquery once: `enable_hashagg`, `enable_hashjoin`, `enable_mergejoin`, `enable_material` and `enable_sort`. It failed on the sweep as it was, with five guests deleted for two, and passes now. It also runs the old statement itself first, as a control that is undone at once, and fails if that no longer goes past its batch: with another version of Postgres those settings may stop forcing the plan, and the test would otherwise pass without proving anything.

### 2026-11-29: a key's pace at the developer gateway

"Limits per API key, which come with the gateway", under "Not done yet", is done for a key's pace ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)). `POST /v1/chat/completions` takes a token of a bucket of each key's own, the limit `completions-key`, its subject the key's id, hashed as every subject is. Its rate is the one that isn't a setting: the plan of the key's account says it, `key_requests_a_minute` in the plans file, and a plan that says none has nothing asked of Valkey. The limiter and its script are as they were. Answers at once for a key are no rate, and are still to come.

### 2026-11-29: what a key has under way, counted beside the limiter

"Answers at once for a key are no rate, and are still to come", in the revision above, has come: how many chat completions one key has under way at once is counted as leases in Valkey that run out, by a module of its own beside the limiter, `actio.core.at_once`, with a script of its own, `at_once.lua`, under `{valkey_prefix}:ao` ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). A token bucket counts attempts in time, and knows nothing of what has ended. Its set is named as the limiter names a bucket, by the limit's name, `completions-key`, and a hash of its subject, the key's id; Valkey that doesn't answer is a 503 in the limiter's words. The limiter and its script are as they were.

### 2026-12-01: known, of requests that reach a bucket in another order than they arrived in

**What is wrong.** The script judges a request by the moment that request arrived, which the API hands it as `now`, one moment for everything a request does, and a bucket is one number, the moment it will be full again. The requests of a burst can reach the script in another order than they arrived in. Among those, a request that arrived a moment before the one the script served first, and that would take the bucket's last token, is refused with that token still free: at its own, earlier moment the script takes the bucket for empty, and names the difference of the two moments as its wait, which the API rounds up and says, "Try again in 1 second." The token goes to a request behind it. So:

- **a wait can be said too short:** the request that was refused, asked again after the second it was told, is refused again, then with the true wait;
- **a burst can have one fewer let through than the bucket holds:** when every request behind the refused one arrived before the first one served too, none of them takes the last token.

That is all of it while a request's stamp is less than one interval older than the stamp of the request served first, as in every burst that was measured: only the bucket's last token is held back, and no more is let through than the bucket holds. A request refused at an empty bucket also moves the bucket's moment back by the difference of the stamps, by the script's rule for a caller whose clock ran ahead, so the bucket has that much of a token back early. With a stamp older by a whole interval or more, the same two rules do more, as the script itself shows below: a request is refused with more than one token free, and a refusal at an empty bucket gives a whole token back, so that one more is let through than the bucket holds.

**Measured,** on 2026-12-01 from 21:28 to 21:50 UTC, on the machine of the decision:

- **the script itself,** on a Valkey of its own, a bucket of 20 with a token every 3 s: 19 served, then a request stamped 30 ms before the first of them was refused and told 30 ms; the request behind it took the last token; the refused one, asked again 1 s after its stamp, was refused and told 2,030 ms, and passed after that;
- **the script again, with older stamps:** after 20 were served, a request stamped 30 ms before them was refused, and the next, stamped with them, was told 2,970 ms where 3,000 were left; one stamped 3 s before the 20 was refused, and the next, stamped with them, was served, a 21st; and with 18 served and two tokens free, a request stamped 3.5 s before them was refused, where one stamped 2.9 s before them was served;
- **through the whole stack,** the end-to-end tests' own (`make e2e`), from a Python client, 300 times 22 chat completions at once, each time of a new key at 20 a minute, addressed by number: 293 times 20 were answered and both refusals said 3 s; 5 times 20 were answered and a refusal said 1 s; 2 times 19 were answered, and all three refusals said 1 s. The slowest answer of any burst came after 0.42 s, so no request reached the script an interval after its stamp;
- **the same addressed by the name `localhost`,** 600 times: none of the two; 5 times a request reached the API 5 s late, by that client's own lookup of the name, and 21 were answered, rightly, a token having come back.

**Why it shows only now.** The end-to-end test of a key's number was rewritten this day to reach the number by the pace's own refill ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md), revision of this day): its first form asked for 21 at once and waited out the wait the one refusal named. Once in 23 runs that wait was a second, and the request was refused again. The test of the pace, which has asked for 22 at once since 2026-11-29, takes a wait of one second for right, and failed in none of this step's runs.

**What is done for now, and what is left.** Nothing of the limiter changes in this step. The test of the number takes the bucket's last token with a request by itself, where no other request can be ahead of it. The end-to-end test of the pace is as it was, and fails when 19 of its 22 are answered. It fails too, with nothing wrong in the limiter, when one of its requests reaches the API 3 s or more after the first, and 21 are answered, as in the 5 bursts above: how often its own client, OpenAI's SDK in Node, which asks the stack by that name, is that late was not measured. The fix is the script's, with the plain buckets it is held to (`apps/api/tests/test_rate_limit.py`): a bucket has to judge no request at an earlier moment than one it has judged already, which the one number it stores can't say.

### 2026-12-02: a request up to a minute behind is judged at the moment its bucket was last written at

**What was wrong.** The script judged a request at the moment the request arrived, and a bucket was one number, so a request that reached the script after another one stamped later was judged at an earlier moment than that one: refused with the bucket's last token still free and told too short a wait, or, at an empty bucket, given part of a token back, or a whole one (the revision of 2026-12-01). This is what that revision left, under "What is done for now, and what is left": the fix, the script's, with the plain buckets it is held to.

**The rule:**

- **A bucket stores two numbers:** the moment it will be full again, as before, and the moment it was last written at, which is the moment the request that wrote it was judged at. They are one value, `"<full again> <written at>"`, each written with `string.format('%d')`.
- **A request is judged at each bucket of its call by itself:** at its own moment, or at the moment that bucket was last written at, when that is later than the request's own by no more than `LATE_AT_MOST`, a minute. So a request up to a minute behind takes no token at an earlier moment than the one before it. The bound is a constant in `actio.core.rate_limit`, which `RateLimiter.spend` passes to the script: the script holds no number of its own, and the tests import the constant.
- **A request stamped before the bucket's moment by more than the bound is judged at its own moment,** as before. Then the stored moments are taken for another clock's: a caller's clock ran ahead, or the request was more than a minute on its way. So "one process with a wrong clock can't close a bucket for long", above, holds as it did, and its test passes unchanged.
- **Everything else is as before, with the moment judged at in the place of the request's own:** a stored moment that is past is a full bucket; one further from the moment judged at than an empty bucket's is taken for empty, and that is stored even when the attempt is refused, with the moment judged at as its second number; the wait is counted from the moment judged at; several buckets are charged all or nothing; and a refusal writes nothing else. The key expires at the first moment it holds, counted from the moment judged at.
- **A value written before, one number, is read as it is:** it says no moment it was written at, so the request is judged at its own, and the first write gives the bucket both numbers. Nothing is migrated or deleted.
- **The plain buckets the script is held to** (`TokenBuckets` in `apps/api/tests/test_rate_limit.py`) judge by the same rule, and the property test plays them and the script stamps that go back as well as forward, by a few milliseconds and on both sides of the bound, and requires the same answer at every step.

**Why a constant, and why a minute.** How far out of order requests reach the script is made of how long they take to get there, which has nothing to do with a limit's pace: between a request's stamp and its limiter, its key is read from the database, and committed. A minute is over twenty-five times the 2.1 s seen with 600 requests at once from one key (Measured, below), and twice the 30 s a request waits at the most for a database connection: the pool's `timeout` in SQLAlchemy 2.1.8, 30 s, which `create_engine` in `actio.core.database` leaves as it is.

**Options weighed and not taken:**

1. **Valkey's own clock in the script** (`TIME`), in the place of the caller's.
    - Pro: one clock for every request, whatever order they come in.
    - Con: the decision's "time is an argument" goes, and with it the tests that move time by hand and the plain buckets the script is held to. And that clock can step back too.
2. **The clock read again where the limiter is asked.**
    - Pro: a shorter time between a request's stamp and its call of the script.
    - Con: two requests still reach the script in either order. And "nothing below `actio.api` reads the clock, one moment for a request" goes.
3. **A bound of the limit's own interval or period.**
    - Con: for a limit of one a day the bound would be a day, and a clock that ran ahead by less than that would hold the bucket to its time for as long.

**What it costs:**

- **the value's form changes.** An old value is read as it is, but the script before this one reads a new value as no number, a full bucket. So a roll back to the version before lets each bucket be full once, and two versions running at once let a bucket be full each time the older one reads what the newer one wrote. The decision takes a Valkey that lost its data so already;
- **a caller whose clock runs ahead of the others' by up to a minute, or a clock that is set back by up to a minute, holds a bucket to the later time for that long:** no token comes back meanwhile, and a refusal's wait is said from the later moment, short by up to the difference. Before, the bucket was taken for that much emptier, and the wait was right;
- **a request more than a minute late at its limiter is judged as before,** at its own moment.

**The two scripts beside it are as they were:**

- **`budget.lua` has the same in its `look`:** with 26 of a bucket's 27 requests taken at one moment, a look for one more stamped with them says 0 ms to wait, and one stamped 30 ms before them says 24 ms. And with all 27 taken, an `add` stamped 3 s before them moves the bucket's moment back by 2,994 ms. Left for a step of its own: its `add` never refuses, and its plain buckets are held to another tolerance ([ADR 0030](0030-the-providers-budgets-are-counted.md));
- **`at_once.lua` counts members, in whatever order they come:** with 20 of 20 places taken, a 21st stamped 30 ms before them is refused, and passes once one is given back.

**What holds it.** In `test_rate_limit.py`, against a real Valkey: a request stamped 30 ms before 19 served takes the last of 20 tokens, and the one behind it is told the whole 3 s; with two tokens free, one stamped 3.5 s before the ones served passes; one stamped before an empty bucket's moment, by 30 ms, 3 s or 30 s, is told the wait from that moment and gives nothing back, so that no 21st passes; the bound's two sides, `LATE_AT_MOST` and a millisecond more; each bucket of a call judged at its own moment, all or nothing; a one-number value; what Valkey holds, the two numbers and the expiry from the moment judged at, with a request stamped 30 s before it; a bucket taken for empty at a refusal, under a limit loosened since, written with the moment it was judged at; and the property test. In `test_gateway_pace_api.py`, through the route, a request with the test's clock moved back 30 ms takes the last token, and the next is the 429 with the whole 20 s. The tests that read what Valkey holds of a key's pace, there and in `test_gateway_at_once_api.py`, read the two numbers. And the end-to-end test of a key's number asks its twenty at once ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md), revision of this day).

**Measured,** on 2026-12-02 on the machine of the decision, between 09:23 and 09:31 UTC before the change and between 10:01 and 10:04 UTC on the tree as built:

- **the script before this one,** on a Valkey of its own, a bucket of 20 with a token every 3 s: 19 served, then one stamped 30 ms before the first of them was refused and told 30 ms, and the request behind it took the token; with 18 served and two tokens free, one stamped 3.5 s before them was refused and told 500 ms; with 20 served, one stamped 3 s before them was refused and moved the bucket's moment back by 3 s, so that the next, stamped with them, passed, a 21st; and one stamped 30 ms before them gave 30 ms back: the next was told 2,970 ms;
- **the same cases by this revision's rule,** in a sketch of the script with a bound of 10 s: the one stamped 30 ms before took the last token, and the request behind it was refused; with two tokens free, the one stamped 3.5 s before passed; and with 20 served, one stamped 30 ms or 3 s before them was refused and told 3,000 ms, and so was the next, stamped with them;
- **random plays of that sketch** against token buckets written the plain way with the same rule: 1,200 plays, 36,718 steps, 12,792 of them stamped back, on both sides of the bound, and 361 plays begun from one-number values that the script before this one wrote. The same answer at every step;
- **through the whole stack,** the end-to-end tests' own, with the script before this one: 300 bursts of 22 chat completions at once, each of a new key at 20 a minute, addressed by number. 294 were as they should be, 20 answered and both refusals saying 3 s; 4 had a refusal that said 1 s where 3 was right; 1 had both refusals saying 1 s; and 1 had 19 answered. Valkey's `MONITOR` of the same run: 2,561 of the 6,600 calls of the limiter carried a stamp older than one served before for the same bucket, by 2 ms at the median, 9 ms at the 99th percentile and 34 ms at the most; and a call came 53 ms after its stamp at the median, and 122 ms at the most;
- **the calls of those 300 bursts played again,** in the order `MONITOR` recorded them, by this revision's rule with a bound of a minute: 300 of 300 as they should be, 20 passed and both refusals 3 s;
- **heavier bursts, each from one new key:** 10 of 200 at once, stamps out of order by up to 619 ms and a call up to 712 ms after its stamp; 4 of 600 at once, by up to 1,640 ms and a call up to 1,769 ms after its stamp. Played again by either rule, 20 passed in each of the 14.

- **the same 300 bursts on the tree as built,** the stack's API built from it: 300 of 300 as they should be, 20 answered and both refusals saying 3 s. `MONITOR` of that run: 2,770 of the 6,600 calls carried a stamp older than one served before for the same bucket, by 39 ms at the most, and a call came up to 300 ms after its stamp;
- **the heavier bursts on the tree as built:** 10 of 200 at once and 4 of 600, 20 answered in each of the 14, with stamps out of order by up to 623 ms and 1,889 ms, and a call up to 724 ms and 2,116 ms after its stamp. Two runs of 600 before these ended in the probe, before a request reached the stack: the machine refuses connections past its listen backlog of 128, and the probe tries such a connection again since;
- **16 mistakes planted in a scratch copy,** one at a time, in the script and in what the limiter passes it: a request always judged at its own stamp; the bound without its last millisecond, a millisecond too wide, left out, passed in seconds, passed as nothing, and set to 29 s; one bucket's moment judged at reaching the next bucket of a call; the wait, the expiry, the second number, a token's write and a refusal's write of a bucket taken for empty each counted from the request's own stamp; a bucket taken for empty by that stamp; a one-number value taken for no bucket; and one number written after it. Each failed a test of `test_rate_limit.py`. The first failed the route's test and the property test too, each run alone. The property test alone also failed with the bound left out or passed in seconds and with a bucket taken for empty by the request's stamp, and passed with a bound a millisecond off either way, which the example of the bound's two sides fails. One failed nothing at first, a refusal's write with the request's own stamp: the test of a bucket taken for empty at a refusal was written for it.

**The review** found no fault in the code, and eight things beside it, all taken: the test of the expiry told the right count from the wrong one by 30 ms of real time, and now by 30 s; four sentences said of every request what holds of one up to a minute behind, here and in the two records beside this one, the script and the module; "full once" was said of two versions running at once, where it is each time the older reads the newer's value; the heavier bursts' figures were not told apart by size; the API's instructions said that every such script is tested with stamps out of order and, in the same sentence, that three aren't; a comment said half where it is a quarter; `budget.lua`'s comment likened its one number to the limiter's; and the plain buckets' description said "would" for "may".

### 2026-12-03: the budgets' script judges by the same rule

"The two scripts beside it are as they were", in the revision above, no longer holds for `budget.lua`. Its `look` and its `add` judge a call, at each bucket by itself, at the call's own moment, or at the moment that bucket was last written at when that is later by no more than a minute, by a bound its own module holds (`LATE_AT_MOST` in `actio.core.budget`, not the limiter's, imported); a bucket is two numbers, as here; and its moments are kept in microseconds ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision of 2026-12-03, with the reasons and the figures). `at_once.lua` is as it was.

### 2026-12-03: making an API key is a password attempt

The table's row of `ACTIO_LIMIT_LOGINS_PER_EMAIL` counts makings of an API key too: `POST /api/keys` asks for the account's password, and takes a token of the address's `logins-email` bucket before it checks it, as a login and a change of the password do (`limits.make_key`). No bucket and no setting of its own: making is paced at the same ten an hour by default ([ADR 0033](0033-api-keys-kept-as-their-hashes.md), revision "making a key asks for the account's password, and the password's attempts pace it").

### 2026-12-06: the script says what a call left of each bucket

The script replied one number, the wait, 0 for a call that took a token of each bucket. It replies a list now: the wait, then for each bucket of the call, in the order of its keys, the moment it judged the request at and the moment the bucket is full again as the call left it, after the take, or, when nothing was taken, as it stands, after the corrections above. What it takes, refuses and writes is as it was, and so is every value Valkey holds ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)).

- **`RateLimiter.charge`** returns the wait and a `Left` for each bucket: its size, its whole tokens left and when it is full again, worked out in Python from the two moments and the rate. **`RateLimiter.spend`** returns the wait alone, as before, from it. Every limit is charged through `charge` now, by `RateLimits._charged`: every limit but a key's pace reads its wait alone, and is answered as it was, and `spend` is asked by the limiter's own tests alone.
- **The plain buckets** (`TokenBuckets` in `apps/api/tests/test_rate_limit.py`) say the same of each bucket after each request, by their own count of the refill a bucket holds, and the property test compares it at every step, beside the wait.
- **A key's pace** hands what its take left on to the gateway, which says it in the headers of its answers.

**Tests:** in `apps/api/tests/test_rate_limit.py`, the examples of what a call says it left, named in ADR 0048, and the property test.

### 2026-12-24: behind another proxy, a client is counted under the address that proxy wrote

"**Behind another proxy or a CDN**", above, was left to whoever puts one there, as a change to two files. But the stack listens on 127.0.0.1 without TLS, so every public installation has one, a tunnel or a web server, and all its visitors were one address: with the `3/day` suggested for a public demo, three new guests, then one every eight hours, for everybody together. `trusted_proxies` alone, half of that change, was worse: Caddy then hands on the list it was sent, whose first address is the visitor's to choose.

**It is one setting now,** `ACTIO_TRUSTED_PROXIES` in `.env`, which Caddy alone is given, empty by default. Two things in the Caddyfile go with it:

- `trusted_proxies_strict`: the header is read from its end, and the first address there that is no trusted proxy's is the client's;
- `header_up X-Forwarded-For {client_ip}`: the API is told that one address, and never a list. So `ACTIO_FORWARDED_ALLOW_IPS` stays `*`, and names no proxy.

What the API is told, asked from outside Caddy's container, on the pinned 2.11.9:

| `X-Forwarded-For` as Caddy got it | Empty, the default | `private_ranges` |
|---|---|---|
| none, or `junk` | the connection's address | the connection's address |
| `203.0.113.7` | the connection's address | `203.0.113.7` |
| `6.6.6.6, 203.0.113.7`: a visitor's lie, then what the proxy added | the connection's address | `203.0.113.7` |
| `6.6.6.6, 203.0.113.7, 10.1.1.1`: two proxies | the connection's address | `203.0.113.7` |
| `6.6.6.6, 192.168.1.5`: a visitor on a private network | the connection's address | `6.6.6.6` |

**Why `private_ranges`:** Caddy's port is published on 127.0.0.1 alone, so a proxy that reaches it is on the same machine, and from inside the container that is the gateway of a Docker network, an address nobody knows beforehand. A range such as `172.16.0.0/12` works as well, and so do several, with a space between. With a word that is no address Caddy doesn't start, and its log says "invalid IP address".

**What is left:**

- the proxy in front has to write or append the visitor's address itself, and Actio can't tell whether it does: "Configuration" in [Getting started](../getting-started.md#configuration) says how to check it;
- behind a proxy that appends to the header in the place of writing it, a visitor whom that proxy sees at a private address can choose the address they are counted under, as the table's last row says: an address in a trusted range is taken for one more proxy. So the guide has the outermost proxy write it.

**Tests:** `deploy/tests/test_proxy.py` holds the table but for its last row, and `deploy/tests/test_compose_policy.py` that the lines stay together.

### 2026-12-27: the setting was seen behind a quick tunnel of Cloudflare's

What the revision above says of the setting was asked through a real proxy on 2026-12-26: a quick tunnel, `cloudflared` 2026.11.2, in front of a stack with `ACTIO_TRUSTED_PROXIES=private_ranges`. The visitor was the machine the stack ran on, asking through the tunnel's public name: its public address is the one Cloudflare's own trace page, `/cdn-cgi/trace`, named for it.

- **The API was told the visitor's own public address,** for a plain request and for requests that claimed another in `X-Forwarded-For`: `6.6.6.6`, `10.9.8.7`, and `6.6.6.6, 7.7.7.7`. Cloudflare appends the address it saw the visitor at, and the proxy takes the last. So behind such a tunnel `private_ranges` is all that the setting needs.
- **A new quick tunnel's name took about half a minute to exist.** It didn't resolve at the machine's own resolver within a minute, and at 1.1.1.1 only 32 s after the start: a resolver that is asked for it before it exists remembers it as missing.

"Configuration" in [Getting started](../getting-started.md#configuration) says both. Only a quick tunnel was tried.
