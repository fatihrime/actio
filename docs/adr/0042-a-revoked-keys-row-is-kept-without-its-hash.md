# 0042. A revoked key's row is kept, without its hash

- **Status:** accepted
- **Date:** 2026-11-29

## Context

Revoking an API key deletes its row. [ADR 0033](0033-api-keys-kept-as-their-hashes.md) chose it, under "What revoking is": the row deleted, because "nothing more is asked at each use, and a revoked key is answered as a key that never was", with the con "nothing is kept of it"; the row marked was the other option, which "the list could say which keys there were, and when each was revoked", and against which "every use has one more thing to check, which a mistake could leave out, and the rows only grow".

[ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md) then put on the key's row what its chat completions have spent, and had each one's row of the usage ledger name the key by its id. It left by name, under "What it leaves": "a revoked key's sums go with its row, and the ledger's rows that name it then name an id nobody has: what stays of a revoked key is the next step's". So what a key spent is gone the moment it is revoked: an owner who revokes the key of a program that misbehaved can't tell what it cost, and the ledger names an id that no row says anything of.

The deletion also has a moment in which it fails a request: a revoking that lands between `keys.recognize`'s read of a key's row and its write of `last_used_at` is a 500 ("Measured").

What the choice had to fit:

- **A key is found by its hash, in one statement,** and a use asks nothing more of it (ADR 0033).
- **The page reads the account's list whenever its window is returned to** (ADR 0033, revision "an account's keys in its place on the page"), and of its answer `keys` and `at_most` alone (`components/account/api-keys.tsx`): what a read of the list costs is paid that often, and what the page reads has to go on meaning what it means.
- **A request under way when its key is revoked is recorded when it ends,** and adds what it cost to its key's sums, in the transaction that writes its row of the ledger (ADR 0041).
- **A key's row goes with its account** (`ON DELETE CASCADE`). No route deletes an account: only guests' rows are deleted, and a guest holds no key.
- **One person maintains it:** no new dependency, and no new setting.

## Options considered

**Which rows stay** (decision 1):

1. **Every revoked key's.** Chosen.
    - Pro: one way through revoking. No code deletes a row of `api_keys`, so the write of `last_used_at` always finds its row, and what a request under way costs is always added to its key.
    - Pro: a key that was made and revoked unused is still a key there was, and the list says it.
    - Con: the rows only grow, by one for each key ever made.
2. **Only a key's that was ever used, the rest deleted.**
    - Pro: fewer rows, in the table and in the list.
    - Con: two ways through one rule, with a lock between them: whether the key was used is read, and a request may use it meanwhile.
    - Con: the deletion that is a 500 today stays, for a key revoked as its first request reads it.
3. **None, with what the key spent copied somewhere else when it is revoked.**
    - Con: a second place for a key's name and sums, which a request under way when the key is revoked would have to find.

**How a revoked key is kept from being recognized** (decisions 2 and 3):

1. **Its hash emptied, with a check constraint.** Chosen.
    - Pro: recognizing stays exactly as it is: a key is found by its hash, and a revoked one has none. Nothing more is asked at a use, there is no condition a later change could leave out, and a copy of the table holds nothing a revoked key could be recognized by.
    - Con: the check constraint is held by its migration and by a test against the migrated database alone: Alembic compares none ("Measured").
2. **The hash kept, and `revoked_at IS NULL` asked in `recognize`.**
    - Con: ADR 0033's own objection to marking a row: every use has one more thing to check, which a mistake could leave out.

**Where the list says them** (decision 7):

1. **A member of the answer of `GET /api/keys`, apart from `keys`.** Chosen.
    - Pro: whatever reads `keys` and `at_most` goes on working, the page among them, and the page reads one answer.
2. **Among `keys`, each with a mark.**
    - Con: every reader of `keys` would have to learn to leave them out, and a key's count against `at_most` would be wrong until it did.
3. **A route of its own.**
    - Con: a second read at every return to the page's window.

**How many** (decision 6):

1. **The newest 50, and whether there are more.** Chosen.
    - Pro: an answer of a bounded size, from the one statement that reads the whole list, whose part of the revoked asks for one row more than it lists.
    - Con: a key revoked before the newest 50 is kept, and can't be read.
2. **All of them.**
    - Con: an answer that grows with every key the account ever revoked.
3. **A count of all of them beside the 50.**
    - Con: the count grows with them, whatever the index ("Measured").

**An index for them** (decision 9):

1. **None.** Chosen.
    - Pro: with the index there is, the list's two parts, as they were timed before the build, each a statement of its own, took 1.4 ms for an account with 1,000 revoked keys and 4.6 ms with 10,000, where they took 0.8 ms with none, and making a key counts what it counts in 0.4 ms up to 1,000 ("Measured"). An account gets a row more only by making a key and revoking it.
    - Con: an account with 100,000 revoked keys read its list in about 30 ms so, and makes a key after a count of about 10 ms.
2. **Two partial indexes:** `(user_id, revoked_at DESC, id DESC) WHERE revoked_at IS NOT NULL` and `(user_id) WHERE revoked_at IS NULL`.
    - Pro: every read but a count of the revoked stayed under 0.8 ms up to 100,000 revoked keys of one account.
    - Con: two indexes more to keep up at every key made and revoked, for a number of revoked keys an account reaches only by making and revoking keys tens of thousands of times.

## Decision

**Revoking a key keeps its row, dated and without its hash, by one statement. A key is found by its hash alone, so a revoked one is found by nobody, and the database holds the two together by a check constraint. The keys that count against the plan's number, and that `keys` lists, are those not revoked; `GET /api/keys` lists the revoked ones apart, the one revoked last first, 50 at the most, and says whether there are more. No code deletes a row of `api_keys`.**

**1. Every revoked key's row is kept,** one that was never used too. A key's row goes with its account alone, as the ledger's rows don't: so the words its account wrote, its `name`, and its `prefix` stay on it.

**2. A revoked key is a row with `revoked_at` set and `key_hash` empty:** `ApiKey.revoked_at`, a `timestamptz`, empty until the key is revoked, and `ApiKey.key_hash`, which may be empty, unique as it was. A unique constraint holds no two empty values against each other, so an account may revoke any number of keys ("Measured"). `keys.recognize` is as it was: it finds a key by its hash, and a revoked key has none.

**3. The database holds the two together:** a check constraint on `api_keys`, `(revoked_at IS NULL) = (key_hash IS NOT NULL)`, named `hash_until_revoked` in the table's model (`ck_api_keys_hash_until_revoked`). A row is a key that can be recognized, or a revoked one that can't, whatever code writes it. Alembic doesn't compare check constraints, so it is written into the migration by hand, as migration 0015's is, and a test against the migrated database holds it.

**4. Revoking is one statement,** `keys.revoke(db, *, key_id, user_id, now) -> bool`, never a row read and written back, which never commits:

```sql
UPDATE api_keys SET revoked_at = :now, key_hash = NULL
WHERE id = :key_id AND user_id = :user_id AND revoked_at IS NULL
RETURNING id
```

Another account's key and a key revoked already change nothing, and return `False`, which the route answers with its 404, in words that say both: "You have no API key with this id, or it is revoked already." A key revoked a second time keeps the time of the first. Of two revokings of one key at once, the second waits for the first's row and then finds the key revoked: a row read and written back would find it not revoked yet, and write its own time over the first's. `DELETE /api/keys/{key_id}` (`revoke_key`) takes `Now` and passes it.

**5. The keys that count are the keys not revoked.** `keys.make` counts those against the plan's number, under the account's row as before, and the list says those apart from the revoked, oldest first (below).

**6. The whole list is read by one statement,** `keys.listed(db, user_id, *, revoked_at_most) -> Listed`, a frozen dataclass of the keys not revoked (`not_revoked`), the revoked ones (`revoked`) and whether there are more (`more_revoked`). The statement is the union of two parts, the account's keys with no `revoked_at`, and those with one, by `revoked_at` descending and then `id` descending, one more of them than are listed:

```sql
SELECT … FROM api_keys WHERE user_id = :user_id AND revoked_at IS NULL
UNION ALL
(SELECT … FROM api_keys WHERE user_id = :user_id AND revoked_at IS NOT NULL
 ORDER BY revoked_at DESC, id DESC LIMIT :revoked_at_most + 1)
```

- **One statement, so that both parts are of one moment.** Read by two in one session, as first built, a key revoked between the two was read again by the second, and the session answered it with the object it held from the first, as it was: no `revoked_at`, and its hash. The list was a 500 ("Measured", "After the build").
- **It carries `populate_existing`:** each row is as the database has it, whatever the session held from an earlier read, so that a key is in one part by its row's `revoked_at`, never in both and never in neither.
- **Each part is put in its order in the code,** since no order is promised for a union's rows: the keys not revoked by `created_at` and then `id`, oldest first, and the revoked by `revoked_at` and then `id`, both descending, the order the statement cut them by, so that two revoked at one moment have an order at every read.
- **Never a count of the revoked:** a count grows with every key the account ever revoked, whatever the index.

**7. `GET /api/keys` says them apart,** from one call of `keys.listed`. `REVOKED_LISTED = 50` in `actio.api.keys`; a new `RevokedKey(KeyOut)`, with `revoked_at`, made from a row by `RevokedKey.of`, which narrows `revoked_at` by an assertion: the list puts a row among the revoked by its `revoked_at` as the database has it, so none comes there without one; and `KeyList.revoked` and `KeyList.more_revoked`, always there: an account that revoked none, and a guest, have `[]` and `false`. `keys` lists the keys not revoked, which are the keys it listed before, so whatever reads `keys` and `at_most` goes on working:

```json
{"keys": [], "at_most": 10,
 "revoked": [{"id": "…", "name": "Nightly export", "prefix": "act_…",
              "created_at": "2026-11-29T09:30:00Z", "last_used_at": "2026-11-29T10:12:00Z",
              "spent": {"credits": 9, "requests": 2},
              "revoked_at": "2026-11-29T11:00:00Z"}],
 "more_revoked": false}
```

The descriptions say: `revoked`, the keys you revoked, the one revoked last first, 50 at the most, each with what it had spent, none of which works or can be brought back; `more_revoked`, whether you have revoked more than `revoked` lists, which are kept and aren't listed; `revoked_at`, when; and `RevokedKey` itself, that a request under way when the key was revoked is added to its `spent` once it ends. Of what `RevokedKey` takes from `KeyOut`, two descriptions were no longer true of a revoked key, and were reworded for every key: `id` was "The id to revoke it by", and is the id `DELETE /api/keys/{key_id}` revokes the key by unless it is revoked already; `last_used_at` was when a request last carried the key, and is when one last carried it while it worked, since a request that carries a revoked key writes nothing. `keys` says it lists the keys that aren't revoked, those that count against `at_most`, and the 404 of `DELETE /api/keys/{key_id}` that the key may be revoked already, in its description and in its words.

**8. A use of a key is as it was:** `keys.recognize`, `keys.spent`, `KeyHolder`, `get_key_use`, `GET /api/key` and `POST /api/keys` do what they did. A request that read its key a moment before the revoking writes `last_used_at`, and what it cost, to the row, which is there: revoking holds from the next request that reads the key. An id that no row has, as a key revoked before migration 0018 left, still changes nothing in `keys.spent`, and raises nothing.

**9. No new index** (above, and "Measured").

**10. One migration, 0018:** `revoked_at` added, `key_hash` allowed empty, and the check constraint, created by hand. Going back deletes the revoked keys' rows first (`DELETE FROM api_keys WHERE revoked_at IS NOT NULL`), which is what revoking was before, and with them what each had spent; then it drops the check, requires the hash again and drops the column.

**Tests:**

- **the rule** (`apps/api/tests/test_keys.py`): a key used and having spent something, revoked at a `now`: its row there, dated by that `now`, without its hash, and its name, prefix, `created_at`, `last_used_at` and sums as they were; another account's revoking nothing, and a second revoking returning `False` and leaving the first's time; two revokings of one key at once, the first holding the row uncommitted and the second waiting for it, by `pg_locks`, then returning `False` and leaving the first's time; a revoked key recognized as nobody with its row there, and the account's other key recognized; the database refusing a row revoked with its hash and a hash emptied without a revoking, by the constraint's name, and taking four revoked rows without a hash; a revoked key counting for nothing against the number, and a refusal counting the keys not revoked; the keys that count and the revoked listed apart, each account's its own, the keys that count by their ids, which they weren't written in the order of; a key revoked and committed by another session after the session read the list, which the session's next read lists among the revoked, with its time; the revoked listed by when each was revoked, in another order than they were made, three revoked at one moment by their ids, the larger first, at every read, written in an order and made at times that are neither the ids' order nor its reverse, and so many of them with whether there are more, one more and exactly as many; of two more revoked than are listed, written and given their ids in another order than they were revoked in, the ones revoked last, which the statement decides, leaving one out before the list is ordered; of three revoked at one moment and one listed, the one with the largest id, in three accounts that wrote theirs in three orders; a revoked key's row taking what its request cost; an id no row has changing nothing; and a revoked key's row, there with the other's before, deleted with its account. Where the order rests on the ids of keys made at one moment, the test gives the ids (`new_id(at_ms=…)`): an id's time is to the millisecond, and two made within one are in either order;
- **the routes** (`apps/api/tests/test_keys_api.py`): a revoked key answered 401, with `WWW-Authenticate`, at `GET /api/key` and at `GET /v1/models`, as a key that never was, and listed under `revoked`; a second revoking and another account's the 404 in its words; every member of a revoked key in the list, by the test's clock; a key never used kept and listed; a revoked key counting for nothing against the plan's number, the 409 counting two; 50 listed, the one revoked last first, with as many revoked and with one more; a key revoked between its request's read and its write of `last_used_at`, made by a revoking that holds the row while the request waits for it, answered 200 through a client that lets the app's mistakes out as a program gets them, the row revoked with `last_used_at` written, and the key's next request refused; a revoking committed right after the list's first statement that reads the keys' table, from a connection of its own, by a listener of the engine's `after_cursor_execute`: the list answered 200, through the same kind of client, with the key once, under `keys` or under `revoked`, and the next list with it revoked; every whole answer of the list with its two new members; and the descriptions;
- **the gateway** (`apps/api/tests/test_gateway_api.py`): a key revoked while its chat completion is under way: the answer given, its row of the ledger naming the key, the key's row having the request's 17 credits and one request, the list saying so under `revoked`, and nothing said in the log;
- **the migration** (`apps/api/tests/test_schema.py`): from 0017 with two keys, both with their hashes and none revoked after 0018; one revoked by `keys.revoke`; back to 0017, which deletes that one, keeps the other and requires the hash again; and forward again, with the constraint there;
- **the description** (`apps/api/tests/test_api_description.py`): `revoked` and `more_revoked` required in the list, `RevokedKey` a key of the list with `revoked_at`, and each of its members described but `created_at`, which a key of the list leaves undescribed too;
- **end to end** (`apps/web/e2e/gateway.spec.ts`): the key that spent 9 credits in 2 requests, revoked with the page's session, is listed under `revoked` with that `spent` and a `revoked_at`, and no longer under `keys`, `more_revoked` is false, and the key is answered 401 at `GET /api/key`;
- **the page's section** (`apps/web/components/account/api-keys.test.tsx`): the fake API's 404 of a revoking says the API's words, as they are now.

That a statement asks for no count of the revoked is read for, and held by no test.

## Measured

### Before the build, on 2026-11-29

Measured by the supervisor, on a Postgres of the pinned image (17.11), through Docker Desktop's forwarded port.

- **On the code at the commit before this decision,** a key's row deleted from a second connection between `keys.recognize`'s read of it and its write of `last_used_at`: `keys.recognize` raised SQLAlchemy's `StaleDataError` ("UPDATE statement on table 'api_keys' expected to update 1 row(s); 0 were matched."), and a program got `500`, `text/plain`, `Internal Server Error`, at `GET /api/key` and at `GET /v1/models` alike, for a key never used before and for one last used two minutes before. A key used within the minute wrote nothing, and its request was answered though its row was gone.
- **The decision, written into a scratch copy as few lines as carry it,** and run there:
    - of the tests of keys and of the gateway, the description's and the schema's, seven failed, each for what the decision changes on purpose, and nothing else did;
    - the same moment as above: the request was answered 200, as one that read its key before the revoking; the row after it had no hash, `revoked_at` set, and `last_used_at` written; the key's next request was the 401 in the words there are, and a second revoking the 404 in the words there are;
    - a request under way when its key was revoked: the answer was given, the ledger's row named the key, the revoked key's row said 17 credits in 1 request, the list said so under `revoked`, and nothing was said in the log;
    - 53 keys made and revoked one after the other, then two made: `keys` listed the two, `revoked` the 50 revoked last, newest first, `more_revoked` was true, and a third key was the 409 that counts 2.
- **A check constraint that is in the table's model and missing from its migration fails nothing:** with it taken out of the scratch copy's migration, `test_schema.py` passed whole, `test_the_models_and_the_migrations_agree` too.
- **On a database at migration 0017 with 100,000 working keys of 20,000 other accounts:**
    - the DDL: `ADD COLUMN revoked_at timestamptz` 0.7 ms, `ALTER COLUMN key_hash DROP NOT NULL` 0.4 ms, `ADD CONSTRAINT … CHECK ((revoked_at IS NULL) = (key_hash IS NOT NULL))` 8.8 ms; the check then refused a row revoked with its hash kept, and a row not revoked with its hash emptied, each as a `CheckViolation`;
    - 100,000 rows of one account with an empty hash were taken under `uq_api_keys_key_hash`;
    - revoking as one statement, `UPDATE api_keys SET revoked_at = …, key_hash = NULL WHERE id = … AND user_id = … AND revoked_at IS NULL RETURNING id`: another account's gave no row, the first one row, a second none; 0.45 to 0.60 ms;
    - what each read costs for one account with ten working keys and N revoked ones, median of 21, in ms, with the index there is, `ix_api_keys_user_id`, and no other:

        | Read | N = 0 | 20 | 1,000 | 10,000 | 100,000 |
        |---|---|---|---|---|---|
        | a key recognized, by its hash | 0.46 | 0.44 | 0.40 | 0.41 | 0.42 |
        | the keys not revoked, oldest first | 0.43 | 0.54 | 0.55 | 1.54 | 8.83 |
        | the keys not revoked, counted (`make`) | 0.35 | 0.44 | 0.44 | 1.45 | 9.63 |
        | the revoked, newest first, 51 of them | 0.35 | 0.62 | 0.89 | 3.06 | 21.39 |
        | the revoked, counted | 0.39 | 0.44 | 0.60 | 1.75 | 11.97 |

        So the two reads the list was then to make, each a statement of its own, the keys not revoked and the newest revoked, take 0.8 ms together with no revoked key, 1.4 ms with 1,000 of one account, 4.6 ms with 10,000 and 30 ms with 100,000; the count `make` asks takes 0.4 ms up to 1,000, 1.5 ms at 10,000 and 9.6 ms at 100,000; and recognizing a key costs the same whatever was revoked. With the two partial indexes of the options, every read but the count of the revoked stayed under 0.8 ms up to 100,000; the count of the revoked grew with N whatever the index (11.7 ms at 100,000);

    - going back: the revoked rows deleted (100,000 in 32 ms), the check dropped, `key_hash SET NOT NULL` 13.9 ms, the column dropped.

### After the build, the same day

- **The first build read the list in two statements, and a revoking between them made it a 500.** Probed in a scratch copy of that tree: the keys not revoked were read, a revoking of one of them was committed from another session, and the revoked were read in the first session. The second read returned the key's row, and the session answered it with the object it held from the first read, the same object, with no `revoked_at` and its hash. Through the route, the assert that a revoked key has its time failed, and a browser got `500`, `Internal Server Error`. The next read was a 200, with the key under `revoked`. Reading the code alone had found that such a read could name the key twice.
- **The one statement, tried before it was built,** with SQLAlchemy 2.1.8 and the pinned Postgres:
    - SQLAlchemy wrote the union with its limited part in parentheses, as in decision 6, and Postgres took it;
    - it returned the same rows as the two statements, in both parts and in whether there were more;
    - in a session that held a key's object from before its revoking: without `populate_existing`, the key came back among the keys not revoked, with no `revoked_at`; with it, among the revoked, with its time;
    - median of 41, taking turns, for one account with ten working keys, in a table that held that account's keys alone: 0.89 ms against the two statements' 1.46 ms with no revoked key, 1.46 ms against 2.03 ms with 1,000, and 5.38 ms against 5.81 ms with 10,000.
- **On the stack as people get it,** about 20:54 UTC: `make up`, the shipped files, the local model (`qwen3.5:4b-q4_K_M`), an account made up for it and put on `dev`:
    - the database went from migration 0017 to 0018 as the stack started, with no key in it. Of the 712 rows of its ledger, six named two keys that had been revoked before, whose rows are gone;
    - three keys were made. The first was given a whole answer, 19 tokens read and 20 written, 25 credits, and revoked: 204, and a second time the 404, "You have no API key with this id, or it is revoked already." The list said it under `revoked`, with 25 credits in 1 request and when it was revoked, and the other two under `keys`. It was answered 401 at `GET /api/key`, as a problem document, and at `GET /v1/models`, in OpenAI's form with `invalid_api_key`, both times in the words of a key that isn't known;
    - a key made and revoked without a use was listed under `revoked`, never used and with nothing spent, and answered 401;
    - the third key was revoked two seconds into a long answer. The list right after said it under `revoked`, with nothing spent yet. The answer came whole, 3.5 s after it was asked, 21 tokens read and 120 written, and the list then said 126 credits in 1 request for that key. Its next request was a 401;
    - with every key of the look revoked but one made after them, the list said that one under `keys` and four under `revoked`, the one revoked last first;
    - the look's five rows of `api_keys` each had `revoked_at` and no hash, and no row of the table had one without the other. The ledger had one row naming the first key, of 25 credits, and one naming the third, of 126, and none was left noted as not counted;
    - the API's log over that time, 30 lines, had six revokings, five answered 204 and one 404, no trace and no 500, and two lines that say which key asked. It held neither a key, a key's prefix nor a key's name.
- **On the end-to-end stack:** `make e2e`, 108 tests.
- **Planted mistakes,** in a scratch copy, one at a time, each run against the tests that should notice it:
    - on the tree after the list became one statement, 47: in revoking (the row deleted, the hash kept, no date, a second revoking, another account's key, the making's time, a row read and written back, no commit, the 404's earlier words), in which keys count and which key a request's cost is added to, in the list's read (each part's keys, its order and its ties, its bound, a row as the session held it, and the list read in two statements, three ways), in the route's answer, and in the table and its migration. Forty-three failed a test. Of the four that failed nothing, two were gaps: the statement keeping the keys revoked longest ago, and the statement leaving keys out by the moment alone. No test had more revoked keys than the statement keeps, so the list's own order put right whatever the statement did: each got a test. The third, the list's own second key taken out, fails nothing by itself, since the statement's order makes the rows arrive so: with the statement's second key taken out too, a test fails. The fourth is the table's model without its check constraint, the migration having it: nothing compares the two, as measured before the build;
    - on the final tree, 50: those 47, and three more, about keys made or revoked at one moment and a statement with no order at all. Forty-eight fail a test, the two gaps among them; the two that fail nothing are the last two above;
    - on a stack built from the copy, five, against the end-to-end test: revoking deleting the row, the list saying no revoked key, saying a revoked key among the keys too, always saying that there are more, and a revoked key saying it spent nothing. Each fails it; with nothing planted, it passes.
- **The reviews.** The first read found no fault in the source. It found a test that rested on the order of two ids made within one millisecond, which are in either order: where a test's order rests on ids, the test now gives them, an older test of the keys' order too. It found three sentences of this section that weren't in the list of measurements it had been given: the list was the shorter, and the sentences stand. Reading, it found that one read of the list could name a key twice, which the probe above showed to be a 500. And smaller things: no test of revoking as one statement, two tests that showed less than they said, sentences of ADR 0033, ADR 0041 and ADR 0020 that no longer held and weren't named, and what "How to reverse it" left out. The second read, of the list as one statement, found what the planting found beside it: no test let the statement decide which revoked keys are listed.

## Consequences

- **Easier:**
    - an owner reads in the account's list what each revoked key had spent, and when it was revoked;
    - what a request under way when its key is revoked costs is added to the key, whose row is there;
    - a revoking between a request's read of its key and its write of `last_used_at` is no 500: the request is answered, as one that read its key before;
    - recognizing a key is as it was, and costs the same whatever was revoked.
- **Harder:**
    - **a check constraint that only its migration and a test hold:** a change to the table's model that leaves it out of a migration fails no comparison;
    - **the list's read grows with the account's revoked keys,** by milliseconds at tens of thousands, with no index for them.
- **What it leaves:**
    - **the rows of `api_keys` only grow,** by one for each key ever made: nothing deletes one but the deletion of its account, no route deletes an account, and the guests that are deleted hold no key;
    - **a revoked key past the newest 50 is kept, and can't be read** through the API;
    - **no index for an account with tens of thousands of revoked keys:** the two partial ones of the options keep the reads flat, if an installation ever needs them;
    - **a key revoked before migration 0018 left no row,** and the ledger's rows that name it name an id nobody has, which nothing can fill in;
    - **a request that read its key a moment before the revoking is answered,** as one under way: revoking holds from the next request that reads the key;
    - **a revoked key can't be brought back,** and its name stays as it was;
    - **the page says nothing of the revoked keys yet:** it lists `keys`, as before.
- **How to reverse it:**
    - **the table:** a migration that deletes the revoked keys' rows, drops the check and requires the hash again, then drops `revoked_at`, as 0018's downgrade does, which loses what every revoked key had spent; and in the table's model, `ApiKey.revoked_at` taken out, `key_hash` required again, and the check constraint out of `__table_args__`;
    - **the rules:** `keys.revoke` a `DELETE … RETURNING` again, without `now`, and `revoke_key` without `Now`; `revoked_at IS NULL` out of `keys.make`; and `keys.listed` with `Listed` given back as a read of the account's keys alone, oldest first, which `list_keys` calls;
    - **the answer:** `REVOKED_LISTED`, `RevokedKey` and the two members of `KeyList` taken out; the descriptions reworded for a revoked key said as they were, `KeyOut.id`, `KeyOut.last_used_at`, `KeyList.keys`, the docstrings of `list_keys` and `revoke_key`, and the 404's description and words; then `make openapi`;
    - **the tests:** those named above, the fake API's two members, the end-to-end test's last part, and the page's test's quotes of the 404.

## Revisions

### 2026-11-30: the page lists the revoked keys

"The page says nothing of the revoked keys yet: it lists `keys`, as before", under "What it leaves", no longer holds. The account's section of keys lists the revoked ones too, last, behind a button "Revoked keys", in the API's order, each with when it was revoked and what it had spent, and says when the account revoked more than are listed ([ADR 0033](0033-api-keys-kept-as-their-hashes.md), revision "the page says what each key spent, and lists the revoked keys"). The API didn't change.
