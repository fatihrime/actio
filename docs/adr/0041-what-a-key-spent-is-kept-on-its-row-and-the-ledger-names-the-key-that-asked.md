# 0041. What a key spent is kept on its row, and the ledger names the key that asked

- **Status:** accepted
- **Date:** 2026-11-29

## Context

An account on a plan that allows keys may have ten of them, each in another program ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)). A chat completion of the developer gateway's is recorded in the usage ledger alone, and its row names the account ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)): nothing says which key asked, and nothing says what a key has cost. ADR 0035 left it so by name, under "What it leaves": "no record of which key asked: the ledger's row names the account, and a request that failed leaves nothing". So did ADR 0033: "nothing is kept of a revoked key, nor of what a key was used for beyond when it was last used". An owner whose programs spent the account's allowance can't tell which of them did, and the log doesn't say which key a request was asked with.

What the choice had to fit:

- **The ledger only takes new rows:** a trigger refuses UPDATE, DELETE and TRUNCATE ([ADR 0020](0020-usage-limits-on-turns.md)). A row is never deleted, and outlives its request's key and its account.
- **Revoking a key deletes its row** (ADR 0033): whatever is kept on it goes with it.
- **The page reads an account's keys whenever its window is returned to** (ADR 0033, revision "an account's keys in its place on the page"): what a read of the list costs is paid that often.
- **Two requests of one key can be recorded at once,** in one process or in two.
- **`actio.identity` and `actio.usage` don't import each other:** the reservation and the key meet in `actio.chat.relay`, which may import both.
- **One person maintains it:** no new dependency, and no new setting.

## Options considered

**Where which key asked is written** (decision 1):

1. **A column of the ledger.** Chosen.
    - Pro: the row that holds what a request cost says whose key asked it, written by the statement that writes the row already. The worker's jobs that catch the counters up and compare them with the ledger read named columns, and are as they were.
    - Con: a migration, and the rows written before it name no key.
2. **A table of requests,** a row for each chat completion, which ADR 0035 weighed.
    - Con: a second record of what the ledger holds already: who, which model, when, what it cost.
    - Con: a place that could keep the messages and the answer, which nothing needs.
3. **The log alone.**
    - Pro: no migration.
    - Con: a log is rotated and read by a person; no sum is had from it at a request's speed. A line is decided too, beside the column, for what only the log can say (decision 8).

**Whether the log says which key asked too** (decision 8):

1. **A line for each request, at `info`,** once the request is past its key's own limits. Chosen.
    - Pro: a request that fails leaves no row of the ledger, and the line names its key all the same.
    - Con: the API's process, as the containers ran it (`--role api`), kept uvicorn's own log, which drops a record of Actio's below a warning: the line would have been written under `make dev` alone. So the API's role was given the log the `all` role has, first and by itself ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md), revision "the API's own records are written in either role"). The first build of this decision hadn't seen it ("Measured").
2. **The same line, as a warning,** which the API's log wrote already.
    - Con: a warning for every request that is in order, in a log whose warnings each say that something went otherwise than it was asked.
3. **No line.**
    - Con: a request that fails names its key nowhere.

**What the column holds** (decision 1):

1. **The key's id alone.** Chosen.
    - Pro: it names the key for as long as the key is there, and holds nothing a person wrote.
    - Con: once the key is revoked, it names an id nobody has.
2. **The id, with the key's name and prefix.**
    - Pro: a row would still say which key it was after revoking.
    - Con: words a person wrote, in rows that are never deleted, and that outlive the key and its account. A prefix is the first part of the key.

**How what a key spent is said** (decisions 3 to 5):

1. **Summed from the ledger at each read.**
    - Pro: nothing more is kept, and the sum is always the ledger's.
    - Con: a read costs more with every request a key ever made, at a tenth of a millisecond a thousand rows at the best, and 63 MB of index for 1,110,000 rows ("Measured"). The page reads the list at every return to its window.
2. **A running sum on the key's row, written with the ledger's row, in one transaction.** Chosen.
    - Pro: a read is the key's row, which is read already. The transaction that writes the ledger's row takes one statement more, about half a millisecond ("Measured"). A turn's own row keeps what it cost the same way (`turns.credits`).
    - Con: a second place for one number, kept equal by the transaction. Two requests of one key recorded at once take turns at the key's row, each from its statement to the commit that follows it.
3. **A counter in Valkey.**
    - Con: Valkey keeps nothing on disk, and can be lost (ADR 0020): a counter would need a rebuild of its own, from the ledger.

**Whether a refusal counts** (decision 10):

1. **No.** Chosen.
    - Pro: the sums are the ledger's, which has no row of a refusal, or of a request whose model failed: both cost nothing.
    - Con: a key that is refused at every request says it spent nothing.
2. **A count of refusals beside them.**
    - Con: a write for every refusal, which a program can bring about at will, as fast as it asks. What is refused, and how often, is for the metrics that come later.

## Decision

**The ledger's row of a chat completion names the API key that asked, by its id; a turn's names none. Each key's own row says what its requests have cost, in credits and in requests counted, added in the database in the transaction that writes each request's row, and the three answers that say a key say it as `spent`. The log says which key a request was asked with, once it is past its key's own limits.**

**1. The ledger's row names the key: `usage_ledger.key_id`.** A `uuid`, empty for a turn, which a session asked. No foreign key, as `user_id` has none and for the same reason: revoking deletes a key's row, and the ledger's rows stay, naming an id that then belongs to no key. No index: nothing reads the ledger by its key. The id alone, never the key's name or prefix.

**2. The key reaches the row with the reservation.** `UsageLimits.reserve` takes `key_id: uuid.UUID | None`, by keyword and without a default, so that no caller leaves it out without a type error; `Reserved` keeps it, without a default either; `record` passes `reserved.key_id` on to `ledger.add`, which takes it the same way. A turn's start passes `None`, the gateway's the key's id (`KeyHolder.key_id`). `record`'s signature, `relay.relay`'s and `answering`'s are as they were: one value names the key for the ledger's row and for the sum.

**3. A key's row says what the key has spent: `api_keys.spent_credits` and `api_keys.spent_requests`.** `spent_credits` a `bigint`, as the ledger's `credits`, and `spent_requests` an `integer`, both `NOT NULL` with a server default of 0, so that the keys there are get it. `keys.make` sets both to 0 itself. Either would do for a new key by itself: with the table's model stating the default, an INSERT that sets neither leaves both columns out, and reads back what the database filled in ("Measured").

**4. The sum is added in the database, by one function: `keys.spent(db, *, key_id, credits)`** in `actio.identity.keys`. One statement, which adds to the columns themselves:

```sql
UPDATE api_keys
SET spent_credits = spent_credits + :credits, spent_requests = spent_requests + 1
WHERE id = :key_id
```

Never a row read and written back: two requests of one key recorded at once each add theirs, the second waiting for the first's lock on the row, and then adding to what it committed. A key whose row is gone, revoked while its request was under way, changes nothing and raises nothing. It never commits.

**5. It is written in the transaction that writes the ledger's row: `relay._record`.** After `usage.record` and before that session's commit, when the reservation names a key. So the ledger's row and the sum are committed together, or neither is: a failure of either is the error line by the request's id, the hold given back, and `relay.NotRecordedError`, a whole answer's 503 in the words of usage that can't be counted, or a stream's last event. A request that used nothing writes neither. Nothing else adds to a key's sums, and nothing else writes a ledger's row that names a key. A turn's record (`answering._record`) is as it was.

**6. `KeyHolder` says the sums as `keys.recognize` read them** (`spent_credits`, `spent_requests`), from the statement that reads the key with its account: no query more.

**7. The API says them as `spent`:** a new `KeySpent`, with `credits` and `requests`, and `KeyOut.spent`, so `NewKey`, the answer of `POST /api/keys`, and `KeyInUse`, the answer of `GET /api/key`, have it too. `GET /api/keys` says each key's from its row, `GET /api/key` the key's own from its holder, and a key just made says zeros:

```json
{"id": "…", "name": "Nightly export", "prefix": "act_…",
 "created_at": "2026-11-29T09:30:00Z", "last_used_at": "2026-11-29T10:12:00Z",
 "spent": {"credits": 9, "requests": 2}}
```

The descriptions say what a reader of the API can't see otherwise:

- **the sum never starts over.** `credits` is in credits as the usage limits count them, what each of the key's requests cost, added up, while `GET /api/usage` says what the account has used in its session and its week, by its own chats and all of its keys together: after a window has started over, a key says more than the account's usage does;
- **`requests` is how many are in the sum:** one that was refused, or whose model failed, cost nothing and isn't among them, and one that a model answered for nothing is;
- **where the sum begins:** with the key's first request, or, for a key made before these sums were kept, where they began.

**8. One line in the log says which key a request was asked with,** at `info`, in `create_chat_completion` right after the request has taken its place among its key's chat completions under way:

```text
request <id>: asked with the API key <the key's id>, of account <the account's id>, for model <the name asked>
```

Ids and the model's name alone: never the key's name, which a person wrote, nor its prefix, which is part of the key. So every later line of a request's has one before it that names its key, a request that fails and leaves no row among them. A request refused for its key's pace or its number under way still says nothing at all ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md), [ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). The API's process writes the line in the containers too, since its role has the log that takes Actio's own records from the settings' level (ADR 0024, revision "the API's own records are written in either role").

**9. One migration, 0017:** the three columns and the two defaults. Going back drops them, and with them which key asked each request, and what every key has spent.

**10. A refusal and a failure count for nothing.** They cost nothing and leave no row, so they add nothing to a key's sums: `spent_requests` is the number of the ledger's rows that name the key, and `spent_credits` the sum of their credits. That is the rule, and the tests hold it.

**Tests:**

- **the rule** (`apps/api/tests/test_keys.py`): what a request cost added to its key alone, never to another key of the account or another account's, a request of no credits among them; nothing added when the caller's transaction is rolled back; a key whose row is gone, with nothing raised and no row made; two at once, the first added and not committed, the second's add waiting for the row until Postgres says so (`pg_locks`), then both committed and both in the row; and a key recognized with its sums, read from its row;
- **the routes** (`apps/api/tests/test_keys_api.py`): a key just made says zeros in the answer of `POST /api/keys` and in the list; each key's sums in the list and at `GET /api/key`, which says the key's own and never another's, another account's key among them; and the members' descriptions;
- **the gateway** (`apps/api/tests/test_gateway_api.py`): each row of a chat completion naming its key, of two keys of one account, a whole answer and a streamed one; a key's sums the credits of its rows and their number, by a provider's count, with some of it from the cache, and by guess for a program that hung up after some words, at prices under which tokens never pass for credits, from the database and through `GET /api/keys`; another key of the account, another account's, and the account's own turn adding to none; a model that answers for nothing, one request more and no credit; a model that failed, a call required and not made, and each refusal on the way, from the body's form to a usage limit reached, after an answered request whose row and sums they leave as they were; a shutdown; the sums that can't be written, which leave no row, give the hold back and answer the 503; a row that can't be written, which leaves the sums as they were; a row the database refuses once the sums are written, a row being there under the request's id already, which takes them back with it; a key revoked while its request is under way, its row naming it, nothing raised or said, and no row of keys made; and the log's line, of a request answered, of one whose model failed and of one refused once it had its place, no model being ready: first of the request's lines, at `info`, without the key's name, its prefix or the key. That a request refused for its pace or its number says nothing is the pace's and the number's tests' (`test_gateway_pace_api.py`, `test_gateway_at_once_api.py`), and that the API's process writes a line at `info` the command line's (`test_cli.py`, ADR 0024);
- **a turn** (`apps/api/tests/test_usage_api.py`): its row names no key;
- **the worker's jobs** (`apps/api/tests/test_usage_drift.py`): every other answer of the tests of what the counters missed, and of the comparison with the ledger, names a key, and the rest none;
- **the migration** (`apps/api/tests/test_schema.py`): from 0016 with a key and a row of the ledger, the key with zeros after 0017 and the row with no key, the ledger still refusing an UPDATE and a DELETE, and back to 0016 and forward again;
- **the description** (`apps/api/tests/test_api_description.py`): `spent` in the three answers, required, with both of its members described;
- **end to end** (`apps/web/e2e/gateway.spec.ts`): two keys of a new account; the first asks `standard` once and `local` once; the account's list says 9 credits in 2 requests for it and nothing for the other, its usage 9, and `GET /api/key` with the first key the same 9 and 2.

## Measured

### Before the build, on 2026-11-29

A throwaway on a Postgres of the pinned image (17.11), through Docker Desktop's forwarded port, with the ledger as migration 0007 makes it, its triggers too, and 1,000,000 rows of 10,000 other accounts in it:

- **The column:** `ALTER TABLE usage_ledger ADD COLUMN key_id uuid` took 4.6 ms on that ledger, and an UPDATE of the new column was refused as before: "usage_ledger only takes new rows: UPDATE is refused".
- **Summed from the ledger at each read,** `sum(credits), count(*) … WHERE user_id = … AND key_id = ANY(…) GROUP BY key_id`, for an account's ten keys, median of 21:

    | Index | 1,000 rows a key | 10,000 | 100,000 |
    |---|---|---|---|
    | none new (the account's rows, by the index there is) | 4.3 ms | 47.8 ms | 613 ms |
    | `(user_id, key_id)`, of the rows that name a key | 2.5 ms | 15.0 ms | 197 ms |
    | the same, `INCLUDE (credits)`, read from the index alone | 2.0 ms | 10.5 ms | 94.6 ms |

    The last index took 63 MB for 1,110,000 rows that name a key. So the cost of a read grows with every request a key ever made, at a tenth of a millisecond a thousand rows at the best, and the page reads the list at every return to its window.

- **A running sum on the key's row,** one more statement in the transaction that writes the ledger's row and its note, `UPDATE api_keys SET spent_credits = spent_credits + …, spent_requests = spent_requests + 1 WHERE id = …`: 2,000 transactions each way, taking turns in blocks of 200, median 1.61 ms without it and 2.04 ms with it; four connections at once on one key, 500 each, 1.77 ms and 2.51 ms. After them the key's row said exactly 2,000 requests and 2,000 times the credits. A key with no row: the UPDATE changed nothing, the transaction committed, and the ledger's row named the key.

### After the build, the same day

- **The log's line, as first built.** It was at `info`, on the belief that the API logs at `info`, as its settings say. uvicorn 0.54.0, given the log as `actio --role api` then had it set up, wrote a record of Actio's at `info` nowhere, and a warning as its bare text: the line would have been written under `make dev` alone. Its test passed all the same, hearing the log through the test runner's own set-up. The API's role was given the `all` role's log first, by itself (ADR 0024, revision "the API's own records are written in either role"), and the line is written in the containers (below).
- **A new key's zeros.** In an async session of SQLAlchemy 2.1.8 over psycopg, on a table of its own: with the table's model stating the default, an INSERT that set no value left the column out and read it back (`INSERT … RETURNING`), and the new object said 0 with nothing awaited; with the model stating none, the INSERT sent the column as empty, and the database refused the row. In the tree: with `keys.make` leaving the sums out, a key just made still said its zeros, and so it did with the model stating no default for one of them while `make` set both. With both taken out, the test of a key made fails.
- **On the stack as people get it,** about 18:38 UTC: `make up`, the shipped files, the local model (`qwen3.5:4b-q4_K_M`), an account made up for it and put on `dev`:
    - the database had gone to migration 0017 an hour before, at the first build, with 705 rows in its ledger, none of which names a key;
    - two keys were made, and each said nothing spent in the answer that made it and in the list;
    - with the first key, a whole answer, 19 tokens read and 20 written, 25 credits; a streamed one, 16 and 2, 6 credits; and a long one that the program hung up on after 3 seconds, counted by guess, 131 credits. The list said 25 credits in 1 request, then 31 in 2, then 162 in 3, and nothing for the second key each time;
    - three requests that were refused, for a model nobody offers, for a body without its messages and for `n` of 2, left the sums as they were;
    - `GET /api/key` said 162 and 3 with the first key and nothing with the second, and the session's usage had grown by 162;
    - a turn the account then asked in the chat cost 21 credits, in a row that names no key, and left both keys' sums as they were;
    - the ledger had four rows since the look began: three naming the first key, of 162 credits together, and the turn's, naming none. None was left noted as not counted, and the keys' rows said 162 and 3, and 0 and 0;
    - the API's log over that time, 27 lines, said which key asked three times, each with the first key's id and the account's: once for each request that got past its key's limits, the one hung up on among them, and not for the three refused. It held neither a key, a key's prefix nor a key's name;
    - with both keys revoked, no row of either was left, and the ledger's three rows still named the first;
    - after the first build's look, which left three such rows too, the worker compared the usage counters with the ledger at five past the hour, those rows among what it read, and found nothing apart.
- **On the end-to-end stack:** `make e2e`, 108 tests.
- **Planted mistakes,** in a scratch copy, one at a time, each run against the tests that should notice it:
    - on the first build, 42: in which key a row names, the reservation's, the gateway's and a turn's; in where and what the relay adds; in the rule's statement; in what is read with a key and said by the three answers; in the log's line; in the migration and the tables. Thirty-eight failed a test. Two that failed nothing were gaps: **the key's sum committed in a transaction of its own, before the row's,** which no test saw, since the one test of a row that can't be written raised before the sum's statement ran; and the log's line said only once the credits were held, which its test didn't tell from the place decided. The first got a test, of a row the database itself refuses; the second, a third request in the line's test, one that is refused once it has its place. The other two were the new key's zeros, above;
    - on the final tree, 49: those 42, and with them the description saying a key's credits are part of the account's usage, the new key's two guards taken out together, and five in the API role's log (ADR 0024). Forty-seven fail a test, the two gaps of the first build among them. The two that fail nothing are those two guards, each alone;
    - on a stack built from the copy, four, against the end-to-end test: the list saying every key spent nothing, the relay never adding, `GET /api/key` saying nothing spent, and the gateway reserving for no key. Each fails it; with nothing planted, it passes.
- **The review** found three faults and four smaller things. The log's line was never written by the API's process as the containers ran it: the API's role was given its log, as above, and a second read of that part found the change to do what it says. The description of `credits` said it was part of what `GET /api/usage` says the account used, which is by window and starts over: it now says the sum never does. And no test saw the sum committed apart from its row: the test above, which the planting had shown missing too. Of the smaller: the descriptions now say where a sum begins for a key older than the sums; `AGENTS.md` says that a request's cost is added to its key; ADR 0033's revision says what is kept of a revoked key, its id in the ledger's rows; and the index's 63 MB is said for the 1,110,000 rows it was measured on.

## Consequences

- **Easier:**
    - an owner reads in the account's list what each key has spent, and a program reads its own at `GET /api/key`;
    - the ledger's row of a request says which key asked, for as long as the ledger is kept;
    - the log says which key every request past its key's limits was asked with, a request that fails among them;
    - a read of the list costs what it did: the sums are on the rows it reads.
- **Harder:**
    - **one number in two places,** the ledger's rows and the key's sums, kept equal by one transaction: a change that writes a ledger's row naming a key, or adds to a key's sums, anywhere but `relay._record`, would set them apart;
    - **a key's row is written at each of its requests,** and held from that statement to the commit that follows it: two of one key recorded at once take turns there.
- **What it leaves:**
    - **a revoked key's sums go with its row,** and the ledger's rows that name it then name an id nobody has: what stays of a revoked key is the next step's;
    - **the page says nothing of it yet:** the account's place lists its keys as before;
    - **rows written before migration 0017 name no key,** and nothing fills them in, since the ledger refuses a changed row: a key older than this decision says what it has spent since;
    - **no sum by day or by model,** nor an account's sum over its keys: what `GET /api/usage` says is the account's, by window;
    - **nothing compares a key's sums with the ledger,** as the worker compares the counters: both are written in one transaction;
    - **a refusal is counted nowhere,** and says nothing in the log: the metrics that come later;
    - **a request that failed is in the log alone,** by the line that names its key and the line that says how it failed, for as long as the log is kept.
- **How to reverse it:** take out `keys.spent` and its call in `relay._record`, `spent_credits` and `spent_requests` on `ApiKey` and `KeyHolder`, `KeySpent` and `KeyOut.spent` in `actio.api.keys`, `key_id` on `UsageEntry`, `Reserved`, `reserve` and `ledger.add` with the turn's and the gateway's `key_id=`, and the log's line in `create_chat_completion`; the tests named above, the fake API's `spent` and the end-to-end test; then `make openapi`, and a migration that drops the three columns, which loses which key asked each request and what every key has spent.

## Revisions

### 2026-11-29: a revoked key's row is kept

"A key whose row is gone, revoked while its request was under way, changes nothing and raises nothing", in decision 4, and "a revoked key's sums go with its row", under "What it leaves", no longer hold: revoking keeps the key's row, without its hash ([ADR 0042](0042-a-revoked-keys-row-is-kept-without-its-hash.md)). A request under way when its key is revoked adds what it cost to that row, as to any key's, and `GET /api/keys` says it under `revoked`. An id that no row has, as a key revoked before migration 0018 left, still changes nothing in `keys.spent`, and raises nothing.

The same goes for three more places of this record:

- **decision 1's reason for no foreign key,** "revoking deletes a key's row, and the ledger's rows stay, naming an id that then belongs to no key": the ledger's `key_id` still has none, for the reason `user_id` has none, that the ledger's rows outlive what they name: a key revoked before migration 0018, whose row is gone, and a key's row, which goes with its account;
- **the second half of the line under "What it leaves",** "and the ledger's rows that name it then name an id nobody has": true now only of a key revoked before migration 0018;
- **two entries of the tests' list,** which that step replaced: the rule's "a key whose row is gone, with nothing raised and no row made" is now an id that no row has, changing nothing and raising nothing, beside a revoked key's row taking what its request cost (`apps/api/tests/test_keys.py`); and the gateway's "… and no row of keys made" is now the revoked key's row having the request's credits and one request, and the list saying so under `revoked` (`apps/api/tests/test_gateway_api.py`).

### 2026-11-30: the page says what each key spent

"The page says nothing of it yet: the account's place lists its keys as before", under "What it leaves", no longer holds. Each key's row in the account's place says what the key has spent, as its last line, "Spent 9 credits in 2 answered requests", from `spent` as the API says it, and so does each row of the keys the account revoked ([ADR 0033](0033-api-keys-kept-as-their-hashes.md), revision "the page says what each key spent, and lists the revoked keys"). The API didn't change.

### 2026-11-30: a failure its sender can bring about is counted

Decision 10, "a refusal and a failure count for nothing", and decision 7's "one that was refused, or whose model failed, cost nothing and isn't among them", no longer hold for two failures, the ones whoever sends the request can bring about: a call of a tool required and not made, and an answer its model's server refused for its use of tools ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "an answer its sender can make fail is counted"). Such a request that wrote something has its row of the ledger, which names its key, and adds its credits and one request to that key's sums, in the same transaction, as an answered one does. So `spent_requests` is still the number of the key's rows, and `spent_credits` the sum of their credits: what changed is which requests have a row. A refusal, and every other failure, still cost nothing and leave none.

### 2026-12-03: a call by a model that was offered no tools is counted

The two failures of the revision above are three: a call of a tool by a model that was offered none is counted for what its model wrote too, by guess, and has its row, which adds its credits and one request to its key's sums ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "at the gateway too, a call by a model that was offered no tools is counted"). The API's description of `spent.requests` says so. A refusal, and every other failure, still cost nothing and leave none.

### 2026-12-06: a refusal is counted, by its limit, at `/metrics`

"A refusal is counted nowhere, and says nothing in the log: the metrics that come later", under "What it leaves", and "What is refused, and how often, is for the metrics that come later", against the second option on whether a refusal counts, no longer hold for what is refused and how often: every refusal, a 429, is counted in the API's process, by its route and the limit that refused it, and `GET /metrics`, at the API's own port, says it to whoever runs the installation ([ADR 0051](0051-the-api-counts-what-it-answers-and-says-it-at-metrics.md)). Decision 10 is as it was: a refusal adds nothing to a key's sums and writes no row. It still says nothing in the log, and which key, or account, was refused is said nowhere.
