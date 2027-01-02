# 0013. The models on offer are a file

- **Status:** accepted
- **Date:** 2026-11-11

## Context

Actio can talk to a model through two clients: one for Ollama, one for any server that speaks OpenAI's Chat Completions API ([ADR 0007](0007-local-models-through-ollamas-native-api.md)). Before the chat can use them, something has to say which models there are and where each one runs.

- **It differs per installation.** On a 16 GB laptop it is one small model on Ollama. Someone else has LM Studio, or a workstation with a larger model.
- **Conversations and usage limits need a name that lasts.** If a conversation remembers "qwen3.5:4b-q4_K_M", replacing that model orphans the name.
- **What a model can do differs too.** Asking a model to reason when it can't is a failed request: Ollama answers 400.
- **A model can be absent.** The list may name a model that was never downloaded, on a server that isn't running. People should learn that before their first message fails.

## Options considered

**Where the list lives:**

1. **In the code.** Changing a model means changing Actio.
2. **In environment variables.** Fine for one model. A list of models, each with a server, a size and limits, doesn't fit in a line of text.
3. **In a file.**
    - Pro: readable as a whole, with comments, and kept in version control.
    - Con: a change needs a restart.
4. **In the database,** edited on an admin page.
    - Pro: no restart, no file access needed.
    - Con: needs the admin pages first, and the first start needs a model before anyone can open them.

**The file's format:**

1. **YAML.** Common for configuration. Its parser is a dependency, and it guesses types: `no` is false, `3.10` is a number.
2. **TOML.** Read by Python's standard library, and every value's type is written out.
3. **JSON.** No comments.

**How Actio knows what a model can do:**

1. **Written in the file.** Then the file can be wrong, and nothing notices until a request fails.
2. **Asked from the server,** where the server can say.

**Where Ollama runs:**

1. **In a container,** with the rest of the stack. On macOS a container can't use the graphics processor, as Ollama's own documentation says, so the model would run on the processor alone.
2. **On the machine itself,** as Ollama's own installer sets it up.

## Decision

**A TOML file, `config/models.toml`.** Models are asked for by the names it gives them. What a model can do is asked from its server.

**The file:**

- **A model has a name of Actio's own,** such as `standard`. Everything else asks for a model by that name. `default` says which is used when none is named.
- **A provider is a server that runs models,** of one of two kinds:
    - `ollama`: its address is `ACTIO_OLLAMA_URL`, not in the file, because it depends on where Actio itself runs: `127.0.0.1` natively, `host.docker.internal` from a container;
    - `openai-compatible`: its `url` is in the file. If it needs a key, the file names the environment variable that holds it. The key itself is never in the file.
- **Each model says** its provider, its name there, its context window, and the most tokens one answer may have.
- **The file is read when the API starts.** A mistake stops it, with one line that names the file and the fault: a misspelt setting, a model on a provider that isn't listed, an answer as large as the whole window. An unknown setting is a mistake too, so a typo can't be silently ignored.
- `ACTIO_MODELS_FILE` says where the file is. The migration job never reads it.

**What a model can do, and whether it is there:**

- **Ollama is asked.** Whether a model can reason before it answers comes from the server (`/api/show`), so the file can't claim it wrongly. For an `openai-compatible` server, which can't be asked, the file says `thinking = true`.
- **`GET /api/models` lists the models with a status each:** `ready`, `missing` (the server answers, without this model) or `unreachable`. A server that is away is an answer, not an error.
- **An answer is reused for 15 seconds,** so a page can ask often.
- Checked against Ollama 0.40.16 on 2026-11-11, through the catalog:

    | Model | Status | Can reason |
    |---|---|---|
    | `qwen3.5:4b-q4_K_M` | ready | yes |
    | `qwen3.5:4b` (the MLX build) | ready | yes |
    | `granite4:micro` | ready | no |
    | `qwen3.5:9b`, not downloaded | missing | |

**In the container stack:**

- **Ollama runs on the machine itself.** The API's container reaches it as `host.docker.internal`.
- **The image carries a copy of the file,** so it starts on its own. `compose.yaml` mounts `./config` over it, read-only: edit the file and restart the API, without a rebuild.

**In the code,** `actio.catalog` reads the file and builds the clients. The rest of Actio gets an `OfferedModel`: the name to send, the limits, and the client to stream through.

## Consequences

- **Easier:**
    - the model behind `standard` can change, and nothing that asked for `standard` has to know;
    - another server, such as LM Studio or vLLM, is a few lines in the file;
    - an interface can say "run `ollama pull …`" or "start Ollama" before the first message, instead of failing at it.
- **Harder:**
    - a change to the file needs a restart of the API;
    - a provider's address is in one of two places: Ollama's in the environment, the others' in the file;
    - on Linux, Ollama listens only on `127.0.0.1` by default, which a container can't reach. It has to be told to listen on an address the container can reach (`OLLAMA_HOST`), and that address must not be open to the network.
- **Not done yet:**
    - **nothing streams an answer through the catalog yet.** Turns do, in the next step;
    - one model per name, with no second choice when its server is away. Routing between providers comes with the router;
    - which accounts may use which model, and what a model costs in credits, come with the usage limits.
- **How to reverse it:** the rest of Actio depends on `Catalog` and `OfferedModel`, not on the file. Keeping the list in the database instead changes `actio.catalog`, and nothing above it.

## Revisions

### 2026-11-14: a model has a price, in a file of its own

"What a model costs in credits" was left for the usage limits above. It is decided in [ADR 0020](0020-usage-limits-on-turns.md):

- **Prices are in a second file, `config/plans.toml`,** under the names the models have here. The models file says where a model runs and what it can hold; the plans file says what using it costs and how much each kind of account may use. They change for different reasons, and are read by different parts of the code.
- **The two are checked against each other when the API starts.** A model without a price stops the start, and so does a price for a model that isn't offered. So offering a model now means editing two files.
- Which accounts may use which model is still open: every account may use every model.

### 2026-11-18: a provider says how many answers it writes at once

A provider has one setting more, `answers_at_once`: how many answers its server writes at the same time, across all the models it runs ([ADR 0023](0023-answers-that-wait-their-turn.md)).

- **An answer that would be one more waits inside Actio,** at a gate that every model of that provider shares, and the server is asked only once it has room.
- **Left out, it is 1 for `ollama`, and there is no limit for `openai-compatible`,** which may batch many. A server started to write several at once is given its number.
- **Like every setting, it is checked when the API starts:** 0, or a number below it, stops the start with one line.
- `OfferedModel` carries its provider's gate, or none. The rest of Actio still sees only `Catalog` and `OfferedModel`.

### 2026-11-20: the file names the model that writes titles

The file has one more top-level key beside `default`: `titles`, the model that names a conversation after its first answer ([ADR 0025](0025-titles-written-by-a-model.md)).

- **Checked like `default`:** a name that isn't one of the models stops the start, with one line.
- **Left out, no model writes titles,** and a conversation keeps its first question's first line. The repository's file names `standard`; the end-to-end stack's leaves it out.
- **The worker reads the file now too,** for that one job, and its container mounts the folder the API's does. A mistake in the file stops it as it stops the API; the migration job still never reads it.
- `Catalog.titles` carries the name. The rest of Actio still sees only `Catalog` and `OfferedModel`.

### 2026-11-25: a model names those that stand in for it

"One model per name, with no second choice when its server is away" was left under "Not done yet". A model's table may now have `then`, a list of other models of the file, asked in its place, in order, when it can't answer before the first word of an answer ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)).

- **A stand-in is a model on offer of its own,** with its own server, window, limits and price. Only the asked model's list is followed.
- **Checked like the other settings:** a name that isn't one of the models, the model's own name, or a name twice stops the start, with one line.
- **`GET /api/models` lists each model's `then`,** and says a model is `ready` when it or one of its stand-ins is.
- `OfferedModel.then` carries the names, and `Catalog.chain` gives a model with its stand-ins. The rest of Actio still sees only `Catalog` and `OfferedModel`.

### 2026-11-25: a model says how many tokens its server takes in a minute

The example for the cloud providers' free plans wrote what a plan takes in a minute in the place of a model's `context_window`, since the file had no other place for it. A model's table may now have `tokens_a_minute` ([ADR 0029](0029-a-model-is-passed-over-for-a-request-too-large.md)).

- **A model's room for one request is the smaller of its window and that figure.** A model whose room is smaller than a request, by Actio's guess at its tokens, is passed over while another model of its chain has room for it.
- **Checked like the other settings:** a whole number of 1 or more, and anything else stops the start, with one line. Left out, the model's room is its window.
- **`GET /api/models` gives a model's room as its `context_window`.**
- `OfferedModel.tokens_a_minute` and `OfferedModel.room` carry it, and `Chain.asked_with` is the rule.

### 2026-11-25: a model states its provider's limits, its budget

Beside `tokens_a_minute`, a model's table may have three more keys of its provider's limits for it: `requests_a_minute`, `requests_a_day` and `tokens_a_day` ([ADR 0030](0030-the-providers-budgets-are-counted.md)).

- **The four are the model's budget.** Actio counts in Valkey what it sends to the model, keeps to nine tenths of each figure, and passes over a ready model that has nothing left of one for a request while another model of its chain has some. When none has, each is asked all the same.
- **Checked like `tokens_a_minute`:** a whole number of 1 or more, and anything else stops the start, with one line. Any may be left out, and a model that states none has no budget.
- **Two models of the file that are the same model on the same provider share one budget,** and must state the same four figures, a key left out being one: a difference stops the start, with one line that names both models and the key.
- `OfferedModel.budget` carries it, `Chain.look` reads it, `Chain.asked_with` is the rule, and `counted` counts what a request takes.

### 2026-11-26: a model without budget is asked last, and a request no model has budget for is refused for now

"Passes over a ready model that has nothing left", and "when none has, each is asked all the same", in the revision above, are no longer what happens. A ready model without budget for a request is asked after those of its chain that have some. And when some ready models have room for the request and none of those has budget left for it, the question is refused for now, with how long to wait; a title is asked for again later. The file's keys and what is kept of each figure are as they were ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision of 2026-11-26).

### 2026-11-26: a file the TOML parser gives up on is one line too

"A mistake stops it, with one line that names the file and the fault" didn't hold for three files. The reader (`actio.core.config_file.read`, which reads the plans file too) caught the parser's error for a mistake in TOML, and nothing else the parser raises:

- **bytes that aren't UTF-8,** as an editor that saves in another encoding leaves them, an `é` in a comment being enough;
- **a whole number of more than 4,300 digits,** which Python refuses to read;
- **lists or tables nested thousands deep:** 3,000 were tried.

Seen on 2026-11-26, with a file of each kind: the API's start ended with a trace of 22, 35 and 2,509 lines, and status 1. Now each is one line, and status 2, as every other mistake is: "… isn't valid TOML: it isn't UTF-8, from its byte 26 on", "… isn't valid TOML: Exceeds the limit (4300 digits) for integer string conversion: value has 5000 digits", "can't read the models file '…': it is nested too deep". A test reads each (`test_catalog.py`).

**Why it surfaced only now:** the reader's tests wrote their files as text, so none was ever in another encoding, and the two others take a file nobody writes by hand. `make preflight` began to read the models file with this reader ([ADR 0030](0030-the-providers-budgets-are-counted.md), revision "`make preflight` holds the models file against what the providers state"), and its build tried files that can't be read.

### 2026-11-26: a directory in the file's place says which variable to set

An `ACTIO_MODELS_FILE` that is set and empty names the directory the API runs in, `.`, and the start ended with "can't read the models file '.': [Errno 21] Is a directory: '.'" (seen). One line, and status 2, but nothing in it said where the `.` came from. Now the reader says "the models file '.' is a directory, not a file. Set ACTIO_MODELS_FILE to where it is; the repository has one at config/models.toml", as it says for a file that isn't there: for any directory, for the plans file with its own variable, in the worker, and in `make preflight`, which reads the models file with the same reader. It was found when `make preflight` was made to take the variable as the API takes it.

### 2026-11-30: a number of the file is taken only as TOML writes it

"A mistake stops it", in the decision, and "Like every setting, it is checked when the API starts", in the revision of 2026-11-18, held for a number's value and not for its form. A model's `context_window` and `max_output_tokens`, and a provider's `answers_at_once`, took a number written in quotes, `"32768"`, and a whole number written with a fraction, `32768.0`, each as the number it reads as, and `true` as 1, which `context_window` alone refused, being below its smallest; `thinking` took `"true"` and `1` as true. So did every number of the plans file ([ADR 0020](0020-usage-limits-on-turns.md), revision of 2026-11-30). The keys added since 2026-11-25, `tokens_a_minute` and the budget's three, the times a provider is given and `thought_signatures`, were strict from the start.

- **Every number and every true/false of both files is taken only as TOML wrote it** (`Field(..., strict=True)`): a string, a whole number written with a fraction and `true` are mistakes where a whole number is due, and a string or a number where a true/false is. Each is said as every mistake of the file is, in one line that names the key: "models.big.context_window: Input should be a valid integer".
- **Why only now:** the older keys were written before the first strict one, `begins_within_seconds`, of 2026-11-25. The laxness was named at the hand-over of the step that brought `tokens_a_minute`, the same day, and again at the one that gave a plan a key's pace, and left, as no fault anyone had met. It is done in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed.
- **What it costs:** a file that wrote a number in quotes, or a whole number as `32768.0`, loaded until now and stops loading at the next start, with the one line that names the key. The shipped files, the example's and the end-to-end stack's write each as TOML does, and load as before.
- **Tests:** a case of the files' mistakes for each such key and each wrong form, in `test_catalog.py` and `test_plans.py`.

### 2026-12-04: the shipped model's longest answer is 4,096 tokens, since its thought counts too

The decision had each model say "the most tokens one answer may have", and the shipped file said 2,048 for `qwen3.5:4b-q4_K_M`. That number counts a thought as it counts words: Ollama has one limit for both (`num_predict`), and no server Actio talks to takes two.

- **What was wrong.** Asked to think, the model could spend all 2,048 tokens on its thought and write no answer. The maintainer met it on 2026-11-23, with the question "huh" ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the page says which limit an answer reached"), and since then the page says in words of its own that the model was still thinking at its limit. How often it happens had not been counted.
- **Why only now.** It was named at the end of Phase 1 and left as the maintainer's to decide. It is one of the faults a first visit can meet, which are fixed before Phase 2's tag.

**Measured** on 2026-12-04, with Ollama 0.40.16 on a MacBook Pro (M1 Pro, 16 GB) whose load was 5 to 11. Thirty plain questions, each asked once, in a conversation of its own, as a turn asks it: the chat's instructions, the adapter's own request with reasoning asked for, and the window of 8,192. A greeting, four questions of fact, five small puzzles, five of arithmetic and algebra, five of code, three pieces of writing, three of advice, three explanations, and an essay of 600 words. How many of an answer's tokens were thought is the thought's share of its characters, as the page's own figure guesses it ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)).

| The longest an answer may be | 2,048 | 4,096 |
|---|---|---|
| Answers that stopped at it, of 30 | 5 | 1 |
| Of those, without a word after the thought | 4 | 1 |
| A thought's tokens, the middle one of 30 | 857 | 906 |
| Thoughts of more than 1,024 tokens | 13 | 12 |
| Thoughts of more than 2,048 tokens | | 4 |
| Whole answers of more than 2,048 tokens, and of more than 3,072 | | 7, and 2 |
| The first word came after: the middle one, and the latest | 24.8 s, 49.2 s | 29.0 s, 81.8 s |
| A whole answer took: the middle one, and the longest | 41.0 s, 67.6 s | 35.6 s, 125.4 s |

- **At 2,048,** the four without a word were two of the puzzles, the summary of a play in three sentences, and the essay; the fifth, an explanation, stopped in the middle of its words.
- **At 4,096,** four of those five ended by themselves, at 1,845 to 3,042 tokens. The fifth, the puzzle of the wolf, the goat and the cabbage, thought to the limit again: 4,096 tokens in 125 s, and no word.
- **Six more answers at 2,048, in two conversations of three questions,** the same day, straight at Ollama with reasoning asked for: two requests for 300 words and then a question to answer in one word each ended as 2,048 tokens of thought; and after two questions of fact that were answered, a third to answer in one word did too.
- **One try a question:** the question about a palindrome stopped at 2,048 in a first try, in the middle of its words, and ended by itself at 1,933 in the run of thirty.
- **The model wrote 30 to 38 tokens a second** in both runs.
- **On the real page,** the whole stack built from this tree, in Chromium, with "Think before answering" on: the essay that was all thought at 2,048 ended by itself after 103 s, 3,680 tokens of which about 800 were its words, and the page said "37 tokens a second", "first word after 3.9 s", the thought's first piece, and "3,708 credits".
- **The cloud example's two models at Groq, which keep 2,048,** asked twelve of the thirty questions each the same day, with reasoning asked for as the example asks it (`"medium"`), through the model client: no answer without words, and their thoughts short, 67 to 2,428 characters. One answer of each twelve stopped at 2,048 in the middle of its words, the same question both times, how to design a rate limiter; the others had 34 to 1,294 tokens.

**Considered:**

- **More room in the file:** one number.
- **Room of its own for a thought,** a second number that a turn asking for reasoning adds to the first.
    - Con: the request has one limit all the same, so the model may spend both on its thought, or on its words: it is the larger number, for the turns that ask for reasoning alone.
    - Con: a key of the file with its mistakes, the hold on credits, and both routes that ask a model, for what one number does.
    - Con: what it would keep, 2,048 for a turn that asks for no reasoning, is worth little: asked for 300 and for 600 words without it, the model wrote 339 to 915 tokens this day and stopped by itself, so such a turn seldom uses the larger number, and a longer one is no longer cut.
- **3,072:** one of the answers that ended by itself at 4,096 was longer, 3,592 tokens.
- **6,144 or more:** the one thought that reached 4,096 hadn't ended after two minutes, and a thought is paid for by its length.
- **Leaving it,** since the page says what happened: one answer in six stopped at the limit.

**Decision:** `max_output_tokens = 4096` for the shipped model, in `config/models.toml` and in the copy of it in `config/examples/free-cloud/models.toml`. No code changes. The end-to-end stack's file keeps 2,048 for its fake model, which its tests' numbers are worked out for.

**What it costs:**

- **a thought that doesn't end costs twice what it did:** 4,096 credits at the shipped price, and about two minutes here, before the page says that the model wrote no answer;
- **a turn holds the credits of 4,096 tokens of answer while it is written,** where it held those of 2,048, beside those of its prompt: near a usage limit an answer gets less room 2,048 credits sooner, and never less room than it had ([ADR 0020](0020-usage-limits-on-turns.md)). A chat completion of the gateway's that names no `max_tokens` holds as much, and may be as long;
- **in the 300 seconds a server is given for a whole answer** ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "the longest an answer may take"), an answer at its longest needs more than 13.7 tokens a second, where it needed 6.8. On a slower machine such an answer is cut at the time, kept and said as such, with no fewer tokens than 2,048 allowed it at the same speed. This machine wrote 10.9 to 24.6 tokens a second in 4 of the 16 answers that revision timed: at the slowest of them, 4,096 tokens take longer than the 300 seconds;
- **without reasoning an answer may be twice as long too,** and the next question waits while it is read again ([ADR 0007](0007-local-models-through-ollamas-native-api.md), revision of 2026-12-04): ten to fourteen seconds after 4,096 tokens of words;
- **in a conversation that holds more than half the window, 4,096 to 6,144 tokens, the window's end now comes before the answer's own limit.** A thought that runs on there ends as an answer that filled the window, and the page says "The conversation has filled the model's context window, and the model wrote no answer. Start a new chat to go on.", where at 2,048 the same thought ended at the answer's limit and the page offered to try again, or to turn the switch off first. The answer has no less room than it had; the page's line under the box says how full the window is, and warns from nine tenths.

**Tests:** `test_the_file_in_the_repository_is_valid` holds the shipped model's window and its longest answer, and the example's test holds its copy to the shipped model, both in `apps/api/tests/test_catalog.py`.

**Known, and left:**

- **one answer in thirty still ends without a word,** a thought that doesn't end by itself: nothing ends a thought but the limit, the server's time and Stop;
- **counted on one machine, one try a question:** a second run gives other numbers, as the palindrome's two tries did;
- **a thought is counted and charged as words are,** by the plans file's `output`: 900 credits before a plain answer, of a guest's 25,000 in a session;
- **the example's two models at Groq keep 2,048,** thoughts included: by the count above their thoughts leave room for the words, and one long answer in twelve was cut at it.

### 2027-01-02: a provider's table may say whether its server is outside the installation

A provider has one key more, `outside`: whether its server is outside this installation, as a cloud provider's is, so that what is asked of its models is sent there ([ADR 0104](0104-the-list-of-models-says-which-run-outside-the-installation-and-the-page-says-so.md)).

- **Left out, the server's address says,** by a rule that asks nothing of DNS: so no file that is there has to change, and none of the repository's does but the end-to-end stack's, where a test needs a model that is said to be outside.
- **Of either kind of provider,** and checked like every true/false of the file: `true` or `false` alone, and a string or a number stops the start, with one line.
- `OfferedModel.outside` carries it, and `GET /api/models` says it of each model.
