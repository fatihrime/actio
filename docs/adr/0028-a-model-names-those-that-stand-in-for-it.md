# 0028. A model names the models that stand in for it, before the first word

- **Status:** accepted
- **Date:** 2026-11-25

## Context

A model on offer runs on one server ([ADR 0013](0013-the-models-on-offer-are-a-file.md)). When that server can't answer, the turn fails, and the page says why and offers another try. ADR 0013 left that under "Not done yet": "one model per name, with no second choice when its server is away". With the cloud providers' free tiers in the models file ([ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md)), a server that can't answer is no longer rare:

- **Groq's free plan refuses a request larger than its tokens a minute,** 8,000, with 413, which the client calls a `ContextOverflowError`: no wait makes it fit. And it refuses the requests over its limit of a minute with 429, a `RateLimitedError`.
- **`gemini-3.5-flash-lite` was too busy for 11 of its 17 answers with reasoning,** on 2026-11-25: refused before a stream, or broken off in the middle of one, 8 of them in the middle of its thoughts. None of 12 without reasoning was.
- **The local model is there all the while,** with a smaller window and no limit a minute.

ADR 0027 named this step under "Known, and left": "a chain of providers, falling back from one to another, trying again, and the cloud's own timeouts come in the next steps". This one is the first part of that router: another model is asked in place of one that can't answer. A second try of the same model, the providers' own timeouts, a check of capacity before asking, budgets and a circuit breaker come later.

What the choice had to fit:

- **Everything outside `actio.catalog` asks for a model by its name in the models file** (ADR 0013), and a turn's record names that model.
- **A turn is paid for at its model's price, held before the model is asked** ([ADR 0020](0020-usage-limits-on-turns.md)): the most it may cost, with the model's longest answer.
- **A server that writes only so many answers at once has a gate,** shared by the models on it ([ADR 0023](0023-answers-that-wait-their-turn.md)). A turn waits there, and gives its place back once its model's stream is closed.
- **What a reader is shown is what is stored.** A thought is streamed as it arrives, and the stream's format has no event that takes back what was shown ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)).
- **A model's error's text never reaches a log.** It can quote the question, and Groq's names the account's organization ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md), revision of 2026-11-23; ADR 0027).
- **The title job asks a model too,** and asks it again later after an error that another try may not meet ([ADR 0025](0025-titles-written-by-a-model.md), revision "a title its model couldn't give for now is asked for again").
- **A cancellation is how a turn is stopped, and how a job is cut off** ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), [ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)). It is never a failure.

## Options considered

**Where a chain is written:**

1. **`then`, a list of other models on offer,** in the model's table: `then = ["gemini-lite", "standard"]`.
    - Pro: Groq's, the Gemini API's and a local model are different models, with their own windows, abilities and quality: "another model answers" is what happens, and the file says so.
    - Pro: nothing about a provider's model is written twice. Each stand-in keeps its own server, window, limits, reasoning settings, gate and price.
    - Pro: the file gets one key.
    - Con: every stand-in is on offer itself, and needs a price.
2. **A list of provider entries inside a model,** the plan's first idea: one name, several servers behind it.
    - Pro: the name stays abstract.
    - Con: each entry repeats a window, limits and reasoning settings.
    - Con: the same provider's model in two chains is written twice, and its limits would have to be shared between the copies.
3. **Three levels: servers, their models, and names that list them.**
    - Pro: the cleanest.
    - Con: a second way to write every models file there is.

**What the first word is,** after which no other model is asked:

1. **A word of text, or a thought.**
    - Pro: what a reader was shown stays shown, and is stored.
    - Con: the 8 of `gemini-3.5-flash-lite`'s 17 answers that broke off in the middle of their thoughts are past the point where a stand-in takes over, and still say that the answer broke off.
2. **A word of text only,** with the thoughts held back until it comes.
    - Con: no reader would see a model think, which the page shows as it happens.
3. **A word of text only,** with the thoughts that were shown taken off the page when another model takes over.
    - Con: the stream's format has no event for that. The page would show one model's thoughts above another's answer, or read the conversation again in the middle of an answer.

**Which failures move on to the next model, before the first word:**

1. **Only those that another try may not meet again:** a server away, too busy or at a limit, an answer that broke off, a provider that failed.
    - Con: Groq's 413 is a request too large for that account, which another model's window may hold. A model missing from its server, or a request one server refuses, may be had elsewhere.
2. **Every failure of a model call.**
    - Pro: nothing was shown, and another server may have the room, the model or the time.
    - Con: a request another server refuses too is asked of each.

**Whose failure a turn records, when every model failed:**

1. **The last one's.**
    - Con: Groq's model at its limit of a minute, then a local model whose window the conversation doesn't fit, would record the second: "This conversation has become too long for the model. Start a new one". A minute later the first would have answered it.
2. **The first one's.**
    - Con: a request refused by the first, and the second too busy, would say that another try won't help, when it may.
3. **The first that another try may not meet again, and without one the last one's.**
    - Pro: when an answer may come at another try, the reader is told so: the page offers it. When none may, the last says why.

**Whose price a turn is paid at:**

1. **The model that answered.**
    - Con: the credits are held before anyone knows which model will answer. A dearer stand-in would cost more than was held; a cheaper one would make a turn's cost depend on a server's state.
2. **The model that was asked.**
    - Pro: the price the reader chose is the price paid, and what is held is what is settled.
    - Con: a stand-in that costs more is paid at less, and one that costs nothing at more.

## Decision

**A model in the models file may name other models of the file, `then`, which are asked in its place, in that order, when it can't answer. Only before the first word, or thought, of an answer was handed on: after it, the answer is that model's, and its failure is the turn's. Before it, any failure of a model call moves on. When every model failed, the turn records the first error that another try may not meet again, and without one the last. Whoever answers, the turn is the asked model's: its name, its price, and no answer longer than its own may be.**

**The file** (`config/models.toml`, `actio.catalog`):

- **`then`,** in a `[models.<name>]` table, is a list of names of other models in the file. The model, then those it names, in order, is its chain.
- **A stand-in is a whole model on offer:** its own server, window, limits, reasoning settings, gate and price. Nothing more is written about it.
- **A stand-in's own `then` isn't followed:** only the asked model's list counts. So two models may name each other, and no model is asked twice.
- **Checked when the file is read,** each a mistake in one line that names the model and `then`, as the file's other checks do: a name that isn't one of the models, the model's own name, a name twice.
- **Left out, or empty,** the model has no stand-in, as before.

**The walk** (`actio_llm.router`, which knows nothing of the application): it is given the chain as links, in order, each a provider, the request for it, a name for the log, and what to hold while it is asked, the gate. It yields the events of the first link that answers.

- **One at a time, in order.** A later link is asked only after the one before it failed.
- **Before anything was handed on, any `LLMError` moves on:** too busy, a 429, a 413, a refused request, a model missing from its server, a provider that failed, a server too old, an answer that broke off with nothing in it yet, and a stream that ended without its last event.
- **After something was handed on, nothing moves on.** Something is a piece of text or of reasoning with text in it, a tool call, or the last event of a stream: a model that wrote nothing has answered too. The error is raised as it came, and no later link is asked.
- **A piece with no text in it is no word,** as a turn hands on nothing for it.
- **Only `LLMError` is sorted.** A cancellation, or any other exception, passes through as it came, from wherever the walk is waiting, and asks no later link.
- **One hold at a time.** A link that failed has its stream closed and its gate given back before the next link's gate is waited at. Two turns whose chains cross never each keep one gate while waiting at the other.
- **Closing the walk early** closes the stream of the link that is open, and gives its gate back, as closing a provider's stream does.
- **When every link failed,** one of their errors is raised, the object itself: the first one that another try may not meet again, and without one the last link's. Which errors those are is written once, `actio_llm.FOR_NOW`, which the title job reads too: `ProviderUnavailableError`, and so `RateLimitedError`, `StreamInterruptedError` and `ProviderError`.
- **Its caller is told** of each link that failed, with its error, as it happens, and which link answered.
- **With one link, the walk is that provider.**

**The catalog** (`actio.catalog`): `OfferedModel.then` holds the names. `Catalog.chain` gives a model's chain, and `Catalog.chain_status` says which of it is ready now, in order, each with its status, asked for at the same time. A model that isn't `ready` is passed over, `missing` or `unreachable` alike: it is not asked. `Catalog.status` is what it was, the model's own server's answer, reused for 15 seconds. A load ahead is the model's own, never a stand-in's.

**A turn** (`actio.api.turns`, `actio.chat.answering`):

- **The ready models of the asked model's chain are asked.** None ready: the 503 as before, with the asked model's name and its own state. The asked model not ready and a stand-in ready: the turn starts.
- **Reasoning:** a turn that asks for it, when the first ready model can't reason, is refused with the 422 as before.
- **The credits are held for the asked model,** at its price and up to its longest answer, as before. The turn's `model` is the asked one.
- **Each ready model gets a request of its own,** with the same messages: its own name on its server and its own window; told whether to reason only when it can (`thinking` as the turn asked, or else nothing: a model that can't reason must not be told); and no more output than its own longest answer, nor than was held. So no stand-in writes more than was paid for.
- **Each is asked behind its own gate,** through the walk. A turn that waited at a gate says so in the log, as before, for each gate.
- **Which limit an answer reached** is told by the window of the request that was answered: a stand-in's own.
- **The log,** in warnings, as the module's other lines: each model that failed and was passed over, with the turn's id, its name, its error's kind and the name of the one asked next; the last of a chain of several that failed, with "no other is left to ask"; each model passed over because it wasn't ready, with its state; and a stand-in that answered, in place of which model. Never an error's text: a test fails when one gets in. A turn whose model has no stand-in says what it said before, one line.
- **Everything else is as before:** when the first word came, the beat, the draft, what a stop and a shutdown do, what is recorded and counted.

**The title job** (`actio.chat.titles`): the same chain and the same walk, for the model that `titles` names, each with a request of its own (24 tokens, its own window, reasoning off for a model that can reason, nothing said of it for one that can't), each behind its gate, all inside the 30 seconds of a title. None of the chain ready: when one of them is `unreachable`, the title is asked for again later; when all are `missing`, there is none, as before. The walk's error is sorted by `FOR_NOW`, as before.

**The API** (`actio.api.catalog`):

- **`GET /api/models` lists `then`** for each model, the ids of its stand-ins, in order, empty for most. Its `status` is `ready` when it or one of its stand-ins is ready, and otherwise its own. Its `thinking` is the first ready one's, and its own when none is, as for a model that has no stand-in. `provider`, `model`, `context_window` and `max_output_tokens` stay the model's own.
- **`POST /api/models/{id}/warm-up`** answers 503 when none of the chain is ready, as a turn's route does; 204 when a stand-in is ready and the model itself isn't, since a stand-in is never loaded ahead; and otherwise as before.
- **The page didn't change.**

**The example** (`config/examples/free-cloud/models.toml`): `groq-large` names `gemini-lite`, then `standard`. Groq's free plan refuses a request larger than 8,000 tokens, and limits requests a minute: then flash-lite answers, with its larger window, and the local model when flash-lite is too busy. A question to `groq-large` may go to any of the three servers, as the file says, and its head already says what a free Gemini key means for what is sent. `default` and `titles` are the shipped model, as before. `config/models.toml` describes `then`, and names no chain: it offers one model.

**A key that isn't set still stops the start,** whatever chain names its model. The file names what an installation uses, and a stand-in doesn't make a missing key less of a mistake.

**Tests:** the walk's, with scripted providers and holds of their own, no network, each rule held by a test that fails without it; the file's three mistakes, a stand-in's own `then` not followed, and the example's chain; the chain's statuses; a turn answered by a stand-in, streamed and stored, completed, by the asked name and at its price; the stand-in's request; a failure after a word, or a thought alone, that asks no stand-in; the error when all failed; a stand-in at the end of its own window; a turn that gives its first gate back before it waits at the second, with the second full; a stop while it waits there, and while the stand-in writes; models that aren't ready, passed over, the 503 with the asked model's state, and the 422 by the first ready one; the log, with no error's text; a title written by a stand-in, put back or not by the rule, and none ready; the listing; and the warm-up.

## Consequences

- **Easier:**
    - a cloud model at its limit, or too busy, is answered for by another, with one line in the models file;
    - a request too large for Groq's free plan is answered by a model with more room, before the reader sees anything fail;
    - two turns whose chains cross can't hold each other's servers;
    - which errors are worth another try is written once, for the turn and the title.
- **Harder:**
    - **a question may go to any server of its model's chain.** On the Gemini API's free tier, what is sent may be read by human reviewers: a chain that names a Gemini model sends there whatever its first model couldn't answer;
    - **a turn is paid at the asked model's price,** whoever answered: a stand-in that costs more is paid at less;
    - **each stand-in is a model on offer,** with a price of its own, which anyone can choose by itself;
    - **a request that every server of a chain refuses is asked of each,** before the turn fails.
- **Known, and left:**
    - **a thought counts as the first word.** An answer that broke off in the middle of its thoughts says so, as before, and no stand-in takes over. Not counting thoughts would mean holding them back until the first word of text, or taking shown thoughts off the page, which the stream's format has no event for;
    - **which model answered is in the log, and nowhere else yet.** The turn's record and the page come in a later step. Until then the page takes a stand-in's answer for the asked model's, in two places:
        - **the line under the box** divides the tokens the stand-in counted by the asked model's window ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the page says how full the model's window is"). A conversation too large for Groq's 8,000 tokens, which flash-lite answers, reads as full, with more tokens than the window holds (see Measured);
        - **an answer that reached the end of the stand-in's window** is recorded so, and the page offers no other try for it, though the asked model, with a larger window, may answer one;
    - **no second try of the same model, and one patience for every kind of server.** A server that hangs holds a turn for the client's 90 seconds before the next model is asked. Both come in the next step. Since the revision of 2026-11-25 below, a model whose failure may be gone in a moment is asked once more, and a provider in the models file may say how long its server is given to begin an answer;
    - **a model whose gate is full is waited for, not passed over;**
    - **a server's health is its status,** asked at most every 15 seconds, until a circuit breaker says more. A turn's start, and a warm-up, wait for the status of every model of the chain, asked at the same time: a stand-in whose server doesn't answer the connection holds each of them for the catalog's 2 seconds, once in those 15 (see Measured). Before, only the asked model's own server could;
    - **a stop in the instant a model fails** reaches the turn at the next model's first wait, its connection: nothing is sent to that model, and the turn is recorded as stopped (see Measured);
    - **a stand-in is listed, and can be chosen by itself;**
    - **a load ahead is never a stand-in's:** a question that a stand-in answers waits for its model's load, where its server loads models.
- **How to reverse it:** for an installation, leave `then` out of the models file. In the code: `actio_llm.router`, the chain in `actio.catalog` (`then`, `chain`, `chain_status`, `Chain`), the requests and the walk in `actio.api.turns`, `actio.chat.answering` and `actio.chat.titles`, `then` in `ModelOut` with `make openapi`, and the warm-up's 204 for a stand-in.

## Measured

On 2026-11-25, on the tree as it was committed.

**Mistakes planted on purpose.** After the build and the review, 62 mistakes were planted one at a time in a scratch copy of the tree, and the tests that should notice each were run: 60 failed a test. Two of the 62 were the rules the review had found no test for, whose tests were written before the run: that a turn may not ask for reasoning because a later model could reason, and what a model is listed with when none of its chain is ready. The two that failed nothing:

- **the credits held for the first ready model, not the asked one.** The two differ only when the asked model isn't ready, and the test of that case looked at the answer alone;
- **the asked model's name, for the log's line about who answered in whose place,** taken from the first ready model: the same case.

One test now holds both: a model that isn't ready, passed over for a stand-in that costs nothing, costs the asked model's price, has the asked model's name in the usage ledger, and the log says which model answered in its place. Planted again, each of the two failed it.

**A stand-in whose server doesn't answer.** A chain's statuses were timed, for a model with one stand-in, both on servers that aren't there, asked three times by the clock given to the catalog:

| The stand-in's server | First | 5 s later | 16 s later |
|---|---|---|---|
| Refuses the connection | 0.01 s | 0.00 s | 0.00 s |
| Never answers the connection: an address nothing routes to | 2.00 s | 0.00 s | 2.00 s |

So a server that is down costs nothing, whether it is asked anew or its status is reused, and one that hangs costs a turn's start the catalog's 2 seconds for the connection, once in the 15 seconds a status is reused.

**A stop in the instant a model fails.** In a throwaway, the first of two providers failed, and the stop was given in that very moment; the second stood for an HTTP client, noting that its stream was started, then waiting as a connection does. Its stream was started and closed, the wait never ended, no event was handed on, and the stop was caught where a turn's is.

**On the real page,** the whole stack built from this tree, one guest in a real browser, with models files made for the look:

| What was set up, and asked | What the page showed, and the API's log |
|---|---|
| The default model on a server that isn't there, with the local `qwen3.5:4b-q4_K_M` in its `then`, and the same for titles. A short question | `GET /api/models` listed the model as `ready`, with its stand-in. The local model's answer, the turn over 5.5 s after the question: "first word after 4.5 s", since no stand-in is loaded ahead, 35 credits. A title, "Why do bicycle chains need oil?", written by the stand-in, the job 0.6 s. The log: "model away is unreachable, and is passed over", "model standard answered in place of away" |
| Groq's `openai/gpt-oss-120b` as the default, with `gemini-3.5-flash-lite` and then the local model in its `then`. A question of 57 characters | Groq's own answer, with a thought, folded, the turn over after 0.9 s: "first word after 360 ms", 67 credits, "150 of 8,000 tokens". Nothing in the log |
| The same, a question of 39,893 characters: 11,431 tokens by Actio's guess, more than Groq's free plan takes in a minute | flash-lite's answer, and a right one, the turn over after 1.4 s: "first word after 1.2 s", 3,237 credits. Under the box, "100% full · 12,857 of 8,000 tokens · start a new chat soon": flash-lite's count over Groq's window. The log: "model groq-large failed (ContextOverflowError), and gemini-lite is asked next", "model gemini-lite answered in place of groq-large" |
| The same, two questions of 19,950 and 20,423 characters, 4 s apart, each in a conversation of its own | The first was Groq's, with a thought, the turn over after 0.9 s: 1,399 credits, "5,386 of 8,000 tokens". The second was flash-lite's, without one, after 1.3 s: "first word after 910 ms", 1,664 credits, "6,575 of 8,000 tokens". The log: "model groq-large failed (RateLimitedError), and gemini-lite is asked next", "model gemini-lite answered in place of groq-large" |

No request of the page's was refused, and no script on it failed, in any of the five. They took four requests to Groq's chat, two of them refused, and two to flash-lite's. An answer that breaks off in the middle of its thoughts was not seen that day, and can't be brought about on purpose.

## Revisions

### 2026-11-25: a model is asked once more, and a server says how long it may take to begin

The decision asked each model of a chain once, and moved on at any failure before the first word; and every server had the client's 90 seconds to begin an answer. Under "Known, and left" it named both: "no second try of the same model, and one patience for every kind of server". They were left to this step on purpose, so that the walk could be built and looked at first, with nothing in it but the move to the next model.

**Which failures are asked again:**

1. **Every failure that another try may not meet again** (`FOR_NOW`).
    - Con: a server too busy, an answer that broke off and a connection that was never answered would each cost a second try before the model that stands in is asked, with nothing to say that the second would fare better.
2. **Only what costs little to ask again, and may be gone in a moment.** Chosen.
    - **A connection that failed at once:** nothing listens at the address, the name doesn't resolve, or the server hung up during the TLS handshake. Each was over within a tenth of a second (see Measured), and nothing was sent, so the same request goes again without a model writing an answer twice. A second try that fails so too costs as little. It can help where the second connection goes another way than the first: a name looked up again, another address behind the name, a server that hung up on one handshake. A server that is restarting is not back within that tenth of a second: the model that stands in is asked for it, as before. What the second try is worth was not measured: such a failure can't be brought about on a real server on purpose.
    - **A server that names a wait of 2 s or less** (`RateLimitedError.retry_after_s`): it says itself when it takes requests again, and the model asked is the one the reader chose. Groq names such a wait for a request that passes its minute's tokens by a little, and took the same request after it (see Measured).
    - **Not a connection that was never answered:** its 2 seconds are spent, and a second try would double the wait before a stand-in is asked.
    - **Not a server that hung up on a request:** the request may have been read, and a model may be writing an answer that nobody gets.
    - **Not a 503, a first line that came too late, or an answer that broke off:** nothing says that they are gone in a moment, and the model that stands in is there for them.

**How often:**

1. **Once for a whole walk.**
    - Con: a chain whose first server blinked would have no second try left for the next one's.
2. **Once for each model of a chain.** Chosen: each server's hiccup is its own. The pause it adds is 2 s at the most for each model; the second try itself may take as long as a first one.

**Where the turn waits:**

1. **Inside its place at the gate.** Chosen: a second try doesn't go to the back of the line, and the server is never asked for more answers at once than its gate allows, as before.
2. **Outside it, the place given back and waited for again.**
    - Con: a turn that had waited its turn would wait it again behind those that came while it paused.

**How a server's patience is said:**

1. **By the kind of server:** less for `openai-compatible` than for `ollama`.
    - Con: `openai-compatible` is Groq, and also LM Studio, which loads a model cold as Ollama does.
2. **A key of the provider, `begins_within_seconds`.** Chosen.
    - **Left out, 90 seconds, as before,** so that no installation changes by an upgrade. A short default would cut off a first question to a model that is still loading.
    - **The example's two cloud providers say 30.**

**What changed:**

- **A connection that failed at once has a class of its own,** `actio_llm.ConnectionFailedError`, a `ProviderUnavailableError`. `wire.stream_lines` and `wire.request_json` raise it for `httpx2.ConnectError`, and for nothing else, with the words of before, "can't reach …". Every other failure of the connection before an answer stays a plain `ProviderUnavailableError`, `ConnectTimeout` among them. By its parent it is in `FOR_NOW`, a turn records it as `model_unavailable`, and the catalog takes it for `unreachable`, as before. A log line that named `ProviderUnavailableError` for such a connection names the new class.
- **The walk asks a link once more** (`actio_llm.router`), when its try failed before anything of it was handed on:
    - **with a `ConnectionFailedError`,** at once;
    - **with a `RateLimitedError` whose `retry_after_s` is from 0 to `WAITS_AT_MOST_S`,** 2, after that wait. `None`, more, `inf`, `nan` and a negative wait move on, as before;
    - **with the same request,** through a new stream; **twice at most:** whatever the second try fails with is the link's failure. That is what `on_failed` is told, once for a link and after its last try, and what counts when every link failed;
    - **for each link of a chain,** each with a second try of its own;
    - **inside the link's hold,** entered once: the first try's stream is closed before the pause, and the hold is given back once the second try's stream is closed, before the next link's is waited for;
    - **a cancellation passes through the pause,** as from a hold or a stream, and so does any exception that isn't an `LLMError`, from either try. After something was handed on, nothing changes;
    - **its caller is told,** through a new callback, `on_again`: the link, its error and the pause, before the pause. The pause is `asyncio.sleep`, which a test replaces (`pause`).
- **A turn and the title job say it in the log,** in a warning: `turn …: model standard failed (ConnectionFailedError), and is asked once more`, and after a server's wait `… and is asked once more after 2 s`; the title job the same, with `conversation …:`. The error's kind, never its text, and for a turn of one model too. Nothing else changed for them: what is recorded, the first word's time, the beat, the stop. The title's 30 seconds hold the pause and the second try with everything else, and which errors put its job back is as before.
- **A provider may say how long its server is given to begin an answer:** `begins_within_seconds`, in a `[providers.<name>]` table, for either kind of server. It is the seconds from the moment a request is sent to the first line of its answer, after which the server counts as away and the next model of a chain is asked: the client's `Timeouts.first_event_s` for that provider's models.
    - **A number greater than 0, whole or not.** 0, a negative number, a string, `inf` and `nan` are each a mistake in one line that names `providers.<name>.begins_within_seconds`.
    - **`catalog.build` gives each provider's clients the catalog's `TIMEOUTS` with that one value replaced** (`ProviderEntry.timeouts`), for an Ollama and for a server that speaks OpenAI's API alike. The status calls keep their 3 seconds, and every connection its 2. Each client says how long it waits (`timeouts`).
    - **A load ahead on Ollama waits as long,** since it waits as a chat waits for its first line ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)).
- **The files:** `config/models.toml` describes the key, and names no value: its Ollama keeps 90 seconds, which covers a model's cold load. `config/examples/free-cloud/models.toml` gives `groq` and `gemini` 30 each, with the reason in a comment: a cloud server that hasn't begun after half a minute has more likely hung than is still loading, and the model that stands in is asked sooner. Its local provider says nothing. The end-to-end stack's file is unchanged.

**Tests:**

- **the walk's** (`packages/llm/tests/test_router.py`), with scripted providers and holds, and a pause that waits nothing where a test needs it: a connection that failed, asked again at once with an equal request, and its answer the walk's; a wait of 0, of a fraction and of exactly 2 s waited, and none, 2.001, 20, `inf`, `nan` and -1 moving on; the pause as long as the server asked, by the event loop's clock, with nothing asked during it; each other failure asked once; twice at most, the second error told and counted; a second try for each link; the order of a hold, the tries, `on_again` and the next hold; a cancellation during the pause, and another exception from the second try; nothing asked again after something was handed on; and what a second try handed on being the link's answer, as a first try's is;
- **the adapters'** (`test_ollama.py`, `test_openai_compatible.py`): `ConnectError` from the transport is a `ConnectionFailedError`, for a chat and for a small call, and `ConnectTimeout`, `ReadError` and `RemoteProtocolError` a plain `ProviderUnavailableError`;
- **the API's:** a turn answered at its model's second try, streamed and stored once, with the log's line; a model that fails twice, with no stand-in and with one; a stop during a pause of 2 s, recorded as stopped within a second; no error's text in the new lines (`test_turns_stand_ins_api.py`); a title written at the second try, one put back after two failures, a pause of 2 s cut off by a title's time limit, and no word of the question in the log (`test_titles.py`); the key read for both kinds, its mistakes and the files' values, a server that hasn't begun within its 0.05 s found away, for either kind, and a provider that says nothing given 90 s (`test_catalog.py`).

**Known, and left:**

- **a limit on how long a whole answer may take** comes in the next step. A server that sends lines with no word in them is waited for until then;
- **the connect limit stays the catalog's 2 s,** for status calls and answers alike;
- **a 429 that asks for more than 2 s is not waited for:** the model that stands in answers instead. Groq asks for as long as its minute's tokens take to free, and the Gemini API for the rest of its minute (see Measured);
- **the log doesn't say how long a server asked to wait, when that isn't waited:** its line names the error's kind alone. Why a model wasn't asked once more can't be read there, as in the look below;
- **the pause holds the place at the gate,** so one of a gate's places serves nobody else for up to 2 s: behind a gate of one place, as an Ollama's is unless the file says more, that is the server;
- **a server that is restarting is not back for a second try at once,** and a pause before it wasn't added: the model that stands in is asked instead;
- **the title job's 30 seconds hold the second try too,** and its own waits between its tries are still its listing's: a server's longer wait isn't followed there ([ADR 0025](0025-titles-written-by-a-model.md)).

#### Measured

On 2026-11-25, on this tree: what the HTTP client, `httpx2` 2.16.0, raises with the timeouts `stream_lines` uses and the catalog's connect limit of 2 s, each for a POST, timed from the call.

| What the server does | After | Raised |
|---|---|---|
| Nothing listens on the port: refused | 0.06 s | `ConnectError` |
| Its name doesn't resolve | 0.03 s | `ConnectError` |
| TLS, and the server hangs up during the handshake | 0.00 s | `ConnectError` |
| Never answers the connection (an address nothing routes to) | 2.00 s | `ConnectTimeout` |
| TLS, and the server says nothing | 2.00 s | `ConnectTimeout` |
| Accepts, and closes at once | 0.00 s | `ReadError` |
| Accepts, reads the request's head, and closes | 0.00 s | `RemoteProtocolError` |
| Accepts, and resets | 0.00 s | `ReadError` |

`ConnectError` is a `NetworkError`, and `ConnectTimeout` a `TimeoutException`. Both are `TransportError`s, and neither is the other: so a connection that failed at once, with nothing sent, is exactly `httpx2.ConnectError`.

**On the real servers,** the same day, with free keys, each request a made-up text sent straight to the provider:

| What was asked | What came back |
|---|---|
| Groq, `openai/gpt-oss-20b`: a request that took about half of the minute's 8,000 tokens, then one that passed what was left by 61 | The second was refused after 0.13 s: "Limit 8000, Used 3710, Requested 4351. Please try again in 457.5ms", with `retry-after: 1`. Sent again 1.0 s later, it was taken, and answered in 0.41 s |
| The Gemini API, `gemini-3.5-flash-lite`: short requests one after the other, against its 15 requests a minute | Fifteen were taken. The sixteenth, 20.8 s after the first, was refused after 0.13 s: "Please retry in 49.846993202s", a `retryDelay` of `49s` in its body, and no `Retry-After` header. Fourteen of the fifteen were answered whole in 0.53 to 1.15 s, and one in 9.90 s |
| The same model: a prompt of 100,000 characters, and one of 400,000, which it counted as 113,754 tokens | The first line of the answer came after 1.82 s, and after 3.95 and 4.51 s in two tries |
| The same model: a prompt of 800,000 characters, near its 250,000 tokens a minute, four times in three minutes | Never answered: 503 after 2.80 and after 4.12 s, and 429 twice, one of them naming the minute's input tokens (`GenerateContentInputTokensPerModelPerMinute-FreeTier`) with "Please retry in 10.78691826s". The prompt of 400,000 characters, sent 19 s after the second 503, was refused for the same limit, "Please retry in 20.008768968s" |

So the second try does what it is for with Groq, which names the time its minute needs. The Gemini API's waits were 10 to 50 s, which are not waited: the model that stands in is asked. And of the requests these servers answered at all, the slowest took 9.90 s whole, a short one, and a prompt of more than 100,000 tokens began within 4.51 s: 30 seconds are three times the slowest.

**On the whole stack,** built from this tree, one guest through the API, with a models file made for the look: the repository's fake model on the machine, given 3 seconds to begin, with the local `qwen3.5:4b-q4_K_M` after it; and Groq's `openai/gpt-oss-120b`, with `gemini-3.5-flash-lite` and the local model after it, each cloud provider given 30 seconds.

| What was set up, and asked | What came back, and the API's log |
|---|---|
| The fake model, a question that it begins to answer after 10 s | The local model's answer, its first piece 6.24 s after the question, the turn over after 7.10 s. The log, 3 s after the question: "model fake-first failed (ProviderUnavailableError), and standard is asked next", then "model standard answered in place of fake-first". Without the delay, the fake's own answer began after 0.03 s |
| The fake model stopped, while its status still said `ready` | The local model's answer, its first piece after 0.54 s. The log: "model fake-first failed (ConnectionFailedError), and is asked once more", and 1.6 ms later "model fake-first failed (ConnectionFailedError), and standard is asked next" |
| Groq, a question of 14,532 characters, and then one of 19,799, sized to pass what Groq said was left of its minute by about 100 tokens | Groq's own answer to both, the second's first piece after 2.15 s. The log: "model groq-large failed (RateLimitedError), and is asked once more after 1 s", and nothing else |
| The same, the second question sized to pass by about 60 tokens | Groq took it at once: its first piece after 1.10 s, and nothing in the log |
| The same, the second question sized to pass by about 130 tokens | Groq refused it and named a wait that was not waited, so longer than 2 s; the log doesn't say how long. flash-lite, asked next, had not begun after its 30 seconds, by the log's two times 30.009 s apart, and the local model's answer was over 12.7 s after that: its first piece came 43.04 s after the question. Before this revision flash-lite would have had 90 seconds |

The three tries with Groq show how narrow its short wait is: 8,000 tokens a minute are 133 a second, so only a request that passes by 266 tokens or fewer is asked to wait 2 s or less, and what Groq takes a request for at the door is not its count afterwards: one request was refused as 4,057 tokens, and counted as 3,932 when it was answered a second later. Asked through the walk and the client alone, outside the stack, such a pair of requests had the second refused with a wait of 1 s, asked once more and answered, 2.32 s in all. Whether flash-lite would have begun after its 30 seconds is not known: it is one request.

**Mistakes planted on purpose.** After the build and the review, 46 mistakes were planted one at a time in a scratch copy of the tree, and the tests that should notice each were run. The two tests the review had found missing were written before that run: what a second try handed on, and a title's time limit over the pause. 45 of the 46 failed a test. The one that failed none:

- **a link asked again as often as it fails so, not once.** The walk's tests never ended, and were stopped after five minutes. Their stand-in for the pause returned without letting the event loop run, so the walk went round without end, and the time limit that every such test has could not fire. The stand-in now lets the loop run once, as the real pause does. Planted again, against each layer's tests alone, the mistake failed one of the walk's when its 5 seconds were over, one of a turn's and one of the title job's.

One more was planted for the first of the review's two tests, an error after a second try had handed something on taken for the link's failure: it failed that test, and none of the older ones. The second has no mistake of its own: where the walk stands inside the title's time limit can't be changed by replacing one text. On the tree as it was committed, all 49 plantings, the 47 mistakes with that one three ways, failed a test.

### 2026-11-25: the longest an answer may take

The decision, and the revision before this one, gave a server only so long to begin an answer (`begins_within_seconds`), and 20 seconds between two lines of it, and nothing for the whole. The revision named it under "Known, and left": "a limit on how long a whole answer may take comes in the next step. A server that sends lines with no word in them is waited for until then". It was left so that the second try and the time to begin could be built and looked at first. Measured with a throwaway server, both clients were still reading a server that sends a line every half second, with words or without, when the probe closed them after 8 seconds (see Measured). By the rules, nothing would have ended them, and a turn on such a server would keep its reader, and its place at the gate, for as long as the server sent.

**Where the clock runs:**

1. **Around the turn,** in `actio.chat.answering`, around the walk.
    - Con: it would count the wait at a gate, which isn't the server's.
    - Con: an answer cut there, with nothing handed on, couldn't move on to the model that stands in: the walk would be over.
2. **In the model client, for one request** (`actio_llm.wire.stream_lines`), by the event loop's clock, from the moment the request is sent: the same instant the first line's time counts from. Chosen.
    - Pro: a request with nothing handed on when its time is over is a failure of that model before the first word, and the walk moves on, as after any other.
    - Con: each model of a chain has a time of its own, and so has a second try (below, "Known, and left").

**One figure for every server, or a provider's own:**

1. **One figure.**
    - Con: wrong both ways. A slow machine's full answer takes longer: 2,048 tokens at 5 a second are 410 s. A fast server's takes a small part of it: Groq's `openai/gpt-oss-120b` wrote a full answer of 2,048 tokens in 4.3 s (see Measured).
2. **The client's own, 300 seconds, and a key of the provider, `answers_within_seconds`,** as its time to begin is said. Chosen.
    - **No rule ties the two keys together:** a file that gives less for the whole than to begin is no mistake, and the first line then has to come within the shorter.

**How a turn whose answer was cut is recorded,** when something of it was handed on:

1. **`failed`.**
    - Con: a failed turn costs nothing, and anyone can ask for a long answer on purpose.
2. **`stopped`.**
    - Con: nobody stopped it, and the page would say that the answer was stopped.
3. **`completed`, with a reason of its own, `time_limit`.** Chosen: an answer that reached a limit, as one at its longest size does, and is paid for as a stopped turn is, by guess, since a stream that is closed sends no count.

**Whether the clock leaves out the caller's time,** as the time between two lines does, so that a slow reader isn't taken for a slow server:

1. **Leave it out.**
    - Con: a server that sends faster than it is read would never be over. A line that was received already is read without a wait, so a time limit around a read lets every such line through, however late (see Measured).
2. **Count it.** Chosen: the limit is a bound. The clock is asked before each line is handed on, and nothing is handed on once the time is over, not even what was received already.

**What changed:**

- **The client** (`actio_llm`): `Timeouts.answer_s`, 300 s by default, from sending a chat request to the end of its answer. A new error, `TookTooLongError`, a `StreamInterruptedError`, so that it is in `FOR_NOW` by its parent and whoever doesn't know it takes it for an answer that broke off. Its text names the provider and the seconds, as the others do. `stream_lines` holds to these rules:
    - **before the first line,** whichever of the two times is over first ends the wait, with the `ProviderUnavailableError` of before, "didn't start answering within N s", N the shorter. Nothing came, so nothing changes for the walk;
    - **after the first line,** once `answer_s` is over, `TookTooLongError` is raised, whatever the server is doing: silent, still sending, or far ahead of its reader. No line is handed on after that;
    - **a silence that both times would end** is the one over first: `idle_s` with time left is the `StreamInterruptedError` of before, and the answer's time first is `TookTooLongError`;
    - **an answer that ends in time is untouched,** and raising closes the connection, as every other ending does.
- **A load ahead** on Ollama is read by the same function, and waits for its one line as an answer's first line is waited for: within the shorter of the two times. With the 300 seconds that is the time to begin, as before. A file that gives its server less for a whole answer than to begin one bounds its loads by that too.
- **The models file:** `answers_within_seconds`, in a `[providers.<name>]` table, for either kind of server, checked as `begins_within_seconds` is: 0, a negative number, a string, `inf` and `nan` are each a mistake in one line that names `providers.<name>.answers_within_seconds`. `ProviderEntry.timeouts` replaces each of the two values where its key is there. `config/models.toml` describes it, and names no value; `config/examples/free-cloud/models.toml` names none either: nothing measured supports another number for Groq or the Gemini API.
- **A turn** (`actio.chat.answering`): `TookTooLongError` out of the walk, after something was handed on, a word or a thought, ends the turn `completed`, with the `finish_reason` `time_limit`, no counts of a model's and no times. It is counted by guess (`_used`, unchanged), asks for its conversation's title as any completed turn does, and says one warning in the log, with the turn's id and the model that was answering, never the error's text: "model … was still writing when its server's time for an answer was over, and the answer stops here". Its stream ends as a completed turn's does, `finish-step` and `finish`, whose `finishReason` is `other`: the library's `length` is a limit on tokens, and the turn's record in the metadata says which limit.
- **With nothing handed on,** the walk has moved on to the next model already. When the error out of the walk is `TookTooLongError` all the same, of the one model or as what it raises of several, the turn is `failed`, costs nothing, and has a code of its own, `model_too_slow`: "The model took too long, and wrote no answer." Not `answer_interrupted`, whose words say the connection was lost.
- **The API's description** says `time_limit` under `finish_reason`, `model_too_slow` under `error`, and that `context_tokens` is empty for such a turn too.
- **The page** (`apps/web/lib/chat/outcomes.ts`) says it in the words of the size limit beside it: "The answer took the longest a single answer may take, and stops here."; with no words, for a turn asked to think, "The model was still thinking after the longest a single answer may take, and wrote no answer. Try again, or turn off “Think before answering” first."; and otherwise "The model took the longest a single answer may take, and wrote no answer." Another try is offered as for the size limit: after an answer without words, and not after one with them. `model_too_slow` has the API's words.
- **The end-to-end stack** offers the fake once more, `hurried`, behind a provider of its own at the same address that is given 3 seconds for an answer, and priced as `standard`.

**Tests:**

- **the client's** (`packages/llm/tests/test_ollama.py`, `test_openai_compatible.py`), with short times and a time limit of their own: a server that sends a line a hundred times a second and never ends, cut once its time is over and not before, its connection closed, for both kinds, with words and with lines that hold none (comments and empty pieces for the OpenAI one, empty content for Ollama's), the second with nothing handed on, and no more lines sent than the time has room for; a server that begins late, given what is left of its time and not the whole of it again; forty lines received at once, of which none is handed on after the time, which a time limit around the read alone would fail; the first line's wait ended by the shorter time, a load's too; a first line read after the time, the event loop having been held, taken for a server away; a silence that the gap ends, and one the answer's time ends first, each over when its own time is; an answer that ends in time read whole; and the default, 300;
- **the walk's** (`test_router.py`): `TookTooLongError` before anything was handed on moves on and isn't asked again, and after a word or a thought is raised as it came, with no later model asked;
- **the catalog's** (`test_catalog.py`): the key read for both kinds, alone and beside the other, its five mistakes, each value reaching the clients, the shipped and the example's files at 300 and the end-to-end file's `hurried` provider at 3, and a server still writing after its 0.2 s cut, for either kind;
- **the turn's:** after words, and after a thought alone, `completed` with `time_limit`, the answer streamed and stored once, its credits the guess and its row in the ledger marked as one, no counts and no figure of the window, the first word's time, `finish` with `other`, and the log's line without the error's text (`test_turns_api.py`); nothing written, `failed` with `model_too_slow`, free, in its own words; with a stand-in, the stand-in answering after nothing was written and not asked after a word, and a stand-in's own answer cut at its time, which the log says of the stand-in (`test_turns_stand_ins_api.py`); a title asked for (`test_titles.py`); and the code (`test_answering.py`);
- **a recorded stream,** `took_too_long.sse`, which the web app's contract test reads with the real `ai` package;
- **the page's:** the three sentences and the failure's words, another try offered or not, a stored answer and one that arrives (`components/chat/chat-app.test.tsx`); and the whole path on the stack: an answer cut after a few words, its sentence, no other try, its cost, and the same after a reload (`apps/web/e2e/time-limit.spec.ts`).

**Known, and left,** each worked out from the rules, not seen:

- **the time is one request's:** each model of a chain has its own, and so has a second try. A chain of three servers that each send lines with no word in them keeps a reader three times as long before it is told;
- **the wait at a gate isn't counted,** as it isn't for the first line;
- **the time between two lines stays 20 seconds** for every server;
- **an answer cut at its time is counted by guess,** since a stream that is closed sends no count: so its tokens, its rate and how full the window is are not said for it;
- **a model's thoughts count toward the same time;**
- **the title job's own 30 seconds are unchanged;**
- **a machine that writes fewer than 6.8 tokens a second doesn't finish a full answer of 2,048 tokens in the 300 seconds,** and one that writes a little more may not either, since loading the model and reading the conversation count toward the same time: its file raises the key.

#### Measured

On 2026-11-25, on the tree before this change, with a throwaway server outside the repository: both clients, given 3 s for the first line and 2 s of idle time, and a server that sends a line every 0.5 s. Each was still open when the probe closed it after 8 s.

| Client, and what the server sent | Events handed on | After 8 s |
|---|---|---|
| `OpenAICompatible`, comments only (`: keep-alive`) | 0 | still open |
| `OpenAICompatible`, chunks whose delta has no text | 0 | still open |
| `OpenAICompatible`, a word every 0.5 s, never a finish | 16 | still open |
| `Ollama`, lines whose content is empty | 0 | still open |
| `Ollama`, a word every 0.5 s, never done | 16 | still open |

With the same probe, a reader that falls behind:

| What was sent | What the reader did | What came |
|---|---|---|
| 400 lines in one write | took one, slept until a deadline was 0.3 s in the past, and read on under `asyncio.timeout_at(deadline)` | 399 more lines, then `TimeoutError` |

So a deadline of asyncio's alone does not hold for lines that were already received.

How fast answers are written here, by the local stack's own record of this day: the shipped local model 34.5 to 39.9 tokens a second in 12 answers, and 10.9 to 24.6 in 4 (cause not known), a full answer of 2,048 tokens in 52.9 s; Groq's `openai/gpt-oss-120b` 467 to 475 tokens a second in 3 answers, one of them a full 2,048 tokens in 4.3 s. No other cloud model was timed. Worked out, not seen: 2,048 tokens in 300 s are 6.8 tokens a second.

**On the whole stack,** built from this tree, with the shipped models file and one line added to it, `answers_within_seconds = 8` for its Ollama: one guest on the page, the local `qwen3.5:4b-q4_K_M`, and a made-up question that asks for an essay of about 1,500 words, once in each of three engines (Playwright 1.65's Chromium, Firefox and WebKit); then once more in Chromium with "Think before answering" on, and a question that asks to count primes.

| Engine, and what was asked | The turn was over after | What the page showed |
|---|---|---|
| Chromium, the essay, the model not loaded yet | 8.49 s | 704 characters of the answer, ending in the middle of a sentence. "The answer took the longest a single answer may take, and stops here." No "Try again". "first word after 4.4 s", "191 credits" |
| Firefox, the essay | 8.53 s | 1,497 characters, the same sentence, no "Try again". "first word after 300 ms", "360 credits" |
| WebKit, the essay | 8.45 s | 1,505 characters, the same sentence, no "Try again". "first word after 540 ms", "372 credits" |
| Chromium, thinking on | 8.44 s | The thought, folded away, and no answer. "The model was still thinking after the longest a single answer may take, and wrote no answer. Try again, or turn off “Think before answering” first." "Try again" offered. "first word after 490 ms", "302 credits" |

After a reload each page showed the same answer, the same sentence and the same figures. No request of the page's was refused, and no script on it failed. The list under each answer said no rate, and the line under the box nothing of the window: such a turn has no counts. The API's log had one line for each of the four turns: "model standard was still writing when its server's time for an answer was over, and the answer stops here". Ollama's own log has each of the four requests over after 8 s (`8s` three times, `8.01s` once): it stopped writing when the client hung up. The conversation in WebKit's picture had its title from the model.

**Not seen on a real server:** a turn that failed as `model_too_slow`. A server that sends lines with no word in them for its whole time can't be had on purpose from Ollama or from the two clouds: the tests hold it, with a scripted model and with a server of their own.

**The end-to-end tests,** on their own stack: 78 passed, the new one in 3.9 s, its answer cut after the fake's first words.

**Mistakes planted on purpose.** After the build and the review, 38 mistakes were planted one at a time in a scratch copy of the tree, and the tests that should notice each were run. 34 failed a test. The four that failed none were all in the client's clock:

- **a read after the first line that waits the idle time alone.** A silence was still said as the answer's time, but only once the idle time was over: the test of the two silences compared the error, not when it came. It now ends within a second, where the longer time is three;
- **an answer given twice its time.** The test's bound was a second, for a time of 0.3 s. The server of that test now counts the lines it sent, and the test holds the count: a busy machine sends fewer in a given time, never more, so the bound can't fail by the machine;
- **the time counted from the first line, not from the request.** No test's server began late. One now does: its first line after half a second, of one second for the answer;
- **the answer's error in the place of a server away, for a first line read after the time.** The review found the same branch by reading. A test now holds the event loop while that line arrives, so that only the clock can tell.

The tests for these four were written after that run, with the two the review asked for: a load cut at the shorter time, and a stand-in's answer cut at its time, for which one more mistake was planted, the log naming the asked model. On the tree as it was committed, all 39 failed a test.

### 2026-11-25: a turn says which model answered, and the page says so

The decision left it under "Known, and left": "which model answered is in the log, and nowhere else yet. The turn's record and the page come in a later step." Until then the page took a stand-in's answer for the asked model's in the two places that item names. The line under the box divided the tokens a stand-in counted by the asked model's window: seen on the real page, "100% full · 12,857 of 8,000 tokens" (see the decision's Measured). And an answer that reached the end of a stand-in's own window was said as the asked model's, with no other try, though the asked model, with a larger window, may answer one: worked out from the code, not seen. The title job's log, too, named the model that was passed over, and not the one that wrote the title. It was left so that the walk could be built and looked at first, with the turn as it was.

**Where it is kept:**

1. **A column of the turn, `answered_by`,** written with its outcome. Chosen.
    - Pro: every place that says a turn says it from the record, as it says when the first word came: the stream's last chunk, the conversation read, a stop's answer.
    - Con: a migration, and the turns recorded before it have none.
2. **Worked out where the turn's record is built,** as how much of the window a conversation takes is (ADR 0014, revision "a turn says how much of the window its conversation takes").
    - Con: nothing that is stored says it. Which model answered was the walk's to know, in the process that ran the turn, and is gone with it.
3. **The log alone,** as before.
    - Con: the page can't read it.

**What it holds:**

1. **The model that wrote the answer, whichever it was,** the asked one too. Chosen: empty means that no model answered, never "the one asked".
2. **A stand-in's name alone.**
    - Con: empty would mean two things, the asked model answered or no model did, and a turn recorded before the column would read as the asked model's own answer for certain.

**Whether a turn that was given up on says it:**

1. **Saved with the beat,** as the draft is.
    - Pro: a turn whose process died would say which model was writing it.
    - Con: a running turn's record would say it after its first beat and not before. And the beat would save one more thing that the answer doesn't need, which was decided against for the moment of the first word (ADR 0014, revision "a turn says when its first word came").
2. **Written with the outcome alone.** Chosen: a turn given up on says nothing of it, as it says nothing of its first word.

**What the line under the box says after a stand-in's answer:**

1. **Nothing.**
    - Con: a conversation too large for the asked model, which a stand-in answers each time, would never say how full it is.
2. **The stand-in's tokens over the asked model's window,** as before.
    - Con: what was seen: more tokens than the window holds.
3. **The stand-in's tokens over its own window,** when it is one of the models that stand in for the model that answers. Chosen: the tokens are the counting model's, and the window that held them is its own. A figure is said when its model may answer the next question: the model that answers, or one it names. Any other model's figure says nothing, as before.

**Where the page says who answered, and when:**

1. **The last item of the list under an answer,** "answered by" and the model's title, only when another model than the one asked wrote it, and once the models are read. Chosen.
    - Pro: the list is what an answer took, and which model wrote it is one of those things. Last, so that nothing else in the list moves when the models come.
    - Con: not said while the answer arrives, only once its turn has ended, as the rest of the list.
2. **Under every answer,** the asked model's too.
    - Con: a line that says the same of nearly every answer: what the empty conversation already says, "Answered by …".
3. **A notice.**
    - Con: a notice is for what needs a reader's attention. An answer that another model wrote is an answer.
4. **While the answer arrives,** in a chunk of the stream's own.
    - Con: which model answers is known at the first word, after `start` was sent. A new kind of chunk, for what the record says at the end.

**What changed:**

- **The record** (`actio.chat`): `turns.answered_by`, migration 0014, the name in the models file of the model whose answer the turn holds: the link of the walk that handed something on (`Walk.answered`), a word, a thought or its last event. `answering.answer` puts it into whatever `Ending` it records, once, before the outcome is written, and `turns._end` writes it as it writes `first_word_at`. Empty while the turn runs; when no model handed anything on, because every model failed before a word, or the turn was stopped or interrupted while it waited; for a turn given up on, with a draft or without; and for the turns recorded before. Not saved with the beat. Migration 0014 fills in nothing for the turns that exist.
- **The API:** `TurnOut.answered_by`, by the model's `id` in `GET /api/models`, in the stream's `finish` and `message-metadata` chunks, empty in `start`, in the conversation read and in a stop's answer: the stream's last chunk and the conversation read afterwards say the same. `model` is described as the model that was asked, and `context_tokens` as of the window of the model that answered. Every recorded stream's turn has the member now, and nothing else of them changed. One recording was added: a turn whose asked model failed before its first word and whose stand-in, with a window of its own, answered (`stood_in.sse`).
- **The title job:** one warning when a model asked in another's place answered, in the words of the turn's line: "conversation …: model second answered in place of standard". Names and ids alone. It says which model answered, not that a title was written: one that answered with nothing to make a title of is named too, and the line after it says that none came.
- **The page** (`apps/web/lib/chat`, `components/chat`):
    - **whose figures a turn's are** is written once, `answeredBy` in `lib/chat/figures.ts`: the model its record names, and the asked model for a turn whose record names none, as one recorded before;
    - **the list under an answer** (`figuresOf`) ends with "answered by" and that model's title in the models list, or its name in the record when the list no longer has it, when it isn't the asked model. Not before the models are read. The models reach the list through a React context (`ModelsOnOffer` in `components/chat/message.tsx`), read by `Took` alone: the models are read again every five seconds while the model that answers can't, and an answer's words are drawn again for none of it;
    - **the line under the box** (`contextFill`) takes the newest figure, as before, of the model that answered it: over that model's own window when it is the model that answers, or one that stands in for it, from the models list; and nothing otherwise, as before;
    - **a turn that a stand-in answered, and that filled the stand-in's window,** says "Another model answered in place of the one you asked, and the conversation has filled its context window: the answer stops here. Try again, or start a new chat to go on.", and with no words "… its context window: it wrote no answer. Try again, or start a new chat to go on.", and offers another try. The asked model's own window, and a turn whose record names no model, are said as before, with none.
- **The end-to-end stack** offers a fifth model, `away`, on a provider of its own at a port of the fake's container where nothing listens, so that its connection is refused at once (see Measured), with `then = ["standard"]`, a title of its own, "Away", and a window of its own, half of `standard`'s, priced as `standard`.

**Tests:**

- **the API's:** the record of each ending, in the stream's last chunk and in the conversation read after it, the two equal, and none in `start`: the asked model's own answer; a stand-in's; a stand-in's after the asked model was passed over, not ready; every model failed before a word; a stand-in that failed after a word, and after a thought alone; a stand-in's answer cut at its time; and a stand-in that finished and wrote nothing, whose turn has no answer (`test_turns_stand_ins_api.py`). A turn stopped while its stand-in writes, and while it waits at the stand-in's gate, in the stop's answer too; a turn given up on with a draft (`test_turns_running_api.py`) and without one (`test_turns.py`); a turn a shutdown interrupted, one cancelled from outside and one that failed inside Actio after a word, each naming the model that had written it (`test_turns_running_api.py`); the title job's line, for a stand-in that wrote the title and for one that answered with nothing to make one of, and none when the model named for titles answered (`test_titles.py`); the record of `stood_in.sse`; and the end-to-end file's `away` (`test_catalog.py`);
- **the page's:** `figuresOf`, the item last, by its title or the record's name, and none for the asked model's answer, a record that names none, models not read or a turn that runs (`lib/chat/figures.test.ts`); `contextFill`, each row of the rule, a turn that left its question open, a turn the model that answers wrote in another's place, and one whose record names none (`lib/chat/context.test.ts`); on the page, the item of an answer that arrives a frame after its last words, of a stored one at once, and of one whose models come later, after the rest of the list, which stays the same elements, with the answer's words drawn once, also when the models are read again (`components/chat/answered-by.test.tsx`); the line under the box of a stand-in's answer (`components/chat/context-meter.test.tsx`); the two sentences and another try, and the asked model's window and a record that names none as before (`components/chat/chat-app.test.tsx`); and `stood_in.sse`, read by the real `ai` package (`tests/contract/turn-stream.test.ts`);
- **end to end** (`apps/web/e2e/stand-in.spec.ts`): a question given the name `away` on its way out, the fake's answer, the turn's record, "answered by Fake model" last under it, the line under the box in the fake's window, and the same after a reload.

**Known, and left,** each worked out from the rules, and not seen unless it says so:

- **a turn that was given up on doesn't say which model was answering it;**
- **the turns recorded between the decision and this revision don't say either:** the page takes them for the asked model's, in the line under the box, the list and the notice;
- **the line under the box reads in the window of whoever answered last,** so in a chain it can change from one answer to the next. Seen in the look below: "100% full · 2,048 of 2,048 tokens", and after the next answer, the asked model's, "1% full · 129 of 8,192 tokens". And "start a new chat soon" is said of the window of whoever answered last, though another model of the chain, with more room, may go on;
- **the item comes when the models are read,** which for a stored conversation can be a moment after its answers are drawn: in a window too narrow for the list's one line, it can then take a second line, and what is under the list moves down by one;
- **"Try again" after a stand-in's full window may meet the same window again,** when the asked model still can't answer, and costs again;
- **an answer cut at a stand-in's own longest answer** (`length`) is said as the asked model's;
- **the usage ledger names the asked model,** whose price was paid;
- **who answered isn't said while the answer arrives,** only once its turn has ended.

#### Measured

On 2026-11-25, on this tree.

**On the real page,** the whole stack built from this tree, with a models file made for the look: its default model is the repository's fake, run on the machine itself, with a window of 8,192 tokens, and the local `qwen3.5:4b-q4_K_M` stands in for it, under the title "Qwen 3.5 4B, small window", with a window of 2,048 tokens and an answer of 2,000 at the longest. One guest, once in each of three engines (Playwright 1.65's Chromium, Firefox and WebKit), with made-up questions. What the page showed was the same in the three:

| What was set up, and asked | What the page showed, and the API's record of the turn |
|---|---|
| The fake not running. A short question | The local model's answer. Under it its rate, its first word and its credits, and last "answered by Qwen 3.5 4B, small window". Under the box "6% full · 126 of 2,048 tokens" (136 in Firefox, 125 in WebKit). The record: `model` the fake, `answered_by` the local model |
| Still not running. An essay of 2,500 words is asked for | 9,696 to 9,915 characters of it, with the same last item under them, and the notice "Another model answered in place of the one you asked, and the conversation has filled its context window: the answer stops here. Try again, or start a new chat to go on.", with "Try again". Under the box "100% full · 2,048 of 2,048 tokens · start a new chat soon". The record: `completed`, `context_window`, `answered_by` the local model, 1,901 to 1,909 credits |
| The fake started, its status given 16.5 s to be asked anew, and "Try again" | The fake's own answer in the essay's place, the question's echo, with nothing about who answered under it, and no notice. Under the box "1% full · 129 of 8,192 tokens" (135, 125). The record: `answered_by` the fake |
| A reload | The two answers, their lists and the line under the box as before. The lists read the same when the answers were first on the page and 2.5 s later |

No request of the page's was refused, and no script on it failed. The API's log for the first two turns of each run: in Chromium's, "model fake-first is unreachable, and is passed over", then "model small answered in place of fake-first"; in Firefox's and WebKit's, which began within the 15 seconds for which the fake's status of the run before was still reused, "model fake-first failed (ConnectionFailedError), and is asked once more", "… and small is asked next", and the same last line.

**The case that was seen before this revision,** on the same stack with the chain of the example: Groq's `openai/gpt-oss-120b` as the default, with `gemini-3.5-flash-lite` and then the local model in its `then`, and the decision's own made-up question of 39,893 characters, once, in Chromium. flash-lite's answer, and under it "first word after 1.2 s", "3,229 credits" and "answered by Gemini 3.5 Flash-Lite". Under the box "5% full · 12,849 of 250,000 tokens", where the decision's look had read "100% full · 12,857 of 8,000 tokens · start a new chat soon". The API's log: "model groq-large failed (ContextOverflowError), and gemini-lite is asked next", then "model gemini-lite answered in place of groq-large". It took one request that Groq refused, and one to flash-lite.

**The title job's line,** on the stack of the look above with the fake named for titles too, and not running: one question, and the worker's log said "conversation …: model fake-first is unreachable, and is passed over", then "conversation …: model small answered in place of fake-first". The conversation's title was the local model's, "Why needs bike chain oil".

**The end-to-end tests,** on their own stack: 79 passed, the new one in 0.7 s. The API's log of its turn: "model away is unreachable, and is passed over", then "model standard answered in place of away". From the API's container of that stack, a connection to the port of the fake's container where nothing listens was refused after 17.6 ms, and after 0.3 ms at the second and the third try.

**The page's test that waits for the models to be read again,** five seconds by the real clock (`components/chat/answered-by.test.tsx`), was run eight times beside eight processes that kept the machine's processors busy, at a load of 10: eight passed.

**Mistakes planted on purpose.** After the build and the review, 42 mistakes were planted one at a time in a scratch copy of the tree, 23 in the API and the end-to-end stack's files and 19 in the page, and the tests that should notice each were run: all 42 failed a test. Four of them were for what the review had found no test for, whose tests were written before the run: a turn that a shutdown interrupted, and one that failed inside Actio after a word, recorded without the model that had written them; the title job's line left out for a model that answered with nothing; and the end-to-end file's `away` given the window of the model that stands in for it.

### 2026-11-25: a ready model may be passed over for its room, and the listing gives the room

The decision asked every ready model of a chain, in order, and said of the listing that a model's `context_window` stays its own. It named "a check of capacity before asking" as to come. Its first half is [ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md): a ready model whose room, its window or what its server takes in a minute, whichever is less, is smaller than a request by Actio's guess is passed over, as one that isn't ready is, while another ready model of the chain has room for it; and `GET /api/models` gives that room as `context_window`. The walk, and everything else decided here, is as it was.

### 2026-11-26: a model that keeps failing is asked after the others

"Known, and left" said that "a server's health is its status, asked at most every 15 seconds, until a circuit breaker says more". [ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md) is that breaker's first part: each try of a model is recorded in a breaker the process keeps for it, and a ready model that failed half or more of its last tries, five at the least within half an hour, is asked after the models of its chain that aren't failing, for 30 seconds to five minutes, and then tried in its place by one request. It is never passed over or refused for that. A model's status is as it was, and so is the walk, but that `hands_on`, its rule for what is handed on, is public, for the client that records the tries to read by.

### 2026-11-26: a server's longer wait is kept for the turns after

"Known, and left" in the revision "a model is asked once more, and a server says how long it may take to begin" said that a 429 asking for more than 2 s is not waited for. That is still so: the walk moves on to the next model at once, and asks once more only after a wait of `WAITS_AT_MOST_S` or less. What is new is that a longer wait is kept, for that model on its provider, until it is over, a day at the most, and the turns after it count the model as one with no budget left: asked after the others of its chain, or refused for now when none with room has budget ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision "a provider's own wait is kept, and until it is over its model has no budget").

### 2026-11-26: a status that is known isn't waited for

The decision left it under "Known, and left": "a server's health is its status, asked at most every 15 seconds, until a circuit breaker says more. A turn's start, and a warm-up, wait for the status of every model of the chain, asked at the same time: a stand-in whose server doesn't answer the connection holds each of them for the catalog's 2 seconds, once in those 15". [ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md) built the breaker, and said under its own "Known, and left" that the status check was as it was, the 2 seconds a hung stand-in's server costs a turn's start included: "a later step". This is that step.

What a status costs was measured before it, on the running stack and in process (see Measured). The example's chain, `groq-large`, then `gemini-lite`, then the local `standard`, asks two cloud providers for their lists of models before a turn starts, and waits for both: asked 15 seconds or more after the question before, the response began after 343 to 1,883 ms, and after 42 to 84 ms when asked 3 to 5 seconds after it. The answer's first piece came 150 to 480 ms after the response began. A stand-in whose server never answers the connection held each start that came 20 seconds or more after the question before for about 2.07 s. And requests at once each asked for themselves: five `chain_status` calls started in the same moment each waited the whole 2 seconds at an address nothing routes to; at a server that takes the connection and says nothing, which counted them, five such calls took five connections, and each waited 3.01 s; and one started a second into another's wait waited its own whole time, not what was left.

**How a status is used:**

1. **As it was:** reused for 15 seconds, and asked and waited for after that.
    - Con: what is measured above, at every pause of a conversation longer than 15 seconds, and 2 seconds at every such start while a stand-in's server hangs.
2. **Reused longer, a minute.**
    - Pro: fewer waits.
    - Con: none of them shorter. And a model pulled, or a server started, shows a minute late, where the page says it notices.
3. **Every server asked on a timer,** whether or not anyone asks.
    - Pro: no request ever waits.
    - Con: an idle installation questions its cloud providers for as long as it runs, and the catalog's "nothing connects until a model is used" goes.
4. **No status before a turn at all,** left to the walk and the breaker.
    - Con: a local model that isn't downloaded would fail a turn, where today the 503 and the page say what to do. And whether an Ollama model can reason is its server's to say, which a turn needs before it starts.
5. **A short wait for the new answer, 50 ms, and then what is known.**
    - Pro: a local server answers in 4 to 17 ms, so its status would always be new; a cloud server's, or a hung one's, would be waited for 50 ms at the most.
    - Con: every question to a cloud chain, the ones this step is for, would wait those 50 ms. And a time limit would decide what a test sees.
6. **An old status used, but an old `ready` that decides alone asked and waited for,** as a chain's only ready model's.
    - Pro: a lone model whose server went away would be refused with the 503, as before, where now its turn fails once.
    - Con: a lone cloud model, the commonest way to use one, would wait for its provider's list at every question again: 232 to 949 ms at Groq when it was measured.
7. **Used while it is asked again behind the request, nothing refused by an old status, and nothing older than five minutes used, by a turn's start alone.** Chosen.
    - Pro: a conversation whose questions come less than five minutes apart doesn't wait for a status while a model of its chain was last seen ready, and a hung stand-in's server holds no such question.
    - Pro: a model that isn't ready is never refused by what its server said a while ago: it is asked, as before.
    - Pro: what a server says now still decides what the list of models says, whether a warm-up loads a model, and whether a title is asked for: nobody waits for those (below).
    - Con: a `ready` up to five minutes old may be wrong, and costs one turn (below, "Known, and left").

**Who uses an old status: a turn's start alone.** The rule was first built for all four callers of a status. Three of them nobody waits for, and what each says or does rests on what a server says now:

- **the list of models:** the page reads it once when it loads, and again every 5 seconds only while its model can't answer, and shows its notice by it: "… can't be reached. Start Ollama on the machine that runs Actio. This page notices when it answers." By an old `ready`, a page loaded within five minutes of the last ask, after the model's server went away, was told `ready`: no notice, and nothing read the list again until the window had the focus back. Before the step the list said what the server said within 15 seconds. And the page is painted before the list, and a question can be sent without it;
- **the warm-up:** the page sends it and reads nothing of its answer. Whether a load is started has to rest on what the servers say now: by an old `unreachable` of the asked model, with a stand-in ready, it answered 204 and loaded nothing for a model that was back;
- **the title job:** a job, which nobody waits for.

Their asks are a turn's too, since one ask about a model is shared: a question sent within 15 seconds of the page reading the list, or of the first letter written into the box (the warm-up), finds every status fresh, and waits for nothing. A turn's start is what a person waits for, and its walk moves on to the next model when an old `ready` was wrong.

**Why five minutes:** long enough for a conversation's pace, an answer read and a question written, so that a conversation under way doesn't wait; as long as Ollama keeps a model loaded after it was last asked ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)); and what an old status costs is counted in events, not in time: a status that turns out wrong costs one request, whatever its age, and the ask behind that request puts it right for the requests after.

**The rule, for a turn's start.** Ages are counted by the `now` each caller gives, as before: the catalog reads no clock. A status is dated by the `now` of the request that had it asked, as before, also when its answer comes later. The list of models, the warm-up and the title job follow rules 1, 4, 5 and 6, with every status older than 15 seconds asked and waited for, as before the step.

1. **Younger than `STATUS_LIFETIME`, 15 seconds:** reused, and nobody is asked. As before.
2. **Older than that, and younger than `STATUS_USED_FOR`, five minutes:** still used by the turn's start, without waiting, and its server is asked again behind the request. The answer replaces what is known when it comes, for the requests after.
3. **But nothing is refused by an old status.** When, by what is known and what the request waited for anyway, no model of the chain is ready, and one or more of the statuses used were old, those are asked again and waited for, at the same time, and the chain is as their answers say. So a chain's only model that was `unreachable` half a minute ago is asked and waited for, exactly as before; and a model that isn't ready is passed over by an old status only while another model of the chain is ready.
4. **Nothing known, or five minutes old or older:** asked and waited for. As before.
5. **One ask at a time for a model.** A request that needs a status whose ask is under way starts none: it uses what is known, or waits for that same ask. So requests at once share one call to the server.
6. **Every status that isn't fresh is asked for at once,** when the request comes, those waited for and those not, at the same time: a request that turns out to need the old ones too has lost no time.

**What changed** (`actio.catalog`):

- **Two ways, decided in one place** (`_known`, told which):
    - **`Catalog.chain_status`** is what it was before the step, for its callers: every status of the chain older than 15 seconds asked and waited for, at the same time. So is `Catalog.status`, for a model alone, and **`Catalog.chains`**, every model's chain at the same time, for the list of models, in place of `Catalog.statuses`, which nothing else used: a model several chains need is asked once. The warm-up and the title job call `chain_status`, as before, and so does any new caller unless it says otherwise;
    - **`Catalog.chain_as_known`** is the rule above, for a turn's start, its one caller (`actio.api.turns.start_turn`). Its name says what sets it apart from `chain_status`, which asks; its description says who may call it: a request that a person waits for, whose models are then asked through the walk.
- **The asks are shared by the two ways.** The catalog keeps each model's last ask, under way or ended, as it keeps each model's last load, and starts another once it has ended. One that failed in Actio's own code isn't kept: the error a request was raised holds that request's frames, and what they hold of it, and would stay until the model was asked about again.
- **An ask runs in a task of the catalog's,** `status-<model>`. A request waits for its answer through a shield: a waiter's cancellation never cancels an ask, since others may be waiting for it and its answer is worth having. The title job cuts its wait with its 30 seconds, and the ask goes on.
- **An ask that nobody waits for ends where it is.** `_ask` turns an `LLMError` into a status, as before. Anything else is a mistake of Actio's own: it is raised to each request that waits for the ask, as before, with the trace it had when the ask caught it, as `Future.result()` raises; with none waiting, the log says it, with its trace, by the model's name, as for a load ahead: `model …: asking its server about it failed`. What was known stays, and the next request starts another ask. The task never ends with an exception. A request that waits for several asks waits for all of them, and is raised the first mistake in its chain's order; the log says each other one, with its trace, so that none is said nowhere.
- **The list's route,** its description and its `status` member are as they were; `apps/api/openapi.json` didn't change.
- **At a stop,** the asks under way are cancelled and waited for where loads were: before the providers' clients are closed in `build`, and at the app's shutdown, whoever opened its catalog. One call does both, `Catalog.stop_tasks`, the catalog's own tasks of every kind, so that no place forgets one; `stop_loading` stays, as its part that stops loads ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)). A request still waiting for an ask then is cancelled with it.
- **No new line in the log for a status used old.** The lines a turn and a title write of a model passed over are as they were: a model passed over by an old status is said as one passed over by a fresh one.

**Unchanged:** `STATUS_LIFETIME`, the catalog's `TIMEOUTS`, `_ask` and what it asks the servers; `ModelStatus`, `Chain` and its rules (`asked_with`, `look`, `with_own_waits`, `failing`); the breakers, the providers' waits, the budgets and the gates; `load_ahead`; what the list of models says, and when; the warm-up and the title job, but that they share their asks; the 503 and its `model_status`, the 422 for reasoning, the 204 of a warm-up; what a turn records and streams; the routes' paths, shapes and descriptions; the tables; `actio.core`; `packages/llm`; the page. No migration, no setting, no key of the models file, no dependency.

**Tests:**

- **the catalog's** (`test_catalog.py`), the rule through a turn's start's method:
    - through `build`, with a server whose answer is held: a `ready` status 15 seconds old given at once to three requests, one ask behind them, kept from the `now` that started it for a quarter of a minute, and asked again behind the first request after, not after a later request's `now`;
    - in the same moment, `chain_status`, `status` and `chains` waiting for an old `ready`, the servers' answers held, while a turn's start is given it at once: one call to each server for all of them;
    - two requests at once given an old `ready` of five minutes less a moment at once, and waiting for one of five minutes and for one nothing is known of, the server asked once; a chain whose asked model was last `unreachable` or `missing` and its stand-in ready, given at once to two requests, the asked one passed over, and ready at the request after;
    - chains whose statuses are of several ages: a fresh `ready` beside an old one that isn't ready, nobody waited for; nothing known of the asked model beside an old stand-in, both asked at once, and the request done once the asked model answers `ready`; a chain of three, a fresh model that isn't ready, an old one and one nothing is known of, the last two asked at once, the request waiting for the last, then for the old one's ask already under way; and an old `ready` whose ask answers `unreachable` while the request waits for another, the chain as it answered; a chain none of whose models is known ready, its two old ones asked again and held at the same time, and the one asked a moment before not asked again;
    - the asks: a request that needs a status asked behind another, waiting for that same ask; a request cancelled while it waits, alone and beside another, the ask going on and its answer kept; an ask behind a request that fails in Actio's own code, logged with its trace, its task ended with no exception, what was known still used, and asked again at the next request; the same raised to two requests that wait for it, from one ask, and nothing logged; one that fails in the very step in which its one waiter was cancelled, logged; a request waiting for three asks, two of which fail, ended once all three have, raised the first mistake in its chain's order, and the other logged with its trace; two requests raised one mistake, each with the ask's frames and its own in the trace, and never the other's; the error a request was raised gone once the request is over, the catalog keeping nothing of it; `build`'s exit cancelling an ask under way while the client is still open, with no task left; and every chain at once for the list, a model in three chains asked once. The tests of what `statuses` held ask `chains`;
- **the list's** (`test_catalog_api.py`): a model whose server went away 20 s ago listed `unreachable` by two lists that wait, through one ask, the server's answer held; a lone model last seen `unreachable` or `missing` and back, listed `ready`; a model listed through its chain waiting for its own server and its stand-in's; the list waiting and saying `unreachable` while a question asked in that moment starts its turn on the old `ready`, the two sharing one ask; and the app's shutdown, with a catalog it was handed, cancelling an ask under way while the client is still open;
- **a turn's** (`test_turns_statuses_api.py`): a question 10 s after a look at the list, or a warm-up, with every status fresh and nobody asked; two questions answered while a stand-in's server holds its answer; a chain's only model last seen `unreachable`, back now, asked and answering; one last seen `ready` whose server has gone, two turns that fail while its answer is held, and the 503 at the next question; and the 503 of a chain none of whose models is ready, by what the servers say now;
- **the warm-up's** (`test_warm_up_api.py`): a model last seen `unreachable` 20 s ago and back now, with a stand-in ready, asked again and waited for, and loaded; and a lone model last seen not ready asked and waited for, and loaded;
- **the title job's** (`test_titles.py`): a stand-in's server holding its answer holds the title until its time limit, and no model is asked. The test of a model that isn't ready for a title replaces the catalog's question to the server (`_ask`), where it replaced `status`.

The lineup the API's tests offer their models through can change what a model's server says while a test runs (`Lineup.becomes`), hold its answer (`Lineup.hold`), and name each ask (`Lineup.asked`); `asks_ended` waits for the asks that run behind a request.

**Consequences:**

- **Easier:**
    - a question asked less than five minutes after the last ask about its chain no longer waits for its models' servers, while one of them was last seen ready;
    - a stand-in whose server hangs holds no such start;
    - requests at once share one call to a server, a question's with the list's, the warm-up's or a title's.
- **Harder:**
    - **whether a model is ready can be up to five minutes old at a turn's start,** where it was 15 seconds at most;
    - **the catalog runs tasks of its own behind the requests,** which a stop has to end.
- **Known, and left** (worked out, not seen, unless it says so):
    - **a `ready` up to five minutes old may be wrong,** and then one turn tries a server that has gone or lost its model. The walk moves on to a stand-in; a chain's only model fails that turn where a 503 would have refused it, once, and the ask behind it tells the next request. Seen in the tests: such a turn is `failed`, `model_unavailable` for a server that refuses the connection, after its second try, costs nothing and names no model that answered, and the next question is refused with the 503 and `unreachable`. Every question that starts while that ask is under way fails so too: two did in the test. A model that its server lost instead would fail as `model_missing`;
    - **a model that came back is passed over once more** by a turn while another of its chain answers, and a turn that asks for reasoning is then refused by a stand-in that can't reason, once;
    - **an ask is dated by the request that started it,** so an answer that took 3 s is reused for 12; and an answer waited for, from a server that answers slowly, can be older than 15 seconds when it is used;
    - **two models on one provider that speaks OpenAI's API each ask for its list:** one ask for a provider would halve the calls;
    - **the worker's statuses are its own under `--role worker`;** under `--role all` the title job shares the app's catalog, its statuses and its asks;
    - **an ask that fails in Actio's own code keeps nothing,** so while the status it would have replaced stays old, every turn's start that finds it so starts another ask, and each logs its trace: as many lines as questions, until the status is five minutes old, or another caller waits, and is told;
    - **a mistake of Actio's own in an ask can be both logged and raised:** a chain whose asked model nothing is known of, and whose stand-in's status is old and not ready. The stand-in's ask fails while the request waits for the asked model alone, so the log says it; then no model is ready, the request waits for the stand-in's ask, which has ended, and is raised the same mistake;
    - **an ask can be started after `stop_tasks`,** as a load can, by a request that comes later. The shutdown's order leaves no such request: `stop_tasks` runs after the turns are drained and the worker inside has ended, and `build` calls it again before its clients close. A request still waiting for an ask when the catalog is stopped is cancelled with it; none was seen;
    - **the 15 seconds and the five minutes are constants,** not settings.
- **How to reverse it:** `STATUS_USED_FOR` equal to `STATUS_LIFETIME` has a turn's start ask and wait for every status that isn't fresh, as before, and keeps the shared asks. In the code: `chain_as_known` back to `chain_status` in `actio.api.turns.start_turn`; `_known`, `_asked_about`, `_answers`, `_asked`, `_Asking` and `_Mistake` in `actio.catalog`, back to one `status` that asks and waits; `chains` back to `statuses` in `actio.api.catalog.list_models`; `stop_tasks` back to `stop_loading` in `build` and `actio.app`; the lineup's `becomes`, `hold`, `asked` and `asks_ended`.

#### Measured

**Before,** on 2026-11-26, on the tree at `874303f`. On the running stack (`make up`), through its API, as one guest, each question in a conversation of its own. "The response began" is the time from sending `POST /api/conversations/{id}/turns` to its `200` and headers: everything a turn's start waits for is before them.

- **The example's chain** (`config/examples/free-cloud/`, asked `groq-large`, then `gemini-lite`, then the local `standard`): asked 15 s or more after the question before, the response began after 343, 375, 403 and 1,883 ms; asked 3 to 5 s after it, after 42, 49 and 84 ms. The answer's first piece came 150 to 480 ms after the response began. `GET /api/models` took 447 ms and 308 ms.
- **In process,** `Catalog.chain_status("groq-large")` with nothing reused, six rounds: 221 to 452 ms, median 280 ms; again 5 s later 0.1 to 0.4 ms. Each server's call alone: Groq's list 232 to 949 ms (median 251), the Gemini API's 127 to 1,562 ms (median 146), Ollama's 4 to 17 ms.
- **A stand-in whose server never answers the connection** (an address nothing routes to; the local model asked): the response began after 2,063, 2,067 and 2,071 ms when asked 20 s or more after the last question, and after 30, 32 and 49 ms when asked sooner. `GET /api/models` 2,026 ms. In process, also a server that takes the connection and says nothing: 3.00 s (the 3 s of `TIMEOUTS.request_s`), and one that refuses the connection: 0.01 to 0.03 s.
- **Requests at once each asked for themselves:** five `chain_status` calls started in the same moment each waited the full 2.00 s at an address nothing routes to, where connections can't be counted; at a server that takes the connection and says nothing, which counted them, five such calls took five connections, and each waited 3.01 s. And one started a second into another's wait waited 2.00 s of its own (3.00 s at the silent server), not what was left.

**After,** the same day, on the tree as it was committed: the same stack built from it, the same questions, the same scripts.

- **The example's chain:** asked 20 s or more after the question before, the response began after 67, 79, 89 and 95 ms, where it had taken 343 to 1,883 ms; asked 3 s after it, after 36 and 73 ms, and after 48 ms for the first question, right after the list was read. The answer's first piece came 150 to 1,435 ms after the response began: Groq's own pace that hour. `GET /api/models`, which asks and waits as before, took 616 ms and 427 ms.
- **In process,** a turn's start's way, `Catalog.chain_as_known("groq-large")`, six rounds, each status 16 to 48 s old: 0 ms each time. Each server's call alone, asked and waited for, took 216 to 579 ms at Groq (median 221), 123 to 340 ms at the Gemini API (median 132) and 5 to 8 ms at Ollama that hour.
- **A stand-in whose server never answers the connection:** the response began after 33, 36, 53 and 63 ms when asked 20 s or more after the last question, where it had taken 2,063 to 2,071 ms, and after 35, 40 and 48 ms when asked sooner. `GET /api/models` took 2,032 ms with nothing known and 2,044 ms when read 20 s after the last ask, as before; read 2 s after a question, 1,525 ms: what was left of the ask under way behind that question, which it shared.
- **Requests at once, in process:** by a turn's start's way, five started in the same moment, a minute after the last ask, took 0.00 s each. Five started with nothing younger than five minutes known each waited 2.00 s, and 3.01 s at the silent server, for one ask: one connection, where there had been five. One started a second into another's wait waited what was left, 1.00 s, and 2.00 s at the silent server. The whole run took 3 connections at the silent server, where it had taken 15; by `chain_status`, the list's way, it took 6.
- **A chain's only model whose server goes away,** seen on the stack, with the repository's fake model on the machine as the model asked, stopped and started by hand:

    | | Before the step | After it |
    |---|---|---|
    | A question 20 s after the server stopped | Refused with the 503, `unreachable`, after 16 ms | Its turn starts, after 33 ms, and fails, `model_unavailable`, its model asked once more first |
    | A question 2 s after that one | Refused with the 503, after 11 ms | Refused with the 503, `unreachable`, after 20 ms; the list says `unreachable` |
    | A question 20 s after the server is back | Asked, and answered | Asked and waited for, and answered |
    | The list read 20 s after the server stopped, as by a page that loads, and a question 3 s later | Not run then: the list asked and waited, as it does now | The list says `unreachable`, after 49 ms; the question is refused with the 503 after 8 ms |

The looks took 14 short questions of Groq's `openai/gpt-oss-120b`, seven before and seven after, and the two cloud providers' lists of models some dozens of times; nothing was refused.

**Mistakes planted on purpose,** one at a time in a scratch copy of the tree, with the tests that should notice each:

- **On the first build, 27, of which 23 failed a test.** The four that failed nothing:
    - **an ask that had ended taken for one under way,** and **an ask that never took itself off the list of those under way:** two lines that did one job. One came out: the catalog keeps each model's last ask, and looks whether it has ended;
    - **a mistake of Actio's own not raised to the request that waits:** the test gathered its requests in a way that gives a returned error and a raised one alike. It reads what each request raised now;
    - **a waiter that was cancelled still counted as waiting:** it differs only when the ask fails in the very step in which its waiter was cancelled, which no test brought about. One does now.
- **The review, by reading, found three wrong versions of the rule that every test passed,** since the statuses of each test's chain were of one age: whether a model is ready judged among the old statuses alone, the old ones asked only once the others had answered, and an old status as it was before a wait used after it. Four tests with chains of several ages were written for them, before any of the three was planted.
- **On the second build, 37, with those three: all failed a test.**
- **On the tree as committed, 41: all failed a test.** The four more are what the second review brought, each with a test written beside its fix: a request raised an error with another request's frames in its trace, an ask that failed kept as its model's last one, and a second mistake among a request's asks said nowhere, or logged without its trace.

### 2026-11-27: an answer says which model wrote it, where there is a choice

The revision "a turn says which model answered, and the page says so" put "answered by" and the model's title last in the line under an answer only when another model than the one asked wrote it, and decided against the option "under every answer", the asked model's too: nearly every answer was the default model's. Since the reader chooses the model that answers ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)), two answers of one conversation can be two models' own. So that option is now taken where more than one model is on offer: the line names the model that wrote every answer whose record names one, and says nothing of the asked model's own answer only where it is the one model on offer. A stand-in's item has new words, "answered by" its title "in place of" the asked model's, such as "answered by Fake model in place of Away": with the name under every answer, the old words no longer said that another model answered. A turn whose record names no model says nothing of it, as before, and the line under the box and the notices of how a turn ended are as they were. The reasons, the options and the tests are in ADR 0032's revision "an answer says which model wrote it, where there is a choice".

### 2026-11-27: the list says which model a question would be given to first

The decision's listing said whether a model can answer, by itself or through a model that stands in for it, and not which one would. `GET /api/models` now says, for each model, the model the shortest question to it would be given to first, right now (`asked_first`): itself, or one of its `then`, also when the model itself isn't ready and a stand-in is, by the rule a turn is decided by, the room, the budgets and the breakers included. `null` when none of its chain is ready, which `status` says as before, or when the question would be refused for now. A row of the page's menu of models says the other model's title and "answers for now" where another model would answer. `status` and `thinking` keep their rules; `thinking`'s description is reworded, so that it isn't read as the model `asked_first` names ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md), revision "the list says what a question to a model would meet now, and the menu's rows say it").

Since 2027-01-02 the list says too why it isn't the model itself (`passed_over`): its own server is away or hasn't got it, which `status` doesn't say while a stand-in is ready, or it is at its provider's limit, or keeps failing; and the row says that reason before the other model's title (ADR 0032, revision "a row says why its model isn't given its own question, and a model that runs outside the installation says so").

### 2026-11-27: a stored answer's line names its model from the first draw

The revision "a turn says which model answered, and the page says so" left it under "Known, and left": "the item comes when the models are read, which for a stored conversation can be a moment after its answers are drawn: in a window too narrow for the list's one line, it can then take a second line, and what is under the list moves down by one". That is answered by [ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)'s revision "a conversation's read names the models on offer, and an answer's line names its model from the first draw": a conversation's read says the models on offer, each by its id and title, from the models file alone, and the page names the model that wrote an answer by them until the list of models is read. The list of models still asks the servers and waits for them, as the revision "a status that is known isn't waited for" decided: nothing that rests on what a server says is taken from a conversation's read.

### 2026-11-30: a limit of a model that stood in is said as its own

"An answer cut at a stand-in's own longest answer (`length`) is said as the asked model's", under "Known, and left" of the revision "a turn says which model answered, and the page says so", no longer holds, nor the same of the time a stand-in's server is given (`time_limit`, revision "the longest an answer may take"), which that list didn't name. Each was said in the asked model's words, "The answer reached the longest a single answer may be, and stops here." and "The answer took the longest a single answer may take, and stops here.", though the model asked may write longer, or be given longer. It was named and left, and is done in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed.

- **Where the record names a model that answered in the place of the one asked** (`answeredInPlace`), the page says, in `lib/chat/outcomes.ts`: at its longest answer, "Another model answered in place of the one you asked, and reached the longest an answer of its own may be: the answer stops here."; with no words, for a turn asked to think, "… and was still thinking when it reached the longest an answer of its own may be: it wrote no answer. Try again, or turn off “Think before answering” first.", and otherwise "… and reached the longest an answer of its own may be: it wrote no answer."; and at its time the same three, "took the longest an answer of its own may take", "was still thinking after the longest an answer of its own may take" and "took the longest an answer of its own may take: it wrote no answer.".
- **Another try** is offered as for the asked model's own answer: where no words came, and not after words, which can be asked to go on, while another try costs again and may meet the same stand-in.
- **As before:** what a usage limit left an answer is said first and as it was, whoever answered, since the credits were held for the model asked; and the asked model's own answer, and a turn whose record names no model, keep their words.
- **What it costs:** nothing; the page's sentences alone change.
- **Tests:** the six, the usage limit with a stand-in and without, and the record that names the asked model and the one that names none, each with whether another try is offered (`lib/chat/outcomes.test.ts`); two of the six on the page, a stored answer cut at its stand-in's longest answer and one cut at its time after a thought (`components/chat/chat-app.test.tsx`).

### 2026-12-02: a server's time to begin has an end-to-end test

"The end-to-end stack's file is unchanged", in the revision "a model is asked once more, and a server says how long it may take to begin", no longer holds. That stack offers the fake as `stuck`, under a name of its own on its server, on a provider of its own that gives the server 3 seconds to begin an answer (`begins_within_seconds = 3`), and `standard` stands in for it. `apps/web/e2e/stand-in.spec.ts`'s second test chooses it in the picker and has the fake hold its answer back under that name alone, `[[only: fake-stuck]] [[delay: 30]]`, a directive that keeps a question's other directives to one of the names the fake serves: `standard` answers once the 3 seconds are over, the turn's record says that its first word came 2.5 s or more after it started, and under 13, and a plain question after it is answered by `stuck` itself. The reasons and the margins are in [ADR 0017](0017-end-to-end-tests-on-the-real-stack.md), revision "servers that fail are tested here too".

### 2026-12-03: an answer that broke off no longer says that a connection was lost

"Not `answer_interrupted`, whose words say the connection was lost", in the revision "the longest an answer may take": that code's words are now "The answer broke off: nothing more of it came from the model's server. Try again in a moment." ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md), revision "an answer that broke off says what is known of it"). A model that wrote nothing in its time is `model_too_slow` still, in its own words.

### 2026-12-03: the example gives `gemini-3.6-flash` a table of its own, and two minutes to begin

"**The example's two cloud providers say 30**", in the revision "a model is asked once more, and a server says how long it may take to begin", and its line of the files, "`config/examples/free-cloud/models.toml` gives `groq` and `gemini` 30 each", no longer hold for one model. `gemini-3.6-flash` began some of its answers after more than a minute, and the example's 30 seconds cut a question to it where waiting would have answered it: through the stack, three of eight questions to it were cut there (see Measured). Nothing in the example stands in for that model, so a question cut so failed.

**Where a longer time for one model is said:**

1. **A key of the model's own,** `begins_within_seconds` on its `[models.<name>]` table.
    - Con: new code in the catalog for what a second table of the same server already does. The end-to-end stack's file has the fake on several tables for the same reason, `providers.fake-stuck` and `providers.fake-hurried` among them.
2. **90 seconds or more for the Gemini API's one table.**
    - Con: flash-lite, which stands in for Groq's larger model, never needed more than 4.7 s to begin (see Measured), and with 30 seconds the local model is asked sooner when flash-lite hangs.
3. **A table of its own, at the same address with the same key, for `gemini-3.6-flash` alone.** Chosen.

**How long:** 120 seconds. Not 90: one of the sixteen answers measured began after 95.4 s.

**What changed,** in the files alone; no code:

- **`config/examples/free-cloud/models.toml`:** a table after `[providers.gemini]`, `[providers.gemini-patient]`, with `kind`, `url` and `api_key_env` as that table has them, and `begins_within_seconds = 120`. `[models.gemini-flash]` is on it; `[models.gemini-lite]` stays on `gemini`, and nothing else of either model changed. The comment above Groq's table says that the 30 seconds are Groq's and the Gemini API's but for that one model, with flash-lite's figure of 2026-12-01, and what a whole answer of each model took ([ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md), revision of this day): each keeps the client's 300 seconds. The new table's comment says that it is the same server and key once more, why, what it costs, and that `make preflight` checks each table as one.
- **`config/models.toml`,** where it describes `begins_within_seconds`: models of one server that need different times go on two tables of it, as the example has the Gemini API's.
- **`make preflight`** takes both tables for the Gemini API's, each a check of its own, and a question its provider says nothing to for its 30 seconds no longer fails its check ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision of this day).

**What it costs:** a question to `gemini-3.6-flash` that isn't answered says so only after two minutes, where it was 30 seconds. Stop works meanwhile, and nothing in the example stands in for the model.

**Tests:** `test_the_example_that_offers_free_cloud_models_opens_with_their_keys` in `apps/api/tests/test_catalog.py` holds the four tables' times to begin, `gemini-flash` on `gemini-patient` and `gemini-lite` on `gemini`, both tables with the same `url` and `api_key_env`, each cloud model's client given its table's time, and `gemini-flash`'s budget under its new table's name. `test_the_example_holds_against_what_the_providers_were_seen_to_state` in `scripts/tests/test_preflight.py` holds two checks of the Gemini API, each with its own count of figures not checked, and each model asked once, on its own table.

**Known, and left:**

- **a provider's time to begin is still a table's, not a model's:** a third model of the Gemini API that needs another time takes a third table;
- **two tables at one address are two connection pools and two gates,** each table counting its `answers_at_once` by itself, so two tables of a server that writes one answer at a time may send it two: the example's cloud tables have no gate. `config/models.toml` says so where it says the two tables;
- **they are two checks of `make preflight` too,** which asks the provider's list of models once more, and asks a model named on its command line in each check of its provider: on the example, a model named for `gemini` is asked twice with the same key, and counts twice against its day;
- **`gemini-3.6-flash`'s count of what Actio sent it is kept under the new table's name,** so an installation that copies the new file starts that model's count anew at its restart;
- **120 s is from sixteen answers on two days:** requests that said nothing within 240 s were seen on both days, and no time to begin answers those;
- **`make preflight` still gives a question 30 s,** where Actio now gives that model 120 s to begin: a model that would have answered Actio can be said not to have answered the check.

**How to reverse it:** in `config/examples/free-cloud/models.toml`, `[models.gemini-flash]` back on `provider = "gemini"`, `[providers.gemini-patient]` and its comment taken out, and the comment above Groq's table as it was; the two sentences of `config/models.toml`; the two tests of the example as they were; and what `docs/getting-started.md`, `docs/development.md`, the `config/` row of the root `AGENTS.md` and the revisions of this day in ADR 0027 and [ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md) say of the second table.

#### Measured

One account's free keys; times are UTC.

**When `gemini-3.6-flash` began an answer,** asked straight through Actio's own client with more patience than the example had, 240 s, but for the requests said to be the stack's or `make preflight`'s:

- **2026-12-01, 19:25 to 19:53:** 24 requests before it refused for the day, 5 answered. Its day is 20 requests, so four or more of those it didn't answer weren't counted; which, isn't known. The five began after 1.3, 4.8, 32.2, 66.2 and 67.5 s. Nine were refused as too busy (503), after 0.5 to 93.2 s, four were cut at 30 s by the example or by `make preflight`, and six said nothing within 240 s. Through the stack with the example as it stood, of eight questions three were cut at the 30 s, four refused as too busy, one answered.
- **2026-12-03, 20:09 to 20:33:** 20 requests, 11 answered. Of 16 asked straight, nine were answered, and began after 0.8, 1.2, 1.2, 1.3, 21.3, 25.7, 25.7, 37.7 and 95.4 s; six were refused as too busy (503) within 1.5 s, five of them sent in the same second; and one said nothing within 240 s. Of three questions in the page, through the stack with the example as it now stands, two were answered, their first words after 3.0 and 11.3 s, and one failed after 36 s as `model_unavailable`: the log names the error's kind alone, which is the provider's 503 or another of its statuses for a server that can't answer. The run of `make preflight` asked the twentieth, which was refused as too busy (503).
- **Both days together:** 16 answers. With 30 seconds to begin, five of them would have been cut (32.2, 37.7, 66.2, 67.5 and 95.4 s); with 90, one; with 120, none.
- **`gemini-3.5-flash-lite`, on the same server:** each of 76 answers on 2026-12-01 began within 4.7 s.

**How long a whole answer of `gemini-3.6-flash`'s took,** on 2026-12-01 at the example's `max_output_tokens`: 87.7 s, once, of which 32.2 s before it began, 8,188 tokens without reasoning; with reasoning none of four tries was answered that day. The other models' are in ADR 0027's revision of this day.

### 2026-12-04: the shipped model's longest answer needs 13.7 tokens a second in the 300 seconds

The revision "the longest an answer may take" worked out that a full answer of 2,048 tokens in the 300 seconds is 6.8 tokens a second, and left under "Known, and left" that a machine that writes fewer doesn't finish one. Since this day the shipped model's longest answer is 4,096 tokens ([ADR 0013](0013-the-models-on-offer-are-a-file.md), revision of 2026-12-04, with what was counted and what it costs), which in the same time is 13.7 tokens a second. The 300 seconds stay as they are: an answer cut at them has written no fewer tokens than 2,048 allowed it at the same speed, and a slower machine's file raises the key, as before. The models file, the getting-started page and the model client's own note say the new figure.

### 2026-12-07: a request that offers tools to an Ollama server has its answer's time alone

The model's client gives a server three times for one request (`Timeouts` in `actio_llm.wire`): 90 seconds for the first line of its answer, or the models file's `begins_within_seconds` (the revision "a model is asked once more, and a server says how long it may take to begin"); 20 seconds between two lines, which no key of the file sets; and 300 seconds for the whole answer, or the file's `answers_within_seconds` (the revision "the longest an answer may take", whose "Known, and left" says "the time between two lines stays 20 seconds for every server"). The two shorter times take a silence for a server that is away, or that stopped.

Ollama hands a call of a tool over whole, in one line, once the model has written all of it (`_Parser.feed` in `actio_llm.ollama`), and its stream says nothing while the model writes it. So a request that offers tools was cut while its model was working: after words, at 20 seconds of silence, as a `StreamInterruptedError`, which the gateway answers as "The answer broke off: nothing more of it came from the model's server. Try again in a moment.", counted for nothing, while the same request sent again meets the same; and with no word before the call, at the first line's 90 seconds, as a `ProviderUnavailableError`, a server taken for away while it writes. It shows only now: until the coding-agent eval ([ADR 0053](0053-coding-agents-are-scored-by-the-files-they-leave.md), "What the first runs found in the gateway") nothing asked the shipped model for calls of more than a few tokens. The client's recorded calls are `get_weather` with a city's name, and the coding agents' recipes were looked at on edits of files of a few lines.

**Where the rule lives:**

1. **In the catalog,** which builds each provider's client with its times.
    - Con: the client is used without it too (`actio-llm chat`), and the catalog doesn't see a request: it could only give an Ollama's every request the longer times.
2. **In `wire.stream_lines`,** which reads every answer's lines.
    - Con: it knows a request's body alone, and nothing of which server hands a call over whole; the OpenAI-compatible adapter reads through it too.
3. **In the Ollama adapter, by the request.** Chosen: it is the adapter of the one server known to hand a call over whole, and it has the request in hand. `stream_lines` stays as it is, and is handed other times for such a request.

**Which requests:**

1. **Every request to Ollama.** Not chosen.
    - Con: it gives up the 20 seconds for the chat's turns, which offer no tools today, with nothing gained. Without tools Ollama streams every piece as it is written, a thought's too, and a silence of 20 seconds is a server that stopped.
2. **Only a request that offers tools,** `ChatRequest.tools` not empty. Chosen. It goes by the tools offered, never by an earlier call and its result among the messages.

**Which times go:**

1. **The time between two lines alone.**
    - Con: a call with words before it is silent after the first line, and a call with none is silent before it: a model that says "I'll write the file now." first would be given 300 seconds, and one that calls at once 90.
2. **Both, the first line's and the silence's.** Chosen: one rule for both kinds of call.

**What bounds it:** the answer's time, as it bounds every answer. With the first line not come when it is over, `ProviderUnavailableError`, "Ollama didn't start answering within 300 s", with nothing handed on, so a walk moves on to the model that stands in; after the first line, `TookTooLongError`. Both are what `stream_lines` did already when the answer's time was the shortest of its times.

**How a longer silence is said:**

1. **A key of the models file,** such as the two `…_within_seconds`, for the silence. Not chosen.
    - Con: nothing measured asks for one. The two cloud providers' recorded calls came in one piece each too, but at their speed 20 seconds of silence is a call of several thousand tokens, and no such answer was seen cut; and a server that speaks OpenAI's API has a place for a call's pieces in its stream.
2. **No key: the answer's time,** which `answers_within_seconds` says already. Chosen. No key of the models file is added, and none changes its checks.

**What changed:**

- **The Ollama adapter** (`actio_llm.ollama`): `Ollama.stream` hands `stream_lines` the times `_timed_for_whole_calls` gives it: for a request whose `tools` isn't empty, the adapter's own with `first_event_s` and `idle_s` each replaced by `answer_s`, and for any other the adapter's own. With `idle_s` equal to `answer_s`, the time between two lines is never over before the answer's, so a silence after the first line ends at the answer's end, as `TookTooLongError`; before the first line the shorter of the two times is the answer's. `Ollama.timeouts` still says the times the adapter was given, which the catalog's tests compare.
- **As before:** a request that offers no tools, a load ahead (`Ollama.load`, which offers none), `wire.stream_lines`, the OpenAI-compatible adapter, the catalog and the times it gives each provider's clients, and the request the adapter sends, whose recorded exchanges pass untouched.
- **What says so:** the adapter's module docstring and `stream`'s, `Timeouts`' two fields, the client's README, the catalog's `TIMEOUTS` and `ProviderEntry.begins_within_seconds`, the comments of the two keys in `config/models.toml`, the getting-started page, and the API's conventions (`conventions/api/models.md`, the rule "a model's server is given only so long for a whole answer"); and a revision of this day in [ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md) and in [ADR 0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md), whose reasons for no line that keeps a silent connection open said the 20 seconds.

**Tests** (`packages/llm/tests/test_ollama.py`), with short times and a time limit of their own around every read that could wait:

- a call after words, through a silence six times the time between two lines, handed on with the words and a finish of `tool_calls`, and the adapter still saying the times it was given;
- a call with no word before it, after six times the time to begin, handed on with its finish;
- with tools, words and a silence that never ends: `TookTooLongError`, exactly, once the answer's time is over, not before and within a second of the request, the words handed on and the connection closed;
- with tools, a server that never begins: `ProviderUnavailableError`, exactly, naming the answer's seconds, once the answer's time is over and not at the time to begin, the connection closed;
- a request that offers no tools, with an earlier call and its result among its messages, still ended by a silence between two lines as `StreamInterruptedError`;
- a load that waits no longer than its time to begin, where the answer's time is sixty times as long: no test of a load held that before, so a load given the answer's time would have passed them all.

The tests of a request without tools, of a load and of the catalog's times pass unchanged.

**Known, and left,** each worked out from the rules unless it says what was seen:

- **with tools, an Ollama server that takes a request and then says nothing,** hung or held by another program's answer, is noticed when the answer's time is over, 300 seconds, where it was 90 before the first line and 20 after it. A connection that drops is noticed at once, as before. What such an ending is, by the rules that were there already:
    - **before the first line,** a server away, as before, only later: nothing is counted, the model's breaker counts a failure, and the model that stands in is asked;
    - **after words,** no longer an answer that broke off, which cost nothing and counted as a failure at the model's breaker, but an answer cut at its time (the revision "the longest an answer may take"): the request is recorded `completed`, with `time_limit`, and counted by guess, its prompt and the words that came; the gateway's forms say `length`, `max_tokens` and `max_output_tokens`, with no call; and the try counts as answered at the breaker ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)), which a server that hangs this way therefore never opens. The client can't tell that server from one that is writing a call: that is what the rule gives up;
    - **the server's gate is held meanwhile:** Ollama writes one answer at a time unless its table says otherwise, so the chat's turns wait behind such a request for as long, where they waited 20 or 90 seconds at the most;
- **in a chain whose model is on Ollama,** with tools, the model that stands in is asked after the answer's time, not after the time to begin;
- **`begins_within_seconds` on an Ollama table** bounds a load ahead and a request without tools, not a request that offers tools;
- **the gateway sends no line while a stream is silent** ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md)): a program now waits in silence for as long as the call takes to write, up to the answer's time, and one whose own time limit for a silent stream is shorter hangs up first;
- **the answer's time itself:** a call the model is still writing when it is over is lost whole, and `answers_within_seconds` raises it. After words it is the `TookTooLongError` above, an answer cut at its time, with nothing of the call in it; with no word before it, a `ProviderUnavailableError`, and the model that stands in is asked;
- **a call the model is still writing at its longest answer is lost whole too,** and now reaches the program so: Ollama hands on nothing of a call that isn't whole, and ends its stream with one line, `done_reason` `length`. Seen after the change (Measured): a chat completion with `finish_reason` `length`, neither words nor a call, after 107.8 s, and 4,096 tokens counted for it, which the model did write. Before the change that request was the 503 at 90 seconds, which cost nothing. A request whose own `max_tokens` is shorter than its call meets the same, as it did before the change, whose times it never reaches: seen with `max_tokens` 200, `length` after 8.5 s, neither words nor a call, 200 tokens counted;
- **a server that speaks OpenAI's API keeps the 20 seconds:** Groq and the Gemini API were each recorded sending a short call in one piece, and a long one was not looked at.

#### Measured

On 2026-12-07, on the development machine, with Ollama 0.40.16 and the shipped model `qwen3.5:4b-q4_K_M`; times are UTC.

- **The coding-agent eval's pilot, 13:40 to 14:10** ([ADR 0053](0053-coding-agents-are-scored-by-the-files-they-leave.md), "What the first runs found in the gateway"): 12 of the 170 requests the gateway took ended as `StreamInterruptedError`, two in Claude Code's run of one task, four in a row in Cline's, which then gave up, five in Codex's, and one in a second run of Cline's. In the API's log from 13:30 to 17:17: 14 such endings, the pilot's twelve and the two of the measurement below, and no `ProviderUnavailableError`. The eval's own runs of that afternoon, from 14:36 on, had neither.
- **One recorded request of Cline's, sent five times to Ollama's own API and five times through the gateway, in turns, that day:** at Ollama the stream was silent for 11.9, 18.2, 10.0, 20.9 and 26.0 s before the call came, with 483, 742, 486, 798 and 1,098 tokens written. Through the gateway two of the five ended with the error event exactly 20.0 s after the answer's last words, one was answered after 19.3 s of silence, and two were calls with no words before them.
- **A call with no word before it, straight at Ollama's `/api/chat`, 17:19 to 17:22,** with one tool, `write_file`, `think: false`, the shipped window and longest answer, and a prompt of 374 and 375 tokens, read in 1.0 and 0.9 s. Asked for a module of about 60 lines, the stream's first line was the call, after 37.0 s, 1,267 tokens at 38.9 a second. Asked for about 250 lines, the first line was the call, after 94.8 s, 3,567 tokens at 38.0 a second, and asked the same again, after 95.2 s, 3,603 tokens at 38.2 a second: both past the first line's 90 seconds. Asked for about 400 lines, the model wrote to its longest answer, 4,096 tokens, and the stream's one line, after 108.9 s, was its last, `done_reason` `length`, with neither words nor a call: Ollama hands on nothing of a call that isn't whole.
- **Through the gateway, before the change, 17:25 to 17:31:** the same request as a streamed chat completion. Asked for about 250 lines, once, the call came after 65.5 s, 2,498 tokens counted; asked for about 320, twice, after 81.5 and 64.4 s, 3,041 and 2,439 tokens: the model wrote shorter calls those three times. Asked for about 400 lines, once: HTTP 503 after 90.1 s, "The model's server can't be reached, or is too busy. Try again in a moment.", and the API's log: "the model failed (ProviderUnavailableError), and it is answered as model_unavailable". The model was writing: asked the same at its own API, it wrote for 108.9 s (above). That one request is what was seen of the first line's cut through the gateway.
- **Six replays of one of the cut requests straight at Ollama** all ended with `done` and a call: no error of Ollama's own.

**After the change,** through the stack rebuilt from the changed tree, 17:47 to 19:13:

- **The request with no word before its call,** asked for about 400 lines, four times: the call came after 75.6, 94.2 and 101.8 s, 2,731, 3,591 and 3,700 tokens counted, two of the three past the 90 seconds that ended such a request before. Once the model wrote to its longest answer, and the chat completion ended after 107.8 s with `finish_reason` `length`, neither words nor a call, 4,096 tokens counted. With `max_tokens` 200, asked for about 60 lines: `length` after 8.5 s, neither words nor a call, 200 tokens counted. Asked for a sentence before its call, for about 250 lines, twice: the model wrote none either time; the call came after 59.7 s, 2,275 tokens, and once the answer ended as `length` after 107.1 s, 4,096 tokens.
- **The recorded request of Cline's, five times at Ollama's own API and five through the gateway, in turns:** at Ollama the stream was silent for 13.1, 18.2, 22.7 and 16.3 s before a call after words, and one call came with no word before it. Through the gateway all five were answered with their call: three after 14.8, 16.9 and 13.0 s of silence after the answer's last words, and two with no word before them. None of the gateway's five was silent for more than 20 s after words that time: a silence longer than the old times was seen answered only before a first line, above.
- **The API's log over those requests:** no warning.
- **The coding-agent eval's whole run, 18:10 to 19:13,** five agents on eight tasks each ([ADR 0053](0053-coding-agents-are-scored-by-the-files-they-leave.md), revision of this day): of the 420 requests the gateway took, none ended as `StreamInterruptedError`, where the pilot had 12 of 170, and none as `ProviderUnavailableError` or `TookTooLongError`. 412 were answered, four of them hung up on by their agent at its task's time limit, and eight were refused as too long for the model's window.

### 2026-12-08: Groq and the Gemini API send a long call whole too, and keep their times

**Why now:** the revision of 2026-12-07 gave a request that offers tools its answer's time alone on Ollama, and left the cloud providers as they were, with "a long one was not looked at" of their calls. One of its reasons for no key of the file was that "a server that speaks OpenAI's API has a place for a call's pieces in its stream". The coding-agent eval's run on the cloud example ([ADR 0053](0053-coding-agents-are-scored-by-the-files-they-leave.md), revision "the eval on the cloud example") is the first that asks those models for calls of more than a few tokens, so a long call was looked at beside it.

**What was seen,** on 2026-12-08 at 08:42 and 08:51 UTC, through the gateway with the cloud example's file, on free accounts: the request of the revision before, a streamed chat completion that offers one tool, `write_file`, and asks for a module written in one call, with each event's time kept.

- **The Gemini API's flash-lite, `gemini-lite`, with no word before the call,** asked for about 600 lines, twice: nothing for 12.7 s and for 9.9 s, and then the whole answer at once, the call's arguments in one event, 21,262 and 16,666 characters, 5,415 and 4,150 tokens by the provider's count.
- **The same model told to say a sentence first,** twice: the sentence within 0.7 s, then nothing for 10.6 s and for 9.7 s, then the arguments in one event, 19,613 and 18,355 characters, answers of 4,964 and 4,628 tokens. Some 420 to 440 tokens a second in the four.
- **Groq's two models,** asked for about 150 lines with no word before the call: `groq-small` sent a first event after 0.7 s, nothing for 1.8 s, and the arguments in one event, 6,767 characters, its answer of 1,683 tokens over after 2.6 s; `groq-large` a first event after 0.5 s, nothing for 3.8 s, the arguments in one event, 7,315 characters, 1,800 tokens, over after 4.4 s. Told to say a sentence first, `groq-small` said none, and sent its call the same way, after 1.7 s of nothing.

So neither provider uses the place OpenAI's stream has for a call's pieces: each sends a call whole, once the model has written it, as Ollama does, and its stream says nothing meanwhile.

**What the times hold then.** The OpenAI-compatible adapter keeps all three: the table's time to begin, 30 seconds for both providers in the example; 20 seconds between two lines; and the answer's 300.

- **Groq** begins within a second, and the silence after that is as long as the call takes, which the model's longest answer bounds: 2,048 tokens in the example, written in 2.35 to 4.65 s on 2026-12-01 (the example's file). Nowhere near the 20 seconds.
- **The Gemini API, with no word before the call:** the call is the stream's first event, so the model has to write it within the table's time to begin, and its thought before it where the request asks for reasoning and the provider sends none of the thought. At the speed seen here, 30 seconds are a call of some 12,600 tokens, more than the model's longest answer in the example, 8,192. At the speed of 2026-12-01, when an answer of 8,192 tokens took the model 40.83 to 47.73 s, they are one of some 5,100 to 6,000. A longer call would be taken for a server away, `ProviderUnavailableError`, the gateway's 503, counted for nothing, and the same at the next try.
- **The Gemini API, after words:** the 20 seconds bound the call, which no key of the file sets. At the speed seen here that is some 8,400 tokens, again more than the longest answer; at the speed of 2026-12-01, some 3,400 to 4,000, a file of several hundred lines in one call. A longer one would be an answer that broke off, `StreamInterruptedError`, at every try.

**What the eval's run saw,** 08:46 to 10:00 UTC, the five agents on eight tasks each on `gemini-lite`, 362 requests asked with the run's key, two of them this look's own:

- **22 ended as `ProviderUnavailableError`:** eight exactly 30.0 s after they were asked, and fourteen sooner, after 0.4 to 14.1 s, which is the provider's own refusal as too busy. Eighteen of the 22, the eight among them, fell between 09:17 and 09:43, and the model's breaker opened once in that time ([ADR 0031](0031-a-model-that-keeps-failing-is-asked-last.md)). In a single task before the run, two of Claude Code's nine requests ended so at 30.0 s, and the next try of each was answered within 19 s.
- **Eight streams broke off,** `StreamInterruptedError`, all of them Codex's and all 1.5 to 4.4 s after they were asked: the provider ending a stream early, and none after a silence of 20 seconds.
- **So no call was seen cut for the time it took to write.** What was cut at 30 seconds came in the stretch in which the provider refused others outright, and whether those eight were being written or never begun can't be told from here. Every agent asked again, and every task passed.

**Options:**

1. **The Ollama adapter's rule for these servers too:** a request that offers tools has its answer's time alone. Not chosen.
    - Con: it gives up what the time to begin is for where it was just seen to matter: on a free account the Gemini API took requests and said nothing for 30 seconds, eight times between 09:27 and 09:43, and the agents asked again. With the rule, each of those would be waited on for 300 seconds, as every request of a coding agent offers tools; and in a chain, as `groq-large`'s, the model that stands in would be asked that much later;
    - Con: no call was seen cut. One that would be is longer than any the look or the eval drew, at a speed half that of this day.
2. **A key of the file for the time between two lines.** Not chosen now: it is what an installation would need for the case after words, and nothing measured asks for it yet.
3. **Nothing: the times stay, and the pages say what they bound.** Chosen. An installation whose agents have a model write files of many hundred lines in one call raises `begins_within_seconds` on the table of that model, as the example's second table of the Gemini API has 120 seconds; the 20 seconds it can't raise.

**What changed:** no source and no test. The example's models file says, under the two providers' times, that a call comes whole and what the time to begin then has to hold; and the getting-started page says it under `begins_within_seconds` and under a streamed call.

**Known, and left:**

- **on the Gemini API, a call that takes its model longer to write than the table's time to begin, its thought included, is a server away at every try,** and after words, one that takes longer than 20 seconds is an answer that broke off at every try, which no key of the file changes. Neither was seen: each is worked out from the two times and the speeds of two days;
- **a request the Gemini API took and didn't begin to answer within the time to begin costs the agent that time,** and may count against the provider's day all the same: on 2026-12-01 `gemini-3.6-flash` refused for its day of 20 requests after 24 it had taken, 5 of them answered (the revision of 2026-12-03, Measured);
- **the gateway sends nothing meanwhile,** as on Ollama (the revision of 2026-12-07).

### 2026-12-09: `gemini-3.6-flash` on a third day: most of its requests answered, and twice silent for its two minutes

The revision "the example gives `gemini-3.6-flash` a table of its own, and two minutes to begin" has under "Measured" the model's two days: on 2026-12-01, 24 requests before it refused for the day, 5 of them answered, and on 2026-12-03, 20 requests, 11 answered; and "Its day is 20 requests, so four or more of those it didn't answer weren't counted; which, isn't known." A third day, 2026-12-09, from 14:09 to 14:37 UTC, on `0c52cc4`, with one account's free key, on a MacBook Pro (M1 Pro, 16 GB): 28 requests, 21 of them asked straight, with the body the repository's own client writes and its own parser reading the answer, by scripts outside the repository, 6 through the gateway of a scratch stack built from the tree, on the cloud example's models file as it is or on a scratch one beside it, and one by `make preflight` on the example.

- **25 requests before it refused for the day, 18 of them answered.** Of the seven not answered, three were refusals at its five requests a minute, which the look brought about on purpose, seven short questions sent half a second apart: so that day's count is not the model's own busyness alone. Two were refused as too busy (503), after 11.5 and 5.5 s; and two said nothing for the 120 seconds the example gives it, twice in a row, through the gateway, each request answered 503 after them. Then the day's refusal came, three times; the model's day was spent until 08:00 UTC on 2026-12-10.
- **Its busy modes,** as on 2026-12-01, and on 2026-12-06 at [ADR 0047](0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)'s look, in one half hour: a 503 before the stream, twice; silence for 120 s, twice in a row; and answers between them in 0.7 to 3.5 s, or 13.7 s, or with reasoning 52.4 s to the first piece. The six answered after them, before its day's refusal, came after 1.3 to 29.8 s.
- **What the 120 seconds cost, seen:** at 14:29:09 and at 14:31:23 the model said nothing for the 120 seconds, and each request was answered 503, after 120.67 and 120.03 s. A question just before them, `make preflight`'s, was answered in 1.66 s, and those right after them in 13.7 s, straight, and in 0.77 and 0.74 s, through the gateway. On the look's scratch file the model stood in for another and had nothing standing in for it; in the example nothing stands in for it, so there such a question fails after the two minutes, as that revision says.

**Still not known:** which of the requests it didn't answer counted against its day, which this day's count narrows ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision of this day): nothing in a refusal says what it counted.

### 2026-12-28: another try is offered after words too

"Another try is offered as for the size limit: after an answer without words, and not after one with them", in the revision "the longest an answer may take", and the same of a stand-in's own limits in the revision "a limit of a model that stood in is said as its own", no longer hold: since [ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md) another answer is asked for under a conversation's last answer whatever its turn left. That such a try costs again, and may meet the same stand-in, is as true as it was, and is the reader's to weigh. At the end of the window, one is still offered only where a model answered in the place of the one asked.

### 2027-01-02: the line under a stand-in's answer says whose price it was

"Nothing says that a question to a model costs its price also when another model answers in its place", under "Known, and left" of [ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)'s revision "the list says what a model costs, and the menu's rows say it where the models differ", no longer holds. The line under such an answer says it with the two names: "answered by Local in place of Qwen 3.5 4B, at the asked model's price" (`writtenBy` in `apps/web/lib/chat/figures.ts`). The credits stand beside it in the same line, where nothing said which of the two models' price they were at.

- **Only where another model answered.** The asked model's own answer is at its own price, as anyone would take it.
- **Only where the turn's record counts credits above 0.** With none there is no price to name: a model that costs nothing was asked, or the record of a turn has no count.
- **In the words of the record alone:** the page compares no two prices. Where the two models cost the same, as all do in the cloud example's plans file, it says so all the same, and is as true.

Held by `lib/chat/figures.test.ts` and `components/chat/answered-by.test.tsx`, and end to end, where every model that another stands in for costs a credit a word, by `e2e/stand-in.spec.ts`, `e2e/picker.spec.ts`, `e2e/breaker.spec.ts`, `e2e/own-wait.spec.ts` and `e2e/room.spec.ts`.

### 2027-01-02: the line under the box is of the model that answers, and not of the one that stood in for it

The revision "a turn says which model answered, and the page says so" had the line under the box say a stand-in's tokens "over its own window, when it is one of the models that stand in for the model that answers", and left under "Known, and left" that "the line under the box reads in the window of whoever answered last, so in a chain it can change from one answer to the next". Neither holds any more: the line is always of the window of the model that answers on the page, the reader's choice, and says "about" before the share where another model counted the tokens, "about 18% full · 1,536 of 8,192 tokens". What that revision said against a stand-in's tokens over the asked model's window, "more tokens than the window holds", can be seen again, now as the estimate it is: "about 100% full", with "start a new chat soon". The reasons, what it costs and the tests are in [ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the line under the box is of the model that answers, whoever counted, and its bar gives way before its words". The turn's record, `context_tokens` among it, is as it was: the count of the model that answered.

### 2027-01-02: a turn says why its model didn't answer, and the page says so from the stand-in's first piece on

What no longer holds, in the revision "a turn says which model answered, and the page says so": that the item is "not said while the answer arrives, only once its turn has ended", and under "Known, and left" "who answered isn't said while the answer arrives, only once its turn has ended"; and of "'Try again' after a stand-in's full window may meet the same window again", the case in which the model asked had no room for the conversation either. In [ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md), that "the page says nothing of a model passed over, but who answered, and the log says why". And in the revision "the line under a stand-in's answer says whose price it was", the place in the line where it is said.

**What was left.** Under an answer that a stand-in wrote, a reader read "answered by Fake model in place of Away", as on the end-to-end stack, and not whether the model they had chosen was away for good, at a limit for a minute, or too small for the conversation, which is what the choice of another model, a new chat or another try rests on. Only the API's log said it. The menu of models says it since this day ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md), revision "a row says why its model isn't given its own question, and a model that runs outside the installation says so"), but of the shortest question and of now: not of the question that was asked.

**The record** has one member more, `passed_over` (`turns.passed_over`, migration 0036, `TurnOut.passed_over`), beside `answered_by` and set exactly when that names another model than the one asked:

- **where the asked model was tried in the turn and failed before its first word, the code of that failure,** the one a failed turn is recorded with (`code_for`): `model_unavailable`, `model_missing`, `context_overflow`, `model_refused`, `answer_interrupted`, `model_too_slow` or `model_error`; its second try's, where it was asked once more;
- **otherwise why it wasn't the first to be asked,** at the turn's start: `unreachable` or `missing`, its own server's word; `room`, too small for the request while another had room; `limit`, no budget left for it, by Actio's count or by the provider's own wait; `failing`, its breaker had it asked after one that wasn't.

Its own failure wins where both are so, as of a model without budget that was asked after a stand-in had failed, and failed too before a third answered: it is what happened last, and why that model didn't write this answer.

**The reasons for it:**

- **One member, in the API's own words.** The reasons of the start are the ones the list of models says of the shortest question, and a failure's code is the one a failed turn has: no second vocabulary for a reader of the API. And no check in the database, as `error` has none, so that a new code needs no migration.
- **Read off the rule's answer, never worked out beside it.** `why_not_first` in `actio.catalog` reads what `Chain.asked_with` returned and the chain's statuses, for the list of models and for a turn alike. It is the function that the list had, moved down a layer and given its fifth reason, `room`. The list never says that one: its question is one token, and the models file holds a model's window to 256 tokens or more and its `tokens_a_minute` to 1 or more.
- **The asked model's reason alone.** It is the one the reader chose, and whose price the answer is at.

**The stream** says both while the answer arrives. Before the first piece a stand-in writes, a turn hands on one step more (`StandsIn`), and the route writes it as the answer's metadata said again, `message-metadata`, its turn still `running`, with the two members said. The library merges it into the message wherever in the stream it comes. The stream had that kind of chunk already, for a failed turn's outcome: so what the revision held against saying it while the answer arrives, "a new kind of chunk, for what the record says at the end", is gone. A turn that its own model answers streams what it streamed, chunk for chunk.

**The page:**

- **The line's last item says why, in a clause after the two names,** "answered by Fake model in place of Away, which couldn't be reached", by a table of the page's own words (`WHY_NOT` in `apps/web/lib/chat/figures.ts`), in the past, since the answer is written and the model may be back. There is no clause for a record that says none, or a code the page doesn't know.
- **It is there from the stand-in's first piece on,** alone in the line while the answer arrives, and is the line's last once the rest comes, a frame after the answer's last words as before: the same element, with the others put before it. So the frame in which an answer ends draws nothing more than it did ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "what an answer took comes a frame after its last words").
- **Whose price the credits were stands beside the credits,** "56 credits at the asked model's price": after the clause it would have read "which couldn't be reached, at the asked model's price". It goes by the record alone, so it doesn't wait for the models' titles as the last item does.
- **"Try again" goes by the reason at the end of a stand-in's window.** Where the model asked had no room for the conversation either, `room` or `context_overflow`, no other try is offered, as at the end of its own window, and the page says so: "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: the answer stops here. Start a new chat to go on." With any other reason, and with none, it is offered as before. By the recorded reason alone, and not by what the list of models says of the asked model now: that is said of the shortest question, and the page reads it when the menu opens, so that a button hidden by it would stay hidden on an old word. And "Try again" asks the model chosen in the picker then, which may be another.

**Considered, and not taken:**

- **one word, `failed`, for every failure of the asked model's own try:** the page couldn't tell a conversation too long for that model from a server that was busy, which "Try again" goes by;
- **a data part of Actio's own in the stream,** as `data-waits` is: the page would read who answers in two places, the part while the answer arrives and the record after;
- **the start's reason said in `start`:** who answers isn't known then, since the first model asked may fail too;
- **the reason written to the turn's row when the stand-in begins:** a write in the middle of every such turn, for a read of a conversation that shows no arriving answer.

**What it costs, known and left:**

- **nothing is said of a stand-in that was asked before the one that answered, and failed:** the log alone says that;
- **a provider's own refusal for its limit, met when the model was tried, is said as "couldn't be reached, or was too busy",** as a failed turn says it, and so is a server that hadn't begun within the time its provider states (`begins_within_seconds`), which the model's client takes for one that can't be reached. "At its provider's limit" is said where Actio knew of the limit before it asked;
- **while a turn runs, a read of its conversation doesn't say who answers:** the stream does. A window that only looks for an answer's end says it once the answer is there;
- **an answer recorded before this says who answered, and not why;**
- **after a stand-in filled its window, another try may still meet the same stand-in and the same window, and cost again,** where the model asked still can't answer for another reason than its room. The reason is under the answer, and the menu of models says what a question to each would meet now;
- **a channel's turn records it, and nothing there shows it;**
- **an answer's line is longer,** and may take a row more in a narrow window.

**Tests:**

- **the API's:** the reading of the rule's answer, each reason, their order, nobody asked, and any chain at all (`test_catalog.py`); the record of a turn for each reason and for a failure, a second try's, a model asked later that failed, and one that answered, every ending with a stand-in's words and without, a request after a tool's call, and a turn given up on (`test_turns_stand_ins_api.py`, `test_turns_budgets_api.py`, `test_turns_own_wait_api.py`, `test_turns_breaker_api.py`, `test_turns_tools_api.py`, `test_turns_running_api.py`, `test_turns.py`); the step, and its one chunk, before whatever the stand-in writes first, for whoever joins later too, and none in a turn its own model answers (`test_starting.py`, `test_turns_stand_ins_api.py`, `test_turns_running_api.py`); the description, reason by reason (`test_turns_stand_ins_api.py`); the migration (`test_schema.py`); a channel's answer, sent as any (`test_channels_api.py`); and `stood_in.sse`, the one recording that gained a chunk;
- **the page's:** each clause, the price's place and a turn that runs (`lib/chat/figures.test.ts`); the item before the answer's first words, and the one element it is until the whole line (`components/chat/answered-by.test.tsx`), and while the words wait for the code that draws them (`components/chat/renderer.test.tsx`); the two sentences and the button (`lib/chat/outcomes.test.ts`, `components/chat/chat-app.test.tsx`); the chunk, read by the real `ai` package (`tests/contract/turn-stream.test.ts`);
- **end to end:** the words under an answer in the place of each of five models (`e2e/stand-in.spec.ts`, `e2e/room.spec.ts`, `e2e/own-wait.spec.ts`, `e2e/breaker.spec.ts`), the item while the answer arrives (`e2e/stand-in.spec.ts`), and that state in the accessibility checker's walk (`e2e/accessibility.spec.ts`).

**How to reverse it:** on the page, `WHY_NOT` and `whileWritten` in `lib/chat/figures.ts` with their use in `Took`, and `hadNoRoomEither` in `lib/chat/outcomes.ts`; in the API, the step and its chunk, `TurnOut.passed_over` with `make openapi` and the recorded streams, and `Ending.passed_over` with what sets it. The column can stay, empty from then on. Then the tests above and the rules in `conventions/`.

#### Measured

On 2027-01-02, on the end-to-end stack built from the step's tree, in Chromium 158, Firefox 159 and Safari's engine, WebKit 27.2, which agreed in every word below, and in the times to tens of milliseconds:

- **the words,** under an answer written in the place of "Away", whose server is never there, and the same after a reload: "first word after 30 ms", or 20 or 40, "65 credits at the asked model's price", "answered by Fake model in place of Away, which couldn't be reached". In the place of "Narrow", asked a question of 5,200 words, over its room of 5,000 tokens: "… in place of Narrow, which had no room for this conversation";
- **while an answer arrives,** of 30 words, one every tenth of a second, asked of "Away": the item came in the frame that brought the answer's first words, 150 to 161 ms after the question was sent, was the line's one item for 3.3 s, and was the last of four 8 to 17 ms after Stop had gone, the list and the item the same elements from first to last. The same answer asked of the default model had no line until its end;
- **in a window 320 px wide,** the three items of such an answer each begin a row, the last over two rows, the list's right edge at 304 px, and nothing scrolls sideways;
- **another try:** "Narrow" asked 6,200 words, which its stand-in answered until its window of 8,192 tokens was full: the notice said "Another model answered in place of the one you asked, which had no room for this conversation, and the conversation has filled its context window too: the answer stops here. Start a new chat to go on.", with no button on the page. "Away" asked the same: the sentence as before, with "Try again";
- **the frame in which an answer ends,** of 1,500 words: the longest frame from 300 ms before Stop went to 400 ms after, five rounds, a stand-in's answer and the asked model's own in turns: 17 ms each round for both in Chromium; 10, 16, 10, 10, 10 against 10 five times in Firefox; 20, 24, 25, 24, 20 against 23, 21, 25, 29, 22 in Safari's engine. No difference.

Found by that look, and mended with it: the notice of how a turn ended was always handed a row for its buttons, and where it has none, as at the end of a context window that another try would meet again, the empty row still took a row of the notice: 74 px high where its words need 66, and 154 where they need 146 in a window 320 px wide, in the three engines. The row is there only with a button now (`components/chat/chat.tsx`), and the test of such a notice holds that it has its words alone.

And by the review: the moment of a stand-in's first word was read after the step that says who answers had been handed on, which is a write to the turn's stream. It is read before now, and a test moves the clock at that step.

Of 33 mistakes planted in a copy of the tree, 19 in the API and 14 in the page, 31 failed a test at once. One was no mistake: a model that isn't ready is never counted as too small, so the order of those two reasons can't show. And one failed nothing: a stand-in's failure at the walk taken for the asked model's. It has a test since, a model that isn't asked, a first stand-in that fails and a second that answers, which that mistake fails. Two more were planted in an end-to-end stack built from the copy: no step that says who answers, which failed the test of the arriving answer and the checker's new state, in the light and in the dark; and a model too small said to keep failing, which failed the test of a model's room.
