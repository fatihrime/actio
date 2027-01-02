# 0017. End-to-end tests drive the real stack in a real browser, with a fake model

- **Status:** accepted
- **Date:** 2026-11-14

## Context

The chat is tested at two levels so far. The API's tests call it in-process, against a real Postgres and Valkey. The web app's tests render the real components in a simulated browser, against a fake API that answers with the API's recorded streams ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)).

Between them is everything neither sees:

- **the pieces put together:** the page, the proxy that must pass an answer through word by word, the API, the database, and a model's server;
- **what only a real browser does:** lay a page out and scroll it, draw a diagram, open a link in another tab, and fetch a picture without being asked ([ADR 0016](0016-answers-shown-as-markdown.md));
- **timing.** A simulated browser waits for whatever a test waits for. A real one doesn't.

Until now this was tried by hand, with throwaway scripts that drove a headless browser against `make up` and a real model. That found real defects in each of the last two steps, and left nothing behind to find the next ones.

- **A real model can't be in these tests.** It is 3 GB, it answers differently each time, and CI has no graphics processor.
- **The repository has a fake one** (`packages/fakellm`): a server that speaks the same protocol as other model servers, answers "Echo:" and the question, and does what directives in the question tell it.
- **The tests must not touch a developer's data,** and by the project's rule they must not read `.env`.

## Options considered

**What the browser is pointed at:**

1. **The web app alone,** with the API's answers made up in the browser.
    - Pro: no containers. Fast.
    - Con: tests the page against what its author believes the API does. The component tests already do that, better.
2. **`make dev`:** the API and the web app as native processes with hot reload.
    - Pro: starts in seconds.
    - Con: not what anyone runs. The development server compiles pages on demand and renders twice.
3. **The stack that `make up` runs,** in containers behind the proxy, with the model swapped.
    - Pro: the thing itself. What passes here works for the person who types `make up`.
    - Con: the images have to be built: a minute when little changed, several from nothing.

**Where the fake model runs:**

1. **On the machine itself,** reached from the API's container like Ollama.
    - Con: how a container reaches its host differs between macOS and Linux. On Linux the fake would have to listen on every interface of the machine.
2. **As one more container of the stack.**
    - Pro: the same on a laptop and in CI, and it can sit on a network with no way out.
    - Con: a third image to build.

**How a test tells the fake what to do:**

1. **A control API** on the fake: "the next answer fails".
    - Con: state between requests, so tests can't run side by side.
2. **Directives in the question,** which the fake already reads. A test types them into the chat box.

**How the test stack relates to the developer's own:**

1. **The same one:** `make up`, then run the tests.
    - Con: test guests and conversations in the developer's database, and the API switched from the real model to the fake one.
2. **A stack of its own:** another project name, another port, its own data, started and removed by the test run.

**The tool:** Playwright, which the plan named. It waits for what it asserts, records a trace of a failed test, and drives the headless Chromium that the earlier hand checks used.

## Decision

**`make e2e` starts a stack of its own, as `make up` would, with the fake model as one more container. Playwright drives it in a real browser, and the stack is removed afterwards.**

**The stack** is `compose.yaml` with an overlay, `compose.e2e.yaml`, which changes three things:

- **It adds `fakellm`,** built from `packages/fakellm/Dockerfile`. It is locked down like every other container, and sits on a network of its own with the API, with no way out.
- **It mounts another models file** where the API expects one (`deploy/e2e/config/models.toml`). It offers the fake under the same name, `standard`, so the web app asks for the default model as always.
- **It raises two rate limits.** Every test is a new guest, and all of them come from one address. The limits themselves are tested where a clock can be moved.

Everything else is the stack people run: the same images, the proxy, the migration job, the hardening. A test holds the overlay to that, and to every rule of [ADR 0005](0005-container-images.md).

**It runs beside a developer's own stack and never touches it** (`scripts/e2e.sh`): project name `actio-e2e`, port 8090, its own volumes, removed after the run. It reads no `.env`: its passwords are made up for the run.

**A test scripts the model by typing.** The fake gained one directive for this, `[[pace: 0.1]]`: wait between the pieces of an answer. Without it an answer is there at once, and nothing could be stopped half-way or followed down the page.

**Two things are checked in every test,** whatever it is about (`apps/web/e2e/chat.ts`):

- **Nothing is asked of another site.** Every such request is refused and noted, and a test fails unless it said which to expect. One test expects one: the address of a link, after "Open link".
- **No script on the page failed.**

**What the tests cover** is what was tried by hand before, and what the component tests can't see:

| File | Covers |
|---|---|
| `conversation.spec.ts` | A first visit asks at once and reads the answer while it is written; a reload; a follow-up; New chat and Back; someone else's conversation doesn't open |
| `answers.spec.ts` | Markdown in a real browser: formulas, a table, coloured code, a drawn diagram and a broken one. HTML is not obeyed, a picture is not fetched, a link asks first and opens in a tab that can't reach back |
| `turns.spec.ts` | Stop keeps what was written; a failed answer, tried again and reworded; an answer that breaks off; reasoning shown and folded away. After each, a reload shows the same |
| `scrolling.spec.ts` | The page stays at the newest words of a long answer, leaves a reader who scrolled up 6 pixels, and follows again after the button |

**No test is run again when it fails.** A test that fails now and then is a mistake to find: in the test, or in the page.

**CI runs it as a job of its own,** beside `make check` and the quickstart, and keeps the trace of a failed run for a week.

## Measured

On a MacBook Pro (M1 Pro, 16 GB), 2026-11-14:

- **`make e2e` takes 35 to 45 seconds** when the images are built: about 20 to start the stack, 16 for the 13 tests, run side by side.
- **Running each test several times found a defect in the page.** One test failed in three runs of four: a question sent right after a failed answer named a message the server didn't have. See the second revision of 2026-11-14 in [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md).
- **With that fixed, each test six times over, two at a time as a CI runner does: 78 of 78 passed.**
- **Two mistakes were planted** in the web app, to see the tests fail: pictures let through again, and a small scroll up ignored. Each failed the one test meant for it, and no other.

## Consequences

- **Easier:**
    - a change is tried the way a person would meet it, by one command, without a model;
    - what an answer can't do is proved in the browser it would do it in;
    - the next defect of timing has somewhere to show up.
- **Harder:**
    - **a third image** to keep building, though only tests use it;
    - **`make e2e` needs Docker and a minute,** so it isn't part of `make check`. CI runs it on every push;
    - **Playwright downloads a browser** the first time: Chromium's headless build, about 90 MB. A run that shows the browser (`--headed`) needs the whole of it, about 200 MB more. The script fetches whichever the run needs;
    - **a test waits on a real page.** A test written carelessly fails now and then. The tool's own waiting is used throughout, and one fixed tolerance is explained where it stands (`scrolling.spec.ts`).
- **Not done yet:**
    - only Chromium, at a desktop's size. A phone's size comes with the mobile layout;
    - no test with a real model. The model clients have theirs (`make test-live`);
    - the model's server being away, and the limits being reached, are tested below this level only;
    - the time Actio adds before an answer's first word isn't measured here yet.
- **How to reverse it:** the tests are plain Playwright, and know the stack only by its address (`ACTIO_E2E_URL`). They would run against any other way of starting it. The overlay, the image and the script are three files.

## Revisions

### 2026-11-14: the list of conversations, and stopping a stack that was kept

**One more file of tests,** `sidebar.spec.ts`, for the list of conversations ([ADR 0018](0018-the-list-of-conversations-is-the-servers.md)):

- a conversation is listed once it was asked, and the one continued last is on top;
- a rename and a delete are still true after a reload, and a deleted conversation is gone at its address;
- a list longer than a page is read in two pages, with 31 conversations made through the API;
- leaving a conversation stops its answer;
- **one test at a phone's width,** where the list lies over the chat. "Only at a desktop's size", under "Not done yet", is no longer quite true: this one test is what the list needs, not a set of tests for phones.

That makes 19 tests, in about 16 seconds.

**`make e2e args=down` stops a stack that `ACTIO_E2E_KEEP=1` left running.**

- **What was wrong.** The script printed a `docker compose … down` command for that. It failed as printed: Compose reads the stack's two passwords even to stop it, and outside the script they aren't set.
- **Why it surfaced only now.** The printed command was never run as printed. A kept stack was always followed by the next `make e2e`, which removes what it finds before it starts. It was run for the first time while measuring for this step.

### 2026-11-14: accounts, and two more limits raised

**One more file of tests,** `account.spec.ts`, for signing up and logging in ([ADR 0019](0019-accounts-in-the-one-screen.md)). These need the whole stack more than most: a real cookie, a real password check, and the database moving a guest's conversations.

- a guest who signs up keeps their conversation, and is still logged in after a reload;
- logging out leaves nothing of the account on the page, and logging in brings it back;
- what a guest started goes along into the account they log in to;
- a wrong password is refused, and an address signs up only once, however it is typed;
- changing the password logs another browser out, and only the new password works there;
- each of the three places opens by its address, and one test runs at a phone's width.

That makes 26 tests, in about 18 seconds. Each test signs up under an address made up for it.

**The overlay raises two more limits:** sign-ups and logins per network address. The decision above raised two "because every test is a new guest, and all of them come from one address"; the same holds for accounts.

- **Not raised: password attempts per email address.** Every test has an address of its own, so it has that limit to itself, as a person would. A test of the containers' rules holds the overlay to exactly this.

### 2026-11-15: the usage limits, with a limit within reach and a model for nothing

**One more file of tests,** `usage.spec.ts`, for the usage limits in the page ([ADR 0021](0021-usage-limits-in-the-page.md)). Only the whole stack counts credits, refuses a question and names a model that costs nothing:

- a guest's meter starts empty, and has counted the first answer;
- an account asks two long questions, is told that half of its session is used, and has the third refused: with the time left, nothing more sent, and the fake under its second name to carry on with. That model answers the refused question, the counts stay as they were, and a reload shows the same counts;
- a question that leaves little room is answered as far as the room goes, and the page says that the limit is why.

That makes 29 tests, in about 18 seconds.

**The stack's two files changed for it** (`deploy/e2e/config/`). The decision above said the models file "offers the fake under the same name, `standard`"; it now offers it twice.

- **The fake a second time, as `local`,** which the plans file prices at nothing. The API then names it in a refusal.
- **An account may use 500 credits a session,** at a credit a word: two or three long questions. A guest's 100,000 are out of reach, as every other test needs. So a test of the limits signs up first, and no test has to share an allowance.
- **The smallest answer worth giving is 64 words there,** not 256, so that 500 credits can be asked something at all.
- **A test in the API's suite holds the two files to this,** so that a change to them fails there, in a second, and not here.

**The numbers in the tests are measured, with room to spare.** What a question costs on this stack is exact: the fake counts words.

- **Two questions of 40 words cost 106 and 187 credits.** The third would have 227 words to read, and 207 credits are left. With questions of 30 or of 50 words the same two fit and the third doesn't; only the share that is passed differs.
- **An answer is cut for a question of 190 to 280 words.** At 180 the whole answer fits, and at 290 the question alone is more than the plan allows. The test asks 220.

### 2026-11-16: an answer that outlives its page

Turns run apart from their requests now ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)), and what only the whole stack shows about that is tested here.

- **"Leaving a conversation stops its answer",** in the list of 2026-11-14 above, was a test of what is no longer so. It now waits for the opposite: the answer that was left is whole when its conversation is opened again.
- **One test more,** in `turns.spec.ts`: the page is reloaded in the middle of an answer, and the answer is whole afterwards. The fake model writes a word every 0.3 seconds there, so the answer takes longer than the reload.
- **The test of Stop reads as before,** and tests more than before: that the page asks the API to stop, and that the API does. A page that only stopped reading would now show the whole answer after its reload.
- **That makes 30 tests,** in about 20 seconds.
- **Not tested here:** what a shutdown does to an answer. Stopping the stack's own API in the middle of a test would take the other tests with it. The API's suite sends a real stop signal to a real server with a reader connected, and the decision's "Measured" has the container stopped by hand.

### 2026-11-17: the page reads along again

The revision above said the page "looks every second and a half" for an answer it isn't reading, and that reading along again was the next step. The page now joins the turn's stream ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of the same day), and the tests that waited for a whole answer now watch it arrive.

- **The reload in the middle of an answer** (`turns.spec.ts`): after the reload, the words written so far are on the page while Stop is offered and the last word is not, and then the whole answer. A page that only looked would show nothing of the answer until it was done.
- **Coming back from another conversation** (`sidebar.spec.ts`): the same, with Stop offered while the answer is written.
- **The answer in these two is twenty words at half a second each,** where it was twelve at 0.3. The page has to be back and reading along before the answer ends, or the join is answered 204 and the test fails on a page that did nothing wrong. Twenty words leave about eight seconds for that, which a slow runner shouldn't use up.
- **One test more,** in `turns.spec.ts`: a second tab of the same browser opens the conversation while its answer is written, reads along, and stops it. Both tabs then say that it was stopped and show the same words, and a reload shows them still. Two readers told the same thing by the server are what only the whole stack shows.
- **That makes 31 tests.**

### 2026-11-18: answers at once, and a request too large for the proxy

An account may have only so many answers being written at once, and the proxy refuses a request over 2 MB ([ADR 0023](0023-answers-that-wait-their-turn.md)). Two tests more, in `turns.spec.ts`:

- **a guest with two answers being written,** in two conversations, asks a third. It is refused in the API's words, and the question is back in the box. One of the two is stopped from its conversation, and the same question is then answered, while the other is still being written: the stop made the room. The two answers take twenty seconds each, at a word a second, where the test needs about eight;
- **through the proxy,** with the browser's own session: a body over 2 MB is answered 413, as a problem document with words for the page, and one under it, whose message is a character longer than the API takes, reaches the API and is answered 422. These are requests the page wouldn't send, so the test sends them itself, with the browser context's own requests.

The plans file of the stack gives guests and accounts what people get, two and three answers at once (`deploy/e2e/config/plans.toml`). A test in the API's suite holds it to that.

**Not tested here: the gate in front of a model's server.** The page can't choose a model, and the stack's model, the fake, has to stay without a gate: the tests run side by side, and would otherwise wait for each other's answers. The API's suite tests the gate.

That makes 33 tests, in about 20 seconds. The two new ones were run five times over, five at a time: 10 of 10 passed.

### 2026-11-19: CI runs them without Ubuntu's package archive when it has to

The job that runs these tests in CI installed the browser with `playwright install --with-deps`, which first asks Ubuntu's package archive for the system packages a browser can use. On 2026-11-19 the archive answered 503 for a quarter of an hour and more, and the job failed twice, at 12:18 and at 12:27 UTC, before a single test had run. Nothing in the repository had changed that: the other three jobs of the same run passed.

- **What the archive adds is fonts.** The job's own log says so: every library the browser needs was on the runner already, which ships browsers of its own, and nine packages of fonts were to be fetched. No test here depends on a font: they read what the page says, and pass on a laptop with other fonts.
- **So a failure of that step is a warning now, not the job's end.** The step tries the same command as before. When it fails, it says so in the run's summary and installs the browser alone. Playwright installs the packages first and the browser after, so one that failed on the packages has downloaded no browser yet.
- **Why only now:** the job has run on every push since 2026-11-14, and until this day the archive had always answered.

### 2026-11-20: a second model in the fake, which names conversations

A model writes a conversation's title now, after its first answer, and the page shows it when it arrives ([ADR 0025](0025-titles-written-by-a-model.md), revision of the same day). The stack's models file named no model for titles: the tests find a conversation in the list by its first question's first line.

- **The fake's echo couldn't name conversations.** A title is asked for with the same instructions each time and the question quoted after them, so an echo would have named every conversation alike.
- **So the fake serves a second model,** `fake-quiet`, beside `fake-chat`. It says nothing by itself: its reply has no text, and ends as a finished reply does. Every directive works for both models.
- **One more directive, `[[say: Flat tyres]]`,** for the quiet model: the reply's text. Several are joined by a space. The model that answers leaves it out of its echo, like every directive. The request for a title quotes the question, directives and all, so a test names its conversation by typing.
- **The stack names a model for titles now:** `namer`, the quiet model, priced like `standard`, since a model that costs nothing is offered at a usage limit. Its conversations keep their first line, as the tests need, unless a question says otherwise. The worker waits for the fake to be healthy, as the API does, and a test of the containers' rules holds the overlay to that.
- **One test more,** in `sidebar.spec.ts`: a question that carries `[[say: Flat tyres]]` is listed by its first line while its answer is written, then by `Flat tyres` with nothing touched, and after a reload still.
- **That makes 34 tests.** The other 33 didn't change.

### 2026-11-26: the gate in front of a model's server is tested here too

The revision of 2026-11-18 said: "**Not tested here: the gate in front of a model's server.** The page can't choose a model, and the stack's model, the fake, has to stay without a gate: the tests run side by side, and would otherwise wait for each other's answers."

The names the fake had are still without a gate, for that reason. It is offered once more, as `queued`, on a provider of its own behind a gate that lets one answer through at a time, and `waits.spec.ts` gives each of its requests for a turn that name on their way out, as the tests of the stack's other models of one purpose do. An answer asked there while another is written waits its turn, and the page says behind how many, also after a reload. Another run of the same test may be at that gate, so the test counts on no number the page says, and waits long enough for the other run's answers. The reasons and the rest are in [ADR 0023](0023-answers-that-wait-their-turn.md), revision "a turn says that it waits, and behind how many answers".

### 2026-12-01: the fake signs a call and ends a stream with an error, and a key's number is the pace's burst

Two cases of the developer gateway were left untested here because the fake model couldn't show them: a thought's signature that travels with its call ([ADR 0038](0038-a-thoughts-signature-travels-with-its-call.md), "What it leaves": "no end-to-end test: the fake model makes no signature"), and a provider's refusal of an answer for its use of tools ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a provider's refusal of an answer for its use of tools is read where it comes", "What it leaves"). And of the gateway's own limits, the test of a key's pace had stopped holding the pace exactly ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md), revision of 2026-11-29).

**Two directives more in the fake** (`packages/fakellm`). Each is a directive, and not a control API, for the decision's reason: the fake keeps no state between requests, so the tests run side by side, and a test scripts a request by what it sends.

- **`[[signature: c2lnbmF0dXJl]]`** gives the call scripted before it that thought's signature, as the Gemini API's OpenAI-compatible layer gives one: `extra_content.google.thought_signature` on the call, in a stream on the call's opening fragment alone. Any text that isn't empty, once a call: one with no call before it, or a second for the same call, is the fake's 400. It counts for nothing. After a tool's result, the echo names the signatures the request's earlier answers sent back, in their order, `Echo: 18 degrees Signed: c2lnbmF0dXJl`: what a client sent back is seen in the reply, and nothing is kept. Without any, the reply is as it was.
- **`[[error: tool_use_failed]]`** ends a streamed reply, after its reasoning, its words and its calls, with an error in the place of its finish, as Groq's layer refuses an answer it has written: a line `event: error`, then the error with that code, `type` `invalid_request_error`, `failed_generation` quoting the words the stream carried, and `status_code` 400; no finish reason, no usage, no `[DONE]`. Not streamed, it is a 400 with that code, as Groq answers a whole request it refuses. With `[[drop: N]]`, the N tokens come, and then the error. Any other code reads to the API as an answer that broke off, which counts against its model's breaker ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)), and `standard` is every test's model: so the tests send that code alone.

**One more name for the fake, `signed`,** on the fake's own provider, the one model of the stack's file with `thought_signatures = true`. It is last in the file, so that the rows of the page's menu of models that the picker's test walks are where they were, and priced like `standard`, so that it isn't offered at a usage limit. A test in the API's suite holds the file to that.

**Four tests more,** in `gateway.spec.ts`, each with OpenAI's JavaScript SDK as a program uses it:

- **a signed call:** a call `signed`'s server signed comes to the program with its `extra_content`, whole and in its stream's chunk, and the message the SDK gave, handed back with the tool's result, takes the signature back to that server. `standard`, the control, gives the program the same member, the model's client reading it always, and its server is sent none: `Echo: 18 degrees`, exactly;
- **a call that came without one** goes back to `signed`'s server with Google's stand-in, `skip_thought_signature_validator`;
- **the refusal with a call required,** on `standard`: the 502 of a call not made, whole and streamed, `param` `tool_choice`, with the sentence that what the model wrote was counted, `x-should-retry: false`, and nothing of what the model wrote;
- **the refusal with no call required,** on `standard`: whole, the 502 of a model that failed, counted, with the header, and streamed, the words as far as they came and then that error as the stream's last event, never the words of an answer that broke off.

Each of the four refusals is one request more on its key, and more credits, by Actio's guess: 113 for each of the two with the tool and 39 for each of the two without, as measured on this stack, 304 of the 500 credits an account has a session there. So they are two tests, each with an account of its own, which use 226 and 78 of them: an account at its limit is refused for that instead.

**The stack's number of chat completions a key may have under way at once is the pace's burst,** `key_answers_at_once = 20` for accounts, where it was 10 (`deploy/e2e/config/plans.toml`). With 10, the test of the pace's 22 at once met the number too: of the twenty past the pace "ten or more are answered and the rest refused for the number", where all twenty had been answered. Why 20:

- two accounts on two plans, one for each test, would take the stack's command line (`make plan`) from inside a test, and the tests know the stack by its address alone ("How to reverse it", above);
- a number above the pace's burst is reached only by the pace's refill, a token every three seconds, with every answer before still under way; one below it is met by the test of the pace;
- equal to it, no more than the 20 past the pace are ever under way. So the test of the pace holds the pace alone, 20 answered and 2 refused for it, each with its wait of 1 to 3 s, exactly, as before the number was there. And the test of the number reaches the number by the pace's own refill: 20 slow answers, streamed, each under way for twelve seconds, 19 asked at once and, once their streams have begun, one more by itself; a 21st, which is refused for the number, with no wait said, once it is past the pace, and where the pace refuses it first, with its wait, is asked again once that wait is over, waited out for real; the 20 are written to their ends, and one more is answered after them, the pace having had its tokens back by then;
- **the price:** that test's answers take 12 s, where they took 3.5 s, and it holds twenty requests open at the fake for that long. An answer there is thirteen pieces of the fake's, a second apart: the opening piece, ten of words, the finish and the usage, which the API always asks a model's server for.

**The long answers' wait.** `code.spec.ts` waits for each of the two answers of `codeAndThenMore`, a block of code of 40 or 60 lines and then 100 lines of words, up to 20 s, before `chat.answered()`, as `context.spec.ts` does for its long one, and gives a test that asks for them 60 s, so that both waits fit in it: on a busy machine one of them took 5.04 s, past the 5 s that Playwright's own look waits, and the test failed once.

**That makes 112 tests.** "That makes 34 tests", the revision of 2026-11-20's, was the last count here; the records of later steps added the others. And `make e2e` takes about two minutes now, where the decision measured 35 to 45 seconds.

**Measured,** on the machine of the decision, 2026-12-01, from 21:00 to 22:15 UTC:

- **`make e2e` on the tree as it is committed:** 112 passed, in 1.3 minutes of Playwright's and 116 s for the whole command, its images built; and the 112 once more on the stack kept from it, in 1.6 minutes. The test of the number takes 14 to 19 s, and that of the pace 1 to 3 s.
- **The two tests of a key's limits ten times over, all at once:** 20 of 20 passed.
- **Beside a model held in Ollama's memory,** which is how `code.spec.ts` had failed: `make e2e` again, 112 passed, in 1.9 minutes of Playwright's and 133 s in all.
- **What the test of the number's first two forms met,** each of which failed once:
    - asked as 21 at once, with the one refusal's wait waited out, it failed in 1 run of 23: the refusal said a second, and the request was refused for the pace again after it. That is the rate limiter's doing, found by this test, measured and left for a step of its own ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of this day), and why the last of the twenty is asked by itself;
    - asked as it is now but with the 21st held to a refusal for the pace first, it failed in 1 run of 11: on a busy run the twenty took more than the 3 seconds after which the pace's token is back, and the 21st was refused for the number at once. So the test counts on no refusal for the pace;
    - as it is, it passed in each of 17 runs.
- **Mistakes planted on purpose,** one at a time in a scratch copy of the tree:
    - 32 in the fake's two directives and in the stack's two files, with the fake's tests and the API's tests of those files run after each: each failed a test;
    - 15 on a stack built from the copy, with `gateway.spec.ts` run against it: the stack's `signed` not marked and its default model marked too, the model client never writing a signature back, writing one to every model, or never reading one, the gateway leaving one out of an answer or dropping one a program sends back, a refusal not counted, with a call required and without, one answered as the model's failure where a call was required, the client reading it as an answer that broke off, the stack's number at 21 and at 10, its pace at 21, and the place taken before the pace. Each failed the test meant for it, and the four of the limits again against the test of the number as it is now.

### 2026-12-02: the test of a key's number asks its twenty at once

The revision above has the test of the number ask its twenty slow answers "19 asked at once and, once their streams have begun, one more by itself": the rate limiter could refuse the request that would take a bucket's last token, with the token still free, when a burst's requests reached it in another order than they arrived in. It no longer can, of requests that reach it within a minute of arriving: a bucket judges such a request at the moment it was last written at, when the request arrived before that ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of this day). So the test asks its twenty at once, all of which pass the pace, and then its 21st, as before. Nothing else of the test changes.

### 2026-12-02: a model passed over for its room, and a provider's own wait, are tested here too

Two rules of which model is asked had no test here: a model passed over for a request larger than its room ([ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md): "The end-to-end stack's file names none either", of `tokens_a_minute`), and a provider's own wait, kept until it is over ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision "a provider's own wait is kept, and until it is over its model has no budget": "no end-to-end test"). And the test of a question refused for now couldn't say which of its questions is refused ([ADR 0021](0021-usage-limits-in-the-page.md), revision "a refusal for now is counted down", "Known, and left").

**Two more names for the fake** (`deploy/e2e/config/models.toml`), after `signed`, so that the rows of the page's menu of models that the picker's test walks are where they were, and each priced like `standard`, so that neither is offered at a usage limit. Each is on a provider of its own, at the fake's address:

- **`narrow`, which takes 5,000 tokens a minute** (`tokens_a_minute`), in a window of 8,192, and names `standard` to stand in for it. Its room for one request is the smaller of the two, 5,000. Its own provider, because those tokens are a figure of its budget too: on the fake's, it would share one budget with `standard`, `local` and `signed`, which are the same model there, and the four would have to state the same figures;
- **`throttled`, with no limit stated and nothing to stand in for it.** Its own provider, because a provider's own wait and a breaker are kept for each model on a provider (`catalog.build`, by the provider and the model's name there): on the fake's, a wait told to it would be `standard`'s too, and the other tests' questions to that model would be refused for now until it was over. Nothing stands in for it, because the fake does what a question's directives say under whatever name it is asked: a stand-in asked the same question would be told to wait as well.

**What `narrow`'s 5,000 was chosen by,** computed with the repository's own code, Actio's guess at a prompt (`actio_llm.prompt_tokens`) with the instructions (`actio.chat.context.instructions`), whose date changes the guess by a few tokens:

- the test's long question, asked first and alone in its conversation, is 6,472 tokens by the guess on this day, 6,470 to 6,474 by the date: over `narrow`'s 5,000 by about 1,470, and under `standard`'s 8,192 by about 1,720;
- its short question, "Name a bike part.", is 67 by the guess that day, 65 to 69 by the date, and 34 by the fake's count, which counts a word a token: 29 read and 5 written.

**The long question is digits:** "Which of these frame numbers is here twice?" and 640 numbers of ten digits, 7,083 characters. A digit is a token to Actio's guess, and a word is one to the fake: so the request is large to Actio, and the echo short, 649 tokens, which `standard`'s longest answer of 2,048 doesn't cut.

**Its tokens a minute are a budget too, and the test is written around that.** Of 5,000 Actio keeps to 4,500 (`KEPT_PERCENT`), and 75 come back a second. The long question takes none, being passed over for its room; the short one takes 67 while its answer is written, by the guess, and 34 once it has ended, by the fake's count, which are back in half a second. The suite runs the test once. A repeat that asks more than about two short questions a second, for longer than the 4,500 last, spends them: `narrow` is then asked after `standard` ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision "a turn is refused for now …"), and the test's short question fails (worked out; what was seen is under "Measured").

**The long question is asked first, for that budget's sake.** A request larger than a budget's whole size fits it only while it is full (`budget.lua`), and every question over `narrow`'s room is over the 4,500 kept. So in the half second after the short question, the count says that `narrow` has no budget left for the long one. A stack whose rule of the room was broken would then ask `narrow` after `standard`, for its budget; `standard` would answer, and the test would pass with the rule broken. Asked while the budget is full, such a stack asks `narrow`, which answers under its own name, and the test fails. The test's first form asked the short question first, in one conversation; the review found this by reading, and a planted mistake then showed it (see "Measured").

**`room.spec.ts`,** one test. It chooses "Narrow" in the picker and asks the long question: answered by `standard`, the record's `answered_by` "standard" under `model` "narrow", "answered by Fake model in place of Narrow" under the answer, and the meter under the box the turn's figure "of 8,192 tokens", the stand-in's own window. Then, in a new chat, the short question, which `narrow` answers itself: the record says `model` and `answered_by` "narrow", the line under the answer "answered by Narrow", and the meter "of 5,000 tokens", the room that `GET /api/models` says as the model's window. That is the control: the same server answers under either name, so the long question's record shows that `narrow` wasn't asked for it. The figures are read from the records, as `stand-in.spec.ts` reads them.

**`own-wait.spec.ts`,** one test, given 90 seconds. It chooses "Throttled" in the picker and asks `[[fail: 429]] [[retry-after: 10]] Name a bike part.`: the fake refuses with a wait of 10 seconds, the turn fails, and the API keeps the wait for the model. In a new chat the next question is refused for now, before any model is asked: 429, a `Retry-After` of 5 to 10, the same `retry_after` and `model` "throttled" and no `window`, the page's notice with its timer, the question back in the box, no conversation's address, and in the guest's list the one conversation of the question that failed: a first question that is refused leaves nothing behind. The time left goes down; the picker's row of Throttled says "At its provider's limit for under a minute" before its cost; the notice goes by itself when the wait is over, and the question in the box is then sent and answered by `throttled` itself.

- **Why 10 seconds:** Actio keeps a wait only when it is longer than the 2 s the walk waits out itself, and the test's next question has to arrive while it runs. It arrives a second or so after the fake's refusal; 10 s leave five for a slow machine, past which the test fails at the refusal's least wait, and cost the suite about 12 s of one worker.
- **Why it needs its model to itself:** a run that passes leaves no wait behind, having waited its own out, and a wait a failed run left on a stack kept running is waited out before the test brings its own about. But two runs of it side by side meet each other's waits: the second's refusal replaces the first's wait, and an answer of one can end the other's. So no other test asks `throttled`, and a repeat of the test runs one at a time: `make e2e args="own-wait --repeat-each 5 --workers 1"`.
- **The title's request doesn't carry the refusal to `namer`.** A conversation's title is asked for after its first turn that completes ([ADR 0025](0025-titles-written-by-a-model.md)), and the request quotes the first question of the branch the conversation shows, directives included (`actio.chat.titles`): `[[fail: 429]] [[retry-after: 10]]` quoted there would have the fake tell the worker's `namer` to wait. The page doesn't come to that: the fake refuses such a question under whatever name it is asked, so its turn doesn't complete, and a question asked after it takes its place in the branch (`send` in `components/chat/chat.tsx`), as `turns.spec.ts` shows of a failed one. The step's brief took this for a risk, and asked for the new chat on its account; read again in the page's code, it is none, and the new chat is there for what it shows.

**`no-budget.spec.ts` requires what the count guarantees in every state.** It still asks until a question is refused with ten seconds or more of its wait left, since the count of `rationed` lasts a minute in the stack's Valkey and the picker's test asks the same model beside it. Now a question asked right after one it had answered is refused, not answered, and for nearly the whole minute, 50 s at the least: the answered question took the minute's one request a moment before, a request is given back only after the connection to a model's server failed, which an answered question's didn't, and the bucket goes no lower than empty, so no wait is over 60 s. Two answers in a row fail the test, with a message that says so. What it still can't say: which of its questions is refused, since the first may be, for the rest of a minute taken before the test began, with any wait up to 60 s; and on a stack kept running it may still wait out up to ten seconds of an earlier run's minute.

**Options weighed and not taken:**

- **For a fresh count of `rationed` at each run:**
    - **a spec that deletes the count's key in the stack's Valkey.** It would reach around the stack with `docker exec`, and need the stack's project name and Valkey's password, where the suite today needs the stack's address alone (`ACTIO_E2E_URL`); and a run beside it would have its count deleted under it;
    - **a provider's name of its own for each run.** The models file is read once, when the stack starts.
    - Chosen: the test requires what the count guarantees in any state. So a stack kept running still has it wait out up to ten seconds of an earlier run's minute.
- **For the room, a small `context_window` in place of `tokens_a_minute`:** no budget and no state, and a question of a few hundred words would do. Not taken: `tokens_a_minute` is what an installation states for a cloud model (Groq's 8,000, [ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md)), and the key had no test through a real stack.
- **For the provider's wait, a test that holds beside another run of itself,** by asking until it meets each state, as the budget's does: every step would take either outcome, and the test could no longer say which question is refused. Chosen: a model it has to itself.

**Known, and left:** a model told to wait that a stand-in answers for meanwhile, "asked after those that have" ([ADR 0030](0030-the-providers-budgets-are-counted.md)), has no end-to-end test: it needs a directive that fails under one model's name alone, which the step after this one adds for the breaker.

**That makes 114 tests.**

**Measured,** on the machine of the decision, 2026-12-02, from 10:55 to 12:00 UTC, on end-to-end stacks built from this tree unless it says otherwise:

- **`make e2e` on the tree as it is committed, twice:** 114 passed each time, in 1.4 and 1.6 minutes of Playwright's and 110 and 120 s for the whole command, its images built. `own-wait.spec.ts` took 12.4 and 13.0 s, `room.spec.ts` 4.4 and 10.0 s, and `no-budget.spec.ts` 2.2 and 2.4 s.
- **Each of the three repeated, on a stack kept running:**
    - `room.spec.ts` 200 times, five at a time: 200 passed, in 1.6 to 11.0 s each, 4.4 s on average;
    - `own-wait.spec.ts` 20 times, one at a time: 20 passed, in 11.0 to 11.5 s each;
    - `no-budget.spec.ts` 40 times, one at a time: 40 passed, 39 of them in about 2 s and one in 10.3 s, waiting out the end of an earlier run's minute; and 45 times, three at a time: 45 passed, three of them after such a wait;
    - `no-budget.spec.ts` and the picker's test of the same model, ten times each, side by side: 20 passed;
    - the three, one after the other, ten times: 30 passed.
- **`own-wait.spec.ts` side by side, which it isn't written for,** six runs, three at a time: 4 failed. Two at the last question, refused again for another run's wait. And two at a wait of 11 s, named where the fake had said 10: what is left of a wait is counted from a request's arrival, and a question that arrived before another run's refusal was noted, and was judged after it, is told the wait and the time between (seen twice; the reason read in `start_turn` and `asked_through`, and left for a step of its own).
- **What the room test's first form let through.** With "no model is passed over for its room" planted in a copy of the tree (`Chain.asked_with` taking every ready model for one with room), the first form, its short question first, passed 20 runs of 20, one at a time. The test as it is fails on that stack, at the long question's record.
- **Whether a repeat spends `narrow`'s minute was not seen.** With 14 browsers at once, this machine left answers waiting past the tests' own waits from the first runs on: 11 of 249 runs had passed when it was stopped, which says nothing of the budget.
- **Mistakes planted on purpose,** one at a time in a scratch copy of the tree:
    - 16 in the stack's two files, with the API's tests of those files run after each: `narrow` on the fake's own provider, with 9,000 tokens a minute, in a window of 4,096, with nothing to stand in for it, for nothing, under the default model's title, and behind a gate of one; `throttled` with a stand-in, on the fake's own provider, stating a limit, at half the price, under another model's title, at the port nothing listens at, and as the quiet model; the default model's window at 6,000; and a model put before the two. Each failed a test;
    - 14 on a stack built from the copy, with the spec meant for each run against it: no wait of a provider's kept, a turn's start not reading the waits, a wait kept twice as long and a quarter as long, the fake's 429 naming a second whatever it was told, the list of models not reading the waits, and a turn that is refused for now committed first; no model passed over for its room, a room that is the window alone, the list saying the window where the room is smaller, and `narrow` without its tokens a minute and without its stand-in; and a budget that takes one more than is kept, in the code and in the stack's file. Each failed its spec.
- **The review,** by a reviewer that had not seen the build, once, and once more for what changed after it. The first read found two things that had to be fixed, the room test's order (above) and that the API's test of the file held nothing of `narrow`'s own window, and four smaller ones: two figures of the budget said as divisions, where the count's look allows another number; the default model's window, which the long question has to fit, held by no test; two sentences that a failed connection makes untrue; and the timer read after the picker's row, late enough to be gone on a slow run. The second read found four more of wording, one of them that the test said a refused first question leaves no conversation and held only that the page has no address: it now reads the guest's list. Neither read found the claim about the title's request (above): the supervisor found it reading the diff against the page's code.

### 2026-12-02: servers that fail are tested here too

Three rules of which model is asked had no test here, because the fake does what a question's directives say under whatever name it is asked: a model that stands in, asked the same question, fails the same way.

- **A model that keeps failing is asked after the model that stands in for it, for a while:** the circuit breaker, [ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md), whose "Known, and left" says "no end-to-end test opens a breaker: the fake's `[[fail: …]]` fails its stand-in too, which is asked the same question".
- **A model its provider told to wait is answered for by its stand-in meanwhile,** asked after those that have budget: [ADR 0030](0030-the-providers-budgets-are-counted.md), revision "a provider's own wait is kept, and until it is over its model has no budget", whose revision of this day, "a provider's own wait has an end-to-end test", says "a model told to wait that a stand-in answers for meanwhile, asked after those that have, has no such test yet", and the revision above, under "Known, and left": it "needs a directive that fails under one model's name alone, which the step after this one adds for the breaker".
- **A model whose server takes a question and doesn't begin its answer is given its seconds, and its stand-in answers:** `begins_within_seconds`, [ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a model is asked once more, and a server says how long it may take to begin", which left "the end-to-end stack's file … unchanged": no model of it stated the key.

**One more directive in the fake, `[[only: fake-frail]]`** (`packages/fakellm`): the message's other directives are kept to the model served under that name.

- **Asked under that name,** the fake does what the message's directives say, as before.
- **Asked under any other,** it answers as if the message had none: the echo of the text, with the directives left out as ever, and from `fake-quiet` nothing, its `[[say: ...]]` not applying either. That holds for every other directive of the message, before it and after it.
- **The name is one the fake serves, given once:** one it doesn't serve, an empty one, and a second `[[only: ...]]` in one message are each its 400, as every directive that can't be read is, so that a typo in a test fails the test. And every directive is read under every name: one that can't be read is the 400 also where the fake is asked under another name.
- **After a tool's result no directive applies,** as before. What a reply counts is as for any reply: every word of the message read, and the words of the reply made.
- **Why a directive, and not state,** for the decision's reason: the fake keeps no state between requests, so the tests run side by side, and a request is scripted by what it sends. The fake sees nothing of Actio's own names for its models: where a model and the one that stands in for it have different names on its server, that name is what tells their two requests apart there, so the rule goes by it.
- **Tests,** in `packages/fakellm/tests/test_chat.py`, whole and streamed, with the name given before the other directives and after them: under another name, every directive that changes what a reply says or whether it comes, a 503, a 429 with a wait of 10, a refusal of 400, reasoning, a call and one with its signature, an error that ends a stream, a stream cut off and `[[say: ...]]`, each answered as the plain question is; under the name, the 503 and the 429 as they say, and reasoning, the call with its signature and `[[say: ...]]` as without the name. And a delay and a pace by what the script says (`read_script`), not by a duration; the quiet model under its own name and another's; what a reply under another name counts; each mistake, an empty name also on a fake started to serve one, and a directive that can't be read under a name other than the one given; a tool's result; and that a failure under a name leaves nothing behind for the request after it, under that name or another.

**Three more names for the fake, and three more models** (`deploy/e2e/config/models.toml`), after `throttled`, in this order, so that the rows of the page's menu of models that the picker's test walks are where they were. Each names `standard` to stand in for it, has the default model's window of 8,192 and longest answer of 2,048, can't reason, states nothing of a budget, has a title of its own, and is priced like `standard`, so that none is offered at a usage limit:

- **`frail`, "Frail", the fake under `fake-frail`, on the fake's own provider.** A breaker is kept for each model on a provider by its name on the provider's server (`catalog.build`), so this one is its own, and not `standard`'s, which every other test asks.
- **`limited`, "Limited", the fake under `fake-limited`, on the fake's own provider,** for the same reason: a provider's own wait is kept the same way as a breaker, so a wait told to it isn't `standard`'s, whose questions would otherwise be refused for now while it ran.
- **`stuck`, "Stuck", the fake under `fake-stuck`, on a provider of its own, `fake-stuck`, at the fake's address, which gives its server 3 seconds to begin an answer** (`begins_within_seconds = 3`), where no other provider of the file states one: the time is a provider's key, and on the fake's own provider every model there would be given 3 seconds.

**The fake serves five names,** its two and those three, by a command the overlay gives it (`compose.e2e.yaml`), the image's own staying as it is: a name the models file asks the fake for that the fake isn't started to serve is a model whose server says it hasn't got it, never asked itself, and its test would wait in vain for the list to give a question to it first (worked out). Nothing held the two files together; a test in `deploy/tests/` now holds every name a model of the file has on the fake's server to the names the fake is started with, a provider being the fake's by the host and the port of its address, and holds the fake's command to the image's own with those names after it. The API's tests of the two files hold each of the three as above: the names on the server, theirs alone; `stuck`'s provider, its own, with 3 seconds to begin and the client's 300 for a whole answer; the titles, none another model's; the prices; and the file's last six names.

**Each of the three tests needs its model to itself,** which no other test asks, and a repeat of one runs one at a time, as `own-wait.spec.ts`'s first does, each spec saying so with the command in its head comment. Each chooses its model in the page's picker, and begins by waiting until `GET /api/models`, read with the page's session, says that a question to its model is given to that model first (`asked_first`, `untilAskedFirstItself` in `e2e/models.ts`): at once on a fresh stack, and on a stack kept running for as long as a run of it that was cut off left a breaker open, 30 s, or a wait running, 10 s, 45 s at the most. Then a plain question, which the model answers itself, and in `limited`'s and `stuck`'s tests a second one, for the breaker's sake (below): the control, and the conversation's first question, which its title's request quotes, so that no directive reaches `namer` (`titles._first_question`); and a directive of `[[only: ...]]` that did would have `fake-quiet`, asked under its own name, say nothing, as for any question (worked out from the rule). All of a test's questions go in that one conversation. Who answered is read from the turn's record (`model`, `answered_by`) and from the line under the answer: "answered by Frail", "answered by Fake model in place of Frail".

**`breaker.spec.ts`,** one test, given 180 seconds. After the control, it asks `[[only: fake-frail]] [[fail: 503]] Name a bike part.` until the list says that a question to `frail` is given to `standard` first, each answered by `standard` in `frail`'s place, as the record and the line under the answer say. While the breaker is open, Frail's row in the menu says "Fake model answers for now." before its cost, and a plain question, the control's own, is answered by `standard` in `frail`'s place: that is what shows the breaker, since the fake fails nothing there. The wait then ends by itself: the list says `frail` again, and a plain question is answered by `frail`, the list still says `frail` after it, and the row says its cost alone.

- **Ten failing questions at the most:** half of the 20 calls a breaker keeps, so that with the last ten of them failures, half or more of the calls kept have failed, whatever else was kept, and it opens at the tenth at the latest. On a fresh stack the fourth opens it, after the control's answer: five calls, four failed. After a run that passed, which left the answer that closed it kept, the third: five calls, three failed. A stack kept running may have kept other calls, so the test requires no least number.
- **The wait, 20 seconds at the least and 40 at the most:** from the read of the list that first said `standard`, timed as its answer came, to the first read that says `frail` again, timed as it was sent, by the test's own clock: so a slow read makes the least time held shorter than the server's, never longer. The breaker's first wait is 30 seconds, and the first read comes a moment after the opening; ten seconds are for a slow machine, either way. The looks at the list end 40 seconds after that first read, however long the row and the question between took: a breaker that keeps a model last for much longer than its 30 seconds fails the test.
- **The whole cycle, and its price:** 32 to 35 seconds of one worker, 30 of them the breaker's.

**`own-wait.spec.ts`'s second test,** given 90 seconds. After the control, asked twice, `[[only: fake-limited]] [[fail: 429]] [[retry-after: 10]] Name another bike part.`: the turn is a 200, answered by `standard` in `limited`'s place, and right after it the list says that a question to `limited` is given to `standard` first. A plain question meanwhile is answered by `standard` in `limited`'s place, where without the wait kept `limited` would answer it, as it did the control; and Limited's row says "Fake model answers for now." before its cost, the last of what has to come inside the wait, a few seconds after the refusal. The list says `limited` again 5 seconds or more after it first said `standard`, as the first test holds a wait's least, and within 15 seconds of that same read, the wait and five for a slow machine, as the first test waits `wait + 5`: the looks at the list end then, however long the question and the row between took, so that a wait kept much longer than the fake named fails the test; then a plain question is answered by `limited` itself. The file's head comment covers both tests: the first with nothing to stand in for its model, this one with a stand-in.

**`stand-in.spec.ts`'s second test,** given 60 seconds. After the control, asked twice, `[[only: fake-stuck]] [[delay: 30]] Name another bike part.`: the fake takes the question under `stuck`'s name and holds its answer back; after the 3 seconds its server is given, the model client gives up on it, and `standard`, asked next, answers, waited for 15 seconds, half of the fake's 30. The turn's record holds the time, both moments the server's: its first word, `first_word_at`, came 2.5 seconds or more after `started_at`, and under 13. Under 2.5, the model wasn't given its seconds, or wasn't asked first; the 3 seconds are counted by another clock than the two moments, the model client's event loop from the moment the request was sent, hence 2.5. A plain question is then answered by `stuck` itself. The record has both moments for an answer a stand-in wrote: `first_word_at` is taken when the first piece of the answer is taken, whichever model of the walk wrote it (`actio.chat.answering.answer`), as read in the code (and as "Measured" says of the run). The file's head comment covers both tests: a server that refuses the connection, whose model is never ready and is passed over without being asked, and one that takes the question and doesn't begin.

**What each run leaves, and why repeats hold** (worked out, from `actio_llm.breaker`):

- `frail`: its breaker closed, with the answer that closed it kept;
- `limited` and `stuck`: each run is two answers, a failed call, an answer, and a run cut off is the beginning of that. So every failed call a breaker keeps has two answers right before it, but one whose answers it no longer keeps, the oldest of the 20 or one of half an hour ago. A breaker opens at a failed call when it keeps five calls or more and half or more of them failed. With one or two failed calls kept, half of five is not reached; with f of them, three or more, it keeps 3f − 2 calls at the least, more than twice f. So their breakers don't open, over any number of runs whose plain questions the model answered, one at a time, whether or not a run was cut off;
- why two answers, and not one: with one, a run cut off after its failed call leaves an answer and a failure, and the third such run in a row has three failures among six calls, half of them, which opens the breaker under a run that did nothing wrong. A test that fails at the same step each time, as one does while its fault is looked for, is such a row;
- a run cut off in the middle can leave `frail`'s breaker open or `limited`'s wait running: the wait at each test's start is for that.

**Options weighed and not taken:**

- **A provider of its own for `frail` and for `limited`:** not needed. Their names on the fake's server are their own, and a breaker and a wait are kept by that name on its provider.
- **A test of the breaker that stops once the breaker is open:** it would leave the breaker open on a stack kept running, and would show nothing of the wait's end by the real clock. Chosen: the whole cycle, 30 seconds of waiting, 32 to 35 of one worker.
- **For a server that hangs, a model at an address of the stack's `models` network that nothing has,** which hangs the status check, as the backlog proposed. Measured on a throwaway stack: one look at the list of models in each 17 seconds took 2.02 s (4 of 108 looks, one every half second, the median 12 ms), and the specs that wait for the list took 3 to 5 s where they take half a second (the suite's tests' times summed 380 s against 349 s, one run each, 114 passed both times); and the overlay would pin the network's subnet. Chosen: a server that takes the question and doesn't begin, under one model's name, which costs the other tests nothing. The status check's own time limit is the API's tests' (`test_catalog.py`).

**Known, and left:**

- **A run of `breaker.spec.ts` cut off while its breaker is open, or of `limited`'s test while its wait runs,** leaves that for the next run, which waits at its start for 45 seconds at the most.
- **A run in which a model's own plain question fails** is a failed call with no answers of its own before it, and the reasoning above doesn't cover it: as `stuck`'s would be on a machine so slow that the fake's first line took over 3 seconds, or on a stack whose fault a test has found. Such runs in a row open the model's breaker, as they would any model's. And where the next run's first question, the one request a breaker lets try the model once its wait is over, fails again, the breaker is open for a minute more, longer than the 45 seconds a test waits at its start: that run then fails there, saying that the list never gave its model a question first, and not at the fault (worked out).
- **The three tests count on the default model answering.** Were its own breaker open, every model of a chain would be failing, and such a chain is asked in its own order ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)): `frail` would stay first with its breaker open, and `breaker.spec.ts` would wait in vain for the list to say `standard`. A run of the suite has the fake fail the default model four times, twice in `turns.spec.ts` and twice in `gateway.spec.ts`, and a breaker opens only when half or more of the calls it keeps, five to twenty, have failed: whether a run opened it is under "Measured".
- **Two runs of one of the three side by side** count in one breaker or meet one wait, which the tests are not written for: a repeat runs one at a time.

**That makes 117 tests.**

**Measured,** on the machine of the decision, 2026-12-02, from 12:25 to 14:00 UTC, on end-to-end stacks built from this tree unless it says otherwise:

- **Before any of it was written,** on a stack built from a copy of the tree with a sketch of the directive and the three models, each asked through the developer gateway, whose answer names the model that wrote it:
    - `frail`: after one answer, the fourth failing question opened its breaker, and the list gave its question to it again 30.5 s later; in a second round right after, the third opened it, and 30.2 s;
    - `limited`, three rounds: the list gave its question to it again 10.3 to 10.4 s after the question the fake refused;
    - `stuck`, three rounds: `standard`'s answer came after 3.02 to 3.04 s, and `stuck`'s own to the next question in about 20 ms;
    - the suite as it was, 114 tests, against that stack with three more models on offer: 114 passed.
- **`make e2e`, three times,** the last on the specs as they are committed: 117 passed each time, in 1.2 to 1.3 minutes of Playwright's and 93 to 118 s for the whole command, its images built. `breaker.spec.ts` took 32.7 to 34.9 s, `own-wait.spec.ts`'s second test 11.5 to 11.9 s, and `stand-in.spec.ts`'s second 4.2 to 4.6 s.
- **Whether a run opens the default model's breaker:** the API's log of the first of those runs, kept for it, has `frail`'s breaker open and close, once each, a wait noted for `throttled` and one for `limited`, and no line of any other breaker.
- **Each of the three repeated, one at a time:**
    - as its head comment says it, a stack built for each: `make e2e args="breaker --repeat-each 5 --workers 1"`, 5 passed; with `own-wait`, both of its tests, 10 passed; with `stand-in`, both, 10 passed;
    - on a stack kept running: `stuck`'s test 20 times, 20 passed, in 4.2 to 4.8 s each; `limited`'s 10 times, 10 passed, in 11.3 to 11.8 s; the breaker's 3 times, 3 passed, in 32.1 to 32.2 s; and the three files once, their five tests side by side: 5 passed;
    - that stack's log, after 21 runs of `stuck`'s test, 11 of `limited`'s and 4 of the breaker's: `frail`'s breaker opened and closed four times, "4 of its last 5 requests failed" the first time and "3 of its last 5" each time after; a wait was noted for `limited` 11 times; and it has no line of `limited`'s breaker or of `stuck`'s;
    - its database, of `stuck`'s turns: the 21 that `standard` answered had their first word 3.01 to 3.06 s after they began, and `stuck`'s own 63 answers began after 13 to 95 ms, of the 3 s its server is given.
- **Two answers before a failed call,** where the reasoning above says worked out:
    - rows of runs played on `actio_llm.breaker.Breaker` itself, each run one answer or two, a failed call and an answer, half of the runs cut off after any of those, the runs seconds to forty minutes apart: 20,000 rows of 60 runs each. With one answer first the breaker opened in 2,281 of them, at a row's third run at the earliest; with two, in none;
    - through a stack, its API made anew first, `stuck` asked as its test asks it and every run cut off after its failed call: with one answer first, the list gave its question to `standard` after the third run; with two, after none of six.
- **Mistakes planted on purpose,** one at a time in a scratch copy of the tree:
    - 10 in the fake's directive, with the fake's own tests run after each: the directives applying under every name; under another name, the quiet model still saying what it was told, a delay and a pace, a scripted failure, a call with its signature, and reasoning with an error event and a stream cut off, each still applying; the directives not applying under the name itself; a name the fake doesn't serve taken; a second name replacing the first; and an empty name taken where the fake serves one. Each failed a test. An eleventh failed none, and is none: the seconds of a 429's wait kept under another name, where no 429 comes to say them;
    - 20 in the stack's files, with the tests of those files run after each: `frail` under the default model's name on the server, and `limited` under `frail`'s; each of the three with nothing to stand in for it; `stuck` given 30 seconds, on the fake's own provider, stating a budget, and at half the price; `frail` on `stuck`'s provider, able to reason, and for nothing; `limited` under `frail`'s title, and with half the window; a model put after the three; and the fake not started to serve `fake-stuck`, listening at another port, listening for itself alone, started with a name after another option, and not started to serve the name of a model whose provider's address ends in a slash. Each failed a test;
    - 21 on a stack built from the copy, with the test meant for each run against it. Of the breaker: one that never opens, a failure before the first word that is no failed call, a turn's start that doesn't read the breakers, the list not reading them, a first wait of a quarter and of twice its 30 seconds, and a model whose wait is over still counted as failing. Of the wait: none kept, a turn's start that doesn't read the waits, a wait kept twice and a quarter as long, the fake's 429 naming a second whatever it was told, and the list not reading the waits. Of the server that doesn't begin: its time not given to the model client, and `stuck` given 1 second and 20. And the fake applying the directives under every name, which failed all three tests; the fake not started to serve `fake-frail`; `frail` under the default model's name; and `limited` and `stuck` each with nothing to stand in for it. Each failed its test, at the step that holds it: the quarter of the breaker's wait at the 20 seconds, with 8.3 s; twice of either wait at the looks' end; `stuck`'s 1 second at the 2.5, with 1.03 s. With the fake not started to serve `fake-frail`, the test waited in vain at its start for the list to give `frail` its question: what the paragraph of the five names says worked out was seen there.
- **The review,** by a reviewer that had not seen the build, once, and once more for what changed after it.
    - The first read found one thing that had to be fixed: the most a wait may last was counted from the start of the looks at the list, after the row and the question between, and not from the read that first said `standard`, so that a wait kept too long could pass on a slow run. And eight smaller ones: ADR 0032 still said that no test opens a breaker; three sentences true only of these three models or of a ready model; the fake's rule that it keeps no state, and its refusal of an empty name, without a test of their own; three lists of what is covered not brought up to date; and the containers' test passing a fake that listens for itself alone, or a provider's address written another way.
    - Between the two, the supervisor found that `limited`'s and `stuck`'s tests, with one answer before their failed call, opened their model's breaker under the third run in a row that was cut off, and had them ask their plain question twice.
    - The second read found three smaller ones: that "whatever runs left in it" leaves out a run whose own plain question fails, now under "Known, and left"; a wrong reason in ADR 0032's new revision; and that a time limit of exactly 0 is no limit to the test runner, read there in its source.

### 2026-12-02: a model that nothing stands in for keeps failing, and its row says so

"'Keeps failing', the line of a model that is given its own question while its breaker is open, as a chain's only model is, still has no test through the stack: it would take a model that nothing stands in for, on a breaker of its own, and a test that fails its questions until its row says so", said the last paragraph of [ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)'s revision "an end-to-end test opens a breaker, and the row of its model says so". Each of the three models of the revision above has the default model to stand in for it, so its row says "Fake model answers for now." And the breaker's rule that a model whose breaker is open "may still be asked, as a last resort or as a chain's only model: a call that ends answered then closes the breaker, and one that ends failed changes nothing" ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md), "Decision", rule 3) had no test here for a chain's only model.

**One more name for the fake, and one more model** (`deploy/e2e/config/models.toml`): `lone`, "Lone", the fake under `fake-lone`, with the default model's window of 8,192 and longest answer of 2,048, no reasoning and nothing stated of a budget, and priced like `standard`, so that it isn't offered at a usage limit.

- **Nothing stands in for it:** while its breaker is open, a question to it would be given first to a stand-in that isn't failing ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)), and its row would say that the stand-in answers for now, never that it keeps failing.
- **On the fake's own provider, under a name of its own there,** as `frail` is: a breaker is kept for each model on a provider by its name on the provider's server (`catalog.build`), so this one is its own, and no other test asks it.
- **Last in the file,** after `stuck`, so that the rows of the page's menu of models that the picker's test walks are where they were.

The fake serves six names (`compose.e2e.yaml`), which the test in `deploy/tests/` holds to the models file. The API's tests of the two files hold the model as above: its name on the server, its alone; nothing to stand in for it; the default model's provider, window and longest answer; no reasoning and no budget; a title of its own; its price; and the file's last seven names.

**`breaker.spec.ts`'s second test,** given 180 seconds, as the first is. The flow took 1 to 2 s before the build (below), but in the first run of the suite with the test, on a machine busy with other work, the page's first load took 4.5 s and each failing question 2 to 6 s, and the test ran out of the 30 seconds Playwright gives a test, at its last question, with five failing questions asked. It asks eleven at the most, ten until the breaker opens and one after: at the slowest of that pace, about 80 seconds with the rest. It chooses "Lone" in the picker and asks all of its questions in one conversation:

1. **The control,** `Name a bike part.`, the conversation's first question, which its title's request quotes: answered by `lone` itself, as the turn's record (`model`, `answered_by`) and the line under the answer, "answered by Lone", say. Then the list says that a question to `lone` is given to `lone` first and that it isn't failing, and Lone's row says its cost alone, "1 credit a token".
2. **`[[fail: 503]] Name a bike part.`, ten times at the most,** until the list says `failing`, for the first test's reason, and with no least number required. No `[[only: …]]` is needed: no other model is asked the question, and the walk doesn't ask a 503 again, so each is one failed call. Each: the turn's request answers 200, since a breaker refuses nothing; the page says that the model can't be reached or is too busy; no answer is added; and the conversation's `unanswered` is a turn of `lone`, answered by nobody, `failed`, `model_unavailable`, under an id that no turn before it had: the notice's words are the same for every failed turn, and don't tell this one from the one before.
3. **While the breaker is open,** Lone's row says "Keeps failing." before its cost, the full stop a screen reader's alone. The menu is opened within the 20 seconds of step 5, counted as there: the row is then given 5 seconds to say it, which end before the wait does.
4. **One more failing question** is given to `lone` all the same and fails as the ones before it did, and the list read right after it, within the same 20 seconds, still says `lone`, and `failing`: rule 3, a failure before the wait's end changes nothing. Without this step, a breaker that a failure closed while it was open would pass.
5. **A plain question,** given to `lone` with its breaker open, is answered by `lone` itself, and the list read right after says `lone`, and not failing: the answer closed the breaker. That read's answer has to come within 20 seconds of the moment, by the test's clock, right before the question that opened the breaker was sent. The read of the list before that question said that `lone` wasn't failing, so the breaker opened after that moment, for its first wait of 30 seconds, counted by the server's clock from that question's end: within 20 the wait can't have ended by itself, with ten seconds to spare, and "not failing" is the answer's doing. It is counted from that question, and not from the one of step 4, which came later and moved no wait. Past 20 seconds the test fails and says that the run was too slow to tell, not that the breaker stayed open; and so at steps 3 and 4, where a row or a list that no longer said "failing" would be the wait's end, and no fault of the breaker's. Then the row says its cost alone.

**No wait at its start,** where the first test waits until the list gives `frail` its own question (`untilAskedFirstItself`): the list gives a question to a chain's only model to that model whether or not its breaker is open, and the control's answer closes a breaker that a run cut off left open, from any open state (rule 5). So what the list and the row say after the control is the run's own doing.

**What a run leaves** (worked out, from `actio_llm.breaker`, and seen in the runs before the build): a run that passes leaves the breaker closed, with the answer that closed it kept; the failure of step 4 is kept nowhere, since nothing is kept while the breaker is open. The next run's control, in the half hour for which a breaker keeps a call, makes two answers kept, and its third failing question opens the breaker: five calls, three of them failed; later than that, the fourth, as on a fresh stack. A run cut off while the breaker is open leaves it open, and the next run's control closes it, after which the fourth failing question opens it, as on a fresh stack. A run cut off after some of its failing questions leaves them kept, and the next run's opens it sooner: after two of them, at its first, three failed of six calls. A breaker keeps 20 calls at the most, so the ten failing questions open it however many answers runs cut off after their control left.

**Known, and left:**

- **A stack on which the model's own plain question fails:** the control fails then, and the test with it, at its first step. The reasoning above of what a run leaves doesn't cover such runs.
- **A run slower than the 20 seconds** fails, saying that it can't tell, at whichever of steps 3 to 5 it is past them, on a machine busy enough for that: the slowest run seen took 13 of them (below).
- **Two runs of the test side by side** count in one breaker, the answer of one closing the breaker the other opened, which the test is not written for: a repeat runs one at a time, with the first test, `make e2e args="breaker --repeat-each 5 --workers 1"`, as the file's head comment says.

**That makes 118 tests.**

**Measured,** on the machine of the decision, 2026-12-02, from 19:23 to 20:36 UTC. The machine was busy with other programs throughout, at load averages of 6 to 12 on its 10 processors for most of it, and of 24 to 35 at times, once with nothing of this running:

- **Before the build,** from 19:23 to 19:25 UTC, five runs of a script that drove the flow through the page in Chromium against an end-to-end stack built from a copy of the tree with the model added: each failing question a 200 and a failed turn of `lone` under `unanswered`, with a new id; the breaker opened by the fourth failing question on a fresh stack, the third after a run that passed, the fourth after a run cut off right after the opening, whose next control `lone` answered with the breaker open, and the first after a run cut off after two; the list `lone` and `failing` while it was open, and the row "Keeps failing. 1 credit a token"; and a plain question then answered by `lone` itself, after which the list said not failing, 172 to 490 ms after the question that opened the breaker was sent; the flow 1 to 2 s in each run, but for 5 s that the script itself waited in one. The menu's row said the list's older words for 25 to 60 ms after it opened, and then the new ones.
- **Two runs of the whole suite that told nothing, at a load average of 24 to 34:**
    - the suite as it was, 117 tests, against that stack with the model on offer: 107 passed in 3.5 minutes, and 10 failed, each at a wait of 5 to 30 seconds, nine for something on the page and one for a request of the test's own, in `as-written`, `breaker`, `code` three times, `context`, `figures`, `gateway`, `scrolling` and `sidebar`; the tests' times summed 954 s;
    - `make e2e` during the build, as the build's report says it: 110 of 118 passed, and 8 failed at such waits, the new test among them, which ran out of the 30 seconds a test is given, its last answer on the page, 13.0 s after the question that opened the breaker by the run's trace. Hence its time limit.
- **On the tree as it is committed:**
    - `make e2e`, from 20:30 to 20:33 UTC, begun at a load average of 9, which was 35 at its end: 118 passed, in 2.1 minutes of Playwright's; the new test took 12.8 s and the first 39.8 s, and the tests' times summed 586 s;
    - `make e2e args="breaker --repeat-each 5 --workers 1"`, a stack built for it: 10 passed; the new test took 1.5 to 1.7 s each time, the first 31.6 to 34.6 s.
- **Mistakes planted on purpose,** one at a time in a scratch copy of the tree:
    - 12 in the stack's files, with the tests of those files run after each: `lone` with the default model to stand in for it, under `frail`'s name on the server, on `throttled`'s provider, stating a budget, able to reason, with half the window, with half the longest answer, under Frail's title, with a model after it, at half the price and for nothing; and the fake not started to serve `fake-lone`. Each failed a test;
    - 11 on a stack built from the copy, with the new test run against it: a breaker that never opens; a failure before the first word that is no failed call; the list never saying `failing`; an answer that doesn't close an open breaker, which only its wait's end does; a failure that closes an open breaker; a failing model not asked at all, where it should be asked last; a turn to a model whose breaker is open refused; the row saying nothing of a failing model given its own question, and saying "Keeps failing" of one that isn't; the default model standing in for `lone`; and the fake not started to serve `fake-lone`. Each failed the test, at the step that is about it. The last of them failed at first only when the test's 180 seconds were over: the page sends no question to a model that isn't ready, and the test waited for one. The look at the list before the control was added for it, and it then failed there at once;
    - 2 more in the row's first line, with the tests of the other rows run against the stack: the row saying nothing of a model at its provider's limit failed `own-wait.spec.ts`'s first test, and the row never saying which other model answers for now failed its second test and `breaker.spec.ts`'s first. The web app's instruction file now names both specs among the tests that fail without that line.
- **The review,** by a reviewer that had not seen the build, once. Nothing that had to be fixed, and three smaller things, each fixed:
    - the time limit's reckoning said ten failing questions at the most where the test asks eleven, and 90 seconds were close to what eleven take at the slowest pace seen: now 180;
    - the test said that a run was too slow to tell only at its last step: at steps 3 and 4, a run slower than the breaker's wait would have failed as if the breaker were wrong. Both are now held to the 20 seconds;
    - "the third failing question opens it after a run that passed" holds only in the half hour for which a breaker keeps a call.

### 2026-12-02: the tests ask the stack by its number

The test of a key's pace asks for 22 chat completions at once, and requires that 20 are answered and two refused (the revision of 2026-12-01 above). At the build of [ADR 0004](0004-local-development-stack.md)'s revision "the servers keep a connection longer than the proxy does", a probe asked a stack the same 600 times over, each request on a new connection: in four of those bursts, one to five answers ended 5.04 to 5.12 s after the burst began, and 21 were answered, while no request had taken the proxy a second. It was left as a request that takes five seconds between a client on the machine and the stack's published port, which Docker forwards, and was looked into by itself. The five seconds are neither Docker's nor the stack's.

**They are the machine's own lookup of the name `localhost`,** on macOS, 27.2.1 here, when one process asks for a name several times at once:

- **Before the connection.** A client that stamps each step of a request asked the same bursts again, at `http://localhost:…`: of 600, 5 had late answers, 8 requests, and each of the 5 was answered 21 times, each of the other 595 20 times. In every late request the name's addresses came back 5.01 to 5.02 s after the burst began, the connection was made within 4 ms of that, and the answer was there within 0.1 s more. The proxy's log, which still had seven of the eight, has each of them beginning 5.01 to 5.02 s after its burst's first request, within 6 ms of when its client sent it.
- **With no connection made.** The lookup alone, 22 at once from one process (`getaddrinfo`, on threads, as Python's clients ask): of 5,300 bursts, 8 had lookups of 5.01 s, 13 of them. Asked for IPv4 addresses alone, 5 of 2,000 bursts, and for IPv6 alone, 3 of 2,000. Four at once are enough: 2 of 2,000 bursts. One lookup after the other: none of 30,000. And the name is nothing special: `example.com`, 22 at once, 8 of 2,000 bursts.
- **By the resolver's own account.** The system's resolver (`mDNSResponder`) logs each query: of a late lookup's it says that it began, that its answer was given 1 to 3 ms later, and nothing more until, 5.00 s after the beginning, "timing out", a second answer, and its end. The answer is given at once and isn't taken; the query's own time limit ends the wait.
- **Not the forwarding, and not inside the stack.** At `http://127.0.0.1:…`, the same port by its number, which nothing looks up: none late of 800 bursts, 17,600 new connections through Docker's forwarding, and no lookup of `127.0.0.1` late of 50,600. From a container on the stack's own network, where nothing is forwarded and the name asked is the proxy's there: none late of 44,000 lookups, nor of 17,600 requests.
- **Whichever client asks by the name.** In turns, 1,200 bursts of 22 requests from each: Python's client was late in 9 bursts, Playwright's own (`request`) in 3, and Node's `fetch`, through which OpenAI's SDK asks in `gateway.spec.ts`, in 1. The resolver's log has the query of Playwright's late request as it has Python's: asked by `node`, answered after 1 ms, timed out at 5.00 s.
- **Not a browser's page.** Chromium, Firefox and WebKit, as Playwright 1.65.0 drives them, each opened 600 pages at `http://localhost:…`, each page in a context of its own, with 13 requests on 6 new connections, in Firefox on 4 to 8: none late. In the six seconds of each browser's pages that were read, the resolver's log has no query for the name from Chromium or from Firefox: they answer it themselves. WebKit asks the resolver, through another interface of it, a lookup at a time; with eight pages begun at once, 2,400 of them, none was late either.

So a test is exposed where its own process asks the stack: Playwright's `request`, and the SDK, whose 22 requests at once are as many new connections as its pool has none for, 22 from a new pool, each with a lookup. A request of the pace's test that is five seconds late finds a token of its key's pace back, one every 3 seconds, and is answered: 21 answers, and the test fails for the machine's reason, with nothing in the stack's logs. No such failure of the test itself was seen: the 21 answers above came to a probe's client, which asked what the test asks.

**Decided:** the tests ask the stack by the number its port is published on, `http://127.0.0.1:8090`, which nothing looks up.

- **`scripts/e2e.sh` has one address,** `http://127.0.0.1:` and its port: it gives it to the tests (`ACTIO_E2E_URL`), says it in what it prints, and tells it to the stack as its own before it starts it (`ACTIO_PUBLIC_URL`), which was `http://localhost:8090` by `compose.yaml`'s default: a stack's own address is where its pages are opened, and the rule against requests from another site's pages falls back on it ([ADR 0009](0009-sessions-in-the-database.md)).
- **`apps/web/playwright.config.ts` falls back on the same address,** at the script's own port, for a run without the script against a stack that was kept at that port. For one kept at another port (`ACTIO_E2E_PORT`), that run went to port 8090 all the same, before this as after it: the script now says the command when it leaves a stack running, with the stack's address in front.
- **A client of a test's own takes the address from `baseURL`,** as each does today: no file of the tests names the machine itself.
- **A test in `deploy/tests/` holds it:** the script has one address, the one `compose.yaml` publishes the proxy's port on; it is the only address the script gives the tests, where it runs them and where it says how to; the stack is told it once, and before it is started; nothing the script runs names `localhost`; the config's fallback is that address at the script's port; and no file under `apps/web/e2e` has in it `http://` and then `localhost` or a number that is the machine's own, `127.` and three more, `0.0.0.0`, or `::1` in either of its forms. A name of the machine's other than `localhost` isn't looked for.

**Not taken:**

- **The page by its name, and the tests' own clients by the number:** `page.request`, by which the specs read the API with the page's session, shares the page's cookies, which belong to a host: it would stay at the name, and be exposed there. And there would be two addresses in one suite, for every new client to choose between.
- **Leaving it:** the suite's rule is that a test that fails now and then has found something, and is never run again. This one would find the machine's resolver, and the next reader of the failure would look for it in the stack, as the look before this one did. How often, the counts don't say well: Node's `fetch` was late in 1 burst of 1,700 here, Playwright's client in 4 of 1,700, and Python's in 20 of 2,200, each a burst of 22 requests for the API's health, and Python's again in 5 of 600 of the pace's own burst, at a rate that changed within minutes.
- **Fewer of the test's requests at once, or on kept connections:** the burst at once is what the test of the pace is, and four lookups at once are enough.

**What it leaves:**

- **The tests no longer open the page under the name people are told,** `http://localhost:8080` for their own stack. Chromium, which the tests drive, takes both for the machine itself: at each its page is a secure context, and a request of the page's that changes something carries `Sec-Fetch-Site: same-origin`, so the rule against other sites' pages is met by its first header at both (below). The suite passes whole at the number.
- **What people are told stays as it is.** A browser's page isn't exposed, as above. Nor is `make smoke`, which gives a request five seconds, and one of them ten: it asks through `curl`, which answers `localhost` itself, in 0.00001 to 0.00009 s by its own count, with no query in the resolver's log.
- **Under `make dev` on such a machine the API is a process of the machine's own.** It asks Ollama by a number (`http://127.0.0.1:11434`), and a cloud provider by its name, on connections it keeps: several new ones at once to one provider would be several lookups at once, of a name as `example.com` is. Not looked at.
- **Why the answer isn't taken** was not followed further: it is between the system's library and its resolver. Node's `dns.lookup` asked alone, 22 at once, was late in none of 4,000 bursts, while Node's two clients were: left unexplained.
- **The rate changes within minutes.** The same lookups, 22 at once, were late in 8 of 3,000 bursts and, seven minutes later, in none of 2,000. So the legs that are compared above took turns, and a count of none is no more than that.

**Measured,** on the machine of the decision, an M1 Pro with macOS 27.2.1 and Docker Desktop (29.9.3), 2026-12-02, from 20:59 to 22:03 UTC, at load averages of 4 to 14 on its 10 processors, other programs' among them, and of up to 54 during WebKit's eight pages at once, near the end; the stack a scratch copy of the end-to-end stack on a port of its own, its proxy with an access log:

- **The lookup alone,** from 20:59 to 21:17 UTC, each burst 50 ms after the last: `localhost`, any family, 22 at once, late in 0 of 300 bursts, 8 of 3,000 and 0 of 2,000; IPv4 alone in 5 of 2,000; IPv6 alone in 3 of 2,000; one at a time, back to back, in 0 of 30,000 lookups; `127.0.0.1` in 0 of 2,300 bursts; through Node's `dns.lookup`, in 0 of 2,000, and its `127.0.0.1` in 0 of 2,000. Every late lookup took 5.00 to 5.02 s, and gave the addresses the others gave. And at 21:57 UTC, `example.com`, 22 at once: late in 8 of 2,000 bursts, 11 lookups of 5.05 s, with 7 more that failed at once.
- **Against the stack,** from 21:23 to 21:56 UTC, each request a new connection, a burst of 22 every 175 to 240 ms:
    - three rounds, each client 400 bursts of 22 `GET /api/healthz` in a round: Python's late in 5, 3 and 1 bursts, 11 requests; Node's `fetch` in 0, 1 and 0; Playwright's in 2, 1 and 0; the lookup alone beside them, 4 at once, in 0, 2 and 0 of 500 bursts, and Node's `dns.lookup`, 22 at once, in 0 of 500 each time;
    - `http://127.0.0.1:…`, Python's client: 0 of 800 bursts, the slowest burst 0.15 s;
    - the pace's burst from a new key, 600 times: late in 5 bursts, 8 requests of 13,200, by 5.04 to 5.11 s; 595 bursts with 20 answers and 5 with 21. Of the 26,514 requests still in the proxy's log, the slowest took it 0.47 s;
    - from a container on the stack's network: the proxy's name looked up 44,000 times, the slowest 0.09 s, and 17,600 requests to it by that name, the slowest burst 0.13 s;
    - the three browsers, 600 pages each: the slowest 0.27 s in Chromium (158), 0.32 s in WebKit (27.2), 0.14 s in Firefox (159); and WebKit with eight pages begun at once, 2,400 pages: the slowest 0.41 s;
    - a Chromium page at the name and at the number, one `POST` from each: `Sec-Fetch-Site: same-origin` and the page's own address as `Origin` in the proxy's log of both, and `isSecureContext` true at both.
- **The resolver's log** (`log show`, of `mDNSResponder`), read for nine seconds around two late lookups: Python's, 2,913 queries, of which 10 were open for 5.00 s, the two of each of five lookups begun within 2 ms of each other, each answered 2 to 3 ms after it began; Playwright's, 12,009 queries by `node`, of which one was open for 5.00 s, answered after 1 ms. For six seconds of each browser's pages: no line for the name from Chromium or Firefox, and from WebKit 24 lookups, each begun and ended by itself. And for four requests by `curl` at `localhost` (8.16.0, three, and the system's 8.7.1): no query of its own, and the name known to it after 0.00001 to 0.00009 s.
- **A first run of the legs against the stack told nothing of the stack:** at 300 to 700 new connections a second, up to three fifths of the requests were closed unanswered before the proxy saw them. Docker's virtual machine has 10,536 ports for its side of the forwarded connections (55000 to 65535), and keeps one for a while after its connection closed: 9,436 were kept so during that run, and 1,491 within a minute of its stop. The legs above were paced at 90 to 125 new connections a second, and none of their requests failed. The lookups of that first run count all the same, since each comes before its connection: Python's late in 5 and 6 of 500 bursts, Playwright's in 1 of 500, Node's `fetch` in 0 of 500, four at once in 0 of 500, and Node's `dns.lookup`, 22 at once, in 0 of 500.
- **On the tree as it is committed,** from 22:07 to 22:32 UTC, at load averages of 6 to 20:
    - `make e2e`, twice, before the review's changes and after: 118 passed at `http://127.0.0.1:8090` each time, in 1.5 minutes of Playwright's, the tests' times summed 392 s the second time;
    - a stack kept (`ACTIO_E2E_KEEP=1`): its API's `ACTIO_PUBLIC_URL` was `http://127.0.0.1:8090`, and two specs run against it without the script, by the config's fallback, passed, 19 tests;
    - a stack kept on port 8091: the whole suite by the command the script printed, 118 passed, and one spec by the fallback alone, which found nothing at port 8090 and failed;
    - `make e2e args=down` after each, with no container left.
- **Mistakes planted on purpose,** one at a time in a scratch copy of the tree, the policy test run after each: 21, and each failed it. The script's address by name, and by `[::1]`; the tests given the name, and run with no address given; the stack not told its address, told the name, told another address in a second line, and told only after it was started; the address set again further down; a message that names `localhost`; the command the script prints, with a port written out; the config's fallback by name, and at another port than the script's, and the script's port another than the config's; the proxy's port published on every address; a spec with `http://localhost`, with `http://127.0.0.1`, `http://0.0.0.0`, `http://127.0.0.2` and `::1` in its long form; and a new file in a folder under the tests' with `http://localhost`.
- **The review,** by a reviewer that had not seen the change being made, once. Nothing that had to be fixed, and five smaller things, each fixed:
    - the test held that the right lines were in the script, and not that nothing after them undid them: a second line that told the stack another address, the telling moved to after the stack's start, and the address set again further down each passed it. Each is held now, and planted above;
    - its look at the specs was narrower than the pages said: the folder's own `.ts` files, for three spellings. It reads every file under the folder now, for the machine's other numbers too, and the pages say that another name of the machine's isn't looked for;
    - two comments counted the page's own lookups among those that were late, which the counts above say they were not;
    - three texts said the 21 answers as if the test itself had failed with them: a probe's client got them;
    - six figures of this revision disagreed with each other as worded, among them "1,200 bursts" for 1,200 of each client, and five seconds for every request of `make smoke`, one of which is given ten.

    It also named something older than the change: the run without the script, against a stack kept on another port, went to port 8090. Hence the command the script prints.

### 2026-12-03: the chat's instructions grew, and the tests' numbers with them

The chat's instructions say since this day that the chat has no tools ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), revision of this day): 31 words more in every turn's prompt by the fake's count, 56 where there were 25, and 36 or 37 tokens more by Actio's guess, by the date before them. So the numbers this record states of two tests no longer hold, and the tests were tuned again. Each new number is worked out with the repository's own code, the guess at a prompt (`actio_llm.prompt_tokens`) with the instructions of every day of a year and what a turn's credits are held by (`actio.usage.limits.held_for_prompt`), and the suite then run.

**The usage limits** (`apps/web/e2e/usage.spec.ts`). "Two questions of 40 words cost 106 and 187 credits", "At 180 the whole answer fits, and at 290 the question alone is more than the plan allows" and "The test asks 220", of the revision of 2026-11-15, no longer hold.

- **Two questions of 30 words cost 117 and 178 credits,** 295 of the session's 500, which passes half of it. The third doesn't fit: 344 to 348 credits are held for its prompt, by the date, and 205 are left.
- **Of 30 words, no longer 40.** With 40, the question the test asks after the reload, "And now?", with the conversation before it, has 478 to 482 credits held for its prompt, which with the 64 of the shortest answer is more than a whole session: it was refused in other words, as a message too large for the plan, and the test failed. With 30 it is 403 to 407, and refused as the limit reached, on every day of the year.
- **An answer is cut for a question of 200 words:** room is left for 125 to 128 of its answer's 201, and the turn costs 381 to 384 credits, past three quarters of the session. At 160 the whole answer fits, and at 260 the question alone is more than the plan allows. At 220, as before, the turn passed three quarters by 1 to 4 credits.

**A model passed over for its room** (`apps/web/e2e/room.spec.ts`). Of the revision of 2026-12-02, the long question's "6,472 tokens by the guess on this day, 6,470 to 6,474 by the date", the short one's "67 by the guess that day, 65 to 69 by the date, and 34 by the fake's count", and "which are back in half a second" with "more than about two short questions a second" no longer hold.

- **The long question** is 6,509 tokens by the guess on this day, 6,507 to 6,510 by the date: over `narrow`'s 5,000 by about 1,510, and under `standard`'s 8,192 by about 1,680. [ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md)'s revision of 2026-12-02 states it as it was that day.
- **The short question** is 104 by the guess on this day, 102 to 105 by the date, and 65 by the fake's count, 60 read and 5 written: it takes that guess of `narrow`'s 4,500 while its answer is written and 65 once it has ended, which are back in under a second, at 75 a second. A repeat that asks more than about one short question a second, for longer than the 4,500 last, spends them.

**Two more numbers** follow the same 31 words: the sixty exchanges of `apps/web/e2e/newest-first.spec.ts` use 23,490 credits where they used 21,630 (worked out, not read from a run), and the window of `apps/web/e2e/context.spec.ts` is about 93 % full where it was about 92 %.

**One test is new,** `apps/web/e2e/tool-not-offered.spec.ts`: a question that carries `[[error: tool_use_failed]]` in the chat. The fake ends its words with a provider's refusal of an answer for its use of tools, the turn fails as one whose model called a tool, and the page says so, with what the model wrote counted, also after a reload ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a turn whose model called a tool says so, and is counted").

### 2027-01-02: the line under the box is of the chosen model in `room.spec.ts` too

"The meter under the box the turn's figure "of 8,192 tokens", the stand-in's own window", of `room.spec.ts` in the revision "a model passed over for its room, and a provider's own wait, are tested here too", no longer holds: after the long question, too, the meter says the figure "of 5,000 tokens", the room of the model that was chosen, with "about" before the share, since `standard` counted it ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the line under the box is of the model that answers, whoever counted, and its bar gives way before its words"). What tells the two answers apart is as it was: the record's `answered_by` and the line under each.
