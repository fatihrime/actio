# 0089. CI runs the Python tests in four parts, side by side

- **Status:** accepted
- **Date:** 2026-12-25

## Context

CI's main job ran `make check`: every static check, every test and the builds, one after another. On 2026-12-25 it took 20.5 minutes on one runner and 27.1 on a slower one, and its limit had been raised three times, from 15 to 25, 30 and 40 minutes ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md), revision of 2026-12-22). Nearly all of it is one thing, the Python tests, 1,067 s of the first run's 1,230, and each step adds some.

What the choice had to fit:

- **No test is dropped, and none runs otherwise than it did.** Many wait on real time, and what they hold is only seen when nothing slows them down.
- **A new test file runs without anybody listing it.** A list that somebody has to keep is a test that silently doesn't run.
- **One run says every test that fails,** as it did.
- **Nothing is paid for.** The repository is public, and GitHub's documentation, read on 2026-12-25, says that "use of the standard GitHub-hosted runners is free and unlimited on public repositories", on the Free plan 20 jobs at once, each on a Linux runner with 4 CPUs and 16 GB.
- **What a person runs before a push is one command,** `make check`.

## Options considered

1. **How the tests are shared out:**
    1. **Whole files, dealt to several jobs** (chosen).
        - Pro: each part is as alone on its runner as the whole suite was, with a Postgres and a Valkey of its own, which the fixtures start as ever.
        - Con: each job sets itself up, and pulls the images its tests need.
    2. **Several tests at once inside one job,** with `pytest-xdist`.
        - Con: many of the tests wait on real time, and the end-to-end suite was seen to fail under a machine's load. A test that fails now and then costs more than a minute saved.
        - Con: the fixtures' throwaway servers are one for a run, and would have to be shared out.
    3. **No CI for a commit of documentation alone, or fewer random examples of the property tests.**
        - Con: each gives something up. The static checks read the documentation, some tests do too, and the examples are what a laptop's run doesn't have.
2. **What the files are dealt by,** scored by the first run's own seconds, the quota engine's tests left out, in four parts:

    | Dealt by | The four parts, in seconds |
    |---|---|
    | the seconds each file took (chosen) | 256, 256, 256, 256 |
    | its size in bytes | 376, 267, 237, 145 |
    | its lines | 421, 286, 177, 141 |
    | its number of test functions | 368, 259, 207, 191 |
    | in turn, by name | 309, 288, 258, 170 |

    A file's size says little of its time. In turn by name comes near by luck: with three parts it gives 522, 263 and 253 s. Two files that run didn't have yet are counted at 5 s each in every row.

3. **Where the seconds come from:**
    1. **A table in the repository, a file a number, written by a recorder of our own** (chosen).
        - Pro: about 150 lines, a few dozen lines of code, and no new dependency.
    2. **`pytest-split`,** which deals by recorded seconds too.
        - Con: its record is a line a test, near 9,000 of them, in every diff that records them again.
4. **How many parts:** four. With the three slowest files taking 127, 109 and 96 s, and a part 256 s, more parts would be shorter still, but the end-to-end job, of about 5 minutes, would then be the longest, and the run be over no sooner.

## Decision

**CI's main job is six jobs, side by side: the static checks with the web app's tests and the builds; the quota engine's tests, with the gate on their coverage; and every other Python test in four parts, whose files a script deals by the seconds each took, recorded in the repository. `make check` stays one run of everything.**

- **The dealing** is `scripts/test_parts.py K/N`, which prints the files of part `K` of `N`. It finds every `test_*.py` under pytest's own `testpaths`, read from `pyproject.toml`, but the quota engine's, and deals them the longest first, each to the part that is the shortest so far. So a new file is in a part from its first run.
- **The seconds** are `scripts/test_seconds.json`, a test file's path to what its tests took, set-up, call and tear-down together, rounded to a tenth. A file it doesn't know has the median of those it knows, and an entry whose file is gone is passed over: a table that is out of date makes the parts uneven, and leaves nothing out.
- **The recorder** is in the root `conftest.py`, and is there only in a run that asks for it, `ACTIO_RECORD_TEST_SECONDS=1 make test`. It writes the table only when every test of every file under `testpaths` was run to its end, none deselected and none failed in its set-up, and says which of these kept it from writing: a run of some tests would leave a table of those alone, and one without Docker, where most of the API's tests fail in their set-up at once, a table that says their files take nothing. A test that failed in its call is recorded as one that passed is.
- **What names no part is refused,** with status 2 and nothing on standard output: a part past the last, a word that is no `K/N`, and more parts than files. pytest given no files runs them all, so `make test-part` starts it only once the script has succeeded, and an empty part is never made.
- **Three targets, for CI's jobs and for a person:** `make test-quota`, `make test-part part=2/4` and `make test-web`. `make test` and `make check` are as they were.
- **The gate on the quota engine's coverage is reached by its own tests:** they alone cover 97.88 %, the very figure of the whole suite's run. So they are a job of their own with the gate, and the parts measure no coverage.
- **Which part a job runs, and of how many, is the matrix's own to say:** its job's index there and its number of jobs (`strategy.job-index`, `strategy.job-total`), and the list in the matrix is labels alone. So a list of any length runs every test: with an entry dropped there are three parts of three. A number written beside the list would have to be held to it by a test, and that test is dealt to a part itself: a list of `[2, 3, 4]` with the number 4, and the test in the first part, would pass with a quarter of the tests never run.
- **The property tests run by the repository's profiles of Hypothesis in every job.** They were registered in the quota engine's `conftest.py`, which a run of everything loads and a part doesn't. On a runner Hypothesis then takes a profile of its own by the same name, `ci`, with 100 examples in the place of 200, and nothing says so. They are in the root `conftest.py` now, which every run loads. Not changed here: on a runner, where `CI` is set, the three profiles run the same examples at every run, the nightly's too, as they did before. Hypothesis's own profile there is not random, and the repository's, registered as they are, take that from it; on a machine without `CI` they are random.
- **The six jobs** are each set up as the one was, by the same pinned steps, pnpm and Node.js too, which three of the Python test files run, but for the cache of pre-commit, which only the job that runs `make lint` has. Each has 20 minutes at the most. A part that fails cancels no other.
- **Tests hold it** (`scripts/tests/test_test_parts.py`): for one to eight parts, that no file is in two and that with the quota engine's they are exactly the files pytest collects from when it is given none; that a job of the matrix takes its part from the matrix alone, and that the workflow's own command, run for each job of a matrix, runs every file once; that the profiles are the repository's in the run the test itself is in; and that the six jobs run between them what `make check` runs, none under a condition.

## Consequences

- **Easier:**
    - a push is judged in the time of the longest of the six, and not of all their work together;
    - a step's new tests add to one part, a quarter of what they added, once the table is recorded again;
    - a failing static check no longer keeps the tests from running, so one run says more.
- **Harder:**
    - six set-ups where there was one, and the images pulled in each job that needs them;
    - CI no longer runs the one command a person runs: that the jobs and `make check` hold the same is a test's to say;
    - the coverage's gate is the quota tests' own in CI, and the whole suite's in `make test`;
    - the table goes stale as tests change, and somebody has to record it again when the parts have grown uneven. Nothing says so but the jobs' own times.
- **How to reverse it:** one job that runs `make check` again, in the place of the six in `.github/workflows/ci.yml`. The script, its table, the recorder in `conftest.py`, the three targets and their tests then go too.

## Measured

On 2026-12-25, by the time stamps of two runs' logs on GitHub, before this change:

| | `e0c1130` | `9b0a648`, on a slower runner |
|---|---|---|
| The main job | 20.5 min | 27.1 min |
| its set-up | 16 s | 20 s |
| `make lint` | 54 s | 107 s |
| the Python tests | 1,067 s | 1,372 s |
| the web app's component tests | 71 s | 88 s |
| the web app's build | 19 s | 24 s |
| the documentation site's build | 6 s | 13 s |

- **The jobs beside it** took, in the first run, 20 s for the secret scan, 1.5 minutes for the quickstart, and 4.5 to 5 minutes for the end-to-end tests; in the second the end-to-end tests took 5 minutes 11 seconds.
- **Where the Python tests' time goes,** in the first run, by the test files' own lines, 1,039 s: `apps/api/tests` 831 s, `evals/agents/tests` 132 s, `packages/quota/tests` 24 s, and every other folder under 15 s. Three files are a third of it: `evals/agents/tests/test_runner.py` 127 s, `apps/api/tests/test_gateway_api.py` 109 s and `apps/api/tests/test_messages_api.py` 96 s.
- **The quota engine's tests alone, with coverage,** on an M1 Pro: 97 passed in 19.9 s, 97.88 % covered.
- **pytest's listing of the tests:** 8,899 tests in 147 files, in 5.4 s, on the same machine. Those are exactly the `test_*.py` files under `testpaths`.

The same day, after it, on that machine, with Docker held to 4 CPUs and 6.2 GB:

- **The table was recorded from one run of everything** with the `ci` profile, before the review's five tests were added: 8,936 passed and 8 skipped in 1,130 s. It holds 148 files and 1,119 s, and the four parts it deals are 271 s each by it.
- **Each of the six jobs' commands, alone, one after another,** the Python ones with the `ci` profile:

    | Command | Took | Tests |
    |---|---|---|
    | `make lint` | 32 s | |
    | `make test-web` | 30 s | 1,581 |
    | `make build` | 12 s | |
    | `make test-quota` | 42 s | 97, 97.88 % covered |
    | `make test-part part=1/4` | 258 s | 1,960 |
    | `make test-part part=2/4` | 249 s | 2,047 |
    | `make test-part part=3/4` | 242 s | 2,299 |
    | `make test-part part=4/4` | 246 s | 2,546, 8 of them skipped |

    The five Python runs are 8,949 tests between them, which is what pytest collects. Each part passed by itself: no file leans on another that is now in another part.

- **By the two runs' own seconds on GitHub,** the files as the table deals them come to 224, 248, 277 and 266 s on the faster runner, and to 259, 316, 359 and 359 s on the slower, where one run of them took 1,015 and 1,294 s. So a table recorded on a laptop is within a ninth of even on a runner, and the longest of the six jobs would have had about 4.6 minutes of tests on the one and 6 on the other, where the one job took 20.5 and 27.1 minutes.
- **Mistakes planted,** 34, one at a time in a scratch clone, with the tests run as a part runs them in CI, the `ci` profile set: each failed a test of `scripts/tests/test_test_parts.py`. Among them: a folder of `testpaths` forgotten, a file dealt twice and one dealt to no part, part 0 taken, `make test-part` running pytest though the script had refused, or with no files; a job taking its part from its label, the number of parts written as a number, each of the six jobs' commands taken out; the profiles not loaded, and the `ci` one at 100 examples; the recorder writing after a run cut short, of some files, with tests deselected, or with tests that failed in their set-up. The tests were written before any was planted.

What the six take on GitHub's own runners, with their set-ups and the images they pull, is not in this record yet: the first run follows as a revision.

## Revisions

### 2026-12-25: the first run on GitHub

The run of `69ae48e`, the commit of this record, the same day: **5 minutes 10 seconds from the push to the last job's end, every job passed,** where the two runs before it took 20 minutes 38 seconds and 27 minutes 13 seconds. The nine jobs began within a second of each other.

| Job | The job | Its commands | Tests |
|---|---|---|---|
| Python tests, part 1 of 4 | 4 min 7 s | 216 s, of which pytest 211 s | 1,959 passed, 1 skipped |
| Python tests, part 2 of 4 | 4 min 20 s | 231 s, pytest 224 s | 2,047 passed |
| Python tests, part 3 of 4 | 4 min 31 s | 247 s, pytest 239 s | 2,299 passed |
| Python tests, part 4 of 4 | 5 min 6 s | 281 s, pytest 274 s | 2,538 passed, 8 skipped |
| Quota engine's tests and their coverage | 1 min 11 s | 48 s, pytest 45 s | 97 passed, 97.88 % covered |
| Static checks, web tests and builds | 3 min 57 s | `make lint` 104 s, `make test-web` 81 s, `make build` 30 s | 1,581 web tests |
| End-to-end tests in a browser | 5 min 1 s | | |
| Quickstart on Linux | 1 min 14 s | | |
| Secret scan | 12 s | | |

- **No test was lost.** The five Python jobs ran 8,940 tests and skipped 9, which is the 8,949 pytest collects. The nine are the ones the one job skipped before: eight that need a real Ollama server, and one that needs zsh.
- **Each job ran its own part.** The four ran 1,960, 2,047, 2,299 and 2,546 tests, the very counts of parts 1 to 4 on the development machine: `strategy.job-index` and `strategy.job-total` say what they were taken to say.
- **A job's set-up took 18 to 26 seconds,** its caches found in each of the six, and the run had no warning.
- **The parts are a little uneven on a runner:** pytest took 211, 224, 239 and 274 s, where even would be 237. The table was recorded on a laptop.
- **Four parts are enough:** the longest part and the end-to-end job ended five seconds apart, so a fifth part would not end the run sooner.

### 2026-12-26: the property tests are random on a runner too

What no longer holds: under "Decision", "Not changed here: on a runner, where `CI` is set, the three profiles run the same examples at every run, the nightly's too".

Where the environment has `CI`, with any value, an empty one too, or `GITHUB_ACTIONS` as `true`, Hypothesis (6.170.15) puts a profile of its own in force as it is imported, with `derandomize=True`, no deadline and no database of the examples that failed, and a profile registered after that takes from it whatever it doesn't say itself. The repository's three said nothing of it. Printed on 2026-12-26 on the development machine: random and with a database without those variables, and `derandomize=True` for each of the three with either of them. Its examples then come from the test itself, so of a test that nobody changed every push tried the 200 the push before it had tried, and the nightly's 5,000 of the usage-limits engine were the same every night: on the same code, a night's run could find nothing that the night before hadn't.

**Decided:** the three profiles in the root `conftest.py` are registered with `derandomize=False`. Nothing else of them changes. Where those variables are set they still have no deadline and no database: a runner starts empty, so one would hold nothing, and `ci` and `nightly` print with a failure the line that runs it again (`print_blob`).

**Held by** a test in `scripts/tests/test_test_parts.py`: a process of its own, with both variables set, imports the root `conftest.py` and says of each of the three whether it is random. So a profile that loses the word fails on a laptop too, where it would be random all the same.

**What it costs:** a push's run, or a night's, can fail on an example that no run before it tried, also when nothing of the change is about it, and running the job again may well pass. That is what the examples are for. The failure's own output has the line that brings it back, `@reproduce_failure(…)`, put above the test.

**Why only now:** the profiles were the quota engine's alone until 2026-12-25, and that Hypothesis has a profile of its own on a runner was read that day, when they moved to the root `conftest.py`.
