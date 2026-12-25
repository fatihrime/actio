# 0008. Postgres through SQLAlchemy and psycopg 3, with migrations as a job

- **Status:** accepted
- **Date:** 2026-11-10

## Context

Actio keeps its data in Postgres ([ADR 0004](0004-local-development-stack.md)): accounts, conversations, the usage ledger and, later, the job queue. Before the first table exists, four things have to be settled:

- **How the application talks to Postgres.** The API is asynchronous. A later step adds a job queue whose jobs must commit in the same transaction as the data they follow ([ADR 0001](0001-one-app-several-process-roles.md)).
- **How the schema changes.** Changes must be versioned, reviewable and reversible.
- **When migrations run.** The stack must still come up with one command, `make up`.
- **How the stack says it isn't ready.** A process that is alive is not necessarily able to do its work.

## Options considered

**The driver, under SQLAlchemy 2:**

1. **psycopg 3.**
    - Pro: one driver for both asynchronous and synchronous code, so the application and its migrations share it.
    - Pro: Procrastinate, the job queue planned for a later step, is built on it. Only then can a job be enqueued in the transaction that writes its data.
    - Con: its license is LGPL-3.0. Actio's rule, until now, allowed only MIT, BSD and Apache-2.0 dependencies.
2. **asyncpg.**
    - Pro: Apache-2.0, fast and widely used.
    - Con: asynchronous only, and Procrastinate can't use it. The job queue would have to be written by hand.
3. **No SQLAlchemy:** SQL written by hand on either driver.
    - Pro: nothing between the code and the database.
    - Con: no table models to generate migrations from, or to check them against.

**When migrations run:**

1. **The API migrates the database when it starts.**
    - Pro: nothing extra to run.
    - Con: the API changes the schema it is serving from, and several replicas would do so at once.
    - Con: the API's database user would need the right to change tables, for ever.
2. **A job that runs before the API,** and must succeed first.
    - Pro: a schema change is its own step, with its own log and its own failure.
    - Pro: later, the job can connect as a user with more rights than the API has.
    - Con: one more container to order at start-up.
3. **By hand.**
    - Con: `make up` would no longer be enough.

## Decision

We chose **SQLAlchemy 2 on psycopg 3,** and **migrations as a job.**

- **LGPL libraries are now allowed,** when they are used unmodified, as separate libraries.
    - The maintainer decided this on 2026-11-10, when the driver's license turned up while adding it.
    - The LGPL's duties attach to the library, not to a program that imports it, so Actio stays MIT.
    - It also describes what was already true: the web image has shipped libvips, an LGPL library, since the first version, as a dependency of Next.js's image optimizer.
    - The price is a notices file. [`THIRD_PARTY_NOTICES.md`](https://github.com/fatihrime/actio/blob/main/THIRD_PARTY_NOTICES.md) lists what the images ship and how to replace the two LGPL libraries. GPL and AGPL code stays out.
- **One engine per process,** created at start-up and closed at shutdown. Nothing connects until it is used, so a process starts even while its database is down, and says so.
- **The connection settings are required secrets.** A process without `ACTIO_DATABASE_URL` or `ACTIO_VALKEY_URL` refuses to start, and names what is missing. Their values never appear when settings are printed.
- **Alembic migrations live inside the Python package** (`actio/migrations`), so the container image carries them and finds them without a configuration file. They are numbered: `0001_baseline.py`, `0002_…`.
    - The baseline creates nothing. It exists so that a database which was never migrated can be told apart from one that was.
- **`actio --role migrate` applies them and exits.** In the stack it is the `migrate` container, and the API starts only after that container succeeded.
- **Migrators take turns.** Each takes a Postgres advisory lock before it touches anything. Six started together all succeed; without the lock, the same test fails every time.
- **Two probes.**
    - `/api/healthz` answers whenever the process is alive.
    - `/api/readyz` answers 200 only when the database is reachable and at the migration the code expects, and Valkey answers. Otherwise it answers 503 and names what is missing: `unreachable` or `migrations pending`. The reason goes to the log only, because it can contain host names.

**One container rule changed on purpose.** Every container had to have a health check. A job that runs once and exits has nothing to probe, so jobs are now exempt. To keep the exemption narrow, jobs are listed by name in the policy test, which also requires that a job never restarts and that something waits for it to succeed.

**How it is tested:**

- Against a real Postgres, started from the image pinned in `compose.yaml`. Each test gets its own empty database.
- One test fails when a table model changes and no migration was written for it.
- The readiness probe is tested with the database unreachable, never migrated, and with Valkey down.

## Consequences

- **Easier:**
    - a schema change is a file in a pull request, applied the same way on a laptop, in CI and in production;
    - "the database isn't migrated" is a named state, not a stack trace on the first request;
    - the job queue can share the application's transactions.
- **Harder:**
    - start-up has an order: Postgres, then the migration, then the API;
    - the API's tests need Docker, as the usage-limits tests already did;
    - shipping an LGPL library means keeping the notices file true.
- **How to reverse it:**
    - SQLAlchemy hides the driver: moving to asyncpg is a dependency and one word in a URL, as long as nothing depends on psycopg directly;
    - migrating at start-up instead would be one call to the same function the job uses.

## Revisions

### 2026-11-18: the job queue shares the transaction

The job queue arrived, with Procrastinate ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)):

- **A job is deferred through the connection of the session's own transaction.** SQLAlchemy hands Procrastinate the psycopg connection under it, and the job's row is written there. So the job commits with the change it follows, or not at all, and the API opens no second pool for the queue.
- **The queue's tables are built by migration 0009,** from Procrastinate's own SQL, and no table model describes them. Alembic leaves them out when it compares the models with the database.
- **The worker has a pool of its own,** from psycopg-pool, under LGPL-3.0-only like psycopg. It is used unmodified, and listed in the notices file beside psycopg.

### 2026-11-20: a statement that fails is said without its values

The engine is made with SQLAlchemy's `hide_parameters=True` (`actio.core.database`).

- **Why:** SQLAlchemy ends a failed statement's error with the values it was sent. Here those are what people wrote: a question, an answer's parts, a title. An error's text reaches the log: a job that fails is logged by the queue with its trace, and so is a turn whose outcome couldn't be recorded.
- **Why only now:** the review of the titles a model writes ([ADR 0025](0025-titles-written-by-a-model.md)) found it for a title whose write fails, and the same held already for an answer. Nothing had failed that way yet.
- **What an error still says:** the statement, with its placeholders, and the database's own message. So does the log.
- **What it doesn't cover:** the database's own message, which can quote a value. Measured the same day, with the one character that neither Postgres's text nor its JSON can hold, U+0000:
    - **in a model's answer:** the answer couldn't be stored, so its turn stayed `running` until it was given up on, and the database's message quoted the answer up to that character (`CONTEXT:  JSON data, line 1: …`), which reached the log with the error's trace;
    - **in a question's first line:** the request failed with an error of the driver's that quotes nothing, and was answered 500;
    - **both are older than this revision,** and hiding the values doesn't mend them. Keeping that character out of what is stored is a step of its own, not done yet.
- **The cost:** an error no longer shows the values that made a statement fail. Whoever needs them reads the row, or asks the database's own log.

### 2026-11-20: a character that can't be stored becomes U+FFFD

The revision above left one thing not done: the character Postgres can't hold. Measured before this one, it was two kinds of character, and more places than the two named there.

**The two kinds:**

- **U+0000.** Postgres holds it neither in its text nor in its JSON.
- **Half of a surrogate pair:** half of a character that takes two, as an emoji cut in two leaves it. JSON can spell it (`\ud83d`), and no UTF-8 can hold it: so it can't be stored, and Postgres's JSON refuses the spelling too.

**Measured on the code before,** each sent as a browser sends it, spelled as an escape in a JSON body, or written by a model the tests script:

- **U+0000 from a person:** in a question, in its first line or a later one, in a rename and in the address of a login, the request was answered 500. A password with one was taken, since a password is hashed and not stored as text. A model's name and a new account's address were refused, 422.
- **Half a pair from a person:** in a question, 500. Everywhere else the request was refused, 422: Pydantic reads a string that has a rule, such as a longest length, as Unicode to check the rule, and half a pair isn't Unicode ("unable to parse raw data as a unicode string"). A question's text has no rule of its own, and a plain string is taken as it comes.
- **Either from a model,** in an answer's text or its reasoning: the answer couldn't be stored. Its turn stayed `running` until it was given up on, a minute later, with the question unanswered, and the database's message, which quotes the answer up to that character, went into the log.

**Options:**

1. **Refuse a request that holds one,** 422.
    - Con: a person can't see such a character in what they pasted, and can't find it.
    - Con: nothing can be refused of a model: its answer is there, or lost.
2. **Leave it out.**
    - Con: a password would change in silence, and so would a question, with nothing to show where.
3. **Put U+FFFD in its place,** the character that stands for one that can't be shown.
    - Pro: it is what a browser makes of half a pair when it sends text as text, and what it shows for one. From a browser, only JSON's escapes carry half a pair past that.
    - Pro: one rule for people and for models, and nothing fails later and somewhere else.

**Decision: each such character becomes U+FFFD where the text comes in** (`actio.core.text.storable`).

- **In a request's body, before anything reads it** (`actio.api.body`): every request's body is a `Body`, which looks through what was sent, every string and every member's name, sixteen levels deep, where no request goes deeper than four. What is deeper is not looked at, and no route reads it. A test fails for a route whose body isn't one: it asks each route for the class it takes, and the API's description whether that was every route with a body. The same goes for half a pair that comes as three bytes of the body and not as an escape, which no browser sends: the body is read leniently, and they become half a pair too.
- **In a model's answer, where it is collected** (`Answer` in `actio.chat.answering`), before a reader is shown it: what is streamed is what is stored.
- **A model's title had it already** ([ADR 0025](0025-titles-written-by-a-model.md)): there such a character becomes a space, as other control characters do.
- **Other control characters are left:** Postgres holds them.

**What follows:**

- **A password is taken with the mark,** when it is set and when it is tried: the same password both times. One with U+0000 used to be taken as it was, so an account whose password holds one can no longer log in with it. No installation is known to have one.
- **A request that was refused for half a pair is taken now,** with the mark: a rename, the address of a login, a model's name. A login's address is looked up with the mark, and nobody has it. A refusal that names what it refuses names it with the mark.
- **Nobody signs up under an address with the mark in it:** 422, as before for an address with either character. Without that rule it would be taken: the rules for an address take U+FFFD for a letter of some script, and the account would stand under an address that is nobody's mailbox. Found by the review of this revision.
- **A character that a model sends in two pieces,** one half in each, becomes two marks: each piece is looked at as it comes, since it is streamed as it comes.
- **Not looked through:** what comes in a request's address. The one string there is the list's cursor. It is read as base64, which passes over a character that isn't base64's, so a cursor with U+0000 added to it is the cursor without: a test holds that. Only a time and an id come out of a cursor, never text.
- **A refusal of a body says where it is wrong, and never repeats what was sent.** So a string below the sixteen levels, which was not looked at, isn't written into a response either.

### 2026-11-23: the line a failed turn leaves names its model's error by its kind

A turn whose model fails leaves one warning in the log. It now reads `turn …: the model failed (ProviderError), recorded as model_error`: the error's kind, and the code the turn is recorded with (`actio.chat.answering`).

- **What it was:** the kind and the error's text. The text of a model client's error can quote what was received: up to 200 characters of a line of the answer that couldn't be read, a tool call's arguments, or whatever the model's server wrote of a request it refused. That is what a model wrote, or what a server says of what people wrote, and it stood in the log.
- **The rule is the one of 2026-11-20 above,** and of the titles a model writes ([ADR 0025](0025-titles-written-by-a-model.md)): what people wrote stays out of the log, so a line about a model's error names its kind. The line of a failed turn is older than that rule, and was written the other way on purpose: "the server's own words stay in its log", as a test's comment said. The titles' job and the load of a model ahead ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)) follow the rule; the turn's line didn't.
- **Why only now:** the review of the load ahead read a sentence that said every such line names the kind alone, and found the one that didn't.
- **The cost:** the log no longer says what a model's server answered: the status of a refusal, or the sizes in "the prompt is longer than the window". The turn's record has the code, and the reader is told in words. Whoever needs the server's own words reads the server's own log. For a model on Ollama, the model client's command line asks it again and prints the error: `uv run actio-llm chat <the model's name on the server> "<prompt>" --context <its context window>`.
- **Held by a test** whose model fails with an error that quotes a line: the log has the kind and the code, and not the line.

### 2026-11-29: a request goes deeper than four levels

"Where no request goes deeper than four", in the decision of 2026-11-20, no longer holds. Since a chat completion takes its program's tools ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md)), the name of the function an earlier answer called is six objects and lists down, and since a call's signature goes back with it ([ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md)), that signature is seven.

- **The sixteen levels still hold every string the API reads as text,** with room to spare, and nothing of the code changed.
- **JSON passed on as it came,** a tool's schema and an earlier call's arguments, may go deeper than sixteen: it is made storable by a rule of its own, a hundred levels down (`storable_json`, ADR 0037).
- **Why only now:** the review of ADR 0038 counted where a call's signature sits, and found the sentence.

### 2026-11-30: a test's migrated database is a copy of one migrated once

"Each test gets its own empty database", under "How it is tested", now holds for the tests that take the fixture `database_url` alone. Every test still gets a database of its own, but a test that needs the tables no longer has the migrations run on it.

**Why only now.** On 2026-11-29 CI's main job was cancelled at its limit of 15 minutes, with every test passed, where it had taken 12: its runner was slower at everything, the static checks by 40 %. The next push took 16 minutes, on a runner as slow, under a limit of 25 by then. The suite was timed here, part by part, to see what it spends its time on, and the tests' databases showed:

- of 3,410 Python tests, 1,541 ask for a database with every migration applied: 385 name the fixture `migrated` themselves, and the rest take a fixture that names it, such as `api` or `db`;
- each of those had the 18 migrations run on a database of its own, which took 154 ms of the 188 ms such a database cost, from made to dropped;
- 957 tests took 0.1 to 0.2 s to take down, where dropping a database takes 10 ms.

**Decided:**

- **A test that names `migrated` is given a copy.** `database_url`, the fixture that makes a test's database, reads what the test asks for before any of its fixtures is made: pytest's `request.fixturenames`, which holds what the test's own signature names and what its fixtures name. For a test that names `migrated` it makes the database with `CREATE DATABASE … TEMPLATE`, from a database the migrations were run on once, when a test of the run first asked for one (the fixture `migrated_once`). A copy takes about as long to make as an empty database.
- **A test that takes `database_url` alone is given an empty database,** as before. Those are the tests of the migrations, which run them from nothing, undo them and start six migrators at once, and the tests of a process on a database that was never migrated. A migration that fails still fails there, in the tests written for it.
- **The database the copies are made of takes no connection** (`ALLOW_CONNECTIONS false`). A row written there would be in every database made after it, and Postgres makes a copy only while nobody is connected to the database it copies. A test that tries to connect is refused.
- **`migrated` is right however it is asked for.** A test that asks for it with `request.getfixturevalue` alone, which `database_url` can't know of beforehand, has an empty database by then. The fixture runs the migrations on it, as it did for every test.
- **A database's connections are ended before it is dropped.** A test's app is still running when its database is dropped: the fixture that shuts apps down is set up before the one that makes the database, and so is taken down after it. `DROP DATABASE … WITH (FORCE)` ended those connections itself, and then took 116 ms. The fixture now ends them first (`pg_terminate_backend`), the connections of the tests' own role alone, looks until none of those is left, for a tenth of a second at the most, and drops with `FORCE` all the same, for a connection made in between or another role's.

**Measured** on 2026-11-30, on an Apple M1 Pro with Docker 29.9.3, against Postgres 17.11 from the image pinned in `compose.yaml`, started as the tests' own server is: its data in memory, `fsync` off. The medians of 40 runs each, with nothing else running, and each statement with the connection it takes:

| A test's database | Made | The migrations | Dropped | In all |
|---|---|---|---|---|
| Empty, then every migration, as before | 22 ms | 154 ms | 10 ms | 188 ms |
| A copy of a migrated database | 24 ms | | 11 ms | 36 ms |

- **A copy is the database the migrations build.** `pg_dump` of a copy, its schema and its rows, is line for line that of a database migrated from nothing, 1,550 lines. A copy doesn't take what was set on the database itself (`ALTER DATABASE … SET`), and no migration sets anything there.
- **What Postgres asks in return.** A copy asked for while one connection to the copied database was open was refused after 5.2 s ("source database … is being accessed by other users"). The function that runs the migrations leaves no connection behind, and eight copies of one database asked for at once were all made.
- **Dropping a database,** the medians of 30: 11 ms when nobody was ever connected, 10 ms with a connection closed just before, 116 ms with one left open, and 12 ms with one left open that was ended first and looked for. It was gone at the first look in all 30.
- **The whole suite,** `uv run pytest --cov` as `make test` runs it, twice within the hour on that machine. The second run had four of the five tests below, since the last was written after it.

    | | Before | After |
    |---|---|---|
    | The run | 704 s, 3,402 passed | 354 s, 3,406 passed |
    | Its set-ups of 0.02 s or more, added up | 297 s in 1,579 | 52 s in 1,583 |
    | Its teardowns of 0.02 s or more, added up | 117 s in 974 | 5 s in 67 |

- **A migration that fails,** planted in a scratch copy of the tree. The tests of the migrations fail as before. Each test that names `migrated` ends in an error at its set-up, with the migration's own error: for the 30 such tests of one file the migrations were tried once, and the run took 1.3 s. No database was left on the server, the half-made one that was to be copied included.

**Not taken:**

- **`migrated` dropping the empty database and making the copy in its place,** which needs no look at what the test names. It makes and drops one more empty database for each such test: 32 ms by the parts above, 49 s over the suite.
- **`STRATEGY FILE_COPY`.** A copy was made in 17 ms with it, against 24 ms by the server's default, about 10 s over the suite. Left at the default: it is 3 % of what the suite takes now, and it was timed on the tests' own server alone, not on one a developer brings (`ACTIO_TEST_POSTGRES_URL`).
- **Running the tests in parallel** was not tried.

**What it leaves:**

- **No test holds the drop's speed.** With the connections not ended first, or ended and not waited for, every test passes, and by the teardowns added up above the suite takes about two minutes longer. A test that allowed a tenth of a second would fail on a slow runner with nothing wrong.
- **No test holds that the database to be copied is dropped,** at a run's end or when its migrations fail. Both were seen by hand: a server given by its address held no database of the tests after a run, and none after the run with the migration that fails.
- **No test holds that only the role's own connections are ended:** the tests' own server is asked as a superuser, which may end any. It was tried by hand, under "The review".
- **A test's app still outlives its database by a moment,** as it did. Its connections are ended under it, as `FORCE` ended them before.
- **A new migration costs the suite its own time once a run,** where it cost that for each of 1,541 tests.
- **Most of a run is the tests themselves now.** Of the 354 s, the tests' own calls of 0.02 s or more add up to 267 s.

**Tested,** in `test_schema.py`: a test that names `migrated` is given a database at the newest migration that nothing had connected to, by the server's own count (`pg_stat_database.sessions`, which was 0 for a copy and 1 for a database the migrations were run on, 25 times of 25); so is a test that names it through another fixture; one that asks for it late has the migrations run then; the database the tests copy refuses a connection; and no database of an earlier test is left on the run's own server. Thirteen mistakes were planted in a scratch copy, one at a time. Nine failed a test: seven one of those five, and two a test of the migrations that was there already, every database made as a copy and the second database of a test that compares two made as one. The other four fail nothing, and are the first three points of "What it leaves".

**The review,** by a reviewer that had not seen the change written, once: nothing that had to be fixed, and seven smaller points, all taken.

- **One was in the code.** The fixture ended every connection to a database before dropping it. A role that is no superuser is refused that statement when one of the backends isn't its to end, and the database would have been left on a server a developer brings. Tried with such a role, and a superuser's connection standing in for a backend it may not end: refused, "permission denied to terminate process", and nothing is refused when the role ends its own alone. So only the role's own are ended, and any other is `FORCE`'s, as before.
- **The others were words:** a copy said to be no slower than an empty database, where the table says 24 ms against 22; the two minutes, said as measured where they are the teardowns added up; which tests the planted mistakes failed; the opening sentence, narrower than the decision under it; and two things no test holds that weren't said.

### 2026-12-10: one request's body is a file, and no `Body`

"Every request's body is a `Body`", in the revision of 2026-11-20, holds of every route but one. A document's upload, `POST /api/documents`, takes the file itself as its body, as it is, never JSON, and its route reads it as it comes, piece by piece, held to a bound ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md)). Nothing of it is text kept as it came: its bytes are kept as bytes, a file that is to be text has to be UTF-8 without U+0000, and its name, which comes in a header, goes through `storable` where it comes in, as text from a new source does.

- **The test that asks each route for the class its body is** (`test_every_request_with_a_body_takes_one_that_is_looked_through`) names that route as its one exception: it holds that the route's body is described as `application/octet-stream`, binary, and leaves it out of the comparison of the routes with the description, so that any other route without a `Body` still fails it.
- **Why only now:** the upload is the first route whose body isn't JSON.

### 2026-12-22: a drop that a connection left in the middle of signing in holds up collects the garbage

"A database's connections are ended before it is dropped", in the revision of 2026-11-30, ends the connections Postgres lists. One it doesn't list held a test's drop up for a minute.

**Why only now.** On 2026-12-22 CI's main job was cancelled at its 25 minutes, and took 24 at the next push. Since 2026-12-20, when the tests of the WhatsApp webhook came, a few of them took whole minutes on GitHub's runners, 2 to 8 minutes of a run, and the same tests 6 s in all in a Linux container on this machine. For one run the job wrote every thread's stack once a test had taken 45 s, and the slowest tests at its end: five tests had each spent 60.00 s being taken down, in `DROP DATABASE … WITH (FORCE)`.

**What it was:**

- **Postgres holds a drop until every backend of the server has accepted a barrier,** whichever database the backend is on ("still waiting for backend with PID … to accept ProcSignalBarrier", in its log). A backend whose client is in the middle of signing in, its startup packet read and the request for the password's proof sent, accepts none until the client answers, or its minute to sign in is over (`authentication_timeout`). `pg_stat_activity` doesn't list such a backend, so the fixture can't end it, and `FORCE` ends the connections to the dropped database alone.
- **A task that is cancelled while it makes a connection leaves one.** psycopg closes a connection whose making was cut off only when the garbage collector frees it. The task that takes up the WhatsApp number's waiting messages at an app's start is the first to ask the database in a test whose own request doesn't, such as Meta's verification of the address, and such a test is over within milliseconds: the app's shutdown cancels the task in the middle of signing in, and the database is dropped next.
- **Whether a test met it was a matter of milliseconds.** Here such a test is over 3 ms after the connection is begun, before its startup packet is sent, and a connection that far holds nothing up. With the test's request made 50 ms late, and the server's request for the proof held back 0.3 s by a proxy, the same test took 60.49 s to take down on this machine, at the same line.

**Decided:**

- **A drop that hasn't returned after a quarter of a second has the garbage collected** (`_drop` in `apps/api/tests/conftest.py`, `HELD_UP_AFTER_S`), in the tests' own thread, while the drop runs in a thread beside it. The collection closes the connection, its backend ends, and the drop returns.
- **A drop that took half a minute all the same fails its test** (`STALLED_AFTER_S`), with what to look for: a connection that a task which still runs is making is no garbage. The suite would otherwise take minutes longer and say nothing, as it did in the runs that passed.
- **CI's main job has 40 minutes,** and writes no stacks and no slowest tests any more. This revision first gave it 30, reckoned from the run before the fix: without its five minutes held up that run took 19 minutes, which is 27 on a runner as slow as the two of 2026-11-29, and the 25 it had would cancel such a run with every test passed. The first run with the fix, the same day, was on such a runner and took 26. Four minutes over a slow runner's time are gone after a step or two of tests, so the limit is the 40 the job had while the cause was looked for. A drop held up half a minute fails its own test by the decision above, so the limit is no longer what has to show a stall.

**Measured** on 2026-12-22, on an Apple M1 Pro, against Postgres 17.11 from the image pinned in `compose.yaml`, started as the tests' own server is:

- **A drop beside one connection left signing in,** a socket that sent a startup packet, read the server's request and answered nothing: 59.992 s, over 60.009 s after the socket was opened. With nobody signing in it took 0.010 s, and 0.003 s once the socket was closed. `pg_stat_activity` listed one client backend meanwhile, the one that asked.
- **The test reproduced** as above took 60.49 s to take down before, and 1.18 s after, through the proxy, which holds each of the fixture's own connections 0.3 s too: 0.97 s where nothing was held up. The proxy saw the app's connection closed by its client 0.34 s after the drop's own connection had signed in.
- **Two other ways were tried on it.** A collection before every drop ended the wait too, and took 71 and 95 ms in a run of one test, which adds up to minutes over the suite's databases. Awaiting the cancelled task, so that it no longer keeps its `CancelledError` and the frames under it, didn't: 60.62 s.
- **On GitHub's runners,** the first run with the fix, the same day: no two lines of the tests' log a minute apart, and the whole file of the WhatsApp webhook's tests, `test_whatsapp_api.py`, 37 s. The main job took 25 minutes 59 seconds, of which the tests 1,320 s, where the run before had taken 23 minutes 56 seconds with its five minutes held up: the runner was a slower one. By the log's own times, a test file against the same file in the run before, the tests that drop no database were slower by as much as the API's, which do: the quota's 1.64 times, the containers' 1.45, the red-team's 1.40, the API's 1.42. Of five runs whose logs were read, from 2026-12-17 on, three were on such a runner: the gateway's tests, a file that didn't change meanwhile, took 139, 131 and 139 s on those, and 104 and 98 s on the two others.

**Not taken:**

- **A shorter `authentication_timeout` on the tests' server.** It bounds a drop held up and ends none; a sign-in that a busy runner makes slow would then fail a test that is right; and it doesn't reach a server a developer brings (`ACTIO_TEST_POSTGRES_URL`).
- **Closing the connection where the app's task is cancelled.** psycopg hands a connection out only once it is made. The product is unchanged: at a shutdown its process ends, which closes what was cut off.

**What it leaves:**

- **A connection that a task which still runs is making when its database is dropped** holds the drop up its minute, in a test whose app outlives its database. No such drop was seen: the five were of tests whose app is shut down first. It fails its test now, by the second decision.
- **The job takes 26 of its 40 minutes on a slow runner,** and every step's tests add to it: about 100 s more of the API's tests on such a runner between 2026-12-18 and 2026-12-22. The limit only buys time. What would take time off is the API's tests in a job of their own, or several workers, for which the fixtures' throwaway servers would have to be shared out. Since [ADR 0089](0089-ci-runs-the-python-tests-in-four-parts-side-by-side.md) the job is six, side by side, of 20 minutes each at the most.

**Tested,** in `test_schema.py`: a database is dropped within seconds though a connection of the test's process was left in the middle of signing in, one that holds itself so that only a collection closes it, with the collector's own runs off meanwhile. It takes 0.41 s. With the collection taken out, in a scratch copy, it fails after 60 s, by the message of the second decision. A second test holds that message: with the bound made shorter than the fixture waits before it collects, the database is dropped and the test then fails in those words.
