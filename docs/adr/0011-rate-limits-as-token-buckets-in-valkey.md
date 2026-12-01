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
