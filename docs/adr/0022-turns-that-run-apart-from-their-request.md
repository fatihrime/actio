# 0022. Turns that run apart from their request: a stream to read along with, and a way to stop

- **Status:** accepted
- **Date:** 2026-11-16

## Context

A turn lived inside the request that started it ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)). The request asked the model and sent the answer back as it came. When the connection closed, the server took that for "stop", closed the model's stream, and kept what had arrived.

That made every way of leaving the same thing. Reloading the page stopped the answer. So did a connection lost for a second, and so did opening another conversation, which [ADR 0018](0018-the-list-of-conversations-is-the-servers.md) called "the least good part of this step, and temporary". An answer could be read only by the request that had asked for it, and only once.

- **People leave without meaning to stop.** A laptop's lid closes, a phone changes networks, someone looks at another conversation while a long answer is written.
- **An answer takes a while here.** A small model on a laptop writes about 40 tokens a second, after up to a minute of loading.
- **The page reads answers with a library,** the AI SDK, pinned to one version ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)). It has its own way of joining a stream again: a `GET`, answered with the stream, or with 204 when there is nothing to join. It takes what it gets for the whole answer from its first event, unless told otherwise.
- **An answer is paid for** ([ADR 0020](0020-usage-limits-on-turns.md)). Credits are held while it is written, and what it used is counted when it ends. A hold lasted ten minutes, the longest a turn could be `running`.
- **Valkey keeps nothing on disk** ([ADR 0020](0020-usage-limits-on-turns.md)). What is in it is gone after a restart.
- **One process serves the API.** A worker process comes later ([ADR 0001](0001-one-app-several-process-roles.md)).
- **A process is told to stop** whenever the stack is updated, and can be killed without being told.

## Options considered

**Where a turn runs:**

1. **Inside its request,** as before.
2. **In the worker process,** taken from a queue of jobs.
    - Pro: the API only reads and writes.
    - Con: there is no worker yet, and a queue in Postgres is looked at every so often: its wait would come before every answer's first word.
3. **In the API process, as a task of its own,** beside the requests.
    - Con: the process that serves requests also has answers to finish when it stops.

**How a reader gets what a turn writes:**

1. **From the turn itself,** in memory, with a copy kept somewhere for whoever joins late.
    - Con: two ways of reading, one for the first reader and one for the rest, and the second is the one that is rarely used.
2. **From rows in Postgres,** a row for each piece.
    - Con: a write to disk for every word, for something that is thrown away a minute later.
3. **From a stream in Valkey,** one per turn, that every reader follows.
    - Pro: one way of reading. The request that started the turn reads like anyone else.
    - Pro: it is the same from any process.
    - Con: every piece of every answer passes through Valkey.

**What someone who joins gets:**

1. **Only what comes from then on.** The page would have to get the answer so far from somewhere else, and join the two without a seam.
2. **Everything from where they left off,** named by the id of the last event they saw.
    - Pro: nothing is sent twice.
    - Con: the library keeps no such id, and can go on with a half-read message only inside the page that began it: not after a reload, which is the case that matters most.
3. **Everything, from the answer's first event.**
    - Pro: what the library expects, and the stream can be read by itself, by a page that has just been opened.
    - Con: what was read before is sent again. That is one answer at most.

**What ends a turn before its model has finished:**

1. **Its reader's connection closing,** as before.
2. **Being told to,** by a request of its own.

**How a turn that is being written is told from one that was left behind** by a process that died:

1. **By its age.** A turn older than ten minutes was taken for dead, as before.
    - Con: wrong both ways. A dead turn blocks its conversation for ten minutes, and a turn that is alive after ten minutes is given up on while it is written.
2. **By a key in Valkey that runs out** unless the turn renews it.
    - Con: after a restart of Valkey every running turn looks dead, though each is being written and will be stored.
3. **By a time on the turn's own row,** which the process renews while it writes.
    - Con: a small write to the database every few seconds, for every turn that is running.

**What a shutdown does with the answers that are being written:**

1. **Nothing.** They die with the process, stay `running`, and are given up on later, with what they had written lost.
2. **Wait for them,** however long they take. Whatever stops the process kills it before that.
3. **Wait for a while, then end them** and record them.

**When the answers learn that the process is stopping:**

1. **When the web server shuts the application down.** That is the moment a web server has for it, and it comes after the requests it was answering have ended.
    - Con: a reader's request ends when its answer does. So the server waits for the readers until its patience is over, cuts them off, and only then are the answers ended. A reader is never told how the answer ended. Built first, and seen on the first try with a real model: see "Measured".
2. **When the process gets the signal.** The API listens for it itself, in front of the web server.
    - Con: it depends on how the web server handles signals.

**What an answer costs that a shutdown ended:**

1. **What it had written,** like one its reader stopped.
2. **Nothing.** Its reader didn't stop it: Actio did.

## Decision

**A turn runs in a task of its own in the API process. What it writes goes to a stream in Valkey, which every reader follows from its beginning. A reader who leaves ends nothing. A turn ends early only when it is told to: by a request to stop it, or by the process shutting down. While it runs, it says every 15 seconds that it is alive.**

**Starting a turn** (`actio.api.turns`). Everything that can refuse comes before anything is kept:

1. The conversation, the question and the turn are written, and not committed.
2. The credits are held ([ADR 0020](0020-usage-limits-on-turns.md)).
3. The turn's stream is opened, with its first event: the turn as it starts.
4. The transaction is committed.
5. The task that writes the answer is started (`actio.chat.running`), and the response begins to read.

So whoever finds a turn `running` also finds a stream to follow. If Valkey doesn't take the stream, the answer is 503, the hold is given back, and nothing is stored: an answer that nobody could read along with isn't started.

**The stream** (`actio.chat.events`):

- **One Valkey stream per turn.** An event is the bytes that go to the browser, in the format of [ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md). What reads and writes the stream doesn't know what is in them.
- **Every reader starts at the first event,** takes what is there, and waits for more, a second at a time. The turn's last event is marked, and readers stop after it.
- **It is not a record.** The answer is in the database when the turn has ended. The stream is deleted a minute after its last event, and a minute after the turn last said it was alive.
- **A stream that is gone doesn't start again.** After a restart of Valkey the turn's next piece finds no stream, and is not written to a new one: an answer without its beginning would be worse than none. The turn runs on unread, and is recorded as ever.
- **A reader who loses the stream is told so,** with an `error` chunk, and reads the conversation instead. The turn may well be running.

**Reading along:**

- **`GET /api/conversations/{id}/turns/{turn_id}/stream`** answers with the same stream as the turn's own request, from its first event. For a turn that has ended it answers 204: read the conversation.
- **The request that started the turn is a reader like any other.** Nothing reads from the turn itself.
- **A reader who hears nothing for 15 seconds is sent a line that is no event,** `: keep-alive`. A model that is being loaded is silent for up to a minute, and a proxy may close a connection that is. The library skips the line; a recorded stream with it is read in the web app's tests.
- **A reader holds no connection to the database** while it reads.

**Stopping:**

- **`POST /api/conversations/{id}/turns/{turn_id}/cancel`** closes the model's stream at whatever it was waiting for, and answers once the turn is recorded, with the turn: `stopped`, and what it had written kept. Whoever reads the conversation right after finds it so.
- **Whoever is reading along is told too:** the stream ends as a whole answer's does, and the turn in its last chunk says `stopped`.
- **A stopped answer is counted** by guess for what it wrote, as before ([ADR 0020](0020-usage-limits-on-turns.md)).
- **A turn that had ended is left as it ended,** and answered the same way. A stop that comes a moment too late is no error.
- **Deleting a conversation stops the answer that is being written in it** first. Nobody could read it.
- **A step that has come from the model is never cut in two.** It is stored and streamed whole, and the stop takes hold at the next wait for the model. What readers were shown is what is kept.

**Alive:**

- **A running turn says every 15 seconds that it is alive:** a time on its row, `alive_at`.
- **One that has been silent for a minute is given up on,** as `interrupted`, the next time someone reads its conversation, asks in it, or tries to read along or stop. Before, that took ten minutes from when the turn began, however alive it was.
- **The same beat renews the hold on the turn's credits** and keeps its stream. A hold lasts a minute now, not ten: when a process dies, its credits are back a minute later.
- **A turn that ends after it was given up on is left as it was.** Its answer isn't stored: the conversation may have moved on. And it isn't charged for. Before, it was.

**A shutdown:**

1. The process is told to stop, by Docker's signal or by Ctrl-C. The API hears it at that moment (`actio.core.signals`), and the web server right after: it takes no new requests, and waits for the ones it is answering.
2. The answers that are being written get 15 seconds to finish.
3. What is left is halted, and recorded as `interrupted` with what it had written. Whoever was reading along is told so in the stream, and their request ends.
4. With its requests ended, the web server shuts the application down. Anything still being written then is ended the same way.

- **An interrupted answer costs nothing.** What it wrote is kept, and the page offers to try again.
- **A turn started in those 15 seconds** has what is left of them.
- **Three waits fit inside each other,** and tests fail when they don't:
    - the answers': 15 seconds, and up to 5 to record them;
    - the web server's, for its requests: 25 seconds. If it were the shorter one, a reader would be cut off before the answer had ended;
    - Docker's, before it kills the container: 35 seconds (`stop_grace_period`), where its own patience is 10.

**The page,** in this step:

- **Stop** ends the reading at once. Then the page reads the conversation, stops the turn that it says is running, and reads again: what it shows is what the server kept.
- **Leaving a conversation, reloading, closing the tab** end the reading, and tell the server nothing.
- **Coming back to an answer that is still being written** shows that it is, and looks again every second and a half until it is done, as the page already did for an answer asked for in another window. Reading along from the page comes in the next step.

**One process.** A request to stop reaches a turn only in the process that is writing it, which today is the only one. A turn that the process isn't writing can't be stopped, only given up on.

## Measured

On a MacBook Pro (M1 Pro, 16 GB), 2026-11-16, through the proxy of `make up`, with the default model (`qwen3.5:4b-q4_K_M`).

**An answer on its way through Valkey:**

| | |
|---|---|
| First event of an answer, model not loaded | 0.02 s, as before this change |
| Pieces arriving at the reader | 38.8 a second, where the model reports writing 39.0 tokens a second: the detour costs nothing that shows |
| Joining an answer in its middle, a second after leaving it | first event after 0.01 s, and the 66 pieces written until then within 0.05 s |
| What was read along, joined or not, against what was stored | the same 1,740 characters |
| An answer's stream in Valkey | 29 kB for an answer of 250 words, in 335 events; gone a minute after its end |

**Stopping:**

| | |
|---|---|
| From the request to stop until it is answered, the turn recorded | 0.03 s |
| First words of the next question, asked right after | 0.26 s later: the model had stopped writing |
| In the page, from the click on Stop to the notice | 0.09 s, and 0.23 s on a second try with the machine busy. Seven requests in all: the conversation, the stop, the conversation again, and the list and the usage counts twice each |
| The words on the page after Stop, and after a reload three seconds later | the same 29 |

**A page that goes away,** in a headless Chromium:

- **Reloaded with 28 words of an answer on it,** the page said that an answer was still being written. 8.1 seconds later it showed all 252.
- **Left for another conversation with 22 words on it,** and opened again a second and a half later: still being written, then all 237. Nothing asked the server to stop.

**Stopping the API's container while it writes a long answer** (`docker compose stop api`):

| | Took | The reader | The turn afterwards |
|---|---|---|---|
| As first built, someone reading | 25.9 s | cut off after 20 s, by a broken connection | `interrupted`, 5 s after its reader was gone |
| As first built, nobody reading | 5.7 s | | `interrupted` |
| As decided, someone reading | 15.7 s | read on for 15 s, then was told `interrupted` in the stream | `interrupted`, with its 3,067 characters, no credits, nothing held |
| As decided, nobody reading | 15.5 s | | the same, with 2,910 characters |

The first two rows are what the web server's own order gives: it waited 20 seconds for the reader, cut the connection, and only then let the application end the answer. That is why the API listens for the signal itself.

**Eighteen mistakes were planted,** one at a time, to see the tests fail:

| The mistake | Tests that failed |
|---|---|
| A running turn never says that it is alive | Three: the turn given up on while it is written, the hold that runs out, the stream that runs out |
| A turn is given up on by its age, not by its silence | Two |
| A turn that was given up on is charged when it ends after all | One |
| A shutdown records turns as stopped by their reader | Six |
| An answer that a shutdown ended is charged for | Two |
| Answers learn of a stop only when the web server shuts the application down | One: a real server with a reader connected, sent a real signal |
| A reader keeps its connection to the database while it reads | One: twelve readers, and a request beside them |
| A stream that is gone starts again in the middle | Two |
| A reader waits for ever for a stream that is gone | Four |
| A turn that has ended still offers a stream to read along with | Two |
| A reader who hears nothing is never sent a line | Two |
| The stream is opened after the turn is committed | One |
| A stop answers before the turn is recorded | Nine |
| A stop cuts a piece off between storing it and streaming it | One |
| Deleting a conversation leaves its answer being written | Three |
| The page stops reading, and asks nobody to stop writing | Four |
| The page stops an answer whenever it stops reading it | Two |
| The page forgets an answer that ended while nobody read it | One |

Two of them showed gaps in the tests first, which were closed:

- **A stop that cuts a piece off failed nothing.** Every test stopped a turn while its model was silent, and none in the middle of a piece. A test now holds a piece back on its way to the readers, stops the turn, and compares what was streamed with what was stored.
- **Two mistakes made tests wait for ever instead of failing:** a reader of a stream that never ends, in a test without a time limit. Every request that could wait for ever on a broken server has one now.

**Every test in a real browser six times over, two at a time: 180 of 180 passed.**

## Consequences

- **Easier:**
    - an answer survives a reload, a lost connection and a look at another conversation;
    - a second window, and later a reconnecting page, read the same answer by the same route;
    - a stop is a fact the server confirms, not something inferred from a closed connection;
    - a dead turn frees its conversation, and its credits, after one minute;
    - updating the stack doesn't leave turns `running`.
- **Harder:**
    - **an answer goes on being written, and paid for, when nobody reads it.** Only Stop ends it, or deleting its conversation;
    - **every piece of an answer takes a round trip to Valkey** before the next is asked for. See "Measured";
    - **Valkey is in the middle of every answer.** If it goes away while one is written, the answer is finished unread, and its reader sees the conversation instead of the words arriving;
    - **a reader asks Valkey once a second** while it waits, and a turn writes to the database every 15 seconds;
    - **three waits have to fit inside each other,** one of them in compose.yaml. A test holds them together;
    - **the API listens for the stop signal in front of the web server,** which is the web server's business everywhere else. A test sends a real signal to a real server with a reader connected, and fails if the reader isn't told.
- **Not done yet:**
    - **the page doesn't read along again.** After a reload it waits for the answer to be done. The next step joins the stream;
    - **nothing limits how many answers one account has written at once,** and a local model that answers one at a time gets them all at once. A gate in front of the model, and a limit per account, come with it;
    - **what a killed process had written is lost,** though the stream may still hold it for a minute. The job that goes through stale turns comes with the worker process ([ADR 0020](0020-usage-limits-on-turns.md));
    - **a stop reaches only the process that writes the turn.** With several API processes it would have to travel through Valkey;
    - **nothing limits how many readers one account has open;**
    - **a reader can't go on from the middle.** Every join is sent the whole answer so far;
    - **a hold that ran out still shows as held** in `GET /api/usage` until the account's next question: the engine clears expired holds when it makes a new one ([ADR 0006](0006-usage-limits-engine.md)). The page's meter shows what was used, not what is held.
- **How to reverse it:**
    - **running turns in the worker** changes who calls `TurnRunner.start`. The stream, the two routes and the page stay as they are: they never read from the turn itself;
    - **another place for the events** than Valkey is another `actio.chat.events`;
    - **stopping on leave again** would be the page's choice: it can call the stop route when it stops reading.

## Revisions

### 2026-11-17: the page reads along again

The page joins a turn's stream now. "The page doesn't read along again", under "Not done yet", is done, and the third point of "The page, in this step", that coming back looks every second and a half, is overtaken.

**What the page does now.** When the conversation it shows says that an answer is being written, and the page isn't reading it, the page asks for that turn's stream: after a reload, on coming back from another conversation, in a second window, and after its own reading broke off while the server can still be reached. The words arrive as they are written, from the answer's first event, and Stop works as for an answer the page asked for itself.

- **While the stream is asked for,** the page shows what it shows right after a question was sent: the question, and the wait for the model. The box is blocked, as it is while an answer is written elsewhere.
- **A stream that ends cleanly** brings the turn with its last chunk, however the turn ended: completed, stopped elsewhere, interrupted. Nothing more is read.
- **Nothing to join,** a 204, means that the turn ended between the read and the join. The page reads the conversation again and shows what it left, and reads the usage counts and the list again.
- **When the join can't be made,** or the stream it reads ends in an error, lost or broken off, the page reads the conversation again. If the same turn is still running, the page does what it did before this revision: it says that an answer is still being written, blocks the box, and looks every second and a half until the turn is over.

**Decided:**

- **The page joins by hand, with the turn's id.** The library can join by itself whenever its component appears (`useChat({ resume: true })`), asking for a stream that the conversation alone names. Actio's streams are a turn's, and the page already knows from the conversation whether anything is being written. So nothing is asked when nothing is being written, which is nearly always.
- **One try for each running turn, each time the conversation is shown. If it doesn't work, the old way.** A stream that is gone stays gone: asking again would go in a circle. A look costs one read of the conversation, and always comes to an end. A request that the page itself gave up doesn't count as the try: React's StrictMode, which Next.js runs in development, starts a component's effects, undoes them and starts them again, and only the second request is read.
- **A join that fails says nothing by itself.** The read of the conversation that follows says what is wrong if something is: the server can't be reached, the session has ended, the conversation is gone.
- **The notice of a reading that broke off goes once the page reads along again.** When the page's own answer broke off with the connection, the page said that the server can't be reached. Then it reached the server twice, read the conversation and joined, and the notice was no longer true, under an answer that went on arriving. It goes once a join's stream is being read, whichever turn's, and at the latest when that reading ends. Only that notice goes, the one set for the error that broke the reading, and only for a reading that had begun, whose answer carried its turn: a Stop that was refused or never sent, a session that ended, a read that failed, and a question that never reached the server keep theirs. So does the break, for as long as no join gets to read.
- **Stop is offered once the library reads,** not while the stream is still being asked for. Before the stream has begun the library has nothing to stop, and that moment is one round trip long.
- **After a Stop that the API refused,** the conversation says that the turn is still running, and the page reads along with it again, where it used to look every second and a half: it hasn't tried to join that turn yet. The refusal stays on the page. An answer that was itself read along with is looked for instead.

**Measured:** on the same MacBook Pro (M1 Pro, 16 GB), 2026-11-17, through the proxy of `make up`, with the default model (`qwen3.5:4b-q4_K_M`), in a headless Chromium.

**A page that comes back:**

- **Reloaded with 25 words of an answer on it,** the page showed the question and 35 words of the answer 0.33 s after the reload began, with Stop. A second and a half later it showed 84 words, and at the end all 295, the same as stored. No notice said that an answer was still being written. Before this revision, in "Measured" above, the page said so, and showed the whole answer 8.1 s later.
- **A second window opened on the conversation while its answer was being written** showed its first words after 0.25 s, 25 at once. A second later both windows showed 56 words.
- **Stop pressed in that second window:** both windows said that the answer was stopped 0.13 s later, with the same 59 words, and showed the same after a reload.
- **Left for another conversation with 15 words on the page, and opened again a second and a half later,** the page showed 68 words 0.09 s after the click. Nothing asked the server to stop. At the end it showed all 314, the same as stored.
- **The page's own connection broken in the middle of an answer,** with 60 words on the page, by a small proxy in front of the stack that cut that one connection while everything else went through: the page read along again 0.05 s later, with 62 words. The notice that the server can't be reached was on the page for about that long, seen at 0.03 s and gone by 0.05 s. At the end the page showed all 308 words, the same as stored.
- **In each of these the page asked once to join:** no second try, and no look.

**Seventeen mistakes were planted,** one at a time, in a copy of the tree, to see the tests fail. The numbers are of component tests; the end-to-end tests were run against the first mistake too:

| The mistake | Tests that failed |
|---|---|
| The page never reads along, and only looks | 19, and of the end-to-end tests the three about reading along |
| The join asks at the library's own address, named by the conversation alone | 6 |
| The turn's id goes into the address as it is written | 1 |
| Whatever ends the reading stops the answer, leaving the conversation too | 4 |
| A turn that couldn't be read along with is never looked at again | 3 |
| A stream that ends in an error is joined again, as often as the server says the turn is running | 1 |
| A join that the page itself gave up counts as the one try | 2 |
| After an answer was read along with, its turn is still taken for one that nobody reads | 8 |
| A join that fails is shown as a problem of its own | 3 |
| After a 204 the usage counts and the list are not read again | 1 |
| What the server says about an earlier state is shown after the next question | 2 |
| Nothing shows that an answer is on its way while the join is asked for | 5 |
| A question can be sent while the join is asked for | 1 |
| The notice of a broken reading stays while the answer is read along with again | 1 |
| The same notice stays when the join's stream was read whole at once | 1 |
| A join takes away any notice that the server can't be reached | 2 |
| A question that never reached the server counts as a reading that broke off | 1 |

**One test tested less than its name said,** found while the notice was built. The component tests break a stream with a helper, `brokenAfter`, which queued the stream's first events and made the stream fail at once. A stream that fails drops whatever is still queued, so the page never read those events: "the page's own answer breaks off" had been a stream that broke before it began, and its answer never carried its turn. The helper now makes the stream fail only once its events have been read, and the test reads along with an answer that had begun.

**Every end-to-end test six times over, two at a time: 186 of 186 passed.**

**Still not done:**

- **the page doesn't keep trying while the server can't be reached.** A look that fails stops the looking; a reload starts it again;
- **there is no Stop while the page only looks;**
- **a conversation that is already open in one window isn't told of an answer asked for in another.** It learns of it the next time it reads the conversation;
- **a join is still sent the whole answer so far,** as "a reader can't go on from the middle", above, says.

### 2026-11-18: answers wait their turn, and an account has only so many

Two items of "Not done yet" are done, in [ADR 0023](0023-answers-that-wait-their-turn.md):

- **"Nothing limits how many answers one account has written at once, and a local model that answers one at a time gets them all at once."** A turn now waits at a gate in front of its model's server, inside Actio, and its model is asked only once the server has room. A plan may say how many answers one account has being written at once, and one more is refused.
- **"Nothing limits how many readers one account has open."** An account has six at most; a seventh may not join. The request that starts a turn is never refused for it.

What is decided above holds for a turn that waits, as for one that is written: it says every 15 seconds that it is alive, which keeps its hold and its stream; Stop ends it at once, as `stopped`, with nothing written; a shutdown records it as `interrupted`. "One process" holds for the gate and the count of readers too: both are in the process, as the turns are.

### 2026-11-19: a server that the reloader started takes the first signal only

**What was wrong:** under `make dev`, Ctrl-C never shut the application down. An answer that was being written was not halted and recorded as `interrupted`, as "A shutdown" above says: it stayed `running` until it was given up on. It had been so since this record was accepted. The measurements above stop the server with one SIGTERM, as Docker does, and none of them pressed Ctrl-C on `make dev`'s own command line. It was found when `make dev` got a worker ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md), revision "`--role all`, and a worker in `make dev`"): a job in hand was cut off the same way.

**Why,** measured on `make dev`'s command line with a stand-in that notes each signal it gets:

- **uvicorn takes a SIGINT that follows another signal for "quit at once"** (`Server.handle_exit`), whichever signal came first. It then skips the application's shutdown, and the process ends;
- **the server is told several times over.** `make dev` runs the API with `--reload`: uvicorn's reloader, and the server in a process of its own. At a Ctrl-C the server got a SIGINT from the terminal, which sends it to every process of the foreground group; a second one 0.08 seconds later from concurrently, which sends each command's whole tree of processes the signal it got itself; and a SIGTERM at the same moment, also from concurrently, which ends the API once the web app has ended (`--kill-others`). The reloader sends a SIGTERM of its own.

**Decided: in a server that another process started, the first signal counts, and later ones change nothing.**

- **`on_stop_signal(heard, once=True)`** (`actio.core.signals`): the first SIGTERM or SIGINT is heard and handed on to the web server, and every later one, of either kind, reaches nobody, for as long as the application listens: until its own shutdown has begun. From then on uvicorn no longer looks at whether it was told twice. The worker has the same rule for its own signals ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)). Two signals that arrive together can't both be the first: being the first is taking a lock, which is one step.
- **`actio.app` asks for it when the process was started by another** (`multiprocessing.parent_process()`), as uvicorn's reloader starts its server, and as its supervisor of several workers would. Both stop their servers with a SIGTERM, so a SIGINT that reaches such a server directly is the terminal's, or passed on by whatever runs it.
- **A server started directly is as it was:** the API's container, and `actio --role api` at a terminal. There a second Ctrl-C is still uvicorn's "quit at once", for someone who means it.

**Not chosen:**

- **A process group of its own for the API in `make dev`,** out of the terminal's reach. Built and measured first: the server then got one SIGINT, from concurrently, and concurrently's SIGTERM in the same instant. A SIGINT after a SIGTERM is "quit at once" too, and the application still wasn't shut down;
- **`make dev` without `--kill-others`:** it would no longer end when the API or the web app fails to start, and the reloader's own SIGTERM would remain;
- **a moment in which a second signal doesn't count:** a guess at how far apart two signals of one Ctrl-C are;
- **the first signal only, everywhere:** it would take the second Ctrl-C from someone who runs the API at a terminal.

**What it costs:** under `--reload` a second Ctrl-C no longer quits at once. The stop takes what it takes: the answers' 15 seconds and up to 5 more to record them, and the job in hand's 15. Ctrl-\ (SIGQUIT) still ends the processes at once.

**What it doesn't cover:** a Ctrl-C in the moment in which the server starts, after a save too, before the application listens. That one is uvicorn's alone, with its second telling. Nothing is being written yet then.

**Measured,** on `make dev`'s command line, with the app that has the worker inside it, a second into a job of eight seconds:

- **before:** the processes were gone 0.2 to 0.4 seconds after Ctrl-C. The job stayed `doing`, its worker stayed on Procrastinate's list, and the server's log had no `Waiting for application shutdown.`;
- **after:** they ended 7.3 seconds after Ctrl-C, when the job had finished: no row left, the worker off the list, `Waiting for application shutdown.` and `Application shutdown complete.` in the log, no trace;
- **a second Ctrl-C a second after the first** changed nothing: the application's shutdown had begun by then, and was waiting for the job. A Ctrl-\ a second later ended the processes 0.05 seconds after it, with the job left `doing`;
- **a real `make dev` session, idle:** it ended 0.5 seconds after Ctrl-C, with both lines in the server's log.

A test starts `actio --role all --reload` for real, and sends its server a SIGTERM and then a SIGINT while it waits for a request it is answering, which is when uvicorn would quit. It fails unless that request was answered and the application was shut down.

### 2026-11-19: the worker gives up on turns nobody looks at

**What was missing:** a turn that had been silent for a minute was given up on only when someone looked at its conversation, as "Alive" above says: read it, asked in it, or tried to read along or stop. A turn whose process died, in a conversation nobody opened again, stayed `running` for ever. "Not done yet" said so: "the job that goes through stale turns comes with the worker process". The worker has come ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)), and the job with it.

**What the worker does now** (`give-up-on-stale-turns`, in `actio.worker`):

- **Every ten minutes it gives up on the turns that have been silent for a minute,** in every conversation, as `interrupted`, ended at that moment. That is what whoever looks at a conversation does for its turn, by the same rule.
- **One batch a run,** 500 turns at most (`turns.STALE_BATCH`), the longest silent first, as its own unit of work. What is left goes in the next run.
- **It skips a turn that another transaction holds,** and never waits for one. One such is a turn that is being recorded at that moment, by a process that was only slow: it keeps the outcome it is given. So any number of runs can go at once, and none waits for a turn's process.
- **It says in the log how many it gave up on,** in one line at the info level, `gave up on stale turns: 2`, and nothing when there were none.
- **Whoever looks at a conversation still gives up on its turn at once.** The routes do as before.

**The rule is written once** (`actio.chat.turns`): a turn is stale when it is `running` and hasn't said it is alive for `STALE_AFTER`. The routes' giving up for one conversation and the worker's for all of them go through the same function, and the count of answers being written (`being_written`, [ADR 0023](0023-answers-that-wait-their-turn.md)) counts the running turns that the rule leaves out. What giving up does can change in one place.

**The batch is taken by a statement of its own,** and then given up on. Written first as one statement, the update with the batch as its subquery, it gave up on more than the batch: four turns where two were asked for, in its test. The plan read the subquery again for each turn it looked at, and each time the lock skipped the turns the update had already changed, so the next ones came. Two statements hold the batch to its size whatever the plan. The sweep of expired guests had the one-statement form too, and takes its batch the same way now ([ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md), revision of 2026-11-19).

**Decided:**

- **Every ten minutes, not every minute.** Nothing a person sees waits for this job. Whoever looks at a conversation gives up on its turn at that moment, and the limit on answers at once already leaves stale turns out of its count. The job is for the rows that nobody reads. Procrastinate writes three lines at the info level for every scheduled run: that the job was deferred, that it starts, and that it ended with `Success`. Every minute, that would be about 4,300 lines a day. A worker that starts also runs the ten-minute mark that has just passed, as for the sweep of expired guests.
- **The job doesn't touch Valkey.** The hold on a turn's credits and the turn's stream are kept by the same beat that writes `alive_at`, for the same minute (see "Alive" above). So both have run out by themselves when the turn goes stale, and there is nothing to give back. The worker has neither the usage-limits engine nor the plans file.
- **A turn the worker gave up on costs nothing, and its late answer isn't stored,** as for one that someone looking gave up on: its process finds the turn no longer `running` when it records it, and leaves it as it is (`finish` answers `left`). Nothing new, and a test holds it for the worker too.

**What it costs:**

- **Three more lines of Procrastinate's in the worker's log every ten minutes,** as the sweep has: 432 a day.
- **Each side reads its own clock:** the process that writes `alive_at`, and the worker that judges it. On one machine they are one clock. On two, a worker whose clock is ahead by about 45 seconds or more would give up on turns that are alive: a beat comes every 15 seconds, and the minute is counted between two clocks.

**Measured,** on the real worker process (`python -m actio --role worker`), against a Postgres of its own that the `migrate` role had migrated, and with a Valkey address at which nothing listens:

- **three turns that a process had left `running` five minutes before, and one that was being written:** the three were `interrupted` 0.47 seconds after the process was started, by the schedule alone. Nobody deferred the job, and nobody read a conversation. The fourth was left running. The log said `gave up on stale turns: 3`, between Procrastinate's three lines for the job, which lasted 0.006 seconds. The queue was empty afterwards, and a SIGTERM ended the process with status 0 after 0.11 seconds;
- **a table of 20,000 turns that had ended and 605 stale ones:** the first run gave up on 500 in 16 ms, the second on the other 105 in 5 ms, and a third found none in 2 ms. The statement that takes the batch took 1.5 ms. It read the 605 running turns and none of the others, through the index that allows one running turn a conversation (`uq_turns_conversation_id_running`), which holds only running turns. So the job needs no index of its own;
- **in containers,** the stack of the end-to-end tests: the API's container was killed five seconds into an answer, when its reader had been sent five words, and it stayed down. Nobody read the conversation. The turn said `running` until the worker's next ten-minute mark, 3 minutes and 17 seconds after it was last heard from. Then the worker's container gave up on it: `interrupted`, with no answer and no row in the ledger, and `gave up on stale turns: 1` in its log.

**Twenty-one mistakes were planted,** one at a time, in a scratch copy of the tree: in the rule, in the batch (its order, its limit, the lock that skips, the batch as a subquery of the update), in what giving up writes, in the count of answers at once, and in the worker's job (its commit, its clock, its line in the log, its schedule, its place in the list). Each failed at least one test. One of them, giving up without asking again whether the turn is stale, failed dozens and then made an older test wait for ever: a second question in a conversation that is still being answered, which that mistake lets through to a model that is held. Those two requests have a time limit now.

**Still not done:**

- **what a killed process had written is still lost,** though its stream may hold it for a minute. The next step keeps it;
- **a hold that ran out still shows as held** in `GET /api/usage` until the account's next question, whoever gave up on the turn. That is put right where the usage is read, in a later step.

### 2026-11-19: what a dead process had written is kept

**What was missing:** a turn whose process died was given up on as `interrupted` with nothing kept. What it had written existed only in the dead process, and in its stream in Valkey for a minute more. "Not done yet" said so, "what a killed process had written is lost", and so did the revision above.

**What is done** (`actio.chat.turns`, `actio.chat.answering`):

- **Each beat saves a draft:** what the answer holds so far, reasoning and text as message parts, with the id its message will have. It goes on the turn's row (`draft`, migration 0010), in the statement that writes `alive_at`: one round trip, as before. A turn that has written nothing yet, waiting at its gate or for the model's first word, saves none.
- **Whatever ends a turn empties its draft,** in the statement that writes the outcome. The database allows a draft on a running turn only.
- **Giving up records an ending.** A stale turn with a draft becomes `interrupted` with the draft as its answer: a message under the draft's id, the turn's `answer_id` pointing at it, the conversation showing it. That is what a shutdown records for an interrupted turn, and it is written by the same code: `finish` and giving up both go through `_end`. A stale turn without a draft is given up on as before, with no answer.
- **The kept answer is dated at the turn's last beat,** when the draft was saved: the message's `created_at`, and the conversation's `last_active_at`. The turn's `finished_at` is still the moment it was given up on.
- **It costs nothing,** as any interrupted turn: no row in the ledger. Its hold has run out by itself, as before.
- **A draft that can't be kept never keeps its turn `running`.** There are two: one this code can't read, written by another version of it; and one whose answer's id a message already has. Readers are told that id while the answer is written, and whoever sends a message chooses the message's id, so a reader can give it to a message of its own. Either way the turn is given up on without an answer, and a warning in the log names it. Left alone, the second would have stopped the worker at that turn in every run, for every account, and failed every read of that conversation. Nothing else is caught: a database that fails still fails the job, or the request.
- **A question sent under the id of a kept answer is refused as any taken id is,** with a 409. Whoever asks gives up on a stale turn before the new message's id is looked up, so the kept answer is there to be found. Looked up first, the id would have seemed free, and the database would have refused the question afterwards, as an error nobody had expected.

**The locks.** Writing an answer changes the conversation's row, so giving up now holds the conversation as well as the turn.

- **Whoever looks** (`give_up_on_stale`) first asks, in one statement that holds nothing and changes nothing, whether the conversation has a stale turn at all. Every read of a conversation does, and nearly always finds none. Only if there is one does it lock the conversation's row, then the turn's, in the order `ask` and `finish` take them. Then it asks again whether the turn is stale, and records. It waits for the locks if it has to: whoever holds them is about to be done.
- **The worker** (`give_up_on_stale_everywhere`) takes its batch of turns as before, skipping those another transaction holds. Then it takes their conversations, in one statement, skipping those another transaction holds: someone reading one, a question being asked, the turn's own late `finish`. A turn whose conversation it didn't get is left as it is, draft and all, for the next run.
- **The worker never waits for a row's lock.** It takes turn before conversation, the other way round from everyone else. Taken by waiting, that order could wait in a circle with someone who holds the conversation and waits for the turn. Taken by skipping, it waits for neither.
- **One wait is left, and it is for no row the worker takes.** If another transaction is at that moment adding a message under the very id of the answer the worker is keeping, the worker's insert waits until that transaction has ended, and then finds the id taken: see "A draft that can't be kept", above. That transaction is a question being asked in another conversation. It has its locks already and needs none of the worker's, so there is no circle in it, and it is over in a moment.

**Decided:**

- **The draft is saved with the beat, every 15 seconds,** not with every piece. One statement serves both, and a write for every piece of an answer would be a round trip to the database for every token.
- **Not from the turn's stream in Valkey.** The stream runs out at the very moment the turn turns stale: both last a minute from the same beat. Valkey keeps nothing on disk. And the stream's bytes are in the format the browser reads, which `actio.api.ui_stream` writes: neither `actio.chat` nor the worker may import it.
- **The answer keeps the id the stream named.** So the id is saved with the draft. A reader who saw the answer arrive finds it under the same id, and nobody who gives up has to be handed one: no route changes.
- **One column, not a table of its own.** The draft is rewritten whole at each beat, and used once at most, by whoever gives up. It comes along when a running turn's row is read, as for a conversation's page, and is in nothing the API answers.
- **Dated at the last beat.** Dated when it was given up on, the worker would move a conversation to the top of its owner's list ten minutes after the owner last did anything in it.

**What it costs:**

- **A write of the whole answer so far, every 15 seconds,** for each running turn, where a beat wrote one time.
- **Giving up takes the conversation's lock.** Someone who looks at a conversation with a stale turn waits for whoever holds it, and the worker leaves such a turn for ten minutes more.
- **About 15 seconds of an answer are lost:** what it wrote after its last beat. More when its last beats didn't reach the database: a beat that fails is only tried again at the next. A turn that dies before its first beat keeps nothing, as before.
- **Going back to the code from before this step needs the migration undone first,** or the drafts emptied. That code gives up on a turn with one statement that leaves its draft where it is, which the table's check refuses. What is kept can be that much shorter than what a reader had been shown. It can also hold one piece more: a piece is taken into the answer before it is streamed, and a beat can come in between.

**Measured,** on a Postgres 17 of its own, migrated by the `migrate` role:

- **a beat:** 1.9 ms without a draft, as before: the median of 200, each with its commit. With a draft of 2,000 characters 2.0 ms, with 16,000 2.8 ms, and with 64,000 3.7 ms;
- **a look at a conversation that has no stale turn:** 2.4 ms with its commit, in one statement that holds nothing;
- **a run of the worker over 600 stale turns, two in three with a draft of 2,000 characters:** 500 given up on in 1.7 seconds, the other 100 in 0.3, and 400 answers kept. That is 3.4 ms a turn, where a run of 500 took 16 ms when giving up was one statement: each kept answer is written as any answer is, in a savepoint of its own. The conversations of a batch are held that long.

**And in containers,** the stack of the end-to-end tests, in a real browser. Two guests each asked a question whose answer comes a word a second. The API's container was killed 23 seconds in, 7 seconds after each turn's first beat, and started again 69 seconds later:

- **the guest who came back** had been shown 22 words. After a reload the page showed the answer as the beat had saved it, 14 words, with "The server was restarted while this answer was being written." and **Try again**. The turn was `interrupted` at the moment of the reload. The answer and the conversation were dated at the beat, 77 seconds earlier. Nothing was counted as used;
- **the guest who never came back:** the turn said `running`, draft and all, until the worker's next ten-minute mark, 6 minutes after its last beat. Then the worker's container gave up on it, with the same outcome: the answer kept, dated at the beat and shown by the conversation, no row in the ledger, and `gave up on stale turns: 1` in its log.

**Twenty-four mistakes were planted,** one at a time, in a scratch copy of the tree: in the draft and the beat; in giving up (the draft left out, the answer's date and its id, the two drafts that can't be kept, the savepoint); in the locks (the look that holds nothing, the second look under the locks, the order of conversation and turn, the worker waiting for a turn or for a conversation); in asking (the id looked up before a stale turn is given up on); and in the table (the check, and a JSON null for no draft). Twenty failed a test at once. Four failed none, and each got its test: the second look under the locks, which the review had named; the order of the two locks for whoever looks; that nothing but a taken id counts as a draft that can't be kept; and that asking for another answer gives up on a stale turn first.

**Still not done:**

- **what a process wrote after its last beat is lost,** and a turn that dies before its first beat keeps nothing;
- **a hold that ran out still shows as held** in `GET /api/usage` until the account's next question, as the revision above says.

### 2026-11-20: a hold that ran out is no longer shown as held

"A hold that ran out still shows as held in `GET /api/usage` until the account's next question", still not done in the two revisions above, is done where the usage is read: reading it first gives back the holds that have run out ([ADR 0020](0020-usage-limits-on-turns.md), revision "the counters catch up"). Nothing changed for it in how a turn runs, is given up on, or keeps its draft.

### 2026-11-23: a turn that ends after it was given up on says so

**What was wrong:** a turn whose process is only slow can be given up on while it is still being written: someone looks at its conversation a minute after its last beat reached the database, or the worker does (revisions "the worker gives up on turns nobody looks at" and "what a dead process had written is kept"). Its record is then what giving up wrote: `interrupted`, with its draft as its answer, no counts, and nothing paid. When the process's answer ended after that, `finish` found the turn no longer `running` and left it as it was (`left`), as decided. But the turn's readers were told otherwise. Its stream ended with `finish`, which said `completed`, with the model's counts and, since the same day, how much of the window the conversation takes. (It named no credits: a turn given up on was never paid for.) The page reads a conversation again only after a stream that ended any other way than well ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)), so it showed the whole answer, what it took and the meter's figure, none of which the server has, until it next read the conversation. A turn whose conversation was deleted meanwhile, by a process of the API that doesn't write the turn and so can't stop it first, ended the same way (`gone`): nothing of it was left to record anything in, and its stream said `completed`, with its counts and what it had cost.

**What is done:**

- **What became of a turn's outcome is said with its end:** `Ended.recorded` in `actio.chat.answering`, `finish`'s own answer, `recorded`, `left` or `gone`. `_write` in `actio.api.turns` decides by it.
- **A stream never says what wasn't recorded.** When the outcome wasn't recorded, the readers get no `finish` and no `message-metadata`: after the answer's last part, an `error` chunk with words for a person, and `[DONE]`, as a stream that was lost ends. For a turn given up on, "This answer was given up on before it ended. The conversation shows what was kept of it." (`ui_stream.GIVEN_UP`). For one whose conversation was deleted, "This conversation was deleted while its answer was being written." (`ui_stream.GONE`).
- **It goes through the turn's stream of events,** like everything a reader is told, so a reader who joined while the turn ran is told the same, byte for byte.
- **The page reads the conversation** after a stream that ends in an error, as after any other (`resync`), and shows what is kept: the draft as the answer, the record's outcome under it in the page's own words, and the meter's figure from before. Nothing changed in the page for it.
- **The warning in the log stays:** "it ended after it had been given up on".

**Giving up stays final.** The answer that ends late isn't kept, and isn't paid for, as decided in the two revisions named above. Once a turn is given up on, its conversation can move on: whoever looked has been shown the draft as the answer, and may have asked again after it, or asked for another answer. An answer that took its place afterwards would be slipped in behind their backs, and the hold on its credits ran out with its beat.

**Options considered, and not built:**

1. **Record the late outcome over the given-up one:** the answer that arrived whole takes the draft's place, `completed`, and is paid for.
    - Con: a record that changes after it was final, under a conversation that may have moved on, as above.
2. **Read the record back, and send it as the stream's last metadata,** as a failed turn's outcome goes before its error.
    - Con: a read at the turn's last moment, for what the page reads anyway once the stream ends in an error. And the record's turn would stand on a message that is not the record's: the stream has given the reader the whole answer, and the record keeps the draft.

**Why it surfaced only now:** it was found by reading the code when a turn's record gained how much of the window its conversation takes ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), revision "a turn says how much of the window its conversation takes"): the stream said a figure that no record held. It takes a process that is silent for a minute and goes on after it. The tests of a turn that ends after it was given up on held what is kept and what is paid, and that whoever read along saw the words arrive: not how their stream ended.

**Tests:**

- in `test_turns_running_api.py`: a turn given up on with its draft, which then ends, read along by the request that started it and by a reader who joined while it ran: no `finish`, no metadata but the `start` chunk's, an error in `GIVEN_UP`'s words, and `[DONE]`, the same bytes for both; the conversation as giving up left it, the draft its answer, no counts and no figure; nothing counted or held. And a turn whose conversation was deleted as another process deletes it, with no stop first: the same ending, in `GONE`'s words. Both failed on the code before, where the stream ended with `finish-step` and `finish`;
- a recorded stream of a turn given up on and then ended (`given_up.sse`, `test_turn_fixtures.py`), which the real `ai` package reads as an error, with no ending of its own (`tests/contract/turn-stream.test.ts`). Nothing else changed in the recorded files;
- in the page's component tests (`components/chat/chat-app.test.tsx`): after that stream, in which the whole answer arrived, the page reads the conversation, and shows the kept draft, shorter than what arrived, with the record's outcome under it and "Try again", no line of what a completed turn took under it, and the meter's figure from before.

**What it leaves:**

- **A usage warning that such a turn was the first to earn isn't sent.** A turn whose conversation was deleted meanwhile is still counted, and can be the one that takes its account past 75 % or 90 % of a limit. The notice of that goes out beside a turn's ending, which this stream no longer has. The counts themselves are right whenever the usage is read; only that one notice is missed.
- **A turn whose conversation was deleted by another process is still counted** for what it used, as before, and as an answer that a delete stops first is.
- **The page's words for an interrupted turn,** "The server was restarted while this answer was being written.", didn't bear out a turn given up on while its process was only slow, until the same day, when [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the page says which limit an answer reached", changed them.

### 2026-11-28: the runner runs a gateway's request too, which a hang-up stops

A chat completion of the developer gateway's ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)) is asked of its models in the app's `TurnRunner`, as a turn is, so that a shutdown ends it as it ends a turn: the turns' grace, then halted as `interrupted`, recorded while the database is open, and its request answered 503. Asked in its request's own task, it would run on for as long as the web server waits for its requests, 25 s, and then be cut off: its program's connection closed without a word, and what it cost recorded while the application shuts down around it.

- **What the runner runs is named by its kind:** `runner.start(id, work, kind="request")` names the task `request-<id>`, and the line the log says when the work raises `request <id>: it ended with an error`. `kind` defaults to `turn`, and a turn's names and lines are as they were.
- **Its request reads along, and is the only reader:** it waits for the first of the outcome, which the work hands it, and the program's hang-up. A program's answer has nobody else to read it, nor anyone to join it later, so here, and only here, a connection that closes stops the work: `runner.stop(id)`, which halts it as `stopped` and waits until it is recorded, what was written counted by guess. A turn's reader who leaves still ends nothing.
- **A mistake of Actio's own in the work is the request's to raise,** once: the work hands it over, and the runner has nothing to log.

**Tests:** `test_turn_runner.py`, a request's task and its line; `test_gateway_api.py`, a shutdown that answers a request 503 and leaves no task, and a mistake raised once; `test_turns_live.py`, a program that hangs up over a real connection.

### 2026-12-11: a question's request is given up only once the server has answered it

**What was wrong:** a question whose Stop was pressed before the server had answered its request was stored and answered all the same, unseen, and counted against its account. Stop gave up the request that asks for an answer (`POST /api/conversations/{id}/turns`) at once, as "The page, in this step" above says: the chat library aborted it, said that the reading had ended, and the page read the conversation and stopped the turn it found running (`resync({ stop: true })`). When the abort came before the server had committed the turn, that read found no such question: the words went back into the box, the files came back as rows, and the server, which never takes a closed connection for a stop, stored the question and wrote the answer. Nobody read it until the conversation was read again. "Try again" under a turn asks by the same request (`answer_to`), and had the same fault.

Measured on 2026-12-11, on the running stack (`make up`, the shipped local models), in the real page, in Chromium 158, Firefox 159 and WebKit 27.2 (Playwright's), a guest each, Stop clicked 0, 20 and 100 ms after it showed, a round each:

- **with a file attached,** the question came back into the box with its file, and the answer was written all the same, 9 of 9. The request takes 117 to 176 ms there until its answer begins: the question is embedded before the turn begins;
- **without a file,** the words came back in the 3 rounds at 0 ms, and the answer was written all the same in 2 of them: in Firefox's the request never reached the server. At 20 and 100 ms the turn was found and stopped, 6 of 6: the request is answered after 19 to 44 ms there.

**Why it surfaced only now:** the tests stopped an answer that had begun, and a question's first moment without a file is a few tens of milliseconds, 19 to 44 ms as measured above. Since [ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md) a question with files is embedded before its turn begins, 117 to 176 ms, and Stop stands where Send stood: a second press on Send's place falls into that moment.

**Decided: the page gives a turn's request up only once the server has answered it.** The fix is in the page's transport, below the chat library, and nowhere else (`fetchTurn` in `apps/web/lib/chat/turns.ts`): the request that asks for an answer is never given up before the server has answered it, whoever asks for it to be given up, Stop or the conversation leaving the page, at which the library gives it up too. The library's signal never reaches the browser's request, which has one of its own. Once the server has answered:

- **with the stream,** the turn is committed, by the API's own order ("Starting a turn" above: the turn's stream is opened, the transaction committed, and only then does the response begin). The request is given up at that moment, nothing of the stream read, as it would have been, and everything after it is as before: after a Stop, `resync({ stop: true })` finds the turn running and stops it;
- **with a refusal,** nothing was kept. The library, asked to give the request up, takes whatever comes for that end and says nothing of an error, so the transport keeps the refusal, and the page asks for it (`unheard`) when the library says that the reading ended, which it does right after (`onFinish`). The page says it through the one function that says a refusal the library reports (`wentWrong` in `apps/web/components/chat/chat.tsx`): its notice, a usage limit handed to the usage limits, and the question's words and files back, the files the page's again. The library runs `onFinish` with the component's newest closures, also once the conversation has left the page. A callback handed to the transport, made once for a conversation, would have reached the newest of them only through a ref written while the component draws, which `make lint` refuses (`react-hooks/refs`, of `eslint-plugin-react-hooks` 7.1.1: "Cannot update ref during render").

And a bound: **20 seconds after it was asked to be given up, a request the server still hasn't answered is given up as before** (`GIVEN_UP_AFTER_MS`). The API gives a question 15 s to be embedded before it refuses it (`SEARCHED_WITHIN` in `actio.api.turns`): the page's bound is above that. Without one, a Stop on a connection that died would wait for as long as the browser does.

- **Stop asks what it asked before:** the library's `stop()`, which now settles only once the request is answered or given up, and then the read and the cancel. Nothing new is asked of the server, and the component keeps no timer.
- **While a Stop waits, the page says so:** the line that waits for the model says "Stopping…" in the place of "Waiting for the model…", from the press until `stop()` has settled. One element whose words change, a `role="status"`: a screen reader is told once. The button stays Stop, and a second press asks nothing more of the server.
- **A conversation left in a question's first moment is still no stop:** its request is given up once it is answered, and nothing is cancelled.
- **A join's request is given up at once,** as before: its turn exists already.

So "Stop ends the reading at once", in "The page, in this step" above, holds once the server has answered the question's request.

**Not chosen:**

1. **The API asks whether its request is still open before it begins the turn** (`request.is_disconnected()`). It would make leaving a stop in a question's first moment: a question sent a moment before a reload, a look at another conversation or a lost connection would be dropped, against "a reader who leaves ends nothing" above. And it only narrows the race: the close reaches the API through the proxy some time after the page read the conversation.
2. **The page asks the server again until the question appears,** looking after the Stop: requests on a timer, with a guess at how long a question can still appear, up to the 15 s above and more. The request that is already open says it exactly, with nothing asked.
3. **The page holds its Stop until the library's status is `streaming`.** Read in the installed `ai` 7.0.166 (`makeRequestImpl` and `processUIMessageStream`): the `start` chunk writes the message without changing the status, and `start-step` writes nothing, so the status stays `submitted` until the model's first piece, up to a minute after the server had the turn. And a Stop held in the component is lost when the conversation leaves.

**Measured,** the supervisor's, 2026-12-11, on the development machine, by scripts outside the repository, in the same three engines.

**Before it was built,** emulated below the page's own code, by an init script that wraps `window.fetch`, on the running stack, in the real bundle: 18 of 18 rounds, with and without a file, Stop 0, 20 and 100 ms after it showed, ended with the turn `stopped` at the server, the question in the conversation with "This answer was stopped before it was finished." and "Try again", nothing in the box, no row, and no answer written 8 s later. Stop was gone 24 to 182 ms after the click with a file, 4 to 33 ms without.

**The look,** on the running stack built from this step's tree (`make up`), with its shipped models, each engine a new guest, Stop pressed by a click as soon as it showed:

- **with a file,** Stop was clicked 50 to 68 ms after Enter. The line said "Stopping…" for 86 to 109 ms, until the request was answered, 119 to 148 ms after it was sent; the browser's request ended 1 to 2 ms after its answer began, as aborted. Then one read, one cancel and one read: the turn `stopped`, at once and 8 s later, the question in the conversation, nothing in the box, no row, the document kept, and the same after a reload. The session's usage was 0 credits before and after: a turn stopped before it wrote anything costs nothing (`actio.chat.answering`);
- **without a file,** the request was answered after 19 to 24 ms, before the click at 39 to 58 ms: a Stop as before, with no "Stopping…";
- **"Try again" stopped** 65 to 79 ms after its press: the turn `stopped`. Chromium's click came before the request's answer, and the line said "Stopping…" for 16 ms; in the other two the request had been answered;
- **the request held back 600 ms on its way, and Stop pressed twice:** "Stopping…" for 628 to 640 ms, the button Stop meanwhile, the keyboard on it in Chromium and Firefox (WebKit puts the keyboard on no button at a click), and one read, one cancel and one read;
- **a request never answered:** "Stopping…" for 20.0 s, the request given up 20,026 to 20,040 ms after it was sent; the read then found no conversation, and the words were back in the box, with no notice;
- **a refusal given in the server's place,** a 429 in the API's form, 400 ms late, while a Stop waited: its notice, and the words back in the box;
- **"New chat" in a question's first moment, without a Stop,** the request held back 400 ms: the browser's request ended 0 to 3 ms after its answer began, nothing was cancelled, and the turn was `running` 8 s later. **With a Stop first:** one read, one cancel and one read, and the turn `stopped`;
- **a Stop once the answer had words:** as before, with no "Stopping…", and 45 to 46 credits counted for what was written.

**The end-to-end test, on a stack built from a copy of the tree with the library's signal handed to the browser's request again,** as before this step: it failed, "Stopping…" never on the page, and the spec's other 8 tests passed. **Twenty mistakes were planted** in that copy, one at a time, in the fetch and in the page. Seventeen failed a test at once. Three failed none, and each got its check: the bound's number, which the tests named and never stated; "Stopping…" left to be said under the next answer asked for; and "Stopping…" as a second element inside the line that waits.

**Tests:**

- `apps/web/lib/chat/turns.test.ts`, with a `fetch` of the test's own: a request never given up is the browser's own, with a signal of its own, its stream handed on and a refusal thrown as the problem it is, kept for nobody; given up before it is sent, it is never sent; given up before its answer, it is waited for, and given up once the stream comes, nothing of it read; refused then, the refusal is kept, handed back once, and thrown on; unanswered, its failure is thrown on and nothing is kept; unanswered for 20 s after it was given up, it is not given up 1 ms short of that and is at 20 s, the number itself held, the time before the Stop counting for nothing; no timer is left once it has ended; after its answer began, it is given up at once; and a join is given up at once, with the library's own signal;
- `apps/web/components/chat/chat-app.test.tsx`: Stop pressed while the question's request has no answer, the request not given up, nothing read or cancelled, "Stopping…" in the line that waited for the model and nothing else in it, the box empty and the button Stop; then the stream, the request given up, one read before the cancel, one cancel, and the question with its turn stopped and "Try again". The line waiting for the model again under the next answer asked for; the same for "Try again" stopped; Stop pressed twice; a refusal that comes instead, its notice and the words back, and a usage limit's, handed to the usage limits; Stop and then "New chat" before the answer, the turn stopped all the same; and "New chat" without a Stop, the request given up once answered and nothing cancelled;
- `apps/web/components/chat/attached.test.tsx`: the same with files, none of them back and none deleted, also once the conversation is left; refused instead, the files back and the page's again, one taken off deleted; and no answer within 20 seconds of a Stop, the request not given up a second short of that and given up at 20 s, then the words and files back and none deleted from then on. That last case was "was stopped before its answer began", which waited 20 s with this change: the one test written before it that the change failed;
- `apps/web/e2e/turns.spec.ts`: a file attached and ready, the question's request held back on its way to the server until the test has seen "Stopping…", and Stop pressed meanwhile, nothing back in the box or the rows by then: "Stopping…", then the question with "This answer was stopped before it was finished.", the box empty and no row; and the API says the turn `stopped`, no answer, and the document kept.

**What it leaves:**

- **a Stop on a connection that died says "Stopping…" for up to 20 s;**
- **a question that got no answer, a 500 or a proxy's 502, may still be stored after the page read that it hadn't,** as before ([ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md), "Measured");
- **a conversation left in a question's first moment, whose question the server then refuses:** nobody is on the page to be told, and its files go with the hour. A usage limit's refusal is handed to the usage limits all the same, which hold it for the session;
- **the request of a conversation that was left stays open until it is answered,** or for 20 s.

### 2026-12-17: a turn is begun below the routes, since a channel begins turns too

**What changed:** what a turn's start does between its pace and its stream, "Starting a turn" above with all that later decisions added to it, the models' chain, the documents' search, the plan's answers at once, the room, the budgets, the breakers and the credits, is written once, below the routes: `begin` in `actio.chat.starting`. A channel begins turns too, the first a private chat on Telegram, whose message has to become a turn by the very order a message in the page does: written twice, the two orders would drift apart.

**Why only now:** until Phase 5 the page was the only caller, and the order lived in its route, `start_turn` in `actio.api.turns`, where nothing but HTTP could use it. The gateway's requests have no turn: a chat completion, a message and a response are asked by an order of their own ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)), which stays where it is.

**What stays the route's:** the request and its body, an unknown model refused before the pace, the pace (`limits.turn`), the problem each refusal is answered with, the `start` chunk, the stream's opening, the commit, the credits given back when either fails, and the readers. A refusal leaves `begin` as an exception of the domain, never as a `Problem`. What a person is told of one that isn't about HTTP, the usage limit's, the providers' budget's, the answers at once', a model not ready's and the search's, is there too, for a route and a channel alike.

**Nothing else changed:** no status, member, sentence, order of checks, statement or log line's text; the lines that moved are the logger `actio.chat.starting`'s. `begin` commits once, as the route did, to end its first read, which wrote nothing, before the question is embedded; the turn is its caller's to commit, as "Starting a turn" says.

**Tests:** the route's are the tests of the move; `test_starting.py` adds a turn begun and answered with no HTTP in the way, and a refusal that leaves nothing behind once its caller rolls back.

### 2026-12-18: a channel's turn is begun with the installation's knowledge base, and told of the search in a sentence of its own

`begin` takes `knowledge`, which the channels' replies alone pass: with it, the look before the first commit reads the `ready` documents of the installation's knowledge base too, and the turn is searched among them beside its branch's ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)). So "for a route and a channel alike", in the revision of 2026-12-17, no longer holds of one sentence: a chat whose question couldn't be embedded is told `CANT_BE_LOOKED_UP`, which stands in `actio.chat.starting` beside `CANT_BE_SEARCHED`, the page's, since that one speaks of the documents of the conversation, and a chat has none of its own. The order, the one commit and every other sentence are as they were. The rest of this record stands.

### 2026-12-24: an answer whose id was taken while it was written is kept under another

What no longer holds: under "what a dead process had written is kept", "The answer keeps the id the stream named", for an answer that ends in the ordinary way after a message took that id.

**What was wrong:** an answer's id is told to its readers with the stream's first chunk, and stored with the answer, at its end. Whoever sends a question chooses its id. So a reader could send one under the answer's id, in another conversation, while the answer was written. Giving up on a turn met that ("A draft that can't be kept"); `finish` didn't. The database refused the answer, and with it the whole outcome: every word had been streamed, nothing was kept, and nothing was counted. That was a free answer, as often as one liked.

**What is done:**

- **`finish` writes the answer in a savepoint,** as giving up writes a draft. When a message already has its id, the answer is written once more, under an id made then, and a warning names the turn. Any other error is raised as before.
- **The turn ends as any other:** its outcome, its rows in the ledger, its credits and the job for its conversation's title. The message that took the id stays as it is.
- **The stream's last metadata names the id the answer is kept under** (`Ended.answer_id`), among the versions of the answer.

**Decided against:** keeping the id free from the start, by a row for the answer when the turn begins. It is a write for every turn, and an answer without words in every read, for what only somebody who takes the id on purpose meets.

**What it leaves:** the page of whoever took the id holds the answer under the id it was told first, until it reads the conversation again. A question asked there until then is refused, since it names a message its conversation doesn't have. A turn given up on whose draft's id was taken still keeps no answer, and costs nothing.

### 2026-12-25: a turn stopped before it wrote anything may cost its prompt

In the revision of 2026-12-11, of what was seen with a file, "a turn stopped before it wrote anything costs nothing" was the rule of that day, and the 0 credits are what was seen then. Since 2026-12-24 such a turn costs the guess at its prompt once a model was asked, and nothing when it is stopped before that, as while it waits at a model's gate: the same click may now move the session's usage. Why: [ADR 0020](0020-usage-limits-on-turns.md), revision of 2026-12-24.

### 2026-12-30: the page keeps trying while the server can't be reached, and Stop is there while it only looks

**What was missing:** two items of "Still not done" in the revision of 2026-11-17, which this does.

- **"The page doesn't keep trying while the server can't be reached. A look that fails stops the looking; a reload starts it again."** The read of the conversation that asks how a turn stands was made once, after the page's own answer broke off as after a Stop or a join that read nothing. Where no server answered it, the page said so and asked nothing again.
- **"There is no Stop while the page only looks."** The one way to end such an answer was another window, or deleting its conversation.

**What the page does now.** Once a conversation is on the page, a read of it that finds no server, that is, one that gets no answer at all, or one of 500 or more, as the proxy's own 502 and 504 are, is one the page still owes. It makes it again by itself until a server answers it, whatever it was for: how an answer stands whose reading broke off or was stopped, a join that read nothing, a look, or a version that is gone:

- **When:** a second after the read that failed, then 2, 4, 8, 15 and 30 seconds after each try that failed, and every 30 seconds from then on, for as long as the conversation is on the page. And at once when the window is seen again, and when the browser says that it is online again. One try at a time. A page whose window is hidden makes no try: a wait that is over by then leaves its try to the window's return.
- **Meanwhile** the notice says "Actio's server can't be reached. The page keeps trying, and goes on once it answers." A try that fails says nothing new, and a notice that was dismissed stays away. The page is as unsure of the conversation as while it first asked: no version of a message can be gone to, and the files of the last question are no rows of the box. So what [ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md) and [ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md) say of a read that couldn't be made, that a press on a version makes it first, and that the question's files are rows, holds now for a read that was refused.
- **Once a server answers,** the page shows the conversation as after any read of it: an answer that is still being written is read along with, or looked for where that was tried already, one that has ended is there with how it ended, and a question that never arrived is back in the box. The notice goes, and no other notice with it. What was used and the list of conversations are read again, since those reads failed too.
- **An answer other than these,** as that the session has ended, is said as before, and the tries are over. So are they once the reader sends a question or asks for another answer, and once the conversation leaves the page: a try under way is given up, and whatever still comes of it changes nothing and stops nothing.
- **Where the read was made for a Stop,** the answer that Stop was pressed for is stopped once a server answers, if it is still being written, and nothing else is: another answer that is being written by then is read along with, as after any read.
- **While the page only looks,** the button of the box is Stop. A press has the server asked how the conversation stands, and that answer stopped where it is still being written, and shows what was kept, or how the answer ended where it was over by then. A second press asks nothing more. A look or a try that is under way at the press gives way to it, and the page looks on once the Stop is over, also where the server refused it. While the page asks to read along there is no Stop, as before: that is a round trip.

**Decided:**

- **A timer as well as the two events.** `online` says that the machine has a network, not that the server answers, and a server that was restarted brings no event at all. A laptop that wakes says neither before its page is seen.
- **A hidden page makes no try,** at `online` either, as the list of conversations and the inbox ask nothing while hidden. Nobody is looking, and the window's return asks at once. That holds for the tries alone: the look for an answer that is being written goes on every second and a half in a hidden window too, as before.
- **The waits grow to 30 seconds, and never end** while the conversation is on the page and seen. Somebody is looking at a page that says that it keeps trying, and it costs two requests a minute.
- **A Stop is carried to the try, with what it was pressed for.** The reader asked for it, and an answer that is written on is paid for. But any length of time can lie between the press and the server's answer, a hidden window makes it long, and the page isn't told of a question asked in another window. Stopping whatever turn the server says is running by then would stop an answer nobody pressed Stop for. So the read keeps the id of the turn that Stop was pressed for, and only that turn is stopped. Where the page had heard of no turn yet, as for a Stop before the server had answered the question's request, or that of "Try again", it keeps the question's id, and the running turn is stopped only where the conversation ends with that question.
- **The first read after a press is held to the same.** Before, the turn it found running was stopped, whichever it was. Mostly that is the one that was pressed for. But an answer can end just as Stop is pressed, and a question can be refused since another window's answer is being written: that one was stopped then.
- **A request that the server was heard to refuse stops nothing.** It kept nothing of the request, and began no turn for it: where Stop was pressed while such a request was on its way, as "Try again" for a question that another window had just asked the same of, whatever is being written by then is not this page's, though it answers the same question. The conversation is read and shown, as after any refusal.
- **Only the read is tried again, never a join that broke.** A stream that is gone stays gone (the revision of 2026-11-17). So after a second break in one answer the page looks, now with Stop.
- **The notice has words of its own.** The API's, "Try again in a moment.", would tell the reader to do what the page does.
- **A read that fails only after the reader did something else says nothing of it,** where it found no server. What the reader did asks the server itself. Said after a newer read's failure, the older one's notice would be the page's, and stay there once the server had answered.
- **Stop asks the server alone while the page looks.** The chat library reads nothing then. Its own `stop()` isn't called, and no note is left for the end of its reading: such a note would wait for the next answer, and stop it when its conversation is merely left.
- **No end-to-end test breaks the page's own stream.** A browser that is told that it is offline keeps reading a stream that is open (below), and the stack has nothing that cuts one. The component tests hold it, and the look measured it in the three engines.

**Measured,** the supervisor's, 2026-12-30, on the development machine, by a script outside the repository, on the end-to-end stack with its fake model writing a word every 0.25 s, through a small proxy in front of the stack that can refuse the API's paths and break the connections that are open, in Chromium, Firefox and WebKit, which showed the same.

**Before:**

- **The API away for 4 s from the 8th word of the page's own answer of 65 words:** the page said that the server can't be reached, and asked nothing again. Sixteen seconds after the API was back it showed 8 words, no Stop and that notice, while the server had the whole answer, `completed`. After "Dismiss" there were the 8 words, and nothing that said that the answer was cut off. With the real model, on the stack of `make up`, the page had 16 words, and 159 to 186 were stored;
- **away for 3 s while the page only looked,** its join refused: "An answer to this is still being written. It appears here when it is done." with the notice, for good. The answer, long done, was never shown;
- **Stop pressed while the API was away:** the page stopped reading, and its read of the conversation failed. The turn was still `running` 8 s after the API was back;
- **a question sent while the API was away:** still on the page as a message 8 s after the API was back, the box empty;
- **a browser told that it is offline** (Playwright's `context.setOffline(true)`) went on reading a stream that was open: the answer went on arriving, in all three engines;
- **a reload in the middle of an answer** worked as the revision of 2026-11-17 says, in every variant looked at, and nothing of it is changed: a plain answer, Stop after the reload, while the model thought, while a tool's call was written, in a long conversation, eight reloads in a row, another answer, an edited question's answer, and a second window.

**After,** on the tree as it was committed, by the same script, on a stack built from that tree, in the three engines, which again showed the same but for the times:

- **the API away for 4 s from the 8th word of an answer of 65:** the notice said "Actio's server can't be reached. The page keeps trying, and goes on once it answers." The page read the conversation again 1.0 s after its read had failed, and 2.0 s after that, each without an answer, and 4.0 s after that, 3.0 s after the API was back: that read was answered. The usage and the list were read again, and the page asked to read along 0.03 to 0.04 s later. Sixteen seconds after the API was back it showed all 65 words, as stored, and no notice;
- **away for 3 s while the page only looked:** the look's notice with the one above, then the look's alone, and the whole answer once it was done, 49 words of 49, with nothing pressed;
- **Stop pressed while the API was away,** with 8 words on the page: the page stopped reading and said that it keeps trying. With the API back, the next try read the conversation, stopped the turn and read again: the page showed the 35 to 36 words the server had kept by then, with "This answer was stopped before it was finished.", and the turn was `stopped`;
- **a question sent while the API was away** stood on the page as a message for as long. With the API back, the page took it away and its words were in the box;
- **Stop while the page only looked,** its join refused: Stop was there, and "This answer was stopped before it was finished." 0.09 to 0.13 s after the press, with the 9 words the server had kept;
- **the page's connection broken twice in one answer:** after the first break the page read along again; after the second it looked, with Stop, and showed none of the answer until it was done, then all of it;
- **the page's own connection broken once, the server there,** which this revision leaves as it was: the page read along again 0.21 to 0.24 s after the break. The answer was off the page in one frame, 0.04 to 0.05 s after the break, "Waiting for the model…" stood in its place until the stream had brought it again, and the notice of the break showed in two frames;
- **a reload while the API was away:** "Actio couldn’t start a session for you.", for good, as before. Its "Try again", pressed once the API was back, brought the conversation and its whole answer;
- **with the real model,** on the stack of `make up` built from that tree, the API away for 4 s from the 15th word of an answer: the model had written the answer to its end by the time a try was answered, and the page showed it whole, 158 to 178 words on the page of 159 to 179 stored, with no notice, in each engine. A reload in the middle of an answer read along, as before;
- **the reloads of "Before",** every one again: as before. Of 86 observations an engine, those that came out other than hoped for were the two above that this revision leaves, in every engine, one in Firefox that was the script's own, which held a reader's place against a frame in which the conversation was still coming in, and one in WebKit (below).

**Not measured:** a real laptop that sleeps and wakes, a phone that changes its network, a browser's own `online`, a page that the browser kept and shows again, and how long each browser waits for a request that is never answered. The script's proxy refuses the API's paths and breaks connections, which is what a server that is away looks like to a page, and not what a network that swallows packets does. In WebKit one frame of some runs read 4 to 56 px from the conversation's end as the conversation grew under a reader who followed an arriving answer, after a reload, on the tree before this revision as on this one, which changes nothing of how the end is followed; whether that frame is painted so wasn't settled, since the script reads the page in a task after the frame's callbacks, which may come before the page's own there.

**Tests:**

- `apps/web/components/chat/keeps-trying.test.tsx`: the waits, the two events, a hidden window, one try at a time, and that the tries are made in React's StrictMode too; what a try that is heard shows, of an answer still being written, one that has ended, one to be stopped, another one than that, by its turn and by its question, and a question that never arrived; the notice, dismissed and not, and the notices that stay; what ends the tries, and that a late answer changes nothing then; the versions of a message meanwhile and afterwards; and the look, with Stop pressed while no server is there;
- `apps/web/components/chat/chat-app.test.tsx`: Stop while the page only looks, pressed twice, for an answer that was over by then, with another one being written by then, with a look under way, refused by the server, and that the next answer is written on when its conversation is left; and, of an answer that the page reads or has asked for, that another one is not stopped in its place;
- `apps/web/components/chat/attached.test.tsx`: the files of the last question, no rows while the page owes a read, and rows in the very draw that shows what was read;
- `apps/web/e2e/turns.spec.ts`: an answer that the page can only look for is stopped from there, and a page whose reads get no answer goes on by itself once they do.

**Forty-nine mistakes were planted,** one at a time, in a scratch copy of the tree, each run against the component tests that should notice: in what counts as a server that can't be reached, the waits and the two events, a hidden window, one try at a time, what a try that is heard and one that fails do to the notice, what ends the owing, what a Stop stops, by its turn and by its question, the look beside a Stop and beside a read that is owed, the versions meanwhile, and Stop while the page looks. Of the first forty, run on the first build, thirty-seven failed a test, one wasn't planted, its text standing three times in its file, and two failed none: that a read which found no server leaves the page still to hear, and that a try whose stop fails after the reader's next action says nothing. Each of the two got its test. On the tree as committed all forty-nine failed one, the nine among them that came with the two rounds of the review. And a stack built from a copy in which no read is owed and the box has no Stop while the page looks failed both end-to-end tests above, and passed the nine other tests of their file.

**Still not done:**

- **a join that broke off isn't tried again.** After a second break of the connection in one answer the page looks, with Stop, and shows none of the answer until it is done;
- **when the page reads along again after a break,** the words it had go for a moment, and "Waiting for the model…" stands in their place until the stream brings them again;
- **a page that couldn't start its session** ("Actio couldn’t start a session for you.") doesn't try again by itself: its "Try again" does;
- **nor does one that couldn't open a conversation:** the read that brings a stored conversation onto the page is made once, and again by its "Try again";
- **a read that is never answered holds back what comes after it.** The page has no time limit of its own for one: a try that hangs holds the next tries, and the first read of a Stop while the page looks holds a second press and every look, until the browser gives the request up;
- **leaving the conversation drops a Stop that was still owed:** that answer is written on, and paid for;
- **a Stop pressed before the page had heard of a turn** can't tell another answer to the same question, asked for from another window meanwhile, from the one it was pressed for, and stops it: where its own was over by the time a server answered, or where the page never heard what came of its request. A request that the server was heard to refuse stops nothing;
- **a look that the server refuses ends the looking,** as before, unless it says that the session has ended, which is said: the page goes on saying that an answer is still being written. Actio's API refuses no such read; a proxy in front of it might;
- **a page that unloads in the middle of an answer asks three things as it goes,** the list, the usage and the conversation, which go with it.

### 2026-12-30: a conversation that is gone says so

**What was wrong:** a conversation deleted in one window while its answer was being written stayed on the page of another, whole, as if it were still there.

"Deleting a conversation stops the answer that is being written in it first", in the decision above, and "a stream that ends cleanly brings the turn with its last chunk, however the turn ended: completed, stopped elsewhere, interrupted. Nothing more is read", in the revision of 2026-11-17: so the other window's stream ended well, with a turn that said `stopped`, and the page took that for another window's Stop. It said "This answer was stopped before it was finished." under a conversation that the server no longer had. The next question there was refused, "No such conversation.", and the page emptied. Nothing said that the conversation had been deleted. The stream has a sentence for a reader whose conversation is gone, but only for a turn that ends after the delete with nothing left to record it in, and the page shows no words of a stream's error.

**What the page does now:**

- **An answer that somebody else stopped has the page read the conversation, once.** That is one whose stream was read to its end, and whose turn says `stopped`: this page's own Stop ends its reading before that. "Nothing more is read" holds for the other endings. Where the conversation is there, the page shows what it showed;
- **where a read finds no conversation, and the server had it, the draw that empties the page says so:** "This conversation was deleted. A question asked here starts a new one.", with "Dismiss", which puts the keyboard on the box. Whatever made the page read: an answer that was stopped, or that broke off, a look for one that it only looks for, a try once the server is back, a version that is gone, or a question that was refused because the conversation is gone, whose "No such conversation." it replaces;
- **that the server had it, the page knows** as it knows when to give a conversation its address: it was stored, or an answer of it came. A new chat whose first question was refused is one that the server never had, and is as before. And once the page has said it, it is as in a new chat: the next question is that one's first, and if it is refused, the page says why;
- **the question whose answer was being written goes back into the box,** where that holds nothing, as after any read that hasn't got it;
- **the list of conversations is read again then,** since its row for that conversation is gone too. Nothing else read it where a press on a version found the conversation gone, and where an answer's end did, the list had been read at the end of the stream, before the delete was done: the row would have stood, marked as the one on the page, beside a page that says that it was deleted. The review found this, and the first build had it.

**Decided:**

- **The server is asked, and nothing is guessed from the stream.** A Stop in another window and a delete end it alike, by the API's own order. That the API could say which was not weighed further: its delete stops the turn before it deletes anything, and a turn that ended isn't told of it.
- **One read, and no looking for a delete.** A conversation deleted while nothing is being written in it is found out at the next thing the page asks of it. A page that asked every so often whether its conversation is still there would ask for every open tab, for what is rare.
- **The page's own words, in the place of the API's.** "No such conversation." says neither that it was there nor what a question does now.

**Measured** on 2026-12-30, before it was built, on the end-to-end stack, in Chromium, Firefox and WebKit, which showed the same: a conversation of two exchanges, deleted by another window's request while its second answer was being written. The stream ended with the turn `stopped`. The page made no read of the conversation, showed its four messages and "This answer was stopped before it was finished.", and kept its address. A question asked then was answered 404, "No such conversation.", which the page said in those words; the read after it found none, the page emptied, and the question was back in the box.

**After,** on the stack built from the tree with it, the same scene in the three engines, which showed the same: the stream ended with the turn `stopped`, as before. The page then read the conversation, once, and was answered 404; it emptied and said "This conversation was deleted. A question asked here starts a new one.", with the question whose answer was being written back in the box, and the list had no row of the conversation. A question asked there was answered, the first message of a new conversation.

**Still not done:**

- **a conversation deleted while nothing is being written in it stays on another window's page** until that page asks something of it. A question asked there is then answered with the sentence above, and is back in the box;
- **what the box of an emptied page holds is kept under the conversation that is gone,** as its draft ([ADR 0095](0095-a-question-not-yet-sent-is-kept-with-its-conversation.md)): once the reader has left it, or loaded it again, nothing shows it any more. Sent from there, it starts a new conversation;
- **the files of a question that comes back so are rows that say "Ready",** though the server deleted them with the conversation where no other held them: the question is then refused for them, and the row says so;
- **the answer ends a moment before its conversation is gone,** since the delete stops it first. A read that came in between would find the conversation there, and the page would show it until it next asks. The delete holds the conversation's row within milliseconds of the stop, and a read waits for that: in 30 runs of the end-to-end test in a row, several at once, and in the nine looks after the build, the read found none each time;
- **deleted from the list of the very page that reads its answer,** a conversation is read once more on its way off the page, for nothing. Were that read answered before the delete's own request, the page would say for a moment that the conversation was deleted, to the reader who deleted it, before the new chat takes its place: in 36 such deletes, twelve in each engine, no frame said so.

**Tests:** `apps/web/components/chat/deleted.test.tsx`: the page emptied and the sentence said in one commit, of a stored conversation and of one that began on the page, read by its own request, read along with, and only looked for, after a break and after a try; the question back in the box and other words left there; a question asked afterwards; one asked into a conversation that is gone, a usage limit's besides; and a conversation the server never had. `chat-app.test.tsx` beside it: an answer stopped elsewhere whose conversation is there, one read, and nothing more said. `versions.test.tsx`: a press on a version there, and the list read again, once, which has the conversation no longer. `apps/web/e2e/turns.spec.ts`: a paced answer, the conversation deleted through the API with the page's own session, the page emptied, and a question asked there answered.

### 2027-01-01: a press on Stop does nothing of its own

Stop and Send are one element in the box's row: two branches that React draws into the same `button`, so that the box is as large with either in it, and so that the keyboard stays on the button as a question is sent ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the keyboard goes on where what it was on is turned off or leaves the page"). A press on Stop has the page stop reading. Where the library says that the reading ended before the browser has carried the press out, the page has drawn the button as Send by then, and what a press on Send does is to submit the form. So a Stop with words in the box sent them.

**Measured** on 2027-01-01, on the end-to-end stack built from the tree before this, in Playwright's Chromium, Firefox and WebKit: an answer paced at a word every half second, "And the next question" typed into the box meanwhile, then Stop, by the pointer, by Enter and by Space. After seven of the nine presses, all but Firefox's two by a key, the page had asked for a second answer, and was refused with 409: "This conversation is still being answered." stood over the box, beside "This answer was stopped before it was finished." under the answer, and the words were back in the box.

**What the page does now:** the press's own doing is prevented (`preventDefault`, in `Composer`'s Stop), whatever the button is by then. Stop stops, and the words stay in the box for Send.

**After,** on the stack built from the tree with it, the same nine presses: one request for an answer each, the first question's; nothing said over the box; the words in the box; and the keyboard on the button, which is Send and can send them, but after the pointer's press in WebKit, which puts the keyboard on no button.

**What it leaves:** the button is Send as soon as the page has stopped reading, and words in the box turn it on at once. So a second press right after a Stop lands on Send, and sends them. Measured the same day, on the stack built from the tree with this, in the three engines alike: after a double click they were refused with 409, the first answer being stopped still, and came back into the box, with "This conversation is still being answered." over it. With Enter held down for 0.7 s, long enough for the key to repeat itself, they were sent as the next question, where Enter pressed as usual, down for 0.12 s, sent nothing: that is mended with it, the repeat of an Enter being no press any more, on Send or on anything else ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the keyboard goes on where what it was on is turned off or leaves the page", the last of its decisions). The double click is what stays.

**Why now, and not at the start:** every end-to-end test and every look of Stop pressed it over an empty box, where Send is turned off and submits nothing. One component test types words first, and then presses Stop while the page only looks for the answer (`chat-app.test.tsx`, "is stopped by Stop there too, by the server alone, and shows what was kept"), and it passed: in the simulated page the fault doesn't show. It showed on 2027-01-01, when the keyboard's place after a Stop was measured with words in the box too, and Send was seen to be off for a moment: the words were on their way to be refused.

**Tests:** `apps/web/e2e/turns.spec.ts`, "Stop with words in the box stops the answer, and sends nothing", which counts what the server is asked: it failed on the stack built before the mend, at the notice. No component test holds it: in the simulated page a press is carried out before the page draws again, and the test that presses Stop over words there passed with the mend taken out.

### 2027-01-02: the frame that read short of the end is never painted

The revision "the page keeps trying while the server can't be reached, and Stop is there while it only looks" left one thing unsettled under "Not measured": in WebKit one frame of some runs read 4 to 56 px from the conversation's end as the conversation grew under a reader who followed an arriving answer after a reload, and whether that frame was painted so wasn't known, since the look read the page before the page's own observers had run.

**Settled,** on a production build of `24a25ca` with the fake model, in Playwright's builds of Chromium 158, Firefox 159 and WebKit 27.2, by a script outside the repository: an answer of 700 words arriving at 50 a second, the page loaded again after 2.5 s, and 7 s of frames read three ways, three tries an engine, 420 frames a try in Chromium and WebKit and 840 in Firefox. The conversation got higher in 21 or 22 frames of a try. Read at the frame's start, as the earlier look read, 21 or 22 frames of a try were up to 24 px short of the end, a line's height, in the three engines; read in a task after the frame's callbacks, 0 to 4. Read by a size observer made in that very frame, which is told after every observer the page made and is the last script before the paint: none, in any try. What was seen was the layout before `useFollow`'s own observer had put the reader at the end, which it does in the same frame. Nothing was changed.
